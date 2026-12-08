"""Adresse retrouvée grâce aux coordonnées GPS EXIF des photos (géocodage inverse geo.admin.ch)."""

import io
from datetime import UTC, datetime

import pytest

from immo_ne_collector.scrapers.base import RawListing
from immo_ne_collector.services import normalization
from immo_ne_collector.services.geocoding import (
    ReverseAddress,
    parse_identify_response,
    reverse_geocode_address,
)
from immo_ne_collector.services.normalization import (
    complete_address_with_ocr,
    extract_gps_from_image,
    normalize_raw_listing,
)

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

NOW = datetime(2026, 12, 4, tzinfo=UTC)
# Rue du Concert 2, 2000 Neuchâtel : 46°59'30.19" N, 6°55'49.31" E
CONCERT_DMS = ((46.0, 59.0, 30.192), (6.0, 55.0, 49.3104))


def _jpeg(gps: dict | None = None) -> bytes:
    image = Image.new("RGB", (40, 30), "white")
    exif = Image.Exif()
    if gps is not None:
        exif.get_ifd(0x8825).update(gps)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", exif=exif)
    return buffer.getvalue()


def _gps(lat=CONCERT_DMS[0], lon=CONCERT_DMS[1], lat_ref="N", lon_ref="E") -> dict:
    return {1: lat_ref, 2: lat, 3: lon_ref, 4: lon}


def _listing(postal="2000", city="Neuchâtel", images=("https://img.test/1.jpg",)):
    raw = RawListing(
        source="test", url="https://x.test/1", title="Appartement", city_raw=city,
        postal_code_raw=postal, raw_data={"images": list(images)}, fetched_at=NOW,
    )  # fmt: skip
    return normalize_raw_listing(raw)


# --- lecture des métadonnées ----------------------------------------------------------------


def test_gps_lu_dans_l_exif():
    lat, lon = extract_gps_from_image(_jpeg(_gps()))
    assert lat == pytest.approx(46.99172, abs=1e-5)
    assert lon == pytest.approx(6.930364, abs=1e-5)


def test_gps_hemispheres_sud_et_ouest():
    lat, lon = extract_gps_from_image(_jpeg(_gps(lat_ref="S", lon_ref="W")))
    assert lat < 0 and lon < 0


@pytest.mark.parametrize(
    "content",
    [
        _jpeg(None),  # photo sans GPS (cas courant : métadonnées supprimées par le portail)
        _jpeg(_gps(lat=(0.0, 0.0, 0.0), lon=(0.0, 0.0, 0.0))),  # GPS non verrouillé
        b"pas une image",
    ],
)
def test_pas_de_gps_exploitable(content):
    assert extract_gps_from_image(content) is None


# --- géocodage inverse (réponse geo.admin.ch) ------------------------------------------------


def _feature(street, lon, lat, plz=2000, place="Neuchâtel", egid="1"):
    return {
        "geometry": {"type": "Point", "coordinates": [lon, lat]},
        "properties": {"strname_deinr": street, "dplz4": plz, "dplzname": place, "egid": egid},
    }


def test_batiment_le_plus_proche_retenu():
    payload = {
        "results": [
            _feature("Rue du Concert 4", 6.930451, 46.991539, egid="2"),  # ~20 m
            _feature("Rue du Concert 2", 6.930364, 46.99172, egid="1"),  # ~0 m
            _feature("Sans adresse", 6.93036, 46.99172) | {"properties": {"strname_deinr": ""}},
        ]
    }
    found = parse_identify_response(payload, 46.99172, 6.930364)
    assert found.street_address == "Rue du Concert 2" and found.egid == "1"
    assert found.full == "Rue du Concert 2, 2000 Neuchâtel"


def test_batiment_trop_loin_ignore():
    payload = {"results": [_feature("Rue du Concert 2", 6.930364, 46.99172)]}
    assert parse_identify_response(payload, 46.9930, 6.9304) is None  # ~140 m


async def test_geocodage_inverse_desactive_dans_les_tests():
    # GEOCODING_ENABLED=false (conftest) : jamais d'appel réseau.
    assert await reverse_geocode_address(46.99172, 6.930364) is None


# --- complétion de l'adresse ------------------------------------------------------------------


def _reverse(result):
    calls = []

    async def reverse(lat, lon):
        calls.append((lat, lon))
        return result

    reverse.calls = calls
    return reverse


CONCERT = ReverseAddress("Rue du Concert 2", "2000", "Neuchâtel", 3.2, egid="1480502")


async def test_adresse_completee_par_exif_avant_l_ocr(monkeypatch):
    def no_ocr(*a, **k):
        raise AssertionError("l'OCR ne doit pas être appelé quand l'EXIF suffit")

    monkeypatch.setattr(normalization, "extract_text_from_image", no_ocr)
    content = _jpeg(_gps())

    async def fetch(url):
        return content

    reverse = _reverse(CONCERT)
    result = await complete_address_with_ocr(
        _listing(), fetch_image=fetch, delay_seconds=0, reverse_geocode=reverse
    )
    assert result.address_full == "Rue du Concert 2"
    assert result.raw_data["address_source"] == "exif"
    assert result.raw_data["exif_address"] == "Rue du Concert 2, 2000 Neuchâtel"
    assert result.raw_data["exif_egid"] == "1480502"
    assert "address_full" not in result.missing_fields
    assert reverse.calls[0][0] == pytest.approx(46.99172, abs=1e-5)


async def test_exif_complete_aussi_npa_et_ville_manquants():
    content = _jpeg(_gps())

    async def fetch(url):
        return content

    listing = _listing(postal=None, city=None)
    result = await complete_address_with_ocr(
        listing, fetch_image=fetch, delay_seconds=0, reverse_geocode=_reverse(CONCERT)
    )
    assert (result.postal_code, result.city) == ("2000", "Neuchâtel")
    assert "city" not in result.missing_fields


async def test_exif_ignore_si_le_npa_ne_correspond_pas(monkeypatch):
    monkeypatch.setattr(normalization, "extract_text_from_image", lambda *a, **k: "")
    content = _jpeg(_gps())

    async def fetch(url):
        return content

    listing = _listing(postal="2400", city="Le Locle")  # photo prise à Neuchâtel
    result = await complete_address_with_ocr(
        listing, fetch_image=fetch, delay_seconds=0, reverse_geocode=_reverse(CONCERT)
    )
    assert result.address_full is None and "address_source" not in result.raw_data


async def test_sans_gps_on_passe_a_l_ocr(monkeypatch):
    monkeypatch.setattr(
        normalization, "extract_text_from_image", lambda *a, **k: "Rue des Vergers 5"
    )
    content = _jpeg(None)

    async def fetch(url):
        return content

    reverse = _reverse(CONCERT)
    result = await complete_address_with_ocr(
        _listing(), fetch_image=fetch, delay_seconds=0, reverse_geocode=reverse
    )
    assert result.address_full == "Rue des Vergers 5"
    assert result.raw_data["address_source"] == "ocr"
    assert reverse.calls == []  # pas de GPS : aucun appel à geo.admin.ch


async def test_exif_fonctionne_meme_sans_tesseract(monkeypatch):
    def unavailable(*a, **k):
        raise normalization.OcrUnavailableError("tesseract absent")

    monkeypatch.setattr(normalization, "extract_text_from_image", unavailable)
    no_gps, with_gps = _jpeg(None), _jpeg(_gps())
    photos = {"https://img.test/1.jpg": no_gps, "https://img.test/2.jpg": with_gps}

    async def fetch(url):
        return photos[url]

    result = await complete_address_with_ocr(
        _listing(images=tuple(photos)),
        fetch_image=fetch,
        delay_seconds=0,
        reverse_geocode=_reverse(CONCERT),
    )
    assert result.raw_data["address_source"] == "exif"
    assert result.raw_data["exif_image_url"] == "https://img.test/2.jpg"


async def test_geo_admin_injoignable_on_tente_l_ocr(monkeypatch):
    monkeypatch.setattr(
        normalization, "extract_text_from_image", lambda *a, **k: "Rue des Vergers 5"
    )
    content = _jpeg(_gps())

    async def fetch(url):
        return content

    async def broken(lat, lon):
        raise OSError("réseau coupé")

    result = await complete_address_with_ocr(
        _listing(), fetch_image=fetch, delay_seconds=0, reverse_geocode=broken
    )
    assert result.raw_data["address_source"] == "ocr"
