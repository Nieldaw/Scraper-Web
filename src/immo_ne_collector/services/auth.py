"""Comptes utilisateurs (V4) : hachage des mots de passe, création, vérification.

Hachage scrypt de la bibliothèque standard (``hashlib.scrypt``, pas de dépendance), format
``scrypt$<n>$<r>$<p>$<sel base64>$<hachage base64>``. Le mot de passe n'est jamais stocké ni
journalisé. ``password_version`` dérive une empreinte courte du hachage : elle est copiée dans
le cookie de session, si bien que changer le mot de passe déconnecte les sessions ouvertes.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from immo_ne_collector.models import User

MIN_PASSWORD_LENGTH = 10
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**14, 8, 1
_DKLEN = 32
# Hachage factice : la vérification d'un e-mail inconnu prend le même temps qu'un vrai essai.
_DUMMY_HASH: str | None = None


class AuthError(ValueError):
    """Saisie refusée (message affiché tel quel)."""


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(
        password.encode("utf-8"), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=_DKLEN
    )
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${_b64(salt)}${_b64(digest)}"


def verify_password(password: str, stored: str | None) -> bool:
    try:
        scheme, n, r, p, salt, digest = (stored or "").split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        actual = hashlib.scrypt(
            password.encode("utf-8"),
            salt=base64.b64decode(salt),
            n=int(n),
            r=int(r),
            p=int(p),
            dklen=len(expected),
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def password_version(password_hash: str | None) -> str:
    return hashlib.sha256((password_hash or "").encode("utf-8")).hexdigest()[:16]


def normalize_email(email: str | None) -> str:
    return (email or "").strip().lower()


def check_new_password(password: str, confirm: str | None = None) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise AuthError(f"Mot de passe trop court : {MIN_PASSWORD_LENGTH} caractères minimum.")
    if confirm is not None and password != confirm:
        raise AuthError("Les deux mots de passe ne correspondent pas.")


async def count_users(session: AsyncSession) -> int:
    return int((await session.execute(select(func.count()).select_from(User))).scalar_one())


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    result = await session.execute(select(User).where(User.email == normalize_email(email)))
    return result.scalar_one_or_none()


async def create_user(
    session: AsyncSession,
    *,
    email: str,
    password: str,
    display_name: str | None = None,
    is_admin: bool = False,
) -> User:
    email = normalize_email(email)
    if "@" not in email or len(email) > 320:
        raise AuthError("Adresse e-mail invalide.")
    check_new_password(password)
    if await get_user_by_email(session, email) is not None:
        raise AuthError("Un compte existe déjà avec cette adresse.")
    user = User(
        email=email,
        display_name=(display_name or "").strip() or None,
        password_hash=hash_password(password),
        is_admin=is_admin,
    )
    session.add(user)
    await session.commit()
    return user


async def set_password(session: AsyncSession, user: User, password: str) -> None:
    check_new_password(password)
    user.password_hash = hash_password(password)
    await session.commit()


async def authenticate(session: AsyncSession, email: str, password: str) -> User | None:
    """Compte actif dont le mot de passe correspond, sinon ``None`` (sans dire pourquoi)."""
    global _DUMMY_HASH
    user = await get_user_by_email(session, email)
    if user is None or not user.is_active or not user.password_hash:
        _DUMMY_HASH = _DUMMY_HASH or hash_password(secrets.token_hex(8))
        verify_password(password, _DUMMY_HASH)
        return None
    if not verify_password(password, user.password_hash):
        return None
    user.last_login_at = datetime.now(UTC)
    await session.commit()
    return user


async def load_session_user(
    session: AsyncSession, user_id: str | None, version: str | None
) -> User | None:
    """Utilisateur d'un cookie de session : actif et mot de passe inchangé depuis la connexion."""
    try:
        uid = uuid.UUID(str(user_id))
    except ValueError:
        return None
    user = await session.get(User, uid)
    if user is None or not user.is_active or not user.password_hash:
        return None
    if not hmac.compare_digest(password_version(user.password_hash), str(version or "")):
        return None
    return user


__all__ = [
    "MIN_PASSWORD_LENGTH",
    "AuthError",
    "authenticate",
    "check_new_password",
    "count_users",
    "create_user",
    "get_user_by_email",
    "hash_password",
    "load_session_user",
    "normalize_email",
    "password_version",
    "set_password",
    "verify_password",
]
