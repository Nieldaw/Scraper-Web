"""Registre des plateformes Apify (Comparis, Immobilier.ch…) et coût enregistré par site."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from immo_ne_collector.services import apify_import
from immo_ne_collector.services.apify_platforms import PLATFORMS, platform_label
from immo_ne_collector.services.collection_jobs import (
    DISABLED_SOURCES,
    ENABLED_SOURCES,
    CollectionRequest,
)
from immo_ne_collector.services.scraping_manager import (
    APIFY_SOURCES,
    NATIVE_SOURCES,
    build_steps,
    split_sources,
)

ROOT = Path(__file__).resolve().parents[1]


def test_comparis_input_is_a_sale_search_without_email_enrichment():
    run_input = PLATFORMS["comparis"].run_input("NE", 5)
    assert run_input["maxItems"] == 5
    assert run_input["enrichEmails"] is False  # hors périmètre v1 + facturé en plus
    assert run_input["agencyList"] is False
    (url,) = run_input["startUrls"]
    assert isinstance(url, str)  # éditeur « stringList »
    request = json.loads(parse_qs(urlparse(url).query)["requestobject"][0])
    assert request["DealType"] == 20  # acheter
    assert request["LocationSearchString"] == "Neuchâtel (canton)"


def test_immobilier_ch_input_uses_request_list_sources():
    run_input = PLATFORMS["immobilier_ch"].run_input("VD", 10)
    assert run_input == {
        "startUrls": [
            {"url": "https://www.immobilier.ch/fr/acheter/appartement-maison/vaud/page-1"}
        ],
        "maxItems": 10,
    }


def test_homegate_input_unchanged():
    run_input = PLATFORMS["homegate"].run_input("NE", 20)
    assert run_input["offer"] == "sale" and run_input["maxItems"] == 20
    assert all("homegate.ch" in u["url"] for u in run_input["startUrls"])


def test_actor_ids(monkeypatch):
    monkeypatch.delenv("APIFY_COMPARIS_ACTOR_ID", raising=False)
    assert PLATFORMS["comparis"].actor_id("x/ignored") == "memo23/comparis-ch-scraper"
    monkeypatch.setenv("APIFY_COMPARIS_ACTOR_ID", "moi/autre-acteur")
    assert PLATFORMS["comparis"].actor_id() == "moi/autre-acteur"
    assert PLATFORMS["homegate"].actor_id("u/perso") == "u/perso"  # APIFY_ACTOR_ID
    assert PLATFORMS["immoscout"].actor_id(None) == "ninhothedev/swiss-real-estate-scraper"


def test_platform_labels():
    assert platform_label("comparis") == "Comparis"
    assert platform_label(None) == "Non attribué (avant v5)"
    assert platform_label("inconnu") == "inconnu"


def test_assume_sale_only_fills_unknown_offer():
    sale_search = {"url": "https://www.comparis.ch/immobilien/marktplatz/details/show/1", "id": "1"}
    raw = apify_import.apify_item_to_raw_listing(sale_search, source="comparis_apify")
    assert raw.raw_data["transaction_type"] == "unknown"  # rejeté par le filtre strict
    raw = apify_import.apify_item_to_raw_listing(
        sale_search, source="comparis_apify", assume_sale=True
    )
    assert raw.raw_data["transaction_type"] == "sale"
    assert raw.raw_data["transaction_type_reason"] == "sale_search_start_url"
    rent = {**sale_search, "offerType": "rent"}
    raw = apify_import.apify_item_to_raw_listing(rent, source="comparis_apify", assume_sale=True)
    assert raw.raw_data["transaction_type"] == "rent"  # une location explicite reste rejetée


def test_usage_row_carries_platform_and_items():
    usage = apify_import.apify_usage_from_run(
        {"status": "SUCCEEDED", "usageTotalUsd": 0.15}, "memo23/comparis-ch-scraper",
        platform="comparis", items=100,
    )  # fmt: skip
    assert (usage.platform, usage.items) == ("comparis", 100)


def test_manager_routes_comparis_to_apify_and_keeps_immobilier_ch_off_ui():
    assert "comparis" in APIFY_SOURCES and "comparis" in ENABLED_SOURCES
    assert "immobilier_ch" not in ENABLED_SOURCES and "immobilier_ch" in DISABLED_SOURCES
    assert "comparis" not in NATIVE_SOURCES  # jamais dans la collecte planifiée (payant)
    native, apify = split_sources(["realadvisor", "comparis"])
    assert (native, apify) == (["realadvisor"], ["comparis"])
    steps = build_steps(CollectionRequest(sources=["comparis"], cantons=["NE"], max_listings=5))
    (step,) = steps
    assert step.label == "Apify (comparis)"
    assert step.argv[step.argv.index("--platform") + 1] == "comparis"
    assert step.argv[step.argv.index("--max-items") + 1] == "5"


def _load_script():
    spec = importlib.util.spec_from_file_location(
        "collect_apify_to_db_platforms", ROOT / "scripts" / "collect_apify_to_db.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_script_accepts_new_platforms():
    script = _load_script()
    args = script._parse_args(["--platform", "comparis", "--cantons", "NE", "--max-items", "5"])
    assert args.source == "comparis_apify"
    args = script._parse_args(["--platform", "immobilier_ch"])
    assert args.source == "immobilier_ch_apify"
    with pytest.raises(SystemExit):
        script._parse_args(["--platform", "inconnu"])


async def test_script_records_cost_per_platform(monkeypatch):
    """Faux client Apify : l'acteur Comparis reçoit son format, le coût est rattaché au site."""
    script = _load_script()
    calls: dict = {}
    recorded: list = []

    class FakeActor:
        def __init__(self, actor_id):
            calls["actor"] = actor_id

        def call(self, run_input):
            calls["input"] = run_input
            return {"status": "SUCCEEDED", "usageTotalUsd": 0.06, "defaultDatasetId": "ds"}

    class FakeDataset:
        def iterate_items(self, limit):
            return iter(
                [
                    {
                        "url": "https://www.comparis.ch/immobilien/marktplatz/details/show/7",
                        "id": "7",
                        "price": 650000,
                        "zip": "2000",
                        "city": "Neuchâtel",
                    }
                ]
            )

    class FakeClient:
        def __init__(self, token):
            pass

        def actor(self, actor_id):
            return FakeActor(actor_id)

        def dataset(self, _id):
            return FakeDataset()

    import sys
    import types

    monkeypatch.setitem(sys.modules, "apify_client", types.SimpleNamespace(ApifyClient=FakeClient))
    monkeypatch.setattr(script, "get_settings", lambda: types.SimpleNamespace(
        apify_token="fake", apify_actor_id="ninhothedev/swiss-real-estate-scraper"
    ))  # fmt: skip
    monkeypatch.delenv("APIFY_COMPARIS_ACTOR_ID", raising=False)

    async def fake_record(run, actor_id, platform, items):
        recorded.append((actor_id, platform, items))

    monkeypatch.setattr(script, "_record_usage", fake_record)
    code = await script.main(
        ["--platform", "comparis", "--cantons", "NE", "--max-items", "5", "--dry-run"]
    )
    assert code == 0
    assert calls["actor"] == "memo23/comparis-ch-scraper"
    assert calls["input"]["enrichEmails"] is False
    assert recorded == [("memo23/comparis-ch-scraper", "comparis", 1)]
