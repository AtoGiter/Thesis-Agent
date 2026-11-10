import fnmatch
import tomllib
from pathlib import Path

ROOT = Path(__file__).parent.parent


def test_pyproject_lists_every_package_dir():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]
    packages = cfg["packages"]
    dirs = sorted(
        ".".join(p.parent.relative_to(ROOT).parts) for p in (ROOT / "thesis_agent").rglob("__init__.py")
    )
    assert "thesis_agent.core" in dirs
    for name in dirs:
        if isinstance(packages, list):
            assert name in packages, f"{name} missing from packages"
        else:
            include = packages["find"]["include"]
            assert any(fnmatch.fnmatch(name, pat) for pat in include), f"{name} not matched by find.include"


def test_migration_sql_files_are_package_data():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]
    patterns = cfg["package-data"]["thesis_agent"]
    sql = ROOT / "thesis_agent" / "store" / "migrations" / "001_baseline.sql"
    rel = sql.relative_to(ROOT / "thesis_agent").as_posix()
    assert any(fnmatch.fnmatch(rel, pat) for pat in patterns), f"{rel} not covered by package-data"


def test_packaging_covers_py_and_sql_migrations():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]
    patterns = cfg["package-data"]["thesis_agent"]
    assert "store/migrations/*.sql" in patterns
    assert "store/migrations/*.py" in patterns
    mig = ROOT / "thesis_agent" / "store" / "migrations"
    assert (mig / "003_import_records.py").exists()
    for f in mig.iterdir():
        if f.suffix in (".sql", ".py"):
            rel = f.relative_to(ROOT / "thesis_agent").as_posix()
            assert any(fnmatch.fnmatch(rel, pat) for pat in patterns), f"{rel} not covered"
    assert not (mig / "__init__.py").exists()


def test_static_assets_are_package_data():
    cfg = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["setuptools"]
    patterns = cfg["package-data"]["thesis_agent"]
    for glob in ("static/*.html", "static/css/*.css", "static/js/*.js",
                 "static/js/components/*.js", "static/js/views/*.js"):
        assert glob in patterns
    static = ROOT / "thesis_agent" / "static"
    for f in static.rglob("*"):
        if f.is_file():
            rel = f.relative_to(ROOT / "thesis_agent").as_posix()
            assert any(fnmatch.fnmatch(rel, pat) for pat in patterns), f"{rel} not covered"
