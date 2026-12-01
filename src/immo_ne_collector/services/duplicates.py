"""Doublons probables entre biens déjà enregistrés (page /doublons), pour comparaison manuelle.

La déduplication automatique (``persistence`` → ``decide_property_match``) reste permissive : dans
le doute, elle garde deux biens séparés. Cette page liste justement ces cas douteux : les paires
de biens dont le score de similarité (``deduplication.score_pair``, RapidFuzz sur titre et
adresse + prix, surface, pièces, ville, type) dépasse un seuil. Rien n'est fusionné ici.

Seuls les biens d'une même localité (ville, sinon NPA) sont comparés : deux annonces de villes
différentes ne décrivent pas le même bien, et cela évite de comparer toutes les paires.

Une paire marquée « Ignorer cette paire » (table ``ignored_duplicates``) n'est plus proposée ;
« Rétablir » la fait revenir.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Collection
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import combinations

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from immo_ne_collector.models import IgnoredDuplicate, Property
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


PairKey = tuple[uuid.UUID, uuid.UUID]


def pair_key(a: uuid.UUID, b: uuid.UUID) -> PairKey:
    """Clé d'une paire indépendante de l'ordre (plus petit identifiant d'abord)."""
    return (a, b) if str(a) < str(b) else (b, a)


def find_duplicate_pairs_in(
    rows: list[Property],
    *,
    threshold: int = DEFAULT_THRESHOLD,
    limit: int = MAX_PAIRS,
    ignored: Collection[PairKey] = (),
) -> tuple[list[DuplicatePair], int]:
    """Paires de score ≥ ``threshold`` %, triées par score décroissant. Retourne (paires, total).

    Les paires de ``ignored`` (clés ``pair_key``) sont écartées.
    """
    ignored = set(ignored)
    buckets: dict[str, list[tuple[Property, ListingCandidate]]] = defaultdict(list)
    for row in rows:
        key = _bucket_key(row)
        if key:
            buckets[key].append((row, candidate_of(row)))

    found: list[DuplicatePair] = []
    for members in buckets.values():
        for (row_a, cand_a), (row_b, cand_b) in combinations(members, 2):
            if ignored and pair_key(row_a.id, row_b.id) in ignored:
                continue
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
    ignored = await ignored_pair_keys(session)
    return find_duplicate_pairs_in(rows, threshold=threshold, limit=limit, ignored=ignored)


async def ignored_pair_keys(session: AsyncSession) -> set[PairKey]:
    rows = await session.execute(
        select(IgnoredDuplicate.property_a_id, IgnoredDuplicate.property_b_id)
    )
    return {pair_key(a, b) for a, b in rows.all()}


async def ignore_pair(
    session: AsyncSession, a: uuid.UUID, b: uuid.UUID, *, score: int | None = None
) -> None:
    """Marque la paire comme « pas un doublon » (sans effet si elle l'est déjà)."""
    if a == b:
        raise ValueError("Une paire doit contenir deux biens différents.")
    first, second = pair_key(a, b)
    found = await session.execute(select(Property.id).where(Property.id.in_([first, second])))
    if len(found.all()) != 2:
        raise ValueError("L'un des deux biens n'existe plus : rechargez la page.")
    await session.execute(
        insert(IgnoredDuplicate)
        .values(id=uuid.uuid4(), property_a_id=first, property_b_id=second, score=score)
        .on_conflict_do_nothing(constraint="uq_ignored_duplicate_pair")
    )
    await session.commit()


async def restore_pair(session: AsyncSession, ignored_id: uuid.UUID) -> None:
    """Retire une paire de la liste des paires ignorées : elle peut de nouveau être proposée."""
    await session.execute(delete(IgnoredDuplicate).where(IgnoredDuplicate.id == ignored_id))
    await session.commit()


@dataclass(frozen=True)
class IgnoredPairView:
    id: uuid.UUID
    first: Property
    second: Property
    score: int | None


async def list_ignored_pairs(session: AsyncSession) -> list[IgnoredPairView]:
    first, second = aliased(Property), aliased(Property)
    rows = await session.execute(
        select(IgnoredDuplicate, first, second)
        .join(first, first.id == IgnoredDuplicate.property_a_id)
        .join(second, second.id == IgnoredDuplicate.property_b_id)
        .order_by(IgnoredDuplicate.ignored_at.desc())
    )
    return [IgnoredPairView(row.id, a, b, row.score) for row, a, b in rows.all()]
