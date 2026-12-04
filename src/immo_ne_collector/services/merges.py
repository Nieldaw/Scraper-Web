"""Fusion manuelle de deux biens (page /doublons) et annulation de la dernière fusion.

La déduplication automatique reste permissive : on ne fusionne **que** sur clic de l'utilisateur.

Fusionner B dans A :
- les annonces (``source_listings``), l'historique (``property_history``) et les brouillons
  d'e-mails de B passent sur A ; les prochaines collectes de ces annonces mettront donc A à jour ;
- A reçoit l'union des sources et des liens, la date de première apparition la plus ancienne,
  les notes de B à la suite des siennes, le statut « traité » si l'un des deux l'était ;
- B est supprimé. ``merge_history`` garde une copie complète de B et la liste de ce qui a bougé.

Annuler (la plus récente fusion non annulée) recrée B à l'identique, avec le même identifiant,
lui rend ses annonces, son historique et ses brouillons, et remet les champs modifiés de A.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import DateTime, Numeric, Uuid, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from immo_ne_collector.models import (
    EmailDraft,
    MergeHistory,
    Property,
    PropertyHistory,
    PropertyNote,
    SourceListing,
)

# Champs de A que la fusion peut modifier (et que l'annulation remet).
KEPT_FIELDS = (
    "sources",
    "source_urls",
    "first_seen_at",
    "notes",
    "notes_updated_at",
    "is_processed",
)


class MergeError(ValueError):
    """Fusion ou annulation impossible (message affiché tel quel)."""


@dataclass
class MergeResult:
    kept_id: uuid.UUID
    merged_id: uuid.UUID
    listings: int
    history: int
    drafts: int


def _to_json(value: Any) -> Any:
    if isinstance(value, datetime | date):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, uuid.UUID):
        return str(value)
    return value


def _snapshot(prop: Property, fields: tuple[str, ...] | None = None) -> dict:
    columns = Property.__table__.columns
    names = fields or tuple(c.key for c in columns)
    return {name: _to_json(getattr(prop, name)) for name in names}


def _from_json(snapshot: dict) -> dict:
    """Valeurs Python à partir d'une copie JSON (dates, décimaux, UUID)."""
    values = {}
    for column in Property.__table__.columns:
        if column.key not in snapshot:
            continue
        value = snapshot[column.key]
        if value is not None:
            if isinstance(column.type, DateTime):
                value = datetime.fromisoformat(value)
            elif isinstance(column.type, Numeric) and column.type.asdecimal:  # pas Float
                value = Decimal(value)
            elif isinstance(column.type, Uuid):  # id et toute future colonne UUID
                value = uuid.UUID(value)
        values[column.key] = value
    return values


def _union(first: list | None, second: list | None) -> list:
    return list(dict.fromkeys([*(first or []), *(second or [])]))


def _notes_block(title: str | None, notes: str) -> str:
    return f"[Notes du bien fusionné « {title or 'sans titre'} »]\n{notes}"


def _merged_notes(kept: Property, merged: Property) -> str | None:
    if not merged.notes:
        return kept.notes
    added = _notes_block(merged.title, merged.notes)
    return f"{kept.notes}\n\n{added}" if kept.notes else added


async def _ids(session: AsyncSession, model, property_id: uuid.UUID) -> list[str]:
    rows = await session.execute(select(model.id).where(model.property_id == property_id))
    return [str(value) for value in rows.scalars().all()]


async def merge_properties(
    session: AsyncSession, keep_id: uuid.UUID, merge_id: uuid.UUID, *, score: int | None = None
) -> MergeResult:
    if keep_id == merge_id:
        raise MergeError("Un bien ne peut pas être fusionné avec lui-même.")
    kept = await session.get(Property, keep_id)
    merged = await session.get(Property, merge_id)
    if kept is None or merged is None:
        raise MergeError("L'un des deux biens n'existe plus : rechargez la page.")

    moved = {
        "listings": await _ids(session, SourceListing, merge_id),
        "history": await _ids(session, PropertyHistory, merge_id),
        "drafts": await _ids(session, EmailDraft, merge_id),
        "notes": await _ids(session, PropertyNote, merge_id),
    }
    entry = MergeHistory(
        kept_property_id=keep_id,
        merged_property_id=merge_id,
        score=score,
        kept_title=kept.title,
        merged_title=merged.title,
        merged_snapshot=_snapshot(merged),
        kept_before=_snapshot(kept, KEPT_FIELDS),
        moved=moved,
    )
    for model in (SourceListing, PropertyHistory, EmailDraft, PropertyNote):
        await session.execute(
            update(model)
            .where(model.property_id == merge_id)
            .values(property_id=keep_id)
            .execution_options(synchronize_session=False)
        )

    kept.sources = _union(kept.sources, merged.sources)
    kept.source_urls = _union(kept.source_urls, merged.source_urls)
    kept.first_seen_at = min(kept.first_seen_at, merged.first_seen_at)
    if merged.notes:
        kept.notes = _merged_notes(kept, merged)
        kept.notes_updated_at = datetime.now(UTC)
    kept.is_processed = bool(kept.is_processed or merged.is_processed)

    session.add(entry)
    await session.flush()
    await session.delete(merged)
    await session.commit()
    return MergeResult(
        keep_id, merge_id, len(moved["listings"]), len(moved["history"]), len(moved["drafts"])
    )


async def last_merge(session: AsyncSession) -> MergeHistory | None:
    """Fusion la plus récente pas encore annulée."""
    result = await session.execute(
        select(MergeHistory)
        .where(MergeHistory.undone_at.is_(None))
        .order_by(MergeHistory.merged_at.desc())
        .limit(1)
    )
    return result.scalar_one_or_none()


async def undo_last_merge(session: AsyncSession) -> MergeHistory:
    entry = await last_merge(session)
    if entry is None:
        raise MergeError("Aucune fusion à annuler.")
    if await session.get(Property, entry.merged_property_id) is not None:
        raise MergeError("Le bien fusionné existe déjà : cette fusion semble déjà annulée.")
    kept = await session.get(Property, entry.kept_property_id)

    session.add(Property(**_from_json(entry.merged_snapshot)))
    await session.flush()

    target = entry.merged_property_id
    moves = (
        (SourceListing, entry.moved.get("listings", [])),
        (PropertyHistory, entry.moved.get("history", [])),
        (EmailDraft, entry.moved.get("drafts", [])),
        (PropertyNote, entry.moved.get("notes", [])),  # absent des fusions d'avant V4
    )
    for model, ids in moves:
        if ids:
            await session.execute(
                update(model)
                .where(model.id.in_([uuid.UUID(i) for i in ids]))
                .values(property_id=target)
                .execution_options(synchronize_session=False)
            )

    if kept is not None:
        before = _from_json(entry.kept_before)
        # Les sources/liens ajoutés depuis la fusion par une collecte de A sont gardés.
        merged_sources = set(entry.merged_snapshot.get("sources") or [])
        merged_urls = set(entry.merged_snapshot.get("source_urls") or [])
        kept.sources = _union(
            before.get("sources"),
            [s for s in kept.sources or [] if s not in merged_sources],
        )
        kept.source_urls = _union(
            before.get("source_urls"),
            [u for u in kept.source_urls or [] if u not in merged_urls],
        )
        kept.first_seen_at = before["first_seen_at"]
        kept.is_processed = before["is_processed"]
        # Notes : on retire seulement le bloc ajouté (les notes écrites depuis sont gardées).
        snap = entry.merged_snapshot
        if snap.get("notes") and kept.notes:
            block = _notes_block(snap.get("title"), snap["notes"])
            notes = kept.notes.replace(f"\n\n{block}", "").replace(block, "").strip()
            kept.notes = notes or None
            if kept.notes == before.get("notes"):
                kept.notes_updated_at = before.get("notes_updated_at")

    entry.undone_at = datetime.now(UTC)
    await session.commit()
    return entry
