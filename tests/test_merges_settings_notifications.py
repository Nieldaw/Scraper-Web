"""Fusion de doublons annulable, préférences (app_settings), notifications et collecte planifiée."""

import uuid
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import httpx
import pytest
from sqlalchemy import func, select

from immo_ne_collector.main import app
from immo_ne_collector.models import (
    AppSettings,
    EmailDraft,
    MergeHistory,
    Property,
    PropertyHistory,
    SourceListing,
)
from immo_ne_collector.services import merges, notifications, scheduler
from immo_ne_collector.services.app_settings import clean_email, clean_time
from immo_ne_collector.services.email_sending import SmtpConfig

NOW = datetime.now(UTC)
ZURICH = ZoneInfo("Europe/Zurich")
SMTP = SmtpConfig(host="smtp.test", port=587, sender="Collecteur <moi@test.ch>")


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def _prop(session, title, *, canton="NE", source="anibis_cached", **kwargs):
    values = {
        "title": title, "city": "Bevaix", "postal_code": "2022", "property_type": "apartment",
        "price_chf": Decimal("850000"), "rooms": Decimal("4.5"), "living_area_m2": Decimal("110"),
        "address_full": "Rue du Lac 3, 2022 Bevaix", "latitude": 46.93, "longitude": 6.81,
        "sources": [source], "source_urls": [f"https://x.test/{uuid.uuid4().hex}"],
        "first_seen_at": NOW - timedelta(days=5), "last_seen_at": NOW,
        "raw_data": {"detected_canton": canton}, **kwargs,
    }  # fmt: skip
    prop = Property(**values)
    session.add(prop)
    await session.flush()
    session.add(
        SourceListing(
            source=source, source_listing_id=uuid.uuid4().hex, url=values["source_urls"][0],
            property_id=prop.id, raw_data={},
        )
    )  # fmt: skip
    return prop


# --- Fusion et annulation ---------------------------------------------------------------------


@pytest.mark.db
async def test_fusion_puis_annulation_rend_les_deux_biens_a_l_identique():
    from immo_ne_collector.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        kept = await _prop(session, "Attique", notes="Appeler lundi")
        gone = await _prop(
            session, "Bel attique", source="homegate_apify", notes="Visite samedi",
            is_processed=True, first_seen_at=NOW - timedelta(days=20),
        )  # fmt: skip
        session.add(
            PropertyHistory(property_id=gone.id, field="price", old_value="1", new_value="2")
        )
        session.add(EmailDraft(property_id=gone.id, generated_text="Bonjour"))
        await session.commit()
        kept_id, gone_id = kept.id, gone.id
    async with AsyncSessionLocal() as session:
        before = merges._snapshot(await session.get(Property, gone_id))  # valeurs relues en base

    async with AsyncSessionLocal() as session:
        result = await merges.merge_properties(session, kept_id, gone_id, score=92)
    assert (result.listings, result.history, result.drafts) == (1, 1, 1)

    async with AsyncSessionLocal() as session:
        assert await session.get(Property, gone_id) is None
        kept = await session.get(Property, kept_id)
        assert kept.sources == ["anibis_cached", "homegate_apify"] and len(kept.source_urls) == 2
        assert kept.is_processed and kept.first_seen_at < NOW - timedelta(days=19)
        assert kept.notes.startswith("Appeler lundi") and "Visite samedi" in kept.notes
        for model in (SourceListing, PropertyHistory, EmailDraft):
            owners = (await session.execute(select(model.property_id))).scalars().all()
            assert set(owners) == {kept_id}, model
        entry = await merges.last_merge(session)
        assert entry.score == 92 and entry.merged_title == "Bel attique"
        # Notes écrites après la fusion : gardées par l'annulation.
        kept.notes += "\nRappeler l'agence"
        await session.commit()

    async with AsyncSessionLocal() as session:
        await merges.undo_last_merge(session)

    async with AsyncSessionLocal() as session:
        back = await session.get(Property, gone_id)
        assert merges._snapshot(back) == before  # même id, mêmes valeurs (prix, coordonnées…)
        kept = await session.get(Property, kept_id)
        assert kept.sources == ["anibis_cached"] and len(kept.source_urls) == 1
        assert not kept.is_processed
        assert kept.notes == "Appeler lundi\nRappeler l'agence"
        listing_owner = select(SourceListing.property_id).where(
            SourceListing.source == "homegate_apify"
        )
        assert (await session.execute(listing_owner)).scalar_one() == gone_id
        assert (await session.execute(select(PropertyHistory.property_id))).scalar_one() == gone_id
        assert (await session.execute(select(EmailDraft.property_id))).scalar_one() == gone_id
        assert await merges.last_merge(session) is None
        with pytest.raises(merges.MergeError, match="Aucune fusion"):
            await merges.undo_last_merge(session)


@pytest.mark.db
async def test_fusion_refusee_si_meme_bien_ou_bien_disparu():
    from immo_ne_collector.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        prop = await _prop(session, "Villa")
        await session.commit()
        with pytest.raises(merges.MergeError, match="lui-même"):
            await merges.merge_properties(session, prop.id, prop.id)
        with pytest.raises(merges.MergeError, match="n'existe plus"):
            await merges.merge_properties(session, prop.id, uuid.uuid4())


@pytest.mark.db
async def test_page_doublons_fusionner_puis_annuler():
    from immo_ne_collector.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        a = await _prop(session, "Attique de standing")
        b = await _prop(session, "Attique de standing", price_chf=Decimal("855000"))
        await session.commit()
        a_id, b_id = a.id, b.id

    async with _client() as http:
        page = (await http.get("/doublons")).text
        assert page.count('class="dup-merge"') == 2 and "Garder celui-ci et fusionner" in page
        assert 'class="last-merge' not in page
        r = await http.post(
            "/doublons/fusionner", data={"keep": str(a_id), "merge": str(b_id), "score": "95"}
        )
        assert r.status_code == 303 and "done=merged" in r.headers["location"]
        page = (await http.get(r.headers["location"])).text
        assert 'class="dup-pair' not in page and 'class="last-merge' in page
        assert f"/properties/{a_id}" in page and "Biens fusionnés" in page

        r = await http.post("/doublons/annuler", data={"seuil": "80"})
        assert "done=undone" in r.headers["location"]
        page = (await http.get(r.headers["location"])).text
        assert page.count('class="dup-pair') == 1 and "Fusion annulée" in page
        assert 'class="last-merge' not in page

        r = await http.post("/doublons/annuler", data={"seuil": "80"})
        page = (await http.get(r.headers["location"])).text
        assert "Aucune fusion à annuler" in page
    async with AsyncSessionLocal() as session:
        total = select(func.count(MergeHistory.id))
        assert (await session.execute(total)).scalar_one() == 1


# --- Préférences ------------------------------------------------------------------------------


def test_validation_des_preferences():
    assert clean_time("7:30") == "07:30" and clean_time(" ") is None
    for bad in ("24:00", "7h30", "12:60"):
        with pytest.raises(ValueError, match="HH:MM"):
            clean_time(bad)
    assert clean_email(" moi@test.ch ") == "moi@test.ch" and clean_email("") is None
    with pytest.raises(ValueError, match="invalide"):
        clean_email("pas-une-adresse")


@pytest.mark.db
async def test_page_compte_enregistre_les_preferences():
    from immo_ne_collector.db import AsyncSessionLocal

    async with _client() as http:
        page = (await http.get("/account")).text
        assert 'name="collect_time"' in page and 'name="notification_email"' in page
        r = await http.post(
            "/account/preferences",
            data={"collect_time": "06:45", "notification_email": "frere@test.ch"},
        )
        assert r.headers["location"] == "/account?done=saved"
        page = (await http.get(r.headers["location"])).text
        assert 'value="06:45"' in page and 'value="frere@test.ch"' in page
        assert "Préférences enregistrées" in page

        r = await http.post("/account/preferences", data={"collect_time": "25:00"})
        page = (await http.get(r.headers["location"])).text
        assert "format HH:MM" in page
    async with AsyncSessionLocal() as session:
        row = await session.get(AppSettings, 1)
        assert (row.collect_time, row.notification_email) == ("06:45", "frere@test.ch")


# --- Notifications (smtplib), canton dans le sujet --------------------------------------------


def test_sujet_avec_les_cantons():
    assert (
        notifications.build_subject(["NE", "VD"], 5) == "Immo Collector – NE, VD : 5 nouveaux biens"
    )
    assert notifications.build_subject(["GE"], 1) == "Immo Collector – GE : 1 nouveau bien"


@pytest.mark.db
async def test_notification_apres_collecte(monkeypatch):
    from immo_ne_collector.db import AsyncSessionLocal

    sent = []
    since = NOW - timedelta(minutes=5)
    async with AsyncSessionLocal() as session:
        result = await notifications.notify_after_collection(session, since, config=SMTP)
        assert result.reason == "no_recipient"  # rien n'est configuré : aucun envoi
        await session.merge(AppSettings(id=1, notification_email="frere@test.ch"))
        await _prop(session, "Ancien", first_seen_at=NOW - timedelta(days=3))
        await session.commit()
        result = await notifications.notify_after_collection(
            session, since, config=SMTP, send=lambda c, m: sent.append(m)
        )
        assert result.reason == "nothing_new" and sent == []

        await _prop(session, "Villa neuve", canton="VD", first_seen_at=NOW)
        await _prop(session, "Studio", canton="NE", first_seen_at=NOW)
        await _prop(session, "Loft", canton="NE", first_seen_at=NOW)
        await session.commit()
        result = await notifications.notify_after_collection(
            session, since, config=SMTP, send=lambda c, m: sent.append(m)
        )
    assert result.sent and len(sent) == 1
    message = sent[0]
    assert message["To"] == "frere@test.ch"
    assert message["Subject"] == "Immo Collector – NE, VD : 3 nouveaux biens"
    body = message.get_content()
    assert "- NE : 2" in body and "- VD : 1" in body and "[VD] Villa neuve" in body
    assert "Ancien" not in body


@pytest.mark.db
async def test_email_de_test_depuis_mon_compte(monkeypatch):
    from immo_ne_collector.db import AsyncSessionLocal
    from immo_ne_collector.services import email_sending

    sent = []
    monkeypatch.setattr(email_sending, "smtp_config_from_settings", lambda *a: SMTP)
    monkeypatch.setattr(email_sending, "send_message_smtp", lambda c, m: sent.append(m))
    async with _client() as http:
        r = await http.post("/account/test-email")
        assert "Enregistrez d&#39;abord une adresse" in (await http.get(r.headers["location"])).text
        async with AsyncSessionLocal() as session:
            await session.merge(AppSettings(id=1, notification_email="frere@test.ch"))
            await session.commit()
        r = await http.post("/account/test-email")
        page = (await http.get(r.headers["location"])).text
    assert "E-mail de test envoyé à frere@test.ch" in page
    assert sent[0]["Subject"] == "Immo Collector – e-mail de test"


# --- Collecte planifiée -----------------------------------------------------------------------


def test_collecte_due_une_fois_par_jour_apres_l_heure():
    at = datetime(2026, 12, 1, 7, 29, tzinfo=ZURICH)
    assert not scheduler.is_due(None, None, at)
    assert not scheduler.is_due("07:30", None, at)
    assert scheduler.is_due("07:30", None, at + timedelta(minutes=1))
    assert scheduler.is_due("07:30", date(2026, 11, 30), at + timedelta(hours=5))  # rattrapage
    assert not scheduler.is_due("07:30", date(2026, 12, 1), at + timedelta(hours=1))
    # Heure de Zurich, même si l'horloge du serveur est en UTC.
    assert scheduler.is_due("07:30", None, datetime(2026, 12, 1, 6, 31, tzinfo=UTC))


@pytest.mark.db
async def test_planificateur_lance_la_collecte_une_seule_fois(monkeypatch):
    from immo_ne_collector.db import AsyncSessionLocal

    launched = []

    async def fake_launch(request):
        launched.append(request)

    monkeypatch.setattr(scheduler.scraping_manager, "launch_collection", fake_launch)
    at = datetime(2026, 12, 1, 8, 0, tzinfo=ZURICH)
    assert not await scheduler.run_if_due(at)  # pas d'heure enregistrée
    async with AsyncSessionLocal() as session:
        await session.merge(AppSettings(id=1, collect_time="07:30"))
        await session.commit()
    assert await scheduler.run_if_due(at)
    assert not await scheduler.run_if_due(at + timedelta(hours=2))
    assert len(launched) == 1
    request = launched[0]
    assert request.sources == [
        "anibis", "lookmove", "realadvisor", "immostreet", "dreamo", "urbanhome", "aclado",
    ]  # jamais Apify (payant) en automatique
    assert request.cantons == ["GE", "VD", "NE", "JU", "FR", "VS"] and request.max_pages == 3
    assert request.refresh_after  # puis rafraîchissement de tous les biens (daily_update.py)
    async with AsyncSessionLocal() as session:
        assert (await session.get(AppSettings, 1)).last_scheduled_run_on == date(2026, 12, 1)
