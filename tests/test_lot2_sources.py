"""Lot 2 (natif) : Dreamo, Urbanhome, Aclado ; Acheter-Louer désactivé (Cloudflare)."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

from immo_ne_collector.scrapers import safety
from immo_ne_collector.scrapers.aclado import AcladoCachedHtmlScraper, sale_urls_for_canton
from immo_ne_collector.scrapers.dreamo import DreamoCachedHtmlScraper
from immo_ne_collector.scrapers.dreamo import count_cards as dreamo_count
from immo_ne_collector.scrapers.urbanhome import UrbanhomeCachedHtmlScraper
from immo_ne_collector.services.anibis_filters import filter_collection_batch
from immo_ne_collector.services.collection import collect_and_normalize
from immo_ne_collector.services.collection_jobs import DISABLED_SOURCES, ENABLED_SOURCES
from immo_ne_collector.services.npa_cantons import romandy_cantons_for_locality_prefix
from immo_ne_collector.services.scraping_manager import NATIVE_SOURCES
from immo_ne_collector.services.source_config import get_sale_source_config, get_sale_source_urls

# --- Pages synthétiques (structure relevée sur les sites le 04.12.2026) -----------------------

_DREAMO_CARD = """
<article class="box box_object_item box_link" data-object-id="{id}">
  <div class="top_infos">
    <span class="object_category">{category}</span>
    <h3><a class="object_title_link" href="/fr/o/{offer}-appartement-couvet-{id}">{title}</a></h3>
    <div class="price"><span>CHF&nbsp;{price}.-</span></div>
    <div class="location"><div class="adress">{address}</div></div>
    <div class="floor_availability">
      <div class="caract_row caract_floor"><span class="value">2ème étage</span></div>
    </div>
  </div>
</article>"""


def _dreamo_page(*cards: str) -> str:
    return (
        "<html><body><h1>Appartements à vendre dans le canton de Neuchâtel : 2 résultats</h1>"
        + "".join(cards)
        + "</body></html>"
    )


DREAMO_PAGE = _dreamo_page(
    _DREAMO_CARD.format(
        id="6371759", offer="acheter", category="Appartement", price="350'000",
        title="Appartement de 2.5 pièces en vente à Couvet - 76 m²",
        address="Rue du Nessert 5, 2108 Couvet",
    ),
    _DREAMO_CARD.format(
        id="6282149", offer="acheter", category="Attique", price="1'100'000",
        title="Attique de 4.5 pièces en vente à Neuchâtel - 104 m²", address="2000 Neuchâtel",
    ),
)  # fmt: skip

_URBANHOME_CARD = """
<div class="liveListing d-grid w-100" data-ad-id="{id}" data-live-listing="">
 <a class="card" href="/suchen/{id}">
  <div class="photo"><img alt="{title}" src="/public/picture/{id}/1.jpg" title="{title}"/></div>
  <div class="body">
   <div class="kind"><span>{kind}</span><span class="province"> {canton}</span></div>
   <div class="title text-primary">4.5 Zimmer Villa</div>
   <div class="adcard-price-row">
    <div class="addr">{line1} <br/> {line2}</div>
    <div class="price">CHF {price}<br/> <span class="priceUnit">Kaufpreis</span></div>
   </div>
   <div class="facts"><div class="fact"><b>4.5</b> <span>Zimmer</span></div>
     <div class="fact"><b>130</b> <span>m²</span></div></div>
   <div class="provider">Anbieter: <strong>PRO Conseils</strong></div>
  </div>
 </a>
</div>"""

URBANHOME_PAGE = (
    '<html><body><div class="pagehead"><h1>Wohnung und Haus kaufen in Neuenburg</h1></div>'
    '<div class="cards" id="cards">'
    + _URBANHOME_CARD.format(
        id="8445807", title="Bel appartement", kind="Wohnung · Kaufen", canton="NE",
        line1="Rue du Nessert 5", line2="2108 Couvet", price="350'000",
    )
    + _URBANHOME_CARD.format(
        id="8445798", title="Villa mitoyenne", kind="Haus · Kaufen", canton="NE",
        line1="Fleurier", line2="2114 Fleurier", price="720'000",
    )
    + _URBANHOME_CARD.format(
        id="8445999", title="Appartement à louer", kind="Wohnung · Mieten", canton="NE",
        line1="Rue du Lac 1", line2="2000 Neuchâtel", price="1'800",
    )
    + "</div></body></html>"
)  # fmt: skip


def _aclado_detail(url: str, *, availability="ForSale", postal="2525", city="Le Landeron"):
    listing = {
        "@type": "RealEstateListing",
        "name": "Restaurant avec terrasse",
        "url": url,
        "image": ["https://aclado.ch/media/providers/6/_1.jpg"],
        "offers": {"@type": "Offer", "priceCurrency": "CHF",
                   "availability": f"https://schema.org/{availability}", "price": "890000"},
        "address": {"@type": "PostalAddress", "streetAddress": "Route de Neuchâtel 12",
                    "addressLocality": city, "postalCode": postal, "addressRegion": "Neuchâtel"},
        "floorSize": {"@type": "QuantitativeValue", "value": 240, "unitCode": "MTK"},
    }  # fmt: skip
    data = {"@context": "https://schema.org", "@graph": [{"@type": "Organization"}, listing]}
    return (
        f'<html><head><script type="application/ld+json">{json.dumps(data)}</script></head></html>'
    )


ACLADO_SITEMAP = (
    "<urlset>"
    + "".join(
        f"<url><loc>https://aclado.ch/{path}</loc></url>"
        for path in (
            "restauration-vente-le-landeron-20wzgk65ku",
            "restauration-sale-le-landeron-20wzgk65ku",  # même fiche en anglais : ignorée
            "commerce-pro-vente-la-chaux-de-fonds-rue-du-parc-12-abcdefghij",
            "commerce-vente-berg-andhauserstrasse-jwsemq71sy",  # Thurgovie
            "bureau-location-neuchatel-rue-de-l-hopital-20-n4k3wr8swa",  # location
            "rent-office-space/neuchatel",
        )
    )
    + "</urlset>"
)


# --- Dreamo -----------------------------------------------------------------------------------


def test_dreamo_cartes():
    listings = DreamoCachedHtmlScraper(html_path=Path("x.html")).parse_html(DREAMO_PAGE)
    assert dreamo_count(DREAMO_PAGE) == 2 and len(listings) == 2
    first, second = listings
    assert first.url == "https://www.dreamo.ch/fr/o/acheter-appartement-couvet-6371759"
    assert (first.source_listing_id, first.property_type, first.price_raw) == (
        "6371759", "appartement", "CHF 350000",
    )  # fmt: skip
    assert (first.rooms_raw, first.living_area_raw) == ("2.5 pièces", "76 m²")
    assert (first.address_raw, first.postal_code_raw, first.city_raw) == (
        "Rue du Nessert 5", "2108", "Couvet",
    )  # fmt: skip
    assert first.raw_data["transaction_type"] == "sale"
    assert first.raw_data["detected_canton"] == "NE"
    assert first.raw_data["floor_text"] == "2ème étage"
    assert second.address_raw is None  # « 2000 Neuchâtel » seul : jamais une adresse (SITN)


def test_dreamo_page_vide_au_dela_de_la_derniere():
    empty = "<html><h1>Appartements à vendre : 0 résultat</h1></html>"
    assert DreamoCachedHtmlScraper(html_path=Path("x.html")).parse_html(empty) == []


# --- Urbanhome --------------------------------------------------------------------------------


async def test_urbanhome_cartes_et_filtre_strict(tmp_path):
    page = tmp_path / "urbanhome.html"
    page.write_text(URBANHOME_PAGE)
    raw = UrbanhomeCachedHtmlScraper(html_path=page).parse_html(URBANHOME_PAGE)
    sale, villa, rent = raw
    assert sale.url == "https://www.urbanhome.ch/suchen/8445807"
    assert (sale.property_type, sale.price_raw, sale.rooms_raw, sale.living_area_raw) == (
        "appartement", "CHF 350000", "4.5 pièces", "130 m²",
    )  # fmt: skip
    assert sale.address_raw == "Rue du Nessert 5" and sale.raw_data["agency_name"] == "PRO Conseils"
    assert villa.address_raw is None  # « Fleurier / 2114 Fleurier » : localité, pas une rue
    assert rent.raw_data["transaction_type"] == "rent"

    batch = await collect_and_normalize(UrbanhomeCachedHtmlScraper(html_path=page))
    kept, _ = filter_collection_batch(
        batch, max_listings=None, transaction_type="sale", canton="NE"
    )
    assert sorted(item.source_listing_id for item in kept.listings) == ["8445798", "8445807"]


# --- Aclado -----------------------------------------------------------------------------------


def test_aclado_prefiltre_sitemap_par_canton():
    ne = sale_urls_for_canton(ACLADO_SITEMAP, "NE")
    assert ne == [
        "https://aclado.ch/restauration-vente-le-landeron-20wzgk65ku",
        "https://aclado.ch/commerce-pro-vente-la-chaux-de-fonds-rue-du-parc-12-abcdefghij",
    ]
    assert sale_urls_for_canton(ACLADO_SITEMAP, "GE") == []
    assert len(sale_urls_for_canton(ACLADO_SITEMAP, "NE", limit=1)) == 1


def test_localite_en_tete_d_adresse():
    assert romandy_cantons_for_locality_prefix("la-chaux-de-fonds-rue-du-parc") == {"NE"}
    assert romandy_cantons_for_locality_prefix("berg-andhauserstrasse") == set()
    assert romandy_cantons_for_locality_prefix("") == set()


def test_aclado_fiche_jsonld():
    url = "https://aclado.ch/restauration-vente-le-landeron-20wzgk65ku"
    (listing,) = AcladoCachedHtmlScraper(html_path=Path("x.html")).parse_html(_aclado_detail(url))
    assert (listing.source_listing_id, listing.property_type, listing.price_raw) == (
        "20wzgk65ku", "restauration", "CHF 890000",
    )  # fmt: skip
    assert (listing.address_raw, listing.postal_code_raw, listing.city_raw) == (
        "Route de Neuchâtel 12", "2525", "Le Landeron",
    )  # fmt: skip
    assert listing.living_area_raw == "240 m²" and listing.raw_data["commercial"] is True
    assert listing.raw_data["transaction_type"] == "sale"
    assert listing.raw_data["detected_canton"] == "NE"
    rent = _aclado_detail(url.replace("-vente-", "-location-"), availability="ForRent")
    (rented,) = AcladoCachedHtmlScraper(html_path=Path("x.html")).parse_html(rent)
    assert rented.raw_data["transaction_type"] == "rent"


# --- Intégration : configuration, collecte, délais -------------------------------------------


def _load_collect_script():
    spec = importlib.util.spec_from_file_location(
        "collect_sale_by_canton_lot2", Path("scripts/collect_sale_by_canton.py")
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_configuration_et_interface():
    assert [u.url for u in get_sale_source_urls(source="dreamo", canton="NE")] == [
        "https://www.dreamo.ch/fr/recherche/achat/appartement-canton-neuchatel",
        "https://www.dreamo.ch/fr/recherche/achat/maison-canton-neuchatel",
    ]
    assert get_sale_source_config(source="urbanhome", canton="VD").url.endswith("/kaufen/wohnen/vd")
    assert not get_sale_source_config(source="acheter_louer", canton="NE").enabled
    assert "acheter_louer" in DISABLED_SOURCES and "acheter_louer" not in ENABLED_SOURCES
    for source in ("dreamo", "urbanhome", "aclado"):
        assert source in ENABLED_SOURCES and source in NATIVE_SOURCES


def test_pagination_dreamo_urbanhome():
    module = _load_collect_script()
    base = "https://www.urbanhome.ch/suchen/kaufen/wohnen/ne"
    assert module._build_polite_page_urls("urbanhome", base, 3) == [
        base, f"{base}?page=2", f"{base}?page=3",
    ]  # fmt: skip
    dreamo = "https://www.dreamo.ch/fr/recherche/achat/maison-canton-jura"
    assert module._build_polite_page_urls("dreamo", dreamo, 2)[1] == f"{dreamo}?page=2"


async def test_collecte_aclado_lit_le_sitemap_une_fois_puis_les_fiches_du_canton(
    tmp_path, monkeypatch
):
    module = _load_collect_script()
    monkeypatch.setitem(module._POLITE_LIMITERS, "aclado", safety.RateLimiter(0))
    requested: list[str] = []

    async def fake_fetch(**kwargs):
        url = kwargs["url"]
        requested.append(url)
        path = tmp_path / f"page{len(requested)}.html"
        path.write_text(ACLADO_SITEMAP if url.endswith("sitemap.xml") else _aclado_detail(url))
        return type("R", (), {"file_path": path, "status_code": 200, "size_bytes": 1})()

    monkeypatch.setattr(module, "fetch_polite_to_cache", fake_fetch)
    common = {
        "source": "aclado", "base_url": "https://aclado.ch/sitemap.xml", "max_pages": 3,
        "safety": module._build_fetch_safety(None, None), "cache_dir": tmp_path,
        "delay_seconds": 0, "use_cache": False, "cache_max_age_hours": 24,
    }  # fmt: skip
    paths, fetched, _, notes, status, *_ = await module._fetch_polite_pages(**common, canton="NE")
    assert status == "PASS" and len(paths) == 2 and fetched == 3
    assert "2 fiche(s) à vendre dans le canton NE" in notes[0]
    await module._fetch_polite_pages(**common, canton="GE")
    assert sum(url.endswith("sitemap.xml") for url in requested) == 1  # gardé en mémoire


async def test_rate_limiter_jitter_reste_au_dessus_du_minimum(monkeypatch):
    limiter = safety.RateLimiter(2.0, jitter=0.75)
    monkeypatch.setattr(safety.random, "uniform", lambda low, high: high)
    assert limiter._interval() == pytest.approx(3.5)
    monkeypatch.setattr(safety.random, "uniform", lambda low, high: low)
    assert limiter._interval() == 2.0
    assert safety.RateLimiter(2.0)._interval() == 2.0
    with pytest.raises(ValueError):
        safety.RateLimiter(1.0, jitter=-1)
