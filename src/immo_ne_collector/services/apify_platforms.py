"""Sites collectés via Apify : acteur, URLs de départ et format d'entrée propres à chaque site.

``scripts/collect_apify_to_db.py --platform <clé>`` s'appuie sur ce registre. Chaque appel est
enregistré dans ``apify_usage`` avec sa plateforme, ce qui permet à la page « Coûts Apify » de
comparer les sites (coût total, coût par annonce reçue).

| clé | acteur par défaut (surcharge .env) | statut |
|---|---|---|
- homegate, immoscout : ``APIFY_ACTOR_ID`` (ninhothedev/swiss-real-estate-scraper), en service ;
- comparis : ``APIFY_COMPARIS_ACTOR_ID`` (memo23/comparis-ch-scraper), à tester ;
- immobilier_ch : ``APIFY_IMMOBILIER_CH_ACTOR_ID`` (lexis-solutions/immobilier-ch-scraper),
  prêt, ligne de commande seulement.

Les URLs de départ sont des recherches **vente** : un item sans type d'offre exploitable est
donc considéré comme une vente (``assume_sale``), une location explicite reste rejetée.
"""

from __future__ import annotations

import json
import os
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from immo_ne_collector.services.source_config import get_sale_source_urls

# Comparis : la recherche est encodée en JSON dans « requestobject ». DealType 20 = acheter
# (10 = louer). Le libellé de lieu est celui proposé par l'autocomplétion de Comparis.
# À valider au premier essai (--dry-run --max-items 5) : Comparis bloque toute vérification
# directe (DataDome), ces URLs n'ont donc pas pu être ouvertes depuis l'application.
COMPARIS_SALE_DEAL_TYPE = 20
COMPARIS_LOCATIONS: dict[str, str] = {
    "GE": "Genève (canton)",
    "VD": "Vaud (canton)",
    "NE": "Neuchâtel (canton)",
    "JU": "Jura (canton)",
    "FR": "Fribourg (canton)",
    "VS": "Valais (canton)",
}
IMMOBILIER_CH_SLUGS: dict[str, str] = {
    "GE": "geneve",
    "VD": "vaud",
    "NE": "neuchatel",
    "JU": "jura",
    "FR": "fribourg",
    "VS": "valais",
}


def comparis_search_url(canton: str) -> str:
    request = {
        "DealType": COMPARIS_SALE_DEAL_TYPE,
        "SiteId": 0,
        "RootPropertyTypes": [],
        "PropertyTypes": [],
        "LocationSearchString": COMPARIS_LOCATIONS[canton],
        "Sort": 3,  # plus récentes d'abord
    }
    encoded = quote(json.dumps(request, separators=(",", ":"), ensure_ascii=False), safe="")
    return f"https://www.comparis.ch/immobilien/result/list?requestobject={encoded}"


def immobilier_ch_search_url(canton: str) -> str:
    return (
        "https://www.immobilier.ch/fr/acheter/appartement-maison/"
        f"{IMMOBILIER_CH_SLUGS[canton]}/page-1"
    )


def _source_config_urls(source: str) -> Callable[[str], list[str]]:
    def urls(canton: str) -> list[str]:
        return [cfg.url for cfg in get_sale_source_urls(source=source, canton=canton)]

    return urls


def _generic_input(urls: list[str], max_items: int) -> dict[str, Any]:
    return {"startUrls": [{"url": u} for u in urls], "maxItems": max_items, "offer": "sale"}


def _comparis_input(urls: list[str], max_items: int) -> dict[str, Any]:
    return {
        "startUrls": urls,  # éditeur « stringList » : liste de chaînes
        "maxItems": max_items,
        "monitoringMode": False,
        "agencyList": False,
        # Enrichissement d'e-mails : hors périmètre v1 (pas d'enrichissement agressif de
        # contacts) et facturé en plus par e-mail trouvé.
        "enrichEmails": False,
        "qualifyByPayment": False,
    }


def _immobilier_ch_input(urls: list[str], max_items: int) -> dict[str, Any]:
    return {"startUrls": [{"url": u} for u in urls], "maxItems": max_items}


@dataclass(frozen=True)
class ApifyPlatform:
    key: str
    label: str
    default_actor: str
    actor_env: str
    start_urls: Callable[[str], list[str]]
    build_input: Callable[[list[str], int], dict[str, Any]]
    assume_sale: bool = False
    note: str = ""

    @property
    def source_name(self) -> str:
        return f"{self.key}_apify"

    def actor_id(self, fallback: str | None = None) -> str:
        """Acteur : variable dédiée du .env, sinon ``fallback`` (APIFY_ACTOR_ID), sinon défaut."""
        if self.actor_env != "APIFY_ACTOR_ID":
            return (os.environ.get(self.actor_env) or "").strip() or self.default_actor
        return (fallback or "").strip() or self.default_actor

    def run_input(self, canton: str, max_items: int) -> dict[str, Any]:
        return self.build_input(self.start_urls(canton), max_items)


PLATFORMS: dict[str, ApifyPlatform] = {
    "homegate": ApifyPlatform(
        key="homegate",
        label="Homegate",
        default_actor="ninhothedev/swiss-real-estate-scraper",
        actor_env="APIFY_ACTOR_ID",
        start_urls=_source_config_urls("homegate"),
        build_input=_generic_input,
    ),
    "immoscout": ApifyPlatform(
        key="immoscout",
        label="ImmoScout24",
        default_actor="ninhothedev/swiss-real-estate-scraper",
        actor_env="APIFY_ACTOR_ID",
        start_urls=_source_config_urls("immoscout"),
        build_input=_generic_input,
    ),
    "comparis": ApifyPlatform(
        key="comparis",
        label="Comparis",
        default_actor="memo23/comparis-ch-scraper",
        actor_env="APIFY_COMPARIS_ACTOR_ID",
        start_urls=lambda canton: [comparis_search_url(canton)],
        build_input=_comparis_input,
        assume_sale=True,
        note="Acteur à tester : commencez par --dry-run --max-items 5.",
    ),
    "immobilier_ch": ApifyPlatform(
        key="immobilier_ch",
        label="Immobilier.ch",
        default_actor="lexis-solutions/immobilier-ch-scraper",
        actor_env="APIFY_IMMOBILIER_CH_ACTOR_ID",
        start_urls=lambda canton: [immobilier_ch_search_url(canton)],
        build_input=_immobilier_ch_input,
        assume_sale=True,
        note="Prêt pour un essai en ligne de commande ; ≈ 0.01 $ par annonce (10× Comparis).",
    ),
}


def platform_label(key: str | None) -> str:
    if not key:
        return "Non attribué (avant v5)"
    platform = PLATFORMS.get(key)
    return platform.label if platform else key
