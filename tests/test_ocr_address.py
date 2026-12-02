"""OCR des photos : retrouver une adresse manquante (panneau de rue)."""

from datetime import UTC, datetime

import pytest

from immo_ne_collector.scrapers.base import RawListing
from immo_ne_collector.services import collection, normalization
from immo_ne_collector.services.normalization import (
    OcrUnavailableError,
    complete_address_with_ocr,
    find_street_address_in_text,
    normalize_raw_listing,
)

NOW = datetime(2026, 11, 30, tzinfo=UTC)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Rue du Seyon 12", "Rue du Seyon 12"),
        ("bruit\nAvenue de la Gare, 3b\nautre", "Avenue de la Gare 3b"),
        ("CHEMIN DES PAVÉS", "CHEMIN DES PAVÉS"),
        ("Ch. de l'Orée 7", "Ch. de l'Orée 7"),
        ("Bahnhofstrasse 3", "Bahnhofstrasse 3"),
        ("rue de la Côte", "Rue de la Côte"),
        ("Rue A", None),  # trop court : bruit
        ("A vendre, 4.5 pièces, 850000 CHF", None),
        ("", None),
        (None, None),
    ],
)
def test_adresse_trouvee_dans_le_texte(text, expected):
    assert find_street_address_in_text(text) == expected


def _listing(address=None, images=("https://img.test/1.jpg", "https://img.test/2.jpg")):
    raw = RawListing(
        source="test", url="https://x.test/1", title="Maison", city_raw="Bevaix",
        postal_code_raw="2022", address_raw=address, raw_data={"images": list(images)},
        fetched_at=NOW,
    )  # fmt: skip
    return normalize_raw_listing(raw)


def _fake_ocr(monkeypatch, texts: dict[bytes, str]):
    def fake_extract(content, *, lang="fra"):
        return texts.get(content, "")

    monkeypatch.setattr(normalization, "extract_text_from_image", fake_extract)


async def _fetch(url):
    return url.encode()


async def test_adresse_completee_par_ocr(monkeypatch):
    _fake_ocr(monkeypatch, {b"https://img.test/2.jpg": "Rue des Vergers 5"})
    listing = _listing()
    assert "address_full" in listing.missing_fields
    result = await complete_address_with_ocr(listing, fetch_image=_fetch, delay_seconds=0)
    assert result.address_full == "Rue des Vergers 5"
    assert result.raw_data["address_source"] == "ocr"
    assert result.raw_data["ocr_image_url"] == "https://img.test/2.jpg"
    assert "address_full" not in result.missing_fields


async def test_adresse_existante_non_touchee(monkeypatch):
    fetched = []

    async def fetch(url):
        fetched.append(url)
        return b""

    listing = _listing(address="Chemin du Lac 1")
    assert await complete_address_with_ocr(listing, fetch_image=fetch) is listing
    assert fetched == []  # aucune photo téléchargée


async def test_sans_photo_ou_sans_texte(monkeypatch):
    _fake_ocr(monkeypatch, {})
    listing = _listing(images=())
    assert await complete_address_with_ocr(listing, fetch_image=_fetch) is listing
    listing = _listing()
    assert await complete_address_with_ocr(listing, fetch_image=_fetch, delay_seconds=0) is listing


async def test_ocr_indisponible_ou_photo_en_erreur(monkeypatch):
    def unavailable(*_a, **_k):
        raise OcrUnavailableError("absent")

    monkeypatch.setattr(normalization, "extract_text_from_image", unavailable)
    listing = _listing()
    assert await complete_address_with_ocr(listing, fetch_image=_fetch) is listing

    _fake_ocr(monkeypatch, {b"https://img.test/2.jpg": "Rue des Vergers 5"})

    async def flaky(url):
        if url.endswith("1.jpg"):
            raise OSError("réseau")
        return url.encode()

    result = await complete_address_with_ocr(listing, fetch_image=flaky, delay_seconds=0)
    assert result.address_full == "Rue des Vergers 5"


async def test_nombre_de_photos_plafonne(monkeypatch):
    _fake_ocr(monkeypatch, {})
    fetched = []

    async def fetch(url):
        fetched.append(url)
        return b"x"

    images = [f"https://img.test/{i}.jpg" for i in range(10)]
    await complete_address_with_ocr(
        _listing(images=images), fetch_image=fetch, max_images=3, delay_seconds=0
    )
    assert len(fetched) == 3


async def test_lot_desactive_par_defaut(monkeypatch):
    _fake_ocr(monkeypatch, {b"https://img.test/1.jpg": "Rue des Vergers 5"})
    batch = collection.CollectionBatch(source="t", collected_count=1, listings=[_listing()])
    same, found = await collection.apply_ocr_address_completion(batch, fetch_image=_fetch)
    assert same is batch and found == 0  # OCR_ENABLED=false
    done, found = await collection.apply_ocr_address_completion(
        batch, enabled=True, fetch_image=_fetch
    )
    assert found == 1 and done.listings[0].address_full == "Rue des Vergers 5"


def test_extract_text_sans_dependances(monkeypatch):
    import builtins

    real_import = builtins.__import__

    def no_tesseract(name, *args, **kwargs):
        if name in ("pytesseract", "PIL"):
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", no_tesseract)
    with pytest.raises(OcrUnavailableError):
        normalization.extract_text_from_image(b"...")


# --- OCR réel sur une image générée (nécessite pytesseract, Pillow et le binaire tesseract) ---


def _tesseract_ready() -> bool:
    import shutil

    try:
        import PIL  # noqa: F401
        import pytesseract  # noqa: F401
    except ImportError:
        return False
    return shutil.which("tesseract") is not None


needs_tesseract = pytest.mark.skipif(
    not _tesseract_ready(), reason="OCR non installé (pip install -e '.[ocr]' + tesseract-ocr)"
)


def _image_with_text(lines: list[str]) -> bytes:
    """PNG noir sur blanc, comme un panneau de rue photographié de face."""
    import io

    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 48)
    except OSError:
        font = ImageFont.load_default(size=48)
    image = Image.new("RGB", (1000, 90 * len(lines) + 60), "white")
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(lines):
        draw.text((40, 30 + 90 * index), line, fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


@needs_tesseract
def test_ocr_reel_lit_l_adresse_sur_une_image():
    content = _image_with_text(["A VENDRE", "Rue du Seyon 12"])
    text = normalization.extract_text_from_image(content, lang="fra")
    assert find_street_address_in_text(text) == "Rue du Seyon 12"


@needs_tesseract
async def test_ocr_reel_remplace_l_adresse_vide():
    images = {
        "https://img.test/salon.png": _image_with_text(["Salon lumineux, 4.5 pièces"]),
        "https://img.test/panneau.png": _image_with_text(["Route de Neuchâtel 25"]),
    }

    async def fetch(url):
        return images[url]

    listing = _listing(images=tuple(images))
    assert listing.address_full is None
    batch = collection.CollectionBatch(source="test", collected_count=1, listings=[listing])
    done, found = await collection.apply_ocr_address_completion(
        batch, enabled=True, fetch_image=fetch
    )
    result = done.listings[0]
    assert found == 1
    assert result.address_full == "Route de Neuchâtel 25"
    assert result.raw_data["address_source"] == "ocr"
    assert result.raw_data["ocr_image_url"] == "https://img.test/panneau.png"
    assert "address_full" not in result.missing_fields


def test_ocr_installe_dans_l_extra_et_les_images_docker():
    import tomllib
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    ocr = project["project"]["optional-dependencies"]["ocr"]
    assert any(d.startswith("pytesseract") for d in ocr)
    assert any(d.startswith("Pillow") for d in ocr)
    for dockerfile in ("Dockerfile", "Dockerfile.app"):
        content = (root / dockerfile).read_text(encoding="utf-8")
        assert "tesseract-ocr tesseract-ocr-fra" in content
        assert "ocr]'" in content
