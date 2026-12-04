"""Urbanhome.ch : pages de résultats ``/suchen/kaufen/wohnen/<canton>[?page=N]``.

Portail suisse indépendant (interface en allemand), robots.txt permissif hormis
``/Search/DoSearch``, ``/api/``, ``/public/`` (photos), ``/profile/`` et ``/admin/``. L'URL
par canton est l'URL canonique renvoyée par le site lui-même pour une recherche « acheter,
logement » limitée au canton (ex. ``/suchen/kaufen/wohnen/ne``). Les photos (``/public/``)
ne sont jamais téléchargées : seul leur lien est gardé.

Chaque carte ``div.liveListing[data-ad-id]`` contient : type et offre (« Haus · Kaufen »),
canton (``.province``), titre (« 4.5 Zimmer Villa »), adresse sur deux lignes (rue, puis
« NPA localité » ; la première ligne est parfois la localité seule), prix (« CHF 965'000 »),
pièces / surface (``.facts``) et annonceur (« Anbieter: … »). 18 cartes par page.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from immo_ne_collector.scrapers.base import BaseScraper, RawListing
from immo_ne_collector.scrapers.listing_text import find_area
from immo_ne_collector.services.npa_cantons import normalize_locality
from immo_ne_collector.services.source_config import infer_detected_canton

BASE_URL = "https://www.urbanhome.ch"
PAGE_SIZE = 18
_DETAIL_RE = re.compile(r"^/suchen/(?P<id>\d{5,})$")
_NPA_CITY_RE = re.compile(r"^(?P<npa>\d{4})\s+(?P<city>.+)$")
_ROOMS_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*Zimmer", re.I)
_SALE = {"kaufen", "acheter", "buy", "acquistare"}
_RENT = {"mieten", "louer", "rent", "affittare"}
# Type d'objet allemand → famille normalisée.
_TYPES = {
    "wohnung": "appartement",
    "haus": "maison",
    "grundstück": "terrain",
    "bauland": "terrain",
    "mehrfamilienhaus": "immeuble",
}


class UrbanhomeParseError(RuntimeError):
    pass


def count_cards(html_text: str) -> int:
    return html_text.count("data-ad-id=")


def _price(text: str) -> str | None:
    match = re.search(r"CHF\s*([\d'’ ]+)", text.replace("\xa0", " "))
    digits = re.sub(r"[^\d]", "", match.group(1)) if match else ""
    return f"CHF {digits}" if digits and int(digits) > 0 else None


def _rooms(card) -> str | None:
    for fact in card.select(".facts .fact"):
        text = fact.get_text(" ", strip=True)
        if "zimmer" in text.lower():
            match = re.match(r"(\d+(?:[.,]\d+)?)", text)
            if match:
                return match.group(1).replace(",", ".")
    title = card.select_one(".title")
    match = _ROOMS_RE.search(title.get_text(" ", strip=True) if title else "")
    return match.group(1).replace(",", ".") if match else None


def _area(card) -> str | None:
    for fact in card.select(".facts .fact"):
        text = fact.get_text(" ", strip=True)
        if "m²" in text or "m2" in text:
            return find_area(text if "m" in text.split()[-1] else f"{text} m²")
    return None


def _address(card) -> tuple[str | None, str | None, str | None]:
    node = card.select_one(".addr")
    lines = [line for line in (node.stripped_strings if node else []) if line]
    street = postal_code = city = None
    for line in lines:
        line = " ".join(line.split())
        match = _NPA_CITY_RE.match(line)
        if match:
            postal_code, city = match.group("npa"), match.group("city")
        elif street is None:
            street = line
    # « Fleurier / 2114 Fleurier » : la première ligne est la localité, pas une rue (règle SITN).
    if street and city and normalize_locality(street) == normalize_locality(city):
        street = None
    if street and not re.search(r"[A-Za-zÀ-ÿ]{3,}", street):
        street = None
    return street, postal_code, city


class UrbanhomeCachedHtmlScraper(BaseScraper):
    source = "urbanhome"

    def __init__(self, *, html_path: Path, source: str | None = None) -> None:
        self.html_path = Path(html_path)
        if source:
            self.source = source
        super().__init__()

    async def collect(self) -> list[RawListing]:
        if not self.html_path.exists():
            raise UrbanhomeParseError(f"Cached HTML file not found: {self.html_path}")
        return self.parse_html(self.html_path.read_text(encoding="utf-8", errors="replace"))

    def parse_html(self, html_text: str) -> list[RawListing]:
        soup = BeautifulSoup(html_text, "html.parser")
        cards = soup.select("div.liveListing[data-ad-id]")
        if not cards:
            if soup.select_one("#cards") is not None or soup.select_one(".pagehead h1"):
                return []  # recherche sans résultat ou au-delà de la dernière page
            raise UrbanhomeParseError("No Urbanhome result card (div.liveListing) found.")
        fetched_at = datetime.now(UTC)
        listings = []
        for index, card in enumerate(cards, start=1):
            listing = self._from_card(card, index, fetched_at)
            if listing is not None:
                listings.append(listing)
        return listings

    def _from_card(self, card, index: int, fetched_at: datetime) -> RawListing | None:
        link = card.select_one("a[href]")
        path = urlparse(urljoin(BASE_URL, link["href"])).path if link else ""
        match = _DETAIL_RE.match(path)
        if match is None:
            return None
        url = f"{BASE_URL}{path}"
        kind = card.select_one(".kind span")
        kind_text = kind.get_text(" ", strip=True) if kind else ""
        object_type, _, offer = (part.strip().lower() for part in kind_text.partition("·"))
        province = card.select_one(".kind .province")
        title_node = card.select_one(".title")
        image = card.select_one(".photo img")
        provider = card.select_one(".provider strong")
        price_node = card.select_one(".adcard-price-row .price")
        street, postal_code, city = _address(card)
        detected_canton, detected_reason = infer_detected_canton(
            url=path, city=city, postal_code=postal_code
        )
        rooms = _rooms(card)
        area = _area(card)
        price = _price(price_node.get_text(" ", strip=True) if price_node else "")
        title = (image.get("title") or image.get("alt") or "").strip() if image else ""
        return RawListing(
            source=self.source,
            source_listing_id=match.group("id"),
            url=url,
            title=title or (title_node.get_text(" ", strip=True) if title_node else None),
            property_type=_TYPES.get(object_type, object_type or None),
            price_raw=price,
            rooms_raw=f"{rooms} pièces" if rooms else None,
            living_area_raw=f"{area} m²" if area else None,
            address_raw=street,
            city_raw=city,
            postal_code_raw=postal_code,
            description_raw=None,
            raw_data={
                "parser": "urbanhome_html",
                "fixture_or_cache_path": str(self.html_path),
                "card_index": index,
                "transaction_type": "sale"
                if offer in _SALE
                else "rent"
                if offer in _RENT
                else "unknown",
                "detected_canton": detected_canton,
                "detected_canton_reason": detected_reason,
                "card_canton": province.get_text(strip=True) if province else None,
                "card_title": title_node.get_text(" ", strip=True) if title_node else None,
                "agency_name": provider.get_text(" ", strip=True) if provider else None,
                "image_url": urljoin(BASE_URL, image["src"])
                if image and image.get("src")
                else None,
                "price_on_request": price is None,
                "source_reason": "result_card",
            },
            fetched_at=fetched_at,
        )


__all__ = [
    "BASE_URL",
    "PAGE_SIZE",
    "UrbanhomeCachedHtmlScraper",
    "UrbanhomeParseError",
    "count_cards",
]
