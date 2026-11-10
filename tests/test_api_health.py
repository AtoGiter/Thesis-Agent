from fastapi.testclient import TestClient

from thesis_agent.api import create_app
from thesis_agent.config import Settings


def test_health_ok(tmp_path):
    app = create_app(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c"))
    assert TestClient(app, base_url="http://127.0.0.1").get("/health").json() == {"status": "ok"}


def test_defaults():
    assert Settings().monthly_cap_eur == 0.0


def test_create_app_refuses_a_template_without_a_placeholder(tmp_path):
    import pytest

    from thesis_agent.core.errors import ConfigError
    bad = tmp_path / "system.md"
    bad.write_text("Only {sectors}.", encoding="utf-8")
    with pytest.raises(ConfigError) as e:
        create_app(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", template_path=bad))
    assert str(bad) in str(e.value) and "{fields}" in str(e.value)


def test_static_files_are_revalidated_by_the_browser():
    client = TestClient(create_app(Settings()), base_url="http://127.0.0.1")
    for path in ("/static/js/main.js", "/static/css/tokens.css"):
        r = client.get(path)
        assert r.status_code == 200 and r.headers["cache-control"] == "no-cache"
        again = client.get(path, headers={"If-None-Match": r.headers["etag"]})
        assert again.status_code == 304 and again.headers["cache-control"] == "no-cache"
