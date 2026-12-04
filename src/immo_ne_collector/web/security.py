"""Session, connexion obligatoire et protection CSRF (V4, constats S1 et S2 de SECURITY.md).

- **Session** : cookie ``immo_session`` signé HMAC-SHA256 (``HttpOnly``, ``SameSite=Lax``),
  contenant le jeton CSRF et, une fois connecté, l'identifiant du compte, l'empreinte de son
  mot de passe et la date de connexion. Aucune donnée sensible : le cookie est signé, pas chiffré.
- **Connexion** : ``SessionAuthMiddleware`` laisse passer ``/login``, ``/setup``, ``/health``
  et ``/static/`` ; tout le reste exige un compte actif (sinon redirection vers ``/login``,
  401 pour ``/api`` et HTMX).
- **CSRF** : ``verify_csrf`` (dépendance globale de l'application) refuse tout POST/PUT/PATCH/
  DELETE sans le jeton de la session, lu dans le champ ``csrf_token`` du formulaire (macro
  ``csrf_input()``) ou dans l'en-tête ``X-CSRF-Token`` (HTMX et ``fetch``, ``static/csrf.js``).

``AUTH_ENABLED=false`` coupe connexion **et** CSRF : réservé aux tests automatisés.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import logging
import os
import secrets
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

from fastapi import Request
from markupsafe import Markup, escape
from sqlalchemy.exc import InterfaceError, OperationalError
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse, RedirectResponse, Response

from immo_ne_collector.config import get_settings

logger = logging.getLogger(__name__)

COOKIE_NAME = "immo_session"
CSRF_FIELD = "csrf_token"
CSRF_HEADER = "x-csrf-token"
SECRET_FILE = Path("data/session_secret")
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
PUBLIC_PATHS = frozenset({"/login", "/setup", "/health", "/favicon.ico"})
PUBLIC_PREFIXES = ("/static/",)

_secret_cache: bytes | None = None


class CsrfError(Exception):
    """Jeton CSRF absent ou différent de celui de la session."""


# --- Clé et cookie signé -----------------------------------------------------------------------


def _secret() -> bytes:
    """SESSION_SECRET, sinon clé aléatoire gardée dans data/session_secret (créée une fois)."""
    global _secret_cache
    configured = (get_settings().session_secret or "").strip()
    if configured:
        return configured.encode("utf-8")
    if _secret_cache is None:
        try:
            _secret_cache = SECRET_FILE.read_bytes().strip() or None
        except FileNotFoundError:
            _secret_cache = None
        if not _secret_cache:
            _secret_cache = secrets.token_urlsafe(48).encode("ascii")
            SECRET_FILE.parent.mkdir(parents=True, exist_ok=True)
            fd = os.open(SECRET_FILE, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "wb") as handle:
                handle.write(_secret_cache)
    return _secret_cache


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _sign(payload: str) -> str:
    return _b64(hmac.new(_secret(), payload.encode("ascii"), hashlib.sha256).digest())


def encode_session(data: dict[str, Any]) -> str:
    payload = _b64(json.dumps(data, separators=(",", ":")).encode("utf-8"))
    return f"{payload}.{_sign(payload)}"


def decode_session(value: str | None) -> dict[str, Any] | None:
    if not value or "." not in value:
        return None
    payload, signature = value.rsplit(".", 1)
    if not hmac.compare_digest(signature, _sign(payload)):
        return None
    try:
        data = json.loads(_unb64(payload))
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    max_age = get_settings().session_max_age_days * 86400
    if "uid" in data and time.time() - float(data.get("iat") or 0) > max_age:
        return {"csrf": data.get("csrf")}  # connexion expirée, jeton CSRF gardé
    return data


def new_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def login_session(user_id: str, password_version: str) -> dict[str, Any]:
    """Nouvelle session à la connexion (jeton CSRF renouvelé)."""
    return {
        "csrf": new_csrf_token(),
        "uid": user_id,
        "pv": password_version,
        "iat": int(time.time()),
    }


def set_session(request: Request, data: dict[str, Any]) -> None:
    """Demande au middleware d'écrire ce cookie de session sur la réponse."""
    request.state.session_update = data


def _write_cookie(response: Response, data: dict[str, Any]) -> None:
    settings = get_settings()
    response.set_cookie(
        COOKIE_NAME,
        encode_session(data),
        max_age=settings.session_max_age_days * 86400,
        httponly=True,
        samesite="lax",
        secure=settings.session_cookie_secure,
        path="/",
    )


# --- Middleware de connexion -----------------------------------------------------------------


def is_public_path(path: str) -> bool:
    return path in PUBLIC_PATHS or path.startswith(PUBLIC_PREFIXES)


def safe_next(target: str | None) -> str:
    """Redirection après connexion : chemin local uniquement (pas de « //site » ni d'URL)."""
    target = (target or "").strip()
    parsed = urlparse(target)
    if not target.startswith("/") or target.startswith("//") or parsed.scheme or parsed.netloc:
        return "/"
    return target


def _unauthenticated(request: Request) -> Response:
    if request.url.path.startswith("/api"):
        return JSONResponse({"detail": "Connexion requise."}, status_code=401)
    if request.headers.get("hx-request"):
        return Response(status_code=401, headers={"HX-Redirect": "/login"})
    target = "/login"
    if request.method in ("GET", "HEAD") and request.url.path != "/":
        path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        target += "?next=" + quote(path, safe="")
    return RedirectResponse(target, status_code=303)


DbErrorHandler = Callable[[Request, Exception], Awaitable[Response]]


class SessionAuthMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, on_db_error: DbErrorHandler | None = None) -> None:
        super().__init__(app)
        self.on_db_error = on_db_error

    async def dispatch(self, request: Request, call_next) -> Response:
        session = decode_session(request.cookies.get(COOKIE_NAME)) or {}
        rewrite = False
        if not session.get("csrf"):
            session = {"csrf": new_csrf_token()}
            rewrite = True
        request.state.csrf_token = session["csrf"]
        request.state.user = None

        if get_settings().auth_enabled:
            if session.get("uid"):
                try:
                    request.state.user = await _load_user(session)
                except (OSError, OperationalError, InterfaceError) as exc:
                    if self.on_db_error is None:
                        raise
                    return await self.on_db_error(request, exc)
                if request.state.user is None:  # compte supprimé, désactivé ou mot de passe changé
                    session = {"csrf": session["csrf"]}
                    rewrite = True
            if request.state.user is None and not is_public_path(request.url.path):
                response = _unauthenticated(request)
                if rewrite:
                    _write_cookie(response, session)
                return response

        response = await call_next(request)
        update = getattr(request.state, "session_update", None)
        if update is not None:
            _write_cookie(response, update)
        elif rewrite:
            _write_cookie(response, session)
        return response


async def _load_user(session: dict[str, Any]):
    from immo_ne_collector.db import AsyncSessionLocal
    from immo_ne_collector.services.auth import load_session_user

    async with AsyncSessionLocal() as db:
        user = await load_session_user(db, session.get("uid"), session.get("pv"))
        if user is not None:
            db.expunge(user)  # lu après la fermeture de la session (templates)
        return user


# --- CSRF ------------------------------------------------------------------------------------


async def verify_csrf(request: Request) -> None:
    """Dépendance globale : jeton exigé sur toute requête qui modifie quelque chose."""
    if request.method not in UNSAFE_METHODS or not get_settings().auth_enabled:
        return
    expected = getattr(request.state, "csrf_token", None)
    sent = request.headers.get(CSRF_HEADER)
    if not sent:
        content_type = request.headers.get("content-type", "")
        if content_type.startswith(("application/x-www-form-urlencoded", "multipart/form-data")):
            sent = (await request.form()).get(CSRF_FIELD)  # formulaire mis en cache par Starlette
    if not expected or not isinstance(sent, str) or not hmac.compare_digest(sent, expected):
        logger.warning(
            "Requête refusée (jeton CSRF invalide) : %s %s", request.method, request.url.path
        )
        raise CsrfError


def csrf_error_response(request: Request) -> Response:
    message = "Jeton de sécurité manquant ou expiré : rechargez la page puis réessayez."
    if request.url.path.startswith("/api") or request.headers.get("hx-request"):
        return JSONResponse({"detail": message}, status_code=403)
    return Response(
        "<!doctype html><meta charset='utf-8'><title>Action refusée</title>"
        "<body style='font-family:sans-serif;max-width:40rem;margin:3rem auto'>"
        f"<h1>Action refusée</h1><p>{escape(message)}</p><p><a href='/'>Retour à l'accueil</a></p>",
        status_code=403,
        media_type="text/html",
    )


# --- Templates -------------------------------------------------------------------------------


def csrf_token_for(request: Request) -> str:
    return getattr(request.state, "csrf_token", "") or ""


def csrf_input(request: Request) -> Markup:
    """Champ caché à placer dans chaque ``<form method="post">``."""
    token = escape(csrf_token_for(request))
    return Markup(f'<input type="hidden" name="{CSRF_FIELD}" value="{token}">')


__all__ = [
    "COOKIE_NAME",
    "CSRF_FIELD",
    "CsrfError",
    "SessionAuthMiddleware",
    "csrf_error_response",
    "csrf_input",
    "csrf_token_for",
    "decode_session",
    "encode_session",
    "is_public_path",
    "login_session",
    "safe_next",
    "set_session",
    "verify_csrf",
]
