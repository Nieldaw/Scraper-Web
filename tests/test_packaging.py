import importlib.util
import zipfile
from pathlib import Path

import yaml

_spec = importlib.util.spec_from_file_location(
    "build_package", Path(__file__).resolve().parents[1] / "scripts" / "build_package.py"
)
build_package = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(build_package)

ROOT = build_package.ROOT


def test_compose_app_is_valid_and_not_exposed_on_the_network():
    compose = yaml.safe_load((ROOT / "docker-compose.app.yml").read_text(encoding="utf-8"))
    assert set(compose["services"]) == {"db", "app"}
    assert compose["services"]["app"]["ports"] == ["127.0.0.1:8000:8000"]
    assert "ports" not in compose["services"]["db"]  # la base n'est pas publiée
    assert compose["services"]["app"]["depends_on"]["db"]["condition"] == "service_healthy"


def test_dockerfile_copies_everything_the_app_needs():
    text = (ROOT / "Dockerfile.app").read_text(encoding="utf-8")
    for needed in (
        "pyproject.toml",
        "alembic.ini",
        "src",
        "scripts",
        "migrations",
        "alembic upgrade head",
    ):
        assert needed in text
    for path in ("pyproject.toml", "alembic.ini", "src", "scripts", "migrations"):
        assert (ROOT / path).exists()


def test_package_contents_and_line_endings(tmp_path):
    archive = build_package.build(tmp_path / "pkg.zip")
    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())
        for needed in (
            "demarrer.bat",
            "arreter.bat",
            "start.sh",
            "docker-compose.app.yml",
            "Dockerfile.app",
            "alembic.ini",
            "migrations/env.py",
            "scripts/collect_sale_by_canton.py",
            "src/immo_ne_collector/main.py",
            "src/immo_ne_collector/web/static/tour.js",
            "src/immo_ne_collector/web/templates/base.html",
            "GUIDE_UTILISATEUR.md",
            "mise_a_jour_quotidienne.bat",
            "scripts/daily_update.py",
        ):
            assert f"immo-collector/{needed}" in names, needed
        assert not [n for n in names if "__pycache__" in n or "egg-info" in n or "seed_demo" in n]
        bat = z.read("immo-collector/demarrer.bat")
        assert b"\r\n" in bat and b"\n" not in bat.replace(b"\r\n", b"")  # CRLF partout
        assert b"\r" not in z.read("immo-collector/start.sh")


def test_windows_launcher_checks_docker_then_builds_then_opens_browser():
    bat = (ROOT / "demarrer.bat").read_text(encoding="utf-8")
    assert (
        bat.index("docker info")
        < bat.index("up -d --build")
        < bat.index('start "" http://localhost:8000')
    )
    assert "/health" in bat  # n'ouvre le navigateur qu'une fois l'application prête
    assert all(ord(c) < 128 for c in bat)  # ASCII : pas de caractères mal rendus par cmd.exe


def test_package_built_from_last_commit_not_from_local_experiments(tmp_path):
    """Essais locaux (fichier non suivi, copie .bak avec un jeton…) : jamais dans le ZIP."""
    stray = ROOT / "scripts" / "_essai_local_non_commite.py"
    stray.write_text("JETON = 'secret'\n", encoding="utf-8")
    try:
        assert "scripts/_essai_local_non_commite.py" in build_package.uncommitted_changes()
        archive = build_package.build(tmp_path / "pkg.zip")
    finally:
        stray.unlink()
    with zipfile.ZipFile(archive) as z:
        names = set(z.namelist())
        main = z.read("immo-collector/src/immo_ne_collector/main.py")
    assert "immo-collector/scripts/_essai_local_non_commite.py" not in names
    assert not [n for n in names if n.endswith(".bak") or "flaresolverr" in n or "test_apify" in n]
    assert main == build_package._git("show", "HEAD:src/immo_ne_collector/main.py")


def test_scheduled_update_launcher_is_silent_and_starts_the_app_first():
    bat = (ROOT / "mise_a_jour_quotidienne.bat").read_text(encoding="utf-8")
    assert (
        bat.index("docker info")
        < bat.index("up -d")
        < bat.index("exec -T app python scripts/daily_update.py")
    )
    assert "pause" not in bat.lower()  # tâche planifiée : aucune fenêtre ne doit attendre
    assert all(ord(c) < 128 for c in bat)
    # La planification est faite par l'application (Mon compte) : plus de tâche Windows.
    assert not (ROOT / "planifier_mise_a_jour.bat").exists()


def test_compose_app_lit_le_mot_de_passe_de_la_base_dans_le_env():
    text = (ROOT / "docker-compose.app.yml").read_text(encoding="utf-8")
    compose = yaml.safe_load(text)
    assert "immo:immo@" not in text and "POSTGRES_PASSWORD: immo" not in text
    db_env = compose["services"]["db"]["environment"]
    assert db_env["POSTGRES_PASSWORD"].startswith("${POSTGRES_PASSWORD:?")  # obligatoire
    assert "${POSTGRES_PASSWORD:?" in compose["services"]["app"]["environment"]["DATABASE_URL"]
    for launcher in ("start.sh", "demarrer.bat"):  # créent le .env s'il manque
        assert "POSTGRES_PASSWORD=" in (ROOT / launcher).read_text(encoding="utf-8")
