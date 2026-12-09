"""Gestionnaire unique des collectes lancées depuis l'interface (bouton « Lancer la collecte »).

L'utilisateur coche des sources ; le gestionnaire choisit le moyen de collecte de chacune :

- **Anibis, Lookmove, RealAdvisor, Immostreet** → scrapers natifs
  (``python -m immo_ne_collector.jobs.daily_collect``) ;
- **Homegate, ImmoScout24, Comparis** → acteur Apify (``scripts/collect_apify_to_db.py
  --platform …``, acteur par site dans ``services/apify_platforms.py``). Leur accès direct est
  bloqué par une protection anti-bot ; on ne la contourne pas, on passe par Apify (service
  payant, coût enregistré par site dans ``apify_usage``).

Les étapes tournent l'une après l'autre dans des sous-processus (arguments en liste, sans shell)
pour ne pas bloquer le serveur web, et écrivent dans un même journal ``data/logs/collect_*.log``.
Chaque étape inscrit son propre run dans ``daily_runs`` (page « Collectes »). Une seule collecte
à la fois. Une étape en échec n'empêche pas la suivante (les sources sont indépendantes).
Après chaque étape, les nouveaux biens correspondant à un mandat actif sont signalés sur Telegram
(services/mandate_alerts.py). À la fin, un résumé des nouveaux biens par canton part à l'adresse
de notification de « Mon compte », et une alerte « [ERREUR] <APP_NAME> » part à
``ERROR_NOTIFICATION_EMAIL`` si une étape a échoué (services/notifications.py).
"""

from __future__ import annotations

import asyncio
import importlib.util
import sys
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from immo_ne_collector.config import get_settings
from immo_ne_collector.db import AsyncSessionLocal
from immo_ne_collector.services import collection_jobs
from immo_ne_collector.services.collection_jobs import (
    ENABLED_SOURCES as SOURCE_LABELS,
)
from immo_ne_collector.services.collection_jobs import (
    CollectionBusyError,
    CollectionRequest,
    build_argv,
    running_collection,
)

NATIVE_SOURCES = (
    "anibis", "lookmove", "realadvisor", "immostreet", "dreamo", "urbanhome", "aclado",
)  # fmt: skip
APIFY_SOURCES = ("homegate", "immoscout", "comparis", "properstar")
APIFY_DEFAULT_ITEMS = 20  # annonces par canton si « Annonces max » est vide
APIFY_MAX_ITEMS = 100  # = MAX_ITEMS_CAP du script : pas de collecte de masse (et coût maîtrisé)
APIFY_SCRIPT = Path("scripts") / "collect_apify_to_db.py"
REFRESH_SCRIPT = Path("scripts") / "daily_update.py"

_task: asyncio.Task | None = None


@dataclass(frozen=True)
class Step:
    label: str
    argv: list[str]


def split_sources(sources: list[str]) -> tuple[list[str], list[str]]:
    """(sources natives, sources Apify), dans l'ordre choisi."""
    return (
        [s for s in sources if s in NATIVE_SOURCES],
        [s for s in sources if s in APIFY_SOURCES],
    )


def apify_problem() -> str | None:
    """Raison pour laquelle Apify ne peut pas être utilisé, sinon None."""
    if not get_settings().apify_token:
        return "APIFY_TOKEN manquant dans le fichier .env"
    if importlib.util.find_spec("apify_client") is None:
        return "bibliothèque apify-client non installée (pip install -e '.[apify]')"
    return None


def apify_max_items(request: CollectionRequest) -> int:
    return min(request.max_listings or APIFY_DEFAULT_ITEMS, APIFY_MAX_ITEMS)


def build_steps(request: CollectionRequest) -> list[Step]:
    native, apify = split_sources(request.sources)
    steps: list[Step] = []
    if native:
        native_request = CollectionRequest(
            sources=native,
            cantons=request.cantons,
            max_pages=request.max_pages,
            max_listings=request.max_listings,
            enrich_details=request.enrich_details,
            max_details=request.max_details,
        )
        label = "Scrapers natifs (" + ", ".join(native) + ")"
        steps.append(Step(label, build_argv(native_request)))
    for platform in apify:
        steps.append(
            Step(
                f"Apify ({platform})",
                [
                    sys.executable,
                    str(APIFY_SCRIPT),
                    "--platform",
                    platform,
                    "--cantons",
                    ",".join(request.cantons),
                    "--max-items",
                    str(apify_max_items(request)),
                    "--record-run",
                ],
            )
        )
    if request.refresh_after:
        steps.append(
            Step("Rafraîchissement des biens existants", [sys.executable, str(REFRESH_SCRIPT)])
        )
    return steps


def check_request(request: CollectionRequest) -> None:
    """Lève ValueError (message affichable) si une source choisie ne peut pas être collectée."""
    _, apify = split_sources(request.sources)
    problem = apify_problem() if apify else None
    if problem:
        raise ValueError(
            f"{', '.join(SOURCE_LABELS.get(s, s) for s in apify)} passe(nt) par Apify, qui "
            f"n'est pas prêt : {problem}. Décochez ces sources ou configurez Apify."
        )


def is_busy() -> bool:
    return _task is not None and not _task.done()


async def collection_in_progress(session: AsyncSession) -> bool:
    return is_busy() or await running_collection(session) is not None


def _log(log_path: Path, line: str) -> None:
    with log_path.open("a", encoding="utf-8") as log_file:
        log_file.write(f"\n{line}\n")


def _describe(label: str, result) -> str:
    line = f"{label} : {result.reason}" + (f" ({result.subject})" if result.subject else "")
    return line + (f" – {result.detail}" if result.detail else "")


async def _alert_mandates(log_path: Path, since: datetime) -> None:
    """Alerte Telegram immédiate pour les nouveaux biens qui correspondent à un mandat."""
    from immo_ne_collector.services.mandate_alerts import alert_new_mandate_matches

    try:
        async with AsyncSessionLocal() as session:
            result = await alert_new_mandate_matches(session, since)
        if result.reason in ("not_configured", "no_match"):
            return
        line = f"Alerte mandats (Telegram) : {result.reason}, {result.sent} message(s)"
        line += f" pour {result.matches} bien(s)" + (f" – {result.detail}" if result.detail else "")
    except Exception as exc:  # une alerte ratée ne doit pas interrompre la collecte
        line = f"Alerte mandats impossible : {type(exc).__name__}: {exc}"
    _log(log_path, line)


async def _notify(
    log_path: Path, since: datetime, cantons: list[str], crash: str | None = None
) -> None:
    """Résumé par e-mail (« Mon compte ») et alerte d'erreur, consignés dans le journal."""
    from immo_ne_collector.services.notifications import (
        notify_after_collection,
        notify_collection_errors,
    )

    try:
        async with AsyncSessionLocal() as session:
            result = await notify_after_collection(session, since, cantons=cantons)
        line = _describe("Notification", result)
    except Exception as exc:  # la collecte est faite : une notification ratée ne doit rien casser
        line = f"Notification impossible : {type(exc).__name__}: {exc}"
    _log(log_path, line)
    try:
        async with AsyncSessionLocal() as session:
            result = await notify_collection_errors(
                session, since, cantons=cantons, crash=crash, log_name=log_path.name
            )
        line = None if result.reason == "no_error" else _describe("Alerte d'erreur", result)
    except Exception as exc:
        line = f"Alerte d'erreur impossible : {type(exc).__name__}: {exc}"
    if line:
        _log(log_path, line)


async def _run_steps(steps: list[Step], log_path: Path, cantons: list[str] | None = None) -> None:
    since = datetime.now(UTC)
    crash = None
    try:
        for step in steps:
            started = datetime.now(UTC)
            with log_path.open("ab") as log_file:
                log_file.write(f"\n=== {started:%H:%M:%S} {step.label} ===\n".encode())
                log_file.flush()
                process = await asyncio.create_subprocess_exec(
                    *step.argv,
                    cwd=collection_jobs.ROOT,
                    stdout=log_file,
                    stderr=asyncio.subprocess.STDOUT,
                    stdin=asyncio.subprocess.DEVNULL,
                )
            # Consigne un échec en base si le processus meurt sans avoir enregistré son run.
            await collection_jobs._watch(process, log_path, started)
            await _alert_mandates(log_path, since)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        crash = f"{type(exc).__name__}: {exc}"
        _log(log_path, f"Collecte interrompue : {crash}")
    await _notify(log_path, since, cantons or [], crash)


async def launch_collection(request: CollectionRequest) -> Path:
    """Valide puis démarre la collecte ; retourne le journal.

    Lève ValueError (source inutilisable) ou CollectionBusyError (collecte déjà en cours).
    """
    global _task
    check_request(request)
    if is_busy():
        raise CollectionBusyError("Une collecte est déjà en cours de démarrage ou d'exécution.")
    async with AsyncSessionLocal() as session:
        if await running_collection(session) is not None:
            raise CollectionBusyError("Une collecte est déjà en cours.")

    collection_jobs.LOG_DIR.mkdir(parents=True, exist_ok=True)
    launched_at = datetime.now(UTC)
    log_path = collection_jobs.LOG_DIR / f"collect_{launched_at.strftime('%Y%m%dT%H%M%SZ')}.log"
    log_path.touch()
    _task = asyncio.create_task(_run_steps(build_steps(request), log_path, request.cantons))
    return log_path
