# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with this repository.

## Project

Immo NE Collector: collects public real-estate sale listings (originally Neuchâtel only, now configured for all Romandie cantons GE/VD/NE/JU/FR/VS), normalizes them, deduplicates permissively, stores them in PostgreSQL, and exports CSV/API views for a prospector. Docs and README are in French; `docs/` holds the spec (`02_architecture_technique.md`, `05_data_contract.md`, `10_sources_status.md` are the most useful).

## Commands

```bash
pip install -e '.[dev]'          # Python 3.11–3.13
docker compose up -d db          # PostgreSQL 16 (make db-up); schema bootstrapped from scripts/init_db.sql
make run                         # uvicorn immo_ne_collector.main:app --reload
make test                        # pytest -q
make lint                        # ruff check src tests (line-length 100)
make format                      # ruff format + ruff check --fix
pytest tests/test_deduplication.py::test_name -q   # single test
pytest -m "not db" -q            # skip tests needing PostgreSQL
```

Tests marked `@pytest.mark.db` run on a dedicated database (`<DATABASE_URL db>_test`, e.g. `immo_ne_test`, or `TEST_DATABASE_URL`): `tests/conftest.py` redirects `DATABASE_URL` before importing the app, creates that DB and recreates its schema each session, and TRUNCATEs the tables before/after each test — it refuses to run unless the DB name ends with `_test`. The development DB is never touched. pytest runs with `asyncio_mode = "auto"`. conftest sets `AUTH_ENABLED=false` (login + CSRF off) and a fixed `SESSION_SECRET`; `tests/test_auth_csrf.py` turns security back on with `monkeypatch.setattr(get_settings(), "auth_enabled", True)`.

Collection and export are driven by CLI scripts in `scripts/` (not Typer entry points), run as `python3 scripts/<name>.py`:
- `collect_sale_by_canton.py --list-config --sources anibis,lookmove,...` – main per-canton collector
- `collect_anibis_sale_ne.py [--max-listings N] [--skip-fetch --cache-path data/cache/html/X.html]`
- `parse_cached_{anibis,lookmove,homegate,immoscout}_to_db.py` – parse cached HTML into the DB offline
- `audit_sale_collection.py --all-romandie --sources anibis,lookmove --max-pages 3 --use-cache` – PASS/WARNING/FAIL audit
- `export_csv.py`, `summarize_quality_report.py`, `run_mandate.py`
- `collect_apify_to_db.py [--platform homegate|immoscout|comparis|immobilier_ch] --cantons NE --max-items 20 [--from-json F] [--dry-run] [--record-run]` – Apify actor → same normalize/filter/persist chain (`services/apify_import.py`); per-site actor, start URLs and input format in `services/apify_platforms.py` (`APIFY_ACTOR_ID`, `APIFY_COMPARIS_ACTOR_ID`, `APIFY_IMMOBILIER_CH_ACTOR_ID`); cost logged in `apify_usage` with `platform` + `items` (migration 0013) so `/costs` compares sites (cost per listing); Comparis items are nested page state (`ad`, `basicInfo`…, URL in `ad.SharingUrl`), flattened by `services/comparis_items.py` before the generic mapper (only the agency name is kept, ~90 KB of UI translations dropped); `--record-run` writes a `daily_runs` row
- `generate_emails.py` – Anthropic-generated drafts in `email_drafts`
- `backfill_seller_type.py [--dry-run]` – fills `raw_data.seller_type`/`seller_name`/`agency_name` from cached Anibis detail pages (agency/private/unknown badge, `services/seller.py`)
- `daily_update.py [--limit N] [--dry-run] [--include-inactive]` – nightly refresh of every active property with an Anibis listing (`property_refresh.refresh_properties` in batches of 20, per canton, stalest first, 1 req/s, stops everything on 403/429, refuses to start while a run is RUNNING); records a `daily_runs` row (`stats.via="daily_update"`). Run automatically by the in-app scheduler right after the scheduled collection (`CollectionRequest.refresh_after`, extra step in `scraping_manager.build_steps`); `mise_a_jour_quotidienne.bat` is for manual runs only (no Windows scheduled task)
- `build_package.py` (`make package`) – builds `dist/immo-collector.zip` **from HEAD** (`git ls-tree`/`git show`), never the working tree, so uncommitted local experiments (FlareSolverr, `*.bak` with tokens) never ship; `--working-tree` for the old behavior
- `create_user.py EMAIL [--name N] [--admin] [--reset-password] [--disable|--enable]`, `--list` – agent accounts (password typed via getpass, never as an argument); the first (admin) account is created on `/setup`, open only while no account exists
- `seed_mock_drafts.py [--delete]` – 3 hand-written mock drafts (one per status) to preview /prospection without an API key

Outputs go to `data/exports/` (global) and `data/exports/by_canton/<CANTON>/` (master, nouveaux, modifies, inactifs, ventes, locations, deduplication_report, quality_report). HTML is cached in `data/cache/html/`.

## Architecture

Pipeline (all under `src/immo_ne_collector/`):

1. **`scrapers/`** – each source subclasses `BaseScraper` (`base.py`) and yields `RawListing` (pydantic, `extra="forbid"`, raw string fields like `price_raw`). `collect_safe()` wraps collection with `safety.py` (rate limiter, page caps, stop-on-block). `http_fetcher.py` is plain httpx; per-source helpers live in `*_utils.py`. Sources: anibis, lookmove, realadvisor, immostreet, dreamo, urbanhome, aclado, homegate, immoscout, comparis (all selectable in the UI; `services/scraping_manager.py` runs anibis/lookmove/realadvisor/immostreet/dreamo/urbanhome/aclado natively (`NATIVE_SOURCES`, also the daily scheduled set) via `jobs/daily_collect` and homegate/immoscout through `scripts/collect_apify_to_db.py --platform …`, since their direct access is blocked and must not be circumvented). v5 native sources (`realadvisor.py`, `immostreet.py`, `immobilier_ch.py`) fetch through `polite_fetch.py`: honest UA, robots.txt checked per URL (`robots.py`), stop on anti-bot challenge — RealAdvisor reads only page 1 of 3 paths per canton (`?page=` and `/api/listings` are robots-disallowed); Immostreet (SMG satellite, same listings as Homegate/ImmoScout24, stores the canonical homegate/immoscout URL) paginates with `?pageNum=N`; Lot 2 (`dreamo.py`, `urbanhome.py`, `aclado.py`) also go through `polite_fetch.py`, with a jittered per-source `RateLimiter` (1×–1.75× `--delay-seconds`): Dreamo paginates with `?page=N` (its AJAX `/fr/a/` pagination is robots-disallowed), Urbanhome uses `/suchen/kaufen/wohnen/<canton>?page=N`, Aclado (commercial) reads `sitemap.xml` once per run, keeps French sale URLs whose leading locality is in the canton (`npa_cantons.romandy_cantons_for_locality_prefix`, table `ROMANDY_LOCALITIES`), then parses each detail page's JSON-LD (≤ 20 per canton); newhome and acheter_louer are Cloudflare-blocked (config disabled); immobilier_ch is WAF-blocked (parser kept for manual HTML import) and comparis is DataDome-blocked (config disabled), immobilier_ch and newhome shown as unavailable on /settings; comparis is selectable there but collected through Apify (`APIFY_SOURCES`). `mock*.py` and `example_static.py` are for dev/tests.
2. **`services/normalization.py`** – `RawListing` → `NormalizedListing` (price, surface, rooms, commune, canton detection).
3. **`services/collection.py`** – `collect_and_normalize(scraper)` → `CollectionBatch`.
4. **`services/persistence.py`** – `persist_collection_batch` upserts `source_listings`, finds a matching `Property` via `services/deduplication.py` (`decide_property_match`, RapidFuzz scoring), and updates `properties` (visibility/status via `statuses.py`: new/modified/inactive after `INACTIVE_AFTER_DAYS`, etc.).
5. **`services/exports.py`, `quality.py`, `quality_summary.py`, `mandates.py`** – CSV views (MASTER/NOUVEAUX/MODIFIES/INACTIFS), data-quality reports, saved search mandates.
   `duplicates.py` lists probable duplicate property pairs (same locality, `score_pair` ≥ 80 %) for the `/doublons` page; `merges.py` merges a pair **only on user click** (moves listings/history/drafts to the kept property, deletes the other, full JSON snapshot in `merge_history`) and `undo_last_merge()` restores it with the same id. "Ignorer cette paire" stores the ordered pair in `ignored_duplicates` (FK cascade), excluded from suggestions; "Rétablir" deletes it.
   `app_settings.py` (single-row `app_settings`: `collect_time`, `notification_email`, edited on `/account`), `scheduler.py` (background loop started by the FastAPI `lifespan` in `main.py`, `SCHEDULER_ENABLED`; launches a native-only all-Romandie collection once a day at `collect_time`, Europe/Zurich, followed by `scripts/daily_update.py`), `notifications.py` (smtplib summary of new properties per canton sent to `notification_email` after each scraping-manager collection, cantons in the subject; never to sellers), plus `notify_collection_errors` (FAILED/PARTIAL runs or a manager crash → e-mail to `ERROR_NOTIFICATION_EMAIL`, subject prefix `[ERREUR] <APP_NAME>`). `mandate_alerts.py` + `telegram.py`: after each scraping-manager step, new properties matching an active mandate are sent once to Telegram (`TELEGRAM_BOT_TOKEN`/`TELEGRAM_CHAT_ID`, dedup in `mandate_alerts`); price drops don't alert. Tests blank `SMTP_HOST`/`TELEGRAM_*` so nothing real is sent.
   Prospection: `email_generation.py` (drafts), `prospection.py` (statuses), `email_sending.py` (SMTP send of a *validated* draft on explicit click, `SMTP_*` settings). Optional OCR of listing photos for missing addresses lives in `normalization.py` (`extract_text_from_image`, `complete_address_with_ocr`, gated by `OCR_ENABLED`).
6. **`api/routes.py` + `main.py`** – minimal FastAPI app. **Auth (V4)**: `web/security.py` `SessionAuthMiddleware` requires an active account on everything except `/login`, `/setup`, `/health`, `/static/` (redirect to `/login`, 401 JSON on `/api`, 401 + `HX-Redirect` for HTMX); session = HMAC-signed cookie `immo_session` (csrf token, uid, password fingerprint so a password change logs out, iat; key `SESSION_SECRET` or auto-created `data/session_secret`); scrypt password hashes in `services/auth.py`; pages in `web/auth_routes.py` + `login.html` (`bare=True` hides header/chat). **CSRF**: global dependency `verify_csrf` on every POST/PUT/PATCH/DELETE, token from form field `csrf_token` or header `X-CSRF-Token`; every `<form method="post">` must contain `{{ csrf_input() }}` (a test crawls pages to check), HTMX/fetch get the header from `static/csrf.js` (reads `<meta name="csrf-token">`). Templates also get `current_user()`. UI = Jinja2 + HTMX + Tailwind play CDN (`web/templates/base.html`, macros in `_components.html`, theme tokens as RGB channels in `web/static/style.css`; static URLs via `asset()` for cache-busting); `db.py` is async SQLAlchemy (asyncpg); `models.py` has tables `source_listings`, `properties`, `search_mandates`, `daily_runs`, `merge_history`, `app_settings` (and more); migrations in `migrations/` (Alembic).

Source URLs and per-canton config live in `services/source_config.py`; `services/anibis_filters.py` enforces strict canton filtering.
Canton detection (`infer_detected_canton`, `CANTON_MATCHERS`): explicit URL token → official NPA table → URL/city keywords → source fallback. The NPA table (`services/npa_cantons.py`, data in the generated `npa_cantons_data.py`, refreshed with `python3 scripts/update_npa_cantons.py` from the swisstopo Répertoire officiel des localités) covers all of Switzerland; NPAs shared between cantons (e.g. 1290 Versoix GE / Chavannes-des-Bois VD) are resolved only by locality name, otherwise no answer. An NPA outside Romandy gives `unknown` / `postal_code_outside_romandy` with no source fallback (excluded by the strict filter).
V4 prep: `users` table, nullable `search_mandates.user_id`, and `property_notes` (several agents can annotate the same property: `property_id` FK CASCADE, `user_id` FK SET NULL, `note_text`, timestamps; migration 0015, which also drops the short-lived `properties.user_id` from 0014). Notes follow a property through a merge and back on undo (`merges.py`, `moved["notes"]`). The legacy shared `properties.notes` column is unchanged.

`jobs/daily_collect.py` (`make collect-once`) is a thin orchestrator: it loads `scripts/collect_sale_by_canton.py` via importlib, reuses its `_run_canton`/`_generate_exports_by_canton` (same CLI options; defaults to all Romandie, `--max-pages 3`, `--use-cache`) and records a summary row in `daily_runs`. Collection logic lives in that script, not in the package.

## Rules that matter

- **Dedup is permissive**: when in doubt, keep a duplicate rather than merge two distinct properties.
- **SITN module** (`services/sitn.py`) must never be called unless the address is complete (street + number + commune). Otherwise set `needs_completion=true`, `completion_reason='Adresse manquante'`, `sitn_eligible=false`, `sitn_status='NOT_ELIGIBLE_MISSING_ADDRESS'`.
 Pagination is capped (`max-pages <= 10`), no mass scraping, strict canton filtering (an out-of-canton row in `by_canton` exports is an audit FAIL).
- Out of scope for v1: personal-situation detection (death/divorce/financial), aggressive contact enrichment, private/protected databases.

## Repo quirks

- `Dockerfile` (dev, `.[dev,apify]`) and `Dockerfile.app` (end user, `.[apify]`) both install `apify-client` (extra `[apify]`, `>=1.8,<4`); `docker-compose.app.yml` passes `APIFY_TOKEN`/`APIFY_ACTOR_ID` from `.env`. `*.bak` copies are leftovers.
- App name/logo: `APP_NAME` → Jinja global `app_name`; `web/static/brand/logo-{light,dark}.svg` and `brand/favicon/{light,dark}/` are auto-detected (`theme_logos`/`theme_favicons`, swapped by `window.syncThemeIcons()` on theme toggle); `APP_LOGO` is a single-file fallback; never hard-code the name; e-mails/Telegram use `config.display_name()` too. Tests force `APP_NAME=Immo Collector`.
- `node_modules/` and `screenshots/` are empty dirs created for the container setup.
