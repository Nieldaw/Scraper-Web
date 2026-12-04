from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal
import unicodedata

from immo_ne_collector.models import Property
from immo_ne_collector.services.npa_cantons import canton_for_postal_code

def normalize_text(value: str | None) -> str:
    text = (value or "").strip().lower()
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


ROMANDY_CANTONS: tuple[str, ...] = ("GE", "VD", "NE", "JU", "FR", "VS")
DetectedCanton = Literal["GE", "VD", "NE", "JU", "FR", "VS", "unknown"]

DEFAULT_ANIBIS_NE_SALE_URL = (
    "https://www.anibis.ch/fr/q/immobilier-neuchatel-appartements-maisons-terrains-acheter/"
    "Ak8CqcmVhbEVzdGF0ZZSSkqtsaXN0aW5nVHlwZZOpYXBhcnRtZW50pWhvdXNlrmJ1aWxkaW5nR3JvdW5kkqlwcmljZVR5cGWj"
    "QlVZwMCRk6hsb2NhdGlvbrRnZW8tY2FudG9uLW5ldWNoYXRlbMA?sorting=newest&page=1"
)
DEFAULT_ANIBIS_GE_SALE_URL = (
    "https://www.anibis.ch/fr/q/immobilier-geneve-appartements-maisons-terrains-acheter/"
    "Ak8CqcmVhbEVzdGF0ZZSSkqtsaXN0aW5nVHlwZZOpYXBhcnRtZW50pWhvdXNlrmJ1aWxkaW5nR3JvdW5kkqlwcmljZVR5cGWj"
    "QlVZwMCRk6hsb2NhdGlvbrFnZW8tY2FudG9uLWdlbmV2ZcA?sorting=newest&page=1"
)
DEFAULT_ANIBIS_VD_SALE_URL = (
    "https://www.anibis.ch/fr/q/immobilier-vaud-appartements-maisons-terrains-acheter/"
    "Ak8CqcmVhbEVzdGF0ZZSSkqtsaXN0aW5nVHlwZZOpYXBhcnRtZW50pWhvdXNlrmJ1aWxkaW5nR3JvdW5kkqlwcmljZVR5cGWj"
    "QlVZwMCRk6hsb2NhdGlvbq9nZW8tY2FudG9uLXZhdWTA?sorting=newest&page=1"
)
DEFAULT_ANIBIS_JU_SALE_URL = (
    "https://www.anibis.ch/fr/q/immobilier-jura-appartements-maisons-terrains-acheter/"
    "Ak8CqcmVhbEVzdGF0ZZSSkqtsaXN0aW5nVHlwZZOpYXBhcnRtZW50pWhvdXNlrmJ1aWxkaW5nR3JvdW5kkqlwcmljZVR5cGWj"
    "QlVZwMCRk6hsb2NhdGlvbq9nZW8tY2FudG9uLWp1cmHA?sorting=newest&page=1"
)
DEFAULT_ANIBIS_VS_SALE_URL = (
    "https://www.anibis.ch/fr/q/immobilier-valais-appartements-maisons-terrains-acheter/"
    "Ak8CqcmVhbEVzdGF0ZZSSkqtsaXN0aW5nVHlwZZOpYXBhcnRtZW50pWhvdXNlrmJ1aWxkaW5nR3JvdW5kkqlwcmljZVR5cGWj"
    "QlVZwMCRk6hsb2NhdGlvbrFnZW8tY2FudG9uLXZhbGFpc8A?sorting=newest&page=1"
)
DEFAULT_ANIBIS_FR_SALE_URL_CANDIDATE = (
    "https://www.anibis.ch/fr/q/immobilier-fribourg-appartements-maisons-terrains-acheter/"
    "Ak8CqcmVhbEVzdGF0ZZSSkqtsaXN0aW5nVHlwZZOpYXBhcnRtZW50pWhvdXNlrmJ1aWxkaW5nR3JvdW5kkqlwcmljZVR5cGWj"
    "QlVZwMCRk6hsb2NhdGlvbrNnZW8tY2FudG9uLWZyaWJvdXJnwA?sorting=newest&page=1"
)
DEFAULT_ANIBIS_BE_SALE_URL_FUTURE = (
    "https://www.anibis.ch/fr/q/immobilier-berne-appartements-maisons-terrains-acheter/"
    "Ak8CqcmVhbEVzdGF0ZZSSkqtsaXN0aW5nVHlwZZOpYXBhcnRtZW50pWhvdXNlrmJ1aWxkaW5nR3JvdW5kkqlwcmljZVR5cGWj"
    "QlVZwMCRk6hsb2NhdGlvbq9nZW8tY2FudG9uLWJlcm7A?sorting=newest&page=1"
)

DEFAULT_LOOKMOVE_GE_SALE_URL = (
    "https://www.lookmove.ch/fr/immobilier/acheter/"
    "appartements-maisons%2C3/geneve-ge%2C100008"
)
DEFAULT_LOOKMOVE_VD_SALE_URL = (
    "https://www.lookmove.ch/fr/immobilier/acheter/"
    "appartements-maisons%2C3/vaud-vd%2C100023"
)
DEFAULT_LOOKMOVE_NE_SALE_URL = (
    "https://www.lookmove.ch/fr/immobilier/acheter/"
    "appartements-maisons%2C3/neuchatel-ne%2C100013"
)
DEFAULT_LOOKMOVE_JU_SALE_URL = (
    "https://www.lookmove.ch/fr/immobilier/acheter/"
    "appartements-maisons%2C3/jura-ju%2C100011"
)
DEFAULT_LOOKMOVE_FR_SALE_URL = (
    "https://www.lookmove.ch/fr/immobilier/acheter/"
    "appartements-maisons%2C3/fribourg-fr%2C100007"
)
DEFAULT_LOOKMOVE_VS_SALE_URL = (
    "https://www.lookmove.ch/fr/immobilier/acheter/"
    "appartements-maisons%2C3/valais-vs%2C100024"
)

DEFAULT_HOMEGATE_GE_SALE_RESIDENTIAL_URL = (
    "https://www.homegate.ch/acheter/biens-immobiliers/canton-geneve/liste-annonces"
)
DEFAULT_HOMEGATE_GE_SALE_LAND_URL = (
    "https://www.homegate.ch/acheter/terrain/canton-geneve/liste-annonces"
)
DEFAULT_HOMEGATE_VD_SALE_RESIDENTIAL_URL = (
    "https://www.homegate.ch/acheter/biens-immobiliers/canton-vaud/liste-annonces"
)
DEFAULT_HOMEGATE_VD_SALE_LAND_URL = (
    "https://www.homegate.ch/acheter/terrain/canton-vaud/liste-annonces"
)
DEFAULT_HOMEGATE_NE_SALE_RESIDENTIAL_URL = (
    "https://www.homegate.ch/acheter/biens-immobiliers/canton-neuchatel/liste-annonces"
)
DEFAULT_HOMEGATE_NE_SALE_LAND_URL = (
    "https://www.homegate.ch/acheter/terrain/canton-neuchatel/liste-annonces"
)
DEFAULT_HOMEGATE_JU_SALE_RESIDENTIAL_URL = (
    "https://www.homegate.ch/acheter/biens-immobiliers/canton-jura/liste-annonces"
)
DEFAULT_HOMEGATE_JU_SALE_LAND_URL = (
    "https://www.homegate.ch/acheter/terrain/canton-jura/liste-annonces"
)
DEFAULT_HOMEGATE_FR_SALE_RESIDENTIAL_URL = (
    "https://www.homegate.ch/acheter/biens-immobiliers/canton-fribourg/liste-annonces"
)
DEFAULT_HOMEGATE_FR_SALE_LAND_URL = (
    "https://www.homegate.ch/acheter/terrain/canton-fribourg/liste-annonces"
)
DEFAULT_HOMEGATE_VS_SALE_RESIDENTIAL_URL = (
    "https://www.homegate.ch/acheter/biens-immobiliers/canton-valais/liste-annonces"
)
DEFAULT_HOMEGATE_VS_SALE_LAND_URL = (
    "https://www.homegate.ch/acheter/terrain/canton-valais/liste-annonces"
)

DEFAULT_IMMOSCOUT_GE_SALE_RESIDENTIAL_URL = (
    "https://www.immoscout24.ch/fr/immobilier/acheter/canton-geneve"
)
DEFAULT_IMMOSCOUT_GE_SALE_LAND_URL = (
    "https://www.immoscout24.ch/fr/terrain/acheter/canton-geneve"
)
DEFAULT_IMMOSCOUT_VD_SALE_RESIDENTIAL_URL = (
    "https://www.immoscout24.ch/fr/immobilier/acheter/canton-vaud"
)
DEFAULT_IMMOSCOUT_VD_SALE_LAND_URL = (
    "https://www.immoscout24.ch/fr/terrain/acheter/canton-vaud"
)
DEFAULT_IMMOSCOUT_NE_SALE_RESIDENTIAL_URL = (
    "https://www.immoscout24.ch/fr/immobilier/acheter/canton-neuchatel"
)
DEFAULT_IMMOSCOUT_NE_SALE_LAND_URL = (
    "https://www.immoscout24.ch/fr/terrain/acheter/canton-neuchatel"
)
DEFAULT_IMMOSCOUT_JU_SALE_RESIDENTIAL_URL = (
    "https://www.immoscout24.ch/fr/immobilier/acheter/canton-jura"
)
DEFAULT_IMMOSCOUT_JU_SALE_LAND_URL = (
    "https://www.immoscout24.ch/fr/terrain/acheter/canton-jura"
)
DEFAULT_IMMOSCOUT_FR_SALE_RESIDENTIAL_URL = (
    "https://www.immoscout24.ch/fr/immobilier/acheter/canton-fribourg"
)
DEFAULT_IMMOSCOUT_FR_SALE_LAND_URL = (
    "https://www.immoscout24.ch/fr/terrain/acheter/canton-fribourg"
)
DEFAULT_IMMOSCOUT_VS_SALE_RESIDENTIAL_URL = (
    "https://www.immoscout24.ch/fr/immobilier/acheter/canton-valais"
)
DEFAULT_IMMOSCOUT_VS_SALE_LAND_URL = (
    "https://www.immoscout24.ch/fr/terrain/acheter/canton-valais"
)


@dataclass(frozen=True)
class SourceUrlConfig:
    url: str
    url_kind: str = "default"
    note: str | None = None


@dataclass(frozen=True)
class SourceCantonConfig:
    source: str
    canton: str
    url: str | None
    enabled: bool
    urls: tuple[SourceUrlConfig, ...] = ()
    note: str | None = None


# --- Sources ajoutées en v5 (scrapers natifs, robots.txt respecté) ----------------------------
# Slug de canton commun aux deux sites (RealAdvisor le préfixe de « canton- »).
_CANTON_SLUGS: dict[str, str] = {
    "GE": "geneve",
    "VD": "vaud",
    "NE": "neuchatel",
    "JU": "jura",
    "FR": "fribourg",
    "VS": "valais",
}

# RealAdvisor : seule la 1re page de chaque chemin est lue (la pagination « ?page= » est
# interdite par robots.txt) ; on multiplie donc les chemins autorisés :
# canton entier, appartements, maisons.
REALADVISOR_URL_KINDS: tuple[tuple[str, str], ...] = (
    ("all", ""),
    ("appartement", "/appartement"),
    ("maison", "/maison"),
)


def _realadvisor_config(canton: str) -> SourceCantonConfig:
    base = f"https://realadvisor.ch/fr/acheter/canton-{_CANTON_SLUGS[canton]}"
    return SourceCantonConfig(
        source="realadvisor",
        canton=canton,
        url=base,
        enabled=True,
        urls=tuple(
            SourceUrlConfig(url=base + suffix, url_kind=kind)
            for kind, suffix in REALADVISOR_URL_KINDS
        ),
        note=(
            "Pages publiques « acheter » (robots.txt OK, sans paramètre). 1 page par chemin : la "
            "pagination ?page= et l'API /api/listings sont interdites par robots.txt."
        ),
    )


def _immobilier_ch_config(canton: str) -> SourceCantonConfig:
    return SourceCantonConfig(
        source="immobilier_ch",
        canton=canton,
        url=f"https://www.immobilier.ch/fr/acheter/appartement-maison/{_CANTON_SLUGS[canton]}",
        enabled=True,
        note=(
            "Pagination /page-N (24 annonces/page). Protégé par AWS WAF : avec l'User-Agent "
            "honnête du projet le site répond par un challenge (HTTP 202) et la source s'arrête sans "
            "contournement. Import manuel d'une page enregistrée possible."
        ),
    )


def _comparis_config(canton: str) -> SourceCantonConfig:
    return SourceCantonConfig(
        source="comparis",
        canton=canton,
        url=None,
        enabled=False,
        note=(
            "Comparis est protégé par DataDome (HTTP 403 + captcha dès la 1re requête, même sur "
            "les pages de résultats autorisées par robots.txt) : pas de collecte native sans "
            "contournement. Collecte via Apify (--platform comparis)."
        ),
    )


def _immostreet_config(canton: str) -> SourceCantonConfig:
    base = "https://www.immostreet.ch/fr/acheter"
    slug = _CANTON_SLUGS[canton]
    return SourceCantonConfig(
        source="immostreet",
        canton=canton,
        url=f"{base}/appartement/canton-{slug}",
        enabled=True,
        urls=(
            SourceUrlConfig(url=f"{base}/appartement/canton-{slug}", url_kind="appartement"),
            SourceUrlConfig(url=f"{base}/maison/canton-{slug}", url_kind="maison"),
        ),
        note=(
            "Portail satellite SMG (annonces Homegate/ImmoScout24), robots.txt OK, pagination "
            "?pageNum=N (20 annonces/page). URL enregistrée = lien canonique Homegate/ImmoScout24."
        ),
    )


def _newhome_config(canton: str) -> SourceCantonConfig:
    return SourceCantonConfig(
        source="newhome",
        canton=canton,
        url=None,
        enabled=False,
        note=(
            "Newhome est protégé par Cloudflare (HTTP 403 + challenge « Just a moment… » dès la "
            "page d'accueil) : pas de collecte native sans contournement."
        ),
    )


def _dreamo_config(canton: str) -> SourceCantonConfig:
    base = "https://www.dreamo.ch/fr/recherche/achat"
    slug = _CANTON_SLUGS[canton]
    return SourceCantonConfig(
        source="dreamo",
        canton=canton,
        url=f"{base}/appartement-canton-{slug}",
        enabled=True,
        urls=(
            SourceUrlConfig(url=f"{base}/appartement-canton-{slug}", url_kind="appartement"),
            SourceUrlConfig(url=f"{base}/maison-canton-{slug}", url_kind="maison"),
        ),
        note=(
            "Dreamo (groupe Immomig), robots.txt OK pour les recherches ; pagination ?page=N "
            "(19 annonces/page). La pagination AJAX /fr/a/… est interdite par robots.txt."
        ),
    )


def _urbanhome_config(canton: str) -> SourceCantonConfig:
    url = f"https://www.urbanhome.ch/suchen/kaufen/wohnen/{canton.lower()}"
    return SourceCantonConfig(
        source="urbanhome",
        canton=canton,
        url=url,
        enabled=True,
        urls=(SourceUrlConfig(url=url, url_kind="logement"),),
        note=(
            "Urbanhome, URL canonique du site pour « acheter, logement » dans le canton ; "
            "pagination ?page=N (18 annonces/page). Photos (/public/) jamais téléchargées."
        ),
    )


def _aclado_config(canton: str) -> SourceCantonConfig:
    return SourceCantonConfig(
        source="aclado",
        canton=canton,
        url="https://aclado.ch/sitemap.xml",
        enabled=True,
        urls=(SourceUrlConfig(url="https://aclado.ch/sitemap.xml", url_kind="commercial"),),
        note=(
            "Aclado (immobilier commercial) : fiches « à vendre » du sitemap dont la localité est "
            "dans le canton, 20 fiches au plus par canton (JSON-LD de chaque fiche)."
        ),
    )


def _acheter_louer_config(canton: str) -> SourceCantonConfig:
    return SourceCantonConfig(
        source="acheter_louer",
        canton=canton,
        url=None,
        enabled=False,
        note=(
            "Acheter-Louer.ch est protégé par Cloudflare (HTTP 403 + challenge dès la page "
            "d'accueil, bien que robots.txt soit permissif) : pas de collecte native sans "
            "contournement."
        ),
    )


_REALADVISOR_CONFIGS = {canton: _realadvisor_config(canton) for canton in _CANTON_SLUGS}
_DREAMO_CONFIGS = {canton: _dreamo_config(canton) for canton in _CANTON_SLUGS}
_URBANHOME_CONFIGS = {canton: _urbanhome_config(canton) for canton in _CANTON_SLUGS}
_ACLADO_CONFIGS = {canton: _aclado_config(canton) for canton in _CANTON_SLUGS}
_ACHETER_LOUER_CONFIGS = {canton: _acheter_louer_config(canton) for canton in _CANTON_SLUGS}
_IMMOSTREET_CONFIGS = {canton: _immostreet_config(canton) for canton in _CANTON_SLUGS}
_NEWHOME_CONFIGS = {canton: _newhome_config(canton) for canton in _CANTON_SLUGS}
_IMMOBILIER_CH_CONFIGS = {canton: _immobilier_ch_config(canton) for canton in _CANTON_SLUGS}
_COMPARIS_CONFIGS = {canton: _comparis_config(canton) for canton in _CANTON_SLUGS}


# Anibis: URLs validées en mode prudent pour GE, VD, NE, JU, FR, VS.
SALE_SOURCE_CANTON_CONFIGS: dict[str, dict[str, SourceCantonConfig]] = {
    "anibis": {
        "GE": SourceCantonConfig(
            source="anibis",
            canton="GE",
            url=DEFAULT_ANIBIS_GE_SALE_URL,
            enabled=True,
            note="URL vente GE validée en mode prudent (1 page, filtre strict).",
        ),
        "VD": SourceCantonConfig(
            source="anibis",
            canton="VD",
            url=DEFAULT_ANIBIS_VD_SALE_URL,
            enabled=True,
            note="URL vente VD validée en mode prudent (1 page, filtre strict).",
        ),
        "NE": SourceCantonConfig(
            source="anibis",
            canton="NE",
            url=DEFAULT_ANIBIS_NE_SALE_URL,
            enabled=True,
            note="URL validée sur pipeline MVP.",
        ),
        "JU": SourceCantonConfig(
            source="anibis",
            canton="JU",
            url=DEFAULT_ANIBIS_JU_SALE_URL,
            enabled=True,
            note="URL vente JU validée en mode prudent (1 page, filtre strict).",
        ),
        "FR": SourceCantonConfig(
            source="anibis",
            canton="FR",
            url=DEFAULT_ANIBIS_FR_SALE_URL_CANDIDATE,
            enabled=True,
            note="URL vente FR validée en mode prudent (appartements/maisons/terrains, filtre strict).",
        ),
        "VS": SourceCantonConfig(
            source="anibis",
            canton="VS",
            url=DEFAULT_ANIBIS_VS_SALE_URL,
            enabled=True,
            note="URL vente VS validée en mode prudent (1 page, filtre strict).",
        ),
    },
    "lookmove": {
        "GE": SourceCantonConfig(
            source="lookmove",
            canton="GE",
            url=DEFAULT_LOOKMOVE_GE_SALE_URL,
            enabled=True,
            note="URL publique canton Genève.",
        ),
        "VD": SourceCantonConfig(
            source="lookmove",
            canton="VD",
            url=DEFAULT_LOOKMOVE_VD_SALE_URL,
            enabled=True,
            note="URL publique canton Vaud.",
        ),
        "NE": SourceCantonConfig(
            source="lookmove",
            canton="NE",
            url=DEFAULT_LOOKMOVE_NE_SALE_URL,
            enabled=True,
            note="URL validée sur pipeline MVP.",
        ),
        "JU": SourceCantonConfig(
            source="lookmove",
            canton="JU",
            url=DEFAULT_LOOKMOVE_JU_SALE_URL,
            enabled=True,
            note="URL publique canton Jura.",
        ),
        "FR": SourceCantonConfig(
            source="lookmove",
            canton="FR",
            url=DEFAULT_LOOKMOVE_FR_SALE_URL,
            enabled=True,
            note="URL publique canton Fribourg.",
        ),
        "VS": SourceCantonConfig(
            source="lookmove",
            canton="VS",
            url=DEFAULT_LOOKMOVE_VS_SALE_URL,
            enabled=True,
            note="URL publique canton Valais.",
        ),
    },
    "homegate": {
        "GE": SourceCantonConfig(
            source="homegate",
            canton="GE",
            url=DEFAULT_HOMEGATE_GE_SALE_RESIDENTIAL_URL,
            enabled=False,
            urls=(
                SourceUrlConfig(
                    url=DEFAULT_HOMEGATE_GE_SALE_RESIDENTIAL_URL,
                    url_kind="residential",
                ),
                SourceUrlConfig(
                    url=DEFAULT_HOMEGATE_GE_SALE_LAND_URL,
                    url_kind="land",
                ),
            ),
            note=(
                "URLs candidates Homegate vente GE (residential + land). Désactivée par défaut: validation prudente requise "
                "(anti-bot/Cloudflare fréquent en fetch HTTP simple)."
            ),
        ),
        "VD": SourceCantonConfig(
            source="homegate",
            canton="VD",
            url=DEFAULT_HOMEGATE_VD_SALE_RESIDENTIAL_URL,
            enabled=False,
            urls=(
                SourceUrlConfig(
                    url=DEFAULT_HOMEGATE_VD_SALE_RESIDENTIAL_URL,
                    url_kind="residential",
                ),
                SourceUrlConfig(
                    url=DEFAULT_HOMEGATE_VD_SALE_LAND_URL,
                    url_kind="land",
                ),
            ),
            note=(
                "URLs candidates Homegate vente VD (residential + land). Désactivée par défaut: validation prudente requise "
                "(anti-bot/Cloudflare fréquent en fetch HTTP simple)."
            ),
        ),
        "NE": SourceCantonConfig(
            source="homegate",
            canton="NE",
            url=DEFAULT_HOMEGATE_NE_SALE_RESIDENTIAL_URL,
            enabled=False,
            urls=(
                SourceUrlConfig(
                    url=DEFAULT_HOMEGATE_NE_SALE_RESIDENTIAL_URL,
                    url_kind="residential",
                ),
                SourceUrlConfig(
                    url=DEFAULT_HOMEGATE_NE_SALE_LAND_URL,
                    url_kind="land",
                ),
            ),
            note=(
                "URLs candidates Homegate vente NE (residential + land). Désactivée par défaut: validation prudente requise "
                "(anti-bot/Cloudflare fréquent en fetch HTTP simple)."
            ),
        ),
        "JU": SourceCantonConfig(
            source="homegate",
            canton="JU",
            url=DEFAULT_HOMEGATE_JU_SALE_RESIDENTIAL_URL,
            enabled=False,
            urls=(
                SourceUrlConfig(
                    url=DEFAULT_HOMEGATE_JU_SALE_RESIDENTIAL_URL,
                    url_kind="residential",
                ),
                SourceUrlConfig(
                    url=DEFAULT_HOMEGATE_JU_SALE_LAND_URL,
                    url_kind="land",
                ),
            ),
            note=(
                "URLs candidates Homegate vente JU (residential + land). Désactivée par défaut: validation prudente requise "
                "(anti-bot/Cloudflare fréquent en fetch HTTP simple)."
            ),
        ),
        "FR": SourceCantonConfig(
            source="homegate",
            canton="FR",
            url=DEFAULT_HOMEGATE_FR_SALE_RESIDENTIAL_URL,
            enabled=False,
            urls=(
                SourceUrlConfig(
                    url=DEFAULT_HOMEGATE_FR_SALE_RESIDENTIAL_URL,
                    url_kind="residential",
                ),
                SourceUrlConfig(
                    url=DEFAULT_HOMEGATE_FR_SALE_LAND_URL,
                    url_kind="land",
                ),
            ),
            note=(
                "URLs candidates Homegate vente FR (residential + land). Désactivée par défaut: validation prudente requise "
                "(anti-bot/Cloudflare fréquent en fetch HTTP simple)."
            ),
        ),
        "VS": SourceCantonConfig(
            source="homegate",
            canton="VS",
            url=DEFAULT_HOMEGATE_VS_SALE_RESIDENTIAL_URL,
            enabled=False,
            urls=(
                SourceUrlConfig(
                    url=DEFAULT_HOMEGATE_VS_SALE_RESIDENTIAL_URL,
                    url_kind="residential",
                ),
                SourceUrlConfig(
                    url=DEFAULT_HOMEGATE_VS_SALE_LAND_URL,
                    url_kind="land",
                ),
            ),
            note=(
                "URLs candidates Homegate vente VS (residential + land). Désactivée par défaut: validation prudente requise "
                "(anti-bot/Cloudflare fréquent en fetch HTTP simple)."
            ),
        ),
    },
    "immoscout": {
        "GE": SourceCantonConfig(
            source="immoscout",
            canton="GE",
            url=DEFAULT_IMMOSCOUT_GE_SALE_RESIDENTIAL_URL,
            enabled=False,
            urls=(
                SourceUrlConfig(
                    url=DEFAULT_IMMOSCOUT_GE_SALE_RESIDENTIAL_URL,
                    url_kind="residential",
                ),
                SourceUrlConfig(
                    url=DEFAULT_IMMOSCOUT_GE_SALE_LAND_URL,
                    url_kind="land",
                ),
            ),
            note=(
                "URLs manuelles validées ImmoScout vente GE (residential + land). Désactivée par défaut: "
                "validation prudente requise tant que le risque anti-bot n'est pas validé en fetch HTTP simple."
            ),
        ),
        "VD": SourceCantonConfig(
            source="immoscout",
            canton="VD",
            url=DEFAULT_IMMOSCOUT_VD_SALE_RESIDENTIAL_URL,
            enabled=False,
            urls=(
                SourceUrlConfig(
                    url=DEFAULT_IMMOSCOUT_VD_SALE_RESIDENTIAL_URL,
                    url_kind="residential",
                ),
                SourceUrlConfig(
                    url=DEFAULT_IMMOSCOUT_VD_SALE_LAND_URL,
                    url_kind="land",
                ),
            ),
            note=(
                "URLs manuelles validées ImmoScout vente VD (residential + land). Désactivée par défaut: "
                "validation prudente requise tant que le risque anti-bot n'est pas validé en fetch HTTP simple."
            ),
        ),
        "NE": SourceCantonConfig(
            source="immoscout",
            canton="NE",
            url=DEFAULT_IMMOSCOUT_NE_SALE_RESIDENTIAL_URL,
            enabled=False,
            urls=(
                SourceUrlConfig(
                    url=DEFAULT_IMMOSCOUT_NE_SALE_RESIDENTIAL_URL,
                    url_kind="residential",
                ),
                SourceUrlConfig(
                    url=DEFAULT_IMMOSCOUT_NE_SALE_LAND_URL,
                    url_kind="land",
                ),
            ),
            note=(
                "URLs manuelles validées ImmoScout vente NE (residential + land). Désactivée par défaut: "
                "validation prudente requise tant que le risque anti-bot n'est pas validé en fetch HTTP simple."
            ),
        ),
        "JU": SourceCantonConfig(
            source="immoscout",
            canton="JU",
            url=DEFAULT_IMMOSCOUT_JU_SALE_RESIDENTIAL_URL,
            enabled=False,
            urls=(
                SourceUrlConfig(
                    url=DEFAULT_IMMOSCOUT_JU_SALE_RESIDENTIAL_URL,
                    url_kind="residential",
                ),
                SourceUrlConfig(
                    url=DEFAULT_IMMOSCOUT_JU_SALE_LAND_URL,
                    url_kind="land",
                ),
            ),
            note=(
                "URLs manuelles validées ImmoScout vente JU (residential + land). Désactivée par défaut: "
                "validation prudente requise tant que le risque anti-bot n'est pas validé en fetch HTTP simple."
            ),
        ),
        "FR": SourceCantonConfig(
            source="immoscout",
            canton="FR",
            url=DEFAULT_IMMOSCOUT_FR_SALE_RESIDENTIAL_URL,
            enabled=False,
            urls=(
                SourceUrlConfig(
                    url=DEFAULT_IMMOSCOUT_FR_SALE_RESIDENTIAL_URL,
                    url_kind="residential",
                ),
                SourceUrlConfig(
                    url=DEFAULT_IMMOSCOUT_FR_SALE_LAND_URL,
                    url_kind="land",
                ),
            ),
            note=(
                "URLs manuelles validées ImmoScout vente FR (residential + land). Désactivée par défaut: "
                "validation prudente requise tant que le risque anti-bot n'est pas validé en fetch HTTP simple."
            ),
        ),
        "VS": SourceCantonConfig(
            source="immoscout",
            canton="VS",
            url=DEFAULT_IMMOSCOUT_VS_SALE_RESIDENTIAL_URL,
            enabled=False,
            urls=(
                SourceUrlConfig(
                    url=DEFAULT_IMMOSCOUT_VS_SALE_RESIDENTIAL_URL,
                    url_kind="residential",
                ),
                SourceUrlConfig(
                    url=DEFAULT_IMMOSCOUT_VS_SALE_LAND_URL,
                    url_kind="land",
                ),
            ),
            note=(
                "URLs manuelles validées ImmoScout vente VS (residential + land). Désactivée par défaut: "
                "validation prudente requise tant que le risque anti-bot n'est pas validé en fetch HTTP simple."
            ),
        ),
    },
    "realadvisor": _REALADVISOR_CONFIGS,
    "immobilier_ch": _IMMOBILIER_CH_CONFIGS,
    "comparis": _COMPARIS_CONFIGS,
    "immostreet": _IMMOSTREET_CONFIGS,
    "newhome": _NEWHOME_CONFIGS,
    "dreamo": _DREAMO_CONFIGS,
    "urbanhome": _URBANHOME_CONFIGS,
    "aclado": _ACLADO_CONFIGS,
    "acheter_louer": _ACHETER_LOUER_CONFIGS,
}

SUPPORTED_SOURCES: tuple[str, ...] = tuple(SALE_SOURCE_CANTON_CONFIGS.keys())
SUPPORTED_CANTONS: tuple[str, ...] = ROMANDY_CANTONS

# Future source note:
# BE URL is known but intentionally excluded from SUPPORTED_CANTONS and --all-romandie.
# It needs a dedicated strategy for Bern/Jura bernois/Bienne before activation.


_CANTON_URL_TOKENS: dict[str, tuple[str, ...]] = {
    "GE": ("/geneve/", "geneve-ge", "geo-canton-geneve", "canton-geneve", "dans-geneve", "-geneve,"),
    "VD": ("/vaud/", "vaud-vd", "geo-canton-vaud", "canton-vaud", "dans-vaud", "-vaud,"),
    "NE": ("/neuchatel/", "neuchatel-ne", "geo-canton-neuchatel", "canton-neuchatel", "dans-neuchatel", "-neuchatel,"),
    "JU": ("/jura/", "jura-ju", "geo-canton-jura", "canton-jura", "dans-jura", "-jura,"),
    "FR": ("/fribourg/", "fribourg-fr", "geo-canton-fribourg", "canton-fribourg", "dans-fribourg", "-fribourg,"),
    "VS": ("/valais/", "valais-vs", "geo-canton-valais", "canton-valais", "dans-valais", "-valais,"),
}

_CANTON_CITY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "GE": ("geneve", "carouge", "meyrin", "vernier", "onex", "lancy", "versoix"),
    "VD": ("lausanne", "nyon", "morges", "vevey", "yverdon", "renens", "pully", "montreux"),
    "NE": (
        "neuchatel",
        "la chaux-de-fonds",
        "chaux-de-fonds",
        "le locle",
        "val-de-travers",
        "couvet",
        "colombier",
        "cernier",
        "peseux",
        "st-blaise",
        "saint-blaise",
        "le landeron",
        "boudry",
        "cortaillod",
    ),
    "JU": ("delemont", "porrentruy", "saignelegier", "courgenay", "courrendlin", "bassecourt"),
    "FR": ("fribourg", "bulle", "romont", "murten", "morat", "villars-sur-glane", "estavayer"),
    "VS": ("sion", "sierre", "martigny", "monthey", "verbier", "crans-montana", "visp", "brig"),
}

# Canton d'un NPA : Répertoire officiel des localités (swisstopo), voir services/npa_cantons.py.
# L'ancienne table à deux chiffres (ex. « 18 » absent : Vevey, Montreux, Aigle, Monthey) laissait
# beaucoup d'annonces en « unknown » et classait mal les NPA frontaliers (25xx, 26xx = BE).


def _build_canton_matcher(canton: str) -> Callable[[str, str | None, str | None], bool]:
    own_tokens = tuple(normalize_text(token) for token in _CANTON_URL_TOKENS[canton])
    own_keywords = tuple(normalize_text(keyword) for keyword in _CANTON_CITY_KEYWORDS[canton])

    other_tokens: list[str] = []
    for other_canton, tokens in _CANTON_URL_TOKENS.items():
        if other_canton == canton:
            continue
        other_tokens.extend(normalize_text(token) for token in tokens)

    canton_suffix = f" {canton.lower()}"

    def matcher(url: str, city: str | None, postal_code: str | None) -> bool:
        normalized_url = normalize_text(url)
        normalized_city = normalize_text(city)

        if any(token and token in normalized_url for token in own_tokens):
            return True

        if any(token and token in normalized_url for token in other_tokens):
            return False

        # NPA officiel : réponse définitive quand il est connu (y compris hors Romandie).
        postal_canton = canton_for_postal_code(postal_code, city)
        if postal_canton is not None:
            return postal_canton == canton

        if normalized_url and any(keyword and keyword in normalized_url for keyword in own_keywords):
            return True

        if normalized_city.endswith(canton_suffix):
            return True

        if normalized_city and any(keyword in normalized_city for keyword in own_keywords):
            return True

        return False

    return matcher


CANTON_MATCHERS: dict[str, Callable[[str, str | None, str | None], bool]] = {
    canton: _build_canton_matcher(canton) for canton in ROMANDY_CANTONS
}


def normalize_source(value: str) -> str:
    return value.strip().lower()


def normalize_canton(value: str) -> str:
    return value.strip().upper()


def normalize_detected_canton(value: str | None) -> DetectedCanton:
    if value is None:
        return "unknown"
    normalized = normalize_canton(value)
    if normalized in ROMANDY_CANTONS:
        return normalized  # type: ignore[return-value]
    return "unknown"


def infer_detected_canton(
    *,
    url: str,
    city: str | None,
    postal_code: str | None,
    fallback_canton: str | None = None,
) -> tuple[DetectedCanton, str]:
    normalized_url = normalize_text(url)
    normalized_city = normalize_text(city)

    url_matches: list[str] = []
    for canton, tokens in _CANTON_URL_TOKENS.items():
        normalized_tokens = tuple(normalize_text(token) for token in tokens)
        if any(token and token in normalized_url for token in normalized_tokens):
            url_matches.append(canton)
    if len(url_matches) == 1:
        return normalize_detected_canton(url_matches[0]), "url"

    # NPA officiel (swisstopo) : plus fiable que les mots-clés de localité, cherchés par
    # sous-chaîne. Un NPA hors Romandie (ex. 2502 Bienne) donne « unknown » sans repli sur le
    # canton de la source : l'annonce est écartée par le filtre strict.
    postal_canton = canton_for_postal_code(postal_code, city)
    if postal_canton is not None:
        if postal_canton in ROMANDY_CANTONS:
            return normalize_detected_canton(postal_canton), "postal_code"
        return "unknown", "postal_code_outside_romandy"

    # Fallback URL inference based on city keywords embedded in slugs.
    url_keyword_matches: list[str] = []
    for canton, keywords in _CANTON_CITY_KEYWORDS.items():
        normalized_keywords = tuple(normalize_text(keyword) for keyword in keywords)
        if any(
            keyword
            and (
                keyword in normalized_url
                or keyword.replace(" ", "-") in normalized_url
                or keyword.replace(" ", "") in normalized_url
            )
            for keyword in normalized_keywords
        ):
            url_keyword_matches.append(canton)
    if len(url_keyword_matches) == 1:
        return normalize_detected_canton(url_keyword_matches[0]), "url"

    city_matches: list[str] = []
    for canton, keywords in _CANTON_CITY_KEYWORDS.items():
        normalized_keywords = tuple(normalize_text(keyword) for keyword in keywords)
        if normalized_city and any(keyword and keyword in normalized_city for keyword in normalized_keywords):
            city_matches.append(canton)
    if len(city_matches) == 1:
        return normalize_detected_canton(city_matches[0]), "city"

    fallback = normalize_detected_canton(fallback_canton)
    if fallback != "unknown":
        return fallback, "source_config"

    return "unknown", "unknown"


def parse_sources_csv(value: str) -> list[str]:
    items = [normalize_source(item) for item in value.split(",") if item.strip()]
    if not items:
        raise ValueError("--sources must contain at least one source")
    unsupported = [item for item in items if item not in SUPPORTED_SOURCES]
    if unsupported:
        raise ValueError(
            f"Unsupported source(s): {', '.join(sorted(set(unsupported)))}. "
            f"Supported: {', '.join(SUPPORTED_SOURCES)}"
        )
    deduped: list[str] = []
    for item in items:
        if item not in deduped:
            deduped.append(item)
    return deduped


def list_sale_source_configs(*, cantons: list[str] | None = None, sources: list[str] | None = None) -> list[SourceCantonConfig]:
    selected_sources = sources or list(SUPPORTED_SOURCES)
    selected_cantons = [normalize_canton(canton) for canton in (cantons or list(ROMANDY_CANTONS))]
    rows: list[SourceCantonConfig] = []
    for source in selected_sources:
        normalized_source = normalize_source(source)
        if normalized_source not in SALE_SOURCE_CANTON_CONFIGS:
            continue
        for canton in selected_cantons:
            config = SALE_SOURCE_CANTON_CONFIGS[normalized_source].get(canton)
            if config is not None:
                rows.append(config)
    return rows


def get_sale_source_config(*, source: str, canton: str) -> SourceCantonConfig:
    normalized_source = normalize_source(source)
    normalized_canton = normalize_canton(canton)

    if normalized_source not in SALE_SOURCE_CANTON_CONFIGS:
        raise ValueError(
            f"Source '{source}' is not supported. Supported: {', '.join(SUPPORTED_SOURCES)}"
        )

    if normalized_canton not in SUPPORTED_CANTONS:
        raise ValueError(
            f"Canton '{normalized_canton}' is not supported in MVP. "
            f"Supported cantons: {', '.join(SUPPORTED_CANTONS)}"
        )

    source_map = SALE_SOURCE_CANTON_CONFIGS[normalized_source]
    config = source_map.get(normalized_canton)
    if config is None:
        configured = ", ".join(sorted(source_map.keys())) or "(none)"
        raise ValueError(
            f"No configured sale URL for source='{normalized_source}' canton='{normalized_canton}'. "
            f"Configured cantons for this source: {configured}."
        )
    return config


def get_sale_search_url(*, source: str, canton: str) -> str:
    config = get_sale_source_config(source=source, canton=canton)
    if not config.enabled:
        note = f" Note: {config.note}" if config.note else ""
        raise ValueError(
            f"Source '{config.source}' is configured but disabled for canton '{config.canton}'.{note}"
        )
    urls = get_sale_source_urls(source=source, canton=canton)
    if not urls:
        raise ValueError(
            f"Source '{config.source}' canton '{config.canton}' has no URL configured."
        )
    return urls[0].url


def get_sale_source_urls(*, source: str, canton: str) -> list[SourceUrlConfig]:
    config = get_sale_source_config(source=source, canton=canton)
    if config.urls:
        return list(config.urls)
    if config.url:
        return [SourceUrlConfig(url=config.url, url_kind="default")]
    return []


def build_canton_property_filter(canton: str) -> Callable[[Property], bool]:
    normalized_canton = normalize_canton(canton)
    if normalized_canton not in CANTON_MATCHERS:
        raise ValueError(f"Canton '{normalized_canton}' is not configured for filtering.")

    matcher = CANTON_MATCHERS[normalized_canton]

    def is_in_canton(property_row: Property) -> bool:
        has_unknown = False
        for listing in property_row.listings:
            detected_raw = "unknown"
            if isinstance(listing.raw_data, dict):
                detected_raw = normalize_detected_canton(listing.raw_data.get("detected_canton"))  # type: ignore[arg-type]
            inferred, _ = infer_detected_canton(
                url=listing.url,
                city=listing.city,
                postal_code=listing.postal_code,
            )
            if (
                detected_raw != "unknown"
                and inferred != "unknown"
                and detected_raw != inferred
            ):
                detected = inferred
            elif detected_raw != "unknown":
                detected = detected_raw
            else:
                detected = inferred
            if detected == normalized_canton:
                return True
            if detected == "unknown":
                has_unknown = True
                if matcher(listing.url, listing.city, listing.postal_code):
                    return True

        if has_unknown:
            for url in property_row.source_urls:
                if matcher(url, property_row.city, property_row.postal_code):
                    return True
            return matcher("", property_row.city, property_row.postal_code)
        return False

    return is_in_canton
