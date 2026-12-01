"""Alerte Telegram immédiate quand un nouveau bien correspond à un mandat de recherche actif.

Appelé par le gestionnaire de collecte après **chaque étape** (scrapers natifs, Apify…), sans
attendre la fin du rafraîchissement : les biens apparus depuis le début de la collecte sont
comparés aux mandats actifs (mêmes critères que la page Mandats). Chaque paire mandat ↔ bien
n'est signalée qu'une fois (table ``mandate_alerts``, remplie seulement si l'envoi réussit).
Seuls les **nouveaux** biens comptent : une baisse de prix ne déclenche rien (désactivé en V2).
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from immo_ne_collector.config import display_name
from immo_ne_collector.models import MandateAlert, Property, SearchMandate
from immo_ne_collector.services.mandates import _criteria_from_mandate, _matches_criteria
from immo_ne_collector.services.notifications import APP_URL, _canton, _price
from immo_ne_collector.services.telegram import (
    TelegramConfig,
    TelegramError,
    send_telegram,
    telegram_config_from_settings,
)

MAX_MESSAGES = 10  # au-delà, un seul message récapitulatif (pas d'avalanche)
PAUSE_SECONDS = 1.0  # Telegram limite à ~1 message/s par conversation


@dataclass
class MandateMatch:
    property: Property
    mandates: list[SearchMandate] = field(default_factory=list)


@dataclass
class MandateAlertResult:
    reason: str  # sent | not_configured | no_match | telegram
    sent: int = 0
    matches: int = 0
    detail: str | None = None


async def find_new_matches(session: AsyncSession, since: datetime) -> list[MandateMatch]:
    """Nouveaux biens (depuis ``since``) correspondant à un mandat actif, pas encore signalés."""
    mandates = (
        (await session.execute(select(SearchMandate).where(SearchMandate.is_active.is_(True))))
        .scalars()
        .all()
    )
    if not mandates:
        return []
    props = (
        (
            await session.execute(
                select(Property)
                .where(Property.first_seen_at >= since)
                .order_by(Property.first_seen_at)
            )
        )
        .scalars()
        .all()
    )
    if not props:
        return []
    already = {
        (row.mandate_id, row.property_id)
        for row in (
            await session.execute(
                select(MandateAlert).where(MandateAlert.property_id.in_([p.id for p in props]))
            )
        ).scalars()
    }
    criteria = [(m, _criteria_from_mandate(m)) for m in mandates]
    matches: list[MandateMatch] = []
    for prop in props:
        hits = [
            m
            for m, c in criteria
            if (m.id, prop.id) not in already and _matches_criteria(prop, c)[0]
        ]
        if hits:
            matches.append(MandateMatch(prop, hits))
    return matches


def _number(value) -> str:
    return f"{float(value):g}"


def build_message(match: MandateMatch) -> str:
    prop = match.property
    names = ", ".join(f"« {m.name} »" for m in match.mandates)
    noun = "Mandat" if len(match.mandates) == 1 else "Mandats"
    place = " ".join(x for x in (prop.postal_code, prop.city) if x) or "localité inconnue"
    facts = [f"[{_canton(prop)}] {place}"]
    if prop.rooms is not None:
        facts.append(f"{_number(prop.rooms)} pces")
    if prop.living_area_m2 is not None:
        facts.append(f"{_number(prop.living_area_m2)} m²")
    facts.append(_price(prop))
    lines = [
        f"🎯 {display_name()} – {noun} {names} : nouveau bien",
        prop.title or "Sans titre",
        " · ".join(facts),
        f"{APP_URL}/properties/{prop.id}",
    ]
    if prop.source_urls:
        lines.append(f"Annonce : {prop.source_urls[0]}")
    return "\n".join(lines)


def build_digest(matches: list[MandateMatch]) -> str:
    lines = [f"🎯 Et {len(matches)} autre(s) nouveau(x) bien(s) correspondant à vos mandats :"]
    for match in matches[:30]:
        prop = match.property
        lines.append(f"- [{_canton(prop)}] {prop.title or 'Sans titre'} – {_price(prop)}")
    lines.append(f"{APP_URL}/mandates")
    return "\n".join(lines)


def _record(session: AsyncSession, matches: list[MandateMatch]) -> None:
    for match in matches:
        for mandate in match.mandates:
            session.add(MandateAlert(mandate_id=mandate.id, property_id=match.property.id))


async def alert_new_mandate_matches(
    session: AsyncSession,
    since: datetime,
    *,
    config: TelegramConfig | None = None,
    send=None,
    pause: float = PAUSE_SECONDS,
) -> MandateAlertResult:
    """Signale sur Telegram les nouvelles correspondances ; ``send(text)`` remplaçable en test."""
    config = config or telegram_config_from_settings()
    if config is None and send is None:
        return MandateAlertResult("not_configured")
    matches = await find_new_matches(session, since)
    if not matches:
        return MandateAlertResult("no_match")

    async def deliver(text: str) -> None:
        if send is not None:
            await send(text)
        else:
            await send_telegram(text, config=config)

    if len(matches) <= MAX_MESSAGES:
        single, rest = matches, []
    else:  # 9 messages détaillés + 1 récapitulatif
        single, rest = matches[: MAX_MESSAGES - 1], matches[MAX_MESSAGES - 1 :]
    sent = 0
    try:
        for index, match in enumerate(single):
            if index and pause:
                await asyncio.sleep(pause)
            await deliver(build_message(match))
            _record(session, [match])
            sent += 1
        if rest:
            if pause:
                await asyncio.sleep(pause)
            await deliver(build_digest(rest))
            _record(session, rest)
            sent += 1
    except TelegramError as exc:
        await session.commit()  # garde la trace de ce qui est parti
        return MandateAlertResult("telegram", sent, len(matches), exc.detail)
    await session.commit()
    return MandateAlertResult("sent", sent, len(matches))


async def send_test_message(*, config: TelegramConfig | None = None) -> None:
    """Message d'essai (bouton de « Mon compte ») ; lève TelegramError."""
    await send_telegram(
        f"✅ {display_name()} : Telegram fonctionne.\n"
        "Vous recevrez ici une alerte dès qu'un nouveau bien correspond à un mandat actif.",
        config=config,
    )
