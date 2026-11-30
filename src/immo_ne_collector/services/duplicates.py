"""Doublons probables entre biens déjà enregistrés (page /doublons), pour comparaison manuelle.

La déduplication automatique (``persistence`` → ``decide_property_match``) reste permissive : dans
le doute, elle garde deux biens séparés. Cette page liste justement ces cas douteux : les paires
de biens dont le score de similarité (``deduplication.score_pair``, RapidFuzz sur titre et
adresse + prix, surface, pièces, ville, type) dépasse un seuil. Rien n'est fusionné ici.

Seuls les biens d'une même localité (ville, sinon NPA) sont comparés : deux annonces de villes
différentes ne décrivent pas le même bien, et cela évite de comparer toutes les paires.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import combinations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from immo_ne_collector.models import Property
from immo_ne_collector.services.deduplication import ListingCandidate, score_pair

DEFAULT_THRESHOLD = 80  # en %
THRESHOLDS = (80, 85, 90, 95)
MAX_PAIRS = 200
# Critères « descriptifs » qui doivent être renseignés des deux côtés pour qu'un score ait du sens
# (ville et type seuls donneraient 100 % à deux biens qui n'ont rien d'autre en commun).
MIN_EVIDENCE = 3

REASON_LABELS: dict[str, str] = {
    "same_city": "même localité",
    "same_property_type": "même type",
    "similar_address": "adresse très proche",
    "similar_title": "titre très proche",
    "close_price": "prix proche (±8 %)",
    "close_area": "surface proche (±8 %)",
    "close_rooms": "même nombre de pièces (±0,5)",
}


@dataclass(frozen=True)
class DuplicatePair:
    first: Property
    second: Property
    score: int  # en %
    reasons: list[str] = field(default_factory=list)


def _canton(row: Property) -> str | None:
    value = (row.raw_data or {}).get("detected_canton")
    return str(value).upper() if value else None


def _dec(value) -> Decimal | None:
    return Decimal(str(value)) if value is not None else None


def candidate_of(row: Property) -> ListingCandidate:
    return ListingCandidate(
        title=row.title,
        property_type=row.property_type,
        city=row.city,
        price_chf=_dec(row.price_chf),
        rooms=_dec(row.rooms),
        living_area_m2=_dec(row.living_area_m2),
        address_full=row.address_full,
        detected_canton=_canton(row),
    )


def _evidence(a: ListingCandidate, b: ListingCandidate) -> int:
    pairs = (
        (a.address_full, b.address_full),
        (a.title, b.title),
        (a.price_chf, b.price_chf),
        (a.living_area_m2, b.living_area_m2),
        (a.rooms, b.rooms),
    )
    return sum(1 for x, y in pairs if x is not None and y is not None)


def _bucket_key(row: Property) -> str | None:
    if row.city and row.city.strip():
        return "city:" + row.city.strip().lower()
    if row.postal_code and row.postal_code.strip():
        return "npa:" + row.postal_code.strip()
    return None


def find_duplicate_pairs_in(
    rows: list[Property], *, threshold: int = DEFAULT_THRESHOLD, limit: int = MAX_PAIRS
) -> tuple[list[DuplicatePair], int]:
    """Paires de score ≥ ``threshold`` %, triées par score décroissant. Retourne (paires, total)."""
    buckets: dict[str, list[tuple[Property, ListingCandidate]]] = defaultdict(list)
    for row in rows:
        key = _bucket_key(row)
        if key:
            buckets[key].append((row, candidate_of(row)))

    found: list[DuplicatePair] = []
    for members in buckets.values():
        for (row_a, cand_a), (row_b, cand_b) in combinations(members, 2):
            if _evidence(cand_a, cand_b) < MIN_EVIDENCE:
                continue
            result = score_pair(cand_a, cand_b)
            score = round(result.score * 100)
            if score < threshold:
                continue
            first, second = sorted((row_a, row_b), key=lambda r: (r.first_seen_at, str(r.id)))
            found.append(DuplicatePair(first, second, score, list(result.reasons)))

    found.sort(key=lambda p: (-p.score, p.first.first_seen_at, str(p.first.id)))
    return found[:limit], len(found)


async def find_duplicate_pairs(
    session: AsyncSession, *, threshold: int = DEFAULT_THRESHOLD, limit: int = MAX_PAIRS
) -> tuple[list[DuplicatePair], int]:
    rows = list((await session.execute(select(Property))).scalars().all())
    return find_duplicate_pairs_in(rows, threshold=threshold, limit=limit)
