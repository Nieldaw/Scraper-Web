"""Type de vendeur d'un bien : agence, particulier ou inconnu (badge des cartes).

Sources, dans ``raw_data`` :

- ``agency_name`` (ou autre clé d'agence, ex. imports Apify) → **agence** ;
- ``seller_type`` lu dans les données structurées de la fiche Anibis (schema.org) :
  ``organization`` → **agence** ; ``person`` → compte personnel Anibis. Environ 1 compte personnel
  sur 10 porte pourtant un nom de société (« …Immo », « … SA ») : il est alors compté comme agence,
  sinon comme **particulier** (probable : rien ne le garantit) ;
- rien de tout cela (fiche non lue, autre site) → **inconnu**. L'absence d'agence ne prouve pas
  qu'il s'agit d'un particulier.
"""

import re
from collections.abc import Mapping
from typing import Any

from immo_ne_collector.services.property_history import extract_agency_name

AGENCY, PRIVATE, UNKNOWN = "agency", "private", "unknown"
SELLER_LABELS = {AGENCY: "Agence", PRIVATE: "Particulier", UNKNOWN: "Vendeur inconnu"}

_COMPANY_NAME_RE = re.compile(
    r"immo|s[àa]rl|\bsa\b|\bag\b|gmbh|\bsnc\b|r[ée]gie|agence|estate|courtage|propert|"
    r"fiduciaire|gestion|invest|construct|\bbau|promotion|architect|group|holding|\bcie\b",
    re.IGNORECASE,
)


def looks_like_company(name: str | None) -> bool:
    return bool(name and _COMPANY_NAME_RE.search(name))


def seller_kind(raw_data: Mapping[str, Any] | None) -> str:
    if not isinstance(raw_data, Mapping):
        return UNKNOWN
    if extract_agency_name(raw_data):
        return AGENCY
    seller_type = raw_data.get("seller_type")
    if seller_type == "organization":
        return AGENCY
    if seller_type == "person":
        return AGENCY if looks_like_company(raw_data.get("seller_name")) else PRIVATE
    return UNKNOWN
