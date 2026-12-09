"""Pages HTML (Jinja2 + HTMX) : tableau de bord, propriétés, mandats."""

import csv
import io
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Annotated
from urllib.parse import parse_qsl, urlencode
from uuid import UUID

from fastapi import (
    APIRouter,
    BackgroundTasks,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    UploadFile,
)
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates
from jinja2 import pass_context
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from immo_ne_collector.api.routes import mandate_create_to_criteria, property_to_out
from immo_ne_collector.config import display_name, get_settings
from immo_ne_collector.db import get_session
from immo_ne_collector.models import DailyRun, Property
from immo_ne_collector.schemas import SearchMandateCreate
from immo_ne_collector.services import (
    email_generation,
    email_sending,
    mandate_alerts,
    merges,
    notifications,
    telegram,
)
from immo_ne_collector.services import prospection as drafts_service
from immo_ne_collector.services.amenities import extract_amenities
from immo_ne_collector.services.apify_costs import LOCAL_TZ, format_usd, load_costs_overview
from immo_ne_collector.services.apify_platforms import platform_label
from immo_ne_collector.services.app_settings import get_app_settings, save_app_settings
from immo_ne_collector.services.chat import MAX_QUESTION_CHARS
from immo_ne_collector.services.collection_jobs import (
    DISABLED_SOURCES,
    ENABLED_SOURCES,
    MAX_DETAILS_UI,
    MAX_LISTINGS_UI,
    MAX_PAGES_UI,
    SOURCE_NOTES,
    CollectionBusyError,
    validate_request,
)
from immo_ne_collector.services.duplicates import (
    DEFAULT_THRESHOLD,
    MAX_PAIRS,
    REASON_LABELS,
    THRESHOLDS,
    find_duplicate_pairs,
    ignore_pair,
    list_ignored_pairs,
    restore_pair,
)
from immo_ne_collector.services.exports import EXPORT_HEADERS, property_to_export_row
from immo_ne_collector.services.filter_options import (
    PRICE_STEPS,
    ROOM_STEPS,
    load_filter_options,
    with_current_option,
)
from immo_ne_collector.services.html_import import (
    IMPORT_SOURCES,
    HtmlImportError,
    import_html_page,
)
from immo_ne_collector.services.images import extract_image_urls
from immo_ne_collector.services.mandates import (
    apply_search_mandate,
    count_matching_properties,
    create_search_mandate,
    list_search_mandates,
    prefill_from_property,
)
from immo_ne_collector.services.property_history import (
    FIELD_LABELS,
    extract_agency_name,
    format_chf,
    list_history,
    price_change,
)
from immo_ne_collector.services.property_queries import (
    MAX_PAGE_SIZE,
    RECENT_HOURS,
    SORT_LABELS,
    SORTS,
    TOOLTIPS,
    PropertyFilters,
    count_by_status,
    filtered_query,
    get_property,
    search_properties,
    sitn_status_label,
    status_display,
)
from immo_ne_collector.services.property_refresh import MAX_REFRESH, refresh_properties
from immo_ne_collector.services.run_diagnostics import top_level_runs
from immo_ne_collector.services.scraping_manager import (
    APIFY_SOURCES,
    apify_problem,
    collection_in_progress,
    launch_collection,
)
from immo_ne_collector.services.seller import seller_kind
from immo_ne_collector.services.source_config import ROMANDY_CANTONS
from immo_ne_collector.web.security import csrf_input, csrf_token_for

BASE_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=BASE_DIR / "templates")


def is_recent(first_seen_at: datetime | None) -> bool:
    """Badge « Nouveau » : première collecte il y a moins de RECENT_HOURS heures."""
    if first_seen_at is None:
        return False
    if first_seen_at.tzinfo is None:
        first_seen_at = first_seen_at.replace(tzinfo=UTC)
    return datetime.now(UTC) - first_seen_at < timedelta(hours=RECENT_HOURS)


STATIC_DIR = BASE_DIR / "static"


def asset(path: str) -> str:
    """URL d'un fichier statique avec sa date de modification : un navigateur ne garde jamais
    une ancienne version en cache (cause d'un bouton de thème « sans effet »)."""
    try:
        version = int((STATIC_DIR / path).stat().st_mtime)
    except OSError:
        version = 0
    return f"/static/{path}?v={version}"


BRAND_DIR = STATIC_DIR / "brand"
THEMES = ("light", "dark")
# Fichiers de favicon/<thème>/ reconnus : (attribut rel, fichier, attributs en plus).
FAVICON_FILES = (
    ("icon", "favicon.ico", {"sizes": "any"}),
    ("icon", "favicon-32x32.png", {"type": "image/png", "sizes": "32x32"}),
    ("icon", "favicon-16x16.png", {"type": "image/png", "sizes": "16x16"}),
    ("apple-touch-icon", "apple-touch-icon.png", {"sizes": "180x180"}),
    ("manifest", "site.webmanifest", {}),
)


def _brand_file(relative: str) -> str | None:
    return asset(f"brand/{relative}") if (BRAND_DIR / relative).is_file() else None


def app_logo_url(logo: str | None) -> str | None:
    """URL du logo (fichier de web/static/brand/), ou None : icône par défaut."""
    name = Path(logo or "").name  # jamais de chemin : seulement un fichier du dossier brand
    return _brand_file(name) if name else None


def theme_logos() -> dict[str, str] | None:
    """Logos par thème (brand/logo-light.svg, brand/logo-dark.svg) ; un seul sert aux deux."""
    found = {t: _brand_file(f"logo-{t}.svg") for t in THEMES}
    if not any(found.values()):
        return None
    return {t: found[t] or found["dark" if t == "light" else "light"] for t in THEMES}


def theme_brand() -> dict[str, dict[str, str]] | None:
    """Monogramme + logo texte par thème : {"monogram": {light, dark}, "wordmark": {…}}.

    Les PNG recadrés de brand/nav/ sont préférés (marges transparentes retirées, taille barre) ;
    à défaut ceux de brand/. Sans paire complète monogramme + texte : None (repli sur le SVG).
    """
    def find(stem: str, theme: str) -> str | None:
        name = f"{stem}-{theme}.png"
        return _brand_file(f"nav/{name}") or _brand_file(name)

    brand = {
        key: {t: find(stem, t) for t in THEMES}
        for key, stem in (("monogram", "monogram"), ("wordmark", "logo"))
    }
    if not all(url for urls in brand.values() for url in urls.values()):
        return None
    return brand


def theme_favicons() -> list[dict]:
    """Balises <link> d'icônes avec une URL par thème (brand/favicon/light|dark/…).

    La page choisit l'URL du thème actif (script de base.html) et la change à chaque bascule.
    """
    links = []
    for rel, name, extra in FAVICON_FILES:
        urls = {t: _brand_file(f"favicon/{t}/{name}") for t in THEMES}
        if not any(urls.values()):
            continue
        light = urls["light"] or urls["dark"]
        dark = urls["dark"] or urls["light"]
        links.append({"rel": rel, "light": light, "dark": dark, "attrs": extra})
    return links


@pass_context
def _csrf_input(ctx):
    """``{{ csrf_input() }}`` : champ caché du jeton CSRF, dans chaque formulaire POST."""
    return csrf_input(ctx["request"])


@pass_context
def _csrf_token(ctx):
    return csrf_token_for(ctx["request"])


@pass_context
def _current_user(ctx):
    return getattr(ctx["request"].state, "user", None)


_settings = get_settings()
templates.env.globals.update(
    csrf_input=_csrf_input, csrf_token=_csrf_token, current_user=_current_user,
    app_name=display_name(_settings),
    app_logo_url=app_logo_url(_settings.app_logo),
    theme_logos=theme_logos(),
    theme_brand=theme_brand(),
    chat_max_chars=MAX_QUESTION_CHARS,
    theme_favicons=theme_favicons(),
    status_fr=status_display, TIPS=TOOLTIPS, LOCAL_TZ=LOCAL_TZ, is_recent=is_recent, asset=asset,
    price_change=price_change, format_chf=format_chf,
)

router = APIRouter(include_in_schema=False)
SessionDep = Annotated[AsyncSession, Depends(get_session)]

STATUS_TABS = (
    ("all", "Tous"),
    ("new", "Nouveaux"),
    ("modified", "Modifiés"),
    ("inactive", "Plus disponible"),
)
PAGE_SIZE = 24


def _render(request: Request, name: str, active: str, *, status_code: int = 200, **context):
    return templates.TemplateResponse(
        request, name, {"active": active, **context}, status_code=status_code
    )


def _opt_float(value: str | None) -> float | None:
    if value is None or not value.strip():
        return None
    try:
        return float(value.replace("'", "").replace(" ", "").replace(",", "."))
    except ValueError:
        return None


def _num_str(value: float | None) -> str:
    """Nombre normalisé pour comparer à la valeur d'une option de liste (« 300000 », « 4.5 »)."""
    return "" if value is None else f"{value:g}" if value < 1e6 else f"{value:.0f}"


def _csv_list(value: str | list[str] | None) -> list[str]:
    """Accepte une liste de champs répétés (cases/listes) ou du texte séparé par des virgules."""
    items = [value] if isinstance(value, str) else list(value or [])
    return [part.strip() for item in items for part in item.split(",") if part.strip()]


@router.get("/", response_class=HTMLResponse)
async def dashboard(request: Request, session: SessionDep):
    stats = await count_by_status(session)
    recent, _ = await search_properties(session, PropertyFilters(status="new"), page_size=8)
    recent_runs = (
        (await session.execute(select(DailyRun).order_by(DailyRun.started_at.desc()).limit(20)))
        .scalars()
        .all()
    )
    visible_runs = top_level_runs(list(recent_runs))
    last_run = visible_runs[0] if visible_runs else None
    return _render(
        request,
        "dashboard.html",
        "dashboard",
        stats=stats,
        recent=[property_to_out(r) for r in recent],
        last_run=last_run,
    )


@router.get("/properties", response_class=HTMLResponse)
async def properties_page(
    request: Request,
    session: SessionDep,
    q: str | None = None,
    status: Annotated[str, Query(pattern="^(all|new|modified|inactive)$")] = "all",
    city: str | None = None,
    canton: str | None = None,
    property_type: str | None = None,
    min_price: str | None = None,
    max_price: str | None = None,
    min_rooms: str | None = None,
    unprocessed: str | None = None,
    agency: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str, Query(pattern=f"^({'|'.join(SORTS)})$")] = "recent",
    page: Annotated[int, Query(ge=1)] = 1,
    done: Annotated[str | None, Query(pattern="^(processed|unprocessed|refresh)$")] = None,
    n: Annotated[int, Query(ge=0)] = 0,
    changed: Annotated[int, Query(ge=0)] = 0,
    unsupported: Annotated[int, Query(ge=0)] = 0,
    failed: Annotated[int, Query(ge=0)] = 0,
    over: Annotated[int, Query(ge=0)] = 0,
    blocked: Annotated[str | None, Query(max_length=20)] = None,
):
    filters = PropertyFilters(
        q=q,
        status=status,
        city=city,
        canton=canton,
        property_type=property_type,
        min_price=_opt_float(min_price),
        max_price=_opt_float(max_price),
        min_rooms=_opt_float(min_rooms),
        unprocessed=bool(unprocessed),
        agency=agency,
        sort=sort,
    )
    # Requête HTMX (filtre/pagination) : on ne renvoie que la grille.
    is_fragment = (
        request.headers.get("HX-Request") == "true" and request.headers.get("HX-Boosted") != "true"
    )
    rows, total = await search_properties(session, filters, page=page, page_size=PAGE_SIZE)
    context = {
        "items": [property_to_out(r) for r in rows],
        "total": total,
        "page": page,
        "pages": max(1, -(-total // PAGE_SIZE)),
        "filters": {
            "q": q or "",
            "status": status,
            "city": city or "",
            "canton": canton or "",
            "property_type": property_type or "",
            "min_price": _num_str(filters.min_price),
            "max_price": _num_str(filters.max_price),
            "min_rooms": _num_str(filters.min_rooms),
            "unprocessed": "1" if unprocessed else "",
            "agency": agency or "",
            "sort": sort,
        },
        "status_tabs": STATUS_TABS,
        "sort_labels": SORT_LABELS,
        "max_refresh": MAX_REFRESH,
        "bulk_result": {
            "done": done, "n": n, "changed": changed, "unsupported": unsupported,
            "failed": failed, "over": over, "blocked": blocked,
        }
        if done
        else None,
    }
    if not is_fragment:
        options = await load_filter_options(session)
        context.update(
            options=options,
            cities=with_current_option(options.cities, city or None),
            min_price_steps=with_current_option(list(PRICE_STEPS), filters.min_price),
            max_price_steps=with_current_option(list(PRICE_STEPS), filters.max_price),
            room_steps=with_current_option(list(ROOM_STEPS), filters.min_rooms),
            agencies=with_current_option(list(options.agencies), agency or None),
        )
    context["qs"] = urlencode({k: v for k, v in context["filters"].items() if v})
    if is_fragment:
        return _render(request, "_property_grid.html", "properties", **context)
    return _render(request, "properties.html", "properties", **context)


# Paramètres de filtre conservés après une action groupée (retour sur la même liste).
_LIST_PARAMS = (
    "q", "status", "city", "canton", "property_type", "min_price", "max_price", "min_rooms",
    "unprocessed", "agency", "sort", "page",
)  # fmt: skip
EXPORT_MAX_ROWS = 5000


def _list_qs(raw: str) -> dict[str, str]:
    return {k: v for k, v in parse_qsl(raw or "") if k in _LIST_PARAMS and v}


@router.get("/properties/export.csv")
async def export_properties_csv(
    session: SessionDep,
    q: str | None = None,
    status: Annotated[str, Query(pattern="^(all|new|modified|inactive)$")] = "all",
    city: str | None = None,
    canton: str | None = None,
    property_type: str | None = None,
    min_price: str | None = None,
    max_price: str | None = None,
    min_rooms: str | None = None,
    unprocessed: str | None = None,
    agency: Annotated[str | None, Query(max_length=200)] = None,
    sort: Annotated[str, Query(pattern=f"^({'|'.join(SORTS)})$")] = "recent",
):
    """Biens correspondant aux filtres de la page, toutes pages confondues (format MASTER).

    Point-virgule + BOM UTF-8 : s'ouvre tel quel dans Excel (réglages suisses / français).
    """
    filters = PropertyFilters(
        q=q, status=status, city=city, canton=canton, property_type=property_type,
        min_price=_opt_float(min_price), max_price=_opt_float(max_price),
        min_rooms=_opt_float(min_rooms), unprocessed=bool(unprocessed), agency=agency, sort=sort,
    )  # fmt: skip
    query = filtered_query(filters).options(selectinload(Property.listings)).limit(EXPORT_MAX_ROWS)
    rows = (await session.execute(query)).scalars().all()
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=EXPORT_HEADERS, delimiter=";")
    writer.writeheader()
    writer.writerows(property_to_export_row(row) for row in rows)
    stamp = datetime.now(LOCAL_TZ).strftime("%Y%m%d-%H%M")
    # Canton dans le nom du fichier (« proprietes_NE_… ») ; seulement un code connu.
    code = (canton or "").strip().upper()
    prefix = f"proprietes_{code}" if code in ROMANDY_CANTONS else "proprietes"
    return Response(
        "\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{prefix}_{stamp}.csv"'},
    )


@router.post("/properties/bulk")
async def properties_bulk(
    session: SessionDep,
    action: Annotated[str, Form(pattern="^(processed|unprocessed|refresh)$")],
    ids: Annotated[list[UUID], Form()] = [],  # noqa: B006 (valeur par défaut de FastAPI)
    back: Annotated[str, Form(max_length=2000)] = "",
):
    """Action groupée sur les biens cochés, puis retour à la même liste (filtres conservés)."""
    query = _list_qs(back)
    ids = list(dict.fromkeys(ids))
    if action == "refresh":
        report = await refresh_properties(session, ids)
        query.update(
            done="refresh", n=report.refreshed, changed=report.changed,
            unsupported=report.unsupported, failed=report.failed, over=report.over_cap,
        )  # fmt: skip
        if report.stopped_reason:
            query["blocked"] = report.stopped_reason
    else:
        result = await session.execute(
            update(Property)
            .where(Property.id.in_(ids))
            .values(is_processed=action == "processed")
            .execution_options(synchronize_session=False)
        )
        await session.commit()
        query.update(done=action, n=result.rowcount if ids else 0)
    return RedirectResponse(f"/properties?{urlencode(query)}", status_code=303)


@router.get("/properties/{property_id}", response_class=HTMLResponse)
async def property_detail(property_id: UUID, request: Request, session: SessionDep):
    row = await get_property(session, property_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Bien introuvable")
    listings = sorted(row.listings, key=lambda item: item.last_seen_at, reverse=True)
    return _render(
        request,
        "property_detail.html",
        "properties",
        item=property_to_out(row),
        listings=listings,
        sitn_url=row.sitn_url,
        history=await list_history(session, property_id),
        description=next((l.description for l in listings if l.description and l.description.strip()), None),
        amenities=extract_amenities(row.title, *(l.description for l in listings)),
        gallery=extract_image_urls(row.raw_data) or [],
        agency=extract_agency_name(row.raw_data),
        seller_kind=seller_kind(row.raw_data),
        sitn_label=sitn_status_label(row.sitn_status),
        map_query=", ".join(p for p in (row.postal_code, row.city) if p),
        listing_agencies={str(l.id): extract_agency_name(l.raw_data) for l in listings},
        field_labels=FIELD_LABELS,
        notes=row.notes or "",
        notes_updated_at=row.notes_updated_at,
        notes_saved=request.query_params.get("notes") == "saved",
        notes_max=NOTES_MAX_CHARS,
    )


NOTES_MAX_CHARS = 10_000


@router.post("/properties/{property_id}/notes")
async def save_notes(
    property_id: UUID,
    session: SessionDep,
    notes: Annotated[str, Form(max_length=NOTES_MAX_CHARS)] = "",
):
    """Enregistre les notes libres du bien (texte vide = notes effacées)."""
    row = await get_property(session, property_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Bien introuvable")
    cleaned = notes.replace("\r\n", "\n").strip()
    if cleaned != (row.notes or ""):
        row.notes = cleaned or None
        row.notes_updated_at = datetime.now(UTC) if cleaned else None
        await session.commit()
    return RedirectResponse(f"/properties/{property_id}?notes=saved#notes", status_code=303)


@router.post("/properties/{property_id}/processed")
async def toggle_processed(
    property_id: UUID, session: SessionDep, processed: Annotated[str, Form()] = "1"
):
    row = await get_property(session, property_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Bien introuvable")
    row.is_processed = processed == "1"
    await session.commit()
    return RedirectResponse(f"/properties/{property_id}", status_code=303)


@router.post("/properties/{property_id}/email")
async def generate_email(property_id: UUID, session: SessionDep, background: BackgroundTasks):
    """Lance la génération d'un brouillon pour ce bien, puis ouvre /prospection."""
    if await get_property(session, property_id) is None:
        raise HTTPException(status_code=404, detail="Bien introuvable")
    if not email_generation.get_api_key():
        return RedirectResponse("/prospection?notice=no_key", status_code=303)
    background.add_task(email_generation.generate_draft_for_property, property_id)
    return RedirectResponse("/prospection?notice=generating", status_code=303)


@router.get("/mandates", response_class=HTMLResponse)
async def mandates_page(
    request: Request,
    session: SessionDep,
    selected: UUID | None = None,
    from_property: UUID | None = None,
):
    mandates = await list_search_mandates(session)
    form: dict[str, str] = {}
    if from_property is not None:
        source_row = await get_property(session, from_property)
        if source_row is not None:
            form = prefill_from_property(source_row)
    selected_mandate = next((m for m in mandates if m.id == selected), None)
    matches: list | None = None
    matches_total = 0
    if selected_mandate is not None:
        result = await apply_search_mandate(session, mandate_id=selected_mandate.id)
        matches_total = len(result.matches)
        ids = [m.property_id for m in result.matches][:MAX_PAGE_SIZE]
        rows = (
            (await session.execute(select(Property).where(Property.id.in_(ids)))).scalars().all()
            if ids
            else []
        )
        order = {pid: i for i, pid in enumerate(ids)}
        matches = [property_to_out(r) for r in sorted(rows, key=lambda r: order[r.id])]
    options = await load_filter_options(session)
    form_cities = _csv_list(form.get("cities"))
    return _render(
        request,
        "mandates.html",
        "mandates",
        options=options,
        # une ville préremplie absente de la liste reste sélectionnable
        cities=sorted({*options.cities, *form_cities}, key=str.lower),
        selected_cities={c.lower() for c in form_cities},
        selected_types={t.lower() for t in _csv_list(form.get("property_types"))},
        sliders=_sliders(options, form),
        mandates=mandates,
        form=form,
        selected=selected_mandate,
        matches=matches,
        matches_total=matches_total,
    )


def _sliders(options, form: dict[str, str]) -> list[dict]:
    """Description des trois curseurs doubles ; les bornes englobent les valeurs préremplies."""
    specs = (
        ("price", "Prix", "min_price_chf", "max_price_chf", options.price, " CHF"),
        ("rooms", "Pièces", "min_rooms", "max_rooms", options.rooms, ""),
        ("area", "Surface", "min_living_area_m2", "max_living_area_m2", options.area, " m²"),
    )
    result = []
    for key, label, min_name, max_name, bounds, unit in specs:
        lo, hi = _opt_float(form.get(min_name)), _opt_float(form.get(max_name))
        bounds = bounds.including(lo, hi)
        result.append(
            {
                "key": key,
                "label": label,
                "unit": unit,
                "min_name": min_name,
                "max_name": max_name,
                "low": bounds.low,
                "high": bounds.high,
                "step": bounds.step,
                "min_value": bounds.low if lo is None else lo,
                "max_value": bounds.high if hi is None else hi,
            }
        )
    return result


def _criteria_from_form(
    *,
    cities: list[str] | str | None,
    property_types: list[str] | str | None,
    min_price_chf: str | None,
    max_price_chf: str | None,
    min_rooms: str | None,
    max_rooms: str | None,
    min_living_area_m2: str | None,
    max_living_area_m2: str | None,
    only_active: str | None,
):
    return mandate_create_to_criteria(
        SearchMandateCreate(
            name="aperçu",
            cities=_csv_list(cities),
            property_types=_csv_list(property_types),
            min_price_chf=_opt_float(min_price_chf),
            max_price_chf=_opt_float(max_price_chf),
            min_rooms=_opt_float(min_rooms),
            max_rooms=_opt_float(max_rooms),
            min_living_area_m2=_opt_float(min_living_area_m2),
            max_living_area_m2=_opt_float(max_living_area_m2),
            only_active=only_active is not None,
        )
    )


@router.get("/mandates/preview", response_class=HTMLResponse)
async def mandate_preview(
    session: SessionDep,
    cities: Annotated[list[str] | None, Query()] = None,
    property_types: Annotated[list[str] | None, Query()] = None,
    min_price_chf: str | None = None,
    max_price_chf: str | None = None,
    min_rooms: str | None = None,
    max_rooms: str | None = None,
    min_living_area_m2: str | None = None,
    max_living_area_m2: str | None = None,
    only_active: str | None = None,
):
    """Fragment HTMX : nombre de biens correspondant aux critères saisis (mis à jour en direct)."""
    criteria = _criteria_from_form(
        cities=cities,
        property_types=property_types,
        min_price_chf=min_price_chf,
        max_price_chf=max_price_chf,
        min_rooms=min_rooms,
        max_rooms=max_rooms,
        min_living_area_m2=min_living_area_m2,
        max_living_area_m2=max_living_area_m2,
        only_active=only_active,
    )
    total = await count_matching_properties(session, criteria)
    plural = "s" if total > 1 else ""
    return HTMLResponse(
        f'<strong id="match-count" data-count="{total}">{total} bien{plural} correspond'
        f'{"ent" if total > 1 else ""} actuellement</strong>'
    )


@router.post("/mandates")
async def create_mandate_form(
    session: SessionDep,
    name: Annotated[str, Form()],
    cities: Annotated[list[str] | None, Form()] = None,
    property_types: Annotated[list[str] | None, Form()] = None,
    min_price_chf: Annotated[str | None, Form()] = None,
    max_price_chf: Annotated[str | None, Form()] = None,
    min_rooms: Annotated[str | None, Form()] = None,
    max_rooms: Annotated[str | None, Form()] = None,
    min_living_area_m2: Annotated[str | None, Form()] = None,
    max_living_area_m2: Annotated[str | None, Form()] = None,
    only_active: Annotated[str | None, Form()] = None,
):
    if not name.strip():
        raise HTTPException(status_code=422, detail="Le nom du mandat est obligatoire")
    payload = SearchMandateCreate(
        name=name.strip(),
        cities=_csv_list(cities),
        property_types=_csv_list(property_types),
        min_price_chf=_opt_float(min_price_chf),
        max_price_chf=_opt_float(max_price_chf),
        min_rooms=_opt_float(min_rooms),
        max_rooms=_opt_float(max_rooms),
        min_living_area_m2=_opt_float(min_living_area_m2),
        max_living_area_m2=_opt_float(max_living_area_m2),
        only_active=only_active is not None,
    )
    mandate = await create_search_mandate(session, criteria=mandate_create_to_criteria(payload))
    return RedirectResponse(f"/mandates?selected={mandate.id}", status_code=303)


def _duration(run: DailyRun) -> str | None:
    if run.finished_at is None:
        return None
    seconds = int((run.finished_at - run.started_at).total_seconds())
    return f"{seconds // 60} min {seconds % 60:02d} s" if seconds >= 60 else f"{seconds} s"


def _run_issues(run: DailyRun) -> tuple[int, int]:
    """(erreurs, avertissements) comptés dans les détails ; repli sur les anciens runs."""
    stats = run.stats or {}
    details = stats.get("details")
    if details is None:
        return len(stats.get("errors") or []) + (1 if run.error else 0), int(
            stats.get("source_warnings") or 0
        )
    levels = [i["level"] for d in details for i in d.get("issues", [])]
    return levels.count("error") + (1 if run.error else 0), levels.count("warning")


@router.get("/runs", response_class=HTMLResponse)
async def runs_page(request: Request, session: SessionDep, launched: int = 0):
    runs = top_level_runs(
        list(
            (
                await session.execute(
                    select(DailyRun).order_by(DailyRun.started_at.desc()).limit(150)
                )
            )
            .scalars()
            .all()
        )
    )[:50]
    rows = []
    for run in runs:
        errors, warnings = _run_issues(run)
        rows.append(
            {
                "run": run,
                "stats": run.stats or {},
                "duration": _duration(run),
                "errors": errors,
                "warnings": warnings,
            }
        )
    return _render(
        request,
        "runs.html",
        "runs",
        rows=rows,
        is_running=await collection_in_progress(session),
        launched=bool(launched),
        source_labels=ENABLED_SOURCES,
    )


def _settings_context(*, values: dict | None = None, error: str | None = None) -> dict:
    problem = apify_problem()
    return {
        "enabled_sources": ENABLED_SOURCES,
        "disabled_sources": DISABLED_SOURCES,
        "cantons": ROMANDY_CANTONS,
        "limits": {
            "pages": MAX_PAGES_UI,
            "listings": MAX_LISTINGS_UI,
            "details": MAX_DETAILS_UI,
        },
        "source_notes": SOURCE_NOTES,
        "apify_problem": problem,
        "apify_sources": APIFY_SOURCES,
        "values": values
        or {
            # Toutes les sources cochées par défaut ; celles d'Apify seulement s'il est prêt.
            "sources": [s for s in ENABLED_SOURCES if not (problem and s in APIFY_SOURCES)],
            "cantons": ["NE"],
            "max_pages": str(MAX_PAGES_UI),
            "max_listings": "",
            "enrich_details": True,
            "max_details": "30",
        },
        "error": error,
        "import_sources": IMPORT_SOURCES,
        "import_result": None,
        "import_error": None,
    }


@router.get("/settings", response_class=HTMLResponse)
async def settings_page(request: Request, session: SessionDep):
    return _render(
        request,
        "settings.html",
        "settings",
        running=await collection_in_progress(session),
        **_settings_context(),
    )


@router.post("/settings")
async def settings_launch(request: Request, session: SessionDep):
    form = await request.form()
    values = {
        "sources": form.getlist("sources"),
        "cantons": form.getlist("cantons"),
        "max_pages": str(form.get("max_pages") or ""),
        "max_listings": str(form.get("max_listings") or ""),
        "enrich_details": form.get("enrich_details") is not None,
        "max_details": str(form.get("max_details") or ""),
    }
    error: str | None = None
    try:
        collection = validate_request(**values)
        await launch_collection(collection)
        return RedirectResponse("/runs?launched=1", status_code=303)
    except ValueError as exc:
        error = str(exc)
    except CollectionBusyError as exc:
        error = f"{exc} Attendez qu'elle se termine (page Collectes)."
    except OSError as exc:
        error = f"Impossible de démarrer la collecte : {exc}"
    return _render(
        request,
        "settings.html",
        "settings",
        status_code=422,
        running=await collection_in_progress(session),
        **_settings_context(values=values, error=error),
    )


@router.post("/settings/import")
async def settings_import(
    request: Request,
    session: SessionDep,
    html_file: Annotated[UploadFile, File()],
    source: Annotated[str, Form()] = "homegate",
    canton: Annotated[str, Form()] = "all",
):
    context = _settings_context()
    status_code = 200
    try:
        content = await html_file.read()
        context["import_result"] = await import_html_page(
            source=source, canton=canton, content=content
        )
    except HtmlImportError as exc:
        context["import_error"] = str(exc)
        status_code = 422
    return _render(
        request,
        "settings.html",
        "settings",
        status_code=status_code,
        running=await collection_in_progress(session),
        **context,
    )


@router.get("/prospection", response_class=HTMLResponse)
async def prospection_page(
    request: Request,
    session: SessionDep,
    status: Annotated[str, Query(pattern="^(all|draft|validated|sent)$")] = "all",
    notice: Annotated[
        str | None, Query(pattern="^(generating|no_key|sent|send_error)$")
    ] = None,
    code: Annotated[str | None, Query(max_length=40)] = None,
    detail: Annotated[str | None, Query(max_length=300)] = None,
):
    drafts = await drafts_service.list_drafts(session, status)
    send_error = None
    if notice == "send_error":
        send_error = detail or email_sending.SEND_ERRORS.get(code or "", "Envoi impossible.")
    return _render(
        request,
        "prospection.html",
        "prospection",
        drafts=drafts,
        send_error=send_error,
        smtp_ready=email_sending.smtp_config_from_settings() is not None,
        agency_emails={d.id: email_sending.agency_email_for_property(d.property) for d in drafts},
        placeholders={
            d.id: bool(email_sending.find_placeholders(d.generated_text)) for d in drafts
        },
        counts=await drafts_service.count_by_status(session),
        tabs=drafts_service.STATUS_TABS,
        status=status,
        notice=notice,
        labels=drafts_service.STATUS_LABELS,
        transitions=drafts_service.ALLOWED_TRANSITIONS,
    )


@router.post("/prospection/{draft_id}/status")
async def prospection_set_status(
    draft_id: UUID,
    session: SessionDep,
    status: Annotated[str, Form()],
    back: Annotated[str, Form()] = "all",
):
    try:
        draft = await drafts_service.set_draft_status(session, draft_id, status)
    except drafts_service.InvalidTransition as exc:
        raise HTTPException(
            status_code=409, detail=f"Changement de statut impossible ({exc})"
        ) from exc
    if draft is None:
        raise HTTPException(status_code=404, detail="Brouillon introuvable")
    target = back if back in drafts_service.STATUS_LABELS else "all"
    return RedirectResponse(f"/prospection?status={target}", status_code=303)


@router.post("/prospection/{draft_id}/send")
async def prospection_send(
    draft_id: UUID,
    session: SessionDep,
    recipient: Annotated[str, Form(max_length=320)],
    back: Annotated[str, Form()] = "all",
):
    """Envoie par SMTP un brouillon validé, au destinataire confirmé dans le formulaire."""
    target = back if back in drafts_service.STATUS_LABELS else "all"
    try:
        draft = await email_sending.send_draft(session, draft_id, recipient)
    except email_sending.SendError as exc:
        query = {"status": target, "notice": "send_error", "code": exc.code}
        if exc.detail:
            query["detail"] = exc.detail[:300]
        return RedirectResponse(f"/prospection?{urlencode(query)}", status_code=303)
    if draft is None:
        raise HTTPException(status_code=404, detail="Brouillon introuvable")
    return RedirectResponse(f"/prospection?status={target}&notice=sent", status_code=303)


ACCOUNT_MESSAGES = {
    "saved": "Préférences enregistrées.",
    "test_sent": "E-mail de test envoyé à {to}.",
    "error_test_sent": "Alerte d'erreur de test envoyée à {to}.",
    "telegram_sent": "Message de test envoyé sur Telegram.",
}


@router.get("/account", response_class=HTMLResponse)
async def account_page(
    request: Request,
    session: SessionDep,
    done: str | None = None,
    to: str | None = None,
    error: str | None = None,
):
    """Profil local et état des services connectés (lecture seule, aucun secret affiché)."""
    settings = get_settings()
    smtp = email_sending.smtp_config_from_settings(settings)
    has_key = bool(email_generation.get_api_key())
    apify = apify_problem()
    tg = telegram.telegram_config_from_settings(settings)
    services = [
        {
            "name": "Anthropic (brouillons d'e-mails)",
            "ok": has_key,
            "detail": "Clé API présente." if has_key else "ANTHROPIC_API_KEY absente du .env.",
        },
        {
            "name": "Apify (Homegate, ImmoScout24)",
            "ok": apify is None,
            "detail": f"Prêt, acteur {settings.apify_actor_id}."
            if apify is None
            else apify[:1].upper() + apify[1:] + ".",
        },
        {
            "name": "Envoi d'e-mails (SMTP)",
            "ok": smtp is not None,
            "detail": f"Expéditeur {smtp.sender} via {smtp.host}:{smtp.port}."
            if smtp
            else "SMTP_HOST ou SMTP_FROM absent du .env : bouton « Envoyer » désactivé.",
        },
        {
            "name": "Telegram (alertes de mandats)",
            "ok": tg is not None,
            "detail": "Bot configuré : alerte dès qu'un nouveau bien correspond à un mandat actif."
            if tg
            else "TELEGRAM_BOT_TOKEN ou TELEGRAM_CHAT_ID absent du .env.",
        },
        {
            "name": "Carte (geo.admin.ch)",
            "ok": settings.geocoding_enabled,
            "detail": "Activée (NPA et localité uniquement)."
            if settings.geocoding_enabled
            else "Désactivée (GEOCODING_ENABLED=false).",
        },
        {
            "name": "OCR des photos",
            "ok": settings.ocr_enabled,
            "detail": "Activé." if settings.ocr_enabled else "Désactivé (OCR_ENABLED=false).",
        },
    ]
    prefs = await get_app_settings(session)
    message = ACCOUNT_MESSAGES.get(done or "", "").format(to=to or "")
    return _render(
        request, "account.html", "account",
        services=services, prefs=prefs, smtp_ready=smtp is not None,
        telegram_ready=tg is not None, error_email=notifications.error_recipient(),
        message=message or None, error=error,
    )  # fmt: skip


@router.post("/account/preferences")
async def account_preferences(
    request: Request,
    session: SessionDep,
    collect_time: Annotated[str, Form()] = "",
    notification_email: Annotated[str, Form()] = "",
):
    try:
        await save_app_settings(
            session, collect_time=collect_time, notification_email=notification_email
        )
    except ValueError as exc:
        await session.rollback()
        return RedirectResponse(f"/account?{urlencode({'error': str(exc)})}", status_code=303)
    return RedirectResponse("/account?done=saved", status_code=303)


@router.post("/account/test-email")
async def account_test_email(session: SessionDep):
    try:
        to = await notifications.send_test_email(session)
    except email_sending.SendError as exc:
        return RedirectResponse(f"/account?{urlencode({'error': str(exc)})}", status_code=303)
    query = urlencode({"done": "test_sent", "to": to})
    return RedirectResponse(f"/account?{query}", status_code=303)


@router.post("/account/test-error-email")
async def account_test_error_email():
    try:
        to = await notifications.send_test_error_email()
    except email_sending.SendError as exc:
        return RedirectResponse(f"/account?{urlencode({'error': str(exc)})}", status_code=303)
    query = urlencode({"done": "error_test_sent", "to": to})
    return RedirectResponse(f"/account?{query}", status_code=303)


@router.post("/account/test-telegram")
async def account_test_telegram():
    try:
        await mandate_alerts.send_test_message()
    except telegram.TelegramError as exc:
        return RedirectResponse(f"/account?{urlencode({'error': str(exc)})}", status_code=303)
    return RedirectResponse("/account?done=telegram_sent", status_code=303)


@router.get("/doublons", response_class=HTMLResponse)
async def duplicates_page(
    request: Request,
    session: SessionDep,
    seuil: Annotated[int, Query(ge=0, le=100)] = DEFAULT_THRESHOLD,
    done: str | None = None,
    error: str | None = None,
):
    threshold = seuil if seuil in THRESHOLDS else DEFAULT_THRESHOLD
    pairs, total = await find_duplicate_pairs(session, threshold=threshold)
    last = await merges.last_merge(session)
    ignored = await list_ignored_pairs(session)
    return _render(
        request,
        "doublons.html",
        "properties",
        pairs=[
            {
                "score": pair.score,
                "reasons": [REASON_LABELS.get(r, r) for r in pair.reasons],
                "items": [property_to_out(pair.first), property_to_out(pair.second)],
            }
            for pair in pairs
        ],
        total=total,
        threshold=threshold,
        thresholds=THRESHOLDS,
        max_pairs=MAX_PAIRS,
        last_merge=last,
        ignored=[
            {"id": item.id, "score": item.score, "items": [item.first, item.second]}
            for item in ignored
        ],
        done=done if done in ("merged", "undone", "ignored", "restored") else None,
        error=error,
        tz=LOCAL_TZ,
    )


@router.post("/doublons/fusionner")
async def duplicates_merge(
    session: SessionDep,
    keep: Annotated[UUID, Form()],
    merge: Annotated[UUID, Form()],
    score: Annotated[int | None, Form()] = None,
    seuil: Annotated[int, Form()] = DEFAULT_THRESHOLD,
):
    """Fusion manuelle : `merge` est absorbé par `keep` (annulable)."""
    query = {"seuil": seuil}
    try:
        await merges.merge_properties(session, keep, merge, score=score)
        query["done"] = "merged"
    except merges.MergeError as exc:
        await session.rollback()
        query["error"] = str(exc)
    return RedirectResponse(f"/doublons?{urlencode(query)}", status_code=303)


@router.post("/doublons/ignorer")
async def duplicates_ignore(
    session: SessionDep,
    first: Annotated[UUID, Form()],
    second: Annotated[UUID, Form()],
    score: Annotated[int | None, Form()] = None,
    seuil: Annotated[int, Form()] = DEFAULT_THRESHOLD,
):
    """« Ignorer cette paire » : elle ne sera plus proposée (réversible avec « Rétablir »)."""
    query = {"seuil": seuil}
    try:
        await ignore_pair(session, first, second, score=score)
        query["done"] = "ignored"
    except ValueError as exc:
        await session.rollback()
        query["error"] = str(exc)
    return RedirectResponse(f"/doublons?{urlencode(query)}", status_code=303)


@router.post("/doublons/retablir")
async def duplicates_restore(
    session: SessionDep,
    ignored_id: Annotated[UUID, Form()],
    seuil: Annotated[int, Form()] = DEFAULT_THRESHOLD,
):
    await restore_pair(session, ignored_id)
    query = urlencode({"seuil": seuil, "done": "restored"})
    return RedirectResponse(f"/doublons?{query}", status_code=303)


@router.post("/doublons/annuler")
async def duplicates_undo(
    session: SessionDep, seuil: Annotated[int, Form()] = DEFAULT_THRESHOLD
):
    query = {"seuil": seuil}
    try:
        await merges.undo_last_merge(session)
        query["done"] = "undone"
    except merges.MergeError as exc:
        await session.rollback()
        query["error"] = str(exc)
    return RedirectResponse(f"/doublons?{urlencode(query)}", status_code=303)


@router.get("/costs", response_class=HTMLResponse)
async def costs_page(request: Request, session: SessionDep):
    overview = await load_costs_overview(session)
    return _render(
        request,
        "costs.html",
        "costs",
        overview=overview,
        usd=format_usd,
        tz=LOCAL_TZ,
        platform_label=platform_label,
    )


@router.get("/analysis", response_class=HTMLResponse)
async def analysis_page(request: Request):
    # Page sans requête SQL : les graphiques chargent /api/analytics depuis le navigateur.
    return _render(request, "analysis.html", "analysis", cantons=ROMANDY_CANTONS)


@router.get("/chat", include_in_schema=False)
async def chat_redirect():
    # L'assistant est un panneau flottant présent sur toutes les pages : l'ancienne URL l'ouvre.
    return RedirectResponse("/#chat", status_code=307)
