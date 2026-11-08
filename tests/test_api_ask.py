"""POST /api/v1/ask and /api/v1/ask/confirm: typed dialogue over the stored results."""
import json

import pytest
from fastapi.testclient import TestClient

from tests.conftest import make_lang_pdf
from tests.fakes import FakeProvider
from thesis_agent.api import create_app
from thesis_agent.assistant.types import Answer, Clarification, PendingAction, Source
from thesis_agent.config import Settings
from thesis_agent.core.schema import Evidence
from thesis_agent.fields import load_fields
from thesis_agent.stages.extract import extract_paper
from thesis_agent.stages.ingest import scan_folder
from thesis_agent.store.db import connect

PAGE = "Method. We solve a linear program with the HiGHS solver over a rolling horizon of twenty-four hours."
QUOTE = "solve a linear program with the HiGHS solver"


def _setup(tmp_path):
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")
    make_lang_pdf(tmp_path / "p" / "a.pdf", [PAGE])
    conn = connect(settings.db_path)
    scan_folder(tmp_path / "p", conn)
    reply = json.dumps({"fields": {"solver": {"value": "HiGHS", "evidence": [{"quote": QUOTE, "page": 1}]}},
                        "limitations": [], "sector": "energy"})
    extract_paper(conn, 1, FakeProvider([reply]), settings, force=True,
                  fields=load_fields(settings.fields_path), template=settings.template_path.read_text())
    conn.close()
    app = create_app(settings)
    return settings, app, TestClient(app, base_url="http://127.0.0.1")


@pytest.fixture
def env(tmp_path):
    return _setup(tmp_path)


def _fake(calls, answers):
    it = iter(answers)

    def fn(conn, text, fields, language, last_paper_ids, clarification=None, **_):
        calls.append({"text": text, "language": language, "last": list(last_paper_ids), "clarification": clarification})
        return next(it)
    return fn


def _pending_answer():
    return Answer(text="I can cancel the job.", spoken="I can cancel the job.", language="en",
                  pending_action=PendingAction("cancel the job", {"kind": "cancel"}))


def test_ask_returns_answer_with_sources_and_conversation_id(env):
    _, _, client = env
    r = client.post("/api/v1/ask", json={"text": "what solver does paper 1 use?", "conversation_id": None})
    assert r.status_code == 200
    body = r.json()
    assert body["conversation_id"] and body["language"] == "en"
    assert "HiGHS" in body["text"] and body["spoken"]
    assert body["sources"][0]["evidence"][0] == {"quote": QUOTE, "page": 1}
    assert body["pending_action"] is None and body["question"] is None and body["options"] == []


def test_conversation_id_is_reused_for_followups(env):
    _, app, client = env
    calls = []
    clar = Clarification("what solver?", (1, 2))
    app.state.answer_fn = _fake(calls, [
        Answer(text="Which one?", spoken="Which one?", language="en", question="Which one?", options=("a.pdf", "b.pdf"),
               paper_ids=(7,), clarification=clar),
        Answer(text="a.pdf uses HiGHS.", spoken="HiGHS", language="en", paper_ids=(1,)),
    ])
    first = client.post("/api/v1/ask", json={"text": "what solver?"}).json()
    assert first["question"] == "Which one?" and first["options"] == ["a.pdf", "b.pdf"]
    second = client.post("/api/v1/ask", json={"text": "the second one", "conversation_id": first["conversation_id"]}).json()
    assert second["conversation_id"] == first["conversation_id"]
    assert calls[1]["clarification"] == clar and calls[1]["last"] == [7]
    assert calls[1]["language"] == "en"  # a short follow-up keeps the conversation's language


def test_short_german_followup_keeps_the_previous_language(env):
    _, app, client = env
    calls = []
    app.state.answer_fn = _fake(calls, [
        Answer(text="Welches?", spoken="Welches?", language="de"),
        Answer(text="Okay", spoken="Okay", language="de"),
    ])
    first = client.post("/api/v1/ask", json={"text": "Welchen Solver nutzt das Paper über die Regelung?"}).json()
    assert first["language"] == "de"
    client.post("/api/v1/ask", json={"text": "das zweite", "conversation_id": first["conversation_id"]})
    assert calls[1]["language"] == "de"


@pytest.mark.parametrize("text", ["", "   ", "x" * 501])
def test_ask_validation_empty_text_422_and_too_long_422(env, text):
    assert env[2].post("/api/v1/ask", json={"text": text}).status_code == 422


def test_confirm_without_pending_is_409(env):
    _, _, client = env
    cid = client.post("/api/v1/ask", json={"text": "help"}).json()["conversation_id"]
    r = client.post("/api/v1/ask/confirm", json={"conversation_id": cid, "confirm": True})
    assert r.status_code == 409 and r.json()["detail"] == "There is nothing to confirm."


def test_confirm_unknown_conversation_is_404_plain(env):
    _, _, client = env
    r = client.post("/api/v1/ask/confirm", json={"conversation_id": "nope", "confirm": True})
    assert r.status_code == 404
    assert r.json()["detail"] == "This conversation has expired. Please ask again."
    # the probe must not have created a conversation
    assert client.post("/api/v1/ask/confirm", json={"conversation_id": "nope", "confirm": True}).status_code == 404


def test_foreign_origin_refused_on_ask_and_confirm(env):
    _, _, client = env
    for path, body in (("/api/v1/ask", {"text": "help"}), ("/api/v1/ask/confirm", {"conversation_id": "x", "confirm": True})):
        r = client.post(path, json=body, headers={"Origin": "http://evil.example"})
        assert r.status_code == 403


def test_ask_keys_pinned(env):
    _, app, client = env
    body = client.post("/api/v1/ask", json={"text": "what solver does paper 1 use?"}).json()
    assert set(body) == {"conversation_id", "language", "text", "spoken", "sources", "question", "options", "pending_action",
                         "thinking"}
    assert body["thinking"] is None
    assert set(body["sources"][0]) == {"paper_id", "paper", "field", "label", "backs", "evidence"}
    assert body["sources"][0]["backs"] == "value"
    app.state.answer_fn = _fake([], [_pending_answer()])
    body = client.post("/api/v1/ask", json={"text": "cancel it"}).json()
    assert set(body["pending_action"]) == {"description"}


def test_ask_does_not_write_to_the_database(env):
    settings, app, client = env

    def counts():
        c = connect(settings.db_path)
        try:
            tables = [r[0] for r in c.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")]
            return {t: c.execute(f"select count(*) from {t}").fetchone()[0] for t in tables}
        finally:
            c.close()
    before = counts()
    assert client.post("/api/v1/ask", json={"text": "what solver does paper 1 use?"}).status_code == 200
    assert client.post("/api/v1/ask", json={"text": "Welche Paper habe ich gelesen?"}).status_code == 200
    assert counts() == before
    assert before.get("jobs", 0) == 0 or counts()["jobs"] == before["jobs"]


def test_typed_yes_confirms_pending_action_via_ask(env):
    _, app, client = env
    executed = []
    app.state.execute_action = lambda action: executed.append(action.payload) or "Done."
    calls = []
    app.state.answer_fn = _fake(calls, [_pending_answer(), _pending_answer()])
    first = client.post("/api/v1/ask", json={"text": "cancel the job"}).json()
    assert first["pending_action"] == {"description": "cancel the job"}
    assert "Shall I cancel the job?" in first["text"]
    second = client.post("/api/v1/ask", json={"text": "yes", "conversation_id": first["conversation_id"]}).json()
    assert second["text"] == "Done." and second["pending_action"] is None
    assert executed == [{"kind": "cancel"}] and len(calls) == 1  # "yes" never reached the assistant
    # a second stray yes does nothing further
    client.post("/api/v1/ask", json={"text": "yes", "conversation_id": first["conversation_id"]})
    assert executed == [{"kind": "cancel"}]


def test_typed_ja_confirms_in_german(env):
    _, app, client = env
    executed = []
    app.state.execute_action = lambda action: executed.append(1) or "Erledigt."
    app.state.answer_fn = _fake([], [Answer(text="Ich kann den Auftrag abbrechen.", spoken="x", language="de",
                                            pending_action=PendingAction("den Auftrag abbrechen"))])
    first = client.post("/api/v1/ask", json={"text": "Auftrag abbrechen bitte"}).json()
    second = client.post("/api/v1/ask", json={"text": "ja", "conversation_id": first["conversation_id"]}).json()
    assert second["text"] == "Erledigt." and second["language"] == "de" and executed == [1]


def test_confirm_endpoint_yes_executes_once_and_no_cancels(env):
    _, app, client = env
    executed = []
    app.state.execute_action = lambda action: executed.append(1) or "Done."
    for confirm in (True, False):
        app.state.answer_fn = _fake([], [_pending_answer()])
        cid = client.post("/api/v1/ask", json={"text": "cancel the job"}).json()["conversation_id"]
        r = client.post("/api/v1/ask/confirm", json={"conversation_id": cid, "confirm": confirm})
        assert r.status_code == 200
        assert r.json()["text"] == ("Done." if confirm else "Okay, cancelled.")
        assert r.json()["pending_action"] is None
        assert client.post("/api/v1/ask/confirm", json={"conversation_id": cid, "confirm": True}).status_code == 409
    assert executed == [1]


def test_default_action_executor_is_a_stub(env):
    _, app, client = env
    app.state.answer_fn = _fake([], [_pending_answer()])
    cid = client.post("/api/v1/ask", json={"text": "cancel the job"}).json()["conversation_id"]
    r = client.post("/api/v1/ask/confirm", json={"conversation_id": cid, "confirm": True})
    assert r.json()["text"] == "That action is not available yet."


def test_spoken_is_the_assistants_short_version_not_the_quotes(env):
    _, app, client = env
    body = client.post("/api/v1/ask", json={"text": "what solver does paper 1 use?"}).json()
    assert body["spoken"] and QUOTE not in body["spoken"] and "Page" not in body["spoken"]
    assert QUOTE in body["text"]
    app.state.answer_fn = _fake([], [Answer(text="Solver: Gurobi (your edit). Quote: long quote, page 4", spoken="Solver: Gurobi (your edit).",
                                            language="en"), _pending_answer_with_spoken()])
    body = client.post("/api/v1/ask", json={"text": "solver"}).json()
    assert body["spoken"] == "Solver: Gurobi (your edit)."
    body = client.post("/api/v1/ask", json={"text": "cancel"}).json()
    assert body["spoken"] == "Short. Shall I cancel the job?" and "long screen text" in body["text"]


def _pending_answer_with_spoken():
    return Answer(text="long screen text with quotes", spoken="Short.", language="en",
                  pending_action=PendingAction("cancel the job"))


def test_a_short_real_question_is_answered_in_its_own_language(env):
    _, app, client = env
    calls = []
    app.state.answer_fn = _fake(calls, [Answer(text="a", spoken="a", language="en")] * 2
                                + [Answer(text="a", spoken="a", language="de")] * 2)
    first = client.post("/api/v1/ask", json={"text": "What solver does the first paper use for dispatch?"}).json()
    client.post("/api/v1/ask", json={"text": "Welcher Solver?", "conversation_id": first["conversation_id"]})
    assert calls[1]["language"] == "de"
    client.post("/api/v1/ask", json={"text": "And paper five?", "conversation_id": first["conversation_id"]})
    assert calls[2]["language"] == "en"


def test_ask_connection_is_read_only(env):
    _, app, client = env
    seen = []

    def fn(conn, text, fields, language, last, clarification=None, **_):
        seen.append(conn.execute("PRAGMA query_only").fetchone()[0])
        return Answer(text="x", spoken="x", language="en")
    app.state.answer_fn = fn
    client.post("/api/v1/ask", json={"text": "hello there"})
    assert seen == [1]


def registry_get(app, cid):
    return app.state.conversations.get_or_create(cid, lambda: pytest.fail("conversation vanished"))[1]


def test_two_simultaneous_confirms_execute_once(env):
    import threading
    import time
    _, app, client = env
    executed = []
    app.state.execute_action = lambda action: (time.sleep(0.2), executed.append(1), "Done.")[2]
    app.state.answer_fn = _fake([], [_pending_answer()])
    cid = client.post("/api/v1/ask", json={"text": "cancel the job"}).json()["conversation_id"]
    # widen the check-then-clear window: every confirmation handler pauses after the "is something pending?" check
    dialogue = registry_get(app, cid)
    original = dialogue.session._handle_confirmation

    def slow(*args, **kwargs):
        time.sleep(0.3)
        return original(*args, **kwargs)
    dialogue.session._handle_confirmation = slow
    codes = []
    gate = threading.Barrier(4)

    def confirm():
        gate.wait()
        codes.append(client.post("/api/v1/ask/confirm", json={"conversation_id": cid, "confirm": True}).status_code)

    def typed():
        gate.wait()
        codes.append(client.post("/api/v1/ask", json={"text": "yes", "conversation_id": cid}).status_code)
    threads = [threading.Thread(target=confirm), threading.Thread(target=confirm), threading.Thread(target=typed)]
    [t.start() for t in threads]
    gate.wait()
    [t.join() for t in threads]
    assert executed == [1]


def test_expired_conversation_confirm_is_404(tmp_path):
    from thesis_agent.api import create_app as make
    now = [0.0]
    settings = Settings(db_path=tmp_path / "t.db", cache_dir=tmp_path / "c")
    app = make(settings, conversation_clock=lambda: now[0])
    client = TestClient(app, base_url="http://127.0.0.1")
    app.state.answer_fn = _fake([], [_pending_answer()])
    cid = client.post("/api/v1/ask", json={"text": "cancel the job"}).json()["conversation_id"]
    now[0] = 1801
    r = client.post("/api/v1/ask/confirm", json={"conversation_id": cid, "confirm": True})
    assert r.status_code == 404


def test_model_value_sources_are_marked(env):
    _, app, client = env
    src = Source(1, "a.pdf", "solver", "Solver", (Evidence(quote=QUOTE, page=1),), backs="model_value")
    app.state.answer_fn = _fake([], [Answer(text="x", spoken="x", language="en", sources=(src,))])
    body = client.post("/api/v1/ask", json={"text": "solver"}).json()
    assert body["sources"][0]["backs"] == "model_value"


def test_ask_then_confirm_creates_job_visible_in_jobs_list(env):
    _, _, client = env
    first = client.post("/api/v1/ask", json={"text": "extract paper 1", "model": "m"}).json()
    assert first["pending_action"] == {"description": "extract paper 1 (a.pdf)"}
    assert client.get("/api/v1/jobs").json() == []
    r = client.post("/api/v1/ask/confirm", json={"conversation_id": first["conversation_id"], "confirm": True})
    assert r.status_code == 200 and r.json()["text"] == "Started: reading paper 1. Watch the progress bar."
    jobs = client.get("/api/v1/jobs").json()
    assert len(jobs) == 1 and jobs[0]["type"] == "extract"
    assert jobs[0]["params"] == {"paper_ids": [1], "model": "m", "force": False}


def test_ask_model_field_is_optional_and_validated(env):
    _, _, client = env
    assert client.post("/api/v1/ask", json={"text": "help", "model": None}).status_code == 200
    assert client.post("/api/v1/ask", json={"text": "help", "model": "x" * 201}).status_code == 422
