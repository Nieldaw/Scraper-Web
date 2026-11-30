"""Collecte via un acteur Apify et enregistrement en base (source_listings → properties).

Exemples :
    python3 scripts/collect_apify_to_db.py --cantons NE --max-items 20
    python3 scripts/collect_apify_to_db.py --cantons NE,VD --max-items 10 --dry-run
    python3 scripts/collect_apify_to_db.py --cantons NE --from-json data/apify_ne.json  # sans API

La chaîne est celle des scrapers : normalisation, filtrage strict canton + vente, OCR facultatif
(OCR_ENABLED), puis persist_collection_batch (déduplication permissive). Chaque appel à l'acteur
est enregistré dans apify_usage (page « Coûts »).

Variables : APIFY_TOKEN (obligatoire sauf --from-json), APIFY_ACTOR_ID (facultatif).
Dépendance : pip install -e '.[apify]'.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from dotenv import load_dotenv

from immo_ne_collector.config import get_settings
from immo_ne_collector.db import AsyncSessionLocal
from immo_ne_collector.services.apify_import import (
    DEFAULT_SOURCE,
    MAX_ITEMS_CAP,
    ApifyImportReport,
    apify_usage_from_run,
    import_apify_items,
    run_dataset_id,
)
from immo_ne_collector.services.source_config import (
    ROMANDY_CANTONS,
    get_sale_source_urls,
    normalize_canton,
)


def _parse_cantons(value: str) -> list[str]:
    cantons = []
    for part in value.split(","):
        if not part.strip():
            continue
        canton = normalize_canton(part)
        if canton not in ROMANDY_CANTONS:
            raise argparse.ArgumentTypeError(
                f"Canton inconnu : {part} (attendus : {', '.join(ROMANDY_CANTONS)})"
            )
        cantons.append(canton)
    if not cantons:
        raise argparse.ArgumentTypeError("au moins un canton")
    return cantons


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawTextHelpFormatter
    )
    parser.add_argument(
        "--cantons", type=_parse_cantons, default=["NE"], help="ex. NE,VD (défaut NE)"
    )
    parser.add_argument(
        "--max-items", type=int, default=20, help=f"annonces par canton (1 à {MAX_ITEMS_CAP})"
    )
    parser.add_argument("--actor", default=None, help="ID de l'acteur (défaut : APIFY_ACTOR_ID)")
    parser.add_argument(
        "--source", default=DEFAULT_SOURCE, help=f"nom de source (défaut {DEFAULT_SOURCE})"
    )
    parser.add_argument(
        "--from-json", type=Path, default=None,
        help="importe un export JSON de dataset Apify au lieu d'appeler l'API (un seul canton)",
    )  # fmt: skip
    parser.add_argument(
        "--dry-run", action="store_true",
        help="normalise et filtre sans écrire les annonces (le coût Apify reste enregistré)",
    )  # fmt: skip
    args = parser.parse_args(argv)
    if not 1 <= args.max_items <= MAX_ITEMS_CAP:
        parser.error(f"--max-items doit être entre 1 et {MAX_ITEMS_CAP}")
    if args.from_json and len(args.cantons) != 1:
        parser.error("--from-json : indiquez un seul canton (--cantons NE)")
    return args


def _print_report(report: ApifyImportReport, dry_run: bool) -> None:
    print(
        f"[{report.canton}] reçus={report.received} sans_url={report.without_url} "
        f"hors_canton={report.excluded_canton} non_vente={report.excluded_not_sale} "
        f"retenus={report.kept}"
    )
    if dry_run:
        print(f"[{report.canton}] --dry-run : rien n'a été écrit.")
    elif report.persistence:
        p = report.persistence
        print(
            f"[{report.canton}] créés={p.created_count} mis_à_jour={p.updated_count} "
            f"inchangés={p.unchanged_count} adresses_OCR={report.ocr_addresses}"
        )
    for error in report.errors:
        print(f"[{report.canton}] ERREUR : {error}", file=sys.stderr)


def _load_json_items(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("items", [])
    if not isinstance(data, list):
        raise SystemExit(f"{path} : liste d'items JSON attendue")
    return [item for item in data if isinstance(item, dict)]


def _call_actor(client, actor_id: str, canton: str, max_items: int):
    urls = [cfg.url for cfg in get_sale_source_urls(source="homegate", canton=canton)]
    run_input = {
        "startUrls": [{"url": url} for url in urls],
        "maxItems": max_items,
        "offer": "sale",
    }
    print(f"[{canton}] lancement de l'acteur {actor_id} ({len(urls)} URL, {max_items} max)…")
    return client.actor(actor_id).call(run_input=run_input)


async def _record_usage(run, actor_id: str) -> None:
    async with AsyncSessionLocal() as session:
        session.add(apify_usage_from_run(run, actor_id))
        await session.commit()


async def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = _parse_args(argv)
    settings = get_settings()
    failures = 0

    if args.from_json:
        items = _load_json_items(args.from_json)
        report = await import_apify_items(
            items, canton=args.cantons[0], source=args.source,
            max_items=args.max_items, dry_run=args.dry_run,
        )  # fmt: skip
        _print_report(report, args.dry_run)
        return 1 if report.errors else 0

    if not settings.apify_token:
        print("APIFY_TOKEN manquant (environnement ou .env).", file=sys.stderr)
        return 2
    try:
        from apify_client import ApifyClient
    except ImportError:
        print("apify-client absent : pip install -e '.[apify]'", file=sys.stderr)
        return 2

    client = ApifyClient(settings.apify_token)
    actor_id = args.actor or settings.apify_actor_id
    for canton in args.cantons:
        try:
            run = await asyncio.to_thread(_call_actor, client, actor_id, canton, args.max_items)
        except Exception as exc:
            print(f"[{canton}] échec de l'appel Apify : {exc}", file=sys.stderr)
            failures += 1
            continue
        if run is None:
            print(f"[{canton}] l'acteur n'a renvoyé aucun run.", file=sys.stderr)
            failures += 1
            continue
        await _record_usage(run, actor_id)  # même en --dry-run : l'appel a été facturé
        dataset_id = run_dataset_id(run)
        if not dataset_id:
            print(f"[{canton}] pas de dataset dans le run.", file=sys.stderr)
            failures += 1
            continue
        items = await asyncio.to_thread(
            lambda ds=dataset_id: list(client.dataset(ds).iterate_items(limit=args.max_items))
        )
        report = await import_apify_items(
            items, canton=canton, source=args.source,
            max_items=args.max_items, dry_run=args.dry_run,
        )  # fmt: skip
        _print_report(report, args.dry_run)
        failures += bool(report.errors)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
