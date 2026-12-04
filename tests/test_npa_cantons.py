"""Canton d'un NPA (Répertoire officiel des localités swisstopo) et détection du canton."""

from __future__ import annotations

import pytest

from immo_ne_collector.services.npa_cantons import canton_for_postal_code, normalize_locality
from immo_ne_collector.services.npa_cantons_data import NPA_CANTONS
from immo_ne_collector.services.source_config import CANTON_MATCHERS, infer_detected_canton

NO_URL = "https://www.example.test/annonce/1"


@pytest.mark.parametrize(
    ("npa", "canton"),
    [
        ("1820", "VD"),  # Montreux : « 18 » absent de l'ancienne table
        ("1800", "VD"),  # Vevey
        ("1860", "VD"),  # Aigle
        ("1880", "VD"),  # Bex
        ("1870", "VS"),  # Monthey
        ("1868", "VS"),  # Collombey
        ("1530", "VD"),  # Payerne
        ("1470", "FR"),  # Estavayer-le-Lac (enclave FR en zone 14xx)
        ("1630", "FR"),  # Bulle
        ("1660", "VD"),  # Château-d'Œx (16xx mais VD)
        ("3280", "FR"),  # Morat (3xxx mais FR)
        ("2525", "NE"),  # Le Landeron (25xx mais NE)
        ("2340", "JU"),  # Le Noirmont (23xx mais JU)
        ("2502", "BE"),  # Bienne
        ("2610", "BE"),  # Saint-Imier
        ("1201", "GE"),
        ("2000", "NE"),
    ],
)
def test_official_npa_table(npa, canton):
    assert canton_for_postal_code(npa) == canton


def test_npa_formats_and_unknowns():
    assert canton_for_postal_code("CH-2000") == "NE"
    assert canton_for_postal_code(" 2000 ") == "NE"
    assert canton_for_postal_code("9999") is None
    assert canton_for_postal_code("200") is None
    assert canton_for_postal_code(None) is None
    assert len(NPA_CANTONS) > 3000


def test_shared_npa_is_resolved_by_locality_only():
    # 1290 : Versoix (GE) et Chavannes-des-Bois (VD) partagent le NPA.
    assert canton_for_postal_code("1290") is None
    assert canton_for_postal_code("1290", "Versoix") == "GE"
    assert canton_for_postal_code("1290", "Chavannes-des-Bois") == "VD"
    assert canton_for_postal_code("1290", "1290 Chavannes des Bois VD") == "VD"
    assert canton_for_postal_code("2345", "Les Breuleux") == "JU"
    assert canton_for_postal_code("1290", "Ailleurs") is None


def test_normalize_locality():
    assert normalize_locality("Château-d'Œx") == "chateau d œx"
    assert normalize_locality("  Chavannes-des-Bois ") == "chavannes des bois"


def test_infer_detected_canton_uses_official_npa():
    assert infer_detected_canton(url=NO_URL, city="Montreux", postal_code="1820") == (
        "VD",
        "postal_code",
    )
    assert infer_detected_canton(url=NO_URL, city=None, postal_code="1470") == ("FR", "postal_code")


def test_npa_outside_romandy_is_unknown_without_source_fallback():
    detected, reason = infer_detected_canton(
        url=NO_URL, city="Biel/Bienne", postal_code="2502", fallback_canton="NE"
    )
    assert (detected, reason) == ("unknown", "postal_code_outside_romandy")


def test_npa_beats_substring_city_keyword():
    # « sion » est un mot-clé VS trouvé par sous-chaîne dans « Pension » ; le NPA tranche.
    detected, _ = infer_detected_canton(url=NO_URL, city="Pension Lausanne", postal_code="1003")
    assert detected == "VD"


def test_canton_matchers_follow_official_npa():
    assert CANTON_MATCHERS["VD"](NO_URL, "Montreux", "1820")
    assert not CANTON_MATCHERS["VS"](NO_URL, "Montreux", "1820")
    assert CANTON_MATCHERS["VS"](NO_URL, "Monthey", "1870")
    # La Neuveville (BE) n'est pas neuchâteloise malgré la proximité.
    assert not CANTON_MATCHERS["NE"](NO_URL, "La Neuveville", "2520")
    # NPA partagé sans localité exploitable : repli sur les mots-clés.
    assert CANTON_MATCHERS["GE"](NO_URL, "Geneve", "1290")
