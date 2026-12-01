"""Rafraîchissement quotidien de tous les biens déjà en base (Planificateur Windows).

Même logique que le bouton « Rafraîchir » de la page Propriétés (services/property_refresh.py),
appliquée en boucle : les biens sont relus par lots de 20, canton par canton, en commençant par
ceux vus le moins récemment. Chaque fiche Anibis est relue puis repasse par la chaîne habituelle
(historique, statut « Modifié », déduplication permissive).

Garde-fous (pas de scraping massif, pas de contournement) :
- une requête par seconde et une pause entre deux lots ;
- fiches de moins de 12 h reprises du cache (une relance après interruption ne refait rien) ;
- arrêt immédiat de tout le script si Anibis bloque (HTTP 403 / 429) ;
- refus de démarrer si une collecte est déjà en cours ;
- biens inactifs ou retirés ignorés (sauf --include-inactive), autres sources ignorées
  (Homegate / ImmoScout24 passent par Apify, sans relecture de fiche).

Le run apparaît dans la page Collectes (une ligne par canton).

    python3 scripts/daily_update.py                 # tous les biens actifs
    python3 scripts/daily_update.py --limit 100     # les 100 vus le moins récemment
    python3 scripts/daily_update.py --dry-run       # liste ce qui serait relu, sans réseau

Codes de sortie : 0 terminé, 1 terminé avec des fiches en échec ou arrêté (blocage),
2 non lancé (collecte déjà en cours).
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import selectinload

from immo_ne_collector.db import AsyncSessionLocal
from immo_ne_collector.models import DailyRun, Property, PropertyStatus
from immo_ne_collector.services.collection_jobs import running_collection
from immo_ne_collector.services.property_refresh import (
    MAX_REFRESH,
    REFRESHABLE_PREFIX,
    RefreshReport,
    refresh_properties,
)
from immo_ne_collector.services.run_diagnostics import explain_stop_reason, overall_status

ROOT = Path(__file__).resolve().parents[1]
CACHE_DIR = ROOT / "data" / "cache" / "html"
LOG_DIR = ROOT / "data" / "logs"
SKIPPED_STATUSES = (PropertyStatus.INACTIVE, PropertyStatus.REMOVED)
UNKNOWN_CANTON = "?"


@dataclass
class CantonTotals:
    canton: str
    planned: int = 0
    refreshed: int = 0
    changed: int = 0
    failed: int = 0
    unsupported: int = 0
    warnings: list[str] = field(default_factory=list)

    def add(self, report: RefreshReport) -> None:
        self.refreshed += report.refreshed
        self.changed += report.changed
        self.failed += report.failed
        self.unsupported += report.unsupported
        self.warnings += [w for w in report.warnings if w not in self.warnings]


@dataclass
class DailyUpdateResult:
    status: str = "SUCCESS"
    cantons: list[CantonTotals] = field(default_factory=list)
    stopped_reason: str | None = None
    busy: bool = False

    @property
    def refreshed(self) -> int:
        return sum(c.refreshed for c in self.cantons)

    @property
    def changed(self) -> int:
        return sum(c.changed for c in self.cantons)

    @property
    def failed(self) -> int:
        return sum(c.failed for c in self.cantons)


def _canton(prop: Property) -> str:
    return str((prop.raw_data or {}).get("detected_canton") or UNKNOWN_CANTON)


async def select_properties(
    *, include_inactive: bool = False, limit: int | None = None
) -> dict[str, list]:
    """Biens à relire (au moins une annonce Anibis), groupés par canton, les moins frais d'abord."""
    query = (
        select(Property)
        .options(selectinload(Property.listings))
        .order_by(Property.last_seen_at.asc().nulls_first(), Property.id)
    )
    if not include_inactive:
        query = query.where(Property.status.not_in([s.value for s in SKIPPED_STATUSES]))
    async with AsyncSessionLocal() as session:
        props = (await session.execute(query)).scalars().all()
    readable = [
        p for p in props if any(item.source.startswith(REFRESHABLE_PREFIX) for item in p.listings)
    ]
    if limit is not None:
        readable = readable[:limit]
    groups: dict[str, list] = {}
    for prop in readable:
        groups.setdefault(_canton(prop), []).append(prop.id)
    return dict(sorted(groups.items()))


def _detail(totals: CantonTotals, stopped_reason: str | None) -> dict:
    """Détail par canton au format de la page Collectes (cf. build_source_detail)."""
    issues = []
    if stopped_reason:
        message, hint = explain_stop_reason("anibis", stopped_reason)
        issues.append({"level": "error", "message": message, "hint": hint})
    if totals.failed:
        issues.append({
            "level": "warning",
            "message": f"{totals.failed} bien(s) dont la fiche n'a pas pu être relue.",
            "hint": "Annonce retirée ou fiche illisible : le bien garde ses valeurs précédentes.",
        })  # fmt: skip
    if stopped_reason:
        status = "FAIL"
    elif totals.failed:
        status = "WARNING"
    else:
        status = "PASS"
    return {
        "canton": totals.canton,
        "source": "anibis",
        "status": status,
        "pages_requested": 0,
        "pages_fetched": 0,
        "pages_from_cache": 0,
        "detected": totals.planned,
        "kept": totals.refreshed,
        "collected": totals.refreshed,
        "created": 0,
        "updated": totals.changed,
        "unchanged": totals.refreshed - totals.changed,
        "issues": issues[:20],
        "notes": [
            "Rafraîchissement quotidien (scripts/daily_update.py) : fiches Anibis relues.",
            f"prévus={totals.planned} relus={totals.refreshed} modifiés={totals.changed} "
            f"échecs={totals.failed}",
        ],
    }


async def _start_run() -> DailyRun:
    async with AsyncSessionLocal() as session:
        run = DailyRun(status="RUNNING", stats={"cantons": [], "via": "daily_update"})
        session.add(run)
        await session.commit()
        return run


async def _finish_run(run: DailyRun, result: DailyUpdateResult, options: dict) -> None:
    details = [
        _detail(c, result.stopped_reason if i == len(result.cantons) - 1 else None)
        for i, c in enumerate(result.cantons)
    ]
    async with AsyncSessionLocal() as session:
        row = await session.get(DailyRun, run.id)
        if row is None:
            return
        row.status = result.status
        row.finished_at = datetime.now(UTC)
        row.stats = {
            # Toujours non vide : la page Collectes masque les runs techniques imbriqués
            # (un par lot, créés par la persistance) derrière ce run global.
            "cantons": [c.canton for c in result.cantons] or ["—"],
            "sources": ["anibis"],
            "via": "daily_update",
            "detected": sum(c.planned for c in result.cantons),
            "collected": result.refreshed,
            "created": 0,
            "updated": result.changed,
            "unchanged": result.refreshed - result.changed,
            "source_warnings": sum(1 for d in details if d["status"] == "WARNING"),
            "source_failures": sum(1 for d in details if d["status"] == "FAIL"),
            "details": details,
            "options": options,
            "errors": [i["message"] for d in details for i in d["issues"]][:50],
        }
        await session.commit()


async def daily_update(
    *,
    include_inactive: bool = False,
    limit: int | None = None,
    dry_run: bool = False,
    record_run: bool = True,
    delay_seconds: float = 1.0,
    pause_between_batches: float = 2.0,
    cache_max_age_hours: float = 12.0,
    cache_dir: Path = CACHE_DIR,
    log: Callable[[str], None] = print,
    **refresh_kwargs,
) -> DailyUpdateResult:
    result = DailyUpdateResult()
    async with AsyncSessionLocal() as session:
        if await running_collection(session) is not None:
            log("Une collecte est déjà en cours : rafraîchissement non lancé, réessayez plus tard.")
            result.busy = True
            result.status = "SKIPPED"
            return result

    groups = await select_properties(include_inactive=include_inactive, limit=limit)
    total = sum(len(ids) for ids in groups.values())
    summary = ", ".join(f"{c} {len(ids)}" for c, ids in groups.items()) or "aucun"
    log(f"{total} bien(s) à relire ({summary}).")
    if dry_run:
        result.cantons = [CantonTotals(canton=c, planned=len(ids)) for c, ids in groups.items()]
        log("--dry-run : aucune fiche relue, rien n'est écrit.")
        return result

    options = {
        "include_inactive": include_inactive,
        "limit": limit,
        "cache_max_age_hours": cache_max_age_hours,
    }
    run = await _start_run() if record_run else None
    done = 0
    try:
        for canton, ids in groups.items():
            totals = CantonTotals(canton=canton, planned=len(ids))
            result.cantons.append(totals)
            for start in range(0, len(ids), MAX_REFRESH):
                chunk = ids[start : start + MAX_REFRESH]
                if done:
                    await asyncio.sleep(pause_between_batches)
                async with AsyncSessionLocal() as session:
                    report = await refresh_properties(
                        session, chunk,
                        delay_seconds=delay_seconds,
                        cache_max_age_hours=cache_max_age_hours,
                        cache_dir=cache_dir,
                        **refresh_kwargs,
                    )  # fmt: skip
                totals.add(report)
                done += len(chunk)
                log(
                    f"[{canton}] {done}/{total} : relus {report.refreshed}, "
                    f"modifiés {report.changed}, échecs {report.failed}"
                )
                if report.stopped_reason:
                    result.stopped_reason = report.stopped_reason
                    message, _hint = explain_stop_reason("anibis", report.stopped_reason)
                    log(f"ARRÊT : {message} Les biens restants seront relus au prochain passage.")
                    break
            if result.stopped_reason:
                break
    except BaseException as exc:
        result.status = "FAILED"
        if run is not None:
            await _finish_run(run, result, {**options, "error": str(exc)[:500]})
        raise

    result.status = overall_status(
        fatal=bool(result.stopped_reason) and result.refreshed == 0,
        failures=1 if result.stopped_reason else 0,
        warnings=1 if result.failed else 0,
        export_errors=0,
    )
    if run is not None:
        await _finish_run(run, result, options)
    log(
        f"Terminé ({result.status}) : {result.refreshed} bien(s) relu(s), "
        f"{result.changed} modifié(s), {result.failed} échec(s)."
    )
    return result


def _logger(log_path: Path) -> Callable[[str], None]:
    log_path.parent.mkdir(parents=True, exist_ok=True)

    def log(message: str) -> None:
        line = f"{datetime.now():%Y-%m-%d %H:%M:%S} {message}"
        print(line, flush=True)
        with log_path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")

    return log


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--limit", type=int, help="nombre maximal de biens (les moins frais)")
    parser.add_argument(
        "--include-inactive", action="store_true", help="relire aussi les biens inactifs / retirés"
    )
    parser.add_argument("--dry-run", action="store_true", help="liste sans relire ni écrire")
    parser.add_argument(
        "--delay", type=float, default=1.0, help="secondes entre deux fiches (1 minimum)"
    )
    parser.add_argument(
        "--cache-hours", type=float, default=12.0, help="âge maximal d'une fiche reprise du cache"
    )
    parser.add_argument("--no-record-run", action="store_true", help="pas de ligne dans Collectes")
    args = parser.parse_args(argv)
    if args.limit is not None and args.limit < 1:
        parser.error("--limit doit être au moins 1")
    args.delay = max(args.delay, 1.0)
    return args


async def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    log = _logger(LOG_DIR / f"daily_update_{datetime.now():%Y%m%d}.log")
    result = await daily_update(
        include_inactive=args.include_inactive,
        limit=args.limit,
        dry_run=args.dry_run,
        record_run=not args.no_record_run,
        delay_seconds=args.delay,
        cache_max_age_hours=args.cache_hours,
        log=log,
    )
    if result.busy:
        return 2
    return 1 if result.stopped_reason or result.failed else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
