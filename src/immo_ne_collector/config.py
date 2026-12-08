from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict

# Modèle Claude par défaut (brouillons d'e-mails et chat) si ANTHROPIC_MODEL n'est pas défini.
DEFAULT_ANTHROPIC_MODEL = "claude-opus-5-5"
# Modèle du chat si CHAT_MODEL est vide : Haiku, le moins cher (questions courtes -> SQL).
DEFAULT_CHAT_MODEL = "claude-haiku-5-5"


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
    # API Anthropic (brouillons d'e-mails et chat) : seul endroit où ces variables sont lues.
    anthropic_api_key: str | None = None  # ANTHROPIC_API_KEY
    anthropic_model: str = DEFAULT_ANTHROPIC_MODEL  # ANTHROPIC_MODEL
    chat_model: str = DEFAULT_CHAT_MODEL  # CHAT_MODEL : modèle du chat ; vide = Haiku
    email_sender_name: str | None = None  # EMAIL_SENDER_NAME : signature des brouillons
    email_sender_agency: str | None = None  # EMAIL_SENDER_AGENCY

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

    # Connexion obligatoire et jeton CSRF sur tous les POST (web/security.py). Ne désactiver
    # (AUTH_ENABLED=false) que pour les tests automatisés : l'application serait ouverte à tous.
    auth_enabled: bool = True
    # Clé de signature du cookie de session. Vide = clé aléatoire créée une fois dans
    # data/session_secret (la changer déconnecte tout le monde).
    session_secret: str | None = None
    session_max_age_days: int = 14
    # Cookie « Secure » (envoyé uniquement en HTTPS) : à activer derrière un proxy HTTPS.
    session_cookie_secure: bool = False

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


def anthropic_api_key(settings: Settings | None = None) -> str | None:
    """Clé ANTHROPIC_API_KEY (environnement ou .env) ; ``None`` si absente ou vide."""
    return ((settings or get_settings()).anthropic_api_key or "").strip() or None


def chat_model_name(settings: Settings | None = None) -> str:
    """Modèle du chat : CHAT_MODEL, sinon Haiku (indépendant d'ANTHROPIC_MODEL, qui sert
    aux brouillons d'e-mails)."""
    return ((settings or get_settings()).chat_model or "").strip() or DEFAULT_CHAT_MODEL


def display_name(settings: Settings | None = None) -> str:
    """Nom de l'application (APP_NAME) : interface, e-mails, Telegram."""
    return ((settings or get_settings()).app_name or "").strip() or DEFAULT_APP_NAME
