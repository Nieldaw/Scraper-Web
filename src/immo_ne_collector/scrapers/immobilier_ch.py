"""Immobilier.ch : pages de résultats ``/fr/acheter/appartement-maison/<canton>/page-N``.

Deux formats lus :
- **page de résultats** : JSON-LD ``ItemList`` (URL + titre de chaque annonce) complété par les
  cartes ``div.filter-item[data-id]`` (prix, type, pièces, surface, lieu, coordonnées, agence) ;
- **fiche de détail** : JSON-LD ``RealEstateListing`` (prix, pièces, NPA, localité, coordonnées,
  date de publication). Attention : ``offers.seller.address`` est l'adresse de l'**agence**,
  jamais celle du bien ; elle n'est pas utilisée comme adresse.

Accès : robots.txt permissif, mais le site est derrière AWS WAF (Bot Control). Avec l'User-Agent
honnête du projet il répond par un challenge (HTTP 202 + ``x-amzn-waf-action: challenge``) ; le
fetcher s'arrête alors (pas de contournement). Le parseur sert aussi à l'import manuel d'une page
enregistrée depuis le navigateur (page Configuration).
"""

from __future__ import annotations

import json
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

BASE_URL = "https://www.immobilier.ch"
PAGE_SIZE = 24
LISTING_PATH_RE = re.compile(
    r"^/(?:fr|de|en)/(?P<offer>acheter|louer|kaufen|mieten|buy|rent)/(?P<type>[a-z-]+)/"
    r"(?P<canton>[a-z-]+)/(?P<commune>[a-z0-9-]+)/(?P<agency>[a-z0-9-]+)/"
    r"(?P<slug>[a-z0-9-]+)-(?P<id>\d{5,})/?$"
)
_SALE_OFFERS = {"acheter", "kaufen", "buy"}
_RENT_OFFERS = {"louer", "mieten", "rent"}


class ImmobilierChParseError(RuntimeError):
    pass


def listing_path_match(href: str) -> re.Match[str] | None:
    return LISTING_PATH_RE.match(urlparse(href).path)


def _jsonld_nodes(soup: BeautifulSoup) -> list[dict]:
    nodes: list[dict] = []
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            payload = json.loads(script.string or "", strict=False)
        except (json.JSONDecodeError, TypeError):
            continue
        for node in payload if isinstance(payload, list) else [payload]:
            if isinstance(node, dict):
                nodes.append(node)
    return nodes


def _offer_type(offer: str) -> str:
    if offer in _SALE_OFFERS:
        return "sale"
    if offer in _RENT_OFFERS:
        return "rent"
    return "unknown"


def _text(node) -> str | None:
    if node is None:
        return None
    cleaned = " ".join(node.get_text(" ", strip=True).split())
    return cleaned or None


def count_cards(html_text: str) -> int:
    """Nombre de cartes d'annonces sur une page de résultats (arrêt de pagination)."""
    return len(re.findall(r'<div id="filter-item-\d+"', html_text))


class ImmobilierChCachedHtmlScraper(BaseScraper):
    source = "immobilier_ch"

    def __init__(self, *, html_path: Path, source: str | None = None) -> None:
        self.html_path = Path(html_path)
        if source:
            self.source = source
        super().__init__()

    async def collect(self) -> list[RawListing]:
        if not self.html_path.exists():
            raise ImmobilierChParseError(f"Cached HTML file not found: {self.html_path}")
        return self.parse_html(self.html_path.read_text(encoding="utf-8", errors="replace"))

    def parse_html(self, html_text: str) -> list[RawListing]:
        soup = BeautifulSoup(html_text, "html.parser")
        nodes = _jsonld_nodes(soup)
        fetched_at = datetime.now(UTC)

        detail = next((n for n in nodes if n.get("@type") == "RealEstateListing"), None)
        if detail is not None:
            listing = self._from_detail(detail, fetched_at)
            if listing is not None:
                return [listing]

        names: dict[str, str] = {}
        for node in nodes:
            if node.get("@type") == "ItemList":
                for item in node.get("itemListElement") or []:
                    if isinstance(item, dict) and item.get("url"):
                        names[urljoin(BASE_URL, item["url"])] = str(item.get("name") or "")

        cards: dict[str, object] = {}
        for card in soup.select("div.filter-item[data-id]"):
            link = card.select_one("a[id^='link-result-item-'][href]") or card.select_one("a[href]")
            if link is not None and listing_path_match(link["href"]):
                cards.setdefault(urljoin(BASE_URL, link["href"]), card)

        urls = [u for u in dict.fromkeys([*names, *cards]) if listing_path_match(u)]
        if not urls:
            raise ImmobilierChParseError(
                "No Immobilier.ch listing found (JSON-LD ItemList/RealEstateListing and "
                "div.filter-item cards all empty)."
            )
        return [
            self._from_card(url, names.get(url, ""), cards.get(url), index, fetched_at)
            for index, url in enumerate(urls, start=1)
        ]

    def _from_card(self, url, name, card, index, fetched_at) -> RawListing:
        match = listing_path_match(url)
        assert match is not None
        price_text = object_type = location = None
        area = rooms = lat_lng = agency = image = None
        if card is not None:
            price_text = _text(card.select_one(".filter-item-content .title"))
            paragraphs = [_text(p) for p in card.select(".filter-item-content p")]
            object_type = paragraphs[0] if paragraphs else None
            location = paragraphs[1] if len(paragraphs) > 1 else None
            area = find_area(_text(card.select_one(".characteristic-list .space")) or "")
            plan = card.select_one(".characteristic-list i.icon-plan[title]")
            rooms = find_rooms(plan["title"]) if plan is not None else None
            lat_lng = card.get("data-latlng")
            logo = card.select_one(".logo-box img[alt]")
            agency = logo["alt"].strip() if logo is not None else None
            img = card.select_one("img[data-src]")
            image = urljoin(BASE_URL, img["data-src"]) if img is not None else None
        rooms = rooms or find_rooms(object_type or "") or find_rooms(name)
        street, postal_code, city = split_location(location)
        subtype = re.sub(r"\s*\d+(?:[.,]\d+)?\s*pi[eè]ces?.*$", "", object_type or "").strip()
        price = price_text if price_text and re.search(r"\d", price_text) else None
        return self._listing(
            match=match,
            url=url,
            title=name or object_type,
            subtype=subtype or None,
            price_raw=price,
            rooms=rooms,
            area=area,
            street=street,
            postal_code=postal_code,
            city=city,
            fetched_at=fetched_at,
            extra={
                "parser": "immobilier_ch_list",
                "card_index": index,
                "location_text": location,
                "object_type_text": object_type,
                "price_text": price_text,
                "lat_lng": lat_lng,
                "agency_name": agency,
                "image_url": image,
                "price_on_request": price is None and bool(price_text),
                "source_reason": "jsonld_and_card"
                if name and card is not None
                else ("jsonld_only" if name else "card_only"),
            },
        )

    def _from_detail(self, node: dict, fetched_at) -> RawListing | None:
        url = urljoin(BASE_URL, str(node.get("url") or node.get("@id") or ""))
        match = listing_path_match(url)
        if match is None:
            return None
        about = node.get("about") if isinstance(node.get("about"), dict) else {}
        address = about.get("address") if isinstance(about.get("address"), dict) else {}
        offers = node.get("offers") if isinstance(node.get("offers"), dict) else {}
        seller = offers.get("seller") if isinstance(offers.get("seller"), dict) else {}
        geo = about.get("geo") if isinstance(about.get("geo"), dict) else {}
        price = offers.get("price")
        rooms = about.get("numberOfRooms")
        floor_size = about.get("floorSize")
        area = None
        if isinstance(floor_size, dict):
            area = floor_size.get("value")
        elif isinstance(floor_size, int | float):
            area = floor_size
        # Adresse du bien : seulement about.address.streetAddress (jamais celle du vendeur).
        street = str(address.get("streetAddress") or "").strip() or None
        name = str(node.get("name") or "")
        subtype = re.sub(r"\s*\d+(?:[.,]\d+)?\s*pi[eè]ces?.*$", "", name.split(" - ")[0]).strip()
        return self._listing(
            match=match,
            url=url,
            title=str(about.get("name") or name) or None,
            subtype=subtype or None,
            price_raw=f"CHF {int(price)}" if isinstance(price, int | float) and price > 0 else None,
            rooms=str(rooms) if isinstance(rooms, int | float) else None,
            area=str(area) if isinstance(area, int | float) else None,
            street=street,
            postal_code=str(address.get("postalCode") or "").strip() or None,
            city=str(address.get("addressLocality") or "").strip() or None,
            fetched_at=fetched_at,
            description=str(node.get("description") or "") or None,
            extra={
                "parser": "immobilier_ch_detail_jsonld",
                "card_index": 1,
                "address_region": address.get("addressRegion"),
                "lat_lng": f"{geo['latitude']},{geo['longitude']}"
                if geo.get("latitude") and geo.get("longitude")
                else None,
                "published_text": node.get("datePosted"),
                "agency_name": seller.get("name") or (node.get("brand") or {}).get("name"),
                "year_built": about.get("yearBuilt"),
                "image_url": (node.get("image") or [None])[0]
                if isinstance(node.get("image"), list)
                else node.get("image"),
                "source_reason": "detail_jsonld",
            },
        )

    def _listing(
        self,
        *,
        match,
        url,
        title,
        subtype,
        price_raw,
        rooms,
        area,
        street,
        postal_code,
        city,
        fetched_at,
        extra,
        description=None,
    ) -> RawListing:
        detected_canton, detected_reason = infer_detected_canton(
            url=url, city=city, postal_code=postal_code
        )
        agency = extra.get("agency_name")
        return RawListing(
            source=self.source,
            source_listing_id=match.group("id"),
            url=url,
            title=title,
            property_type=property_family(match.group("type"), subtype),
            price_raw=price_raw,
            rooms_raw=f"{rooms} pièces" if rooms else None,
            living_area_raw=f"{area} m²" if area else None,
            address_raw=street,
            city_raw=city,
            postal_code_raw=postal_code,
            description_raw=description,
            raw_data={
                "fixture_or_cache_path": str(self.html_path),
                "transaction_type": _offer_type(match.group("offer")),
                "detected_canton": detected_canton,
                "detected_canton_reason": detected_reason,
                "property_subtype": subtype,
                "url_property_type": match.group("type"),
                "url_canton_slug": match.group("canton"),
                "seller_type": "agency" if agency else "unknown",
                **extra,
            },
            fetched_at=fetched_at,
        )


__all__ = [
    "BASE_URL",
    "PAGE_SIZE",
    "ImmobilierChCachedHtmlScraper",
    "ImmobilierChParseError",
    "count_cards",
    "listing_path_match",
]
