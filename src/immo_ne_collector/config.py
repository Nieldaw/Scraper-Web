from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Nom affiché dans la barre de navigation et le titre des pages (APP_NAME dans le .env).
    app_name: str = "Immo Collector"  # = DEFAULT_APP_NAME
    # Logo facultatif : nom d'un fichier placé dans web/static/brand/ (ex. logo.svg, logo.png).
    # Absent ou introuvable = icône par défaut.
    app_logo: str | None = None
    environment: str = "local"
    database_url: str = "postgresql+asyncpg://immo:immo@localhost:5432/immo_ne"
    inactive_after_days: int = 7
    new_window_hours: int = 24
    updated_window_hours: int = 24
    log_level: str = "INFO"
    # Coordonnées via geo.admin.ch (code postal uniquement). Désactivé dans les tests.
    geocoding_enabled: bool = True
    # Clé de l'API Anthropic (génération des brouillons d'e-mails) ; lue aussi depuis l'environnement.
    anthropic_api_key: str | None = None

    # Envoi des e-mails validés depuis /prospection (bouton « Envoyer »). Sans SMTP_HOST ni
    # SMTP_FROM, le bouton est désactivé et seul « Marquer comme envoyé » reste disponible.
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from: str | None = None  # adresse d'expédition, ex. « Claire Martin <claire@agence.ch> »
    smtp_starttls: bool = True  # port 587 ; mettre false et SMTP_SSL=true pour le port 465
    smtp_ssl: bool = False
    smtp_timeout_seconds: float = 20.0

    # Collecte automatique à l'heure choisie dans « Mon compte » (services/scheduler.py).
    scheduler_enabled: bool = True

    # E-mail d'alerte quand une collecte échoue ou n'aboutit qu'en partie (sujet commençant par
    # « [ERREUR] <APP_NAME> », pour une règle Gmail). Vide = aucune alerte d'erreur.
    error_notification_email: str | None = "Yxdrasill@gmail.com"

    # Telegram (services/telegram.py) : alerte immédiate quand un nouveau bien correspond à un
    # mandat. Jeton du bot (@BotFather) et identifiant de la conversation ; absents = désactivé.
    telegram_bot_token: str | None = None
    telegram_chat_id: str | None = None

    # Collecte via l'API Apify (scripts/collect_apify_to_db.py).
    apify_token: str | None = None
    apify_actor_id: str = "ninhothedev/swiss-real-estate-scraper"

    # OCR des photos pour retrouver une adresse manquante (pytesseract + binaire tesseract).
    ocr_enabled: bool = False
    ocr_lang: str = "fra"
    ocr_max_images: int = 3


@lru_cache
def get_settings() -> Settings:
    return Settings()


DEFAULT_APP_NAME = "Immo Collector"


def display_name(settings: Settings | None = None) -> str:
    """Nom de l'application (APP_NAME) : interface, e-mails, Telegram."""
    return ((settings or get_settings()).app_name or "").strip() or DEFAULT_APP_NAME
