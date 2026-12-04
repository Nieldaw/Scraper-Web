"""Préparation V4 : comptes utilisateurs, propriétaire des mandats et notes par agent."""

import pytest
from sqlalchemy import select

from immo_ne_collector.db import AsyncSessionLocal
from immo_ne_collector.models import Property, PropertyNote, SearchMandate, User
from immo_ne_collector.services import merges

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


async def test_plusieurs_agents_annotent_le_meme_bien():
    async with AsyncSessionLocal() as session:
        alice, bob = User(email="alice@example.org"), User(email="bob@example.org")
        prop = Property(title="Attique", sources=["anibis"], source_urls=[])
        session.add_all([alice, bob, prop])
        await session.flush()
        session.add_all([
            PropertyNote(property_id=prop.id, user_id=alice.id, note_text="Appeler lundi"),
            PropertyNote(property_id=prop.id, user_id=bob.id, note_text="Visite samedi"),
            PropertyNote(property_id=prop.id, user_id=alice.id, note_text="Prix négociable"),
        ])  # fmt: skip
        await session.commit()
        alice_id, bob_id, prop_id = alice.id, bob.id, prop.id

    async with AsyncSessionLocal() as session:
        mine = select(PropertyNote.note_text).where(
            PropertyNote.property_id == prop_id, PropertyNote.user_id == alice_id
        )
        assert sorted((await session.execute(mine)).scalars()) == [
            "Appeler lundi",
            "Prix négociable",
        ]
        note = (
            await session.execute(select(PropertyNote).where(PropertyNote.user_id == bob_id))
        ).scalar_one()
        assert note.created_at is not None and note.updated_at is not None
        await session.delete(await session.get(User, bob_id))
        await session.commit()

    async with AsyncSessionLocal() as session:
        orphan = select(PropertyNote).where(PropertyNote.note_text == "Visite samedi")
        assert (await session.execute(orphan)).scalar_one().user_id is None  # note conservée
        await session.delete(await session.get(Property, prop_id))
        await session.commit()

    async with AsyncSessionLocal() as session:
        assert (await session.execute(select(PropertyNote))).scalars().all() == []  # CASCADE


async def test_les_notes_suivent_la_fusion_et_son_annulation():
    async with AsyncSessionLocal() as session:
        user = User(email="agent@example.org")
        kept = Property(title="A", sources=["anibis"], source_urls=[])
        gone = Property(title="B", sources=["lookmove"], source_urls=[])
        session.add_all([user, kept, gone])
        await session.flush()
        session.add(PropertyNote(property_id=gone.id, user_id=user.id, note_text="Vu en vitrine"))
        await session.commit()
        kept_id, gone_id = kept.id, gone.id

    owner = select(PropertyNote.property_id)
    async with AsyncSessionLocal() as session:
        await merges.merge_properties(session, kept_id, gone_id)
    async with AsyncSessionLocal() as session:
        assert (await session.execute(owner)).scalar_one() == kept_id

    async with AsyncSessionLocal() as session:
        await merges.undo_last_merge(session)
    async with AsyncSessionLocal() as session:
        assert (await session.execute(owner)).scalar_one() == gone_id


def test_properties_n_a_plus_de_user_id():
    assert "user_id" not in Property.__table__.columns
