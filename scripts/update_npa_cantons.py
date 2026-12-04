"""Régénère ``services/npa_cantons_data.py`` depuis l'Annuaire officiel des localités (swisstopo).

Source : « Répertoire officiel des localités » (Office fédéral de topographie swisstopo),
données ouvertes, mises à jour plusieurs fois par an :
https://data.geo.admin.ch/ch.swisstopo-vd.ortschaftenverzeichnis_plz/

Chaque ligne du CSV donne une localité, son NPA, sa commune, son canton et la part des adresses
du NPA qui s'y trouvent (``Adressenanteil``). Le script en tire :
- ``NPA_CANTONS`` : NPA → canton quand un canton regroupe au moins ``DOMINANT_SHARE`` des
  adresses du NPA (presque tous les cas) ;
- ``ROMANDY_LOCALITIES`` : localité ou commune romande normalisée → cantons (« FR » ou « FR,VD »),
  pour pré-filtrer des annonces dont seule la localité est connue (URL du sitemap Aclado) ;
- ``SHARED_NPA_LOCALITIES`` : pour les NPA partagés (ex. 1290 Versoix GE / Chavannes-des-Bois VD),
  localité ou commune normalisée → canton, pour trancher avec le nom de la localité de l'annonce.

Usage :
    python3 scripts/update_npa_cantons.py                 # télécharge le fichier swisstopo
    python3 scripts/update_npa_cantons.py --csv AMTOVZ_CSV_LV95.csv
"""

from __future__ import annotations

import argparse
import csv
import io
import sys
import zipfile
from collections import defaultdict
from datetime import date
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from immo_ne_collector.services.npa_cantons import (  # noqa: E402
    DOMINANT_SHARE,
    normalize_locality,
)

SOURCE_URL = (
    "https://data.geo.admin.ch/ch.swisstopo-vd.ortschaftenverzeichnis_plz/"
    "ortschaftenverzeichnis_plz/ortschaftenverzeichnis_plz_2056.csv.zip"
)
OUTPUT = ROOT / "src" / "immo_ne_collector" / "services" / "npa_cantons_data.py"


def _download_csv() -> str:
    response = httpx.get(
        SOURCE_URL,
        timeout=90,
        follow_redirects=True,
        headers={"User-Agent": "ImmoNECollector/0.1 (+local-test)"},
    )
    response.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        name = next(n for n in archive.namelist() if n.lower().endswith(".csv"))
        return archive.read(name).decode("utf-8-sig")


def _share(value: str) -> float:
    try:
        return float(value.replace("%", "").replace(",", ".").strip() or 0)
    except ValueError:
        return 0.0


def _dominant(per_canton: dict[str, float]) -> str | None:
    """Canton qui regroupe au moins DOMINANT_SHARE des adresses, sinon None."""
    total = sum(per_canton.values())
    canton, best = max(per_canton.items(), key=lambda item: item[1])
    if len(per_canton) == 1 or (total > 0 and best / total >= DOMINANT_SHARE):
        return canton
    return None


ROMANDY = ("GE", "VD", "NE", "JU", "FR", "VS")


def build_tables(
    csv_text: str,
) -> tuple[dict[str, str], dict[str, dict[str, str]], dict[str, str]]:
    rows = list(csv.DictReader(io.StringIO(csv_text), delimiter=";"))
    if not rows or "PLZ4" not in rows[0] or "Kantonskürzel" not in rows[0]:
        raise ValueError("Format inattendu : colonnes PLZ4 / Kantonskürzel absentes.")
    shares: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    romandy_names: dict[str, set[str]] = defaultdict(set)
    names: dict[str, dict[str, dict[str, float]]] = defaultdict(
        lambda: defaultdict(lambda: defaultdict(float))
    )
    for row in rows:
        npa = row["PLZ4"].strip()
        canton = row["Kantonskürzel"].strip().upper()
        if not (npa.isdigit() and len(npa) == 4 and canton):
            continue
        share = _share(row.get("Adressenanteil", ""))
        shares[npa][canton] += share
        for name in {normalize_locality(row.get(f)) for f in ("Ortschaftsname", "Gemeindename")}:
            if name:
                names[npa][name][canton] += share
                if canton in ROMANDY:
                    romandy_names[name].add(canton)

    npa_cantons: dict[str, str] = {}
    shared: dict[str, dict[str, str]] = {}
    for npa, per_canton in shares.items():
        canton = _dominant(per_canton)
        if canton is not None:
            npa_cantons[npa] = canton
            continue
        shared[npa] = {
            name: dominant
            for name, per_name in sorted(names[npa].items())
            if (dominant := _dominant(per_name)) is not None
        }
    localities = {name: ",".join(sorted(c)) for name, c in sorted(romandy_names.items())}
    return dict(sorted(npa_cantons.items())), dict(sorted(shared.items())), localities


def render(
    npa_cantons: dict[str, str], shared: dict[str, dict[str, str]], localities: dict[str, str]
) -> str:
    by_canton: dict[str, list[str]] = defaultdict(list)
    for npa, canton in npa_cantons.items():
        by_canton[canton].append(npa)
    lines = [
        '"""Fichier généré par ``scripts/update_npa_cantons.py`` : ne pas modifier à la main.',
        "",
        "Source : Répertoire officiel des localités, swisstopo (données ouvertes),",
        f"extrait le {date.today().isoformat()}.",
        f"{len(npa_cantons)} NPA à canton unique ou dominant, {len(shared)} NPA partagés entre",
        "cantons (tranchés par le nom de la localité).",
        '"""',
        "",
        "# fmt: off",
        "_NPA_BY_CANTON: dict[str, str] = {",
    ]
    for canton in sorted(by_canton):
        npas = by_canton[canton]
        lines.append(f'    "{canton}": (')
        for start in range(0, len(npas), 15):
            lines.append(f'        "{" ".join(npas[start:start + 15])} "')
        lines.append("    ),")
    lines += [
        "}",
        "",
        "NPA_CANTONS: dict[str, str] = {",
        "    npa: canton for canton, npas in _NPA_BY_CANTON.items() for npa in npas.split()",
        "}",
        "",
        "SHARED_NPA_LOCALITIES: dict[str, dict[str, str]] = {",
    ]
    for npa, by_name in shared.items():
        lines.append(f'    "{npa}": {{')
        for name, canton in by_name.items():
            lines.append(f'        "{name}": "{canton}",')
        lines.append("    },")
    lines += ["}", "", "ROMANDY_LOCALITIES: dict[str, str] = {"]
    lines += [f'    "{name}": "{cantons}",' for name, cantons in localities.items()]
    lines += ["}", "# fmt: on", ""]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--csv", type=Path, help="CSV swisstopo déjà téléchargé (AMTOVZ_CSV_*)")
    args = parser.parse_args(argv)
    csv_text = (
        args.csv.read_text(encoding="utf-8-sig") if args.csv else _download_csv()
    )
    npa_cantons, shared, localities = build_tables(csv_text)
    OUTPUT.write_text(render(npa_cantons, shared, localities), encoding="utf-8")
    print(
        f"{OUTPUT.relative_to(ROOT)} : {len(npa_cantons)} NPA, {len(shared)} NPA partagés, "
        f"{len(localities)} localités romandes."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
