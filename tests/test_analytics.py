from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from httpx import ASGITransport, AsyncClient

from immo_ne_collector.db import AsyncSessionLocal
from immo_ne_collector.main import app
from immo_ne_collector.models import Property
from immo_ne_collector.services.analytics import month_starts

TZ = ZoneInfo("Europe/Zurich")


def test_month_starts_traverse_le_changement_d_annee():
    got = month_starts(6, datetime(2026, 2, 15, tzinfo=TZ))
    assert [(d.year, d.month) for d in got] == [
        (2025, 9),
        (2025, 10),
        (2025, 11),
        (2025, 12),
        (2026, 1),
        (2026, 2),
    ]


def _client():
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_page_analysis_charge_chartjs_sans_base():
    async with _client() as http:
        html = (await http.get("/analysis")).text
    assert "chart.js@4" in html and 'id="ppm2-chart"' in html and "Bientôt disponible" not in html


async def test_api_analytics_canton_inconnu():
    async with _client() as http:
        assert (await http.get("/api/analytics?canton=ZZ")).status_code == 422
        assert (await http.get("/api/analytics?months=99")).status_code == 422


@pytest.mark.db
async def test_api_analytics_prix_moyen_au_m2():
    now = datetime.now(TZ)

    def prop(price, area, canton):
        return Property(
            price_chf=price,
            living_area_m2=area,
            first_seen_at=now,
            last_seen_at=now,
            raw_data={"detected_canton": canton},
        )

    async with AsyncSessionLocal() as s:
        s.add_all(
            [
                prop(500_000, 100, "NE"),  # 5000
                prop(700_000, 100, "NE"),  # 7000 -> moyenne 6000
                prop(900_000, 100, "VD"),  # autre canton
                prop(400_000, None, "NE"),  # sans surface : ignoré
            ]
        )
        await s.commit()
    async with _client() as http:
        r = await http.get("/api/analytics?canton=ne&months=6")
    assert r.status_code == 200
    pts = r.json()["price_per_m2"]["points"]
    assert len(pts) == 6
    assert pts[-1]["avg_price_per_m2"] == 6000 and pts[-1]["count"] == 2
    assert all(p["avg_price_per_m2"] is None for p in pts[:-1])


@pytest.mark.db
async def test_api_analytics_cantons_et_types():
    now = datetime.now(TZ)
    old = datetime(2020, 1, 1, tzinfo=TZ)

    def prop(canton, ptype, seen=now):
        return Property(
            property_type=ptype, first_seen_at=seen, last_seen_at=now,
            raw_data={"detected_canton": canton},
        )

    async with AsyncSessionLocal() as s:
        s.add_all([
            prop("GE", "appartement"), prop("GE", "maison"), prop("ne", "terrain"),
            prop("VD", "immeuble"), prop("VD", None), prop("VS", "appartement", old),
        ])
        await s.commit()
    async with _client() as http:
        data = (await http.get("/api/analytics")).json()
    by = {i["canton"]: i["count"] for i in data["new_by_canton"]["items"]}
    assert list(by) == ["GE", "VD", "NE", "JU", "FR", "VS"]
    assert by == {"GE": 2, "VD": 2, "NE": 1, "JU": 0, "FR": 0, "VS": 0}  # VS trop ancien
    types = {i["type"]: i["count"] for i in data["types"]["items"]}
    assert types == {"Appartement": 2, "Maison": 1, "Terrain": 1, "Autre": 2}
    assert data["types"]["total"] == 6
