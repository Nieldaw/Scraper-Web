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


# --- Thème (variables RGB, clair sur :root, sombre sur .dark) ---------------------------


def _block(selector: str) -> str:
    match = re.search(r"^" + re.escape(selector) + r"\s*\{(.*?)\n\}", CSS, re.S | re.M)
    assert match, selector
    return match.group(1)


def test_les_deux_themes_definissent_les_memes_variables_en_canaux_rgb():
    light, dark = _block(":root"), _block(".dark")
    names = lambda block: set(re.findall(r"(--[\w-]+)\s*:", block))  # noqa: E731
    assert names(light) == names(dark)
    for token in (
        "--bg",
        "--surface",
        "--surface-2",
        "--border",
        "--text",
        "--text-muted",
        "--accent",
        "--accent-hover",
        "--accent-fg",
        "--success",
        "--warning",
        "--danger",
    ):
        assert re.search(re.escape(token) + r":\s*\d+ \d+ \d+;", light), token  # « 61 90 168 »
    assert "color-scheme: light" in light and "color-scheme: dark" in dark
    assert "!important" not in re.sub(r"/\*.*?\*/", "", CSS, flags=re.S)


TEMPLATES = {p.name: p.read_text(encoding="utf-8") for p in (WEB / "templates").glob("*.html")}
ALL_TEMPLATES = "\n".join(TEMPLATES.values())


def test_templates_n_utilisent_que_les_jetons_du_theme():
    palette = (
        "slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|"
        "blue|indigo|violet|purple|fuchsia|pink|rose|white|black"
    )
    raw_colors = rf"\b(?:bg|text|border|ring|fill|stroke)-(?:{palette})\b"
    assert not re.findall(raw_colors, ALL_TEMPLATES)
    assert not re.findall(r"#[0-9a-fA-F]{3,6}\b", ALL_TEMPLATES)  # aucune couleur hexadécimale
    assert not re.findall(
        r"[\w:-]+-\[[^\]]+\]", ALL_TEMPLATES
    )  # aucune valeur arbitraire (p-[13px])
    assert "transition-all" not in ALL_TEMPLATES
    assert not re.findall(
        r"\bfont-(?:bold|extrabold|black)\b", ALL_TEMPLATES
    )  # 400/500/600 seulement
    assert "style=" not in ALL_TEMPLATES  # pas de CSS inline


async def test_base_theme_polices_tailwind_tippy():
    async with _client() as http:
        html = (await http.get("/analysis")).text  # page sans base de données
    head = html.split("</head>")[0]
    # thème appliqué avant l'affichage, sombre par défaut
    assert 'localStorage.getItem("theme")' in head
    assert head.index('localStorage.getItem("theme")') < head.index("cdn.tailwindcss.com")
    assert '<html lang="fr" class="dark">' in html
    assert "cdn.tailwindcss.com/3.4.17?plugins=forms" in head and 'darkMode: "class"' in head
    assert "family=Inter:wght@400;500;600" in head
    assert "@popperjs/core@2.11.8" in html and "tippy.js@6.3.7/dist/tippy-bundle.umd.min.js" in html
    assert "shift-away-subtle.css" in head
    assert "function initTooltips(root)" in html and "htmx.onLoad(initTooltips)" in html
    assert "data-theme-toggle" in html and 'localStorage.setItem("theme"' in html
    # fichiers statiques versionnés : un ancien CSS/JS en cache ne masque plus une correction
    assert re.search(r"/static/style\.css\?v=\d+", head) and re.search(
        r"/static/ui\.js\?v=\d+", head
    )


async def test_onglets_vides_masques_dans_la_navigation():
    async with _client() as http:
        html = (await http.get("/analysis")).text
    for href in ('href="/analysis"', 'href="/chat"'):
        assert href not in html, href
    # Le compte n'est plus un onglet : il est dans le menu du profil (avatar en haut à droite).
    nav = html.split('aria-label="Navigation principale"')[1].split("</nav>")[0]
    assert 'href="/account"' not in nav
    profile = html.split('class="profile-menu')[1].split("</details>")[0]
    assert 'href="/account"' in profile and "Collecteur" in profile
    for href in ('href="/properties"', 'href="/settings"', 'href="/prospection"'):
        assert href in html, href


async def test_ui_js_est_servi():
    async with _client() as http:
        resp = await http.get("/static/ui.js")
    assert resp.status_code == 200
    assert "data-toast" in resp.text and "data-fallback" in resp.text


# --- Infobulles ---------------------------------------------------------------------------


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


def test_infobulles_tippy_partout_et_boutons_icone_etiquetes():
    assert "data-tip=" not in ALL_TEMPLATES  # ancien attribut remplacé par data-tippy-content
    assert "data-tippy-content" in TEMPLATES["_components.html"]
    for tag in re.findall(r"<button[^>]*data-theme-toggle[^>]*>", TEMPLATES["base.html"]):
        assert "aria-label=" in tag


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
