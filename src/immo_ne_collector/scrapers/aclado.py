"""Aclado.ch : immobilier **commercial** (bureaux, commerces, industrie, restauration…).

Le site est une application Blazor sans recherche par canton dans une URL publique ; il est
surtout orienté location (≈ 2500 annonces à louer pour ≈ 130 à vendre). robots.txt :
``Allow: /``, seul ``/admin/`` est interdit. Collecte en deux temps :

1. ``sale_urls_for_canton(sitemap_xml, canton)`` : dans ``sitemap.xml`` (une requête), les
   fiches **à vendre** en français (``/<type>-vente-<localité>-<rue>-<id>``) dont la localité
   en tête de l'adresse est une localité du canton (Répertoire officiel des localités) ;
2. ``AcladoCachedHtmlScraper`` lit chaque fiche : JSON-LD ``RealEstateListing`` (prix, adresse
   avec NPA, surface, coordonnées). Le canton définitif vient du NPA, comme ailleurs.

Le nombre de fiches lues par canton est plafonné (``MAX_DETAILS_PER_CANTON``).
"""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from immo_ne_collector.scrapers.base import BaseScraper, RawListing
from immo_ne_collector.services.npa_cantons import romandy_cantons_for_locality_prefix
from immo_ne_collector.services.source_config import infer_detected_canton

BASE_URL = "https://aclado.ch"
SITEMAP_URL = f"{BASE_URL}/sitemap.xml"
MAX_DETAILS_PER_CANTON = 20
# /<type>-vente-<localité>-<rue…>-<id> (type parfois « commerce-pro ») ; identifiant de 10
# caractères alphanumériques.
_SALE_FR_RE = re.compile(
    r"^https://(?:www\.)?aclado\.ch/(?P<type>[a-z]+(?:-pro)?)-vente-(?P<place>[a-z0-9-]+)"
    r"-(?P<id>[a-z0-9]{10})$"
)
_LOC_RE = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
# Type d'objet (début de l'URL française) → libellé.
COMMERCIAL_TYPES = {
    "bureau": "bureau",
    "commerce": "commerce",
    "commerce-pro": "commerce",
    "logistique": "logistique",
    "industrie": "industrie",
    "restauration": "restauration",
    "coworking": "coworking",
    "entrepot": "entrepôt",
    "terrain": "terrain",
    "parking": "parking",
    "atelier": "atelier",
}


class AcladoParseError(RuntimeError):
    pass


def sale_urls_for_canton(
    sitemap_xml: str, canton: str, *, limit: int = MAX_DETAILS_PER_CANTON
) -> list[str]:
    """Fiches à vendre (en français) dont la localité appartient au canton, sans doublon."""
    urls: list[str] = []
    seen: set[str] = set()
    for loc in _LOC_RE.findall(sitemap_xml):
        match = _SALE_FR_RE.match(loc)
        if match is None or match.group("id") in seen:
            continue
        if canton.upper() not in romandy_cantons_for_locality_prefix(match.group("place")):
            continue
        seen.add(match.group("id"))
        urls.append(loc)
        if len(urls) >= limit:
            break
    return urls


def _listing_json(soup: BeautifulSoup) -> dict | None:
    for script in soup.select('script[type="application/ld+json"]'):
        try:
            data = json.loads(script.string or "")
        except json.JSONDecodeError:
            continue
        nodes = data.get("@graph", [data]) if isinstance(data, dict) else data
        for node in nodes if isinstance(nodes, list) else []:
            if isinstance(node, dict) and node.get("@type") == "RealEstateListing":
                return node
    return None


class AcladoCachedHtmlScraper(BaseScraper):
    """Une fiche détail Aclado (fichier HTML en cache) → une annonce."""

    source = "aclado"

    def __init__(self, *, html_path: Path, source: str | None = None) -> None:
        self.html_path = Path(html_path)
        if source:
            self.source = source
        super().__init__()

    async def collect(self) -> list[RawListing]:
        if not self.html_path.exists():
            raise AcladoParseError(f"Cached HTML file not found: {self.html_path}")
        return self.parse_html(self.html_path.read_text(encoding="utf-8", errors="replace"))

    def parse_html(self, html_text: str) -> list[RawListing]:
        soup = BeautifulSoup(html_text, "html.parser")
        data = _listing_json(soup)
        if data is None:
            raise AcladoParseError("No RealEstateListing JSON-LD found on the Aclado page.")
        url = str(data.get("url") or "").split("?")[0]
        match = _SALE_FR_RE.match(url)
        listing_id = match.group("id") if match else urlparse(url).path.rsplit("-", 1)[-1]
        offers = data.get("offers") if isinstance(data.get("offers"), dict) else {}
        address = data.get("address") if isinstance(data.get("address"), dict) else {}
        size = data.get("floorSize") if isinstance(data.get("floorSize"), dict) else {}
        geo = data.get("geo") if isinstance(data.get("geo"), dict) else {}
        availability = str(offers.get("availability") or "")
        for_sale = "ForSale" in availability or "-vente-" in url
        for_rent = "ForRent" in availability or "-location-" in url
        price = str(offers.get("price") or "").strip()
        street = str(address.get("streetAddress") or "").strip() or None
        city = str(address.get("addressLocality") or "").strip() or None
        postal_code = str(address.get("postalCode") or "").strip() or None
        type_key = match.group("type") if match else None
        detected_canton, detected_reason = infer_detected_canton(
            url=urlparse(url).path, city=city, postal_code=postal_code
        )
        images = [u for u in data.get("image") or [] if isinstance(u, str)]
        area = size.get("value")
        return [
            RawListing(
                source=self.source,
                source_listing_id=listing_id or None,
                url=url,
                title=str(data.get("name") or "").strip() or None,
                property_type=COMMERCIAL_TYPES.get(type_key or "", type_key),
                price_raw=f"CHF {price}" if price.isdigit() and int(price) > 0 else None,
                rooms_raw=None,
                living_area_raw=f"{area} m²"
                if isinstance(area, int | float) and area > 0
                else None,
                # Rue telle que publiée (parfois sans numéro) ; jamais le NPA seul (règle SITN).
                address_raw=street if street and re.search(r"[A-Za-zÀ-ÿ]{3,}", street) else None,
                city_raw=city,
                postal_code_raw=postal_code,
                description_raw=str(data.get("description") or "").strip() or None,
                raw_data={
                    "parser": "aclado_jsonld",
                    "fixture_or_cache_path": str(self.html_path),
                    "transaction_type": "sale"
                    if for_sale and not for_rent
                    else "rent"
                    if for_rent
                    else "unknown",
                    "detected_canton": detected_canton,
                    "detected_canton_reason": detected_reason,
                    "commercial": True,
                    "property_subtype": type_key,
                    "address_region": address.get("addressRegion"),
                    "latitude": geo.get("latitude"),
                    "longitude": geo.get("longitude"),
                    "images": images[:20],
                    "price_on_request": not (price.isdigit() and int(price) > 0),
                    "source_reason": "detail_jsonld",
                },
                fetched_at=datetime.now(UTC),
            )
        ]


__all__ = [
    "BASE_URL",
    "COMMERCIAL_TYPES",
    "MAX_DETAILS_PER_CANTON",
    "SITEMAP_URL",
    "AcladoCachedHtmlScraper",
    "AcladoParseError",
    "sale_urls_for_canton",
]
