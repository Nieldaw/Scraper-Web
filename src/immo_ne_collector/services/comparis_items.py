"""Items de l'acteur Apify ``memo23/comparis-ch-scraper`` → format plat de ``apify_import``.

L'acteur renvoie l'état de la page détail Comparis, pas un objet plat :
- ``ad`` : l'annonce (``AdId``, ``Title``, ``SharingUrl`` = lien de l'annonce, ``Price`` à 0
  quand le prix est « sur demande », ``NumRooms``, ``Area``, ``AddressSegments``, ``Remarks``…) ;
- ``basicInfo`` : le résumé (doublon partiel de ``ad``) ;
- ``targetingInformation`` : ``immoBuyRent`` (buy/rent), ``immoType``, ``immoCanton`` ;
- ``contactInformation.VendorInformation`` : l'agence (nom, adresse, téléphone) ;
- ``_nextI18Next`` : les traductions de l'interface (≈ 90 Ko par item), sans intérêt.

Sans conversion, aucune clé plate (``url``, ``link``…) n'existe et tous les items finissaient en
« sans_url ». On ne garde que le nom de l'agence : ni son adresse (ce n'est pas celle du bien,
règle SITN), ni son téléphone (pas d'enrichissement de contacts).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

DETAIL_URL = "https://www.comparis.ch/immobilien/marktplatz/details/show/{ad_id}"
_DEAL_TYPES = {20: "sale", 10: "rent"}
_BUY_RENT = {"buy": "sale", "rent": "rent"}
# immoType (ciblage publicitaire, stable et en anglais) → types normalisés du projet.
_IMMO_TYPES = {
    "apartment": "appartement",
    "flat": "appartement",
    "singlefamilyhouse": "maison",
    "house": "maison",
    "villa": "maison",
    "multifamilyhouse": "immeuble",
    "building": "immeuble",
    "land": "terrain",
    "commercial": "commercial",
}
# Libellés allemands de repli (PropertyTypeText).
_GERMAN_TYPES = {
    "wohnung": "appartement",
    "haus": "maison",
    "villa": "maison",
    "einfamilienhaus": "maison",
    "reihenhaus": "maison",
    "chalet": "maison",
    "mehrfamilienhaus": "immeuble",
    "bauland": "terrain",
    "grundstück": "terrain",
    "gewerbeobjekt": "commercial",
}
_TAG_RE = re.compile(r"<[^>]+>")
_BR_RE = re.compile(r"\s*<br\s*/?>\s*", re.IGNORECASE)
# Champs volumineux ou sans intérêt retirés de la copie gardée dans raw_data.
_AD_DROPPED_KEYS = ("Services", "MapData", "Remarks")


def is_comparis_item(item: Mapping[str, Any]) -> bool:
    ad = item.get("ad")
    return isinstance(ad, Mapping) and ad.get("AdId") is not None


def _positive(value: Any) -> Any:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float) and value > 0:
        return value
    return None


def _city(value: Any) -> str | None:
    """« Canton de Neuchâtel, Epagnier » → « Epagnier »."""
    text = " ".join(str(value or "").split())
    if not text:
        return None
    parts = [part.strip() for part in text.split(",") if part.strip()]
    if len(parts) > 1 and parts[0].lower().startswith(("canton", "kanton")):
        parts = parts[1:]
    return ", ".join(parts) or None


def _description(value: Any) -> str | None:
    text = str(value or "").replace("\r", "")
    text = _TAG_RE.sub("", _BR_RE.sub("\n", text))
    lines = [" ".join(line.split()) for line in text.split("\n")]
    return "\n".join(line for line in lines if line) or None


def _property_type(ad: Mapping[str, Any], targeting: Mapping[str, Any]) -> str | None:
    immo_type = str(targeting.get("immoType") or "").strip().lower()
    if immo_type in _IMMO_TYPES:
        return _IMMO_TYPES[immo_type]
    text = str(ad.get("PropertyTypeText") or "").strip()
    return _GERMAN_TYPES.get(text.lower(), text or immo_type or None)


def _offer(ad: Mapping[str, Any], targeting: Mapping[str, Any]) -> str | None:
    offer = _DEAL_TYPES.get(ad.get("DealType"))
    return offer or _BUY_RENT.get(str(targeting.get("immoBuyRent") or "").lower())


def flatten_comparis_item(item: Mapping[str, Any]) -> dict[str, Any]:
    ad: Mapping[str, Any] = item["ad"]
    targeting = item.get("targetingInformation")
    targeting = targeting if isinstance(targeting, Mapping) else {}
    segments = ad.get("AddressSegments")
    segments = segments if isinstance(segments, Mapping) else {}
    contact = item.get("contactInformation")
    vendor = contact.get("VendorInformation") if isinstance(contact, Mapping) else None
    street = " ".join(
        part
        for part in (
            str(segments.get("Street") or "").strip(),
            str(segments.get("StreetNumber") or "").strip(),
        )
        if part
    )
    ad_id = ad["AdId"]
    flat: dict[str, Any] = {
        "url": ad.get("SharingUrl") or DETAIL_URL.format(ad_id=ad_id),
        "id": str(ad_id),
        "title": ad.get("Title") or ad.get("DisplayTitle"),
        "propertyType": _property_type(ad, targeting),
        "price": _positive(ad.get("Price")),  # 0 = « auf Anfrage » (sur demande)
        "rooms": _positive(ad.get("NumRooms")),
        "livingArea": _positive(ad.get("Area")),
        "address": street or None,
        "city": _city(segments.get("City")),
        "zip": segments.get("PostalCode") or targeting.get("immoZipCode"),
        "description": _description(ad.get("Remarks")),
        "images": [u for u in ad.get("ImageUrls") or [] if isinstance(u, str)],
        "offerType": _offer(ad, targeting),
        "agencyName": vendor.get("Name") if isinstance(vendor, Mapping) else None,
    }
    # Copie réduite pour raw_data (l'item complet pèse ≈ 100 Ko à cause des traductions).
    flat["comparis"] = {
        "ad": {k: v for k, v in ad.items() if k not in _AD_DROPPED_KEYS},
        "targetingInformation": dict(targeting),
        "priceText": ad.get("PriceText"),
        "partnerName": ad.get("PartnerName"),  # portail d'origine (ex. Properstar), pas l'agence
    }
    return {key: value for key, value in flat.items() if value not in (None, "", [])}


__all__ = ["flatten_comparis_item", "is_comparis_item"]
