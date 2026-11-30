"""Rafraîchissement à la demande de biens choisis dans l'interface (sélection multiple).

Relit la fiche de détail de chaque annonce Anibis des biens sélectionnés, puis repasse par la
même chaîne qu'une collecte (``persist_collection_batch`` : historique, statut « Modifié »…).

Garde-fous (pas de scraping massif) : au plus ``MAX_REFRESH`` biens par clic, une requête par
seconde, cache HTML d'une heure réutilisé, arrêt immédiat si le site bloque (403/429). Les autres
sources n'ont pas de lecteur de fiche : leurs biens sont ignorés et comptés comme tels.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from immo_ne_collector.models import Property, SourceListing
from immo_ne_collector.scrapers.http_fetcher import fetch_html_to_cache
from immo_ne_collector.services.anibis_enrichment import enrich_anibis_batch
from immo_ne_collector.services.collection import CollectionBatch
from immo_ne_collector.services.normalization import NormalizedListing
from immo_ne_collector.services.persistence import persist_collection_batch

MAX_REFRESH = 20
# Sources dont on sait relire la fiche (« anibis_cached » : collecte Anibis via le cache HTML).
REFRESHABLE_PREFIX = "anibis"
# Fiches réellement relues (les autres gardent leurs valeurs : on ne les réécrit pas).
_READ_STATUSES = ("detail_page", "no_price_on_detail")


@dataclass
class RefreshReport:
    requested: int = 0
    refreshed: int = 0  # biens dont au moins une fiche a été relue
    changed: int = 0  # biens dont le titre, le prix, les pièces, la surface ou l'adresse a changé
    unsupported: int = 0  # biens sans annonce relisible (autre source)
    failed: int = 0  # fiche illisible, introuvable ou bloquée
    over_cap: int = 0
    stopped_reason: str | None = None
    warnings: list[str] = field(default_factory=list)


def _snapshot(prop: Property) -> tuple:
    return (prop.title, prop.price_chf, prop.rooms, prop.living_area_m2, prop.address_full)


def _to_normalized(listing: SourceListing) -> NormalizedListing:
    return NormalizedListing(
        source=listing.source,
        source_listing_id=listing.source_listing_id,
        url=listing.url,
        title=listing.title,
        property_type=listing.property_type,
        price_chf=listing.price_chf,
        rooms=listing.rooms,
        living_area_m2=listing.living_area_m2,
        address_full=listing.address_full,
        city=listing.city,
        postal_code=listing.postal_code,
        description=listing.description,
        raw_data=dict(listing.raw_data or {}),
        fetched_at=datetime.now(UTC),
    )


async def refresh_properties(
    session: AsyncSession,
    property_ids: Sequence[UUID],
    *,
    max_properties: int = MAX_REFRESH,
    delay_seconds: float = 1.0,
    cache_max_age_hours: float = 1.0,
    cache_dir: Path = Path("data/cache/html"),
    fetch=fetch_html_to_cache,
) -> RefreshReport:
    ids = list(dict.fromkeys(property_ids))
    report = RefreshReport(requested=len(ids))
    if len(ids) > max_properties:
        report.over_cap = len(ids) - max_properties
        ids = ids[:max_properties]
    if not ids:
        return report

    props = (
        (
            await session.execute(
                select(Property)
                .options(selectinload(Property.listings))
                .where(Property.id.in_(ids))
            )
        )
        .scalars()
        .all()
    )
    before = {p.id: _snapshot(p) for p in props}
    listings: list[NormalizedListing] = []
    owner: dict[str, UUID] = {}
    for prop in props:
        readable = [item for item in prop.listings if item.source.startswith(REFRESHABLE_PREFIX)]
        if not readable:
            report.unsupported += 1
        for item in readable:
            listings.append(_to_normalized(item))
            owner[item.url] = prop.id
    if not listings:
        return report

    batch = CollectionBatch(
        source=listings[0].source, collected_count=len(listings), listings=listings
    )
    enriched, enrichment = await enrich_anibis_batch(
        batch,
        max_details=len(listings),
        delay_seconds=delay_seconds,
        cache_max_age_hours=cache_max_age_hours,
        cache_dir=cache_dir,
        fetch=fetch,
    )
    report.stopped_reason = enrichment.stopped_reason
    report.warnings = list(enrichment.warnings)
    originals = {item.url: item.raw_data for item in listings}
    read = []
    for item in enriched.listings:
        if item.raw_data.get("price_status") not in _READ_STATUSES:
            continue
        # Garder les valeurs de la page de résultats d'origine (et non celles de la relecture).
        first = originals[item.url].get("search_page_values")
        if first is not None:
            item = item.model_copy(
                update={"raw_data": {**item.raw_data, "search_page_values": first}}
            )
        read.append(item)
    refreshed_ids = {owner[item.url] for item in read}
    report.refreshed = len(refreshed_ids)
    report.failed = len({owner[item.url] for item in listings} - refreshed_ids)
    if read:
        # La persistance identifie l'annonce par la source du lot : un lot par source d'origine.
        for source in dict.fromkeys(item.source for item in read):
            items = [item for item in read if item.source == source]
            await persist_collection_batch(
                CollectionBatch(source=source, collected_count=len(items), listings=items), session
            )
        session.expire_all()
        rows = (
            (await session.execute(select(Property).where(Property.id.in_(refreshed_ids))))
            .scalars()
            .all()
        )
        report.changed = sum(1 for p in rows if _snapshot(p) != before.get(p.id))
    return report
