"""Canton d'un NPA suisse, d'après le Répertoire officiel des localités (swisstopo).

Remplace l'ancienne table à deux chiffres (« 18 » absent : Vevey, Montreux, Aigle, Monthey…
restaient en « unknown » ; « 15 », « 25 », « 26 » non plus). Les données sont dans
``npa_cantons_data.py``, régénéré par ``scripts/update_npa_cantons.py``.

``canton_for_postal_code`` renvoie le canton (abréviation officielle, y compris hors Romandie,
ex. ``"BE"`` pour 2502 Bienne) ou ``None`` si le NPA est inconnu ou partagé sans que le nom de
la localité permette de trancher. Prudence : en cas de doute, aucune réponse.
"""

from __future__ import annotations

import re
import unicodedata

# Part minimale des adresses d'un NPA situées dans un même canton pour lui attribuer le NPA.
DOMINANT_SHARE = 0.9

_SEPARATORS = re.compile(r"[\s\-'’./(),]+")


def normalize_locality(value: str | None) -> str:
    """« Chavannes-des-Bois » → « chavannes des bois » (minuscules, sans accents)."""
    text = unicodedata.normalize("NFKD", (value or "").strip().lower())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    return " ".join(part for part in _SEPARATORS.split(text) if part)


def _clean_npa(postal_code: str | None) -> str | None:
    text = (postal_code or "").strip().upper().removeprefix("CH-").removeprefix("CH").strip()
    return text if len(text) == 4 and text.isdigit() else None


def canton_for_postal_code(postal_code: str | None, city: str | None = None) -> str | None:
    from immo_ne_collector.services.npa_cantons_data import (
        NPA_CANTONS,
        SHARED_NPA_LOCALITIES,
    )

    npa = _clean_npa(postal_code)
    if npa is None:
        return None
    canton = NPA_CANTONS.get(npa)
    if canton is not None:
        return canton
    localities = SHARED_NPA_LOCALITIES.get(npa)
    locality = normalize_locality(city)
    if not localities or not locality:
        return None
    padded = f" {locality} "
    cantons = {c for name, c in localities.items() if f" {name} " in padded}
    return cantons.pop() if len(cantons) == 1 else None


def romandy_cantons_for_locality_prefix(text: str | None) -> set[str]:
    """Cantons romands de la localité qui **commence** ``text`` (le plus long nom connu).

    Sert à pré-filtrer une annonce dont seule la localité est connue, suivie d'autres mots :
    « la-chaux-de-fonds-rue-du-parc » → {"NE"}, « berg-andhauserstrasse » → set() (Berg est en
    Thurgovie). Pré-filtre seulement : le canton définitif vient du NPA de la fiche.
    """
    from immo_ne_collector.services.npa_cantons_data import ROMANDY_LOCALITIES

    words = normalize_locality(text).split()
    for size in range(min(len(words), 6), 0, -1):
        cantons = ROMANDY_LOCALITIES.get(" ".join(words[:size]))
        if cantons:
            return set(cantons.split(","))
    return set()


__all__ = [
    "DOMINANT_SHARE",
    "canton_for_postal_code",
    "normalize_locality",
    "romandy_cantons_for_locality_prefix",
]
