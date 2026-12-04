"""Immostreet.ch : pages de résultats ``/fr/acheter/<appartement|maison>/canton-<x>[?pageNum=N]``.

Immostreet est un portail satellite du groupe SMG : ses annonces sont celles de **Homegate** et
d'**ImmoScout24** (mêmes identifiants, photos ``media2.homegate.ch``, lien de chaque carte vers
``homegate.ch/acheter/<id>`` ou ``immoscout24.ch/acheter/<id>``). Le site est public, son
robots.txt n'interdit que ``/wp-admin/`` et il répond normalement à un robot identifié : aucune
protection n'est contournée. L'URL enregistrée est le lien canonique Homegate/ImmoScout24 (sans
paramètres de suivi), ce qui permet le rapprochement avec les annonces Homegate collectées via
Apify.

Chaque carte (``div.item.grid``, 20 par page) contient :
- un JSON ``data-bookmark-data`` : lien, prix, NPA, localité, ``headline`` (la rue) ;
- le titre (``h2.title``, tronqué ; complet dans le ``alt`` des photos) ;
- ``ul.results-attributes`` : type d'objet, pièces, surface habitable.
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from immo_ne_collector.scrapers.base import BaseScraper, RawListing
from immo_ne_collector.scrapers.listing_text import find_area, find_rooms, property_family
from immo_ne_collector.services.source_config import infer_detected_canton

BASE_URL = "https://www.immostreet.ch"
PAGE_SIZE = 20
_LINK_RE = re.compile(
    r"^https?://(?:www\.)?(?P<host>homegate\.ch|immoscout24\.ch)/(?P<offer>acheter|louer|kaufen|"
    r"mieten|buy|rent)/(?P<id>\d{5,})"
)
_SALE = {"acheter", "kaufen", "buy"}
_RENT = {"louer", "mieten", "rent"}


class ImmostreetParseError(RuntimeError):
    pass


def count_cards(html_text: str) -> int:
    return html_text.count("data-bookmark-data=")


def _bookmark(card) -> dict:
    node = card.select_one("[data-bookmark-data]")
    if node is None:
        return {}
    try:
        data = json.loads(node["data-bookmark-data"])
    except (json.JSONDecodeError, TypeError):
        return {}
    return data if isinstance(data, dict) else {}


def _strip_prefix(value: object, prefix: str) -> str | None:
    text = str(value or "").strip()
    if text.startswith(prefix):
        text = text[len(prefix) :]
    return text or None


def _attributes(card) -> dict[str, str]:
    attrs: dict[str, str] = {}
    for item in card.select("ul.results-attributes li"):
        key = item.select_one(".key")
        value = item.select_one(".value")
        if key is not None and value is not None:
            attrs[key.get_text(" ", strip=True).lower()] = " ".join(
                value.get_text(" ", strip=True).split()
            )
    return attrs


def _title(card) -> str | None:
    heading = card.select_one("h2.title")
    text = heading.get_text(" ", strip=True) if heading is not None else ""
    if text and not text.endswith("…"):
        return text
    image = card.select_one(".results-gallery img[alt]")
    if image is not None:
        full = re.sub(r"\s+\d+$", "", image["alt"].strip())  # « … | Lot N 1 » → numéro de photo
        if full:
            return full
    return text.rstrip("…").strip() or None


class ImmostreetCachedHtmlScraper(BaseScraper):
    source = "immostreet"

    def __init__(self, *, html_path: Path, source: str | None = None) -> None:
        self.html_path = Path(html_path)
        if source:
            self.source = source
        super().__init__()

    async def collect(self) -> list[RawListing]:
        if not self.html_path.exists():
            raise ImmostreetParseError(f"Cached HTML file not found: {self.html_path}")
        return self.parse_html(self.html_path.read_text(encoding="utf-8", errors="replace"))

    def parse_html(self, html_text: str) -> list[RawListing]:
        soup = BeautifulSoup(html_text, "html.parser")
        cards = [
            card
            for card in soup.select("div.item.grid")
            if len(card.select("[data-bookmark-data]")) == 1
        ]
        if not cards and "data-bookmark-data" not in html_text:
            heading = soup.select_one("h1")
            if heading is not None and heading.get_text(strip=True):
                return []  # page de résultats vide (au-delà de la dernière page)
            raise ImmostreetParseError("No Immostreet result card (div.item.grid) found.")
        fetched_at = datetime.now(UTC)
        listings: list[RawListing] = []
        for index, card in enumerate(cards, start=1):
            listing = self._from_card(card, index, fetched_at)
            if listing is not None:
                listings.append(listing)
        return listings

    def _from_card(self, card, index: int, fetched_at: datetime) -> RawListing | None:
        data = _bookmark(card)
        link = _strip_prefix(data.get("link"), "href:")
        match = _LINK_RE.match(link or "")
        if match is None:
            return None
        url = f"https://www.{match.group('host')}/{match.group('offer')}/{match.group('id')}"
        offer = match.group("offer")
        attrs = _attributes(card)
        object_types = attrs.get("type d'objet") or attrs.get("objekttyp") or ""
        first_type = object_types.split(",")[0].strip() or None
        price = data.get("price")
        street = str(data.get("headline") or "").strip() or None
        postal_code = str(data.get("zip") or "").strip() or None
        city = str(data.get("city") or "").strip() or None
        rooms = find_rooms(f"{attrs.get('pièces', '')} pièces") if attrs.get("pièces") else None
        area = find_area(attrs.get("surf. habitable", "").replace(" 2", "²"))
        location = card.select_one(".location")
        detected_canton, detected_reason = infer_detected_canton(
            url=urlparse(url).path, city=city, postal_code=postal_code
        )
        return RawListing(
            source=self.source,
            source_listing_id=match.group("id"),
            url=url,
            title=_title(card),
            property_type=property_family(None, first_type),
            price_raw=f"CHF {int(price)}" if isinstance(price, int | float) and price > 0 else None,
            rooms_raw=f"{rooms} pièces" if rooms else None,
            living_area_raw=f"{area} m²" if area else None,
            # « headline » = rue (+ numéro) ; jamais le NPA seul (règle SITN).
            address_raw=street if street and re.search(r"[A-Za-zÀ-ÿ]{3,}", street) else None,
            city_raw=city,
            postal_code_raw=postal_code,
            description_raw=None,
            raw_data={
                "parser": "immostreet_html",
                "fixture_or_cache_path": str(self.html_path),
                "card_index": index,
                "transaction_type": "sale"
                if offer in _SALE
                else "rent"
                if offer in _RENT
                else "unknown",
                "detected_canton": detected_canton,
                "detected_canton_reason": detected_reason,
                "origin_platform": "homegate"
                if match.group("host") == "homegate.ch"
                else "immoscout",
                "object_types_text": object_types or None,
                "location_text": location.get_text(" ", strip=True) if location else None,
                "image_url": _strip_prefix(data.get("thumbnail"), "src:"),
                "price_on_request": price in (None, 0),
                "source_reason": "bookmark_json_and_card",
            },
            fetched_at=fetched_at,
        )


__all__ = [
    "BASE_URL",
    "PAGE_SIZE",
    "ImmostreetCachedHtmlScraper",
    "ImmostreetParseError",
    "count_cards",
]
