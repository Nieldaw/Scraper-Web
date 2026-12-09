"""Collecte via un acteur Apify et enregistrement en base (source_listings → properties).

Exemples :
    python3 scripts/collect_apify_to_db.py --cantons NE --max-items 20
    python3 scripts/collect_apify_to_db.py --cantons NE,VD --max-items 10 --dry-run
    python3 scripts/collect_apify_to_db.py --cantons NE --from-json data/apify_ne.json  # sans API
    python3 scripts/collect_apify_to_db.py --platform immoscout --cantons NE --record-run

--platform choisit le site (homegate, immoscout, comparis, immobilier_ch, properstar) : acteur,
URL de départ, format d'entrée et nom de source (<platform>_apify),
voir services/apify_platforms.py.
--record-run inscrit l'exécution dans daily_runs (page
« Collectes ») : c'est ainsi que le lance services/scraping_manager.py.

La chaîne est celle des scrapers : normalisation, filtrage strict canton + vente, OCR facultatif
(OCR_ENABLED), puis persist_collection_batch (déduplication permissive). Chaque appel à l'acteur
est enregistré dans apify_usage (page « Coûts »).

Variables : APIFY_TOKEN (obligatoire sauf --from-json), APIFY_ACTOR_ID (Homegate/ImmoScout24),
APIFY_COMPARIS_ACTOR_ID, APIFY_IMMOBILIER_CH_ACTOR_ID (facultatives).
Dépendance : pip install -e '.[apify]'.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from dotenv import load_dotenv

from immo_ne_collector.config import get_settings
from immo_ne_collector.db import AsyncSessionLocal
from immo_ne_collector.models import DailyRun
from immo_ne_collector.services.apify_import import (
    MAX_ITEMS_CAP,
    ApifyImportReport,
    apify_usage_from_run,
    import_apify_items,
    refresh_run_cost,
    run_dataset_id,
)
from immo_ne_collector.services.apify_platforms import PLATFORMS as PLATFORM_REGISTRY
from immo_ne_collector.services.apify_platforms import ApifyPlatform
from immo_ne_collector.services.run_diagnostics import overall_status
from immo_ne_collector.services.source_config import ROMANDY_CANTONS, normalize_canton

PLATFORMS = tuple(PLATFORM_REGISTRY)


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
    parser.add_argument(
        "--actor", default=None, help="ID de l'acteur (défaut : celui de la plateforme)"
    )
    parser.add_argument(
        "--platform", choices=PLATFORMS, default="homegate",
        help="site visé : " + ", ".join(PLATFORMS) + " (défaut : homegate)",
    )  # fmt: skip
    parser.add_argument(
        "--source", default=None, help="nom de source (défaut : <platform>_apify)"
    )
    parser.add_argument(
        "--record-run", action="store_true",
        help="inscrit l'exécution dans daily_runs (visible dans la page Collectes)",
    )  # fmt: skip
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
    args.source = args.source or f"{args.platform}_apify"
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


def _call_actor(client, actor_id: str, canton: str, max_items: int, platform: str = "homegate"):
    run_input = PLATFORM_REGISTRY[platform].run_input(canton, max_items)
    count = len(run_input.get("startUrls") or [])
    print(f"[{canton}] lancement de l'acteur {actor_id} ({count} URL, {max_items} max)…")
    return client.actor(actor_id).call(run_input=run_input)


def _detail(
    platform: str, canton: str, _max_items: int, report: ApifyImportReport | None, error: str | None
) -> dict:
    """Détail par canton au format de la page Collectes (cf. build_source_detail)."""
    issues = [{"level": "error", "message": e, "hint": None} for e in [error] if e]
    if report is not None:
        issues += [{"level": "error", "message": e, "hint": None} for e in report.errors]
    p = report.persistence if report is not None else None
    notes = ["Collecte via Apify (service payant, coût dans la page « Coûts Apify »)."]
    if report is not None:
        notes.append(
            f"reçues={report.received} hors_canton={report.excluded_canton} "
            f"non_vente={report.excluded_not_sale} sans_url={report.without_url}"
        )
    return {
        "canton": canton,
        "source": platform,
        "status": "FAIL" if issues else "PASS",
        "pages_requested": 0,
        "pages_fetched": 0,
        "pages_from_cache": 0,
        "detected": report.received if report else 0,
        "kept": report.kept if report else 0,
        "collected": report.kept if report else 0,
        "created": p.created_count if p else 0,
        "updated": p.updated_count if p else 0,
        "unchanged": p.unchanged_count if p else 0,
        "issues": issues[:20],
        "notes": notes,
    }


async def _start_run() -> DailyRun:
    async with AsyncSessionLocal() as session:
        run = DailyRun(status="RUNNING", stats={})
        session.add(run)
        await session.commit()
        return run


async def _finish_run(run: DailyRun, args: argparse.Namespace, details: list[dict]) -> None:
    failures = sum(1 for d in details if d["status"] == "FAIL")
    status = overall_status(
        fatal=bool(details) and failures == len(details),
        failures=failures,
        warnings=0,
        export_errors=0,
    )
    async with AsyncSessionLocal() as session:
        row = await session.get(DailyRun, run.id)
        if row is None:
            return
        row.status = status
        row.finished_at = datetime.now(UTC)
        row.stats = {
            "cantons": args.cantons,
            "sources": [args.platform],
            "via": "apify",
            "detected": sum(d["detected"] for d in details),
            "collected": sum(d["collected"] for d in details),
            "created": sum(d["created"] for d in details),
            "updated": sum(d["updated"] for d in details),
            "unchanged": sum(d["unchanged"] for d in details),
            "source_warnings": 0,
            "source_failures": failures,
            "details": details,
            "options": {"max_items": args.max_items, "dry_run": args.dry_run},
            "errors": [i["message"] for d in details for i in d["issues"]][:50],
        }
        await session.commit()


async def _record_usage(run, actor_id: str, platform: str, items: int | None) -> None:
    async with AsyncSessionLocal() as session:
        session.add(apify_usage_from_run(run, actor_id, platform=platform, items=items))
        await session.commit()


async def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    args = _parse_args(argv)
    settings = get_settings()

    platform: ApifyPlatform = PLATFORM_REGISTRY[args.platform]
    if platform.note:
        print(f"[{platform.label}] {platform.note}")

    if args.from_json:
        items = _load_json_items(args.from_json)
        report = await import_apify_items(
            items, canton=args.cantons[0], source=args.source,
            max_items=args.max_items, dry_run=args.dry_run, assume_sale=platform.assume_sale,
        )  # fmt: skip
        _print_report(report, args.dry_run)
        return 1 if report.errors else 0

    run_row = await _start_run() if args.record_run else None
    details: list[dict] = []

    def fail(canton: str, message: str, report: ApifyImportReport | None = None) -> None:
        print(f"[{canton}] {message}", file=sys.stderr)
        details.append(_detail(args.platform, canton, args.max_items, report, message))

    problem = None
    if not settings.apify_token:
        problem = "APIFY_TOKEN manquant (environnement ou .env)."
    else:
        try:
            from apify_client import ApifyClient
        except ImportError:
            problem = "apify-client absent : pip install -e '.[apify]'"
    if problem:
        for canton in args.cantons:
            fail(canton, problem)
        if run_row is not None:
            await _finish_run(run_row, args, details)
        return 2

    client = ApifyClient(settings.apify_token)
    actor_id = args.actor or platform.actor_id(settings.apify_actor_id)
    for canton in args.cantons:
        try:
            run = await asyncio.to_thread(
                _call_actor, client, actor_id, canton, args.max_items, args.platform
            )
        except Exception as exc:
            fail(canton, f"échec de l'appel Apify : {exc}")
            continue
        if run is None:
            fail(canton, "l'acteur n'a renvoyé aucun run.")
            continue
        # Coût définitif : relu quelques secondes après la fin (sinon sous-estimé sur /costs).
        run = await asyncio.to_thread(refresh_run_cost, client, run)
        # Coût enregistré dans tous les cas, même en --dry-run : l'appel a été facturé.
        dataset_id = run_dataset_id(run)
        if not dataset_id:
            await _record_usage(run, actor_id, args.platform, None)
            fail(canton, "pas de dataset dans le run.")
            continue
        try:
            items = await asyncio.to_thread(
                lambda ds=dataset_id: list(client.dataset(ds).iterate_items(limit=args.max_items))
            )
        except Exception as exc:
            await _record_usage(run, actor_id, args.platform, None)
            fail(canton, f"lecture du dataset impossible : {exc}")
            continue
        await _record_usage(run, actor_id, args.platform, len(items))
        report = await import_apify_items(
            items, canton=canton, source=args.source,
            max_items=args.max_items, dry_run=args.dry_run, assume_sale=platform.assume_sale,
        )  # fmt: skip
        _print_report(report, args.dry_run)
        details.append(_detail(args.platform, canton, args.max_items, report, None))

    if run_row is not None:
        await _finish_run(run_row, args, details)
    return 1 if any(d["status"] == "FAIL" for d in details) else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
