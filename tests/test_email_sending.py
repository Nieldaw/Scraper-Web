"""Bouton « Envoyer » de /prospection : envoi SMTP d'un brouillon validé au contact de l'agence."""

import smtplib
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from html import unescape

import httpx
import pytest

from immo_ne_collector.main import app
from immo_ne_collector.models import EmailDraft, Property, SourceListing
from immo_ne_collector.services import email_sending, prospection
from immo_ne_collector.services.email_sending import SendError, SmtpConfig

NOW = datetime(2026, 11, 30, 9, 0, tzinfo=UTC)
TEXT = "Objet : Votre villa à Bevaix\n\nBonjour,\n\nVotre bien m'intéresse.\n\nClaire Martin"
CONFIG = SmtpConfig(host="smtp.test", port=587, sender="Claire <claire@agence.test>")


# --- Fonctions pures ----------------------------------------------------------------------


def test_objet_et_corps_sont_separes():
    assert email_sending.split_subject_body(TEXT) == (
        "Votre villa à Bevaix",
        "Bonjour,\n\nVotre bien m'intéresse.\n\nClaire Martin",
    )
    assert email_sending.split_subject_body("Bonjour") == (email_sending.DEFAULT_SUBJECT, "Bonjour")


def test_marques_a_remplacer_detectees():
    assert email_sending.find_placeholders("Cordialement,\n[Votre nom]\n[Votre agence]") == [
        "[Votre nom]",
        "[Votre agence]",
    ]
    assert email_sending.find_placeholders(TEXT) == []


@pytest.mark.parametrize(
    ("value", "ok"),
    [
        ("contact@agence.ch", True),
        ("a.b+c@sous.domaine.ch", True),
        ("pas-une-adresse", False),
        ("a@b", False),
        ("a@b.ch, c@d.ch", False),  # une seule adresse
        ("a@b.ch\nBcc: x@y.ch", False),  # pas d'injection d'en-tête
        ("", False),
        (None, False),
    ],
)
def test_validation_adresse(value, ok):
    assert email_sending.is_valid_email(value) is ok


def test_email_agence_lu_dans_les_donnees_publiques():
    assert email_sending.extract_agency_email([None, {"agency": {"email": "info@immo.ch"}}]) == (
        "info@immo.ch"
    )
    assert email_sending.extract_agency_email([{"agency_email": "nope"}, {"email": "a@b.ch"}]) == (
        "a@b.ch"
    )
    assert email_sending.extract_agency_email([{"agency_name": "Immo SA"}]) is None


def test_email_agence_depuis_le_bien_et_ses_annonces():
    prop = Property(raw_data={}, first_seen_at=NOW, last_seen_at=NOW)
    assert (
        email_sending.agency_email_for_property(prop) is None
    )  # listings non chargés : pas d'erreur
    prop.listings = [SourceListing(url="https://x.test/1", raw_data={"agency_email": "vente@x.ch"})]
    assert email_sending.agency_email_for_property(prop) == "vente@x.ch"


def test_message_construit():
    msg = email_sending.build_message(CONFIG, "info@immo.ch", "Objet", "Corps")
    assert msg["To"] == "info@immo.ch" and msg["Subject"] == "Objet"
    assert msg["From"] == "Claire <claire@agence.test>" and "@agence.test>" in msg["Message-ID"]
    assert msg.get_content().strip() == "Corps"


def test_config_absente_sans_hote_ou_expediteur():
    from immo_ne_collector.config import Settings

    assert email_sending.smtp_config_from_settings(Settings(smtp_host=None)) is None
    assert email_sending.smtp_config_from_settings(Settings(smtp_host="h", smtp_from=None)) is None
    cfg = email_sending.smtp_config_from_settings(
        Settings(smtp_host="h", smtp_from="a@b.ch", smtp_port=465, smtp_ssl=True)
    )
    assert cfg.port == 465 and cfg.use_ssl


# --- Service avec la base -----------------------------------------------------------------


async def _make_draft(session, status="validated", text=TEXT):
    prop = Property(title="Villa", city="Bevaix", first_seen_at=NOW, last_seen_at=NOW)
    session.add(prop)
    await session.flush()
    draft = EmailDraft(property_id=prop.id, generated_text=text, status=status)
    session.add(draft)
    await session.commit()
    return draft


@pytest.mark.db
async def test_envoi_d_un_brouillon_valide():
    from immo_ne_collector.db import AsyncSessionLocal

    sent = []
    async with AsyncSessionLocal() as session:
        draft = await _make_draft(session)
        result = await email_sending.send_draft(
            session, draft.id, " info@immo.ch ", config=CONFIG, sender=lambda c, m: sent.append(m)
        )
        assert result.status == "sent" and result.sent_to == "info@immo.ch"
        assert result.sent_at is not None
    assert len(sent) == 1
    assert sent[0]["Subject"] == "Votre villa à Bevaix" and sent[0]["To"] == "info@immo.ch"
    assert "Objet" not in sent[0].get_content()

    async with AsyncSessionLocal() as session:  # un second clic est refusé : plus « validé »
        with pytest.raises(SendError) as err:
            await email_sending.send_draft(
                session, draft.id, "info@immo.ch", config=CONFIG, sender=lambda c, m: sent.append(m)
            )
        assert err.value.code == "not_validated" and len(sent) == 1


@pytest.mark.db
@pytest.mark.parametrize(
    ("status", "text", "recipient", "config", "code"),
    [
        ("draft", TEXT, "info@immo.ch", CONFIG, "not_validated"),
        ("validated", TEXT, "pas-une-adresse", CONFIG, "invalid_recipient"),
        ("validated", TEXT + "\n[Votre agence]", "info@immo.ch", CONFIG, "placeholders"),
        ("validated", TEXT, "info@immo.ch", None, "not_configured"),
    ],
)
async def test_envoi_refuse(status, text, recipient, config, code, monkeypatch):
    from immo_ne_collector.db import AsyncSessionLocal

    monkeypatch.setattr(email_sending, "smtp_config_from_settings", lambda: None)
    sent = []
    async with AsyncSessionLocal() as session:
        draft = await _make_draft(session, status, text)
        with pytest.raises(SendError) as err:
            await email_sending.send_draft(
                session, draft.id, recipient, config=config, sender=lambda c, m: sent.append(m)
            )
    assert err.value.code == code and sent == []


@pytest.mark.db
async def test_echec_smtp_laisse_le_brouillon_valide():
    from immo_ne_collector.db import AsyncSessionLocal

    def failing(_c, _m):
        raise smtplib.SMTPAuthenticationError(535, b"bad credentials")

    async with AsyncSessionLocal() as session:
        draft_id = (await _make_draft(session)).id
        with pytest.raises(SendError) as err:
            await email_sending.send_draft(
                session, draft_id, "info@immo.ch", config=CONFIG, sender=failing
            )
        assert err.value.code == "smtp" and "SMTPAuthenticationError" in str(err.value)
    async with AsyncSessionLocal() as session:
        again = await session.get(EmailDraft, draft_id)
        assert again.status == "validated" and again.sent_at is None and again.sent_to is None


@pytest.mark.db
async def test_brouillon_inconnu():
    from immo_ne_collector.db import AsyncSessionLocal

    async with AsyncSessionLocal() as session:
        assert (
            await email_sending.send_draft(session, uuid.uuid4(), "a@b.ch", config=CONFIG) is None
        )


# --- Page et route ------------------------------------------------------------------------


def _draft(status: str, text: str = TEXT, raw_data: dict | None = None) -> EmailDraft:
    prop = Property(
        id=uuid.uuid4(), title="Villa à Bevaix", city="Bevaix", postal_code="2022",
        price_chf=Decimal("1250000"), first_seen_at=NOW, last_seen_at=NOW, raw_data=raw_data or {},
    )  # fmt: skip
    return EmailDraft(
        id=uuid.uuid4(), property_id=prop.id, generated_text=text, status=status,
        created_at=NOW, property=prop,
    )  # fmt: skip


@pytest.fixture
def page(monkeypatch):
    drafts: list[EmailDraft] = []

    async def fake_list(_s, status="all"):
        return [d for d in drafts if status in ("all", d.status)]

    async def fake_counts(_s):
        return {"all": len(drafts), "draft": 0, "validated": len(drafts), "sent": 0}

    monkeypatch.setattr(prospection, "list_drafts", fake_list)
    monkeypatch.setattr(prospection, "count_by_status", fake_counts)
    monkeypatch.setattr(email_sending, "smtp_config_from_settings", lambda: CONFIG)
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")
    return http, drafts


async def test_bouton_envoyer_preremplit_l_email_de_l_agence(page):
    http, drafts = page
    drafts.append(_draft("validated", raw_data={"agency_email": "vente@immo.ch"}))
    html = unescape((await http.get("/prospection")).text)
    assert f'action="/prospection/{drafts[0].id}/send"' in html
    assert 'value="vente@immo.ch"' in html and ">Envoyer<" in html


async def test_pas_de_bouton_envoyer_sur_un_simple_brouillon(page):
    http, drafts = page
    drafts.append(_draft("draft"))
    assert "/send" not in (await http.get("/prospection")).text


async def test_bouton_desactive_sans_smtp_ou_avec_marques(page, monkeypatch):
    http, drafts = page
    drafts.append(_draft("validated", text=TEXT + "\n[Votre nom]"))
    html = unescape((await http.get("/prospection")).text)
    assert "envoi bloqué" in html and "disabled>Envoyer<" in html
    drafts[0] = _draft("validated")
    monkeypatch.setattr(email_sending, "smtp_config_from_settings", lambda: None)
    html = unescape((await http.get("/prospection")).text)
    assert "Envoi direct non configuré" in html and "disabled>Envoyer<" in html


async def test_route_envoi_ok_et_erreur(page, monkeypatch):
    http, _ = page
    calls = []

    async def fake_send(_s, draft_id, recipient):
        calls.append((draft_id, recipient))
        if recipient == "bad":
            raise SendError("invalid_recipient")
        return object()

    monkeypatch.setattr(email_sending, "send_draft", fake_send)
    did = uuid.uuid4()
    ok = await http.post(
        f"/prospection/{did}/send", data={"recipient": "a@b.ch", "back": "validated"}
    )
    assert ok.status_code == 303
    assert ok.headers["location"] == "/prospection?status=validated&notice=sent"
    ko = await http.post(f"/prospection/{did}/send", data={"recipient": "bad", "back": "evil"})
    assert ko.headers["location"] == (
        "/prospection?status=all&notice=send_error&code=invalid_recipient"
    )
    html = unescape((await http.get(ko.headers["location"])).text)
    assert "Adresse du destinataire invalide." in html
    assert calls == [(did, "a@b.ch"), (did, "bad")]


async def test_route_envoi_brouillon_inconnu(page, monkeypatch):
    http, _ = page

    async def fake_send(*_a):
        return None

    monkeypatch.setattr(email_sending, "send_draft", fake_send)
    resp = await http.post(f"/prospection/{uuid.uuid4()}/send", data={"recipient": "a@b.ch"})
    assert resp.status_code == 404
