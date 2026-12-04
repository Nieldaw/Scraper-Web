"""Import des annonces récupérées par un acteur Apify dans ``source_listings``.

Chaîne identique aux scrapers : item Apify → ``RawListing`` → normalisation → filtrage strict
(canton + vente) → OCR facultatif → ``persist_collection_batch`` (upsert ``source_listings`` et
rattachement/déduplication permissive vers ``properties``).

Les noms de champs varient d'un acteur à l'autre : ``apify_item_to_raw_listing`` essaie plusieurs
clés usuelles (``price``/``sellingPrice``, ``zip``/``postalCode``…). Un item sans URL est ignoré ;
une offre qui n'est pas clairement une vente est rejetée par le filtre strict.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from immo_ne_collector.models import ApifyUsage
from immo_ne_collector.scrapers.base import RawListing
from immo_ne_collector.services.anibis_filters import (
    canonical_transaction_type,
    filter_collection_batch,
)
from immo_ne_collector.services.collection import CollectionBatch, apply_ocr_address_completion
from immo_ne_collector.services.comparis_items import flatten_comparis_item, is_comparis_item
from immo_ne_collector.services.images import valid_http_url
from immo_ne_collector.services.normalization import normalize_raw_listing
from immo_ne_collector.services.persistence import PersistenceResult, persist_collection_batch

logger = logging.getLogger(__name__)

DEFAULT_SOURCE = "homegate_apify"
MAX_ITEMS_CAP = 100  # pas de collecte de masse

_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")
_SALE_URL_TOKENS = ("/acheter/", "/kaufen/", "/buy/", "/comprare/", "/a-vendre/")
_RENT_URL_TOKENS = ("/louer/", "/mieten/", "/rent/", "/affittare/", "/a-louer/")


def _get(item: Mapping[str, Any], path: str) -> Any:
    value: Any = item
    for part in path.split("."):
        if not isinstance(value, Mapping):
            return None
        value = value.get(part)
    return value


def _first(item: Mapping[str, Any], *paths: str) -> Any:
    for path in paths:
        value = _get(item, path)
        if value not in (None, "", [], {}):
            return value
    return None


def _text(value: Any) -> str | None:
    if value is None or isinstance(value, (dict, list)):
        return None
    text = str(value).strip()
    return text or None


def _number_text(value: Any) -> str | None:
    """Prix/pièces/surface : les nombres JSON sont gardés tels quels (« 850000 », « 4.5 »)."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        try:
            return format(Decimal(str(value)).normalize(), "f")
        except InvalidOperation:
            return None
    return _text(value)


def _address(item: Mapping[str, Any]) -> str | None:
    value = _first(item, "address", "location.address", "streetAddress", "street")
    if isinstance(value, Mapping):
        street = _text(_first(value, "street", "streetAddress", "line1"))
        number = _text(_first(value, "streetNumber", "houseNumber"))
        return " ".join(part for part in (street, number) if part) or None
    return _text(value)


def _transaction_type(item: Mapping[str, Any], url: str) -> str:
    declared = canonical_transaction_type(
        _first(item, "offerType", "offer", "transactionType", "dealType", "listingType")
    )
    if declared != "unknown":
        return declared
    lowered = url.lower()
    if any(token in lowered for token in _SALE_URL_TOKENS):
        return "sale"
    if any(token in lowered for token in _RENT_URL_TOKENS):
        return "rent"
    return "unknown"


def _image_urls(item: Mapping[str, Any]) -> list[str]:
    values = _first(item, "images", "imageUrls", "photos", "pictures", "media.images")
    if isinstance(values, str):
        values = [values]
    if not isinstance(values, list):
        values = [_first(item, "image", "imageUrl", "thumbnail", "mainImage")]
    urls: list[str] = []
    for value in values:
        if isinstance(value, Mapping):
            value = _first(value, "url", "src", "href")
        url = valid_http_url(value)
        if url and url not in urls:
            urls.append(url)
    return urls[:20]


def _agency(item: Mapping[str, Any]) -> tuple[str | None, str | None]:
    """Nom et e-mail de l'agence, uniquement s'ils figurent dans l'annonce publique."""
    name = _first(
        item, "agency.name", "agencyName", "lister.name", "seller.name", "advertiser.name",
        "contact.company", "agency", "seller",
    )  # fmt: skip
    email = _text(
        _first(
            item,
            "agency.email",
            "agencyEmail",
            "lister.email",
            "seller.email",
            "advertiser.email",
            "contact.email",
            "contactEmail",
            "email",
        )  # fmt: skip
    )
    if email and not _EMAIL_RE.match(email):
        email = None
    return _text(name), email


def apify_item_to_raw_listing(
    item: Mapping[str, Any], *, source: str = DEFAULT_SOURCE, assume_sale: bool = False
) -> RawListing | None:
    """Convertit un item du dataset Apify. ``None`` si l'item n'a pas d'URL exploitable.

    ``assume_sale`` : l'acteur a été lancé sur une recherche **vente** ; un item sans type
    d'offre exploitable est alors une vente (une location explicite reste une location).
    """
    if is_comparis_item(item):  # état de page imbriqué (ad, basicInfo…), voir comparis_items
        item = flatten_comparis_item(item)
    url = valid_http_url(_first(item, "url", "link", "detailUrl", "listingUrl", "href"))
    if not url:
        return None
    images = _image_urls(item)
    agency_name, agency_email = _agency(item)
    transaction_type = _transaction_type(item, url)
    raw_data: dict[str, Any] = {
        "collector": "apify",
        "transaction_type": transaction_type,
        "apify_item": dict(item),
    }
    if price_on_request := (item.get("comparis") or {}).get("priceText"):
        if not item.get("price"):
            raw_data["price_on_request"] = True
            raw_data["price_text"] = price_on_request
    if transaction_type == "unknown" and assume_sale:
        raw_data["transaction_type"] = "sale"
        raw_data["transaction_type_reason"] = "sale_search_start_url"
    if images:
        raw_data["images"] = images
    if agency_name:
        raw_data["agency_name"] = agency_name
    if agency_email:
        raw_data["agency_email"] = agency_email
    price_unit = str(_first(item, "priceUnit", "pricePeriod", "price.unit") or "").lower()
    if any(token in price_unit for token in ("month", "mois", "monat")):
        raw_data["detail_price_is_rent"] = True
    listing_id = _text(_first(item, "id", "listingId", "adId", "externalId"))
    return RawListing(
        source=source,
        source_listing_id=listing_id,
        url=url,
        title=_text(_first(item, "title", "name", "headline")),
        property_type=_text(_first(item, "propertyType", "objectType", "category", "type")),
        price_raw=_number_text(
            _first(item, "price", "sellingPrice", "prices.buy.price", "priceValue")
        ),
        rooms_raw=_number_text(_first(item, "rooms", "numberOfRooms", "roomCount")),
        living_area_raw=_number_text(
            _first(item, "livingArea", "livingSpace", "surfaceLiving", "surface", "area")
        ),
        address_raw=_address(item),
        city_raw=_text(_first(item, "city", "locality", "address.locality", "location.city")),
        postal_code_raw=_text(
            _first(item, "zip", "zipCode", "postalCode", "address.postalCode", "location.zip")
        ),
        description_raw=_text(_first(item, "description", "text", "descriptionText")),
        raw_data=raw_data,
    )


@dataclass
class ApifyImportReport:
    canton: str
    received: int = 0
    without_url: int = 0
    kept: int = 0
    excluded_canton: int = 0
    excluded_not_sale: int = 0
    ocr_addresses: int = 0
    persistence: PersistenceResult | None = None
    errors: list[str] = field(default_factory=list)


def build_apify_batch(
    items: Iterable[Mapping[str, Any]],
    *,
    canton: str,
    source: str = DEFAULT_SOURCE,
    max_items: int = MAX_ITEMS_CAP,
    assume_sale: bool = False,
) -> tuple[CollectionBatch, ApifyImportReport]:
    """Items Apify → lot normalisé et filtré (canton strict, ventes uniquement)."""
    report = ApifyImportReport(canton=canton)
    normalized = []
    for item in items:
        if report.received >= min(max_items, MAX_ITEMS_CAP):
            break
        report.received += 1
        raw = apify_item_to_raw_listing(item, source=source, assume_sale=assume_sale)
        if raw is None:
            report.without_url += 1
            continue
        normalized.append(normalize_raw_listing(raw))
    batch = CollectionBatch(source=source, collected_count=len(normalized), listings=normalized)
    filtered, stats = filter_collection_batch(
        batch, max_listings=None, transaction_type="sale", canton=canton
    )
    report.excluded_canton = stats.excluded_canton_count
    report.excluded_not_sale = stats.kept_canton_count - len(filtered.listings)
    report.kept = len(filtered.listings)
    return filtered, report


async def import_apify_items(
    items: Iterable[Mapping[str, Any]],
    *,
    canton: str,
    session: AsyncSession | None = None,
    source: str = DEFAULT_SOURCE,
    max_items: int = MAX_ITEMS_CAP,
    dry_run: bool = False,
    assume_sale: bool = False,
) -> ApifyImportReport:
    """Normalise, filtre et enregistre les items (``dry_run`` : rien n'est écrit)."""
    batch, report = build_apify_batch(
        items, canton=canton, source=source, max_items=max_items, assume_sale=assume_sale
    )
    if dry_run or not batch.listings:
        return report
    batch, report.ocr_addresses = await apply_ocr_address_completion(batch)
    report.persistence = await persist_collection_batch(batch, session)
    report.errors.extend(report.persistence.errors)
    return report


def _run_field(run: Any, *names: str) -> Any:
    for name in names:
        value = run.get(name) if isinstance(run, Mapping) else getattr(run, name, None)
        if value is not None:
            return value
    return None


def apify_usage_from_run(
    run: Any, actor_id: str, *, platform: str | None = None, items: int | None = None
) -> ApifyUsage:
    """Ligne ``apify_usage`` (page Coûts) à partir du run renvoyé par ``actor.call()``."""
    cost = _run_field(run, "usageTotalUsd", "usage_total_usd")
    try:
        amount = Decimal(str(cost)) if cost is not None else Decimal("0")
    except InvalidOperation:
        amount = Decimal("0")
    status = str(_run_field(run, "status") or "UNKNOWN")
    return ApifyUsage(
        actor_id=actor_id,
        cost=amount,
        status=status.split(".")[-1].upper(),
        platform=platform,
        items=items,
    )


def run_dataset_id(run: Any) -> str | None:
    value = _run_field(run, "defaultDatasetId", "default_dataset_id")
    return str(value) if value else None
