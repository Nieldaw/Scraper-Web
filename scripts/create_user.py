"""Crée un compte agent, ou change son mot de passe (V4).

Le mot de passe est demandé au clavier (jamais en argument : il resterait dans l'historique
du shell et dans la liste des processus).

Usage :
    python3 scripts/create_user.py agent@exemple.ch --name "Claire Martin"
    python3 scripts/create_user.py admin@exemple.ch --admin
    python3 scripts/create_user.py agent@exemple.ch --reset-password
    python3 scripts/create_user.py agent@exemple.ch --disable      # accès retiré, données gardées
    python3 scripts/create_user.py --list
"""

from __future__ import annotations

import argparse
import asyncio
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from sqlalchemy import select  # noqa: E402

from immo_ne_collector.db import AsyncSessionLocal  # noqa: E402
from immo_ne_collector.models import User  # noqa: E402
from immo_ne_collector.services import auth  # noqa: E402


def _ask_password() -> str:
    password = getpass.getpass(f"Mot de passe ({auth.MIN_PASSWORD_LENGTH} caractères min.) : ")
    confirm = getpass.getpass("Confirmer : ")
    auth.check_new_password(password, confirm)
    return password


async def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Comptes agents de l'application.")
    parser.add_argument("email", nargs="?")
    parser.add_argument("--name", help="nom affiché")
    parser.add_argument("--admin", action="store_true", help="compte administrateur")
    parser.add_argument("--reset-password", action="store_true")
    parser.add_argument("--disable", action="store_true", help="désactive le compte")
    parser.add_argument("--enable", action="store_true", help="réactive le compte")
    parser.add_argument("--list", action="store_true", help="liste les comptes")
    args = parser.parse_args(argv)

    async with AsyncSessionLocal() as session:
        if args.list:
            users = (await session.execute(select(User).order_by(User.email))).scalars().all()
            for user in users:
                flags = ["admin" if user.is_admin else "agent"]
                flags.append("actif" if user.is_active else "désactivé")
                print(f"{user.email:40} {user.display_name or '':25} {', '.join(flags)}")
            print(f"{len(users)} compte(s).")
            return 0
        if not args.email:
            parser.error("adresse e-mail requise (ou --list)")
        try:
            user = await auth.get_user_by_email(session, args.email)
            if args.disable or args.enable:
                if user is None:
                    raise auth.AuthError("Compte introuvable.")
                user.is_active = bool(args.enable)
                await session.commit()
                print(f"Compte {user.email} {'réactivé' if args.enable else 'désactivé'}.")
            elif args.reset_password:
                if user is None:
                    raise auth.AuthError("Compte introuvable.")
                await auth.set_password(session, user, _ask_password())
                print(f"Mot de passe de {user.email} changé (ses sessions ouvertes sont fermées).")
            else:
                if user is not None:
                    raise auth.AuthError(
                        "Ce compte existe déjà (--reset-password pour le modifier)."
                    )
                user = await auth.create_user(
                    session, email=args.email, password=_ask_password(),
                    display_name=args.name, is_admin=args.admin,
                )  # fmt: skip
                print(f"Compte créé : {user.email}{' (administrateur)' if user.is_admin else ''}.")
        except auth.AuthError as exc:
            print(f"Erreur : {exc}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
