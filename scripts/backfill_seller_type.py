"""Renseigne le type de vendeur (agence / particulier) des biens déjà en base, sans réseau.

Pour chaque annonce Anibis, relit la fiche déjà présente dans ``data/cache/html/`` (aucune
requête) et ajoute à ``raw_data`` de l'annonce et de son bien : ``seller_type``, ``seller_name``
et, pour une agence, ``agency_name``. Aucune ligne d'historique n'est créée : ce n'est pas un
changement de l'annonce, seulement une information qui n'était pas encore lue.

    python3 scripts/backfill_seller_type.py            # écrit en base
    python3 scripts/backfill_seller_type.py --dry-run  # compte seulement

Les nouvelles collectes renseignent ces champs d'elles-mêmes (services/anibis_enrichment.py).
"""

from __future__ import annotations

import argparse
import asyncio
from collections import Counter
from pathlib import Path

from sqlalchemy import select

from immo_ne_collector.db import AsyncSessionLocal
from immo_ne_collector.models import Property, SourceListing
from immo_ne_collector.scrapers.anibis_detail import AnibisDetailParseError, parse_anibis_detail
from immo_ne_collector.services.anibis_enrichment import find_cached_detail, seller_fields
from immo_ne_collector.services.seller import seller_kind

CACHE_DIR = Path("data/cache/html")


async def backfill(*, cache_dir: Path = CACHE_DIR, dry_run: bool = False) -> Counter:
    counts: Counter = Counter()
    async with AsyncSessionLocal() as session:
        listings = (
            (
                await session.execute(
                    select(SourceListing).where(SourceListing.source.like("anibis%"))
                )
            )
            .scalars()
            .all()
        )
        for listing in listings:
            path = find_cached_detail(listing.url, cache_dir, max_age_hours=float("inf"))
            if path is None:
                counts["sans_fiche_en_cache"] += 1
                continue
            try:
                detail = parse_anibis_detail(path.read_text(encoding="utf-8", errors="replace"))
            except AnibisDetailParseError:
                counts["fiche_illisible"] += 1
                continue
            fields = seller_fields(detail.seller_type, detail.seller_name)
            if not fields:
                counts["vendeur_absent_de_la_fiche"] += 1
                continue
            listing.raw_data = {**(listing.raw_data or {}), **fields}
            if listing.property_id is not None:
                prop = await session.get(Property, listing.property_id)
                if prop is not None:
                    prop.raw_data = {**(prop.raw_data or {}), **fields}
                    counts[seller_kind(prop.raw_data)] += 1
        if dry_run:
            await session.rollback()
        else:
            await session.commit()
    return counts


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument("--dry-run", action="store_true", help="compte sans rien écrire")
    parser.add_argument("--cache-dir", type=Path, default=CACHE_DIR)
    args = parser.parse_args()
    counts = asyncio.run(backfill(cache_dir=args.cache_dir, dry_run=args.dry_run))
    labels = {"agency": "agence", "private": "particulier", "unknown": "inconnu"}
    for key, value in sorted(counts.items()):
        print(f"{labels.get(key, key)} : {value}")
    if args.dry_run:
        print("--dry-run : rien n'a été écrit.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
