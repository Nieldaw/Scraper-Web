"""UI/UX : bouton Mode clair / sombre, infobulles Tippy.js, notes sur la fiche d'un bien."""

import re
import uuid
from datetime import UTC, datetime
from html import unescape
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from immo_ne_collector.main import app
from immo_ne_collector.models import Property
from immo_ne_collector.services.property_queries import TOOLTIPS

WEB = Path(__file__).resolve().parents[1] / "src" / "immo_ne_collector" / "web"
CSS = (WEB / "static" / "style.css").read_text(encoding="utf-8")
NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


# --- Thème --------------------------------------------------------------------------------


def _block(selector: str) -> str:
    match = re.search(re.escape(selector) + r"\s*\{(.*?)\n\}", CSS, re.S)
    assert match, selector
    return match.group(1)


def test_le_theme_clair_redefinit_toutes_les_couleurs_du_theme_sombre():
    dark = set(re.findall(r"(--[\w-]+)\s*:", _block(":root")))
    light = set(re.findall(r"(--[\w-]+)\s*:", _block(':root[data-theme="light"]')))
    layout_only = {"--radius", "--sidebar-w"}
    assert dark - layout_only <= light, sorted(dark - layout_only - light)
    assert "color-scheme: light" in _block(':root[data-theme="light"]')


def test_plus_de_couleur_sombre_codee_en_dur_pour_les_textes_et_fonds_d_etat():
    for legacy in ("#d4d6d9", "#151d08", "#1d1807", "#1f0c0c", "#0f2414", "#243a1a", "#c4c7cb"):
        assert legacy not in CSS.split(':root[data-theme="light"]')[1], legacy


async def test_bouton_theme_et_scripts_dans_chaque_page():
    async with _client() as http:
        html = (await http.get("/analysis")).text  # page sans base de données
    assert "data-theme-toggle" in html and "Mode clair" in html
    assert 'localStorage.getItem("immo-theme")' in html.split("</head>")[0]  # avant l'affichage
    assert "tippy.js@6.3.7/dist/tippy-bundle.umd.min.js" in html  # version figée
    assert "@popperjs/core@2.11.8" in html
    assert html.index("popper.min.js") < html.index("tippy-bundle") < html.index("ui.js")


async def test_ui_js_est_servi():
    async with _client() as http:
        resp = await http.get("/static/ui.js")
    assert resp.status_code == 200
    assert "tippy.delegate" in resp.text and "immo-theme" in resp.text


# --- Infobulles ---------------------------------------------------------------------------

TEMPLATES = {p.name: p.read_text(encoding="utf-8") for p in (WEB / "templates").glob("*.html")}


def test_toutes_les_cles_d_infobulle_utilisees_existent():
    used = set()
    for text in TEMPLATES.values():
        used |= set(re.findall(r"TIPS\.(\w+)", text))
    used -= {"get"}
    assert used <= set(TOOLTIPS), sorted(used - set(TOOLTIPS))


@pytest.mark.parametrize(
    ("prefix", "values"),
    [
        ("run_", ("SUCCESS", "WARNING", "PARTIAL", "FAILED", "RUNNING")),
        ("src_", ("PASS", "WARNING", "FAIL")),
        ("draft_", ("draft", "validated", "sent")),
    ],
)
def test_chaque_statut_a_son_infobulle(prefix, values):
    for value in values:
        assert TOOLTIPS[prefix + value].strip()


def test_boutons_principaux_ont_une_infobulle():
    checks = {
        "property_detail.html": ("TIPS.btn_email", "TIPS.btn_processed", "TIPS.btn_mandate"),
        "prospection.html": ("TIPS.btn_send", "TIPS.btn_validate", "TIPS.btn_mark_sent"),
        "settings.html": ("TIPS.btn_launch", "TIPS.btn_upload"),
        "runs.html": ("'run_' ~ run.status", "'src_' ~ d.status"),
        "base.html": ("TIPS.theme", "TIPS.tour"),
    }
    for name, needles in checks.items():
        for needle in needles:
            assert needle in TEMPLATES[name], (name, needle)


def test_les_cartes_utilisent_data_tip_et_plus_title():
    assert "title=" not in TEMPLATES["_card.html"]
    assert TEMPLATES["_card.html"].count("data-tip=") == 4


# --- Notes --------------------------------------------------------------------------------


async def _property(**kwargs) -> uuid.UUID:
    from immo_ne_collector.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        prop = Property(title="Villa", city="Bevaix", first_seen_at=NOW, last_seen_at=NOW, **kwargs)
        session.add(prop)
        await session.commit()
        return prop.id


async def _notes(pid):
    from immo_ne_collector.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        return (
            await session.execute(
                select(Property.notes, Property.notes_updated_at).where(Property.id == pid)
            )
        ).one()


@pytest.mark.db
async def test_notes_enregistrees_affichees_puis_effacees():
    pid = await _property()
    async with _client() as http:
        page = unescape((await http.get(f"/properties/{pid}")).text)
        assert "Mes notes" in page and "Aucune note pour l'instant." in page

        resp = await http.post(
            f"/properties/{pid}/notes", data={"notes": "  Appelé l'agence.\r\nVisite samedi <b>  "}
        )
        assert resp.status_code == 303
        assert resp.headers["location"] == f"/properties/{pid}?notes=saved#notes"
        notes, updated = await _notes(pid)
        assert notes == "Appelé l'agence.\nVisite samedi <b>" and updated is not None

        raw = (await http.get(f"/properties/{pid}?notes=saved")).text
        assert "Visite samedi &lt;b&gt;" in raw  # échappé
        assert "Notes enregistrées." in unescape(raw) and "Modifiées le" in unescape(raw)

        await http.post(f"/properties/{pid}/notes", data={"notes": "   "})
        assert await _notes(pid) == (None, None)


@pytest.mark.db
async def test_notes_bien_inconnu_ou_trop_longues():
    pid = await _property()
    async with _client() as http:
        assert (
            await http.post(f"/properties/{uuid.uuid4()}/notes", data={"notes": "x"})
        ).status_code == 404
        too_long = "x" * 10_001
        assert (
            await http.post(f"/properties/{pid}/notes", data={"notes": too_long})
        ).status_code == 422
    assert await _notes(pid) == (None, None)


@pytest.mark.db
async def test_une_collecte_n_ecrase_pas_les_notes():
    from decimal import Decimal

    from immo_ne_collector.scrapers.base import RawListing
    from immo_ne_collector.services.collection import CollectionBatch
    from immo_ne_collector.services.normalization import normalize_raw_listing
    from immo_ne_collector.services.persistence import persist_collection_batch

    raw = RawListing(
        source="test", source_listing_id="1", url="https://x.test/1", title="Villa à Bevaix",
        price_raw="900000", city_raw="Bevaix", postal_code_raw="2022", fetched_at=NOW,
    )  # fmt: skip
    batch = CollectionBatch(source="test", collected_count=1, listings=[normalize_raw_listing(raw)])
    await persist_collection_batch(batch)

    from immo_ne_collector.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        pid = (await session.execute(select(Property.id))).scalar_one()
    async with _client() as http:
        await http.post(f"/properties/{pid}/notes", data={"notes": "Ma note"})

    changed = raw.model_copy(update={"price_raw": "850000"})
    batch = CollectionBatch(
        source="test", collected_count=1, listings=[normalize_raw_listing(changed)]
    )
    await persist_collection_batch(batch)
    async with AsyncSessionLocal() as session:
        prop = await session.get(Property, pid)
        assert prop.price_chf == Decimal("850000") and prop.notes == "Ma note"
