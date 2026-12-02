"""Rafraîchissement quotidien (scripts/daily_update.py) et dépendances Apify des images Docker."""

import importlib.util
import sys
import tomllib
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select

from immo_ne_collector.main import app
from immo_ne_collector.models import DailyRun, Property, PropertyStatus, SourceListing
from immo_ne_collector.services.property_refresh import RefreshReport

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime.now(UTC)


def _script():
    spec = importlib.util.spec_from_file_location(
        "daily_update", ROOT / "scripts" / "daily_update.py"
    )
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # requis par les dataclasses du script
    spec.loader.exec_module(module)
    return module


async def _add(n: int, *, canton="NE", source="anibis_cached", status=PropertyStatus.ACTIVE,
               age_days=1) -> list:  # fmt: skip
    from immo_ne_collector.db import AsyncSessionLocal

    ids = []
    async with AsyncSessionLocal() as session:
        for i in range(n):
            prop = Property(
                title=f"Bien {canton} {i}", city="Bevaix", status=status,
                first_seen_at=NOW - timedelta(days=30),
                last_seen_at=NOW - timedelta(days=age_days, minutes=i),
                raw_data={"detected_canton": canton},
            )  # fmt: skip
            session.add(prop)
            await session.flush()
            uid = uuid.uuid4().hex
            session.add(
                SourceListing(
                    source=source, source_listing_id=uid,
                    url=f"https://example.test/{uid}",
                    property_id=prop.id, raw_data={},
                )
            )  # fmt: skip
            ids.append(prop.id)
        await session.commit()
    return ids


def _fake_refresh(calls: list, block_on_call: int | None = None):
    async def refresh(session, ids, **kwargs):
        calls.append(list(ids))
        report = RefreshReport(requested=len(ids), refreshed=len(ids), changed=1)
        if block_on_call is not None and len(calls) == block_on_call:
            report.refreshed, report.changed, report.stopped_reason = 0, 0, "HTTP_429"
        return report

    return refresh


# --- Sélection des biens --------------------------------------------------------------------


@pytest.mark.db
async def test_selection_par_canton_moins_frais_d_abord():
    script = _script()
    ne_recent = await _add(1, canton="NE", age_days=1)
    ne_old = await _add(1, canton="NE", age_days=9)
    ge = await _add(2, canton="GE", age_days=3)
    await _add(1, canton="NE", status=PropertyStatus.INACTIVE)
    await _add(1, canton="VD", source="homegate_apify")  # pas de fiche relisible

    groups = await script.select_properties()
    assert groups == {"GE": ge[::-1], "NE": ne_old + ne_recent}  # ge[1] est le plus ancien
    assert sum(map(len, (await script.select_properties(include_inactive=True)).values())) == 5
    limited = await script.select_properties(limit=2)
    assert limited == {"NE": ne_old, "GE": [ge[1]]}  # les 2 vus le moins récemment


# --- Boucle : lots de 20, arrêt sur blocage, run dans la page Collectes -----------------------


@pytest.mark.db
async def test_relit_tout_par_lots_et_inscrit_le_run(monkeypatch):
    from immo_ne_collector.db import AsyncSessionLocal

    script = _script()
    await _add(25, canton="NE")
    await _add(3, canton="GE")
    calls: list = []
    monkeypatch.setattr(script, "refresh_properties", _fake_refresh(calls))

    result = await script.daily_update(pause_between_batches=0, log=lambda _m: None)
    assert [len(c) for c in calls] == [3, 20, 5]  # GE puis NE, au plus 20 biens par lot
    assert result.status == "SUCCESS" and result.refreshed == 28 and result.changed == 3

    async with AsyncSessionLocal() as session:
        run = (await session.execute(select(DailyRun))).scalar_one()
    assert run.status == "SUCCESS" and run.finished_at is not None
    assert run.stats["cantons"] == ["GE", "NE"] and run.stats["via"] == "daily_update"
    assert [d["detected"] for d in run.stats["details"]] == [3, 25]

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as c:
        page = (await c.get("/runs")).text
    assert "Anibis · NE" in page and "Rafraîchissement quotidien" in page


@pytest.mark.db
async def test_arret_immediat_si_anibis_bloque(monkeypatch):
    from immo_ne_collector.db import AsyncSessionLocal

    script = _script()
    await _add(45, canton="NE")
    await _add(5, canton="VD")
    calls: list = []
    monkeypatch.setattr(script, "refresh_properties", _fake_refresh(calls, block_on_call=2))

    result = await script.daily_update(pause_between_batches=0, log=lambda _m: None)
    assert len(calls) == 2  # ni le 3e lot NE ni le canton VD
    assert result.stopped_reason == "HTTP_429" and result.status == "PARTIAL"
    async with AsyncSessionLocal() as session:
        run = (await session.execute(select(DailyRun))).scalar_one()
    assert run.stats["details"][-1]["status"] == "FAIL"
    assert "HTTP 429" in run.stats["errors"][0]


@pytest.mark.db
async def test_ne_demarre_pas_pendant_une_collecte(monkeypatch):
    from immo_ne_collector.db import AsyncSessionLocal

    script = _script()
    await _add(2)
    async with AsyncSessionLocal() as session:
        session.add(DailyRun(status="RUNNING", stats={}))
        await session.commit()
    calls: list = []
    monkeypatch.setattr(script, "refresh_properties", _fake_refresh(calls))
    monkeypatch.setattr(script, "_logger", lambda path: lambda _m: None)

    assert await script.main([]) == 2
    assert calls == []


@pytest.mark.db
async def test_dry_run_ne_relit_ni_n_ecrit_rien(monkeypatch):
    from immo_ne_collector.db import AsyncSessionLocal

    script = _script()
    await _add(3)
    calls: list = []
    monkeypatch.setattr(script, "refresh_properties", _fake_refresh(calls))
    result = await script.daily_update(dry_run=True, log=lambda _m: None)
    assert calls == [] and result.cantons[0].planned == 3
    async with AsyncSessionLocal() as session:
        assert (await session.execute(select(DailyRun))).first() is None


def test_options_du_script():
    script = _script()
    args = script._parse_args(["--limit", "50", "--delay", "0.1"])
    assert args.limit == 50 and args.delay == 1.0  # jamais plus d'une requête par seconde
    with pytest.raises(SystemExit):
        script._parse_args(["--limit", "0"])


# --- Apify installé d'office dans les images Docker ------------------------------------------


def test_apify_client_dans_l_extra_et_les_images_docker():
    project = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert any(
        d.startswith("apify-client") for d in project["project"]["optional-dependencies"]["apify"]
    )
    assert "'.[dev,apify,ocr]'" in (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert "'.[apify,ocr]'" in (ROOT / "Dockerfile.app").read_text(encoding="utf-8")
    compose = (ROOT / "docker-compose.app.yml").read_text(encoding="utf-8")
    assert "APIFY_TOKEN: ${APIFY_TOKEN:-}" in compose
