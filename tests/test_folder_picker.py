import subprocess

import pytest
from fastapi.testclient import TestClient

import sys

import thesis_agent.api  # noqa: F401  (registers the submodule)

api_module = sys.modules["thesis_agent.api.routes_papers"]
from thesis_agent.api import create_app
from thesis_agent.config import Settings
from thesis_agent.folder_picker import pick_folder


def _fake(stdout="", returncode=0, stderr=""):
    def run(cmd, **kw):
        run.cmd = cmd
        return subprocess.CompletedProcess(cmd, returncode, stdout, stderr)
    return run


def test_pick_returns_path_without_trailing_newline_or_slash():
    run = _fake(stdout="/Users/me/Desktop/My Papers/\n")
    assert pick_folder(runner=run, platform="darwin") == "/Users/me/Desktop/My Papers"
    assert run.cmd[0] == "osascript"


def test_pick_dialog_starts_at_desktop():
    run = _fake(stdout="/x/\n")
    pick_folder(runner=run, platform="darwin")
    assert "path to desktop" in " ".join(run.cmd)


def test_pick_cancel_returns_none():
    run = _fake(returncode=1, stderr="execution error: User canceled. (-128)")
    assert pick_folder(runner=run, platform="darwin") is None


def test_pick_other_failure_raises():
    run = _fake(returncode=1, stderr="some other osascript failure")
    with pytest.raises(RuntimeError, match="some other"):
        pick_folder(runner=run, platform="darwin")


def test_pick_not_supported_off_mac():
    with pytest.raises(NotImplementedError):
        pick_folder(runner=_fake(), platform="linux")


def _client(tmp_path):
    return TestClient(
        create_app(Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")),
        base_url="http://127.0.0.1",
    )


def test_route_returns_chosen_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(api_module, "pick_folder", lambda: "/Users/me/Desktop/Papers")
    assert _client(tmp_path).post("/pick-folder").json() == {"folder": "/Users/me/Desktop/Papers"}


def test_route_cancel_gives_null(tmp_path, monkeypatch):
    monkeypatch.setattr(api_module, "pick_folder", lambda: None)
    assert _client(tmp_path).post("/pick-folder").json() == {"folder": None}


def test_route_501_when_unsupported(tmp_path, monkeypatch):
    def boom():
        raise NotImplementedError
    monkeypatch.setattr(api_module, "pick_folder", boom)
    r = _client(tmp_path).post("/pick-folder")
    assert r.status_code == 501 and "type the folder path" in r.json()["detail"]


def test_route_refuses_cross_site(tmp_path, monkeypatch):
    monkeypatch.setattr(api_module, "pick_folder", lambda: "/x")
    r = _client(tmp_path).post("/pick-folder", headers={"Origin": "http://evil.example"})
    assert r.status_code == 403
