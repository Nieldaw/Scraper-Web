"""V2 : alerte Telegram pour les mandats, e-mail « [ERREUR] Immo Collector » après une collecte."""

import json
import sys
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import func, select

from immo_ne_collector.main import app
from immo_ne_collector.models import DailyRun, MandateAlert, Property, SearchMandate
from immo_ne_collector.services import (
    collection_jobs,
    email_sending,
    mandate_alerts,
    notifications,
    scraping_manager,
    telegram,
)
from immo_ne_collector.services.email_sending import SmtpConfig
from immo_ne_collector.services.telegram import TelegramConfig, TelegramError, send_telegram

NOW = datetime.now(UTC)
SMTP = SmtpConfig(host="smtp.test", port=587, sender="Collecteur <moi@test.ch>")
TG = TelegramConfig(token="123:SECRET", chat_id="42")


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


# --- Module Telegram --------------------------------------------------------------------------


def _tg_client(handler):
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


async def test_telegram_envoie_sendmessage():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"ok": True, "result": {}})

    async with _tg_client(handler) as client:
        await send_telegram("Bonjour", config=TG, client=client)
    assert str(calls[0].url) == "https://api.telegram.org/bot123:SECRET/sendMessage"
    payload = json.loads(calls[0].content)
    assert payload == {"chat_id": "42", "text": "Bonjour", "disable_web_page_preview": True}
    assert "SECRET" not in repr(TG)


async def test_telegram_erreurs_sans_jamais_le_jeton():
    with pytest.raises(TelegramError) as err:
        await send_telegram("x", config=None)  # conftest : TELEGRAM_* vides
    assert err.value.code == "not_configured"

    def refused(request):
        return httpx.Response(401, json={"ok": False, "description": "Unauthorized 123:SECRET"})

    async with _tg_client(refused) as client:
        with pytest.raises(TelegramError) as err:
            await send_telegram("x", config=TG, client=client)
    assert err.value.code == "api" and "Unauthorized" in str(err.value)
    assert "SECRET" not in str(err.value)

    def down(request):
        raise httpx.ConnectError("boom https://api.telegram.org/bot123:SECRET/sendMessage")

    async with _tg_client(down) as client:
        with pytest.raises(TelegramError) as err:
            await send_telegram("x", config=TG, client=client)
    assert err.value.code == "http" and "SECRET" not in str(err.value)
    assert err.value.__cause__ is None and err.value.__suppress_context__


def test_config_telegram_incomplete_desactive():
    settings = SimpleNamespace(telegram_bot_token="t", telegram_chat_id=" ")
    assert telegram.telegram_config_from_settings(settings) is None
    settings.telegram_chat_id = "42"
    assert telegram.telegram_config_from_settings(settings) == TelegramConfig("t", "42")


# --- Alertes de mandats -----------------------------------------------------------------------


def _prop(title, *, city="Neuchâtel", price="850000", seen=NOW, **kwargs) -> Property:
    values = {
        "id": uuid.uuid4(), "title": title, "city": city, "postal_code": "2000",
        "property_type": "apartment", "price_chf": Decimal(price), "rooms": Decimal("4.5"),
        "living_area_m2": Decimal("110"), "first_seen_at": seen,
        "source_urls": ["https://www.anibis.ch/fr/d/1"], "raw_data": {"detected_canton": "NE"},
        **kwargs,
    }  # fmt: skip
    return Property(**values)


def _mandate(name="Appart NE", **kwargs) -> SearchMandate:
    values = {
        "name": name, "cities": ["Neuchâtel"], "property_types": [],
        "max_price_chf": Decimal("900000"), "only_active": True, "is_active": True, **kwargs,
    }  # fmt: skip
    return SearchMandate(**values)


async def _add(*rows):
    from immo_ne_collector.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        session.add_all(rows)
        await session.commit()


@pytest.mark.db
async def test_nouveau_bien_correspondant_signale_une_seule_fois():
    from immo_ne_collector.db import AsyncSessionLocal

    since = NOW - timedelta(minutes=5)
    await _add(
        _mandate(),
        _mandate("Inactif", is_active=False),
        _mandate("Lausanne", cities=["Lausanne"]),
        _prop("Attique au lac"),
        _prop("Trop cher", price="1500000"),
        _prop("Ancien", seen=NOW - timedelta(days=3)),
    )
    sent = []

    async def fake_send(text):
        sent.append(text)

    async with AsyncSessionLocal() as session:
        assert (await mandate_alerts.alert_new_mandate_matches(session, since)).reason == (
            "not_configured"
        )
        result = await mandate_alerts.alert_new_mandate_matches(
            session, since, send=fake_send, pause=0
        )
    assert (result.reason, result.sent, result.matches) == ("sent", 1, 1)
    message = sent[0]
    assert message.startswith("🎯 Immo Collector – Mandat « Appart NE » : nouveau bien")
    assert "Attique au lac" in message and "[NE] 2000 Neuchâtel" in message
    assert "4.5 pces · 110 m² · CHF 850'000" in message
    assert "/properties/" in message and "Annonce : https://www.anibis.ch/fr/d/1" in message

    async with AsyncSessionLocal() as session:  # étape suivante : rien de nouveau à signaler
        again = await mandate_alerts.alert_new_mandate_matches(
            session, since, send=fake_send, pause=0
        )
        count = (await session.execute(select(func.count(MandateAlert.id)))).scalar_one()
    assert again.reason == "no_match" and len(sent) == 1 and count == 1


@pytest.mark.db
async def test_beaucoup_de_correspondances_un_recapitulatif():
    from immo_ne_collector.db import AsyncSessionLocal

    await _add(_mandate(), *[_prop(f"Bien {i}") for i in range(12)])
    sent = []

    async def fake_send(text):
        sent.append(text)

    async with AsyncSessionLocal() as session:
        result = await mandate_alerts.alert_new_mandate_matches(
            session, NOW - timedelta(minutes=5), send=fake_send, pause=0
        )
        count = (await session.execute(select(func.count(MandateAlert.id)))).scalar_one()
    assert result.sent == mandate_alerts.MAX_MESSAGES == len(sent) and count == 12
    assert sent[-1].startswith("🎯 Et 3 autre(s)") and sent[-1].count("\n- [NE]") == 3


@pytest.mark.db
async def test_echec_telegram_garde_ce_qui_est_parti():
    from immo_ne_collector.db import AsyncSessionLocal

    await _add(_mandate(), _prop("Un"), _prop("Deux"))
    sent = []

    async def flaky(text):
        if sent:
            raise TelegramError("api", "Telegram a refusé le message : Too Many Requests")
        sent.append(text)

    async with AsyncSessionLocal() as session:
        result = await mandate_alerts.alert_new_mandate_matches(
            session, NOW - timedelta(minutes=5), send=flaky, pause=0
        )
        count = (await session.execute(select(func.count(MandateAlert.id)))).scalar_one()
    assert (result.reason, result.sent, count) == ("telegram", 1, 1)
    assert "Too Many Requests" in result.detail


# --- E-mail d'erreur --------------------------------------------------------------------------


def _run(status, *, minutes=1, **kwargs):
    return DailyRun(
        status=status,
        started_at=NOW - timedelta(minutes=minutes),
        finished_at=NOW,
        **kwargs,
    )


@pytest.mark.db
async def test_alerte_d_erreur_apres_collecte(monkeypatch):
    from immo_ne_collector.db import AsyncSessionLocal

    since = NOW - timedelta(minutes=10)
    sent = []

    def capture(config, message):
        sent.append(message)

    async with AsyncSessionLocal() as session:
        session.add(_run("SUCCESS", stats={"cantons": ["NE"], "sources": ["anibis"]}))
        session.add(_run("FAILED", minutes=60, error="ancien échec"))  # avant la collecte
        await session.commit()
        result = await notifications.notify_collection_errors(
            session, since, cantons=["NE"], config=SMTP, send=capture
        )
        assert result.reason == "no_error" and sent == []

        detail = {
            "source": "anibis", "canton": "VD", "status": "FAIL",
            "issues": [
                {"level": "error", "message": "Anibis a refusé l'accès (HTTP 403).",
                 "hint": "Réessayez plus tard."},
                {"level": "warning", "message": "Avertissement mineur"},
            ],
        }  # fmt: skip
        session.add(
            _run(
                "PARTIAL",
                stats={"cantons": ["NE", "VD"], "sources": ["anibis"], "details": [detail]},
            )
        )
        session.add(
            _run("FAILED", stats={"cantons": ["NE"], "via": "daily_update"}, error="Boom\nligne 2")
        )
        await session.commit()
        result = await notifications.notify_collection_errors(
            session, since, cantons=["VD", "NE"], log_name="collect_x.log", config=SMTP,
            send=capture,
        )  # fmt: skip
    assert result.sent and len(sent) == 1
    message = sent[0]
    assert message["To"] == "Yxdrasill@gmail.com"
    assert message["Subject"] == "[ERREUR] Immo Collector – NE, VD : collecte en échec"
    body = message.get_content()
    assert "■ Collecte (anibis) – NE, VD – statut PARTIAL" in body
    assert "[anibis VD] Anibis a refusé l'accès (HTTP 403)." in body
    assert "Conseil : Réessayez plus tard." in body and "Avertissement mineur" not in body
    assert "■ Rafraîchissement des biens – NE – statut FAILED" in body
    assert "  Boom\n  ligne 2" in body and "ancien échec" not in body
    assert "Journal : data/logs/collect_x.log" in body


def test_sujet_d_erreur_partielle_et_destinataire(monkeypatch):
    errors = notifications.CollectionErrors([SimpleNamespace(status="PARTIAL")])
    assert notifications.build_error_subject([], errors) == (
        "[ERREUR] Immo Collector – Romandie : collecte incomplète"
    )
    crash = notifications.CollectionErrors(crash="RuntimeError: x")
    assert notifications.build_error_subject(["GE"], crash).endswith("GE : collecte en échec")
    monkeypatch.setattr(
        notifications, "get_settings", lambda: SimpleNamespace(error_notification_email=" ")
    )
    assert notifications.error_recipient() is None


@pytest.mark.db
async def test_collecte_en_echec_alerte_par_email_et_mandats_apres_chaque_etape(
    tmp_path, monkeypatch
):
    """Sous-processus réels : l'étape B échoue → e-mail [ERREUR] ; alerte mandats après A et B."""
    monkeypatch.setattr(collection_jobs, "ROOT", tmp_path)
    monkeypatch.setattr(collection_jobs, "LOG_DIR", tmp_path / "logs")
    steps = [
        scraping_manager.Step("Étape A", [sys.executable, "-c", "print('A ok')"]),
        scraping_manager.Step("Étape B", [sys.executable, "-c", "import sys; sys.exit(3)"]),
    ]
    monkeypatch.setattr(scraping_manager, "build_steps", lambda request: steps)
    monkeypatch.setattr(email_sending, "smtp_config_from_settings", lambda *a: SMTP)
    sent = []
    monkeypatch.setattr(email_sending, "send_message_smtp", lambda c, m: sent.append(m))
    alerts = []

    async def fake_alert(session, since):
        alerts.append(since)
        return mandate_alerts.MandateAlertResult("sent", 1, 1)

    monkeypatch.setattr(mandate_alerts, "alert_new_mandate_matches", fake_alert)

    request = collection_jobs.CollectionRequest(sources=["anibis"], cantons=["NE"])
    log = await scraping_manager.launch_collection(request)
    await scraping_manager._task
    text = log.read_text(encoding="utf-8")
    assert len(alerts) == 2 and alerts[0] == alerts[1]
    assert text.index("A ok") < text.index("Alerte mandats (Telegram) : sent")
    assert "Alerte d'erreur : sent ([ERREUR] Immo Collector – NE : collecte en échec)" in text
    assert [m["Subject"] for m in sent] == ["[ERREUR] Immo Collector – NE : collecte en échec"]
    assert "code 3" in sent[0].get_content()


# --- Mon compte -------------------------------------------------------------------------------


@pytest.mark.db
async def test_boutons_de_test_dans_mon_compte(monkeypatch):
    sent = []
    monkeypatch.setattr(email_sending, "smtp_config_from_settings", lambda *a: SMTP)
    monkeypatch.setattr(email_sending, "send_message_smtp", lambda c, m: sent.append(m))
    async with _client() as http:
        page = (await http.get("/account")).text
        assert "Yxdrasill@gmail.com" in page and "Tester Telegram" in page
        assert "Telegram (alertes de mandats)" in page

        r = await http.post("/account/test-error-email")
        page = (await http.get(r.headers["location"])).text
        assert "Alerte d&#39;erreur de test envoyée à Yxdrasill@gmail.com" in page
        assert sent[0]["Subject"] == "[ERREUR] Immo Collector – test"

        r = await http.post("/account/test-telegram")  # TELEGRAM_* vides (conftest)
        assert "TELEGRAM_BOT_TOKEN" in (await http.get(r.headers["location"])).text

        texts = []

        async def fake_send(text, *, config=None, client=None):
            texts.append(text)

        monkeypatch.setattr(mandate_alerts, "send_telegram", fake_send)
        r = await http.post("/account/test-telegram")
        page = (await http.get(r.headers["location"])).text
    assert "Message de test envoyé sur Telegram." in page
    assert texts[0].startswith("✅ Immo Collector : Telegram fonctionne.")


async def test_nom_de_l_application_dans_e_mails_et_telegram(monkeypatch):
    from immo_ne_collector import config

    monkeypatch.setenv("APP_NAME", "Immopulse")
    config.get_settings.cache_clear()
    try:
        assert notifications.build_subject(["NE"], 2) == "Immopulse – NE : 2 nouveaux biens"
        errors = notifications.CollectionErrors(crash="x")
        assert notifications.build_error_subject(["NE"], errors) == (
            "[ERREUR] Immopulse – NE : collecte en échec"
        )
        assert "— Immopulse (alerte" in notifications.build_error_body(errors)
        sent = []
        await notifications.send_test_error_email(config=SMTP, send=lambda c, m: sent.append(m))
        assert sent[0]["Subject"] == "[ERREUR] Immopulse – test"
        match = mandate_alerts.MandateMatch(_prop("Villa"), [_mandate()])
        assert mandate_alerts.build_message(match).startswith("🎯 Immopulse – Mandat")
        texts = []

        async def fake_send(text, *, config=None, client=None):
            texts.append(text)

        monkeypatch.setattr(mandate_alerts, "send_telegram", fake_send)
        await mandate_alerts.send_test_message()
        assert texts[0].startswith("✅ Immopulse : Telegram fonctionne.")
        monkeypatch.setenv("APP_NAME", "  ")
        config.get_settings.cache_clear()
        assert config.display_name() == "Immo Collector"
    finally:
        monkeypatch.undo()
        config.get_settings.cache_clear()
