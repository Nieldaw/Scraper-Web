import asyncio
import io
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from immo_ne_collector.scrapers.base import RawListing
from immo_ne_collector.services.images import extract_image_urls

logger = logging.getLogger(__name__)


def normalize_price_chf(value: str | int | float | None) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, int | float):
        return Decimal(str(value))
    cleaned = value.replace("CHF", "").replace("chf", "")
    cleaned = cleaned.replace("'", "").replace(" ", "").replace(".-", "")
    cleaned = cleaned.replace(",", ".")
    match = re.search(r"\d+(?:\.\d+)?", cleaned)
    if not match:
        return None
    try:
        return Decimal(match.group(0))
    except InvalidOperation:
        return None


def normalize_area_m2(value: str | int | float | None) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, int | float):
        return Decimal(str(value))
    cleaned = value.lower().replace("m2", "").replace("m²", "").strip().replace(",", ".")
    match = re.search(r"\d+(?:\.\d+)?", cleaned)
    if not match:
        return None
    return Decimal(match.group(0))


def normalize_rooms(value: str | int | float | None) -> Decimal | None:
    if value is None:
        return None
    if isinstance(value, int | float):
        return Decimal(str(value))
    cleaned = value.lower().replace("pieces", "").replace("piece", "")
    cleaned = cleaned.replace("pièces", "").replace("pièce", "")
    cleaned = cleaned.replace(",", ".")
    match = re.search(r"\d+(?:\.\d+)?", cleaned)
    if not match:
        return None
    return Decimal(match.group(0))


def normalize_city(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.strip().split())
    return cleaned or None


def normalize_postal_code(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        return None
    match = re.search(r"\b(\d{4})\b", cleaned)
    return match.group(1) if match else None


def normalize_address_full(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.strip().split()).strip(",.;")
    return cleaned or None


def normalize_title(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.strip().split())
    return cleaned or None


def normalize_property_type(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.strip().split()).lower()
    if not cleaned:
        return None

    aliases = {
        "appartement": {"appartement", "appart", "apartment", "flat"},
        "maison": {"maison", "house", "villa"},
        "immeuble": {"immeuble", "building"},
        "terrain": {"terrain", "parcelle", "land"},
    }
    for normalized, variants in aliases.items():
        if cleaned in variants:
            return normalized
    return cleaned


def normalize_description(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.strip().split())
    return cleaned or None


# Bornes de plausibilité pour une VENTE en Suisse (CHF). Hors bornes -> prix écarté + signalé.
MIN_PLAUSIBLE_SALE_PRICE_CHF = Decimal("20000")
MAX_PLAUSIBLE_SALE_PRICE_CHF = Decimal("50000000")
# Prix au m² suspect (signalé, mais conservé).
MIN_PLAUSIBLE_PRICE_PER_M2 = Decimal("500")
MAX_PLAUSIBLE_PRICE_PER_M2 = Decimal("40000")

_NPA_CITY_RE = re.compile(r"\b([1-9]\d{3})\s+([A-Za-zÀ-ÿ][A-Za-zÀ-ÿ'’ .\-/]*)")


def validate_sale_price(
    price: Decimal | None, area_m2: Decimal | None
) -> tuple[Decimal | None, str | None]:
    """Retourne (prix retenu, anomalie). Un prix hors bornes est écarté (None)."""
    if price is None:
        return None, None
    if price < MIN_PLAUSIBLE_SALE_PRICE_CHF:
        return None, "price_too_low"
    if price > MAX_PLAUSIBLE_SALE_PRICE_CHF:
        return None, "price_too_high"
    if area_m2 and area_m2 > 0:
        per_m2 = price / area_m2
        if per_m2 < MIN_PLAUSIBLE_PRICE_PER_M2:
            return price, "price_per_m2_low"
        if per_m2 > MAX_PLAUSIBLE_PRICE_PER_M2:
            return price, "price_per_m2_high"
    return price, None


def split_postal_and_city(*texts: str | None) -> tuple[str | None, str | None]:
    """Extrait (NPA, ville) du premier texte contenant « 2000 Neuchâtel » (ou « 2000 Neuchâtel, rue… »)."""
    for text in texts:
        if not text:
            continue
        for chunk in re.split(r"[,;|\n]", text):
            match = _NPA_CITY_RE.search(chunk)
            if match:
                city = " ".join(match.group(2).split()).strip(" -/.")
                if city:
                    return match.group(1), city
    return None, None


class NormalizedListing(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    source_listing_id: str | None
    url: str
    title: str | None
    property_type: str | None
    price_chf: Decimal | None
    rooms: Decimal | None
    living_area_m2: Decimal | None
    address_full: str | None
    city: str | None
    postal_code: str | None
    description: str | None
    raw_data: dict[str, Any] = Field(default_factory=dict)
    fetched_at: datetime
    missing_fields: list[str] = Field(default_factory=list)


IMPORTANT_FIELDS = (
    "title",
    "property_type",
    "price_chf",
    "city",
    "address_full",
)


def normalize_raw_listing(listing: RawListing) -> NormalizedListing:
    area = normalize_area_m2(listing.living_area_raw)
    price, price_anomaly = validate_sale_price(normalize_price_chf(listing.price_raw), area)
    city = normalize_city(listing.city_raw)
    postal_code = normalize_postal_code(listing.postal_code_raw)
    raw_data = dict(listing.raw_data)
    if price_anomaly:
        raw_data["price_anomaly"] = price_anomaly
        raw_data["price_raw_original"] = listing.price_raw
    # Ville/NPA : « 2000 Neuchâtel » dans la ville ou l'adresse sert à compléter ou nettoyer.
    npa, npa_city = split_postal_and_city(listing.city_raw, listing.address_raw)
    if postal_code is None and npa:
        postal_code = npa
    if npa_city and (city is None or (npa and npa in (listing.city_raw or ""))):
        city = npa_city
    normalized = NormalizedListing(
        source=listing.source,
        source_listing_id=listing.source_listing_id,
        url=listing.url,
        title=normalize_title(listing.title),
        property_type=normalize_property_type(listing.property_type),
        price_chf=price,
        rooms=normalize_rooms(listing.rooms_raw),
        living_area_m2=area,
        address_full=normalize_address_full(listing.address_raw),
        city=city,
        postal_code=postal_code,
        description=normalize_description(listing.description_raw),
        raw_data=raw_data,
        fetched_at=listing.fetched_at,
    )
    missing_fields = [field for field in IMPORTANT_FIELDS if getattr(normalized, field) is None]
    return normalized.model_copy(update={"missing_fields": missing_fields})


# --- OCR des photos : retrouver une adresse manquante (panneau de rue) ----------------------
#
# Étape facultative (OCR_ENABLED=true), appliquée après le filtrage canton/vente et avant la
# persistance. Elle ne remplit que ``address_full`` quand il est vide, et marque la provenance
# dans ``raw_data`` (``address_source = "ocr"``) : une adresse lue sur une photo reste à vérifier.

MAX_IMAGE_BYTES = 5 * 1024 * 1024
IMAGE_TIMEOUT_SECONDS = 10.0
IMAGE_DELAY_SECONDS = 0.5

_STREET_TYPES = (
    r"rue|route|rte|chemin|ch|avenue|av|boulevard|bd|place|pl|ruelle|impasse|all[ée]e|quai"
    r"|sentier|passage|faubourg|fbg|promenade|esplanade|rampe|mont[ée]e|cour|square|clos"
)
_NAME_WORD = r"(?:[dl][\'’]\s?)?[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ\'’.-]*"
_HOUSE_NUMBER = r"(?:[ ,]+(?P<number>\d{1,4}\s?[a-dA-D]?)\b)?"
_FR_STREET_RE = re.compile(
    rf"\b(?P<street>(?:{_STREET_TYPES})\.?\s+{_NAME_WORD}(?:\s+{_NAME_WORD}){{0,4}})"
    + _HOUSE_NUMBER,
    re.IGNORECASE,
)
_DE_STREET_RE = re.compile(
    r"\b(?P<street>[A-ZÄÖÜ][a-zäöüß-]{2,}(?:strasse|straße|str\.|weg|gasse|platz))" + _HOUSE_NUMBER
)
_TRAILING_NOISE = re.compile(r"[\s.,;:\-’\']+$")


class OcrUnavailableError(RuntimeError):
    """pytesseract, Pillow ou le binaire tesseract ne sont pas installés."""


def extract_text_from_image(image: bytes | str | Path, *, lang: str = "fra") -> str:
    """Texte lu par OCR (tesseract) dans une image (octets ou chemin de fichier).

    Lève ``OcrUnavailableError`` si l'OCR n'est pas installé ; ``ValueError`` si l'image est
    illisible.
    """
    try:
        import pytesseract
        from PIL import Image, ImageOps, UnidentifiedImageError
    except ImportError as exc:  # dépendances facultatives : pip install -e '.[ocr]'
        raise OcrUnavailableError("pytesseract/Pillow absents (pip install -e '.[ocr]')") from exc

    source = io.BytesIO(image) if isinstance(image, bytes) else Path(image)
    try:
        with Image.open(source) as img:
            prepared = ImageOps.grayscale(ImageOps.exif_transpose(img))
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError(f"image illisible : {exc}") from exc
    try:
        return pytesseract.image_to_string(prepared, lang=lang)
    except pytesseract.TesseractNotFoundError as exc:
        raise OcrUnavailableError("binaire tesseract introuvable") from exc


def find_street_address_in_text(text: str | None) -> str | None:
    """Première adresse de rue plausible (« Rue du Seyon 12 », « Bahnhofstrasse 3 ») du texte."""
    if not text:
        return None
    for line in text.splitlines():
        line = " ".join(line.split())
        if len(line) < 6:
            continue
        for pattern in (_FR_STREET_RE, _DE_STREET_RE):
            match = pattern.search(line)
            if not match:
                continue
            street = _TRAILING_NOISE.sub("", match.group("street"))
            letters = sum(ch.isalpha() for ch in street)
            if letters < 6:  # « Rue A » : bruit d'OCR
                continue
            street = street[0].upper() + street[1:]
            number = match.group("number")
            return f"{street} {number.replace(' ', '')}" if number else street
    return None


_GPS_IFD = 0x8825  # bloc EXIF « GPSInfo »


def _dms_to_degrees(value: Any) -> float | None:
    """(degrés, minutes, secondes) EXIF -> degrés décimaux."""
    try:
        degrees, minutes, seconds = (float(part) for part in value)
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    if not (0 <= minutes < 60 and 0 <= seconds < 60):
        return None
    return degrees + minutes / 60 + seconds / 3600


def extract_gps_from_image(image: bytes | str | Path) -> tuple[float, float] | None:
    """(latitude, longitude) des métadonnées EXIF GPS d'une photo, sinon ``None``.

    Les portails recompressent souvent les photos et suppriment ces métadonnées : l'absence de
    GPS est le cas courant. Ne lève jamais (image illisible ou Pillow absent -> ``None``).
    """
    try:
        from PIL import Image, UnidentifiedImageError
    except ImportError:
        return None
    source = io.BytesIO(image) if isinstance(image, bytes) else Path(image)
    try:
        with Image.open(source) as img:
            gps = dict(img.getexif().get_ifd(_GPS_IFD))
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        return None
    lat, lon = _dms_to_degrees(gps.get(2)), _dms_to_degrees(gps.get(4))
    if lat is None or lon is None or (lat == 0 and lon == 0):  # 0/0 : GPS non verrouillé
        return None
    if str(gps.get(1, "N")).strip().upper().startswith("S"):
        lat = -lat
    if str(gps.get(3, "E")).strip().upper().startswith("W"):
        lon = -lon
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return round(lat, 7), round(lon, 7)


ImageFetcher = Callable[[str], Awaitable[bytes | None]]
# (lat, lon) -> adresse ; par défaut geocoding.reverse_geocode_address (geo.admin.ch).
ReverseGeocoder = Callable[[float, float], Awaitable[Any]]


async def fetch_image_bytes(url: str) -> bytes | None:
    """Télécharge une image (http/https, 5 Mo max). ``None`` si ce n'est pas une image."""
    import httpx

    async with httpx.AsyncClient(timeout=IMAGE_TIMEOUT_SECONDS, follow_redirects=True) as client:
        async with client.stream("GET", url) as response:
            response.raise_for_status()
            if not response.headers.get("content-type", "").startswith("image/"):
                return None
            chunks: list[bytes] = []
            size = 0
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > MAX_IMAGE_BYTES:
                    return None
                chunks.append(chunk)
            return b"".join(chunks)


def _with_address(
    listing: NormalizedListing, address: str, extra: dict[str, Any], **fields: Any
) -> NormalizedListing:
    missing = [
        name
        for name in listing.missing_fields
        if name != "address_full" and not (name in fields and fields[name])
    ]
    return listing.model_copy(
        update={
            "address_full": address,
            "raw_data": {**listing.raw_data, **extra},
            "missing_fields": missing,
            **{name: value for name, value in fields.items() if value},
        }
    )


async def _address_from_exif(
    listing: NormalizedListing, content: bytes, url: str, reverse: ReverseGeocoder
) -> NormalizedListing | None:
    """Adresse via les coordonnées GPS EXIF de la photo (``None`` si rien d'exploitable)."""
    coords = await asyncio.to_thread(extract_gps_from_image, content)
    if coords is None:
        return None
    found = await reverse(*coords)
    if found is None:
        return None
    # Photo prise ailleurs (photo d'illustration, agence…) : le NPA de l'annonce fait foi.
    if listing.postal_code and found.postal_code and found.postal_code != listing.postal_code:
        logger.info("EXIF ignoré (%s) : NPA %s ≠ %s", url, found.postal_code, listing.postal_code)
        return None
    extra = {
        "address_source": "exif",
        "exif_image_url": url,
        "exif_lat": coords[0],
        "exif_lon": coords[1],
        "exif_address": found.full,
        "exif_distance_m": found.distance_m,
        "exif_egid": found.egid,
    }
    return _with_address(
        listing,
        found.street_address,
        extra,
        city=None if listing.city else found.city,
        postal_code=None if listing.postal_code else found.postal_code,
    )


async def complete_address_with_ocr(
    listing: NormalizedListing,
    *,
    lang: str = "fra",
    max_images: int = 3,
    fetch_image: ImageFetcher | None = None,
    delay_seconds: float = IMAGE_DELAY_SECONDS,
    use_exif: bool = True,
    reverse_geocode: ReverseGeocoder | None = None,
) -> NormalizedListing:
    """Si l'adresse manque et qu'une photo existe, la cherche dans les photos.

    Pour chaque photo, dans l'ordre :

    1. **EXIF** : coordonnées GPS de la photo -> bâtiment le plus proche (geo.admin.ch, RegBL) ;
       ``address_source = "exif"``. Précis, mais rare (métadonnées souvent supprimées) ;
    2. **OCR** : panneau de rue lu par tesseract ; ``address_source = "ocr"``.

    Ne lève jamais : en cas d'échec, l'annonce est renvoyée inchangée. L'adresse OCR ne
    contient le numéro que s'il figure à côté du nom de rue ; sans numéro, le bien reste
    « Adresse manquante » pour SITN.
    """
    if listing.address_full:
        return listing
    urls = extract_image_urls(listing.raw_data, limit=max(0, max_images))
    if not urls:
        return listing
    fetch = fetch_image or fetch_image_bytes
    if use_exif and reverse_geocode is None:
        from immo_ne_collector.services.geocoding import reverse_geocode_address

        reverse_geocode = reverse_geocode_address
    ocr_available = True
    for index, url in enumerate(urls):
        if index and delay_seconds > 0:
            await asyncio.sleep(delay_seconds)
        try:
            content = await fetch(url)
        except Exception as exc:  # réseau : on passe à la photo suivante
            logger.debug("Photo ignorée (%s) : %s", url, exc)
            continue
        if not content:
            continue
        if use_exif:
            try:
                completed = await _address_from_exif(listing, content, url, reverse_geocode)
            except Exception as exc:  # geo.admin.ch injoignable : on tente l'OCR
                logger.debug("EXIF ignoré pour %s : %s", url, exc)
                completed = None
            if completed is not None:
                return completed
        if not ocr_available:
            continue
        try:
            text = await asyncio.to_thread(extract_text_from_image, content, lang=lang)
        except OcrUnavailableError as exc:
            logger.warning("OCR indisponible : %s", exc)
            ocr_available = False  # l'EXIF des photos suivantes reste utile
            continue
        except Exception as exc:  # image illisible… : on passe à la photo suivante
            logger.debug("OCR ignoré pour %s : %s", url, exc)
            continue
        address = find_street_address_in_text(text)
        if address:
            extra = {"address_source": "ocr", "ocr_image_url": url, "ocr_address": address}
            return _with_address(listing, address, extra)
    return listing
