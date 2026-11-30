"""Insère 3 faux brouillons d'e-mails (un par statut) pour voir le rendu de /prospection.

Aucun appel à l'API Anthropic, aucun envoi : les textes sont écrits à la main, sur 3 biens réels
de la base. Les brouillons ont des identifiants fixes : relancer le script les remplace, et
--delete les supprime sans toucher aux vrais brouillons.

Exemples :
  python3 scripts/seed_mock_drafts.py
  python3 scripts/seed_mock_drafts.py --delete
"""

from __future__ import annotations

import argparse
import asyncio
import sys
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sqlalchemy import delete, select  # noqa: E402

from immo_ne_collector.db import AsyncSessionLocal  # noqa: E402
from immo_ne_collector.models import EmailDraft, EmailDraftStatus, Property  # noqa: E402

_NS = uuid.UUID("6f1d3c2a-5b7e-4c1a-9a0e-2d8f4b6c0a11")
MOCK_IDS = [uuid.uuid5(_NS, f"mock-draft-{i}") for i in range(3)]
STATUSES = (EmailDraftStatus.DRAFT, EmailDraftStatus.VALIDATED, EmailDraftStatus.SENT)
# Domaine réservé aux exemples (RFC 2606) : aucune adresse réelle.
MOCK_RECIPIENT = "contact@agence-exemple.example"


def _price(value) -> str:
    return f"CHF {value:,.0f}".replace(",", "'") if value is not None else "prix non communiqué"


def _where(prop: Property) -> str:
    return " ".join(part for part in (prop.postal_code, prop.city) if part) or "votre région"


def mock_text(index: int, prop: Property) -> str:
    title = prop.title or "votre bien"
    where = _where(prop)
    if index == 0:
        return (
            f"Objet : Votre annonce « {title} » à {where}\n\n"
            "Bonjour,\n\n"
            f"J'ai vu votre annonce pour le bien situé à {where}, "
            f"proposé à {_price(prop.price_chf)}. "
            "Je travaille avec plusieurs acheteurs qui cherchent précisément ce type de bien dans "
            "le secteur.\n\n"
            "Seriez-vous d'accord d'en discuter brièvement cette semaine ? Je peux me rendre "
            "disponible à l'heure qui vous convient.\n\n"
            "Avec mes meilleures salutations,\n[Votre nom]\n[Votre agence]"
        )
    if index == 1:
        return (
            f"Objet : Bien à {where} – acheteurs intéressés\n\n"
            "Bonjour,\n\n"
            f"Votre bien « {title} » a retenu mon attention. Plusieurs de mes clients recherchent "
            f"un objet comparable à {where} et disposent d'un financement validé.\n\n"
            "Si une collaboration vous intéresse, je vous propose un premier échange téléphonique, "
            "sans engagement.\n\n"
            "Meilleures salutations,\nClaire Martin\nImmo Martin Sàrl"
        )
    return (
        f"Objet : Suite à votre annonce à {where}\n\n"
        "Bonjour,\n\n"
        f"Je me permets de revenir vers vous au sujet de « {title} ». Je reste à votre disposition "
        "pour organiser une visite avec un acquéreur sérieux.\n\n"
        "Cordialement,\nClaire Martin\nImmo Martin Sàrl"
    )


async def pick_properties(session, count: int = 3) -> list[Property]:
    """Biens actifs de préférence avec prix et ville, les plus récents d'abord."""
    query = (
        select(Property)
        .where(Property.price_chf.is_not(None), Property.city.is_not(None))
        .order_by(Property.last_seen_at.desc(), Property.id)
        .limit(count)
    )
    props = list((await session.execute(query)).scalars().all())
    if len(props) < count:
        extra = select(Property).order_by(Property.last_seen_at.desc(), Property.id).limit(count)
        seen = {p.id for p in props}
        props += [p for p in (await session.execute(extra)).scalars() if p.id not in seen]
    return props[:count]


async def seed(session) -> list[EmailDraft]:
    await session.execute(delete(EmailDraft).where(EmailDraft.id.in_(MOCK_IDS)))
    props = await pick_properties(session)
    if not props:
        raise SystemExit("Aucun bien en base : lancez d'abord une collecte.")
    now = datetime.now(UTC)
    drafts = []
    for index, (draft_id, status, prop) in enumerate(zip(MOCK_IDS, STATUSES, props, strict=False)):
        sent = status == EmailDraftStatus.SENT
        drafts.append(
            EmailDraft(
                id=draft_id,
                property_id=prop.id,
                generated_text=mock_text(index, prop),
                status=status.value,
                created_at=now - timedelta(hours=3 - index),
                sent_at=now - timedelta(minutes=20) if sent else None,
                sent_to=MOCK_RECIPIENT if sent else None,
            )
        )
    session.add_all(drafts)
    await session.commit()
    return drafts


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--delete", action="store_true", help="Supprime les 3 faux brouillons.")
    args = parser.parse_args()
    async with AsyncSessionLocal() as session:
        if args.delete:
            result = await session.execute(delete(EmailDraft).where(EmailDraft.id.in_(MOCK_IDS)))
            await session.commit()
            print(f"{result.rowcount} faux brouillon(s) supprimé(s).")
            return 0
        drafts = await seed(session)
    for draft in drafts:
        print(f"{draft.status:<10} {draft.id}  bien {draft.property_id}")
    print("Ouvrez /prospection pour voir le rendu. Suppression : --delete")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
