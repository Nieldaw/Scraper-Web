"""Gestionnaire de collecte unifié (natif / Apify) et page /doublons."""

import importlib.util
import sys
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from immo_ne_collector.main import app
from immo_ne_collector.models import DailyRun, Property
from immo_ne_collector.services import collection_jobs, scraping_manager
from immo_ne_collector.services.collection_jobs import CollectionBusyError, CollectionRequest
from immo_ne_collector.services.duplicates import find_duplicate_pairs_in

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime.now(UTC)


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


def _request(sources, **kwargs):
    return CollectionRequest(sources=sources, cantons=["NE", "VD"], **kwargs)


# --- Choix du moyen de collecte -------------------------------------------------------------


def test_sources_natives_et_apify_sont_separees():
    assert scraping_manager.split_sources(["homegate", "anibis", "immoscout", "lookmove"]) == (
        ["anibis", "lookmove"],
        ["homegate", "immoscout"],
    )


def test_etapes_natif_puis_une_etape_apify_par_site():
    steps = scraping_manager.build_steps(
        _request(["anibis", "homegate", "lookmove", "immoscout"], max_pages=3)
    )
    assert [s.label for s in steps] == [
        "Scrapers natifs (anibis, lookmove)",
        "Apify (homegate)",
        "Apify (immoscout)",
    ]
    native = steps[0].argv
    assert native[1:3] == ["-m", "immo_ne_collector.jobs.daily_collect"]
    assert native[native.index("--sources") + 1] == "anibis,lookmove"  # jamais homegate en direct
    for step, platform in zip(steps[1:], ("homegate", "immoscout"), strict=True):
        argv = step.argv
        assert argv[0] == sys.executable and argv[1].endswith("collect_apify_to_db.py")
        assert argv[argv.index("--platform") + 1] == platform
        assert argv[argv.index("--cantons") + 1] == "NE,VD"
        assert argv[argv.index("--max-items") + 1] == "20"  # « Annonces max » vide
        assert "--record-run" in argv


def test_rafraichissement_en_derniere_etape_si_demande():
    request = _request(["anibis", "homegate"], refresh_after=True)
    steps = scraping_manager.build_steps(request)
    assert [s.label for s in steps][-1] == "Rafraîchissement des biens existants"
    assert steps[-1].argv[0] == sys.executable and steps[-1].argv[1].endswith("daily_update.py")
    assert len(scraping_manager.build_steps(_request(["anibis"]))) == 1  # bouton : pas de relecture


@pytest.mark.db
async def test_collecte_planifiee_enchaine_collecte_rafraichissement_et_notification(
    tmp_path, monkeypatch
):
    """Étapes réelles (sous-processus factices) : collecte, puis relecture, puis notification."""
    monkeypatch.setattr(collection_jobs, "ROOT", tmp_path)
    monkeypatch.setattr(collection_jobs, "LOG_DIR", tmp_path / "logs")
    real_build = scraping_manager.build_steps

    def fake_build(request):
        steps = real_build(request)
        return [
            scraping_manager.Step(s.label, [sys.executable, "-c", f"print('{s.label} ok')"])
            for s in steps
        ]

    monkeypatch.setattr(scraping_manager, "build_steps", fake_build)
    from immo_ne_collector.services.scheduler import SCHEDULED_REQUEST

    log = await scraping_manager.launch_collection(SCHEDULED_REQUEST)
    await scraping_manager._task
    text = log.read_text(encoding="utf-8")
    assert (
        text.index(
            "Scrapers natifs (anibis, lookmove, realadvisor, immostreet, dreamo, urbanhome, "
            "aclado) ok"
        )
        < text.index("Rafraîchissement des biens existants ok")
        < text.index("Notification : no_recipient")
    )


def test_etapes_apify_seules_et_plafond_d_annonces():
    steps = scraping_manager.build_steps(_request(["immoscout"], max_listings=400))
    assert len(steps) == 1 and steps[0].label == "Apify (immoscout)"
    assert steps[0].argv[steps[0].argv.index("--max-items") + 1] == "100"
    steps = scraping_manager.build_steps(_request(["homegate"], max_listings=7))
    assert steps[0].argv[steps[0].argv.index("--max-items") + 1] == "7"


def test_apify_non_pret_refuse_seulement_ses_sources(monkeypatch):
    monkeypatch.setattr(scraping_manager, "apify_problem", lambda: "APIFY_TOKEN manquant")
    with pytest.raises(ValueError, match="Apify.*APIFY_TOKEN manquant"):
        scraping_manager.check_request(_request(["anibis", "homegate"]))
    scraping_manager.check_request(_request(["anibis", "lookmove"]))  # pas d'erreur


def test_apify_problem_detecte_jeton_et_bibliotheque(monkeypatch):
    monkeypatch.setattr(scraping_manager, "get_settings", lambda: SimpleNamespace(apify_token=None))
    assert "APIFY_TOKEN" in scraping_manager.apify_problem()
    monkeypatch.setattr(scraping_manager, "get_settings", lambda: SimpleNamespace(apify_token="t"))
    monkeypatch.setattr(scraping_manager.importlib.util, "find_spec", lambda name: None)
    assert "apify-client" in scraping_manager.apify_problem()


# --- Lancement : étapes l'une après l'autre, une seule collecte à la fois ---------------------


@pytest.mark.db
async def test_lancement_enchaine_les_etapes_dans_un_meme_journal(tmp_path, monkeypatch):
    monkeypatch.setattr(collection_jobs, "ROOT", tmp_path)
    monkeypatch.setattr(collection_jobs, "LOG_DIR", tmp_path / "logs")
    steps = [
        scraping_manager.Step(
            "Étape A", [sys.executable, "-c", "import time; time.sleep(0.5); print('A ok')"]
        ),
        scraping_manager.Step("Étape B", [sys.executable, "-c", "print('B ok')"]),
    ]
    monkeypatch.setattr(scraping_manager, "build_steps", lambda request: steps)

    log = await scraping_manager.launch_collection(_request(["anibis"]))
    assert scraping_manager.is_busy()
    with pytest.raises(CollectionBusyError):
        await scraping_manager.launch_collection(_request(["anibis"]))
    await scraping_manager._task
    assert not scraping_manager.is_busy()

    text = log.read_text(encoding="utf-8")
    assert text.index("Étape A") < text.index("A ok") < text.index("Étape B") < text.index("B ok")


@pytest.mark.db
async def test_formulaire_refuse_apify_non_pret(monkeypatch):
    monkeypatch.setattr(scraping_manager, "apify_problem", lambda: "APIFY_TOKEN manquant")
    monkeypatch.setattr(
        "immo_ne_collector.web.routes.apify_problem", lambda: "APIFY_TOKEN manquant"
    )
    async with _client() as client:
        page = (await client.get("/settings")).text
        # Apify non prêt : ses sources sont décochées par défaut et le problème est affiché.
        assert 'name="sources" value="anibis" checked' in page
        assert 'name="sources" value="homegate" checked' not in page
        assert "Apify non prêt : APIFY_TOKEN manquant" in page
        r = await client.post("/settings", data={"sources": ["homegate"], "cantons": ["NE"]})
    assert r.status_code == 422 and "Décochez ces sources" in r.text


# --- Script Apify lancé par le gestionnaire : run inscrit dans la page Collectes -------------


def _apify_script():
    spec = importlib.util.spec_from_file_location(
        "collect_apify_to_db", ROOT / "scripts" / "collect_apify_to_db.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_script_apify_plateforme_et_nom_de_source():
    script = _apify_script()
    args = script._parse_args(["--platform", "immoscout", "--cantons", "NE"])
    assert args.platform == "immoscout" and args.source == "immoscout_apify"
    assert script._parse_args([]).source == "homegate_apify"
    with pytest.raises(SystemExit):
        script._parse_args(["--platform", "zillow"])


@pytest.mark.db
async def test_script_apify_sans_jeton_inscrit_un_run_en_echec():
    from immo_ne_collector.db import AsyncSessionLocal

    script = _apify_script()
    script.get_settings = lambda: SimpleNamespace(apify_token=None, apify_actor_id="x")
    code = await script.main(["--platform", "immoscout", "--cantons", "NE,VD", "--record-run"])
    assert code == 2
    async with AsyncSessionLocal() as session:
        run = (await session.execute(select(DailyRun))).scalar_one()
    assert run.status == "FAILED" and run.finished_at is not None
    assert run.stats["sources"] == ["immoscout"] and run.stats["cantons"] == ["NE", "VD"]
    assert [d["canton"] for d in run.stats["details"]] == ["NE", "VD"]
    assert "APIFY_TOKEN" in run.stats["details"][0]["issues"][0]["message"]

    async with _client() as client:
        page = (await client.get("/runs")).text
    assert "ImmoScout24 · NE" in page and "APIFY_TOKEN manquant" in page


# --- Doublons probables -------------------------------------------------------------------


def _prop(**kwargs) -> Property:
    values = {
        "id": uuid.uuid4(),
        "title": "Appartement 4.5 pièces avec balcon",
        "city": "Neuchâtel",
        "property_type": "apartment",
        "price_chf": Decimal("850000"),
        "rooms": Decimal("4.5"),
        "living_area_m2": Decimal("110"),
        "address_full": "Rue des Parcs 12, 2000 Neuchâtel",
        "first_seen_at": NOW - timedelta(days=2),
        "raw_data": {"detected_canton": "NE"},
        **kwargs,
    }
    return Property(**values)


def test_paires_similaires_de_la_meme_localite_seulement():
    a = _prop()
    b = _prop(title="Bel appartement 4.5 pièces, balcon", price_chf=Decimal("860000"))
    other_city = _prop(city="Bevaix")
    different = _prop(
        title="Villa individuelle",
        property_type="house",
        price_chf=Decimal("1500000"),
        rooms=Decimal("7"),
        living_area_m2=Decimal("220"),
        address_full="Chemin du Lac 3",
    )
    pairs, total = find_duplicate_pairs_in([a, b, other_city, different], threshold=80)
    assert total == 1
    assert {pairs[0].first.id, pairs[0].second.id} == {a.id, b.id}
    assert pairs[0].score >= 80 and "close_price" in pairs[0].reasons


def test_seuil_et_preuves_insuffisantes():
    a = _prop()
    b = _prop(title="Appartement lumineux", price_chf=Decimal("990000"))
    pairs, _ = find_duplicate_pairs_in([a, b], threshold=95)
    assert pairs == []
    # Ville et type identiques mais presque rien d'autre de connu : pas de score.
    bare = [
        _prop(price_chf=None, rooms=None, living_area_m2=None, address_full=None),
        _prop(price_chf=None, rooms=None, living_area_m2=None, address_full=None),
    ]
    assert find_duplicate_pairs_in(bare, threshold=80) == ([], 0)


@pytest.mark.db
async def test_page_doublons_et_bouton_sur_proprietes():
    from immo_ne_collector.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        a = _prop(title="Attique de standing")
        b = _prop(title="Attique de standing", price_chf=Decimal("855000"))
        session.add_all([a, b, _prop(city="Bevaix", title="Ferme")])
        await session.commit()

    async with _client() as client:
        props = (await client.get("/properties")).text
        page = await client.get("/doublons")
        high = (await client.get("/doublons?seuil=95")).text
        odd = await client.get("/doublons?seuil=42")
    assert 'href="/doublons"' in props and "Vérifier les doublons" in props
    assert page.status_code == 200
    assert page.text.count('class="dup-pair') == 1
    assert f"/properties/{a.id}" in page.text and f"/properties/{b.id}" in page.text
    assert "% similaires" in page.text and "prix proche" in page.text
    assert "1 paire à 80 % ou plus" in page.text
    assert 'value="95" selected' in high
    assert odd.status_code == 200 and 'value="80" selected' in odd.text  # seuil hors liste


@pytest.mark.db
async def test_un_seul_lancement_enchaine_natif_puis_apify_meme_si_le_natif_echoue(
    tmp_path, monkeypatch
):
    """Un clic : natif d'abord, puis Apify (homegate, immoscout), sans second clic ni arrêt."""
    monkeypatch.setattr(collection_jobs, "ROOT", tmp_path)
    monkeypatch.setattr(collection_jobs, "LOG_DIR", tmp_path / "logs")
    monkeypatch.setattr(scraping_manager, "apify_problem", lambda: None)
    real_build = scraping_manager.build_steps

    def fake_build(request):
        out = []
        for i, step in enumerate(real_build(request)):
            code = "import sys; print('étape %s'); sys.exit(1)" if i == 0 else "print('étape %s')"
            out.append(
                scraping_manager.Step(step.label, [sys.executable, "-c", code % step.label])
            )
        return out

    monkeypatch.setattr(scraping_manager, "build_steps", fake_build)
    log = await scraping_manager.launch_collection(
        _request(["anibis", "lookmove", "homegate", "immoscout"])
    )
    await scraping_manager._task
    text = log.read_text(encoding="utf-8")
    labels = ("Scrapers natifs (anibis, lookmove)", "Apify (homegate)", "Apify (immoscout)")
    positions = [text.index(f"étape {label}") for label in labels]
    assert positions == sorted(positions)
