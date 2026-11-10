"""Actions by voice or typing: "extract paper 3", "extract all unread papers", "cancel the job" (and German).

An action is only ever a pending question ("Shall I ...?"); the job runner is called after an explicit yes/ja
(typed, spoken or the Yes button). The runner is not started in most tests, so a job stays queued and no
extraction ever runs; the policy test uses the scripted FakeProvider the job tests use.
"""
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.conftest import make_lang_pdf
from tests.fakes import FakeProvider
from thesis_agent.api import create_app
from thesis_agent.assistant.actions import ActionRequest, parse_action
from thesis_agent.assistant.answers import answer
from thesis_agent.config import Settings
from thesis_agent.core.guard import set_confidentiality
from thesis_agent.core.schema import ExtractionRecord
from thesis_agent.fields import load_fields
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.store.db import connect
from thesis_agent.store.runs import create_run, finish_run, save_record

SHIPPED = Path(__file__).resolve().parent.parent / "config" / "fields.yaml"
FIELDS = load_fields(SHIPPED)
FILES = {
    1: "Smith2021_MPC_heat_pump_kiln.pdf",
    2: "Food_plant_steam_network.pdf",
    3: "Lee2023_chiller.pdf",
    4: "Kim2020_glass_furnace.pdf",
    5: "Ode2019_brewery.pdf",
    6: "Park2024_dairy.pdf",
}
STARTED_ONE = "Started: reading paper {}. Watch the progress bar."
STARTED_MANY = "Started: reading {} papers. Watch the progress bar."


def _papers(conn, read=(1,)):
    for i, name in FILES.items():
        conn.execute("INSERT INTO papers (id, sha256, path, filename) VALUES (?,?,?,?)", (i, f"sha{i}", f"/p/{name}", name))
    conn.commit()
    for pid in read:
        rid = create_run(conn, pid, "ollama", "m", "h1")
        save_record(conn, rid, ExtractionRecord.empty([f.name for f in FIELDS]))
        finish_run(conn, rid, "done", None, None)


@pytest.fixture
def db(conn):
    _papers(conn)
    return conn


def _app(tmp_path, read=(1,), llm_model=None, clock=None, factory=None):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", llm_model=llm_model)
    conn = connect(settings.db_path)
    _papers(conn, read)
    conn.close()
    app = create_app(settings, provider_factory=factory or (lambda model: FakeProvider(["{}"])),
                     conversation_clock=clock)
    return app, TestClient(app, base_url="http://127.0.0.1")  # no `with`: the job runner is never started


def _ask(client, text, cid=None, model="m"):
    r = client.post("/api/v1/ask", json={"text": text, "conversation_id": cid, "model": model})
    assert r.status_code == 200, r.text
    return r.json()


def _jobs(client):
    return client.get("/api/v1/jobs").json()


# ---- parse_action (pure) ---------------------------------------------------------------------------

@pytest.mark.parametrize("text,ids", [
    ("extract paper 3", (3,)), ("Extract paper three, please", (3,)), ("please read paper 4", (4,)),
    ("extract papers 3 and 4", (3, 4)), ("read the food-plant paper", (2,)), ("can you extract paper 5?", (5,)),
    ("lies Paper drei", (3,)), ("extrahiere Paper 4", (4,)), ("Paper fünf extrahieren", (5,)),
    ("bitte lies das Paper über die Brauerei", None),  # no title word matches: asks which paper
])
def test_parse_action_extract(db, text, ids):
    req = parse_action(text, "en", db, [])
    assert isinstance(req, ActionRequest) and req.kind == "extract"
    if ids is not None:
        assert req.paper_ids == ids and req.problem is None


def test_parse_action_all_unread_and_cancel(db):
    for text in ("extract all unread papers", "read every unread paper", "alle ungelesenen Papers lesen",
                 "lies alle ungelesenen Paper"):
        req = parse_action(text, "en", db, [])
        assert req.kind == "extract" and req.paper_ids == (2, 3, 4, 5, 6), text
    for text in ("cancel the job", "stop the extraction", "Auftrag abbrechen", "brich den Auftrag ab"):
        assert parse_action(text, "en", db, []).kind == "cancel_job", text


@pytest.mark.parametrize("text", [
    "what have you read", "which papers have been read?", "has paper 3 been read?", "Welche Paper hast du gelesen?",
    "which solver does paper 1 use", "summarise paper 1", "cancel", "abbrechen", "yes", "help",
    "what does paper 3 say about reading habits?", "read me the solver of paper 1", "lies mir den Solver von Paper 1 vor",
    "process temperature of paper 1", "analyse the limitations of paper 2",
])
def test_questions_are_not_actions(db, text):
    assert parse_action(text, "en", db, []) is None


def test_it_means_the_last_papers_and_missing_paper_is_reported(db):
    assert parse_action("extract it", "en", db, [4]).paper_ids == (4,)
    req = parse_action("extract paper 9", "en", db, [])
    assert req.kind == "extract" and req.paper_ids == () and req.problem == "no_such_paper"


def test_the_not_read_hint_is_accepted_in_both_languages(db):
    for lang, hint in (("en", "extract paper 3"), ("de", "extrahiere Paper 3")):
        a = answer(db, "which solver does paper 3 use?" if lang == "en" else "Welchen Solver nutzt Paper 3?",
                   FIELDS, lang, [])
        assert hint in a.text
        req = parse_action(hint, lang, db, [])
        assert req.kind == "extract" and req.paper_ids == (3,)


# ---- the question the assistant asks ---------------------------------------------------------------

def test_answer_offers_a_pending_action_and_never_runs_anything(db):
    a = answer(db, "extract paper 3", FIELDS, "en", [])
    assert a.pending_action.description == "extract paper 3 (Lee2023_chiller.pdf)"
    assert a.pending_action.payload == {"kind": "extract", "paper_ids": [3], "language": "en"}
    assert a.paper_ids == (3,)
    assert db.execute("SELECT count(*) FROM jobs").fetchone()[0] == 0


def test_ambiguous_title_asks_which_and_the_pick_offers_the_action(conn):
    for i, name in {1: "A_MPC_kiln.pdf", 2: "B_MPC_dairy.pdf"}.items():
        conn.execute("INSERT INTO papers (id, sha256, path, filename) VALUES (?,?,?,?)", (i, f"s{i}", "/p", name))
    conn.commit()
    a = answer(conn, "extract the MPC paper", FIELDS, "en", [])
    assert a.pending_action is None and a.question and a.options == ("A_MPC_kiln.pdf", "B_MPC_dairy.pdf")
    b = answer(conn, "the second one", FIELDS, "en", list(a.paper_ids), clarification=a.clarification)
    assert b.pending_action.description == "extract paper 2 (B_MPC_dairy.pdf)"


# ---- the full flow over the API --------------------------------------------------------------------

def test_extract_paper_by_number_creates_pending_action_not_a_job(tmp_path):
    _, client = _app(tmp_path)
    body = _ask(client, "extract paper 3")
    assert body["pending_action"] == {"description": "extract paper 3 (Lee2023_chiller.pdf)"}
    assert body["text"] == "Shall I extract paper 3 (Lee2023_chiller.pdf)?"
    assert body["spoken"] == "Shall I extract paper 3 (Lee2023_chiller.pdf)?"
    assert _jobs(client) == []


def test_yes_enqueues_exactly_one_job_with_those_papers(tmp_path):
    _, client = _app(tmp_path)
    cid = _ask(client, "extract papers 3 and 4")["conversation_id"]
    body = _ask(client, "yes", cid)
    assert body["text"] == STARTED_MANY.format(2) and body["pending_action"] is None
    jobs = _jobs(client)
    assert len(jobs) == 1 and jobs[0]["type"] == "extract" and jobs[0]["status"] == "queued"
    assert jobs[0]["params"] == {"paper_ids": [3, 4], "model": "m", "force": False}
    _ask(client, "yes", cid)  # a stray second yes is only a question now
    assert client.post("/api/v1/ask/confirm", json={"conversation_id": cid, "confirm": True}).status_code == 409
    assert len(_jobs(client)) == 1


def test_one_paper_result_sentence(tmp_path):
    _, client = _app(tmp_path)
    cid = _ask(client, "extract paper 3")["conversation_id"]
    r = client.post("/api/v1/ask/confirm", json={"conversation_id": cid, "confirm": True}).json()
    assert r["text"] == STARTED_ONE.format(3)


def test_no_creates_no_job(tmp_path):
    _, client = _app(tmp_path)
    for no in ("no", "nein", "not now"):
        cid = _ask(client, "extract paper 3")["conversation_id"]
        assert _ask(client, no, cid)["text"] in ("Okay, cancelled.", "Okay, abgebrochen.")
    cid = _ask(client, "extract paper 3")["conversation_id"]
    client.post("/api/v1/ask/confirm", json={"conversation_id": cid, "confirm": False})
    assert _jobs(client) == []


def test_all_unread_lists_three_names_and_count(tmp_path):
    _, client = _app(tmp_path)
    body = _ask(client, "extract all unread papers")
    assert body["text"] == ("Shall I extract 5 papers (Food_plant_steam_network.pdf, Lee2023_chiller.pdf, "
                            "Kim2020_glass_furnace.pdf and 2 more)?")
    body = _ask(client, "yes", body["conversation_id"])
    assert body["text"] == STARTED_MANY.format(5)
    assert _jobs(client)[0]["params"]["paper_ids"] == [2, 3, 4, 5, 6]


def test_no_unread_papers_says_so(tmp_path):
    _, client = _app(tmp_path, read=tuple(FILES))
    body = _ask(client, "extract all unread papers")
    assert body["text"] == "Every paper has been read already." and body["pending_action"] is None
    body = _ask(client, "alle ungelesenen Papers lesen")
    assert body["text"] == "Alle Paper wurden bereits gelesen." and body["language"] == "de"
    assert _jobs(client) == []


def test_cancel_job_needs_confirmation_and_cancels_the_newest_running_job(tmp_path):
    app, client = _app(tmp_path)
    assert _ask(client, "cancel the job")["text"] == "There is no running job to cancel."
    older = app.state.jobs.enqueue("extract", {"paper_ids": [2], "model": "m", "force": False})
    running = app.state.jobs.enqueue("extract", {"paper_ids": [3], "model": "m", "force": False})
    done = app.state.jobs.enqueue("extract", {"paper_ids": [4], "model": "m", "force": False})
    conn = connect(app.state.settings.db_path)
    with conn:
        conn.execute("UPDATE jobs SET status = 'running' WHERE id IN (?, ?)", (older, running))
        conn.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (done,))
    conn.close()
    body = _ask(client, "cancel the job")
    assert body["text"] == "Shall I cancel the running job?" and body["pending_action"]
    assert not app.state.jobs._cancelled(running)  # nothing happens before the yes
    body = _ask(client, "yes", body["conversation_id"])
    assert body["text"] == "Cancelling: the job stops after the current step."
    assert app.state.jobs._cancelled(running) and not app.state.jobs._cancelled(older)
    queued = app.state.jobs.enqueue("extract", {"paper_ids": [5], "model": "m", "force": False})
    cid = _ask(client, "stop the extraction")["conversation_id"]
    assert _ask(client, "yes", cid)["text"] == "Cancelled the job."
    assert app.state.jobs.get(queued)["status"] == "cancelled"


def test_cancel_of_a_job_that_finished_meanwhile_is_plain(tmp_path):
    app, client = _app(tmp_path)
    jid = app.state.jobs.enqueue("extract", {"paper_ids": [2], "model": "m", "force": False})
    cid = _ask(client, "cancel the job")["conversation_id"]
    conn = connect(app.state.settings.db_path)
    with conn:
        conn.execute("UPDATE jobs SET status = 'done' WHERE id = ?", (jid,))
    conn.close()
    assert _ask(client, "yes", cid)["text"] == "That job has already finished."


def test_german_phrasing_for_extract_and_cancel(tmp_path):
    app, client = _app(tmp_path)
    body = _ask(client, "lies Paper drei")
    assert body["language"] == "de" and body["text"] == "Soll ich Paper 3 (Lee2023_chiller.pdf) extrahieren?"
    body = _ask(client, "ja", body["conversation_id"])
    assert body["text"] == "Gestartet: Ich lese Paper 3. Den Fortschritt sehen Sie im Fortschrittsbalken."
    body = _ask(client, "alle ungelesenen Papers lesen")
    assert body["text"] == ("Soll ich 5 Paper (Food_plant_steam_network.pdf, Lee2023_chiller.pdf, "
                            "Kim2020_glass_furnace.pdf und 2 weitere) extrahieren?")
    body = _ask(client, "ja", body["conversation_id"])
    assert body["text"] == "Gestartet: Ich lese 5 Paper. Den Fortschritt sehen Sie im Fortschrittsbalken."
    body = _ask(client, "extrahiere Paper 4")
    assert body["text"] == "Soll ich Paper 4 (Kim2020_glass_furnace.pdf) extrahieren?"
    _ask(client, "nein", body["conversation_id"])
    assert _ask(client, "Auftrag abbrechen")["text"] == "Soll ich den laufenden Auftrag abbrechen?"
    body = _ask(client, "Auftrag abbrechen")
    assert _ask(client, "ja", body["conversation_id"])["text"] == "Der Auftrag ist abgebrochen."
    assert [j["status"] for j in _jobs(client)] == ["cancelled", "queued"]  # newest first
    conn = connect(app.state.settings.db_path)
    conn.execute("DELETE FROM jobs")
    conn.commit()
    conn.close()
    assert _ask(client, "Auftrag abbrechen")["text"] == "Es läuft kein Auftrag, den ich abbrechen könnte."


def test_no_model_chosen_asks_to_choose_one(tmp_path):
    _, client = _app(tmp_path)
    for model in (None, ""):
        body = _ask(client, "extract paper 3", model=model)
        assert body["pending_action"] is None
        assert body["text"] == "Choose a model first in the Model box on the Papers page, then ask again."
    body = _ask(client, "lies Paper drei", model=None)
    assert body["text"] == "Wählen Sie zuerst ein Modell im Feld „Model“ auf der Seite Papers und fragen Sie dann erneut."
    assert _jobs(client) == []


def test_the_configured_model_is_used_when_the_page_sends_none(tmp_path):
    _, client = _app(tmp_path / "a", llm_model="qwen3:8b")
    cid = _ask(client, "extract paper 3", model=None)["conversation_id"]
    _ask(client, "yes", cid)
    assert _jobs(client)[0]["params"]["model"] == "qwen3:8b"
    _, client = _app(tmp_path / "b", llm_model="qwen3:8b")
    cid = _ask(client, "extract paper 3", model="llama3:8b")["conversation_id"]
    _ask(client, "yes", cid)
    assert _jobs(client)[0]["params"]["model"] == "llama3:8b"  # the page's choice wins


def test_pending_action_expires_with_the_conversation(tmp_path):
    now = [0.0]
    _, client = _app(tmp_path, clock=lambda: now[0])
    cid = _ask(client, "extract paper 3")["conversation_id"]
    now[0] = 1801
    body = _ask(client, "yes", cid)
    assert body["conversation_id"] != cid and body["pending_action"] is None
    assert client.post("/api/v1/ask/confirm", json={"conversation_id": cid, "confirm": True}).status_code == 404
    assert _jobs(client) == []


def test_changing_topic_drops_the_pending_action(tmp_path):
    _, client = _app(tmp_path)
    cid = _ask(client, "extract paper 3")["conversation_id"]
    body = _ask(client, "which solver does paper 1 use?", cid)
    note = "Okay, I will not extract paper 3 (Lee2023_chiller.pdf)."
    assert body["text"].startswith(note) and "Paper 1 does not state solver." in body["text"]
    assert body["spoken"].startswith(note) and body["pending_action"] is None
    _ask(client, "yes", cid)
    assert client.post("/api/v1/ask/confirm", json={"conversation_id": cid, "confirm": True}).status_code == 409
    assert _jobs(client) == []
    cid = _ask(client, "lies Paper drei")["conversation_id"]
    body = _ask(client, "Welchen Solver nutzt Paper 1?", cid)
    assert body["text"].startswith("Okay, abgebrochen: Paper 3 (Lee2023_chiller.pdf) extrahieren.")


def test_a_short_unclear_reply_still_asks_for_yes_or_no(tmp_path):
    _, client = _app(tmp_path)
    cid = _ask(client, "extract paper 3")["conversation_id"]
    assert _ask(client, "hmm", cid)["text"] == "Please say yes or no."
    assert _ask(client, "yes please, go ahead and start", cid)["text"] == "Okay, cancelled."  # unclear twice
    assert _jobs(client) == []


def test_typed_yes_and_button_yes_execute_once(tmp_path):
    _, client = _app(tmp_path)
    cid = _ask(client, "extract paper 3")["conversation_id"]
    assert _ask(client, "ja", cid)["text"] == STARTED_ONE.format(3)
    assert client.post("/api/v1/ask/confirm", json={"conversation_id": cid, "confirm": True}).status_code == 409
    assert len(_jobs(client)) == 1


def test_spoken_yes_executes_once(tmp_path):
    from tests.test_api_voice import _real, _wait_idle
    app, client = _app(tmp_path)
    svc, _ = _real(app, ["yes", "yes"])
    cid = _ask(client, "extract paper 3")["conversation_id"]
    texts = []
    for _ in range(2):
        _wait_idle(svc)
        assert client.post("/api/v1/voice/start", json={"conversation_id": cid}).status_code == 202
        texts.append(client.post("/api/v1/voice/stop").json()["answer"]["text"])
    assert texts[0] == STARTED_ONE.format(3) and texts[1] != texts[0]
    assert len(_jobs(client)) == 1


def test_extract_action_goes_through_the_same_policy_as_the_jobs_route(tmp_path):
    """The assistant never picks a provider: a confidential paper is refused for a remote provider by the job
    runner, exactly as when the Jobs route starts the job; the unclassified paper is read."""
    page = "Method. We solve a linear program with the HiGHS solver over a rolling horizon of twenty-four hours."
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c", monthly_cap_eur=5.0)
    make_lang_pdf(tmp_path / "p" / "a.pdf", [page])
    make_lang_pdf(tmp_path / "p" / "b.pdf", [page + " two"])
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    set_confidentiality(conn, 1, "confidential")
    set_confidentiality(conn, 2, "unclassified")
    conn.close()
    remote = FakeProvider([json.dumps({"fields": {}, "limitations": [], "sector": None})], remote=True)
    app = create_app(settings, provider_factory=lambda model: remote)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        cid = _ask(client, "extract papers 1 and 2")["conversation_id"]
        assert _ask(client, "yes", cid)["text"] == STARTED_MANY.format(2)
        jid = _jobs(client)[0]["id"]
        end = time.monotonic() + 10
        while (job := client.get(f"/api/v1/jobs/{jid}").json())["status"] in ("queued", "running"):
            assert time.monotonic() < end, job
            time.sleep(0.02)
    res = job["progress"]["results"]
    assert job["status"] == "done"
    assert res[0]["paper_id"] == 1 and res[0]["status"] == "failed" and res[0]["error"]
    assert res[1]["paper_id"] == 2 and res[1]["status"] == "done"
    assert remote.calls and all("two" in user for _, user in remote.calls)  # nothing of paper 1 was sent
