"""Properstar via Apify (Lot 3) : adaptateur des items, adresse masquée, registre et coût relu."""

from __future__ import annotations

import copy
from decimal import Decimal

from immo_ne_collector.services import apify_import
from immo_ne_collector.services.apify_platforms import PLATFORMS
from immo_ne_collector.services.collection_jobs import ENABLED_SOURCES, SOURCE_NOTES
from immo_ne_collector.services.properstar_items import (
    flatten_properstar_item,
    is_properstar_item,
)
from immo_ne_collector.services.scraping_manager import APIFY_SOURCES, NATIVE_SOURCES

# Structure réelle de memo23/properstar-leads-scraper (essai NE du 08.12.2026), réduite et
# anonymisée (noms, téléphones et identifiants fictifs).
ITEM = {
    "listing": {
        "id": 900000001,
        "class": "PropertyListing",
        "transactionType": {"id": "Sell", "name": "Sell"},
        "type": {"id": "House", "name": "House"},
        "subType": {"id": "DetachedHouse", "name": "Detached house"},
        "price": {
            "show": True,
            "values": [
                {"currencyId": "CHF", "type": "Original", "value": 900000},
                {"currencyId": "USD", "type": "Converted", "value": 1055670.18},
            ],
        },
        "area": {"living": 125, "land": 463, "values": []},
        "numberOf": {"rooms": 6.5, "bathrooms": 2},
        "title": [
            {"language": "de", "text": "Zweifamilienhaus zum Renovieren", "original": False},
            {"language": "fr", "text": "Maison de deux appartements à rénover", "original": True},
        ],
        "automaticTitle": "House for sale (Neuchâtel, Switzerland)",
        "descriptionFull": [
            {"language": "fr", "text": "Maison de 1928<br/><br/><ul><li>Cave</li></ul>"},
        ],
        "location": {
            "city": "Neuchâtel",
            "postcode": "2000",
            "address1": "Chemin des Exemples 26",
            "showAddress": True,
            "showPostcode": True,
            "latitude": 47.0008,
            "longitude": 6.9428,
            "geocodeLevel": "Address",
        },
        "contactUsers": [
            {
                "type": "MainAgencyContact",
                "firstName": "Agence Exemple Sàrl",
                "address": "Rue de la Poste 1",
                "phone": "+41000000000",
            }
        ],
        "resources": {
            "pictures": {
                "items": [
                    {
                        "url": "https://files-api.properstar.com/api/v2/files/b/12",
                        "displayOrder": 2,
                    },
                    {
                        "url": "https://files-api.properstar.com/api/v2/files/a/12",
                        "displayOrder": 1,
                    },
                ]
            }
        },
        "reference": "mig-0000-0000000",
        "publicationDate": "2026-09-01T17:41:23.647",
    },
    "places": [{"type": "premise", "localizations": [{"name": "Chemin des Exemples 26"}]}],
    "_source": "internal-handler-got",
    "_itemUrl": "https://www.properstar.com/listing/900000001",
}


def _hidden_address_item() -> dict:
    """Adresse masquée par l'agence : l'acteur la renvoie quand même (address1 absent, places)."""
    item = copy.deepcopy(ITEM)
    item["listing"]["location"] = {
        "city": "Région Littoral, Neuchâtel",
        "postcode": "2000",
        "showAddress": False,
        "showPostcode": True,
        "latitude": 46.99,
        "longitude": 6.92,
        "geocodeLevel": "City",
    }
    item["places"] = [
        {"type": "premise", "localizations": [{"name": "Av. Cachée 21, 2000 Neuchâtel"}]}
    ]
    item["listing"]["contactUsers"] = [
        {"type": "MainAgencyContact", "firstName": "Jean", "lastName": "Courtier ", "mobile": "+41"}
    ]
    return item


def test_detects_properstar_items_only():
    assert is_properstar_item(ITEM)
    assert not is_properstar_item({"url": "https://www.homegate.ch/buy/1", "id": "1"})
    assert not is_properstar_item({"ad": {"AdId": 1}})


def test_flatten_public_address_listing():
    flat = flatten_properstar_item(ITEM)
    assert flat["url"] == "https://www.properstar.com/listing/900000001"
    assert flat["id"] == "900000001"
    assert flat["title"] == "Maison de deux appartements à rénover"  # texte d'origine
    assert (flat["propertyType"], flat["offerType"]) == ("maison", "sale")
    assert (flat["price"], flat["rooms"], flat["livingArea"]) == (900000, 6.5, 125)
    assert (flat["address"], flat["zip"], flat["city"]) == (
        "Chemin des Exemples 26",
        "2000",
        "Neuchâtel",
    )
    assert flat["description"] == "Maison de 1928\nCave"
    assert flat["images"][0].endswith("/a/12")  # ordre d'affichage
    assert flat["agencyName"] == "Agence Exemple Sàrl"
    kept = flat["properstar"]
    assert kept["address_hidden"] is False and kept["latitude"] == 47.0008
    # Ni traductions, ni lieux géocodés, ni contacts dans la copie gardée.
    assert "title" not in kept["listing"] and "contactUsers" not in kept["listing"]
    assert "places" not in flat


def test_hidden_address_is_never_used():
    flat = flatten_properstar_item(_hidden_address_item())
    assert "address" not in flat
    assert flat["city"] == "Neuchâtel"  # « Région Littoral, » retiré
    assert flat["properstar"]["address_hidden"] is True
    assert "latitude" not in flat["properstar"]  # centre de la localité, pas le bien
    assert "Cachée" not in repr(flat)
    assert "agencyName" not in flat  # prénom + nom : un courtier, pas une agence


def test_hidden_address_listing_needs_completion_without_sitn():
    raw = apify_import.apify_item_to_raw_listing(
        _hidden_address_item(), source="properstar_apify", assume_sale=True
    )
    assert raw is not None and raw.address_raw is None
    assert raw.raw_data["address_hidden_by_agency"] is True
    assert "Cachée" not in repr(raw.raw_data)
    batch, report = apify_import.build_apify_batch(
        [_hidden_address_item(), ITEM], canton="NE", source="properstar_apify", assume_sale=True
    )
    assert (report.received, report.without_url, report.kept) == (2, 0, 2)
    by_id = {listing.source_listing_id: listing for listing in batch.listings}
    assert by_id["900000001"].postal_code == "2000"


def test_price_on_request_and_rent():
    item = copy.deepcopy(ITEM)
    item["listing"]["price"] = {"show": False, "values": []}
    raw = apify_import.apify_item_to_raw_listing(item, source="properstar_apify", assume_sale=True)
    assert raw.price_raw is None and raw.raw_data["price_on_request"] is True
    item["listing"]["transactionType"] = {"id": "Rent"}
    raw = apify_import.apify_item_to_raw_listing(item, source="properstar_apify", assume_sale=True)
    assert raw.raw_data["transaction_type"] == "rent"


def test_platform_input_and_settings():
    run_input = PLATFORMS["properstar"].run_input("NE", 20)
    assert run_input["startUrls"] == [
        "https://www.properstar.com/switzerland/neuchatel-canton/buy/apartment-house"
    ]
    assert run_input["enrichEmails"] is False and run_input["maxItems"] == 20
    assert len(PLATFORMS["properstar"].run_input("JU", 5)["startUrls"]) == 2
    assert PLATFORMS["properstar"].assume_sale
    assert "tutti" not in PLATFORMS and "ricardo" not in PLATFORMS
    assert "properstar" in APIFY_SOURCES and "properstar" in ENABLED_SOURCES
    assert "properstar" in SOURCE_NOTES
    assert "properstar" not in NATIVE_SOURCES  # jamais dans la collecte planifiée (payant)


class _FakeRunClient:
    def __init__(self, costs):
        self.costs = list(costs)
        self.reads = 0

    def run(self, run_id):
        assert run_id == "r1"
        return self

    def get(self):
        self.reads += 1
        return {"id": "r1", "usageTotalUsd": self.costs.pop(0)}


def test_refresh_run_cost_waits_for_final_cost():
    client = _FakeRunClient([0.0058, 0.0058, 0.9])
    sleeps: list[float] = []
    run = apify_import.refresh_run_cost(
        client, {"id": "r1", "usageTotalUsd": 0.005}, sleep=sleeps.append
    )
    assert run["usageTotalUsd"] == 0.0058  # deux lectures égales : coût définitif
    assert client.reads == 2 and sleeps == [3.0, 3.0]


def test_refresh_run_cost_bounded_and_tolerant():
    client = _FakeRunClient([0.0, 0.0, 0.0, 0.0])
    run = apify_import.refresh_run_cost(client, {"id": "r1"}, sleep=lambda _s: None)
    assert client.reads == 4 and run["usageTotalUsd"] == 0.0

    class Broken:
        def run(self, _id):
            raise RuntimeError("réseau")

    original = {"id": "r1", "usageTotalUsd": 0.005}
    assert apify_import.refresh_run_cost(Broken(), original, sleep=lambda _s: None) is original
    assert apify_import.refresh_run_cost(Broken(), {"status": "OK"}) == {"status": "OK"}


def test_run_cost_from_charged_events_when_usage_lags():
    """Run tel que renvoyé à la fin : usageTotalUsd = lancement seul, compteurs déjà à jour."""
    run = {
        "id": "r1",
        "status": "SUCCEEDED",
        "usageTotalUsd": 0.005,
        "chargedEventCounts": {"apify-default-dataset-item": 5, "apify-actor-start": 1},
        "pricingInfo": {
            "pricingModel": "PAY_PER_EVENT",
            "pricingPerEvent": {
                "actorChargeEvents": {
                    "apify-default-dataset-item": {"eventPriceUsd": 0.0008},
                    "apify-actor-start": {"eventPriceUsd": 0.005},
                    "contact-email": {"eventPriceUsd": 0.05},
                }
            },
        },
    }
    assert apify_import.run_cost_usd(run) == Decimal("0.009")
    assert apify_import.apify_usage_from_run(run, "a").cost == Decimal("0.009")
    # Grille par palier sans prix résolu : palier FREE.
    run["pricingInfo"]["pricingPerEvent"]["actorChargeEvents"]["apify-default-dataset-item"] = {
        "eventTieredPricingUsd": {"FREE": {"tieredEventPriceUsd": 0.002}}
    }
    assert apify_import.run_cost_usd(run) == Decimal("0.015")
    # Acteur loué ou au temps de calcul (sans événements) : usageTotalUsd tel quel.
    assert apify_import.run_cost_usd({"usageTotalUsd": 0.15}) == Decimal("0.15")
    assert apify_import.run_cost_usd({}) == Decimal("0")
