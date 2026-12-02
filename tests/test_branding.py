"""Nom de l'application (APP_NAME) et logo (APP_LOGO) affichés dynamiquement."""

import httpx
import pytest

from immo_ne_collector.main import app
from immo_ne_collector.web import routes


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


@pytest.mark.db
async def test_nom_et_logo_dans_la_barre_et_les_titres(monkeypatch, tmp_path):
    globals_ = routes.templates.env.globals
    monkeypatch.setitem(globals_, "app_name", "EstatePulse")
    monkeypatch.setitem(globals_, "app_logo_url", None)
    monkeypatch.setitem(globals_, "theme_logos", None)
    monkeypatch.setitem(globals_, "theme_brand", None)
    monkeypatch.setitem(globals_, "theme_favicons", [])
    async with _client() as http:
        page = (await http.get("/properties")).text
        assert "<title>Propriétés – EstatePulse</title>" in page
        assert '<span class="app-name">EstatePulse</span>' in page
        assert "app-logo" not in page and "Immo Collector" not in page
        assert "<title>Mandats – EstatePulse</title>" in (await http.get("/mandates")).text

        monkeypatch.setitem(globals_, "app_logo_url", "/static/brand/logo.svg?v=1")
        page = (await http.get("/account")).text
    assert '<img src="/static/brand/logo.svg?v=1" alt="" class="app-logo' in page
    assert '<link rel="icon" href="/static/brand/logo.svg?v=1">' in page


def test_logo_seulement_depuis_le_dossier_brand(monkeypatch, tmp_path):
    monkeypatch.setattr(routes, "BRAND_DIR", tmp_path / "brand")
    monkeypatch.setattr(routes, "STATIC_DIR", tmp_path)
    (tmp_path / "brand").mkdir()
    (tmp_path / "brand" / "logo.png").write_bytes(b"png")
    assert routes.app_logo_url("logo.png").startswith("/static/brand/logo.png?v=")
    assert routes.app_logo_url("../../etc/logo.png").startswith("/static/brand/logo.png")
    assert routes.app_logo_url("absent.svg") is None
    assert routes.app_logo_url(None) is None and routes.app_logo_url("") is None


@pytest.mark.db
async def test_logo_et_favicon_selon_le_theme(monkeypatch):
    globals_ = routes.templates.env.globals
    monkeypatch.setitem(globals_, "app_name", "Immopulse")
    monkeypatch.setitem(globals_, "theme_brand", None)  # sinon les PNG de brand/ priment
    monkeypatch.setitem(
        globals_, "theme_logos", {"light": "/static/brand/L.svg", "dark": "/static/brand/D.svg"}
    )
    monkeypatch.setitem(
        globals_,
        "theme_favicons",
        [{"rel": "icon", "light": "/l.ico", "dark": "/d.ico", "attrs": {"sizes": "any"}}],
    )
    async with _client() as http:
        page = (await http.get("/properties")).text
    assert '<img src="/static/brand/L.svg" alt="Immopulse" class="app-logo app-logo-light' in page
    assert "dark:hidden" in page.split("app-logo-light")[1].split(">")[0]
    assert '<img src="/static/brand/D.svg" alt="Immopulse" class="app-logo app-logo-dark' in page
    assert "hidden h-7 w-auto dark:block" in page.split("app-logo-dark")[1].split(">")[0]
    assert '<span class="app-name">' not in page  # le logo contient déjà le nom
    assert (
        '<link rel="icon" href="/d.ico" data-icon-light="/l.ico" data-icon-dark="/d.ico" '
        'sizes="any">' in page
    )
    assert page.count("window.syncThemeIcons()") == 2  # au chargement et à chaque bascule


def test_fichiers_de_marque_par_theme(monkeypatch, tmp_path):
    brand = tmp_path / "brand"
    monkeypatch.setattr(routes, "BRAND_DIR", brand)
    monkeypatch.setattr(routes, "STATIC_DIR", tmp_path)
    (brand / "favicon" / "light").mkdir(parents=True)
    assert routes.theme_logos() is None and routes.theme_favicons() == []

    (brand / "logo-dark.svg").write_text("<svg/>")
    logos = routes.theme_logos()  # un seul logo : utilisé pour les deux thèmes
    assert logos["light"] == logos["dark"] and "brand/logo-dark.svg" in logos["dark"]
    (brand / "logo-light.svg").write_text("<svg/>")
    assert "logo-light.svg" in routes.theme_logos()["light"]

    (brand / "favicon" / "light" / "favicon.ico").write_bytes(b"i")
    (brand / "favicon" / "light" / "site.webmanifest").write_text("{}")
    links = routes.theme_favicons()
    assert [link["rel"] for link in links] == ["icon", "manifest"]
    assert links[0]["light"] == links[0]["dark"]  # pas de version sombre : la claire sert
    (brand / "favicon" / "dark").mkdir()
    (brand / "favicon" / "dark" / "favicon.ico").write_bytes(b"d")
    icon = routes.theme_favicons()[0]
    assert "favicon/light/favicon.ico" in icon["light"]
    assert "favicon/dark/favicon.ico" in icon["dark"]


def test_logos_livres_ont_un_viewbox():
    """Sans viewBox, un SVG ne se réduit pas à la hauteur de la barre de navigation."""
    for theme in ("light", "dark"):
        head = (routes.BRAND_DIR / f"logo-{theme}.svg").read_text()[:400]
        assert 'viewBox="' in head


async def test_monogramme_et_logo_texte_dans_la_barre(monkeypatch):
    brand = {
        "monogram": {"light": "/static/brand/m-l.png", "dark": "/static/brand/m-d.png"},
        "wordmark": {"light": "/static/brand/t-l.png", "dark": "/static/brand/t-d.png"},
    }
    monkeypatch.setitem(routes.templates.env.globals, "app_name", "Immopulse")
    monkeypatch.setitem(routes.templates.env.globals, "theme_brand", brand)
    async with _client() as http:
        page = (await http.get("/analysis")).text
    link = page.split('<a href="/" class="brand-link')[1].split("</a>")[0]  # un seul lien : accueil
    order = [link.index(n) for n in ("m-l.png", "m-d.png", "t-l.png", "t-d.png")]
    assert order == sorted(order)
    assert link.count("brand-light") == 2 and link.count("brand-dark") == 2
    assert 'alt="Immopulse"' in link and "app-logo" not in link


def test_theme_brand_exige_les_quatre_png(monkeypatch, tmp_path):
    (tmp_path / "brand").mkdir()
    monkeypatch.setattr(routes, "BRAND_DIR", tmp_path / "brand")
    monkeypatch.setattr(routes, "STATIC_DIR", tmp_path)
    assert routes.theme_brand() is None
    for stem in ("monogram", "logo"):
        for t in ("light", "dark"):
            (tmp_path / "brand" / f"{stem}-{t}.png").write_bytes(b"png")
    got = routes.theme_brand()
    assert got["monogram"]["dark"].startswith("/static/brand/monogram-dark.png")
    assert got["wordmark"]["light"].startswith("/static/brand/logo-light.png")
