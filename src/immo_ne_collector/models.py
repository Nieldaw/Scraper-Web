import uuid
from datetime import date, datetime, timezone
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from immo_ne_collector.db import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PropertyStatus(StrEnum):
    NEW = "NEW"
    ACTIVE = "ACTIVE"
    UPDATED = "UPDATED"
    INACTIVE = "INACTIVE"
    REMOVED = "REMOVED"


class SitnStatus(StrEnum):
    OK = "OK"
    AMBIGUOUS = "AMBIGUOUS"
    NOT_FOUND = "NOT_FOUND"
    NOT_ELIGIBLE_MISSING_ADDRESS = "NOT_ELIGIBLE_MISSING_ADDRESS"
    NOT_RUN = "NOT_RUN"


class Property(Base):
    __tablename__ = "properties"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    title: Mapped[str | None] = mapped_column(Text)
    property_type: Mapped[str | None] = mapped_column(String(80), index=True)
    price_chf: Mapped[float | None] = mapped_column(Numeric(12, 2), index=True)
    rooms: Mapped[float | None] = mapped_column(Numeric(4, 1))
    living_area_m2: Mapped[float | None] = mapped_column(Numeric(8, 2))
    address_full: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(String(120), index=True)
    postal_code: Mapped[str | None] = mapped_column(String(10))
    sources: Mapped[list[str]] = mapped_column(JSONB, default=list)
    source_urls: Mapped[list[str]] = mapped_column(JSONB, default=list)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    last_changed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    status: Mapped[str] = mapped_column(String(30), default=PropertyStatus.NEW, index=True)
    is_processed: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=text("false"), index=True
    )
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    # Notes libres de l'utilisateur (fiche du bien) ; jamais écrasées par une collecte.
    notes: Mapped[str | None] = mapped_column(Text)
    notes_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    needs_completion: Mapped[bool] = mapped_column(Boolean, default=False)
    completion_reason: Mapped[str | None] = mapped_column(String(120))
    sitn_eligible: Mapped[bool] = mapped_column(Boolean, default=False)
    sitn_status: Mapped[str] = mapped_column(String(80), default=SitnStatus.NOT_RUN)
    sitn_bien_fonds: Mapped[str | None] = mapped_column(String(120))
    sitn_owner_name: Mapped[str | None] = mapped_column(Text)
    sitn_url: Mapped[str | None] = mapped_column(Text)
    raw_data: Mapped[dict] = mapped_column(JSONB, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, onupdate=utcnow)

    listings: Mapped[list["SourceListing"]] = relationship(back_populates="property")


class PropertyHistory(Base):
    """Une ligne par changement détecté (prix, titre, agence) d'un bien."""

    __tablename__ = "property_history"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("properties.id", ondelete="CASCADE"), index=True
    )
    field: Mapped[str] = mapped_column(String(40))  # price | title | agency
    old_value: Mapped[str | None] = mapped_column(Text)
    new_value: Mapped[str | None] = mapped_column(Text)
    source: Mapped[str | None] = mapped_column(String(100))
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)


class ApifyUsage(Base):
    """Un appel à un acteur Apify et son coût (suivi des dépenses)."""

    __tablename__ = "apify_usage"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    date: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    actor_id: Mapped[str] = mapped_column(String(200), index=True)
    cost: Mapped[Decimal] = mapped_column(Numeric(12, 4), default=Decimal("0"))  # en USD
    status: Mapped[str] = mapped_column(String(40))  # ex. SUCCEEDED, FAILED, ABORTED, TIMED-OUT
    # Site visé (homegate, immoscout, comparis, immobilier_ch, properstar) ; NULL pour les appels avant v5.
    platform: Mapped[str | None] = mapped_column(String(40), index=True)
    items: Mapped[int | None] = mapped_column(Integer)  # annonces reçues du dataset


class PropertyNote(Base):
    """Note d'un agent sur un bien (V4) : plusieurs agents peuvent annoter le même bien.

    ``user_id`` NULL : note d'un compte supprimé (ON DELETE SET NULL, la note est gardée).
    Suit le bien lors d'une fusion de doublons, et revient avec lui si la fusion est annulée.
    La colonne historique ``properties.notes`` (note partagée, d'avant les comptes) est inchangée.
    """

    __tablename__ = "property_notes"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("properties.id", ondelete="CASCADE"), index=True
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    note_text: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class EmailDraftStatus(StrEnum):
    DRAFT = "draft"  # généré, à relire
    VALIDATED = "validated"  # relu et approuvé à la main
    SENT = "sent"  # envoyé par l'utilisateur (bouton « Envoyer » ou marqué à la main)


class EmailDraft(Base):
    """Brouillon d'e-mail de contact pour un bien.

    Jamais envoyé automatiquement : l'envoi SMTP n'a lieu que sur clic « Envoyer » d'un brouillon
    validé (``sent_to`` garde alors le destinataire).
    """

    __tablename__ = "email_drafts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("properties.id", ondelete="CASCADE"), index=True
    )
    generated_text: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default=EmailDraftStatus.DRAFT, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    sent_to: Mapped[str | None] = mapped_column(String(320))

    property: Mapped["Property"] = relationship()


class SourceListing(Base):
    __tablename__ = "source_listings"
    __table_args__ = (
        UniqueConstraint("source", "source_listing_id", name="uq_source_listing_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    source: Mapped[str] = mapped_column(String(100), index=True)
    source_listing_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    url: Mapped[str] = mapped_column(Text, unique=True)
    title: Mapped[str | None] = mapped_column(Text)
    property_type: Mapped[str | None] = mapped_column(String(80))
    price_chf: Mapped[float | None] = mapped_column(Numeric(12, 2))
    rooms: Mapped[float | None] = mapped_column(Numeric(4, 1))
    living_area_m2: Mapped[float | None] = mapped_column(Numeric(8, 2))
    address_full: Mapped[str | None] = mapped_column(Text)
    city: Mapped[str | None] = mapped_column(String(120), index=True)
    postal_code: Mapped[str | None] = mapped_column(String(10))
    description: Mapped[str | None] = mapped_column(Text)
    content_hash: Mapped[str | None] = mapped_column(String(128), index=True)
    raw_data: Mapped[dict] = mapped_column(JSONB, default=dict)
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    collected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    property_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("properties.id"),
        nullable=True,
        index=True,
    )

    property: Mapped[Property | None] = relationship(back_populates="listings")


class User(Base):
    """Compte utilisateur (préparation V4 : authentification et multi-utilisateurs).

    Pas encore utilisé par l'interface : aucune route ne crée de compte ni ne vérifie de mot de
    passe. ``password_hash`` contiendra un hachage (argon2/bcrypt), jamais le mot de passe.
    """

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str] = mapped_column(String(320), unique=True, index=True)
    display_name: Mapped[str | None] = mapped_column(String(200))
    password_hash: Mapped[str | None] = mapped_column(String(255))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    mandates: Mapped[list["SearchMandate"]] = relationship(back_populates="user")


class SearchMandate(Base):
    __tablename__ = "search_mandates"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    # Propriétaire du mandat (V4). NULL = mandat partagé / créé avant les comptes utilisateurs.
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    cities: Mapped[list[str]] = mapped_column(JSONB, default=list)
    property_types: Mapped[list[str]] = mapped_column(JSONB, default=list)
    min_price_chf: Mapped[float | None] = mapped_column(Numeric(12, 2))
    max_price_chf: Mapped[float | None] = mapped_column(Numeric(12, 2))
    min_rooms: Mapped[float | None] = mapped_column(Numeric(4, 1))
    max_rooms: Mapped[float | None] = mapped_column(Numeric(4, 1))
    min_living_area_m2: Mapped[float | None] = mapped_column(Numeric(8, 2))
    max_living_area_m2: Mapped[float | None] = mapped_column(Numeric(8, 2))
    only_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    user: Mapped[User | None] = relationship(back_populates="mandates")


class DailyRun(Base):
    __tablename__ = "daily_runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(40), default="RUNNING")
    stats: Mapped[dict] = mapped_column(JSONB, default=dict)
    error: Mapped[str | None] = mapped_column(Text)


class MergeHistory(Base):
    """Fusion manuelle de deux biens (page /doublons), avec de quoi l'annuler.

    Le bien absorbé est supprimé ; ``merged_snapshot`` garde toutes ses colonnes et ``moved`` les
    identifiants des annonces, lignes d'historique et brouillons déplacés vers le bien conservé.
    ``kept_before`` garde les champs du bien conservé modifiés par la fusion.
    """

    __tablename__ = "merge_history"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    merged_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, index=True)
    # Pas de clé étrangère : le bien absorbé n'existe plus, le bien conservé peut disparaître.
    kept_property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    merged_property_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), index=True)
    score: Mapped[int | None] = mapped_column(Integer)
    kept_title: Mapped[str | None] = mapped_column(Text)
    merged_title: Mapped[str | None] = mapped_column(Text)
    merged_snapshot: Mapped[dict] = mapped_column(JSONB, default=dict)
    kept_before: Mapped[dict] = mapped_column(JSONB, default=dict)
    moved: Mapped[dict] = mapped_column(JSONB, default=dict)
    undone_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AppSettings(Base):
    """Préférences de l'application, modifiables dans « Mon compte » (une seule ligne, id = 1)."""

    __tablename__ = "app_settings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    # Heure locale (Europe/Zurich) de la collecte automatique, « HH:MM » ; vide = désactivée.
    collect_time: Mapped[str | None] = mapped_column(String(5))
    # Destinataire du résumé envoyé après chaque collecte ; vide = aucun e-mail.
    notification_email: Mapped[str | None] = mapped_column(String(320))
    last_scheduled_run_on: Mapped[date | None] = mapped_column(Date)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class IgnoredDuplicate(Base):
    """Paire marquée « pas un doublon » sur /doublons : elle n'est plus proposée.

    Les deux identifiants sont rangés (``property_a_id`` < ``property_b_id``) pour qu'une paire
    n'ait qu'une ligne, quel que soit l'ordre d'affichage.
    """

    __tablename__ = "ignored_duplicates"
    __table_args__ = (
        UniqueConstraint("property_a_id", "property_b_id", name="uq_ignored_duplicate_pair"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    property_a_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("properties.id", ondelete="CASCADE"), index=True
    )
    property_b_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("properties.id", ondelete="CASCADE"), index=True
    )
    score: Mapped[int | None] = mapped_column(Integer)
    ignored_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class MandateAlert(Base):
    """Correspondance mandat ↔ nouveau bien déjà signalée (Telegram) : jamais envoyée deux fois."""

    __tablename__ = "mandate_alerts"
    __table_args__ = (
        UniqueConstraint("mandate_id", "property_id", name="uq_mandate_alert_pair"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    mandate_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("search_mandates.id", ondelete="CASCADE"), index=True
    )
    property_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("properties.id", ondelete="CASCADE"), index=True
    )
    channel: Mapped[str] = mapped_column(String(20), default="telegram")
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
