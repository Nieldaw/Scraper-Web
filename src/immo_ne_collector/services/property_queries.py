"""Requêtes de lecture sur les biens, partagées par l'API JSON et les pages HTML."""

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any
from uuid import UUID

from sqlalchemy import case, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from immo_ne_collector.models import Property, PropertyStatus
from immo_ne_collector.services.images import extract_image_url

# Filtre d'interface -> statuts en base.
STATUS_FILTERS: dict[str, tuple[str, ...]] = {
    "new": (PropertyStatus.NEW,),
    "modified": (PropertyStatus.UPDATED,),
    "inactive": (PropertyStatus.INACTIVE, PropertyStatus.REMOVED),
}
STATUS_LABELS: dict[str, str] = {
    PropertyStatus.NEW: "new",
    PropertyStatus.ACTIVE: "active",
    PropertyStatus.UPDATED: "modified",
    PropertyStatus.INACTIVE: "inactive",
    PropertyStatus.REMOVED: "inactive",
}
SORT_LABELS: dict[str, str] = {
    "recent": "Vus récemment",
    "newest": "Date d'arrivée : plus récents",
    "oldest": "Date d'arrivée : plus anciens",
    "price_asc": "Prix croissant",
    "price_desc": "Prix décroissant",
    "area_asc": "Surface croissante",
    "area_desc": "Surface décroissante",
}
SORTS = tuple(SORT_LABELS)
# Badge « Nouveau » : bien vu pour la première fois il y a moins de 24 h.
RECENT_HOURS = 24
MAX_PAGE_SIZE = 100

__all__ = ["extract_image_url"]

# raw_data["price_status"] (posé à la collecte) -> fiabilité affichée du prix.
PRICE_STATUS_LABELS: dict[str, str] = {
    "verified": "Prix vérifié",
    "estimated": "Prix estimé",
}


def price_status_of(raw_data: Mapping[str, Any] | None) -> str | None:
    """« verified » : lu sur la fiche de l'annonce ; « estimated » : page de résultats, non vérifié.

    None quand on ne sait pas (autres sources, ou données collectées avant ce suivi) : aucune
    pastille n'est alors affichée plutôt que d'affirmer quelque chose d'inexact.
    """
    if not isinstance(raw_data, Mapping):
        return None
    raw = raw_data.get("price_status")
    if raw == "detail_page":
        return "verified"
    if raw == "unverified_search_page":
        return "estimated"
    return None


SITN_STATUS_LABELS: dict[str, str] = {
    "OK": "Parcelle identifiée",
    "AMBIGUOUS": "Plusieurs parcelles possibles",
    "NOT_FOUND": "Parcelle introuvable",
    "NOT_ELIGIBLE_MISSING_ADDRESS": "Adresse incomplète",
    "NOT_RUN": "Pas encore vérifié",
}


def sitn_status_label(status: str | None) -> str:
    if not status:
        return "–"
    return SITN_STATUS_LABELS.get(status, status)


STATUS_DISPLAY: dict[str, str] = {
    "new": "Nouveau",
    "modified": "Modifié",
    "inactive": "Plus disponible",
    "active": "Actif",
}
# Explications affichées au survol (infobulles).
TOOLTIPS: dict[str, str] = {
    "all": "Tous les biens collectés, quel que soit leur statut.",
    "new": "Vu lors d'une seule collecte jusqu'ici, sans changement depuis.",
    "modified": "Le prix, le titre, les pièces ou la surface ont changé depuis la collecte précédente.",
    "inactive": "Plus vus sur le site depuis 7 jours : probablement vendus ou retirés.",
    "active": "Toujours en ligne, sans changement récent.",
    "q": "Cherche dans le titre, la ville et l'adresse.",
    "city": "Choisissez une commune parmi celles présentes dans la base.",
    "property_type": "Appartement, maison ou terrain.",
    "canton": "Canton romand : NE, VD, GE, FR, VS ou JU.",
    "min_price": "Prix de vente minimum, en francs suisses.",
    "max_price": "Prix de vente maximum, en francs suisses.",
    "min_rooms": "Nombre minimum de pièces (ex. 3.5).",
    "unprocessed": "Masque les biens que vous avez déjà marqués comme traités.",
    "sort": "Ordre d'affichage : date (vus récemment, ou date d'arrivée), prix ou surface. "
    "Les biens sans valeur passent en dernier.",
    "agency_filter": "Agence ou annonceur indiqué dans l'annonce. La liste ne contient que "
    "les agences connues : certaines sources (Anibis) ne la donnent pas.",
    "recent_badge": "Arrivé il y a moins de 24 h : vu pour la première fois lors d'une "
    "collecte récente.",
    "btn_export": "Télécharge en CSV tous les biens qui correspondent aux filtres actuels "
    "(toutes les pages), canton compris : choisissez un canton dans « Plus de filtres » pour "
    "n'exporter que ses biens. Séparateur point-virgule, s'ouvre directement dans Excel.",
    "btn_duplicates": "Liste les paires de biens qui se ressemblent beaucoup (même localité, "
    "titre, adresse, prix, surface, pièces) pour les comparer vous-même. Rien n'est fusionné.",
    "dup_score": "Similarité entre les deux biens, de 0 à 100 %. Elle combine titre et adresse "
    "(comparaison souple des mots) avec prix, surface, pièces, localité et type.",
    "dup_ignore": "Ce n'est pas un doublon : la paire ne sera plus proposée. "
    "Réversible avec « Rétablir », en bas de la page.",
    "dup_restore": "Propose de nouveau cette paire si elle atteint le score minimal.",
    "price_down": "Baisse de prix par rapport à la valeur précédente.",
    "price_up": "Hausse de prix par rapport à la valeur précédente.",
    "dup_merge": "Garde ce bien et y rattache l'autre : ses annonces, son historique, "
    "ses brouillons et ses notes. L'autre fiche disparaît. Annulable avec « Annuler la dernière fusion ».",
    "dup_undo": "Sépare de nouveau les deux biens de la dernière fusion, exactement comme avant.",
    "pref_collect_time": "Chaque jour à cette heure, l'application lance seule une collecte "
    "(Anibis, Lookmove, RealAdvisor, Immostreet, Dreamo, Urbanhome et Aclado, toute la Romandie, 3 pages), puis rafraîchit tous les biens. "
    "Elle doit être démarrée ; si le PC était "
    "éteint, la collecte est rattrapée au démarrage, le jour même.",
    "pref_notification_email": "Après chaque collecte, cette adresse reçoit le résumé des nouveaux "
    "biens, avec les cantons dans le sujet. Rien n'est jamais envoyé aux vendeurs.",
    "pref_test_email": "Envoie un message d'essai à l'adresse de notification "
    "(réglages SMTP du .env).",
    "alert_error_email": "Si une collecte échoue ou s'arrête en partie (site qui bloque…), un "
    "e-mail dont le sujet commence par « [ERREUR] » suivi du nom de l'application part à cette adresse. "
    "Modifiable avec ERROR_NOTIFICATION_EMAIL dans le .env.",
    "alert_error_test": "Envoie une fausse alerte d'erreur, pratique pour créer la règle Gmail.",
    "alert_telegram": "Dès qu'un nouveau bien correspond à un mandat actif, un message part sur "
    "Telegram (une seule fois par bien et par mandat). Réglage : TELEGRAM_BOT_TOKEN et "
    "TELEGRAM_CHAT_ID dans le .env.",
    "alert_telegram_test": "Envoie un message d'essai à votre conversation Telegram.",
    "dup_threshold": "Score minimal affiché. 80 % montre plus de paires (avec des faux positifs) ; "
    "90 % et plus, surtout de vrais doublons.",
    "seller_agency": "Annonce publiée par une agence ou une entreprise (indiqué par le site).",
    "seller_private": "Annonce publiée depuis un compte personnel, sans nom de société : "
    "probablement un particulier. À confirmer en lisant l'annonce.",
    "seller_unknown": "Le site n'indique pas qui vend : fiche non lue ou information absente. "
    "Ce n'est pas forcément un particulier.",
    "select": "Sélectionner ce bien pour une action groupée.",
    "select_page": "Sélectionne tous les biens de la page affichée.",
    "bulk_processed": "Marque les biens sélectionnés comme traités. Réversible.",
    "bulk_unprocessed": "Remet les biens sélectionnés dans « Non traités ».",
    "bulk_refresh": "Relit maintenant la fiche de chaque bien sélectionné sur le site d'origine "
    "(Anibis uniquement), 20 biens au plus, une page par seconde. Les changements de prix "
    "apparaissent dans l'historique.",
    "verified": "Prix lu sur la fiche de l'annonce : fiable.",
    "estimated": "Prix de la page de résultats : peut être inexact. Non confirmé sur la fiche.",
    "processed": "Vous avez marqué ce bien comme traité.",
    "sitn": "Vérification de la parcelle au registre foncier (SITN). Il faut une adresse complète : rue, numéro et commune.",
    # Interface générale
    "theme": "Basculer entre le mode clair et le mode sombre. Le choix est mémorisé sur ce navigateur.",
    "tour": "Relance la visite guidée de l'interface.",
    "profile": "Votre profil : Collecteur. Ouvre le menu du compte.",
    # Fiche d'un bien
    "btn_processed": "Retire ce bien de la liste « Non traités ». Réversible à tout moment.",
    "btn_unprocessed": "Remet ce bien dans la liste « Non traités ».",
    "btn_email": "Prépare un brouillon d'e-mail pour ce bien (10 à 30 s, quelques centimes d'API). "
    "Rien n'est envoyé : le brouillon apparaît dans Prospection.",
    "btn_mandate": "Ouvre le formulaire de mandat pré-rempli : même ville et type, prix et surface ±20 %, "
    "pièces ±1.",
    "btn_original": "Ouvre l'annonce sur le site d'origine, dans un nouvel onglet.",
    "notes": "Vos notes sur ce bien (visite, appel, impressions…). Visibles seulement dans cette application.",
    "agency": "Agence ou annonceur indiqué dans l'annonce.",
    "sources": "Un même bien peut être publié sur plusieurs sites : les doublons probables sont "
    "regroupés, prudemment.",
    # Collectes
    "run_SUCCESS": "Toutes les sources ont répondu sans problème.",
    "run_WARNING": "La collecte a abouti, mais une source a signalé un problème (blocage, fiches non lues…). "
    "Dépliez pour le détail.",
    "run_PARTIAL": "Au moins une source a échoué ; les autres ont été enregistrées.",
    "run_FAILED": "La collecte s'est arrêtée sur une erreur. Dépliez pour voir le message.",
    "run_RUNNING": "Collecte en cours : la page se met à jour toute seule.",
    "src_PASS": "Source lue sans problème pour ce canton.",
    "src_WARNING": "Source lue, mais avec un avertissement (voir ci-dessous).",
    "src_FAIL": "Source en échec pour ce canton (voir la cause ci-dessous).",
    "btn_new_run": "Ouvre la Configuration pour lancer une nouvelle collecte.",
    "btn_launch": "Démarre la collecte en arrière-plan avec les sources, cantons et limites "
    "choisis : Anibis, Lookmove, RealAdvisor, Immostreet, Dreamo, Urbanhome et Aclado en direct ; "
    "Homegate, ImmoScout24, Comparis et Properstar via Apify. "
    "Une seule collecte à la fois.",
    "btn_upload": "Analyse une page de résultats enregistrée depuis votre navigateur (Ctrl+S). "
    "Seules les ventes du canton choisi sont gardées.",
    # Mandats
    "btn_new_mandate": "Enregistre une recherche (villes, type, prix, pièces, surface) pour la retrouver "
    "en un clic.",
    "btn_create_mandate": "Enregistre ce mandat. Rien n'est envoyé : c'est une liste à consulter.",
    # Prospection
    "draft_draft": "Généré par l'IA, pas encore relu.",
    "draft_validated": "Relu et approuvé : peut être envoyé.",
    "draft_sent": "Envoyé (date et destinataire enregistrés). N'est plus modifiable.",
    "btn_validate": "Vous avez relu le texte et l'approuvez. Le bouton Envoyer apparaît.",
    "btn_back_to_draft": "Repasse le brouillon en « à relire ».",
    "btn_mark_sent": "À utiliser si vous avez envoyé l'e-mail depuis votre propre messagerie.",
    "btn_send": "Envoie l'e-mail maintenant à l'adresse indiquée. Vérifiez-la avant de cliquer.",
}


def status_display(label: str) -> str:
    return STATUS_DISPLAY.get(label, label)


def status_label(status: str) -> str:
    return STATUS_LABELS.get(status, status.lower())


@dataclass(frozen=True)
class PropertyFilters:
    q: str | None = None
    status: str = "all"
    city: str | None = None
    canton: str | None = None
    property_type: str | None = None
    min_price: float | None = None
    max_price: float | None = None
    min_rooms: float | None = None
    unprocessed: bool = False
    agency: str | None = None
    sort: str = "recent"


# Mêmes clés, dans le même ordre, que property_history.extract_agency_name (texte ou {name: …}).
_AGENCY_SQL_KEYS = (
    "agency_name", "agency", "advertiser_name", "advertiser", "provider_name", "seller",
)  # fmt: skip


def _agency_part(key: str):
    value = Property.raw_data[key]
    text = case(
        (func.jsonb_typeof(value) == "string", value.astext),
        (
            func.jsonb_typeof(value) == "object",
            func.coalesce(value["name"].astext, value["companyName"].astext),
        ),
    )
    return func.nullif(func.regexp_replace(func.btrim(text), r"\s+", " ", "g"), "")


def agency_expression():
    """Nom d'agence calculé en SQL depuis raw_data (NULL si inconnu)."""
    return func.coalesce(*(_agency_part(key) for key in _AGENCY_SQL_KEYS))


async def list_agencies(session: AsyncSession) -> list[str]:
    """Agences distinctes connues (insensible à la casse), triées."""
    expr = agency_expression()
    rows = (await session.execute(select(expr).where(expr.is_not(None)).distinct())).scalars()
    seen: dict[str, str] = {}
    for name in rows:
        seen.setdefault(name.lower(), name)
    return sorted(seen.values(), key=str.lower)


def _apply_filters(query, filters: PropertyFilters):
    if filters.status in STATUS_FILTERS:
        query = query.where(Property.status.in_([str(s) for s in STATUS_FILTERS[filters.status]]))
    if filters.q and filters.q.strip():
        pattern = f"%{filters.q.strip()}%"
        query = query.where(
            or_(
                Property.title.ilike(pattern, escape="\\"),
                Property.city.ilike(pattern, escape="\\"),
                Property.address_full.ilike(pattern, escape="\\"),
            )
        )
    if filters.city and filters.city.strip():
        query = query.where(func.lower(Property.city) == filters.city.strip().lower())
    if filters.canton and filters.canton.strip():
        query = query.where(
            func.upper(Property.raw_data["detected_canton"].astext)
            == filters.canton.strip().upper()
        )
    if filters.property_type and filters.property_type.strip():
        query = query.where(
            func.lower(Property.property_type) == filters.property_type.strip().lower()
        )
    if filters.min_price is not None:
        query = query.where(Property.price_chf >= filters.min_price)
    if filters.max_price is not None:
        query = query.where(Property.price_chf <= filters.max_price)
    if filters.min_rooms is not None:
        query = query.where(Property.rooms >= filters.min_rooms)
    if filters.unprocessed:
        query = query.where(Property.is_processed.is_(False))
    if filters.agency and filters.agency.strip():
        query = query.where(func.lower(agency_expression()) == filters.agency.strip().lower())
    return query


def _apply_sort(query, sort: str):
    if sort == "price_asc":
        return query.order_by(Property.price_chf.asc().nulls_last(), Property.id)
    if sort == "price_desc":
        return query.order_by(Property.price_chf.desc().nulls_last(), Property.id)
    if sort == "area_asc":
        return query.order_by(Property.living_area_m2.asc().nulls_last(), Property.id)
    if sort == "area_desc":
        return query.order_by(Property.living_area_m2.desc().nulls_last(), Property.id)
    if sort == "newest":
        return query.order_by(Property.first_seen_at.desc(), Property.id)
    if sort == "oldest":
        return query.order_by(Property.first_seen_at.asc(), Property.id)
    return query.order_by(Property.last_seen_at.desc(), Property.id)


def escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def filtered_query(filters: PropertyFilters):
    """Requête filtrée et triée, sans pagination (export CSV)."""
    if filters.q:
        filters = replace(filters, q=escape_like(filters.q))
    return _apply_sort(_apply_filters(select(Property), filters), filters.sort)


async def search_properties(
    session: AsyncSession,
    filters: PropertyFilters,
    *,
    page: int = 1,
    page_size: int = 24,
) -> tuple[list[Property], int]:
    page = max(page, 1)
    page_size = min(max(page_size, 1), MAX_PAGE_SIZE)
    if filters.q:
        filters = replace(filters, q=escape_like(filters.q))

    base = _apply_filters(select(Property), filters)
    total = (await session.execute(select(func.count()).select_from(base.subquery()))).scalar_one()
    rows = (
        (
            await session.execute(
                _apply_sort(base, filters.sort).limit(page_size).offset((page - 1) * page_size)
            )
        )
        .scalars()
        .all()
    )
    return list(rows), total


async def get_property(session: AsyncSession, property_id: UUID) -> Property | None:
    result = await session.execute(
        select(Property).options(selectinload(Property.listings)).where(Property.id == property_id)
    )
    return result.scalar_one_or_none()


async def count_by_status(session: AsyncSession) -> dict[str, int]:
    """Compteurs groupés par libellé d'interface (new / active / modified / inactive)."""
    rows = (
        await session.execute(select(Property.status, func.count()).group_by(Property.status))
    ).all()
    counts = {"new": 0, "active": 0, "modified": 0, "inactive": 0}
    for status, count in rows:
        counts[status_label(status)] = counts.get(status_label(status), 0) + count
    counts["total"] = sum(counts.values())
    return counts
