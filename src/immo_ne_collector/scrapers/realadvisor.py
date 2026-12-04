"""RealAdvisor.ch : pages de résultats « acheter » (HTML rendu côté serveur + JSON-LD).

Pourquoi pas l'API ``/api/listings`` ? Elle répond sans authentification, mais le robots.txt de
RealAdvisor se termine par ``Disallow: /`` et n'autorise que des chemins listés : ``/api/listings``
n'en fait pas partie. Les pages ``/fr/acheter/<lieu>[/<type>]`` (sans paramètre) sont, elles,
autorisées, et chaque page contient 24 annonces complètes. La pagination passe par ``?page=``,
interdit (``Disallow: /fr/acheter/*?``) : on lit donc la première page de plusieurs chemins
(canton entier, appartements, maisons), voir ``source_config.py``.

Sources de données d'une page :
- le JSON-LD ``ItemList`` : URL + nom (« Appartement à vendre - Rue X 5, 2108 Couvet ») ;
- chaque ``<article>`` : date, agence, « 2.5 pièces • 55.5 m² • Appartement », adresse, prix.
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
    PROPERTY_TYPE_FAMILIES,
    find_area,
    find_rooms,
    property_family,
    split_location,
)
from immo_ne_collector.services.source_config import infer_detected_canton

BASE_URL = "https://realadvisor.ch"
LISTING_PATH_RE = re.compile(
    r"^/(?:fr|de|en|it)/(?P<offer>acheter|louer|kaufen|mieten|buy|rent|comprare|affitto)/"
    r"(?P<type>[a-z-]+)/(?P<slug>[a-z0-9-]+?)-(?P<id>[A-Z0-9]{4}-[A-Z0-9]{4})/?$"
)
_DATE_RE = re.compile(r"^\d{1,2}\s+[a-zéû]+\.?\s+\d{4}$", re.IGNORECASE)
_PRICE_RE = re.compile(r"^CHF\s*[\d'’  ]+(?:\.-)?$")
_SALE_OFFERS = {"acheter", "kaufen", "buy", "comprare"}
_RENT_OFFERS = {"louer", "mieten", "rent", "affitto"}
_NOISE_TOKENS = {"top", "nouveau", "new", "exclusivité", "baisse de prix"}


class RealAdvisorParseError(RuntimeError):
    pass


def listing_path_match(href: str) -> re.Match[str] | None:
    return LISTING_PATH_RE.match(urlparse(href).path)


def _jsonld_names(soup: BeautifulSoup) -> dict[str, str]:
    """URL absolue → nom, depuis le JSON-LD ``ItemList`` de la page."""
    names: dict[str, str] = {}
    for script in soup.find_all("script", type="application/ld+json"):
        try:
            payload = json.loads(script.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        for node in payload if isinstance(payload, list) else [payload]:
            if not isinstance(node, dict) or node.get("@type") != "ItemList":
                continue
            for item in node.get("itemListElement") or []:
                if isinstance(item, dict) and item.get("url"):
                    names[urljoin(BASE_URL, item["url"])] = str(item.get("name") or "")
    return names


def _card_tokens(card) -> list[str]:
    """Textes de la carte, sans doublons (la carte répète son contenu pour mobile/desktop)."""
    seen: set[str] = set()
    tokens: list[str] = []
    for text in card.stripped_strings:
        cleaned = " ".join(text.split())
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            tokens.append(cleaned)
    return tokens


def _split_name(name: str) -> tuple[str | None, str | None]:
    """« Ferme à vendre - Le Petit Bayard 129, 2127 Les Bayards » → (« Ferme », lieu)."""
    if " - " not in name:
        return None, name or None
    label, location = name.split(" - ", 1)
    label = re.sub(r"\s+à\s+(?:vendre|louer)$", "", label.strip(), flags=re.IGNORECASE)
    return label or None, location.strip() or None


class RealAdvisorCachedHtmlScraper(BaseScraper):
    source = "realadvisor"

    def __init__(self, *, html_path: Path, source: str | None = None) -> None:
        self.html_path = Path(html_path)
        if source:
            self.source = source
        super().__init__()

    async def collect(self) -> list[RawListing]:
        if not self.html_path.exists():
            raise RealAdvisorParseError(f"Cached HTML file not found: {self.html_path}")
        return self.parse_html(self.html_path.read_text(encoding="utf-8", errors="replace"))

    def parse_html(self, html_text: str) -> list[RawListing]:
        soup = BeautifulSoup(html_text, "html.parser")
        names = _jsonld_names(soup)
        cards: dict[str, object] = {}
        for article in soup.find_all("article"):
            hrefs = {
                a["href"] for a in article.find_all("a", href=True) if listing_path_match(a["href"])
            }
            if len(hrefs) == 1:
                cards.setdefault(urljoin(BASE_URL, hrefs.pop()), article)

        urls = list(dict.fromkeys([*names, *cards]))
        urls = [url for url in urls if listing_path_match(url)]
        if not urls:
            raise RealAdvisorParseError(
                "No RealAdvisor listing found (JSON-LD ItemList and <article> cards both empty)."
            )

        fetched_at = datetime.now(UTC)
        listings: list[RawListing] = []
        for index, url in enumerate(urls, start=1):
            listings.append(
                self._build_listing(
                    url=url,
                    name=names.get(url, ""),
                    card=cards.get(url),
                    index=index,
                    fetched_at=fetched_at,
                )
            )
        return listings

    def _build_listing(self, *, url, name, card, index, fetched_at) -> RawListing:
        match = listing_path_match(url)
        assert match is not None
        offer = match.group("offer")
        url_type = match.group("type")
        label, location = _split_name(name)
        tokens = _card_tokens(card) if card is not None else []

        published = next((t for t in tokens if _DATE_RE.match(t)), None)
        specs = next((t for t in tokens if "•" in t and ("pièce" in t or "m²" in t)), None)
        if specs is None:
            specs = next((t for t in tokens if "•" in t), None)
        if location is None:
            location = next((t for t in tokens if re.search(r"\b\d{4}\s+\S", t)), None)
        price_text = next((t for t in tokens if _PRICE_RE.match(t)), None)
        price_on_request = any("sur demande" in t.lower() for t in tokens)
        agency = None
        if specs is not None and specs in tokens:
            before = tokens[: tokens.index(specs)]
            candidates = [t for t in before if t != published and t.lower() not in _NOISE_TOKENS]
            agency = candidates[-1] if candidates else None

        spec_parts = [part.strip() for part in (specs or "").split("•")]
        subtype = (
            spec_parts[-1]
            if spec_parts and spec_parts[-1] and not re.search(r"\d", spec_parts[-1])
            else label
        )
        rooms = find_rooms(specs or "")
        living_area = find_area(specs or "", exclude_land=True)
        land_area = next((p for p in spec_parts if "terrain" in p.lower() and "m²" in p), None)
        street, postal_code, city = split_location(location)

        image = None
        if card is not None:
            img = card.find("img", src=True)
            image = img["src"] if img else None

        detected_canton, detected_reason = infer_detected_canton(
            url=url, city=city, postal_code=postal_code
        )
        title = name or (f"{subtype} à vendre - {location}" if subtype and location else None)
        return RawListing(
            source=self.source,
            source_listing_id=match.group("id"),
            url=url,
            title=title,
            property_type=property_family(url_type, subtype),
            price_raw=price_text,
            rooms_raw=f"{rooms} pièces" if rooms else None,
            living_area_raw=f"{living_area} m²" if living_area else None,
            address_raw=street,
            city_raw=city,
            postal_code_raw=postal_code,
            description_raw=None,
            raw_data={
                "parser": "realadvisor_html",
                "fixture_or_cache_path": str(self.html_path),
                "card_index": index,
                "transaction_type": "sale"
                if offer in _SALE_OFFERS
                else "rent"
                if offer in _RENT_OFFERS
                else "unknown",
                "detected_canton": detected_canton,
                "detected_canton_reason": detected_reason,
                "property_subtype": subtype,
                "url_property_type": url_type,
                "location_text": location,
                "specs_text": specs,
                "land_area_text": land_area,
                "published_text": published,
                "agency_name": agency,
                "seller_type": "agency" if agency else "unknown",
                "price_on_request": price_on_request and price_text is None,
                "image_url": image,
                "source_reason": "jsonld_and_card"
                if name and card is not None
                else ("jsonld_only" if name else "card_only"),
            },
            fetched_at=fetched_at,
        )


__all__ = [
    "BASE_URL",
    "PROPERTY_TYPE_FAMILIES",
    "RealAdvisorCachedHtmlScraper",
    "RealAdvisorParseError",
    "listing_path_match",
]
