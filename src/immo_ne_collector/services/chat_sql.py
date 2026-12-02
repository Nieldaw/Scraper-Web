"""Garde-fous du chat : schéma montré à Claude, validation et exécution d'un SELECT.

Le prompt ne protège de rien (Claude peut écrire n'importe quelle requête) : la sécurité est
appliquée ICI, sur la requête elle-même :

- une seule instruction, de type SELECT (CTE et UNION permis), analysée avec sqlglot ; c'est la
  requête RÉÉCRITE par sqlglot qui s'exécute, pas le texte de Claude ;
- seules les tables de ``ALLOWED_TABLES``, sans schéma (pas de pg_catalog ni information_schema) ;
- jamais une colonne de ``FORBIDDEN_COLUMNS`` (propriétaire SITN, notes personnelles), ni
  ``SELECT *`` (il les exposerait), ni une ligne entière (``to_jsonb(p)``) ;
- ``raw_data`` seulement via ``->`` / ``->>`` sur une clé de ``RAW_DATA_KEYS`` (le reste contient
  des noms de vendeurs) ;
- aucune fonction système (pg_*, lo_*, dblink, set_config, …) ;
- exécution dans une transaction en LECTURE SEULE, avec délai maximal et nombre de lignes borné.
"""

import datetime as dt
import json
import uuid
from decimal import Decimal

import sqlglot
from sqlalchemy import Numeric
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlglot import exp
from sqlglot.errors import SqlglotError

from immo_ne_collector.models import DailyRun, Property, SearchMandate, SourceListing

ALLOWED_MODELS = (Property, SourceListing, SearchMandate, DailyRun)
ALLOWED_TABLES = frozenset(m.__tablename__ for m in ALLOWED_MODELS)
# Jamais montrées ni lisibles : propriétaire (SITN) et notes personnelles.
FORBIDDEN_COLUMNS = frozenset({"sitn_owner_name", "notes", "notes_updated_at"})
# raw_data contient aussi nom/agence du vendeur : seules ces clés sont lisibles.
RAW_DATA_KEYS = frozenset({"detected_canton", "seller_type", "price_status"})
FORBIDDEN_FUNCTION_PREFIXES = ("pg_", "lo_", "dblink", "txid_", "has_", "inet_")
FORBIDDEN_FUNCTIONS = frozenset(
    {
        "set_config", "current_setting", "current_database", "current_user", "session_user",
        "current_schema", "current_schemas", "query_to_xml", "table_to_xml", "database_to_xml",
        "schema_to_xml", "cursor_to_xml", "version", "row_to_json", "to_json", "to_jsonb",
    }
)  # fmt: skip
_FORBIDDEN_NODES = tuple(
    getattr(exp, name)
    for name in (
        "Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter", "Command", "Into",
        "Lock", "Set", "Copy", "Use", "Transaction", "Commit", "Rollback", "TruncateTable",
    )
    if hasattr(exp, name)
)  # fmt: skip

_PG = postgresql.dialect()
MAX_SQL_CHARS = 4000
MAX_ROWS = 200
STATEMENT_TIMEOUT_MS = 5000
MAX_CELL_CHARS = 300


class UnsafeSQL(ValueError):
    """Requête refusée ; le message est renvoyé à Claude pour qu'il se corrige."""


def describe_schema() -> str:
    """Tables et colonnes autorisées, tirées des modèles (donc toujours à jour)."""
    blocks = []
    for model in ALLOWED_MODELS:
        table = model.__table__
        cols = [
            f"  {c.name} {_type_name(c)}" for c in table.columns if c.name not in FORBIDDEN_COLUMNS
        ]
        blocks.append(f"TABLE {table.name} (\n" + ",\n".join(cols) + "\n)")
    return "\n\n".join(blocks)


def _type_name(column) -> str:
    if isinstance(column.type, Numeric):
        return "numeric"
    return str(column.type.compile(dialect=_PG)).lower()


def _raw_data_key(node: exp.Column) -> str | None:
    """Clé lue par ``raw_data -> 'clé'`` / ``->>`` (et seulement cela), sinon None."""
    parent = node.parent
    if not isinstance(parent, exp.JSONExtract | exp.JSONExtractScalar) or parent.this is not node:
        return None
    path = parent.expression
    keys = [k for k in path.walk() if isinstance(k, exp.JSONPathKey)] if path else []
    if len(keys) != 1 or not isinstance(keys[0].this, str):
        return None
    return keys[0].this


def validate_select(sql: str) -> exp.Expression:
    """Retourne la requête analysée si elle est sûre ; lève ``UnsafeSQL`` sinon."""
    sql = (sql or "").strip().rstrip(";").strip()
    if not sql:
        raise UnsafeSQL("Requête vide.")
    if len(sql) > MAX_SQL_CHARS:
        raise UnsafeSQL("Requête trop longue.")
    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except SqlglotError as exc:
        raise UnsafeSQL(f"SQL invalide : {str(exc).splitlines()[0][:200]}") from exc
    if len(statements) != 1:
        raise UnsafeSQL("Une seule instruction SELECT est permise.")
    root = statements[0]
    if not isinstance(root, exp.Select | exp.SetOperation):
        raise UnsafeSQL("Seul SELECT est permis (lecture seule).")

    ctes = {c.alias_or_name.lower() for c in root.find_all(exp.CTE)}
    names = set()  # tables et alias : une colonne qui porte l'un de ces noms = ligne entière
    for node in root.walk():
        if isinstance(node, _FORBIDDEN_NODES):
            raise UnsafeSQL(f"Instruction interdite : {type(node).__name__.upper()}.")
        if isinstance(node, exp.Table):
            _check_table(node, ctes)
            names.update({node.name.lower(), node.alias.lower()} - {""})
        elif isinstance(node, exp.Star):
            if not isinstance(node.parent, exp.Count):
                raise UnsafeSQL("`*` interdit : nommez les colonnes (COUNT(*) reste permis).")
        elif isinstance(node, exp.Func):
            _check_function(node)
    for col in root.find_all(exp.Column):
        name = col.name.lower()
        if name in FORBIDDEN_COLUMNS:
            raise UnsafeSQL(f"Colonne interdite : {name}.")
        if not col.table and name in names:
            raise UnsafeSQL("Référence à une ligne entière interdite : nommez les colonnes.")
        if name == "raw_data" and _raw_data_key(col) not in RAW_DATA_KEYS:
            raise UnsafeSQL(
                "raw_data n'est lisible que via ->> sur : " + ", ".join(sorted(RAW_DATA_KEYS)) + "."
            )
    return root


def _check_table(node: exp.Table, ctes: set[str]) -> None:
    if not isinstance(node.this, exp.Identifier):  # fonction de table (generate_series…)
        _check_function(node.this)
        return
    if node.args.get("db") or node.args.get("catalog"):
        raise UnsafeSQL("Pas de schéma dans les noms de table.")
    name = node.name.lower()
    if name not in ALLOWED_TABLES and name not in ctes:
        raise UnsafeSQL(f"Table interdite : {name}. Tables permises : {sorted(ALLOWED_TABLES)}.")


def _check_function(node: exp.Expression) -> None:
    name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()
    if name in FORBIDDEN_FUNCTIONS or name.startswith(FORBIDDEN_FUNCTION_PREFIXES):
        raise UnsafeSQL(f"Fonction interdite : {name}.")


def bounded_sql(root: exp.Expression, max_rows: int = MAX_ROWS) -> str:
    """SQL PostgreSQL à exécuter, limité à ``max_rows + 1`` lignes (pour détecter la coupe)."""
    cap = max_rows + 1
    if isinstance(root, exp.Select):
        limit = root.args.get("limit")
        current = limit.expression if limit else None
        if not (isinstance(current, exp.Literal) and current.is_int and int(current.this) <= cap):
            root = root.copy().limit(cap)
        return root.sql(dialect="postgres")
    return f"SELECT * FROM ({root.sql(dialect='postgres')}) AS chat_q LIMIT {cap}"


def _cell(value):
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dt.datetime):
        return value.isoformat(sep=" ", timespec="minutes")
    if isinstance(value, dt.date):
        return value.isoformat()
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, dict | list):
        value = json.dumps(value, ensure_ascii=False, default=str)
    text = str(value)
    return text if len(text) <= MAX_CELL_CHARS else text[:MAX_CELL_CHARS] + "…"


async def run_select(
    engine: AsyncEngine, root: exp.Expression
) -> tuple[list[str], list[list], bool]:
    """Exécute la requête validée en lecture seule. Retourne (colonnes, lignes, tronqué)."""
    sql = bounded_sql(root)
    async with engine.connect() as conn:
        try:
            await conn.exec_driver_sql("SET TRANSACTION READ ONLY")
            await conn.exec_driver_sql(f"SET LOCAL statement_timeout = {STATEMENT_TIMEOUT_MS}")
            await conn.exec_driver_sql("SET LOCAL lock_timeout = 1000")
            result = await conn.exec_driver_sql(sql)
            columns = list(result.keys())
            rows = [[_cell(v) for v in row] for row in result.fetchall()]
        finally:
            await conn.rollback()
    return columns, rows[:MAX_ROWS], len(rows) > MAX_ROWS
