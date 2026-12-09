"""Page Propriétés : sélection multiple (traités / rafraîchir), agence, tris, badge Nouveau,
export CSV, et les 3 faux brouillons de /prospection."""

import csv
import importlib.util
import io
import re
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import func, select

from immo_ne_collector.main import app
from immo_ne_collector.models import EmailDraft, Property, PropertyHistory
from immo_ne_collector.scrapers.safety import ScraperHTTPError
from immo_ne_collector.services.exports import EXPORT_HEADERS

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "src/immo_ne_collector/web/static/style.css").read_text(encoding="utf-8")
DETAIL_HTML = (ROOT / "tests/fixtures/html/anibis_detail_apartment.html").read_text(
    encoding="utf-8"
)
NOW = datetime.now(UTC)


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def _add(**kwargs) -> uuid.UUID:
    from immo_ne_collector.db import AsyncSessionLocal

    values = {"title": "Villa", "city": "Bevaix", "first_seen_at": NOW - timedelta(days=3),
              "last_seen_at": NOW, "raw_data": {}, **kwargs}  # fmt: skip
    async with AsyncSessionLocal() as session:
        prop = Property(**values)
        session.add(prop)
        await session.commit()
        return prop.id


async def _processed(*ids) -> list[bool]:
    from immo_ne_collector.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        rows = dict((await session.execute(select(Property.id, Property.is_processed))).all())
    return [rows[i] for i in ids]


# --- Sélection multiple : marquer comme traités -------------------------------------------


@pytest.mark.db
async def test_marquer_plusieurs_biens_comme_traites_puis_les_remettre():
    a, b, c = await _add(title="A"), await _add(title="B"), await _add(title="C")
    async with _client() as http:
        resp = await http.post(
            "/properties/bulk",
            data={
                "action": "processed",
                "ids": [str(a), str(b)],
                "back": "status=all&sort=price_asc&evil=1&page=2",
            },  # fmt: skip
        )
        assert resp.status_code == 303
        location = resp.headers["location"]
        assert location.startswith("/properties?") and "sort=price_asc" in location
        assert "evil" not in location and "done=processed" in location and "n=2" in location
        assert await _processed(a, b, c) == [True, True, False]

        page = (await http.get(location)).text
        assert "2 biens marqués comme traités." in page

        await http.post("/properties/bulk", data={"action": "unprocessed", "ids": [str(a)]})
        assert await _processed(a, b, c) == [False, True, False]


@pytest.mark.db
async def test_action_groupee_sans_selection_ou_invalide():
    async with _client() as http:
        resp = await http.post("/properties/bulk", data={"action": "processed"})
        assert resp.status_code == 303 and "n=0" in resp.headers["location"]
        assert (
            await http.post(
                "/properties/bulk", data={"action": "delete", "ids": [str(uuid.uuid4())]}
            )
        ).status_code == 422


async def test_page_proprietes_a_les_cases_et_la_barre_d_action(monkeypatch):
    html = (ROOT / "src/immo_ne_collector/web/templates/_components.html").read_text(
        encoding="utf-8"
    )
    assert 'name="ids"' in html and 'form="bulk"' in html and "{% if selectable %}" in html
    props = (ROOT / "src/immo_ne_collector/web/templates/properties.html").read_text(
        encoding="utf-8"
    )
    for needle in ('id="bulk"', 'value="processed"', 'value="refresh"', "asset('bulk.js')"):
        assert needle in props, needle
    async with _client() as http:
        js = await http.get("/static/bulk.js")
    assert js.status_code == 200 and "data-select-page" in js.text


# --- Sélection multiple : rafraîchir -----------------------------------------------------


async def _persist_anibis(listing_id: str, price: str = "1052727") -> uuid.UUID:
    from immo_ne_collector.db import AsyncSessionLocal
    from immo_ne_collector.scrapers.base import RawListing
    from immo_ne_collector.services.collection import CollectionBatch
    from immo_ne_collector.services.normalization import normalize_raw_listing
    from immo_ne_collector.services.persistence import persist_collection_batch

    raw = RawListing(
        source="anibis_cached", source_listing_id=listing_id,
        url=f"https://www.anibis.ch/fr/vi/{listing_id}", title="Appartement 4,5 pièces",
        price_raw=price, city_raw="Neuchâtel", postal_code_raw="2000", fetched_at=NOW,
        raw_data={"search_page_values": {"price_chf": price}},
    )  # fmt: skip
    batch = CollectionBatch(
        source="anibis_cached", collected_count=1, listings=[normalize_raw_listing(raw)]
    )
    await persist_collection_batch(batch)
    async with AsyncSessionLocal() as session:
        return (
            await session.execute(
                select(Property.id).where(Property.source_urls.contains([raw.url]))
            )
        ).scalar_one()


def _fetch(tmp_path, calls, *, status=None):
    async def fetch(*, url, cache_dir, source, safety, rate_limiter):
        calls.append(url)
        if status:
            raise ScraperHTTPError(source=source, status_code=status, url=url)
        path = tmp_path / f"d{len(calls)}.html"
        path.write_text(DETAIL_HTML, encoding="utf-8")
        return SimpleNamespace(file_path=path, status_code=200)

    return fetch


@pytest.mark.db
async def test_rafraichir_relit_la_fiche_et_trace_le_changement_de_prix(tmp_path):
    from immo_ne_collector.db import AsyncSessionLocal
    from immo_ne_collector.services.property_refresh import refresh_properties

    pid = await _persist_anibis("1001")
    other = await _add(title="Sans annonce Anibis")
    calls: list[str] = []
    async with AsyncSessionLocal() as session:
        await session.execute(
            Property.__table__.update().where(Property.id == pid).values(notes="Ma note")
        )
        await session.commit()
        report = await refresh_properties(
            session,
            [pid, other],
            delay_seconds=0,
            cache_dir=tmp_path,
            fetch=_fetch(tmp_path, calls),
        )
    assert calls == ["https://www.anibis.ch/fr/vi/1001"]
    assert (report.refreshed, report.changed, report.unsupported, report.failed) == (1, 1, 1, 0)

    async with AsyncSessionLocal() as session:
        prop = await session.get(Property, pid)
        assert prop.price_chf == Decimal("890000") and prop.rooms == Decimal("4.5")
        assert prop.notes == "Ma note"  # rien d'autre n'est écrasé
        history = (
            (
                await session.execute(
                    select(PropertyHistory.field).where(PropertyHistory.property_id == pid)
                )
            )
            .scalars()
            .all()
        )
        assert "price" in history
        listing = (await session.execute(select(Property).where(Property.id == pid))).scalar_one()
        assert listing.raw_data["search_page_values"] == {"price_chf": "1052727"}


@pytest.mark.db
async def test_rafraichir_s_arrete_si_le_site_bloque_et_ne_touche_a_rien(tmp_path):
    from immo_ne_collector.db import AsyncSessionLocal
    from immo_ne_collector.services.property_refresh import refresh_properties

    first, second = await _persist_anibis("2001"), await _persist_anibis("2002")
    calls: list[str] = []
    async with AsyncSessionLocal() as session:
        report = await refresh_properties(
            session, [first, second], delay_seconds=0, cache_dir=tmp_path,
            fetch=_fetch(tmp_path, calls, status=429),
        )  # fmt: skip
        prices = (await session.execute(select(Property.price_chf))).scalars().all()
    assert len(calls) == 1  # arrêt au premier blocage
    assert report.stopped_reason == "HTTP_429" and report.failed == 2 and report.refreshed == 0
    assert set(prices) == {Decimal("1052727")}


@pytest.mark.db
async def test_rafraichir_est_plafonne(tmp_path):
    from immo_ne_collector.db import AsyncSessionLocal
    from immo_ne_collector.services.property_refresh import refresh_properties

    ids = [uuid.uuid4() for _ in range(5)]
    async with AsyncSessionLocal() as session:
        report = await refresh_properties(session, ids, max_properties=3, fetch=None)
    assert report.requested == 5 and report.over_cap == 2


@pytest.mark.db
async def test_route_rafraichir_resume_le_resultat():
    pid = await _add(title="Bien Apify")  # aucune annonce Anibis : aucune requête réseau
    async with _client() as http:
        resp = await http.post("/properties/bulk", data={"action": "refresh", "ids": [str(pid)]})
        assert (
            "done=refresh" in resp.headers["location"]
            and "unsupported=1" in resp.headers["location"]
        )
        page = (await http.get(resp.headers["location"])).text
    assert "seules les annonces Anibis peuvent être relues" in page


# --- Agence et tris ---------------------------------------------------------------------


@pytest.mark.db
async def test_filtre_par_agence_et_liste_des_agences():
    from immo_ne_collector.db import AsyncSessionLocal
    from immo_ne_collector.services.property_queries import (
        PropertyFilters,
        list_agencies,
        search_properties,
    )

    a = await _add(title="A", raw_data={"agency_name": "Immo  Lac SA"})
    b = await _add(title="B", raw_data={"advertiser": {"name": "Régie du Jura"}})
    await _add(title="C", raw_data={})
    async with AsyncSessionLocal() as session:
        assert await list_agencies(session) == ["Immo Lac SA", "Régie du Jura"]
        rows, total = await search_properties(session, PropertyFilters(agency="immo lac sa"))
        assert total == 1 and rows[0].id == a
        rows, _ = await search_properties(session, PropertyFilters(agency="Régie du Jura"))
        assert [r.id for r in rows] == [b]
    async with _client() as http:
        page = (await http.get("/properties?agency=R%C3%A9gie+du+Jura")).text
    assert '<option value="Régie du Jura" selected' in page and "1 bien<" in page


@pytest.mark.db
@pytest.mark.parametrize(
    ("sort", "expected"),
    [
        ("area_asc", ["S", "M", "L", "?"]),
        ("area_desc", ["L", "M", "S", "?"]),
        ("newest", ["S", "?", "M", "L"]),
        ("oldest", ["L", "M", "?", "S"]),
        ("price_asc", ["M", "L", "S", "?"]),
    ],
)
async def test_tris_surface_date_prix(sort, expected):
    from immo_ne_collector.db import AsyncSessionLocal
    from immo_ne_collector.services.property_queries import PropertyFilters, search_properties

    await _add(title="S", living_area_m2=50, price_chf=900_000, first_seen_at=NOW)
    await _add(
        title="M", living_area_m2=90, price_chf=300_000, first_seen_at=NOW - timedelta(days=5)
    )
    await _add(
        title="L", living_area_m2=200, price_chf=600_000, first_seen_at=NOW - timedelta(days=9)
    )
    await _add(title="?", first_seen_at=NOW - timedelta(days=1))
    async with AsyncSessionLocal() as session:
        rows, _ = await search_properties(session, PropertyFilters(sort=sort))
    assert [r.title for r in rows] == expected


async def test_tri_inconnu_refuse():
    async with _client() as http:
        assert (await http.get("/properties?sort=hack")).status_code == 422


# --- Badge « Nouveau » (moins de 24 h) ----------------------------------------------------


@pytest.mark.db
async def test_badge_nouveau_seulement_pour_les_biens_de_moins_de_24h():
    await _add(title="Tout frais", first_seen_at=NOW - timedelta(hours=2))
    await _add(title="Ancien", first_seen_at=NOW - timedelta(hours=30))
    async with _client() as http:
        page = (await http.get("/properties?sort=newest")).text
    cards = page.split('<div class="card-cell ')[1:]
    fresh = next(c for c in cards if "Tout frais" in c)
    old = next(c for c in cards if "Ancien" in c)
    assert fresh.count('class="badge-recent ') == 1 and "badge-recent" not in old


def test_badge_nouveau_n_est_pas_vert():
    # Vert (success) réservé à « Traité » ; « Nouveau » utilise l'accent bleu.
    components = (ROOT / "src/immo_ne_collector/web/templates/_components.html").read_text(
        encoding="utf-8"
    )
    assert 'badge(recent_label, "accent"' in components
    assert '"new": "accent"' in components
    assert 'badge(processed_label, "success"' in components
    for block in (CSS.split(".dark {")[0], CSS.split(".dark {")[1]):
        r, g, b = map(int, re.search(r"--accent: (\d+) (\d+) (\d+);", block).groups())
        assert b > r and b > g  # bleu


# --- Export CSV -------------------------------------------------------------------------


@pytest.mark.db
async def test_export_csv_respecte_les_filtres_et_s_ouvre_dans_excel():
    await _add(title="Chalet « Été »", city="Bevaix", price_chf=700_000, is_processed=False)
    await _add(title="Traité", city="Bevaix", price_chf=500_000, is_processed=True)
    await _add(title="Ailleurs", city="Sion", price_chf=400_000)
    async with _client() as http:
        resp = await http.get("/properties/export.csv?city=Bevaix&unprocessed=1&sort=price_asc")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert "attachment" in resp.headers["content-disposition"]
    text = resp.content.decode("utf-8")
    assert text.startswith("﻿")
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿")), delimiter=";"))
    assert [r["title"] for r in rows] == ["Chalet « Été »"]
    assert list(rows[0]) == EXPORT_HEADERS


@pytest.mark.db
async def test_bouton_export_reprend_les_filtres():
    await _add(title="X")
    async with _client() as http:
        page = (await http.get("/properties?city=Bevaix&sort=area_desc")).text
    assert 'href="/properties/export.csv?' in page
    href = page.split('href="/properties/export.csv?')[1].split('"')[0]
    assert "city=Bevaix" in href and "sort=area_desc" in href


@pytest.mark.db
async def test_export_csv_par_canton():
    await _add(title="Neuchâtel", city="Bevaix", raw_data={"detected_canton": "NE"})
    await _add(title="Vaud", city="Yverdon", raw_data={"detected_canton": "VD"})
    async with _client() as http:
        page = (await http.get("/properties?canton=NE")).text
        resp = await http.get("/properties/export.csv?canton=ne")
        all_rows = await http.get("/properties/export.csv")
    assert "Exporter en CSV (NE)" in page
    href = page.split('href="/properties/export.csv?')[1].split('"')[0]
    assert "canton=NE" in href
    rows = list(
        csv.DictReader(io.StringIO(resp.content.decode("utf-8").lstrip("\ufeff")), delimiter=";")
    )
    assert [r["title"] for r in rows] == ["Neuchâtel"]
    assert 'filename="proprietes_NE_' in resp.headers["content-disposition"]
    assert 'filename="proprietes_2' in all_rows.headers["content-disposition"]


# --- Faux brouillons ---------------------------------------------------------------------


def _seed_module():
    spec = importlib.util.spec_from_file_location("seed_mock", ROOT / "scripts/seed_mock_drafts.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.db
async def test_trois_faux_brouillons_un_par_statut_rejouables():
    from immo_ne_collector.db import AsyncSessionLocal

    seed = _seed_module()
    for _ in range(3):
        await _add(price_chf=800_000)
    async with AsyncSessionLocal() as session:
        await seed.seed(session)
        await seed.seed(session)  # relancer remplace, ne duplique pas
        drafts = (await session.execute(select(EmailDraft))).scalars().all()
        assert sorted(d.status for d in drafts) == ["draft", "sent", "validated"]
        sent = next(d for d in drafts if d.status == "sent")
        assert sent.sent_at is not None and sent.sent_to.endswith(".example")
        assert all(d.generated_text.startswith("Objet : ") for d in drafts)
    async with _client() as http:
        page = (await http.get("/prospection")).text
    assert page.count('class="draft') >= 3 or page.count("Objet") >= 3
    async with AsyncSessionLocal() as session:
        assert (await session.execute(select(func.count(EmailDraft.id)))).scalar_one() == 3


def test_pastilles_de_la_carte_posees_sur_la_photo():
    components = (ROOT / "src/immo_ne_collector/web/templates/_components.html").read_text(
        encoding="utf-8"
    )
    assert re.search(r'class="chip chip-\{\{ p.status_label \}\} absolute ', components)
    assert 'class="badge-recent absolute ' in components
    assert 'class="card-select absolute ' in components
