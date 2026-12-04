"""Collecte automatique quotidienne, à l'heure choisie dans « Mon compte ».

Tant que l'application tourne (dans Docker, elle redémarre avec le PC), une tâche de fond
regarde chaque minute si l'heure est passée et si la collecte du jour n'a pas encore eu lieu.
Elle lance alors la même collecte que le bouton « Lancer la collecte », avec des réglages
prudents : Anibis, Lookmove, RealAdvisor, Immostreet, Dreamo, Urbanhome et Aclado (pas d'Apify, payant), toute la Romandie, 3 pages par site et canton,
puis le rafraîchissement de tous les biens existants (``scripts/daily_update.py`` : fiches Anibis
relues, 1 requête/s, arrêt sur blocage). Le Planificateur de tâches Windows n'est plus nécessaire.
Un PC éteint à l'heure prévue rattrape la collecte au démarrage, le jour même.

Le résumé par canton part ensuite par e-mail si une adresse de notification est enregistrée
(services/notifications.py, appelé par le gestionnaire de collecte).

Désactivable avec ``SCHEDULER_ENABLED=false`` (tests, développement).
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime
from zoneinfo import ZoneInfo

from immo_ne_collector.db import AsyncSessionLocal
from immo_ne_collector.services import scraping_manager
from immo_ne_collector.services.app_settings import get_app_settings
from immo_ne_collector.services.collection_jobs import CollectionBusyError, CollectionRequest
from immo_ne_collector.services.source_config import ROMANDY_CANTONS

LOCAL_TZ = ZoneInfo("Europe/Zurich")
CHECK_EVERY_SECONDS = 60
SCHEDULED_REQUEST = CollectionRequest(
    sources=list(scraping_manager.NATIVE_SOURCES),
    cantons=list(ROMANDY_CANTONS),
    max_pages=3,
    refresh_after=True,
)
logger = logging.getLogger(__name__)


def is_due(collect_time: str | None, last_run_on: date | None, now: datetime) -> bool:
    """Vrai si l'heure du jour est passée et que la collecte du jour n'a pas encore été lancée."""
    if not collect_time:
        return False
    hours, minutes = (int(part) for part in collect_time.split(":"))
    local = now.astimezone(LOCAL_TZ)
    if last_run_on == local.date():
        return False
    return (local.hour, local.minute) >= (hours, minutes)


async def run_if_due(now: datetime | None = None) -> bool:
    """Lance la collecte si elle est due ; retourne True si elle a démarré."""
    now = now or datetime.now(LOCAL_TZ)
    async with AsyncSessionLocal() as session:
        prefs = await get_app_settings(session)
        if not is_due(prefs.collect_time, prefs.last_scheduled_run_on, now):
            return False
        try:
            await scraping_manager.launch_collection(SCHEDULED_REQUEST)
        except CollectionBusyError:
            return False  # une collecte tourne déjà : on réessaie à la minute suivante
        prefs.last_scheduled_run_on = now.astimezone(LOCAL_TZ).date()
        await session.commit()
    logger.info("Collecte automatique lancée (%s).", prefs.collect_time)
    return True


async def scheduler_loop() -> None:
    while True:
        try:
            await run_if_due()
        except asyncio.CancelledError:
            raise
        except Exception:  # base indisponible au démarrage, etc. : on réessaie plus tard
            logger.exception("Planificateur : vérification impossible.")
        await asyncio.sleep(CHECK_EVERY_SECONDS)
