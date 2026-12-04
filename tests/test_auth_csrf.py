"""V4 : connexion obligatoire (S1) et jeton CSRF sur les requêtes POST (S2)."""

from __future__ import annotations

import re
import time

import httpx
import pytest

from immo_ne_collector.config import get_settings
from immo_ne_collector.db import AsyncSessionLocal
from immo_ne_collector.main import app
from immo_ne_collector.services import auth
from immo_ne_collector.web import security

PASSWORD = "mot-de-passe-solide"
_META = re.compile(r'<meta name="csrf-token" content="([^"]+)"')
_POST_FORM = re.compile(r"<form\b[^>]*method=\"post\"[^>]*>(.*?)</form>", re.S | re.I)


@pytest.fixture(autouse=True)
def security_on(monkeypatch):
    monkeypatch.setattr(get_settings(), "auth_enabled", True)


def _client():
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


def _token(html: str) -> str:
    match = _META.search(html)
    assert match, "jeton CSRF absent de la page"
    return match.group(1)


async def _create_user(email="agent@example.org", **kwargs):
    async with AsyncSessionLocal() as session:
        return await auth.create_user(session, email=email, password=PASSWORD, **kwargs)


async def _login(client, email="agent@example.org", password=PASSWORD, next_url=None):
    page = await client.get("/login")
    url = "/login" + (f"?next={next_url}" if next_url else "")
    return await client.post(
        url, data={"email": email, "password": password, "csrf_token": _token(page.text)}
    )


# --- Unitaires -------------------------------------------------------------------------------


def test_hash_password_scrypt_sel_aleatoire():
    first, second = auth.hash_password(PASSWORD), auth.hash_password(PASSWORD)
    assert first != second and first.startswith("scrypt$") and PASSWORD not in first
    assert auth.verify_password(PASSWORD, first)
    assert not auth.verify_password("autre-mot-de-passe", first)
    assert not auth.verify_password(PASSWORD, None) and not auth.verify_password(PASSWORD, "x$y")


def test_mot_de_passe_trop_court_ou_different():
    with pytest.raises(auth.AuthError, match="trop court"):
        auth.check_new_password("court")
    with pytest.raises(auth.AuthError, match="correspondent pas"):
        auth.check_new_password(PASSWORD, PASSWORD + "x")


def test_cookie_signe_refuse_toute_modification():
    value = security.encode_session({"csrf": "abc", "uid": "u", "pv": "v", "iat": int(time.time())})
    assert security.decode_session(value)["uid"] == "u"
    payload, signature = value.rsplit(".", 1)
    assert security.decode_session(payload + "." + signature[:-2] + "xx") is None
    forged = security._b64(b'{"csrf":"abc","uid":"admin"}')
    assert security.decode_session(f"{forged}.{signature}") is None
    assert security.decode_session("n'importe quoi") is None


def test_connexion_expiree_garde_seulement_le_jeton():
    old = int(time.time()) - (get_settings().session_max_age_days + 1) * 86400
    value = security.encode_session({"csrf": "abc", "uid": "u", "pv": "v", "iat": old})
    assert security.decode_session(value) == {"csrf": "abc"}


@pytest.mark.parametrize(
    ("target", "expected"),
    [("/properties?status=new", "/properties?status=new"), ("//evil.example", "/"),
     ("https://evil.example/", "/"), ("properties", "/"), (None, "/"), ("/\\evil", "/\\evil")],
)  # fmt: skip
def test_redirection_apres_connexion_reste_locale(target, expected):
    assert security.safe_next(target) == expected


# --- Connexion -------------------------------------------------------------------------------


@pytest.mark.db
async def test_premier_lancement_cree_le_compte_admin_puis_setup_ferme():
    async with _client() as client:
        response = await client.get("/properties")
        assert response.status_code == 303 and response.headers["location"].startswith("/login")
        response = await client.get("/login")
        assert response.headers["location"] == "/setup"
        page = await client.get("/setup")
        assert page.status_code == 200 and 'name="csrf_token"' in page.text
        form = {"email": "Admin@Example.org", "password": PASSWORD, "password_confirm": PASSWORD}

        refused = await client.post("/setup", data=form)  # sans jeton
        assert refused.status_code == 403
        short = await client.post("/setup", data={**form, "password": "court",
                                                  "password_confirm": "court",
                                                  "csrf_token": _token(page.text)})  # fmt: skip
        assert short.status_code == 400 and "trop court" in short.text

        created = await client.post("/setup", data={**form, "csrf_token": _token(page.text)})
        assert created.status_code == 303 and created.headers["location"] == "/"
        home = await client.get("/")
        assert home.status_code == 200 and "admin@example.org" in home.text
        assert (await client.get("/setup")).headers["location"] == "/login"

    async with AsyncSessionLocal() as session:
        user = await auth.get_user_by_email(session, "admin@example.org")
    assert user.is_admin and user.password_hash.startswith("scrypt$")


@pytest.mark.db
async def test_connexion_mauvais_mot_de_passe_puis_bon_avec_redirection():
    await _create_user()
    async with _client() as client:
        wrong = await _login(client, password="pas-le-bon-mot")
        assert wrong.status_code == 401 and "incorrect" in wrong.text
        unknown = await _login(client, email="inconnu@example.org")
        assert unknown.status_code == 401 and "incorrect" in unknown.text  # même message
        ok = await _login(client, next_url="/doublons")
        assert ok.status_code == 303 and ok.headers["location"] == "/doublons"
        cookie = client.cookies.get(security.COOKIE_NAME)
        assert cookie and PASSWORD not in cookie
        assert (await client.get("/doublons")).status_code == 200


@pytest.mark.db
async def test_compte_desactive_refuse():
    user = await _create_user()
    async with AsyncSessionLocal() as session:
        stored = await session.get(type(user), user.id)
        stored.is_active = False
        await session.commit()
    async with _client() as client:
        assert (await _login(client)).status_code == 401


@pytest.mark.db
async def test_api_et_htmx_sans_connexion():
    await _create_user()
    async with _client() as client:
        api = await client.get("/api/properties")
        assert api.status_code == 401 and api.json()["detail"] == "Connexion requise."
        htmx = await client.get("/properties", headers={"HX-Request": "true"})
        assert htmx.status_code == 401 and htmx.headers["HX-Redirect"] == "/login"
        assert (await client.get("/health")).status_code == 200
        assert (await client.get("/static/csrf.js")).status_code == 200


@pytest.mark.db
async def test_deconnexion_et_changement_de_mot_de_passe_ferment_la_session():
    user = await _create_user()
    async with _client() as client:
        await _login(client)
        page = await client.get("/")
        logout = await client.post("/logout", data={"csrf_token": _token(page.text)})
        assert logout.status_code == 303
        assert (await client.get("/")).status_code == 303

        await _login(client)
        assert (await client.get("/")).status_code == 200
        async with AsyncSessionLocal() as session:
            stored = await session.get(type(user), user.id)
            await auth.set_password(session, stored, "nouveau-mot-de-passe")
        assert (await client.get("/")).status_code == 303  # session d'avant invalidée


# --- CSRF ------------------------------------------------------------------------------------


@pytest.mark.db
async def test_post_refuse_sans_jeton_accepte_avec_champ_ou_entete():
    await _create_user()
    async with _client() as client:
        await _login(client)
        page = await client.get("/doublons")
        token = _token(page.text)

        refused = await client.post("/doublons/annuler", data={"seuil": "80"})
        assert refused.status_code == 403 and "Action refusée" in refused.text
        wrong = await client.post("/doublons/annuler", data={"csrf_token": "faux", "seuil": "80"})
        assert wrong.status_code == 403

        by_field = await client.post("/doublons/annuler", data={"csrf_token": token, "seuil": "80"})
        assert by_field.status_code == 303  # « Aucune fusion à annuler », sans refus CSRF
        by_header = await client.post(
            "/doublons/annuler", data={"seuil": "80"}, headers={"X-CSRF-Token": token}
        )
        assert by_header.status_code == 303

        api = await client.post("/api/chat", json={"question": "Combien de biens ?"})
        assert api.status_code == 403 and "Jeton" in api.json()["detail"]


@pytest.mark.db
async def test_formulaire_multipart_avec_jeton():
    await _create_user()
    async with _client() as client:
        await _login(client)
        token = _token((await client.get("/settings")).text)
        files = {"file": ("page.html", b"<html></html>", "text/html")}
        refused = await client.post("/settings/import", files=files, data={"source": "anibis"})
        assert refused.status_code == 403
        accepted = await client.post(
            "/settings/import", files=files, data={"source": "anibis", "csrf_token": token}
        )
        assert accepted.status_code != 403


@pytest.mark.db
async def test_tous_les_formulaires_post_des_pages_ont_le_jeton():
    await _create_user()
    async with _client() as client:
        await _login(client)
        pages = ["/", "/properties", "/mandates", "/prospection", "/runs", "/settings",
                 "/account", "/doublons", "/costs", "/analysis"]  # fmt: skip
        checked = 0
        for path in pages:
            response = await client.get(path)
            assert response.status_code == 200, path
            token = _token(response.text)
            for body in _POST_FORM.findall(response.text):
                assert f'name="csrf_token" value="{token}"' in body, path
                checked += 1
    assert checked >= 8  # mandats, compte, configuration, déconnexion…
