"""Petits utilitaires de lecture de textes d'annonces, partagés par RealAdvisor et Immobilier.ch."""

from __future__ import annotations

import re

# Famille normalisée → mots-clés de sous-type (« Ferme », « Attique », …).
PROPERTY_TYPE_FAMILIES: dict[str, tuple[str, ...]] = {
    "appartement": ("appartement", "attique", "duplex", "triplex", "loft", "studio", "penthouse"),
    "maison": ("maison", "villa", "chalet", "ferme", "rustico", "propriété", "fermette"),
    "immeuble": ("immeuble",),
    "terrain": ("terrain", "parcelle"),
}

_ROOMS_RE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:pi[eè]ces?|pi[eè]ce\(s\)|pcs?\b|pce\b)", re.I)
_AREA_RE = re.compile(r"(\d[\d'’]*(?:[.,]\d+)?)\s*m\s?(?:²|2\b)(\s*terrain)?", re.I)
_NPA_CITY_RE = re.compile(r"^(?P<npa>\d{4})\s+(?P<city>.+)$")
_NO_ADDRESS_MARKERS = ("contactez", "sur demande", "adresse sur", "auf anfrage")


def find_rooms(text: str) -> str | None:
    match = _ROOMS_RE.search(text or "")
    if not match:
        return None
    value = match.group(1).replace(",", ".")
    return value if 1 <= float(value) <= 30 else None


def find_area(text: str, *, exclude_land: bool = True) -> str | None:
    for match in _AREA_RE.finditer(text or ""):
        if exclude_land and match.group(2):
            continue
        value = match.group(1).replace("'", "").replace("’", "").replace(",", ".")
        if 10 <= float(value) <= 5000:
            return value
    return None


def split_location(location: str | None) -> tuple[str | None, str | None, str | None]:
    """(rue, NPA, localité) depuis « Rue X 5, 2108 Couvet », « 2017 Boudry » ou « Couvet, Rue X 5 ».

    La rue n'est retenue que si elle contient du texte : « 2056 Dombresson » seul ne doit jamais
    passer pour une adresse complète (règle SITN : rue + numéro + commune).
    """
    if not location:
        return None, None, None
    street: str | None = None
    postal_code: str | None = None
    city: str | None = None
    for part in (p.strip() for p in location.split(",")):
        if not part or any(marker in part.lower() for marker in _NO_ADDRESS_MARKERS):
            continue
        npa_match = _NPA_CITY_RE.match(part)
        if npa_match and postal_code is None:
            postal_code, city = npa_match.group("npa"), npa_match.group("city").strip()
            continue
        if city is None and not re.search(r"\d", part):
            city = part
            continue
        if street is None and re.search(r"[A-Za-zÀ-ÿ]{3,}", part):
            street = part
    return street, postal_code, city


def property_family(url_type: str | None, subtype: str | None) -> str | None:
    """« appartement », « maison », « immeuble », « terrain », sinon le sous-type en minuscules."""
    if url_type in PROPERTY_TYPE_FAMILIES:
        return url_type
    lowered = (subtype or "").lower()
    for family, keywords in PROPERTY_TYPE_FAMILIES.items():
        if any(keyword in lowered for keyword in keywords):
            return family
    return lowered or url_type or None
