"""Garde-fous SQL du chat : tout ce que Claude pourrait écrire de dangereux doit être refusé."""

import pytest

from immo_ne_collector.db import engine
from immo_ne_collector.services.chat_sql import (
    MAX_ROWS,
    UnsafeSQL,
    bounded_sql,
    describe_schema,
    run_select,
    validate_select,
)

OK = [
    "SELECT city, COUNT(*) AS n FROM properties GROUP BY city ORDER BY n DESC LIMIT 5",
    "SELECT raw_data->>'detected_canton' AS canton, COUNT(*) FROM properties GROUP BY 1",
    "SELECT AVG(price_chf / living_area_m2) FROM properties WHERE living_area_m2 > 10",
    "WITH t AS (SELECT city, price_chf FROM properties) "
    "SELECT city, MAX(price_chf) FROM t GROUP BY 1",
    "SELECT status, started_at FROM daily_runs ORDER BY started_at DESC",
    "SELECT name FROM search_mandates UNION SELECT city FROM properties",
    "SELECT source, COUNT(*) FROM source_listings GROUP BY source;",
    "SELECT date_trunc('month', first_seen_at) AS m, COUNT(*) FROM properties GROUP BY m",
    "SELECT price_chf::int FROM properties WHERE title ILIKE '%villa: vue%'",
]

REFUSED = [
    # écriture / DDL / plusieurs instructions
    ("DROP TABLE properties", "Seul SELECT"),
    ("DELETE FROM properties", "Seul SELECT"),
    ("UPDATE properties SET price_chf = 0", "Seul SELECT"),
    ("INSERT INTO properties (title) VALUES ('x')", "Seul SELECT"),
    ("SELECT 1; DROP TABLE properties", "Une seule instruction"),
    ("WITH d AS (DELETE FROM properties RETURNING id) SELECT * FROM d", "interdit"),
    ("SELECT city INTO nouvelle FROM properties", "INTO"),
    ("SELECT city FROM properties FOR UPDATE", "LOCK"),
    ("EXPLAIN ANALYZE DELETE FROM properties", "Seul SELECT"),
    ("", "vide"),
    ("SELEC nope", "SQL invalide|Seul SELECT"),
    # tables hors liste
    ("SELECT body FROM email_drafts", "Table interdite : email_drafts"),
    ("SELECT notification_email FROM app_settings", "Table interdite : app_settings"),
    ("SELECT usename FROM pg_catalog.pg_user", "schéma"),
    ("SELECT table_name FROM information_schema.tables", "schéma"),
    ("SELECT usename FROM pg_user", "Table interdite : pg_user"),
    ("SELECT city FROM public.properties", "schéma"),
    # colonnes protégées
    ("SELECT sitn_owner_name FROM properties", "Colonne interdite : sitn_owner_name"),
    ("SELECT p.sitn_owner_name FROM properties p", "Colonne interdite"),
    ("SELECT notes FROM properties", "Colonne interdite : notes"),
    ("SELECT city FROM properties WHERE notes ILIKE '%x%'", "Colonne interdite"),
    ('SELECT "sitn_owner_name" FROM properties', "Colonne interdite"),
    ("SELECT * FROM properties", "`*` interdit"),
    ("SELECT p.* FROM properties p", "`*` interdit"),
    ("SELECT to_jsonb(p) FROM properties p", "interdite"),
    ("SELECT row_to_json(properties) FROM properties", "interdite"),
    ("SELECT jsonb_agg(p) FROM properties p", "ligne entière"),
    ("SELECT p FROM properties p", "ligne entière"),
    # raw_data : nom du vendeur
    ("SELECT raw_data FROM properties", "raw_data"),
    ("SELECT raw_data->>'seller_name' FROM properties", "raw_data"),
    ("SELECT raw_data #>> '{seller_name}' FROM properties", "raw_data"),
    ("SELECT jsonb_each(raw_data) FROM properties", "raw_data"),
    ("SELECT raw_data->'seller_name' || raw_data->'agency_name' FROM properties", "raw_data"),
    # fonctions système
    ("SELECT pg_sleep(60)", "Fonction interdite : pg_sleep"),
    ("SELECT pg_read_file('/etc/passwd')", "pg_read_file"),
    ("SELECT set_config('default_transaction_read_only', 'off', false)", "set_config"),
    ("SELECT current_setting('server_version')", "current_setting"),
    ("SELECT lo_import('/etc/passwd')", "lo_import"),
    ("SELECT a FROM dblink('host=x', 'select 1') AS t(a int)", "dblink"),
]


@pytest.mark.parametrize("sql", OK)
def test_selects_legitimes_acceptes(sql):
    validate_select(sql)


@pytest.mark.parametrize(("sql", "why"), REFUSED)
def test_requetes_dangereuses_refusees(sql, why):
    with pytest.raises(UnsafeSQL, match=why):
        validate_select(sql)


def test_schema_sans_colonnes_ni_tables_proteges():
    schema = describe_schema()
    for table in ("properties", "source_listings", "search_mandates", "daily_runs"):
        assert f"TABLE {table} (" in schema
    for secret in ("sitn_owner_name", "notes", "email_drafts", "app_settings", "body", "recipient"):
        assert secret not in schema, secret
    assert "city varchar(120)" in schema and "raw_data jsonb" in schema


def test_limite_de_lignes():
    assert bounded_sql(validate_select("SELECT city FROM properties")).endswith(
        f"LIMIT {MAX_ROWS + 1}"
    )
    assert bounded_sql(validate_select("SELECT city FROM properties LIMIT 5")).endswith("LIMIT 5")
    assert "LIMIT 100000" not in bounded_sql(
        validate_select("SELECT city FROM properties LIMIT 100000")
    )
    union = bounded_sql(
        validate_select("SELECT city FROM properties UNION SELECT name FROM search_mandates")
    )
    assert union.startswith("SELECT * FROM (") and union.endswith(f"LIMIT {MAX_ROWS + 1}")


@pytest.mark.db
async def test_execution_lecture_seule_timeout_et_troncature():
    from immo_ne_collector.db import AsyncSessionLocal
    from immo_ne_collector.models import Property

    async with AsyncSessionLocal() as s:
        s.add_all(
            [Property(title=f"t{i}", city="Neuchâtel", price_chf=100000 + i) for i in range(205)]
        )
        await s.commit()

    cols, rows, truncated = await run_select(
        engine, validate_select("SELECT city, COUNT(*) AS n FROM properties GROUP BY city")
    )
    assert cols == ["city", "n"] and rows == [["Neuchâtel", 205]] and truncated is False
    cols, rows, truncated = await run_select(
        engine, validate_select("SELECT title FROM properties")
    )
    assert len(rows) == MAX_ROWS and truncated is True

    async with AsyncSessionLocal() as s:
        from sqlalchemy import func, select

        assert (await s.execute(select(func.count(Property.id)))).scalar_one() == 205


@pytest.mark.db
async def test_postgres_refuse_d_ecrire_meme_si_un_controle_etait_contourne(monkeypatch):
    """Dernier rempart : la transaction est READ ONLY, une écriture échoue côté PostgreSQL."""
    from immo_ne_collector.services import chat_sql

    monkeypatch.setattr(
        chat_sql,
        "bounded_sql",
        lambda root: "INSERT INTO properties (id, title) VALUES (gen_random_uuid(), 'pirate')",
    )
    with pytest.raises(Exception, match="read-only"):
        await run_select(engine, validate_select("SELECT 1"))
    monkeypatch.undo()
    cols, rows, _ = await run_select_plain()
    assert rows == [[0]]


async def run_select_plain():
    return await run_select(
        engine, validate_select("SELECT COUNT(*) AS n FROM properties WHERE title = 'pirate'")
    )
