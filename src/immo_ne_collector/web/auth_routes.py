"""Pages de connexion (V4) : ``/login``, ``/logout`` et ``/setup`` (premier compte).

``/setup`` n'est ouverte que tant qu'aucun compte n'existe : elle crée le premier compte
(administrateur). Les comptes suivants se créent avec ``scripts/create_user.py``.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from immo_ne_collector.db import get_session
from immo_ne_collector.services import auth
from immo_ne_collector.web.routes import templates
from immo_ne_collector.web.security import (
    login_session,
    new_csrf_token,
    safe_next,
    set_session,
)

router = APIRouter(include_in_schema=False)
SessionDep = Annotated[AsyncSession, Depends(get_session)]
LOGIN_ERROR = "Adresse e-mail ou mot de passe incorrect."


def _page(request: Request, mode: str, *, status_code: int = 200, **context):
    return templates.TemplateResponse(
        request,
        "login.html",
        {"mode": mode, "active": None, "bare": True,
         "min_length": auth.MIN_PASSWORD_LENGTH, **context},
        status_code=status_code,
    )  # fmt: skip


def _start_session(request: Request, user) -> RedirectResponse:
    set_session(request, login_session(str(user.id), auth.password_version(user.password_hash)))
    return RedirectResponse(safe_next(request.query_params.get("next")), status_code=303)


@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, session: SessionDep, next: str | None = None):
    if await auth.count_users(session) == 0:
        return RedirectResponse("/setup", status_code=303)
    if getattr(request.state, "user", None) is not None:
        return RedirectResponse(safe_next(next), status_code=303)
    return _page(request, "login", next=safe_next(next) if next else None)


@router.post("/login", response_class=HTMLResponse)
async def login_submit(
    request: Request,
    session: SessionDep,
    email: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
):
    user = await auth.authenticate(session, email, password)
    if user is None:
        return _page(request, "login", status_code=401, error=LOGIN_ERROR, email=email,
                     next=request.query_params.get("next"))  # fmt: skip
    return _start_session(request, user)


@router.post("/logout")
async def logout(request: Request):
    set_session(request, {"csrf": new_csrf_token()})
    return RedirectResponse("/login", status_code=303)


@router.get("/setup", response_class=HTMLResponse)
async def setup_page(request: Request, session: SessionDep):
    if await auth.count_users(session) > 0:
        return RedirectResponse("/login", status_code=303)
    return _page(request, "setup")


@router.post("/setup", response_class=HTMLResponse)
async def setup_submit(
    request: Request,
    session: SessionDep,
    email: Annotated[str, Form()] = "",
    display_name: Annotated[str, Form()] = "",
    password: Annotated[str, Form()] = "",
    password_confirm: Annotated[str, Form()] = "",
):
    if await auth.count_users(session) > 0:  # un seul premier compte, même en cas de course
        return RedirectResponse("/login", status_code=303)
    try:
        auth.check_new_password(password, password_confirm)
        user = await auth.create_user(
            session, email=email, password=password, display_name=display_name, is_admin=True
        )
    except auth.AuthError as exc:
        return _page(request, "setup", status_code=400, error=str(exc), email=email,
                     display_name=display_name)  # fmt: skip
    return _start_session(request, user)
