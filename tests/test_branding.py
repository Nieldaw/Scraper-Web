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
