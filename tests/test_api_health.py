from fastapi.testclient import TestClient

from thesis_agent.api import create_app
from thesis_agent.config import Settings


def test_health_ok(tmp_path):
    app = create_app(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c"))
    assert TestClient(app, base_url="http://127.0.0.1").get("/health").json() == {"status": "ok"}


def test_defaults():
    assert Settings().monthly_cap_eur == 0.0
