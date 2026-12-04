"""Préparation V4 : comptes utilisateurs et propriétaire des mandats."""

import pytest
from sqlalchemy import select

from immo_ne_collector.db import AsyncSessionLocal
from immo_ne_collector.models import SearchMandate, User

pytestmark = pytest.mark.db


async def test_mandat_sans_proprietaire_reste_valide():
    async with AsyncSessionLocal() as session:
        session.add(SearchMandate(name="Mandat existant"))
        await session.commit()
        mandate = (await session.execute(select(SearchMandate))).scalar_one()
    assert mandate.user_id is None


async def test_mandat_rattache_a_un_utilisateur_puis_detache_si_compte_supprime():
    async with AsyncSessionLocal() as session:
        user = User(email="agent@example.org", display_name="Agent")
        session.add(user)
        await session.flush()
        session.add(SearchMandate(name="Villa lac", user_id=user.id))
        await session.commit()
        user_id = user.id

    async with AsyncSessionLocal() as session:
        user = await session.get(User, user_id)
        mandates = (
            (await session.execute(select(SearchMandate).where(SearchMandate.user_id == user_id)))
            .scalars()
            .all()
        )
        assert [m.name for m in mandates] == ["Villa lac"]
        assert user.is_active and not user.is_admin and user.password_hash is None
        await session.delete(user)
        await session.commit()

    async with AsyncSessionLocal() as session:
        mandate = (await session.execute(select(SearchMandate))).scalar_one()
    assert mandate.user_id is None  # ON DELETE SET NULL : le mandat n'est pas perdu
