"""Items de l'acteur Apify ``memo23/properstar-leads-scraper`` → format plat de ``apify_import``.

L'acteur renvoie ``{"listing": {...}, "places": [...], "_itemUrl": "..."}`` (≈ 18 Ko) :
- ``listing.transactionType.id`` : ``Sell`` / ``Rent`` ;
- ``listing.price.values`` : prix d'origine (``type: Original``, CHF) et conversions ;
- ``listing.area.living`` / ``land`` (m²), ``listing.numberOf.rooms`` ;
- ``listing.location`` : ``city``, ``postcode``, ``address1`` et **``showAddress``** ;
- ``listing.title`` / ``descriptionFull`` : traductions (une par langue, ``original: true``) ;
- ``listing.contactUsers`` : l'agence (nom, adresse, téléphone) ;
- ``places`` : lieux géocodés, dont **l'adresse exacte même quand l'agence l'a masquée**.

Adresse masquée : quand ``showAddress`` est faux, l'agence a choisi de ne pas publier l'adresse.
On respecte ce choix : ni ``address1`` ni ``places`` ne sont lus ni gardés, les coordonnées
(centre de la localité) non plus. Le bien passe alors en « Adresse manquante » (pas de SITN).
De l'agence, seule la raison sociale est gardée (ni son adresse, qui n'est pas celle du bien, ni
son téléphone, ni le nom d'un courtier : pas d'enrichissement de contacts).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

DETAIL_URL = "https://www.properstar.com/listing/{listing_id}"
_TRANSACTIONS = {"sell": "sale", "sale": "sale", "buy": "sale", "rent": "rent"}
_TYPES = {
    "apartment": "appartement",
    "house": "maison",
    "land": "terrain",
    "building": "immeuble",
    "commercial": "commercial",
    "office": "commercial",
    "parking": "parking",
}
_PREFERRED_LANGUAGES = ("fr", "de", "en", "it")
_TAG_RE = re.compile(r"<[^>]+>")
_BREAK_RE = re.compile(r"\s*<(?:br\s*/?|/p|/li|/h\d)>\s*", re.IGNORECASE)
# Copie réduite gardée dans raw_data (sans traductions, lieux géocodés ni contacts).
_KEPT_KEYS = (
    "id",
    "transactionType",
    "type",
    "subType",
    "price",
    "area",
    "numberOf",
    "floor",
    "condition",
    "constructionYear",
    "publicationDate",
    "updateDate",
    "reference",
    "originalId",
    "originalUrl",
    "isArchived",
)


def is_properstar_item(item: Mapping[str, Any]) -> bool:
    listing = item.get("listing")
    return (
        isinstance(listing, Mapping)
        and listing.get("id") is not None
        and ("properstar" in str(item.get("_itemUrl") or "") or "transactionType" in listing)
    )


def _mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _positive(value: Any) -> Any:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float) and value > 0:
        return value
    return None


def _translation(values: Any) -> str | None:
    """Texte d'origine, sinon français, allemand, anglais, italien."""
    entries = [v for v in values or [] if isinstance(v, Mapping) and v.get("text")]
    if not entries:
        return None
    by_language = {str(v.get("language") or ""): v for v in entries}
    original = next((v for v in entries if v.get("original")), None)
    for entry in (original, *(by_language.get(lang) for lang in _PREFERRED_LANGUAGES)):
        if entry is not None:
            return str(entry["text"])
    return str(entries[0]["text"])


def _description(text: str | None) -> str | None:
    if not text:
        return None
    text = _TAG_RE.sub("", _BREAK_RE.sub("\n", text.replace("\r", "")))
    lines = [" ".join(line.split()) for line in text.split("\n")]
    return "\n".join(line for line in lines if line) or None


def _price(listing: Mapping[str, Any]) -> float | None:
    price = _mapping(listing.get("price"))
    if price.get("show") is False:
        return None  # prix sur demande
    values = [v for v in price.get("values") or [] if isinstance(v, Mapping)]
    chosen = next((v for v in values if v.get("type") == "Original"), None) or next(
        (v for v in values if v.get("currencyId") == "CHF"), None
    )
    if chosen is None or chosen.get("currencyId") not in (None, "CHF"):
        return None
    return _positive(chosen.get("value"))


def _city(value: Any) -> str | None:
    """« Région Littoral, Neuchâtel » → « Neuchâtel » (région marketing de l'agence)."""
    parts = [" ".join(p.split()) for p in str(value or "").split(",") if p.strip()]
    parts = [p for p in parts if not p.lower().startswith(("région", "region"))]
    return parts[-1] if parts else None


def _agency_name(listing: Mapping[str, Any]) -> str | None:
    contacts = [c for c in listing.get("contactUsers") or [] if isinstance(c, Mapping)]
    main = next((c for c in contacts if c.get("type") == "MainAgencyContact"), None)
    contact = main or (contacts[0] if contacts else None)
    if contact is None:
        return None
    # Agence : raison sociale seule dans firstName (« Arnaud & Zbinden Sàrl »). Prénom + nom =
    # un courtier, personne physique : son nom n'est pas gardé (pas de collecte de contacts).
    if str(contact.get("lastName") or "").strip():
        return None
    return " ".join(str(contact.get("firstName") or "").split()) or None


def _images(listing: Mapping[str, Any]) -> list[str]:
    pictures = _mapping(_mapping(listing.get("resources")).get("pictures"))
    items = [p for p in pictures.get("items") or [] if isinstance(p, Mapping)]
    items.sort(key=lambda p: p.get("displayOrder") or 0)
    return [str(p["url"]) for p in items if isinstance(p.get("url"), str)][:20]


def flatten_properstar_item(item: Mapping[str, Any]) -> dict[str, Any]:
    listing: Mapping[str, Any] = item["listing"]
    location = _mapping(listing.get("location"))
    area = _mapping(listing.get("area"))
    counts = _mapping(listing.get("numberOf"))
    listing_type = str(_mapping(listing.get("type")).get("id") or "").strip()
    transaction = str(_mapping(listing.get("transactionType")).get("id") or "").lower()
    address_shown = location.get("showAddress") is True
    street = " ".join(str(location.get("address1") or "").split()) if address_shown else ""
    postcode = location.get("postcode") if location.get("showPostcode", True) else None
    flat: dict[str, Any] = {
        "url": item.get("_itemUrl") or DETAIL_URL.format(listing_id=listing["id"]),
        "id": str(listing["id"]),
        "title": _translation(listing.get("title")) or listing.get("automaticTitle"),
        "propertyType": _TYPES.get(listing_type.lower(), listing_type or None),
        "price": _price(listing),
        "rooms": _positive(counts.get("rooms")),
        "livingArea": _positive(area.get("living")),
        # Adresse seulement si l'agence l'affiche (showAddress) ; sinon le bien reste à compléter.
        "address": street or None,
        "city": _city(location.get("city")),
        "zip": str(postcode) if postcode else None,
        "description": _description(_translation(listing.get("descriptionFull"))),
        "images": _images(listing),
        "offerType": _TRANSACTIONS.get(transaction),
        "agencyName": _agency_name(listing),
    }
    kept = {key: listing[key] for key in _KEPT_KEYS if key in listing}
    flat["properstar"] = {
        "listing": kept,
        "address_hidden": not address_shown,
        "land_area": _positive(area.get("land")),
        "subtype": _mapping(listing.get("subType")).get("name"),
    }
    if address_shown and location.get("geocodeLevel") == "Address":
        flat["properstar"]["latitude"] = location.get("latitude")
        flat["properstar"]["longitude"] = location.get("longitude")
    return {key: value for key, value in flat.items() if value not in (None, "", [])}


__all__ = ["flatten_properstar_item", "is_properstar_item"]
