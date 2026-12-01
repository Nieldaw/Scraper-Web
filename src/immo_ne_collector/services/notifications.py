"""E-mail de notification envoyé à l'utilisateur après une collecte (smtplib).

Destinataire : l'adresse de notification enregistrée dans « Mon compte » (``app_settings``) ;
vide = aucun e-mail. Serveur : les réglages ``SMTP_*`` du ``.env`` (même configuration que le
bouton « Envoyer » de la prospection). Le sujet indique le ou les cantons concernés, ex.
« Immopulse – NE, VD : 5 nouveaux biens » (nom de l'application : ``APP_NAME``).

Alerte d'erreur : si une étape de la collecte échoue (FAILED) ou n'aboutit qu'en partie
(PARTIAL, ex. site qui bloque), un e-mail séparé part à ``ERROR_NOTIFICATION_EMAIL`` (config),
avec un sujet commençant par « [ERREUR] <APP_NAME> » pour une règle de filtrage Gmail.

Ces messages ne partent que vers **vos propres adresses** : rien n'est jamais envoyé
automatiquement aux vendeurs ou aux agences.
"""

from __future__ import annotations

import asyncio
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from immo_ne_collector.config import display_name, get_settings
from immo_ne_collector.models import DailyRun, Property
from immo_ne_collector.services import email_sending
from immo_ne_collector.services.app_settings import get_app_settings
from immo_ne_collector.services.email_sending import SmtpConfig

APP_URL = "http://localhost:8000"
MAX_LISTED = 30
UNKNOWN_CANTON = "?"
ERROR_STATUSES = ("FAILED", "PARTIAL")
MAX_ERROR_TEXT = 1500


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


def error_subject_prefix() -> str:
    """« [ERREUR] Immopulse » : début fixe du sujet des alertes, pour un filtre Gmail."""
    return f"[ERREUR] {display_name()}"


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
    return f"{display_name()} – {where} : {new_count} {noun}"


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
    lines += ["", f"— {display_name()} (message automatique envoyé à votre propre adresse)"]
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
        f"{display_name()} – e-mail de test",
        f"Ceci est un e-mail de test de {display_name()} : les notifications fonctionnent.\n"
        "Après chaque collecte, vous recevrez ici le résumé des nouveaux biens par canton.",
        config=config,
        send=send,
    )
    return prefs.notification_email


# --- Alerte d'erreur de collecte --------------------------------------------------------------


@dataclass
class CollectionErrors:
    runs: list[DailyRun] = field(default_factory=list)
    crash: str | None = None  # exception du gestionnaire lui-même

    def __bool__(self) -> bool:
        return bool(self.runs or self.crash)


def error_recipient() -> str | None:
    return (get_settings().error_notification_email or "").strip() or None


async def find_collection_errors(session: AsyncSession, since: datetime) -> CollectionErrors:
    """Runs terminés en FAILED/PARTIAL depuis ``since`` (sans les sous-runs techniques)."""
    from immo_ne_collector.services.run_diagnostics import top_level_runs

    rows = (
        (
            await session.execute(
                select(DailyRun).where(DailyRun.started_at >= since).order_by(DailyRun.started_at)
            )
        )
        .scalars()
        .all()
    )
    return CollectionErrors([r for r in top_level_runs(list(rows)) if r.status in ERROR_STATUSES])


def _run_label(run: DailyRun) -> str:
    stats = run.stats or {}
    if stats.get("via") == "daily_update":
        return "Rafraîchissement des biens"
    sources = ", ".join(stats.get("sources") or [])
    prefix = "Apify" if stats.get("via") == "apify" else "Collecte"
    return f"{prefix} ({sources})" if sources else prefix


def _clip(text: str) -> str:
    text = text.strip()
    return text if len(text) <= MAX_ERROR_TEXT else text[: MAX_ERROR_TEXT - 1] + "…"


def build_error_subject(cantons: list[str], errors: CollectionErrors) -> str:
    where = ", ".join(cantons) if cantons else "Romandie"
    failed = errors.crash or any(r.status == "FAILED" for r in errors.runs)
    what = "collecte en échec" if failed else "collecte incomplète"
    return f"{error_subject_prefix()} – {where} : {what}"


def build_error_body(errors: CollectionErrors, log_name: str | None = None) -> str:
    lines = ["Bonjour,", "", "La dernière collecte a rencontré un problème :", ""]
    if errors.crash:
        lines += ["Le gestionnaire de collecte s'est arrêté :", _clip(errors.crash), ""]
    for run in errors.runs:
        stats = run.stats or {}
        cantons = ", ".join(stats.get("cantons") or []) or "?"
        lines.append(f"■ {_run_label(run)} – {cantons} – statut {run.status}")
        for detail in stats.get("details") or []:
            for issue in detail.get("issues") or []:
                if issue.get("level") != "error":
                    continue
                where = f"{detail.get('source', '?')} {detail.get('canton', '')}".strip()
                lines.append(f"  - [{where}] {issue.get('message', '')}")
                if issue.get("hint"):
                    lines.append(f"    Conseil : {issue['hint']}")
        if run.error:
            lines.append("  " + _clip(run.error).replace("\n", "\n  "))
        lines.append("")
    if log_name:
        lines.append(f"Journal : data/logs/{log_name}")
    lines += [
        f"Détails : {APP_URL}/runs",
        "",
        f"— {display_name()} (alerte automatique envoyée à votre propre adresse)",
    ]
    return "\n".join(lines)


async def notify_collection_errors(
    session: AsyncSession,
    since: datetime,
    *,
    cantons: list[str] | None = None,
    crash: str | None = None,
    log_name: str | None = None,
    config: SmtpConfig | None = None,
    send: Callable | None = None,
) -> NotificationResult:
    """E-mail « [ERREUR] <APP_NAME> … » si une étape a échoué ; rien si tout va bien."""
    to = error_recipient()
    if not to:
        return NotificationResult(False, "no_recipient")
    errors = await find_collection_errors(session, since)
    errors.crash = crash
    if not errors:
        return NotificationResult(False, "no_error")
    config = config or email_sending.smtp_config_from_settings()
    if config is None:
        return NotificationResult(False, "not_configured")
    subject = build_error_subject(sorted(cantons or []), errors)
    try:
        await send_email(to, subject, build_error_body(errors, log_name), config=config, send=send)
    except email_sending.SendError as exc:
        return NotificationResult(False, "smtp", subject, str(exc))
    return NotificationResult(True, "sent", subject)


async def send_test_error_email(
    *, config: SmtpConfig | None = None, send: Callable | None = None
) -> str:
    """Alerte d'erreur fictive (pour régler la règle Gmail) ; retourne l'adresse. Lève SendError."""
    to = error_recipient()
    if not to:
        raise email_sending.SendError(
            "invalid_recipient", "ERROR_NOTIFICATION_EMAIL est vide dans le .env."
        )
    await send_email(
        to,
        f"{error_subject_prefix()} – test",
        f"Ceci est une alerte d'erreur de test de {display_name()} : aucune collecte n'a échoué.\n"
        f"Les vraies alertes ont un sujet commençant par « {error_subject_prefix()} ».",
        config=config,
        send=send,
    )
    return to
