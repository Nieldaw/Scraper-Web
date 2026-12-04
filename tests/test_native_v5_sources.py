"""Sources natives v5 : RealAdvisor, Immobilier.ch (parseurs), robots.txt, fetch poli, Comparis."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import httpx
import pytest

from immo_ne_collector.scrapers.immobilier_ch import ImmobilierChCachedHtmlScraper, count_cards
from immo_ne_collector.scrapers.listing_text import property_family, split_location
from immo_ne_collector.scrapers.polite_fetch import (
    AntiBotChallengeError,
    RobotsDisallowedError,
    detect_anti_bot,
    fetch_polite_to_cache,
)
from immo_ne_collector.scrapers.realadvisor import RealAdvisorCachedHtmlScraper
from immo_ne_collector.scrapers.robots import RobotsRules, clear_robots_cache
from immo_ne_collector.services.anibis_filters import filter_collection_batch
from immo_ne_collector.services.collection import collect_and_normalize
from immo_ne_collector.services.sitn import assess_sitn_eligibility
from immo_ne_collector.services.source_config import (
    get_sale_source_config,
    get_sale_source_urls,
    parse_sources_csv,
)

FIXTURES = Path("tests/fixtures/html")

# Extrait du vrai robots.txt de RealAdvisor (décembre 2026).
REALADVISOR_ROBOTS = """
User-agent: facebookexternalhit
Allow: /

User-agent: *
Allow: /$
Allow: /fr/
Allow: /api/og/
Disallow: /api/login/
Disallow: /fr/acheter/*?
Disallow: /fr/search$
Disallow: /fr/search?
Disallow: /
"""


@pytest.fixture(autouse=True)
def _fresh_robots_cache():
    clear_robots_cache()
    yield
    clear_robots_cache()


# --- robots.txt -------------------------------------------------------------------------------


def test_robots_realadvisor_rules():
    rules = RobotsRules.parse(REALADVISOR_ROBOTS)
    assert rules.is_allowed("https://realadvisor.ch/fr/acheter/canton-neuchatel")
    assert rules.is_allowed("https://realadvisor.ch/fr/acheter/canton-neuchatel/maison")
    assert rules.is_allowed("https://realadvisor.ch/")
    # L'API publique n'est pas dans la liste blanche → interdite par le « Disallow: / » final.
    assert not rules.is_allowed("https://realadvisor.ch/api/listings?offerType_eq=buy")
    assert not rules.is_allowed("https://realadvisor.ch/fr/acheter/canton-neuchatel?page=2")
    assert not rules.is_allowed("https://realadvisor.ch/fr/search")
    assert rules.is_allowed("https://realadvisor.ch/fr/searching")  # « $ » ancre la fin
    assert rules.is_allowed("https://realadvisor.ch/api/og/image")


def test_robots_specific_group_and_empty_disallow():
    rules = RobotsRules.parse(
        "User-agent: ImmoNECollector\nDisallow: /private\n\nUser-agent: *\nDisallow:\n"
    )
    assert not rules.is_allowed("https://x.ch/private/a")
    assert rules.is_allowed("https://x.ch/public")
    assert RobotsRules.parse("User-agent: *\nDisallow:\n").is_allowed("https://x.ch/anything")
    assert not RobotsRules.deny_everything().is_allowed("https://x.ch/")


def test_robots_tie_goes_to_allow():
    rules = RobotsRules.parse("User-agent: *\nDisallow: /page\nAllow: /page\n")
    assert rules.is_allowed("https://x.ch/page")


# --- utilitaires de texte ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("location", "expected"),
    [
        ("Rue du Test 5, 2108 Couvet", ("Rue du Test 5", "2108", "Couvet")),
        ("2056 Dombresson", (None, "2056", "Dombresson")),
        ("2088 Cressier NE, Contactez l'agence pour l'adresse", (None, "2088", "Cressier NE")),
        ("Couvet, Grand'Rue 14", ("Grand'Rue 14", None, "Couvet")),
        (None, (None, None, None)),
    ],
)
def test_split_location(location, expected):
    assert split_location(location) == expected


def test_npa_only_is_never_a_complete_address():
    street, _, city = split_location("2056 Dombresson")
    assert not assess_sitn_eligibility(street, city).eligible


def test_property_family():
    assert property_family("maison", "Ferme") == "maison"
    assert property_family("appartement-maison", "Attique") == "appartement"
    assert property_family(None, "Immeuble résidentiel") == "immeuble"
    assert property_family("commercial", "Bureau") == "bureau"


# --- RealAdvisor --------------------------------------------------------------------------------


def _realadvisor_listings():
    path = FIXTURES / "realadvisor_sample_listing_page.html"
    return RealAdvisorCachedHtmlScraper(html_path=path).parse_html(path.read_text())


def test_realadvisor_parses_cards_and_jsonld():
    listings = _realadvisor_listings()
    assert [item.source_listing_id for item in listings] == ["AAA1-BBB2", "CCC3-DDD4", "EEE5-FFF6"]
    first, second, third = listings
    assert first.price_raw == "CHF 350'000"
    assert first.rooms_raw == "2.5 pièces"
    assert first.living_area_raw == "55.5 m²"
    assert first.address_raw == "Rue du Test 5"
    assert (first.postal_code_raw, first.city_raw) == ("2108", "Couvet")
    assert first.property_type == "appartement"
    assert first.raw_data["agency_name"] == "Agence Exemple Sàrl"
    assert first.raw_data["published_text"] == "3 déc. 2026"
    assert first.raw_data["transaction_type"] == "sale"
    assert first.raw_data["detected_canton"] == "NE"
    assert first.raw_data["source_reason"] == "jsonld_and_card"

    # Surface habitable, pas celle du terrain ; NPA seul → pas d'adresse.
    assert second.living_area_raw == "240 m²"
    assert second.raw_data["land_area_text"] == "900 m² Terrain"
    assert second.address_raw is None
    assert second.raw_data["property_subtype"] == "Maison individuelle"

    assert third.price_raw is None
    assert third.raw_data["price_on_request"] is True
    assert third.property_type == "maison"
    assert third.raw_data["property_subtype"] == "Ferme"


async def test_realadvisor_passes_strict_sale_and_canton_filter():
    path = FIXTURES / "realadvisor_sample_listing_page.html"
    batch = await collect_and_normalize(RealAdvisorCachedHtmlScraper(html_path=path))
    kept, stats = filter_collection_batch(
        batch, max_listings=None, transaction_type="sale", canton="NE"
    )
    assert stats.kept_canton_count == 3
    assert kept.collected_count == 3
    excluded, _ = filter_collection_batch(
        batch, max_listings=None, transaction_type="sale", canton="VD"
    )
    assert excluded.collected_count == 0


# --- Immobilier.ch ------------------------------------------------------------------------------


def test_immobilier_ch_list_page():
    path = FIXTURES / "immobilier_ch_sample_listing_page.html"
    html = path.read_text()
    assert count_cards(html) == 2
    villa, flat = ImmobilierChCachedHtmlScraper(html_path=path).parse_html(html)
    assert villa.source_listing_id == "1573008"
    assert villa.title == "Les Prélards - Villa de 5.5 pièces - A1"
    assert villa.price_raw == "CHF 1'320'000.-"
    assert villa.rooms_raw == "5.5 pièces"
    assert villa.living_area_raw == "134 m²"
    assert villa.address_raw is None  # « Contactez l'agence pour l'adresse »
    assert (villa.postal_code_raw, villa.city_raw) == ("2088", "Cressier NE")
    assert villa.property_type == "maison"
    assert villa.raw_data["agency_name"] == "Agence Test Neuchâtel"
    assert villa.raw_data["detected_canton"] == "NE"
    assert villa.raw_data["transaction_type"] == "sale"
    assert flat.address_raw == "Rue de l'Exemple 45"
    assert flat.city_raw == "La Chaux-de-Fonds"


def test_immobilier_ch_detail_jsonld_ignores_agency_address():
    path = FIXTURES / "immobilier_ch_sample_detail_page.html"
    (listing,) = ImmobilierChCachedHtmlScraper(html_path=path).parse_html(path.read_text())
    assert listing.raw_data["parser"] == "immobilier_ch_detail_jsonld"
    assert listing.price_raw == "CHF 485000"
    assert listing.rooms_raw == "4.5 pièces"
    assert (listing.postal_code_raw, listing.city_raw) == ("2300", "La Chaux-de-Fonds")
    # L'adresse du vendeur (agence) ne doit jamais devenir celle du bien.
    assert listing.address_raw is None
    assert listing.raw_data["agency_name"] == "Gérance Test"
    assert listing.raw_data["published_text"] == "2026-10-07"


# --- fetch poli ---------------------------------------------------------------------------------


def _response(url: str, status: int = 200, text: str = "", headers: dict | None = None):
    return httpx.Response(
        status, text=text, headers=headers or {}, request=httpx.Request("GET", url)
    )


def test_detect_anti_bot():
    url = "https://www.immobilier.ch/fr/acheter"
    assert detect_anti_bot(_response(url, 202, "", {"x-amzn-waf-action": "challenge"})) == "AWS WAF"
    datadome = "<script>var dd={'host':'geo.captcha-delivery.com'}</script>"
    assert detect_anti_bot(_response(url, 403, datadome)) == "DataDome"
    assert detect_anti_bot(_response(url, 200, "<html>ok</html>")) is None


def _fake_get(pages: dict[str, httpx.Response], calls: list[str]):
    async def get(url: str) -> httpx.Response:
        calls.append(url)
        return pages.get(url) or _response(url, 404)

    return get


async def test_fetch_polite_respects_robots(tmp_path):
    calls: list[str] = []
    getter = _fake_get(
        {"https://realadvisor.ch/robots.txt": _response("x", 200, REALADVISOR_ROBOTS)}, calls
    )
    with pytest.raises(RobotsDisallowedError):
        await fetch_polite_to_cache(
            url="https://realadvisor.ch/api/listings?offerType_eq=buy",
            source="realadvisor_sale",
            cache_dir=tmp_path,
            http_get=getter,
        )
    assert calls == ["https://realadvisor.ch/robots.txt"]  # l'API n'a jamais été appelée


async def test_fetch_polite_caches_allowed_page(tmp_path):
    url = "https://realadvisor.ch/fr/acheter/canton-neuchatel"
    calls: list[str] = []
    getter = _fake_get(
        {
            "https://realadvisor.ch/robots.txt": _response("x", 200, REALADVISOR_ROBOTS),
            url: _response(url, 200, "<html>listings</html>"),
        },
        calls,
    )
    result = await fetch_polite_to_cache(
        url=url, source="realadvisor_sale", cache_dir=tmp_path, http_get=getter
    )
    assert result.file_path.read_text() == "<html>listings</html>"


async def test_fetch_polite_stops_on_waf_challenge(tmp_path):
    url = "https://www.immobilier.ch/fr/acheter/appartement-maison/neuchatel/page-1"
    getter = _fake_get(
        {
            "https://www.immobilier.ch/robots.txt": _response(
                "x", 200, "User-agent: *\nDisallow:\n"
            ),
            url: _response(url, 202, "", {"x-amzn-waf-action": "challenge"}),
        },
        [],
    )
    with pytest.raises(AntiBotChallengeError) as excinfo:
        await fetch_polite_to_cache(
            url=url, source="immobilier_ch_sale", cache_dir=tmp_path, http_get=getter
        )
    assert excinfo.value.provider == "AWS WAF"
    assert list(tmp_path.iterdir()) == []


# --- configuration et collecteur -----------------------------------------------------------------


def test_source_config_v5():
    assert parse_sources_csv("realadvisor,immobilier_ch,comparis") == [
        "realadvisor",
        "immobilier_ch",
        "comparis",
    ]
    urls = get_sale_source_urls(source="realadvisor", canton="NE")
    assert [u.url_kind for u in urls] == ["all", "appartement", "maison"]
    assert all("?" not in u.url for u in urls)  # « ?… » interdit par robots.txt
    assert not get_sale_source_config(source="comparis", canton="GE").enabled


def _load_collect_script():
    spec = importlib.util.spec_from_file_location(
        "collect_sale_by_canton_v5", Path("scripts/collect_sale_by_canton.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


async def test_collector_reports_waf_as_warning(tmp_path, monkeypatch):
    module = _load_collect_script()

    async def blocked(**kwargs):
        raise AntiBotChallengeError(
            source="immobilier_ch_sale", status_code=202, url=kwargs["url"], provider="AWS WAF"
        )

    monkeypatch.setattr(module, "fetch_polite_to_cache", blocked)
    paths, fetched, _, notes, status, stopped_at, reason = await module._fetch_polite_pages(
        source="immobilier_ch",
        base_url="https://www.immobilier.ch/fr/acheter/appartement-maison/neuchatel",
        max_pages=3,
        safety=module._build_fetch_safety(None, None),
        cache_dir=tmp_path,
        delay_seconds=0,
        use_cache=False,
        cache_max_age_hours=24,
    )
    assert (paths, fetched, status, stopped_at, reason) == (
        [],
        0,
        "WARNING",
        1,
        "ANTI_BOT_CHALLENGE",
    )
    assert "pas de contournement" in notes[0]


async def test_collector_immobilier_ch_stops_on_last_page(tmp_path, monkeypatch):
    module = _load_collect_script()
    fixture = (FIXTURES / "immobilier_ch_sample_listing_page.html").read_text()
    requested: list[str] = []

    async def fake_fetch(**kwargs):
        requested.append(kwargs["url"])
        path = tmp_path / f"page{len(requested)}.html"
        path.write_text(fixture)  # 2 cartes < 24 → dernière page
        return type("R", (), {"file_path": path, "status_code": 200, "size_bytes": 1})()

    monkeypatch.setattr(module, "fetch_polite_to_cache", fake_fetch)
    paths, fetched, *_rest = await module._fetch_polite_pages(
        source="immobilier_ch",
        base_url="https://www.immobilier.ch/fr/acheter/appartement-maison/neuchatel",
        max_pages=5,
        safety=module._build_fetch_safety(None, None),
        cache_dir=tmp_path,
        delay_seconds=0,
        use_cache=False,
        cache_max_age_hours=24,
    )
    assert requested == ["https://www.immobilier.ch/fr/acheter/appartement-maison/neuchatel/page-1"]
    assert fetched == 1 and len(paths) == 1


def test_realadvisor_single_page_per_path():
    module = _load_collect_script()
    base = "https://realadvisor.ch/fr/acheter/canton-vaud"
    assert module._build_polite_page_urls("realadvisor", base, 5) == [base]


# --- Immostreet (lot 1) et Newhome --------------------------------------------------------------


def _immostreet_listings():
    from immo_ne_collector.scrapers.immostreet import ImmostreetCachedHtmlScraper

    path = FIXTURES / "immostreet_sample_listing_page.html"
    return ImmostreetCachedHtmlScraper(html_path=path).parse_html(path.read_text())


def test_immostreet_parses_bookmark_json_and_attributes():
    first, second = _immostreet_listings()
    # URL canonique Homegate / ImmoScout24, sans paramètres de suivi.
    assert first.url == "https://www.homegate.ch/acheter/4000000001"
    assert second.url == "https://www.immoscout24.ch/acheter/4000000002"
    assert first.source_listing_id == "4000000001"
    assert first.title == "Duplex 5.5 pièces avec jardin - Bevaix | Lot A"  # alt complet
    assert first.price_raw == "CHF 1250000"
    assert first.rooms_raw == "5.5 pièces"
    assert first.living_area_raw == "150 m²"
    assert first.address_raw == "Chemin du Test 12"
    assert (first.postal_code_raw, first.city_raw) == ("2022", "Bevaix")
    assert first.property_type == "maison"
    assert first.raw_data["transaction_type"] == "sale"
    assert first.raw_data["detected_canton"] == "NE"
    assert first.raw_data["origin_platform"] == "homegate"
    assert second.raw_data["origin_platform"] == "immoscout"
    assert second.address_raw is None  # « headline » vide : pas d'adresse
    assert second.property_type == "appartement"


def test_immostreet_empty_page_beyond_last():
    from immo_ne_collector.scrapers.immostreet import ImmostreetCachedHtmlScraper

    html = "<html><body><h1>Page 40 - Appartement vendre: Neuchâtel</h1></body></html>"
    assert ImmostreetCachedHtmlScraper(html_path=Path("x.html")).parse_html(html) == []


def test_immostreet_config_and_pagination():
    module = _load_collect_script()
    urls = get_sale_source_urls(source="immostreet", canton="GE")
    assert [u.url_kind for u in urls] == ["appartement", "maison"]
    base = urls[0].url
    assert module._build_polite_page_urls("immostreet", base, 3) == [
        base,
        f"{base}?pageNum=2",
        f"{base}?pageNum=3",
    ]


def test_immostreet_urls_allowed_by_its_robots_txt():
    rules = RobotsRules.parse("User-agent: *\nDisallow: /wp-admin/\nDisallow: /wp-login.php\n")
    assert rules.is_allowed("https://www.immostreet.ch/fr/acheter/maison/canton-vaud?pageNum=2")


def test_newhome_disabled_cloudflare():
    config = get_sale_source_config(source="newhome", canton="NE")
    assert not config.enabled and "Cloudflare" in config.note
