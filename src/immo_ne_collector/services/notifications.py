"""E-mail de notification envoyé à l'utilisateur après une collecte (smtplib).

Destinataire : l'adresse de notification enregistrée dans « Mon compte » (``app_settings``) ;
vide = aucun e-mail. Serveur : les réglages ``SMTP_*`` du ``.env`` (même configuration que le
bouton « Envoyer » de la prospection). Le sujet indique le ou les cantons concernés, ex.
« Immo Collector – NE, VD : 5 nouveaux biens ».

Ce message ne part que vers **votre propre adresse** : rien n'est jamais envoyé automatiquement
aux vendeurs ou aux agences.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from immo_ne_collector.models import Property
from immo_ne_collector.services import email_sending
from immo_ne_collector.services.app_settings import get_app_settings
from immo_ne_collector.services.email_sending import SmtpConfig

APP_URL = "http://localhost:8000"
MAX_LISTED = 30
UNKNOWN_CANTON = "?"


@dataclass
class CollectionSummary:
    new: list[Property] = field(default_factory=list)

    @property
    def by_canton(self) -> Counter:
        return Counter(_canton(p) for p in self.new)


@dataclass
class NotificationResult:
    sent: bool
    reason: str  # sent | no_recipient | not_configured | nothing_new | smtp
    subject: str | None = None
    detail: str | None = None


def _canton(prop: Property) -> str:
    return str((prop.raw_data or {}).get("detected_canton") or UNKNOWN_CANTON).upper()


def _price(prop: Property) -> str:
    if prop.price_chf is None:
        return "prix non communiqué"
    return f"CHF {int(prop.price_chf):,}".replace(",", "'")


async def summarize_new_properties(session: AsyncSession, since: datetime) -> CollectionSummary:
    rows = await session.execute(
        select(Property).where(Property.first_seen_at >= since).order_by(Property.first_seen_at)
    )
    return CollectionSummary(new=list(rows.scalars().all()))


def build_subject(cantons: list[str], new_count: int) -> str:
    where = ", ".join(cantons) if cantons else "Romandie"
    noun = "nouveau bien" if new_count == 1 else "nouveaux biens"
    return f"Immo Collector – {where} : {new_count} {noun}"


def build_body(summary: CollectionSummary) -> str:
    counts = summary.by_canton
    lines = ["Bonjour,", "", "La dernière collecte a trouvé de nouveaux biens à vendre :", ""]
    lines += [f"- {canton} : {counts[canton]}" for canton in sorted(counts)]
    lines += ["", "Détail :"]
    for prop in summary.new[:MAX_LISTED]:
        place = " ".join(x for x in (prop.postal_code, prop.city) if x) or "localité inconnue"
        lines.append(
            f"- [{_canton(prop)}] {prop.title or 'Sans titre'} – {place} – {_price(prop)}\n"
            f"  {APP_URL}/properties/{prop.id}"
        )
    if len(summary.new) > MAX_LISTED:
        lines.append(f"… et {len(summary.new) - MAX_LISTED} autre(s) : {APP_URL}/properties")
    lines += ["", "— Immo Collector (message automatique envoyé à votre propre adresse)"]
    return "\n".join(lines)


async def send_email(
    to: str,
    subject: str,
    body: str,
    *,
    config: SmtpConfig | None = None,
    send: Callable | None = None,
) -> None:
    """Envoi via smtplib, dans un thread. Lève SendError si SMTP n'est pas configuré ou refuse."""
    config = config or email_sending.smtp_config_from_settings()
    if config is None:
        raise email_sending.SendError("not_configured")
    message = email_sending.build_message(config, to, subject, body)
    send = send or email_sending.send_message_smtp
    try:
        await asyncio.to_thread(send, config, message)
    except Exception as exc:  # smtplib, réseau, TLS…
        raise email_sending.SendError("smtp", f"{type(exc).__name__}: {exc}") from exc


async def notify_after_collection(
    session: AsyncSession,
    since: datetime,
    *,
    cantons: list[str] | None = None,
    config: SmtpConfig | None = None,
    send: Callable | None = None,
) -> NotificationResult:
    """Résumé des biens apparus depuis ``since`` ; rien n'est envoyé s'il n'y en a aucun."""
    prefs = await get_app_settings(session)
    if not prefs.notification_email:
        return NotificationResult(False, "no_recipient")
    config = config or email_sending.smtp_config_from_settings()
    if config is None:
        return NotificationResult(False, "not_configured")
    summary = await summarize_new_properties(session, since)
    if not summary.new:
        return NotificationResult(False, "nothing_new")
    found = sorted(summary.by_canton)
    subject = build_subject(found or sorted(cantons or []), len(summary.new))
    try:
        await send_email(
            prefs.notification_email, subject, build_body(summary), config=config, send=send
        )
    except email_sending.SendError as exc:
        return NotificationResult(False, "smtp", subject, str(exc))
    return NotificationResult(True, "sent", subject)


async def send_test_email(
    session: AsyncSession,
    *,
    config: SmtpConfig | None = None,
    send: Callable | None = None,
) -> str:
    """E-mail d'essai vers l'adresse de notification ; retourne l'adresse. Lève SendError."""
    prefs = await get_app_settings(session)
    if not prefs.notification_email:
        raise email_sending.SendError(
            "invalid_recipient", "Enregistrez d'abord une adresse e-mail de notification."
        )
    await send_email(
        prefs.notification_email,
        "Immo Collector – e-mail de test",
        "Ceci est un e-mail de test d'Immo Collector : les notifications fonctionnent.\n"
        "Après chaque collecte, vous recevrez ici le résumé des nouveaux biens par canton.",
        config=config,
        send=send,
    )
    return prefs.notification_email
