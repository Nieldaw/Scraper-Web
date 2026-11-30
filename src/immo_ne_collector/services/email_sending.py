"""Envoi SMTP d'un brouillon validé, au contact de l'agence de l'annonce.

Garde-fous : seul un brouillon **validé** peut partir, sur clic explicite ; le texte ne doit plus
contenir de marque « [Votre nom] »/« [Votre agence] » ; le destinataire est une adresse unique et
valide (pré-remplie avec l'e-mail de l'agence s'il figure dans l'annonce, modifiable). Après envoi,
le brouillon passe à « envoyé » avec la date et le destinataire.
"""

from __future__ import annotations

import asyncio
import re
import smtplib
import ssl
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid, parseaddr
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from immo_ne_collector.config import Settings, get_settings
from immo_ne_collector.models import EmailDraft, EmailDraftStatus, Property

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")
_PLACEHOLDER_RE = re.compile(r"\[(?:Votre|Vos)\b[^\]]*\]", re.IGNORECASE)
_SUBJECT_RE = re.compile(r"^\s*objet\s*:\s*(?P<subject>.+?)\s*$", re.IGNORECASE)
DEFAULT_SUBJECT = "Votre bien à vendre"
_AGENCY_EMAIL_KEYS = (
    "agency_email", "contact_email", "advertiser_email", "seller_email", "email",
    "agency.email", "advertiser.email", "seller.email", "contact.email", "lister.email",
)  # fmt: skip

# Codes d'erreur → message affiché sur /prospection.
SEND_ERRORS = {
    "not_configured": "L'envoi n'est pas configuré (SMTP_HOST et SMTP_FROM manquants) : "
    "envoyez le message depuis votre messagerie puis cliquez sur « Marquer comme envoyé ».",
    "not_validated": "Seul un brouillon validé peut être envoyé.",
    "invalid_recipient": "Adresse du destinataire invalide.",
    "placeholders": "Le texte contient encore « [Votre nom] » ou « [Votre agence] ». "
    "Configurez EMAIL_SENDER_NAME / EMAIL_SENDER_AGENCY ou régénérez le brouillon.",
    "empty": "Le brouillon est vide.",
    "smtp": "Le serveur d'e-mail a refusé l'envoi.",
}


class SendError(Exception):
    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(detail or SEND_ERRORS.get(code, code))
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class SmtpConfig:
    host: str
    port: int
    sender: str
    user: str | None = None
    password: str | None = None
    starttls: bool = True
    use_ssl: bool = False
    timeout: float = 20.0


def smtp_config_from_settings(settings: Settings | None = None) -> SmtpConfig | None:
    """Configuration SMTP, ou ``None`` si l'envoi n'est pas configuré."""
    s = settings or get_settings()
    if not (s.smtp_host and s.smtp_from):
        return None
    return SmtpConfig(
        host=s.smtp_host,
        port=s.smtp_port,
        sender=s.smtp_from,
        user=s.smtp_user or None,
        password=s.smtp_password or None,
        starttls=s.smtp_starttls,
        use_ssl=s.smtp_ssl,
        timeout=s.smtp_timeout_seconds,
    )


def is_valid_email(value: str | None) -> bool:
    return bool(value) and len(value) <= 320 and bool(EMAIL_RE.match(value.strip()))


def split_subject_body(text: str) -> tuple[str, str]:
    """« Objet : … » en première ligne → (objet, corps). Sinon objet par défaut."""
    lines = text.strip().splitlines()
    if lines:
        match = _SUBJECT_RE.match(lines[0])
        if match:
            return match.group("subject"), "\n".join(lines[1:]).strip()
    return DEFAULT_SUBJECT, text.strip()


def find_placeholders(text: str) -> list[str]:
    return _PLACEHOLDER_RE.findall(text or "")


def _lookup(data: Mapping[str, Any], path: str) -> Any:
    value: Any = data
    for part in path.split("."):
        if not isinstance(value, Mapping):
            return None
        value = value.get(part)
    return value


def extract_agency_email(raw_datas: Iterable[Mapping[str, Any] | None]) -> str | None:
    """Première adresse e-mail d'agence trouvée dans les données publiques de l'annonce."""
    for raw in raw_datas:
        if not isinstance(raw, Mapping):
            continue
        for key in _AGENCY_EMAIL_KEYS:
            value = _lookup(raw, key)
            if isinstance(value, str) and is_valid_email(value):
                return value.strip()
    return None


def agency_email_for_property(prop: Property | None) -> str | None:
    if prop is None:
        return None
    listings = prop.__dict__.get("listings") or []  # sans déclencher de chargement paresseux
    return extract_agency_email([prop.raw_data, *(listing.raw_data for listing in listings)])


def build_message(config: SmtpConfig, to: str, subject: str, body: str) -> EmailMessage:
    message = EmailMessage()
    message["From"] = config.sender
    message["To"] = to
    message["Subject"] = subject
    message["Date"] = formatdate(localtime=True)
    domain = parseaddr(config.sender)[1].rpartition("@")[2] or None
    message["Message-ID"] = make_msgid(domain=domain)
    message.set_content(body)
    return message


def send_message_smtp(config: SmtpConfig, message: EmailMessage) -> None:
    """Envoi bloquant (à appeler dans un thread)."""
    context = ssl.create_default_context()
    if config.use_ssl:
        server: smtplib.SMTP = smtplib.SMTP_SSL(
            config.host, config.port, timeout=config.timeout, context=context
        )
    else:
        server = smtplib.SMTP(config.host, config.port, timeout=config.timeout)
    with server:
        if config.starttls and not config.use_ssl:
            server.starttls(context=context)
        if config.user and config.password:
            server.login(config.user, config.password)
        server.send_message(message)


Sender = Callable[[SmtpConfig, EmailMessage], None]


async def send_draft(
    session: AsyncSession,
    draft_id: UUID,
    recipient: str,
    *,
    config: SmtpConfig | None = None,
    sender: Sender = send_message_smtp,
) -> EmailDraft | None:
    """Envoie un brouillon validé. ``None`` si inconnu ; ``SendError`` si refusé ou en échec."""
    config = config or smtp_config_from_settings()
    draft = (
        await session.execute(
            select(EmailDraft)
            .options(selectinload(EmailDraft.property))
            .where(EmailDraft.id == draft_id)
            .with_for_update(of=EmailDraft)  # deux clics simultanés n'envoient pas deux fois
        )
    ).scalar_one_or_none()
    if draft is None:
        return None
    if config is None:
        raise SendError("not_configured")
    if draft.status != EmailDraftStatus.VALIDATED.value:
        raise SendError("not_validated")
    recipient = (recipient or "").strip()
    if not is_valid_email(recipient):
        raise SendError("invalid_recipient")
    if find_placeholders(draft.generated_text):
        raise SendError("placeholders")
    subject, body = split_subject_body(draft.generated_text)
    if not body:
        raise SendError("empty")
    message = build_message(config, recipient, subject, body)
    try:
        await asyncio.to_thread(sender, config, message)
    except (smtplib.SMTPException, OSError) as exc:
        await session.rollback()
        raise SendError("smtp", f"{SEND_ERRORS['smtp']} ({exc.__class__.__name__}: {exc})") from exc
    draft.status = EmailDraftStatus.SENT.value
    draft.sent_at = datetime.now(UTC)
    draft.sent_to = recipient
    await session.commit()
    return draft
