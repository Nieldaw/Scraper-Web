"""Statistiques de marché calculées depuis la base (page /analysis, route /api/analytics)."""

from datetime import datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from immo_ne_collector.models import Property
from immo_ne_collector.services.source_config import ROMANDY_CANTONS

LOCAL_TZ = ZoneInfo("Europe/Zurich")
DEFAULT_CANTON = "NE"
MAX_MONTHS = 24
# Garde-fous : une surface ou un prix aberrant (terrain, faute de saisie) fausserait la moyenne.
MIN_AREA_M2 = 10
MIN_PRICE_CHF = 10_000


def month_starts(months: int, now: datetime | None = None) -> list[datetime]:
    """Les `months` derniers débuts de mois (heure locale), du plus ancien au mois courant."""
    now = (now or datetime.now(LOCAL_TZ)).astimezone(LOCAL_TZ)
    year, month = now.year, now.month
    out: list[datetime] = []
    for _ in range(months):
        out.append(datetime(year, month, 1, tzinfo=LOCAL_TZ))
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return out[::-1]


async def price_per_m2_trend(
    session: AsyncSession,
    canton: str = DEFAULT_CANTON,
    months: int = 6,
    now: datetime | None = None,
) -> dict:
    """Prix moyen au m² par mois, pour les biens vus pour la première fois ce mois-là.

    Un mois sans bien exploitable donne `null` (le graphique laisse un trou plutôt qu'un 0).
    """
    canton = canton.strip().upper()
    starts = month_starts(months, now)
    bucket = func.date_trunc("month", func.timezone("Europe/Zurich", Property.first_seen_at))
    ppm2 = Property.price_chf / Property.living_area_m2
    rows = (
        await session.execute(
            select(bucket.label("m"), func.avg(ppm2), func.count())
            .where(
                func.upper(Property.raw_data["detected_canton"].astext) == canton,
                Property.price_chf >= MIN_PRICE_CHF,
                Property.living_area_m2 >= MIN_AREA_M2,
                Property.first_seen_at >= starts[0],
            )
            .group_by("m")
        )
    ).all()
    by_month = {(r[0].year, r[0].month): (float(r[1]), int(r[2])) for r in rows}
    points = []
    for s in starts:
        avg, count = by_month.get((s.year, s.month), (None, 0))
        points.append(
            {
                "month": f"{s.year}-{s.month:02d}",
                "avg_price_per_m2": round(avg) if avg is not None else None,
                "count": count,
            }
        )
    return {"canton": canton, "months": months, "points": points}


async def new_by_canton(
    session: AsyncSession, months: int = 6, now: datetime | None = None
) -> dict:
    """Nombre de biens vus pour la première fois depuis `months` mois, par canton romand."""
    since = month_starts(months, now)[0]
    canton = func.upper(Property.raw_data["detected_canton"].astext)
    rows = (
        await session.execute(
            select(canton, func.count())
            .where(Property.first_seen_at >= since, canton.in_(ROMANDY_CANTONS))
            .group_by(canton)
        )
    ).all()
    counts = {r[0]: int(r[1]) for r in rows}
    return {
        "months": months,
        "items": [{"canton": c, "count": counts.get(c, 0)} for c in ROMANDY_CANTONS],
    }


TYPE_LABELS = (("appartement", "Appartement"), ("maison", "Maison"), ("terrain", "Terrain"))


async def type_breakdown(session: AsyncSession) -> dict:
    """Répartition par type de bien sur toute la base ; le reste (immeuble, inconnu) = « Autre »."""
    ptype = func.lower(func.coalesce(Property.property_type, ""))
    rows = (await session.execute(select(ptype, func.count()).group_by(ptype))).all()
    counts = {r[0]: int(r[1]) for r in rows}
    known = {key: counts.pop(key, 0) for key, _ in TYPE_LABELS}
    items = [{"type": label, "count": known[key]} for key, label in TYPE_LABELS]
    items.append({"type": "Autre", "count": sum(counts.values())})
    return {"total": sum(i["count"] for i in items), "items": items}


async def build_analytics(session: AsyncSession, canton: str, months: int) -> dict:
    """Charge utile complète de /api/analytics (les autres graphiques s'y ajouteront)."""
    return {
        "cantons": list(ROMANDY_CANTONS),
        "price_per_m2": await price_per_m2_trend(session, canton, months),
        "new_by_canton": await new_by_canton(session, months),
        "types": await type_breakdown(session),
    }
