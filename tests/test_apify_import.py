"""Import des items Apify dans source_listings (normalisation, filtrage strict, déduplication)."""

import importlib.util
import json
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from sqlalchemy import func, select

from immo_ne_collector.models import ApifyUsage, Property, SourceListing
from immo_ne_collector.services import apify_import

ROOT = Path(__file__).resolve().parents[1]

ITEM_NE = {
    "id": "4001",
    "url": "https://www.homegate.ch/acheter/4001",
    "title": "Appartement 4.5 pièces avec vue lac",
    "price": 850000,
    "rooms": 4.5,
    "livingArea": 120,
    "address": {"street": "Rue du Seyon", "streetNumber": "12"},
    "zip": "2000",
    "city": "Neuchâtel",
    "propertyType": "Appartement",
    "description": "Bel appartement lumineux.",
    "images": [{"url": "https://media.homegate.ch/1.jpg"}, "https://media.homegate.ch/2.jpg"],
    "agency": {"name": "Immo Lac SA", "email": "vente@immolac.ch"},
}


def _item(**overrides):
    return {**ITEM_NE, **overrides}


def test_item_vers_raw_listing():
    raw = apify_import.apify_item_to_raw_listing(ITEM_NE)
    assert raw.source == "homegate_apify" and raw.source_listing_id == "4001"
    assert (raw.price_raw, raw.rooms_raw, raw.living_area_raw) == ("850000", "4.5", "120")
    assert raw.address_raw == "Rue du Seyon 12" and raw.postal_code_raw == "2000"
    assert raw.raw_data["transaction_type"] == "sale"  # déduit de /acheter/ dans l'URL
    assert raw.raw_data["images"] == [
        "https://media.homegate.ch/1.jpg",
        "https://media.homegate.ch/2.jpg",
    ]
    assert raw.raw_data["agency_name"] == "Immo Lac SA"
    assert raw.raw_data["agency_email"] == "vente@immolac.ch"
    assert raw.raw_data["apify_item"]["id"] == "4001"


def test_cles_alternatives_et_offre_declaree():
    raw = apify_import.apify_item_to_raw_listing(
        {
            "link": "https://example.test/annonce/9",
            "name": "Maison",
            "sellingPrice": "CHF 1'200'000.–",
            "numberOfRooms": "6",
            "livingSpace": "180 m²",
            "postalCode": "2022",
            "locality": "Bevaix",
            "offerType": "BUY",
            "contactEmail": "pas une adresse",
        }
    )
    assert raw.url == "https://example.test/annonce/9" and raw.title == "Maison"
    assert raw.price_raw == "CHF 1'200'000.–" and raw.city_raw == "Bevaix"
    assert raw.raw_data["transaction_type"] == "sale"
    assert "agency_email" not in raw.raw_data  # adresse invalide ignorée


def test_item_sans_url_ignore():
    assert apify_import.apify_item_to_raw_listing({"title": "x"}) is None
    assert apify_import.apify_item_to_raw_listing({"url": "javascript:alert(1)"}) is None


def test_filtrage_strict_canton_et_vente():
    items = [
        ITEM_NE,
        _item(id="2", url="https://www.homegate.ch/acheter/2", zip="1003", city="Lausanne"),
        _item(id="3", url="https://www.homegate.ch/louer/3"),
        _item(id="4", url="https://example.test/4"),  # offre inconnue → rejetée
        _item(id="5", url="https://www.homegate.ch/acheter/5", priceUnit="MONTHLY"),
        {"title": "sans url"},
    ]
    batch, report = apify_import.build_apify_batch(items, canton="NE")
    assert [listing.source_listing_id for listing in batch.listings] == ["4001"]
    assert report.received == 6 and report.without_url == 1
    assert report.excluded_canton == 1 and report.excluded_not_sale == 3 and report.kept == 1
    listing = batch.listings[0]
    assert listing.raw_data["detected_canton"] == "NE"
    assert listing.price_chf == Decimal("850000") and listing.city == "Neuchâtel"


def test_plafond_d_items():
    items = [_item(id=str(i), url=f"https://www.homegate.ch/acheter/{i}") for i in range(150)]
    _, report = apify_import.build_apify_batch(items, canton="NE", max_items=500)
    assert report.received == apify_import.MAX_ITEMS_CAP


def test_cout_et_dataset_du_run():
    run = {"status": "SUCCEEDED", "usageTotalUsd": 0.0123, "defaultDatasetId": "ds1"}
    usage = apify_import.apify_usage_from_run(run, "acteur/x")
    assert (usage.actor_id, usage.cost, usage.status) == (
        "acteur/x",
        Decimal("0.0123"),
        "SUCCEEDED",
    )
    assert apify_import.run_dataset_id(run) == "ds1"
    obj = SimpleNamespace(
        status="ActorJobStatus.FAILED", usage_total_usd=None, default_dataset_id="d"
    )
    assert apify_import.apify_usage_from_run(obj, "a").status == "FAILED"
    assert apify_import.run_dataset_id(obj) == "d"


async def test_dry_run_n_ecrit_rien(monkeypatch):
    async def boom(*_a, **_k):
        raise AssertionError("ne doit pas persister")

    monkeypatch.setattr(apify_import, "persist_collection_batch", boom)
    report = await apify_import.import_apify_items([ITEM_NE], canton="NE", dry_run=True)
    assert report.kept == 1 and report.persistence is None


@pytest.mark.db
async def test_import_en_base_puis_idempotent():
    from immo_ne_collector.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        first = await apify_import.import_apify_items([ITEM_NE], canton="NE", session=session)
        assert first.persistence.created_count == 1 and not first.errors
        again = await apify_import.import_apify_items([ITEM_NE], canton="NE", session=session)
        assert again.persistence.created_count == 0 and again.persistence.unchanged_count == 1

        rows = (await session.execute(select(SourceListing))).scalars().all()
        assert len(rows) == 1
        row = rows[0]
        assert row.source == "homegate_apify" and row.price_chf == Decimal("850000")
        assert row.address_full == "Rue du Seyon 12" and row.raw_data["detected_canton"] == "NE"
        prop = await session.get(Property, row.property_id)
        assert prop.city == "Neuchâtel" and prop.sitn_eligible  # adresse complète


@pytest.mark.db
async def test_script_from_json(tmp_path, capsys):
    from immo_ne_collector.db import AsyncSessionLocal

    path = tmp_path / "dataset.json"
    path.write_text(json.dumps([ITEM_NE, _item(id="9", url="https://www.homegate.ch/louer/9")]))
    spec = importlib.util.spec_from_file_location(
        "collect_apify_to_db", ROOT / "scripts" / "collect_apify_to_db.py"
    )
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)

    assert await script.main(["--cantons", "NE", "--from-json", str(path)]) == 0
    out = capsys.readouterr().out
    assert "retenus=1" in out and "créés=1" in out
    async with AsyncSessionLocal() as session:
        assert (await session.execute(select(func.count(SourceListing.id)))).scalar_one() == 1
        # --from-json n'appelle pas l'API : aucun coût enregistré
        assert (await session.execute(select(func.count(ApifyUsage.id)))).scalar_one() == 0


def test_script_refuse_un_plafond_trop_haut():
    spec = importlib.util.spec_from_file_location(
        "collect_apify_to_db", ROOT / "scripts" / "collect_apify_to_db.py"
    )
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    with pytest.raises(SystemExit):
        script._parse_args(["--max-items", "1000"])
    with pytest.raises(SystemExit):
        script._parse_args(["--cantons", "ZH"])
