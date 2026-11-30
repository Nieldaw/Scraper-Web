from pydantic import BaseModel, ConfigDict, Field

from immo_ne_collector.config import get_settings
from immo_ne_collector.scrapers.base import BaseScraper
from immo_ne_collector.services.normalization import (
    ImageFetcher,
    NormalizedListing,
    complete_address_with_ocr,
    normalize_raw_listing,
)


class CollectionBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    collected_count: int
    listings: list[NormalizedListing] = Field(default_factory=list)


async def collect_and_normalize(scraper: BaseScraper) -> CollectionBatch:
    raw_listings = await scraper.collect_safe()
    normalized_listings = [normalize_raw_listing(listing) for listing in raw_listings]
    return CollectionBatch(
        source=scraper.source,
        collected_count=len(normalized_listings),
        listings=normalized_listings,
    )


async def apply_ocr_address_completion(
    batch: CollectionBatch,
    *,
    enabled: bool | None = None,
    fetch_image: ImageFetcher | None = None,
) -> tuple[CollectionBatch, int]:
    """OCR des photos pour les annonces sans adresse (si ``OCR_ENABLED``).

    À appeler après le filtrage canton/vente (inutile de lire les photos d'annonces rejetées).
    Retourne le lot et le nombre d'adresses trouvées.
    """
    settings = get_settings()
    if not (settings.ocr_enabled if enabled is None else enabled):
        return batch, 0
    completed: list[NormalizedListing] = []
    found = 0
    for listing in batch.listings:
        updated = await complete_address_with_ocr(
            listing,
            lang=settings.ocr_lang,
            max_images=settings.ocr_max_images,
            fetch_image=fetch_image,
        )
        found += updated is not listing
        completed.append(updated)
    return batch.model_copy(update={"listings": completed}), found
