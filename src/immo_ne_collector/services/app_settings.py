"""Préférences de l'application stockées en base (table ``app_settings``, une seule ligne).

Modifiables dans « Mon compte » : heure de la collecte automatique et adresse qui reçoit le
résumé envoyé après chaque collecte. Les secrets (clés, mot de passe SMTP) restent dans ``.env``.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from immo_ne_collector.models import AppSettings
from immo_ne_collector.services.email_sending import is_valid_email

SETTINGS_ID = 1
_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


async def get_app_settings(session: AsyncSession) -> AppSettings:
    """La ligne de préférences ; créée vide (tout désactivé) au premier accès."""
    row = await session.get(AppSettings, SETTINGS_ID)
    if row is None:
        row = AppSettings(id=SETTINGS_ID)
        session.add(row)
        await session.commit()
    return row


def clean_time(value: str | None) -> str | None:
    value = (value or "").strip()
    if not value:
        return None
    if len(value) == 4 and value[1] == ":":  # « 7:30 » -> « 07:30 »
        value = "0" + value
    if not _TIME_RE.match(value):
        raise ValueError("Heure de collecte : format HH:MM attendu (ex. 07:30).")
    return value


def clean_email(value: str | None) -> str | None:
    value = (value or "").strip()
    if not value:
        return None
    if not is_valid_email(value):
        raise ValueError("Adresse e-mail de notification invalide.")
    return value


async def save_app_settings(
    session: AsyncSession, *, collect_time: str | None, notification_email: str | None
) -> AppSettings:
    """Valide puis enregistre (ValueError avec un message lisible si une valeur est invalide)."""
    time_value = clean_time(collect_time)
    email_value = clean_email(notification_email)
    row = await get_app_settings(session)
    if row.collect_time != time_value:
        row.last_scheduled_run_on = None  # nouvelle heure : elle compte dès aujourd'hui
    row.collect_time = time_value
    row.notification_email = email_value
    row.updated_at = datetime.now(UTC)
    await session.commit()
    return row
