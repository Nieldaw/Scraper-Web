"""Gestionnaire unique des collectes lancées depuis l'interface (bouton « Lancer la collecte »).

L'utilisateur coche des sources ; le gestionnaire choisit le moyen de collecte de chacune :

- **Anibis, Lookmove** → scrapers natifs (``python -m immo_ne_collector.jobs.daily_collect``) ;
- **Homegate, ImmoScout24** → acteur Apify (``scripts/collect_apify_to_db.py --platform …``).
  Leur accès direct est bloqué par une protection anti-bot ; on ne la contourne pas, on passe
  par Apify (service payant, coût enregistré dans ``apify_usage``).

Les étapes tournent l'une après l'autre dans des sous-processus (arguments en liste, sans shell)
pour ne pas bloquer le serveur web, et écrivent dans un même journal ``data/logs/collect_*.log``.
Chaque étape inscrit son propre run dans ``daily_runs`` (page « Collectes »). Une seule collecte
à la fois. Une étape en échec n'empêche pas la suivante (les sources sont indépendantes).
À la fin, un résumé des nouveaux biens par canton part à l'adresse de notification de
« Mon compte », si elle est renseignée (services/notifications.py).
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
    CollectionBusyError,
    CollectionRequest,
    build_argv,
    running_collection,
)

NATIVE_SOURCES = ("anibis", "lookmove")
APIFY_SOURCES = ("homegate", "immoscout")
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
            f"Homegate et ImmoScout24 passent par Apify, qui n'est pas prêt : {problem}. "
            "Décochez ces sources ou configurez Apify."
        )


def is_busy() -> bool:
    return _task is not None and not _task.done()


async def collection_in_progress(session: AsyncSession) -> bool:
    return is_busy() or await running_collection(session) is not None


async def _notify(log_path: Path, since: datetime, cantons: list[str]) -> None:
    """Résumé par e-mail à l'adresse de notification (« Mon compte »), consigné dans le journal."""
    from immo_ne_collector.services.notifications import notify_after_collection

    try:
        async with AsyncSessionLocal() as session:
            result = await notify_after_collection(session, since, cantons=cantons)
        line = f"Notification : {result.reason}" + (
            f" ({result.subject})" if result.subject else ""
        )
        if result.detail:
            line += f" – {result.detail}"
    except Exception as exc:  # la collecte est faite : une notification ratée ne doit rien casser
        line = f"Notification impossible : {type(exc).__name__}: {exc}"
    with log_path.open("a", encoding="utf-8") as log_file:
        log_file.write(f"\n{line}\n")


async def _run_steps(steps: list[Step], log_path: Path, cantons: list[str] | None = None) -> None:
    since = datetime.now(UTC)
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
    await _notify(log_path, since, cantons or [])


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
