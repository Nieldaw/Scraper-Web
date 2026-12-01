"""Fabrique `dist/immo-collector.zip` : le dossier à envoyer à un utilisateur non développeur.

Le ZIP ne contient que ce qui sert à lancer l'application avec Docker (pas de tests, de docs
internes, de données ni d'outils de développement). Les scripts Windows sont écrits en CRLF.

Le contenu est pris dans le **dernier commit** (HEAD), pas dans le dossier de travail : les essais
locaux non commités (fichiers modifiés, copies ``*.bak``, scripts d'essai pouvant contenir un
jeton…) ne partent jamais dans le ZIP. Commitez d'abord ce que vous voulez livrer.

    python scripts/build_package.py                  # -> dist/immo-collector.zip (depuis HEAD)
    python scripts/build_package.py --working-tree   # depuis le dossier de travail (déconseillé)
"""

import argparse
import subprocess
import zipfile
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOP = "immo-collector"

FILES = [
    "Dockerfile.app",
    "docker-compose.app.yml",
    ".dockerignore",
    "pyproject.toml",
    "alembic.ini",
    "demarrer.bat",
    "arreter.bat",
    "start.sh",
    "stop.sh",
    "LISEZMOI.txt",
    "GUIDE_UTILISATEUR.md",
    "mise_a_jour_quotidienne.bat",
    "planifier_mise_a_jour.bat",
]
DIRS = ["src", "scripts", "migrations"]
EXCLUDE_NAMES = {"__pycache__", "seed_demo.py", "build_package.py", "test_apify.py"}
EXCLUDE_SUFFIXES = (".pyc", ".pyo", ".bak")
EXECUTABLE = {"start.sh", "stop.sh"}
CRLF = (".bat",)


def _skip(path: Path) -> bool:
    return (
        any(part in EXCLUDE_NAMES or part.endswith(".egg-info") for part in path.parts)
        or path.suffix in EXCLUDE_SUFFIXES
    )


def _wanted(relative: Path) -> bool:
    if _skip(relative):
        return False
    return relative.as_posix() in FILES or relative.parts[0] in DIRS


def _git(*args: str) -> bytes:
    return subprocess.run(
        ["git", "-c", f"safe.directory={ROOT}", "-C", str(ROOT), *args],
        check=True,
        capture_output=True,
    ).stdout


def committed_files(rev: str = "HEAD") -> dict[Path, Callable[[], bytes]]:
    """Fichiers à livrer tels qu'ils sont dans le commit `rev` (chemin relatif -> lecture)."""
    listed = _git("ls-tree", "-r", "--name-only", "-z", rev).decode().split("\0")
    files = {Path(name): name for name in listed if name and _wanted(Path(name))}
    missing = [name for name in FILES if Path(name) not in files]
    if missing:
        raise FileNotFoundError(f"Fichier(s) absent(s) du commit {rev} : {', '.join(missing)}")
    return {
        path: (lambda name=name: _git("show", f"{rev}:{name}"))
        for path, name in sorted(files.items())
    }


def working_tree_files() -> dict[Path, Callable[[], bytes]]:
    found: list[Path] = []
    for name in FILES:
        path = ROOT / name
        if not path.is_file():
            raise FileNotFoundError(f"Fichier manquant pour le paquet : {name}")
        found.append(path)
    for directory in DIRS:
        for path in sorted((ROOT / directory).rglob("*")):
            if path.is_file() and not _skip(path.relative_to(ROOT)):
                found.append(path)
    return {path.relative_to(ROOT): path.read_bytes for path in found}


def uncommitted_changes() -> list[str]:
    """Fichiers livrables modifiés ou non suivis : ils ne seront pas dans le ZIP."""
    status = _git("status", "--porcelain", "-z", "--untracked-files=all").decode().split("\0")
    return sorted(entry[3:] for entry in status if len(entry) > 3 and _wanted(Path(entry[3:])))


def _payload(path: Path, data: bytes) -> bytes:
    if path.suffix in CRLF:  # cmd.exe est fragile avec des fins de ligne LF (étiquettes goto)
        data = data.replace(b"\r\n", b"\n").replace(b"\n", b"\r\n")
    return data


def build(output: Path, *, working_tree: bool = False) -> Path:
    files = working_tree_files() if working_tree else committed_files()
    output.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output, "w", zipfile.ZIP_DEFLATED) as archive:
        for relative, read in files.items():
            info = zipfile.ZipInfo(f"{TOP}/{relative.as_posix()}", date_time=(2026, 1, 1, 0, 0, 0))
            mode = 0o755 if relative.name in EXECUTABLE else 0o644
            info.external_attr = (0o100000 | mode) << 16
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, _payload(relative, read()))
        # Dossier de données vide (exports CSV, cache, journaux), monté par Docker.
        for sub in ("data/exports", "data/cache/html", "data/logs"):
            archive.writestr(f"{TOP}/{sub}/.gitkeep", b"")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "dist" / f"{TOP}.zip")
    parser.add_argument(
        "--working-tree",
        action="store_true",
        help="prendre le dossier de travail au lieu du dernier commit (essais non commités inclus)",
    )
    args = parser.parse_args()
    if not args.working_tree:
        pending = uncommitted_changes()
        if pending:
            print("Non commités, donc absents du ZIP (version du dernier commit utilisée) :")
            for name in pending:
                print(f"  - {name}")
    target = build(args.output, working_tree=args.working_tree)
    print(f"{target} ({target.stat().st_size / 1024:.0f} Ko)")
