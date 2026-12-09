"""Formulaire de collecte (page Configuration) : validation, arguments, suivi des runs.

Le lancement lui-même (scrapers natifs ou Apify selon la source) est fait par
``services/scraping_manager.py``. Ici : validation du formulaire, ligne de commande du job natif
(`python -m immo_ne_collector.jobs.daily_collect`, arguments en liste, sans shell) et
consignation d'un sous-processus mort sans avoir enregistré son run.
"""

import asyncio
import sys
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from immo_ne_collector.db import AsyncSessionLocal
from immo_ne_collector.models import DailyRun
from immo_ne_collector.services.source_config import ROMANDY_CANTONS

ROOT = Path(__file__).resolve().parents[3]
LOG_DIR = ROOT / "data" / "logs"

# Sources activables depuis l'interface. Homegate/ImmoScout24 passent par Apify (leur accès direct
# est bloqué par une protection anti-bot, qu'on ne contourne pas) : voir scraping_manager.
ENABLED_SOURCES: dict[str, str] = {
    "anibis": "Anibis",
    "lookmove": "Lookmove",
    "realadvisor": "RealAdvisor",
    "immostreet": "Immostreet",
    "dreamo": "Dreamo",
    "urbanhome": "Urbanhome",
    "aclado": "Aclado (commercial)",
    "homegate": "Homegate",
    "immoscout": "ImmoScout24",
    "comparis": "Comparis",
    "properstar": "Properstar",
}
# Notes affichées sous le nom de la source dans la page Configuration.
_APIFY_NOTE = (
    "Collectée via Apify (service payant) : « Annonces max » par canton, 20 si vide, 100 au plus. "
    "Coût visible dans « Coûts Apify »."
)
SOURCE_NOTES: dict[str, str] = {
    "homegate": _APIFY_NOTE,
    "immoscout": _APIFY_NOTE,
    "realadvisor": "Scraper natif, gratuit. Pages publiques autorisées par robots.txt : 1re page "
    "du canton, des appartements et des maisons (≈ 70 annonces par canton), quel que soit "
    "« Pages ».",
    "immostreet": "Scraper natif, gratuit. Portail du groupe Homegate/ImmoScout24 : mêmes "
    "annonces, sans passer par Apify (appartements + maisons, 20 annonces par page).",
    "dreamo": "Scraper natif, gratuit. Appartements + maisons à vendre par canton, 19 annonces "
    "par page.",
    "urbanhome": "Scraper natif, gratuit. Logements à vendre par canton, 18 annonces par page.",
    "aclado": "Scraper natif, gratuit. Immobilier commercial à vendre (bureaux, commerces, "
    "restauration, terrains) : 20 fiches au plus par canton, quel que soit « Pages ».",
    "acheter_louer": "Indisponible : protection anti-bot Cloudflare (HTTP 403 + challenge) dès "
    "la première requête, bien que robots.txt soit permissif.",
    "newhome": "Indisponible : protection anti-bot Cloudflare (HTTP 403 + challenge) dès la "
    "première requête. Pas d'acteur Apify configuré.",
    "immobilier_ch": "Indisponible : le site renvoie un challenge anti-bot (AWS WAF) aux robots "
    "qui s'identifient honnêtement. Utilisez l'import manuel d'une page enregistrée ci-dessous.",
    "comparis": "En test via Apify (acteur memo23/comparis-ch-scraper, ≈ 0.001 $ par annonce + "
    "0.05 $ par lancement) : « Annonces max » par canton, 20 si vide. Comparis bloque l'accès "
    "direct (DataDome). Coût comparé aux autres sites dans « Coûts Apify ».",
    "properstar": "Collectée via Apify (acteur memo23/properstar-leads-scraper, ≈ 0.0008 $ par "
    "annonce + 0.005 $ par lancement) : « Annonces max » par canton, 20 si vide. Portail qui "
    "reprend des annonces d'agences : beaucoup de doublons attendus. Adresse gardée seulement "
    "si l'agence la publie. Properstar bloque l'accès direct (pare-feu Azure).",
}
# Sources connues mais non lançables depuis l'interface (raison dans SOURCE_NOTES).
DISABLED_SOURCES: dict[str, str] = {
    "immobilier_ch": "Immobilier.ch",
    "newhome": "Newhome",
    "acheter_louer": "Acheter-Louer",
}
MAX_PAGES_UI = 5
MAX_LISTINGS_UI = 500
MAX_DETAILS_UI = 100
STALE_AFTER = timedelta(hours=2)
LOG_TAIL_CHARS = 1500

class CollectionBusyError(RuntimeError):
    pass


@dataclass(frozen=True)
class CollectionRequest:
    sources: list[str]
    cantons: list[str]
    max_pages: int = 1
    max_listings: int | None = None
    enrich_details: bool = True
    max_details: int = 30
    # Après la collecte, relire les fiches de tous les biens (scripts/daily_update.py).
    refresh_after: bool = False


def _parse_int(value: str | None, *, label: str, minimum: int, maximum: int) -> int | None:
    if value is None or not value.strip():
        return None
    try:
        number = int(value.strip())
    except ValueError as exc:
        raise ValueError(f"{label} : nombre entier attendu.") from exc
    if not minimum <= number <= maximum:
        raise ValueError(f"{label} : valeur comprise entre {minimum} et {maximum} attendue.")
    return number


def validate_request(
    *,
    sources: list[str],
    cantons: list[str],
    max_pages: str | None,
    max_listings: str | None,
    enrich_details: bool,
    max_details: str | None,
) -> CollectionRequest:
    """Valide les valeurs du formulaire. Lève ValueError (message affichable en français)."""
    chosen_sources = [s for s in dict.fromkeys(x.strip().lower() for x in sources) if s]
    if not chosen_sources:
        raise ValueError("Choisissez au moins une source.")
    unknown = [s for s in chosen_sources if s not in ENABLED_SOURCES]
    if unknown:
        raise ValueError(f"Source non disponible : {', '.join(unknown)}.")

    chosen_cantons = [c for c in dict.fromkeys(x.strip().upper() for x in cantons) if c]
    if not chosen_cantons:
        raise ValueError("Choisissez au moins un canton.")
    bad = [c for c in chosen_cantons if c not in ROMANDY_CANTONS]
    if bad:
        raise ValueError(
            f"Canton inconnu : {', '.join(bad)} (valeurs acceptées : {', '.join(ROMANDY_CANTONS)})."
        )

    return CollectionRequest(
        sources=chosen_sources,
        cantons=chosen_cantons,
        max_pages=_parse_int(max_pages, label="Pages", minimum=1, maximum=MAX_PAGES_UI) or 1,
        max_listings=_parse_int(
            max_listings, label="Annonces max", minimum=1, maximum=MAX_LISTINGS_UI
        ),
        enrich_details=enrich_details,
        max_details=_parse_int(max_details, label="Fiches max", minimum=1, maximum=MAX_DETAILS_UI)
        or 30,
    )


def build_argv(request: CollectionRequest) -> list[str]:
    argv = [
        sys.executable,
        "-m",
        "immo_ne_collector.jobs.daily_collect",
        "--canton",
        ",".join(request.cantons),
        "--sources",
        ",".join(request.sources),
        "--max-pages",
        str(request.max_pages),
        "--max-details",
        str(request.max_details),
    ]
    if request.max_listings is not None:
        argv += ["--max-listings", str(request.max_listings)]
    if not request.enrich_details:
        argv.append("--no-enrich-details")
    return argv


async def running_collection(session: AsyncSession) -> DailyRun | None:
    """Collecte en cours (RUNNING, démarrée il y a moins de 2 h), sinon None."""
    since = datetime.now(UTC) - STALE_AFTER
    result = await session.execute(
        select(DailyRun)
        .where(DailyRun.status == "RUNNING", DailyRun.started_at >= since)
        .order_by(DailyRun.started_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


def _tail(path: Path) -> str:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "(journal illisible)"
    return text[-LOG_TAIL_CHARS:].strip() or "(aucune sortie)"


async def _watch(
    process: asyncio.subprocess.Process, log_path: Path, launched_at: datetime
) -> None:
    """Si le sous-processus échoue sans avoir enregistré de run, on le consigne en base."""
    code = await process.wait()
    if code == 0:
        return
    message = f"Le processus de collecte s'est terminé avec le code {code}.\n{_tail(log_path)}"
    async with AsyncSessionLocal() as session:
        run = (
            await session.execute(
                select(DailyRun)
                .where(DailyRun.started_at >= launched_at - timedelta(seconds=5))
                .order_by(DailyRun.started_at.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
        if run is None:
            run = DailyRun(started_at=launched_at, stats={})
            session.add(run)
        elif run.status != "RUNNING":
            return  # le job a lui-même consigné son résultat (PARTIAL, FAILED…) avec ses détails
        run.status = "FAILED"
        run.finished_at = datetime.now(UTC)
        run.error = f"{message}\nJournal : {log_path.relative_to(ROOT)}"
        await session.commit()
