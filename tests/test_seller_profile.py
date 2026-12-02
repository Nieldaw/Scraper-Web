"""Badge vendeur (agence / particulier / inconnu), profil dans la barre du haut, page Mon compte."""

import importlib.util
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from immo_ne_collector.main import app
from immo_ne_collector.models import Property, PropertyHistory, SourceListing
from immo_ne_collector.scrapers.anibis_detail import parse_anibis_detail
from immo_ne_collector.services.anibis_enrichment import seller_fields
from immo_ne_collector.services.seller import seller_kind

ROOT = Path(__file__).resolve().parents[1]
DETAIL_HTML = (ROOT / "tests/fixtures/html/anibis_detail_apartment.html").read_text(
    encoding="utf-8"
)
NOW = datetime.now(UTC)


def _with_seller(kind: str, name: str) -> str:
    ld = {
        "@context": "https://schema.org",
        "@type": "Product",
        "offers": {"@type": "Offer", "price": 1, "seller": {"@type": kind, "name": name}},
    }
    block = f'<script type="application/ld+json">{json.dumps(ld)}</script>'
    return DETAIL_HTML + block


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


# --- Lecture du vendeur et classement -----------------------------------------------------


def test_fiche_lit_le_vendeur_des_donnees_structurees():
    detail = parse_anibis_detail(_with_seller("Organization", "Régie du Lac SA"))
    assert (detail.seller_type, detail.seller_name) == ("organization", "Régie du Lac SA")
    detail = parse_anibis_detail(_with_seller("Person", "Marie"))
    assert (detail.seller_type, detail.seller_name) == ("person", "Marie")
    assert parse_anibis_detail(DETAIL_HTML).seller_type is None


def test_champs_vendeur_une_agence_renseigne_aussi_agency_name():
    assert seller_fields("organization", "Régie X") == {
        "seller_type": "organization",
        "seller_name": "Régie X",
        "agency_name": "Régie X",
    }
    assert seller_fields("person", "Marie") == {"seller_type": "person", "seller_name": "Marie"}
    assert seller_fields(None, None) == {}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ({"seller_type": "organization", "seller_name": "Régie X"}, "agency"),
        ({"agency_name": "Agence importée par Apify"}, "agency"),
        ({"seller_type": "person", "seller_name": "Marie"}, "private"),
        # Compte personnel au nom de société : compté comme agence.
        ({"seller_type": "person", "seller_name": "Seb'Immo"}, "agency"),
        ({"seller_type": "person", "seller_name": "Dupont Construction SA"}, "agency"),
        ({}, "unknown"),
        (None, "unknown"),
    ],
)
def test_classement_du_vendeur(raw, expected):
    assert seller_kind(raw) == expected


# --- Badge sur les cartes et la fiche -----------------------------------------------------


async def _add(**kwargs):
    from immo_ne_collector.db import AsyncSessionLocal

    values = {"title": "Villa", "city": "Bevaix", "first_seen_at": NOW - timedelta(days=3),
              "last_seen_at": NOW, "raw_data": {}, **kwargs}  # fmt: skip
    async with AsyncSessionLocal() as session:
        prop = Property(**values)
        session.add(prop)
        await session.commit()
        return prop.id


def _card(html: str, title: str) -> str:
    return next(c for c in html.split('class="card-cell')[1:] if f">{title}</h3>" in c)


@pytest.mark.db
async def test_badge_vendeur_sur_les_cartes_et_la_fiche():
    agency = await _add(title="Chez agence", raw_data=seller_fields("organization", "Régie X"))
    await _add(title="Chez particulier", raw_data={"seller_type": "person", "seller_name": "Marie"})
    await _add(title="Sans info", raw_data={})
    async with _client() as http:
        page = (await http.get("/properties")).text
        detail = (await http.get(f"/properties/{agency}")).text
    assert "seller-agency" in _card(page, "Chez agence") and ">Agence<" in _card(
        page, "Chez agence"
    )
    assert "seller-private" in _card(page, "Chez particulier")
    assert ">Particulier<" in _card(page, "Chez particulier")
    assert "seller-unknown" in _card(page, "Sans info")
    assert ">Vendeur inconnu<" in _card(page, "Sans info")
    # Le vert reste réservé à « Traité » : badge vendeur neutre.
    assert "text-success" not in _card(page, "Chez particulier")
    assert "seller-agency" in detail and "Régie X" in detail


# --- Rattrapage des biens existants depuis le cache, sans historique -----------------------


@pytest.mark.db
async def test_rattrapage_depuis_les_fiches_en_cache(tmp_path):
    from immo_ne_collector.db import AsyncSessionLocal
    from immo_ne_collector.scrapers.http_fetcher import build_cache_filename

    url = "https://www.anibis.ch/fr/vi/123456"
    prop_id = await _add(title="Rattrapage", raw_data={"price_status": "detail_page"})
    async with AsyncSessionLocal() as session:
        session.add(
            SourceListing(
                source="anibis_cached", source_listing_id="123456", url=url,
                property_id=prop_id, raw_data={"price_status": "detail_page"},
            )
        )  # fmt: skip
        await session.commit()
    (tmp_path / build_cache_filename(url)).write_text(_with_seller("Person", "Marie"))

    spec = importlib.util.spec_from_file_location(
        "backfill_seller_type", ROOT / "scripts" / "backfill_seller_type.py"
    )
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    assert (await script.backfill(cache_dir=tmp_path, dry_run=True))["private"] == 1
    async with AsyncSessionLocal() as session:
        assert "seller_type" not in (await session.get(Property, prop_id)).raw_data

    counts = await script.backfill(cache_dir=tmp_path)
    assert counts["private"] == 1
    async with AsyncSessionLocal() as session:
        prop = await session.get(Property, prop_id)
        assert prop.raw_data["seller_type"] == "person"
        assert prop.raw_data["price_status"] == "detail_page"  # le reste est conservé
        assert (await session.execute(select(func.count(PropertyHistory.id)))).scalar_one() == 0


# --- Profil dans la barre du haut et page Mon compte -------------------------------------


async def test_avatar_profil_dans_la_barre_du_haut():
    async with _client() as http:
        html = (await http.get("/analysis")).text
    header = html.split("<header")[1].split("</header>")[0]
    profile = header.split('class="profile-menu')[1].split("</details>")[0]
    assert 'aria-label="Profil : Collecteur"' in profile
    assert "Collecteur" in profile and 'href="/account"' in profile and "Gérer le compte" in profile
    # L'avatar est juste après le bouton de thème.
    assert header.index("data-theme-toggle") < header.index('class="profile-menu')


@pytest.mark.db
async def test_page_mon_compte_sans_secret(monkeypatch):
    from immo_ne_collector.web import routes

    monkeypatch.setattr(routes.email_generation, "get_api_key", lambda: "sk-ant-secret-123")
    monkeypatch.setattr(
        routes, "apify_problem", lambda: "APIFY_TOKEN manquant dans le fichier .env"
    )
    async with _client() as http:
        r = await http.get("/account")
    assert r.status_code == 200
    assert "Mon compte" in r.text and "Collecteur" in r.text
    assert "Anthropic" in r.text and "Apify" in r.text and "SMTP" in r.text
    assert "APIFY_TOKEN manquant" in r.text
    assert "sk-ant-secret-123" not in r.text
    assert "Bientôt disponible" not in r.text
