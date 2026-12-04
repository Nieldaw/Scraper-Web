"""Démo de l'OCR : insère un faux bien SANS adresse dont une photo montre « Rue du Seyon 12 ».

Le script génère deux photos (un salon sans texte, un panneau avec l'adresse) dans
web/static/demo/, fait passer l'annonce par le vrai pipeline (normalisation, OCR des photos,
persistance), puis affiche l'adresse retrouvée. Le bien apparaît ensuite dans l'interface sous
le titre « [DEMO OCR] … » ; son adresse est marquée raw_data.address_source = "ocr".

    python scripts/seed_ocr_test.py           # insère (ou met à jour) le bien de test
    python scripts/seed_ocr_test.py --clear   # le supprime

Nécessite pytesseract, Pillow et le binaire tesseract (déjà dans les images Docker). L'OCR est
forcé pour ce bien, même si OCR_ENABLED=false. Attention : pytest vide la base, ce qui efface
aussi ce bien.
"""

import argparse
import asyncio
import io
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from sqlalchemy import delete  # noqa: E402

from immo_ne_collector.db import AsyncSessionLocal  # noqa: E402
from immo_ne_collector.models import Property  # noqa: E402
from immo_ne_collector.scrapers.base import RawListing  # noqa: E402
from immo_ne_collector.services.collection import (  # noqa: E402
    CollectionBatch,
    apply_ocr_address_completion,
)
from immo_ne_collector.services.normalization import normalize_raw_listing  # noqa: E402
from immo_ne_collector.services.persistence import persist_collection_batch  # noqa: E402

TITLE = "[DEMO OCR] Appartement 3.5 pièces, centre-ville"
SOURCE = "demo_ocr"
LISTING_URL = "https://example.org/demo-ocr/1"
EXPECTED_ADDRESS = "Rue du Seyon 12"
STATIC_DIR = ROOT / "src" / "immo_ne_collector" / "web" / "static" / "demo"
BASE_URL = "http://localhost:8000/static/demo"
# Le salon d'abord : l'OCR doit l'ignorer (aucune adresse) et trouver la rue sur le panneau.
PHOTOS = {
    "ocr_test_salon.png": ["Salon lumineux", "3.5 pièces, 82 m2"],
    "ocr_test_panneau.png": ["A VENDRE", EXPECTED_ADDRESS, "2000 Neuchâtel"],
}


def _render(lines: list[str]) -> bytes:
    """PNG noir sur blanc, comme un panneau photographié de face."""
    from PIL import Image, ImageDraw, ImageFont

    try:
        font = ImageFont.truetype("DejaVuSans.ttf", 56)
    except OSError:
        font = ImageFont.load_default(size=56)
    image = Image.new("RGB", (1200, 110 * len(lines) + 80), "white")
    draw = ImageDraw.Draw(image)
    for index, line in enumerate(lines):
        draw.text((60, 40 + 110 * index), line, fill="black", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def write_photos() -> list[str]:
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    for name, lines in PHOTOS.items():
        (STATIC_DIR / name).write_bytes(_render(lines))
    return [f"{BASE_URL}/{name}" for name in PHOTOS]


async def _read_local_photo(url: str) -> bytes:
    """Lit la photo sur le disque : pas besoin que le serveur web tourne."""
    return (STATIC_DIR / url.rsplit("/", 1)[-1]).read_bytes()


async def seed() -> int:
    urls = write_photos()
    raw = RawListing(
        source=SOURCE,
        source_listing_id="demo-ocr-1",
        url=LISTING_URL,
        title=TITLE,
        property_type="appartement",
        price_raw="CHF 695'000.-",
        rooms_raw="3.5",
        living_area_raw="82 m²",
        address_raw=None,  # c'est tout l'intérêt : l'adresse n'est que sur la photo
        city_raw="Neuchâtel",
        postal_code_raw="2000",
        description_raw="Bien de démonstration pour tester l'OCR des photos.",
        raw_data={"images": urls, "detected_canton": "NE", "transaction_type": "sale"},
        fetched_at=datetime.now(UTC),
    )
    listing = normalize_raw_listing(raw)
    batch = CollectionBatch(source=SOURCE, collected_count=1, listings=[listing])
    batch, found = await apply_ocr_address_completion(
        batch, enabled=True, fetch_image=_read_local_photo
    )
    result = batch.listings[0]
    print(f"OCR : {found} adresse(s) trouvée(s) -> {result.address_full!r}")
    if result.address_full:
        print(f"  photo utilisée : {result.raw_data.get('ocr_image_url')}")
    persistence = await persist_collection_batch(batch)
    print(f"Base : {persistence}")
    print(f"Ouvrez l'interface et cherchez « {TITLE} ».")
    return 0 if result.address_full == EXPECTED_ADDRESS else 1


async def clear() -> int:
    async with AsyncSessionLocal() as session:
        deleted = await session.execute(delete(Property).where(Property.title == TITLE))
        await session.commit()
    for name in PHOTOS:
        (STATIC_DIR / name).unlink(missing_ok=True)
    print(f"{deleted.rowcount} bien(s) de démo OCR supprimé(s).")
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--clear", action="store_true", help="supprime le bien de démo OCR")
    args = parser.parse_args()
    sys.exit(asyncio.run(clear() if args.clear else seed()))
