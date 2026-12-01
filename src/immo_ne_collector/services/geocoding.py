"""Coordonnées (lat/lon) d'un bien à partir de son NPA et de sa localité, via geo.admin.ch.

Le centre d'une zone postale peut tomber dans un lac (ex. NPA 2015 Areuse, dont la zone couvre
une partie du lac de Neuchâtel). On cherche donc, dans l'ordre :

1. ``gazetteer`` : le lieu habité (« Ort ») portant le nom de la localité — le village lui-même,
   y compris quand ce n'est pas une commune (Areuse fait partie de Boudry) ;
2. ``gg25`` : la commune portant ce nom ;
3. ``zipcode`` : le centre de la zone postale (ancien comportement), en dernier recours.

Plusieurs lieux portent le même nom en Suisse : on garde le candidat le plus proche du centre du
NPA, à moins de ``MAX_DISTANCE_KM``. Seuls le NPA et le nom de la localité sont envoyés (jamais
le titre, le prix ni l'adresse). Une recherche par couple (NPA, localité) distinct ; un échec
réseau ne bloque jamais la collecte.

Tout recalculer : ``python -m immo_ne_collector.services.geocoding --refresh``.
"""

import asyncio
import logging
import math
import re
import sys
import unicodedata
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from immo_ne_collector.config import get_settings
from immo_ne_collector.models import Property

logger = logging.getLogger(__name__)

SEARCH_URL = "https://api3.geo.admin.ch/rest/services/api/SearchServer"
_NPA_RE = re.compile(r"^[1-9]\d{3}$")
REQUEST_DELAY_SECONDS = 0.2
MAX_CODES_PER_RUN = 100
MAX_DISTANCE_KM = 12.0
# Libellés : « <i>Ort</i> <b>Areuse</b> (NE) - Boudry » ou « <b>Neuchâtel</b> (NE) - … » (gazetteer,
# localité ou agglomération) ; « <b>Boudry (NE)</b> » (gg25, commune).
_KIND_RE = re.compile(r"<i>(.*?)</i>", re.S)
_NAME_RE = re.compile(r"<b>(.*?)</b>", re.S)
_CANTON_SUFFIX_RE = re.compile(r"\s*\([A-Z]{2}\)$")


def parse_search_response(payload: Any) -> tuple[float, float] | None:
    """(lat, lon) du premier résultat valide, sinon None."""
    if not isinstance(payload, dict):
        return None
    for result in payload.get("results") or []:
        attrs = result.get("attrs") if isinstance(result, dict) else None
        if not isinstance(attrs, dict):
            continue
        lat, lon = attrs.get("lat"), attrs.get("lon")
        if isinstance(lat, int | float) and isinstance(lon, int | float):
            # La Suisse tient dans ce cadre : écarte les résultats aberrants.
            if 45.5 <= lat <= 48.0 and 5.5 <= lon <= 11.0:
                return float(lat), float(lon)
    return None


def _point(attrs: Any) -> tuple[float, float] | None:
    return parse_search_response({"results": [{"attrs": attrs}]})


def _norm(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[\s\-']+", " ", text).strip().casefold()


def _distance_km(a: tuple[float, float], b: tuple[float, float]) -> float:
    lat = math.radians((a[0] + b[0]) / 2)
    dy = (a[0] - b[0]) * 111.32
    dx = (a[1] - b[1]) * 111.32 * math.cos(lat)
    return math.hypot(dx, dy)


def _place_name(attrs: dict, origin: str) -> str | None:
    label = str(attrs.get("label") or "")
    name_match = _NAME_RE.search(label)
    if not name_match:
        return None
    name = " ".join(name_match.group(1).split())
    if origin == "gazetteer":
        kind = _KIND_RE.search(label)
        # Sans type : agglomération (« Neuchâtel ») ; « Ort » : localité. Le reste (sorties
        # d'autoroute, bâtiments, lieux-dits…) n'est pas un lieu habité.
        return name if kind is None or kind.group(1).strip() == "Ort" else None
    return _CANTON_SUFFIX_RE.sub("", name)


def pick_place(
    payload: Any, origin: str, city: str, near: tuple[float, float] | None
) -> tuple[float, float] | None:
    """Lieu de la réponse dont le nom est ``city``, le plus proche de ``near`` (centre du NPA)."""
    if not isinstance(payload, dict):
        return None
    wanted = _norm(city)
    candidates = []
    for result in payload.get("results") or []:
        attrs = result.get("attrs") if isinstance(result, dict) else None
        if not isinstance(attrs, dict):
            continue
        name = _place_name(attrs, origin)
        point = _point(attrs)
        if name and point and _norm(name) == wanted:
            candidates.append(point)
    if near is None:
        return candidates[0] if len(candidates) == 1 else None  # homonymes : impossible de choisir
    candidates = [c for c in candidates if _distance_km(c, near) <= MAX_DISTANCE_KM]
    return min(candidates, key=lambda c: _distance_km(c, near), default=None)


async def _search(client: httpx.AsyncClient, text: str, origins: str, limit: int) -> Any:
    response = await client.get(
        SEARCH_URL,
        params={
            "searchText": text,
            "type": "locations",
            "origins": origins,
            "limit": limit,
            "sr": 4326,
        },
    )
    response.raise_for_status()
    return response.json()


async def geocode_place(
    client: httpx.AsyncClient, postal_code: str | None, city: str | None
) -> tuple[float, float] | None:
    """Point de la localité (gazetteer, puis commune gg25), sinon centre du NPA."""
    near = await geocode_postal_code(client, postal_code) if postal_code else None
    if city and city.strip():
        for origin in ("gazetteer", "gg25"):
            point = pick_place(await _search(client, city.strip(), origin, 10), origin, city, near)
            if point is not None:
                return point
    return near


async def geocode_postal_code(
    client: httpx.AsyncClient, postal_code: str
) -> tuple[float, float] | None:
    if not _NPA_RE.match(postal_code or ""):
        return None
    response = await client.get(
        SEARCH_URL,
        params={
            "searchText": postal_code,
            "type": "locations",
            "origins": "zipcode",
            "limit": 1,
            "sr": 4326,
        },
    )
    response.raise_for_status()
    return parse_search_response(response.json())


async def geocode_missing_properties(
    session: AsyncSession,
    *,
    client: httpx.AsyncClient | None = None,
    max_codes: int = MAX_CODES_PER_RUN,
    refresh: bool = False,
) -> int:
    """Renseigne latitude/longitude des biens qui ont un NPA (tous si ``refresh``).

    Retourne le nombre de biens mis à jour. ``max_codes`` limite les couples (NPA, localité).
    """
    query = select(Property).where(Property.postal_code.is_not(None))
    if not refresh:
        query = query.where(Property.latitude.is_(None))
    rows = (await session.execute(query)).scalars().all()
    groups: dict[tuple[str, str], list[Property]] = {}
    for row in rows:
        groups.setdefault((row.postal_code, _norm(row.city or "")), []).append(row)
    if not groups:
        return 0

    owns_client = client is None
    client = client or httpx.AsyncClient(timeout=10.0, headers={"User-Agent": "immo-collector"})
    updated = 0
    try:
        for index, ((code, _), properties) in enumerate(sorted(groups.items())):
            if index >= max_codes:
                break
            try:
                coords = await geocode_place(client, code, properties[0].city)
            except (httpx.HTTPError, ValueError) as exc:
                logger.warning("Géocodage %s %s impossible : %s", code, properties[0].city, exc)
                continue
            if coords is not None:
                for row in properties:
                    row.latitude, row.longitude = coords
                    updated += 1
            await asyncio.sleep(REQUEST_DELAY_SECONDS)
        await session.commit()
    finally:
        if owns_client:
            await client.aclose()
    return updated


async def _main(refresh: bool = False) -> None:
    from immo_ne_collector.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        count = await geocode_missing_properties(
            session, refresh=refresh, max_codes=10_000 if refresh else MAX_CODES_PER_RUN
        )
    print(f"{count} bien(s) géocodé(s).")


if __name__ == "__main__":
    if not get_settings().geocoding_enabled:
        print("Géocodage désactivé (GEOCODING_ENABLED=false).")
    else:
        asyncio.run(_main(refresh="--refresh" in sys.argv[1:]))
