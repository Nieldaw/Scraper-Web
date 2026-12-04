"""Assistant de chat : question en français -> requête SQL (Claude) -> tableau de résultats.

Flux : Claude reçoit le schéma AUTORISÉ (``chat_sql.describe_schema``) et la question, et répond
par l'outil ``run_sql``. La requête est validée (SELECT seul, tables et colonnes autorisées, voir
``chat_sql``) puis exécutée en lecture seule avec délai et nombre de lignes bornés. Si elle est
refusée ou échoue, l'erreur est renvoyée à Claude pour UNE correction.

Confidentialité : seuls le schéma et la question partent chez Anthropic. Les lignes de résultat
n'y sont jamais envoyées (elles ne vont qu'à l'écran).
Sans ``ANTHROPIC_API_KEY``, une réponse simulée (``mock``) est renvoyée.
"""

import logging
from dataclasses import asdict, dataclass, field
from typing import Any

from immo_ne_collector.config import chat_model_name
from immo_ne_collector.db import engine
from immo_ne_collector.services.chat_sql import (
    MAX_ROWS,
    RAW_DATA_KEYS,
    UnsafeSQL,
    describe_schema,
    run_select,
    validate_select,
)
from immo_ne_collector.services.email_generation import get_api_key

logger = logging.getLogger(__name__)

MAX_QUESTION_CHARS = 1000
MAX_ATTEMPTS = 2  # première requête + une correction
MAX_OUTPUT_TOKENS = 1024
REQUEST_TIMEOUT_S = 40.0

SYSTEM_PROMPT = """\
Tu es l'assistant d'une application qui collecte des annonces immobilières de VENTE en Suisse \
romande (cantons GE, VD, NE, JU, FR, VS). Tu réponds à des questions sur la base de données \
PostgreSQL ci-dessous en écrivant UNE requête SQL, via l'outil run_sql.

{schema}

Notes sur les données :
- properties = un bien (dédupliqué) ; source_listings = les annonces brutes qui le composent \
(properties.id = source_listings.property_id).
- Le canton n'a pas de colonne : il est dans raw_data->>'detected_canton' (GE, VD, NE, JU, FR, VS).
- raw_data n'est lisible que via ->> sur ces clés : {raw_keys}. Toute autre utilisation est refusée.
- properties.status : NEW, ACTIVE, UPDATED, INACTIVE, REMOVED. Un bien « disponible » est \
NEW, ACTIVE ou UPDATED. property_type : appartement, maison, immeuble, terrain.
- Prix en CHF (price_chf), surface en m² (living_area_m2) ; prix au m² = price_chf / \
NULLIF(living_area_m2, 0). Ignore les prix ou surfaces NULL quand tu calcules une moyenne.
- daily_runs : une ligne par collecte (status SUCCESS, PARTIAL, FAILED, RUNNING…, stats en JSON).

Règles strictes (une requête qui les viole est refusée) :
- SELECT uniquement, une seule instruction, PostgreSQL. Jamais de `*` (sauf COUNT(*)) : nomme les \
colonnes. Aucune autre table que celles du schéma.
- Ajoute un LIMIT raisonnable (au plus {max_rows} lignes sont de toute façon affichées).
- Donne aux colonnes des alias lisibles en français (commune, prix_moyen_chf…).
- Si la question ne peut pas se traiter avec ces données, ou n'est pas une question sur les \
biens, réponds en une phrase en français SANS appeler l'outil.
- `explanation` : une phrase en français qui dit ce que montre le tableau.
"""

SQL_TOOL = {
    "name": "run_sql",
    "description": "Exécute une requête SELECT en lecture seule et affiche le résultat.",
    "input_schema": {
        "type": "object",
        "properties": {
            "sql": {"type": "string", "description": "Une requête SELECT PostgreSQL."},
            "explanation": {
                "type": "string",
                "description": "Une phrase en français décrivant ce que montre le résultat.",
            },
        },
        "required": ["sql", "explanation"],
    },
}


@dataclass
class ChatAnswer:
    answer: str  # texte brut
    sql: str | None = None  # requête exécutée (affichée à l'utilisateur)
    columns: list[str] = field(default_factory=list)
    rows: list[list[Any]] = field(default_factory=list)
    truncated: bool = False  # résultat coupé à MAX_ROWS lignes
    mock: bool = False  # vrai si la réponse n'est pas produite par Claude
    error: bool = False

    def to_dict(self) -> dict:
        return asdict(self)


def build_system_prompt() -> str:
    return SYSTEM_PROMPT.format(
        schema=describe_schema(),
        raw_keys=", ".join(sorted(RAW_DATA_KEYS)),
        max_rows=MAX_ROWS,
    )


def mock_answer(question: str, reason: str = "Claude n'est pas encore connecté") -> ChatAnswer:
    return ChatAnswer(
        answer=f"Réponse simulée : {reason}. Votre question était : « {question} ».",
        sql=(
            "SELECT city AS commune, COUNT(*) AS biens, ROUND(AVG(price_chf)) AS prix_moyen_chf\n"
            "FROM properties\nWHERE price_chf IS NOT NULL\n"
            "GROUP BY city ORDER BY biens DESC LIMIT 5"
        ),
        columns=["commune", "biens", "prix_moyen_chf"],
        rows=[
            ["Neuchâtel", 42, 785000],
            ["La Chaux-de-Fonds", 31, 512000],
            ["Lausanne", 27, 1120000],
            ["Genève", 19, 1490000],
            ["Sion", 12, 698000],
        ],
        mock=True,
    )


def _error(text: str) -> ChatAnswer:
    return ChatAnswer(answer=text, error=True)


def _text_of(message) -> str:
    return " ".join(b.text for b in message.content if b.type == "text").strip()


async def ask_claude(client, question: str, model: str) -> ChatAnswer:
    """Boucle question -> run_sql -> exécution, avec une correction possible."""
    system = build_system_prompt()
    messages: list[dict] = [{"role": "user", "content": question}]
    for attempt in range(MAX_ATTEMPTS):
        reply = await client.messages.create(
            model=model,
            max_tokens=MAX_OUTPUT_TOKENS,
            system=system,
            tools=[SQL_TOOL],
            messages=messages,
            timeout=REQUEST_TIMEOUT_S,
        )
        call = next((b for b in reply.content if b.type == "tool_use"), None)
        if call is None:  # pas de requête : Claude répond directement
            return ChatAnswer(answer=_text_of(reply) or "Je n'ai pas de réponse à cette question.")
        sql = str(call.input.get("sql", ""))
        explanation = str(call.input.get("explanation", "")).strip() or "Résultat de la requête."
        problem = None
        try:
            root = validate_select(sql)
            columns, rows, truncated = await run_select(engine, root)
        except UnsafeSQL as exc:
            problem = f"Requête refusée : {exc}"
        except Exception as exc:  # erreur PostgreSQL (colonne inconnue, délai dépassé…)
            problem = f"Erreur PostgreSQL : {type(exc).__name__}: {str(exc).splitlines()[0][:300]}"
        if problem is None:
            if truncated:
                explanation += f" (limité aux {MAX_ROWS} premières lignes)"
            return ChatAnswer(
                answer=explanation, sql=root.sql(dialect="postgres", pretty=True),
                columns=columns, rows=rows, truncated=truncated,
            )  # fmt: skip
        logger.info("Chat SQL refusé/échoué (essai %d) : %s", attempt + 1, problem)
        messages.append({"role": "assistant", "content": reply.content})
        messages.append(
            {
                "role": "user",
                "content": [
                    {
                        "type": "tool_result",
                        "tool_use_id": call.id,
                        "is_error": True,
                        "content": problem + " Corrige la requête et rappelle run_sql.",
                    }
                ],
            }
        )
    return _error(
        "Je n'ai pas réussi à écrire une requête valide pour cette question. "
        "Essayez de la reformuler plus simplement."
    )


def _api_error_details(exc) -> str:
    """Résumé d'une erreur de l'API Anthropic pour les journaux (jamais la clé).

    Ex. « HTTP 400 BadRequestError invalid_request_error : Your credit balance is too low…
    (request_id=req_…) ». Les erreurs réseau n'ont pas de code HTTP : type + cause.
    """
    status = getattr(exc, "status_code", None)
    if status is None:  # APIConnectionError / APITimeoutError : pas de réponse HTTP
        cause = exc.__cause__ or exc.__context__
        return f"{type(exc).__name__} (pas de réponse HTTP) : {exc}" + (
            f" — cause : {type(cause).__name__}: {cause}" if cause else ""
        )
    body = getattr(exc, "body", None)
    error = body.get("error", {}) if isinstance(body, dict) else {}
    kind = error.get("type") or "?"
    message = error.get("message") or str(exc)
    request_id = getattr(exc, "request_id", None) or "?"
    return f"HTTP {status} {type(exc).__name__} {kind} : {message} (request_id={request_id})"


def _is_credit_error(exc) -> bool:
    body = getattr(exc, "body", None)
    error = body.get("error", {}) if isinstance(body, dict) else {}
    return "credit balance" in str(error.get("message", "")).lower()


async def answer_question(question: str) -> ChatAnswer:
    key = get_api_key()
    if not key:
        return mock_answer(question, "ANTHROPIC_API_KEY est absente du fichier .env")
    import anthropic

    model = chat_model_name()
    client = anthropic.AsyncAnthropic(api_key=key)
    try:
        return await ask_claude(client, question, model)
    except anthropic.AuthenticationError as exc:
        logger.error("Chat : clé ANTHROPIC_API_KEY refusée (démo) — %s", _api_error_details(exc))
        return mock_answer(question, "la clé ANTHROPIC_API_KEY est refusée par Anthropic")
    except anthropic.RateLimitError as exc:
        logger.error("Chat : limite d'utilisation atteinte — %s", _api_error_details(exc))
        return _error("Limite d'utilisation de l'API Anthropic atteinte : réessayez plus tard.")
    except anthropic.APIError as exc:
        logger.error("Chat : erreur API Anthropic (modèle %s) — %s", model, _api_error_details(exc))
        if _is_credit_error(exc):
            return _error(
                "Le compte Anthropic n'a plus de crédit : rechargez-le dans la console Anthropic "
                "(Plans & Billing), puis réessayez."
            )
        return _error("L'API Anthropic n'a pas répondu correctement. Réessayez dans un instant.")
    except Exception:
        logger.exception("Chat : erreur inattendue")
        return _error("Une erreur inattendue est survenue. Réessayez dans un instant.")
