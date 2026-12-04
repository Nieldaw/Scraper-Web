"""Dreamo.ch : pages de résultats ``/fr/recherche/achat/<appartement|maison>-canton-<x>[?page=N]``.

Site public (groupe Immomig), robots.txt permissif pour les recherches ; répond normalement à
un robot identifié. La pagination « officielle » passe par ``/fr/a/o/search/list`` (AJAX),
**interdit** par robots.txt (``Disallow: /*/a/``) : on utilise ``?page=N`` sur l'URL de
recherche, autorisé et qui renvoie bien la page suivante (19 annonces par page).

Chaque page contient :
- un JSON-LD ``CollectionPage`` → ``ItemList`` (URL des annonces, dans l'ordre) ;
- une carte ``article.box_object_item[data-object-id]`` par annonce : catégorie, titre
  (« Appartement de 2.5 pièces en vente à Couvet - 76 m² »), prix, adresse
  (« Rue du Nessert 5, 2108 Couvet » ou « 2000 Neuchâtel » seul), étage, disponibilité.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from immo_ne_collector.scrapers.base import BaseScraper, RawListing
from immo_ne_collector.scrapers.listing_text import (
    find_area,
    find_rooms,
    property_family,
    split_location,
)
from immo_ne_collector.services.source_config import infer_detected_canton

BASE_URL = "https://www.dreamo.ch"
PAGE_SIZE = 19
_DETAIL_RE = re.compile(r"/(?:fr|de|en|it)/o/(?P<offer>[a-z]+)-(?P<slug>[a-z0-9-]+)-(?P<id>\d{5,})")
_SALE = {"acheter", "kaufen", "buy", "comprare"}
_RENT = {"louer", "mieten", "rent", "affittare"}
_PRICE_RE = re.compile(r"CHF\s*([\d'’ ]+)")


class DreamoParseError(RuntimeError):
    pass


def count_cards(html_text: str) -> int:
    return len(re.findall(r'class="[^"]*\bbox_object_item\b[^"]*"[^>]*data-object-id=', html_text))


def _price(text: str) -> str | None:
    match = _PRICE_RE.search(text.replace("\xa0", " "))
    if not match:
        return None
    digits = re.sub(r"[^\d]", "", match.group(1))
    return f"CHF {digits}" if digits and int(digits) > 0 else None


class DreamoCachedHtmlScraper(BaseScraper):
    source = "dreamo"

    def __init__(self, *, html_path: Path, source: str | None = None) -> None:
        self.html_path = Path(html_path)
        if source:
            self.source = source
        super().__init__()

    async def collect(self) -> list[RawListing]:
        if not self.html_path.exists():
            raise DreamoParseError(f"Cached HTML file not found: {self.html_path}")
        return self.parse_html(self.html_path.read_text(encoding="utf-8", errors="replace"))

    def parse_html(self, html_text: str) -> list[RawListing]:
        soup = BeautifulSoup(html_text, "html.parser")
        cards = soup.select("article.box_object_item[data-object-id]")
        if not cards:
            heading = soup.select_one("h1")
            if heading is not None and "résultat" in heading.get_text(" ", strip=True).lower():
                return []  # recherche sans résultat ou au-delà de la dernière page
            raise DreamoParseError("No Dreamo result card (article.box_object_item) found.")
        fetched_at = datetime.now(UTC)
        listings = []
        for index, card in enumerate(cards, start=1):
            listing = self._from_card(card, index, fetched_at)
            if listing is not None:
                listings.append(listing)
        return listings

    def _from_card(self, card, index: int, fetched_at: datetime) -> RawListing | None:
        link = card.select_one("a.object_title_link[href]")
        if link is None:
            return None
        url = urljoin(BASE_URL, link["href"].split("?")[0])
        match = _DETAIL_RE.search(urlparse(url).path)
        if match is None:
            return None
        title = link.get_text(" ", strip=True)
        category = card.select_one(".object_category")
        category_text = category.get_text(" ", strip=True) if category else None
        price_node = card.select_one(".price span")
        price_text = price_node.get_text(" ", strip=True) if price_node else ""
        address = card.select_one(".adress")
        address_text = address.get_text(" ", strip=True) if address else None
        street, postal_code, city = split_location(address_text)
        floor = card.select_one(".caract_floor .value")
        offer = match.group("offer")
        detected_canton, detected_reason = infer_detected_canton(
            url=urlparse(url).path, city=city, postal_code=postal_code
        )
        rooms = find_rooms(title)
        area = find_area(title)
        price = _price(price_text)
        return RawListing(
            source=self.source,
            source_listing_id=card.get("data-object-id") or match.group("id"),
            url=url,
            title=title or None,
            property_type=property_family(None, category_text or title),
            price_raw=price,
            rooms_raw=f"{rooms} pièces" if rooms else None,
            living_area_raw=f"{area} m²" if area else None,
            # Rue seulement si elle est indiquée ; jamais le NPA seul (règle SITN).
            address_raw=street,
            city_raw=city,
            postal_code_raw=postal_code,
            description_raw=None,
            raw_data={
                "parser": "dreamo_html",
                "fixture_or_cache_path": str(self.html_path),
                "card_index": index,
                "transaction_type": "sale"
                if offer in _SALE
                else "rent"
                if offer in _RENT
                else "unknown",
                "detected_canton": detected_canton,
                "detected_canton_reason": detected_reason,
                "property_subtype": category_text,
                "location_text": address_text,
                "floor_text": floor.get_text(" ", strip=True) if floor else None,
                "price_on_request": price is None,
                "source_reason": "result_card",
            },
            fetched_at=fetched_at,
        )


__all__ = ["BASE_URL", "PAGE_SIZE", "DreamoCachedHtmlScraper", "DreamoParseError", "count_cards"]
