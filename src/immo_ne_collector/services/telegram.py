"""Envoi de messages Telegram via l'API Bot (``sendMessage``), avec httpx.

Configuration dans le ``.env`` : ``TELEGRAM_BOT_TOKEN`` (donné par @BotFather) et
``TELEGRAM_CHAT_ID`` (votre conversation avec le bot). Sans l'un des deux, rien n'est envoyé.
Les messages ne partent que vers **votre propre conversation** ; le jeton n'apparaît jamais dans
les erreurs ni les journaux.
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from immo_ne_collector.config import Settings, get_settings

API_URL = "https://api.telegram.org/bot{token}/sendMessage"
MAX_LENGTH = 4096  # limite de l'API Telegram
TIMEOUT_SECONDS = 15.0


class TelegramError(Exception):
    """``code`` : not_configured | http | api."""

    def __init__(self, code: str, detail: str | None = None) -> None:
        super().__init__(detail or code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class TelegramConfig:
    token: str
    chat_id: str

    def __repr__(self) -> str:  # jamais le jeton dans un journal
        return f"TelegramConfig(chat_id={self.chat_id!r}, token=***)"


def telegram_config_from_settings(settings: Settings | None = None) -> TelegramConfig | None:
    settings = settings or get_settings()
    token = (settings.telegram_bot_token or "").strip()
    chat_id = (settings.telegram_chat_id or "").strip()
    if not token or not chat_id:
        return None
    return TelegramConfig(token=token, chat_id=chat_id)


def _truncate(text: str) -> str:
    return text if len(text) <= MAX_LENGTH else text[: MAX_LENGTH - 1] + "…"


async def send_telegram(
    text: str,
    *,
    config: TelegramConfig | None = None,
    client: httpx.AsyncClient | None = None,
) -> None:
    """Envoie ``text`` (texte brut) ; lève TelegramError sans jamais exposer le jeton."""
    config = config or telegram_config_from_settings()
    if config is None:
        raise TelegramError(
            "not_configured", "TELEGRAM_BOT_TOKEN ou TELEGRAM_CHAT_ID absent du .env."
        )
    payload = {
        "chat_id": config.chat_id,
        "text": _truncate(text),
        "disable_web_page_preview": True,
    }
    url = API_URL.format(token=config.token)
    try:
        if client is None:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as own:
                response = await own.post(url, json=payload)
        else:
            response = await client.post(url, json=payload)
    except httpx.HTTPError as exc:  # le message d'httpx contient l'URL, donc le jeton
        raise TelegramError("http", f"Telegram injoignable ({type(exc).__name__}).") from None
    try:
        data = response.json()
    except ValueError:
        data = {}
    if response.status_code != 200 or not data.get("ok"):
        description = str(data.get("description") or f"HTTP {response.status_code}")
        raise TelegramError(
            "api", f"Telegram a refusé le message : {description.replace(config.token, '***')}"
        )
