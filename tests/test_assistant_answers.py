"""Answers from stored, code-verified results only (temp database; no model calls, no network)."""
import re
from pathlib import Path

import pytest

from thesis_agent.assistant.answers import answer
from thesis_agent.assistant.messages import MESSAGES
from thesis_agent.assistant.types import Answer
from thesis_agent.core.schema import Claim, Evidence, ExtractionRecord
from thesis_agent.fields import load_fields
from thesis_agent.store.runs import create_run, finish_run, save_record

SHIPPED = Path(__file__).resolve().parent.parent / "config" / "fields.yaml"
FIELDS = load_fields(SHIPPED)
HOSTILE = '<img src=x onerror="alert(1)">'
FILES = {
    1: "Smith2021_MPC_heat_pump_kiln.pdf",
    2: "Mueller2022_MPC_battery_storage.pdf",
    3: "Lee2023_MPC_chiller_plant.pdf",
    4: "Kim2020_MPC_glass_furnace.pdf",
}


def claim(value, quote, page, verified=True):
    return Claim(value=value, quote=quote, page=page, verified=verified, evidence=[Evidence(quote=quote, page=page)])


def done_run(conn, paper_id, record):
    rid = create_run(conn, paper_id, "ollama", "m", "h1")
    save_record(conn, rid, record)
    finish_run(conn, rid, "done", None, None)
    return rid


@pytest.fixture
def db(conn):
    for i, name in FILES.items():
        conn.execute("INSERT INTO papers (id, sha256, path, filename) VALUES (?,?,?,?)",
                     (i, f"sha{i}", f"/p/{name}", name))
    conn.commit()
    names = [f.name for f in FIELDS]
    old = ExtractionRecord.empty(names)
    old.fields["solver"] = claim("CPLEX", "solved with CPLEX", 2)
    old.fields["formulation"] = claim("A quadratic program", "a quadratic program", 2)
    done_run(conn, 1, old)  # an older done run of paper 1: must never be used
    one = ExtractionRecord.empty(names)
    one.fields["solver"] = Claim(value="Gurobi 9.5", quote="we use Gurobi 9.5", page=4, verified=True,
                                 evidence=[Evidence(quote="we use Gurobi 9.5", page=4),
                                           Evidence(quote="Gurobi solves the MILP", page=6)])
    one.fields["formulation"] = claim("MILP with binary on/off variables", "a MILP with binary variables", 3)
    one.fields["contribution"] = claim("First MPC for a tunnel kiln with a heat pump", "the first MPC for a tunnel kiln", 1)
    one.fields["main_results"] = claim("12 % energy savings", "saves 12 % energy", 9)
    one.fields["methodology"] = claim("Energy balance of the kiln zones", "energy balance of each zone", 3)
    one.fields["objective"] = claim("Unverified cost guess", "nowhere", 5, verified=False)
    one.limitations = [claim("Only one plant was tested", "only one plant", 10)]
    done_run(conn, 1, one)
    two = ExtractionRecord.empty(names)
    two.fields["formulation"] = claim("Linear program", "a linear program", 2)
    two.fields["economics"] = claim(HOSTILE, "prices are " + HOSTILE, 7)
    two.limitations = [claim("The milp relaxation is weak", "the MILP relaxation is weak", 8)]
    done_run(conn, 2, two)
    rid = create_run(conn, 3, "ollama", "m", "h1")  # paper 3: a failed attempt only, so not read
    finish_run(conn, rid, "failed", None, "boom")
    return conn


def ask(conn, text, language="en", last=(), clarification=None) -> Answer:
    return answer(conn, text, FIELDS, language, list(last), clarification=clarification)


def test_field_question_returns_value_and_stored_quotes_as_sources(db):
    a = ask(db, "which solver does paper 1 use?")
    assert "Gurobi 9.5" in a.text and "CPLEX" not in a.text
    assert a.language == "en" and a.question is None and a.paper_ids == (1,)
    (src,) = a.sources
    assert (src.paper_id, src.paper, src.field, src.label) == (1, FILES[1], "solver", "Solver")
    assert [(e.quote, e.page) for e in src.evidence] == [("we use Gurobi 9.5", 4), ("Gurobi solves the MILP", 6)]
    assert "we use Gurobi 9.5" in a.text and "4" in a.text  # the full text shows the quotes with pages


def test_answer_language_follows_question_language(db):
    de = ask(db, "Welchen Löser nutzt Paper eins?", language="de")
    assert de.language == "de" and "Gurobi 9.5" in de.text and "Seite 4" in de.text
    auto = ask(db, "Welchen Löser nutzt Paper eins?", language="auto")
    assert auto.language == "de" and auto.text == de.text
    en = ask(db, "Which solver does paper one use?", language="auto")
    assert en.language == "en" and "Page 4" in en.text


def test_unanswered_field_says_not_stated_not_empty(db):
    a = ask(db, "which solver does paper 2 use")
    assert a.text.startswith("Paper 2 does not state solver.") and a.sources == ()
    de = ask(db, "Welchen Löser nutzt Paper 2?", language="de")
    assert de.text.startswith("Paper 2 macht keine Angabe zu Solver.")
    unverified = ask(db, "what is the objective of paper 1")  # a stored but unverified claim is never shown
    assert "Unverified cost guess" not in unverified.text and "does not state objective" in unverified.text


def test_unread_paper_says_so_and_offers_to_extract(db):
    a = ask(db, "which solver does paper 3 use")
    assert a.text == "Paper 3 has not been read yet. Say or type 'extract paper 3' to read it."
    assert a.sources == () and a.paper_ids == (3,)
    de = ask(db, "Fasse Paper 3 zusammen", language="de")
    assert de.text.startswith("Paper 3 wurde noch nicht gelesen.")
    missing = ask(db, "which solver does paper 9 use")
    assert "There is no paper 9" in missing.text and missing.sources == ()


def test_ambiguous_paper_asks_which_one_and_lists_at_most_three(db):
    a = ask(db, "which solver does the MPC paper use", last=[2])
    assert a.question and a.question.startswith("Which one:")
    assert a.options == (FILES[1], FILES[2], FILES[3])
    assert a.paper_ids == (2,)  # last_paper_ids unchanged
    assert a.sources == () and a.clarification is not None and a.clarification.paper_ids == (1, 2, 3)
    de = ask(db, "Welchen Löser nutzt das MPC Paper?", language="de")
    assert de.question.startswith("Welches meinen Sie:") and len(de.options) == 3


def test_followup_the_second_one_resolves(db):
    q = ask(db, "which formulation does the MPC paper use")
    a = ask(db, "the second one", clarification=q.clarification)
    assert "Linear program" in a.text and a.paper_ids == (2,) and a.question is None
    first = ask(db, "number one", clarification=q.clarification)
    assert "MILP with binary" in first.text and first.paper_ids == (1,)
    de = ask(db, "das dritte", language="de", clarification=q.clarification)
    assert de.text.startswith("Paper 3 wurde noch nicht gelesen.")
    other = ask(db, "what have you read", clarification=q.clarification)  # a new topic drops the question
    assert other.question is None and "2 of 4" in other.text


def test_which_papers_use_milp_lists_matching_papers_with_sources(db):
    a = ask(db, "Which papers use MILP?")
    assert FILES[1] in a.text and FILES[2] in a.text and FILES[3] not in a.text
    assert {(s.paper_id, s.field) for s in a.sources} == {(1, "formulation"), (2, "limitation")}
    assert all(s.evidence for s in a.sources)
    assert ask(db, "which papers use a quadratic program").sources == ()  # only in the older run
    assert "No read paper mentions" in ask(db, "which papers use a quadratic program").text
    de = ask(db, "Welche Paper verwenden MILP?", language="de")
    assert de.language == "de" and len(de.sources) == 2


def test_summary_combines_contribution_results_methodology(db):
    a = ask(db, "summarise paper 1")
    for v in ("First MPC for a tunnel kiln", "12 % energy savings", "Energy balance of the kiln zones"):
        assert v in a.text
    assert [s.field for s in a.sources] == ["contribution", "main_results", "methodology"]
    two = ask(db, "what is new in paper 2")
    assert "does not state contribution" in two.text
    lim = ask(db, "what are the limitations of paper 1")
    assert "Only one plant was tested" in lim.text and lim.sources[0].field == "limitation"
    out = ask(db, "what is the outlook of paper 1")
    assert "does not state outlook and future work" in out.text


def test_this_paper_follow_up_uses_last_paper(db):
    a = ask(db, "which solver does it use", last=[1])
    assert "Gurobi 9.5" in a.text and a.paper_ids == (1,)
    nobody = ask(db, "which solver does it use")
    assert nobody.question and "paper 3" in nobody.question


def test_read_list_and_help(db):
    a = ask(db, "which papers are read?")
    assert "2 of 4" in a.text and FILES[1] in a.text and FILES[2] in a.text and FILES[3] not in a.text
    h = ask(db, "help")
    assert "which solver does paper 1 use" in h.text.lower() and "which papers use milp" in h.text.lower()
    assert ask(db, "Hilfe", language="de").text.startswith("Ich beantworte")


def test_unknown_question_is_not_invented_and_gives_examples(db):
    a = ask(db, "what is the weather tomorrow")
    assert a.text.startswith("I can answer questions about the extracted results, for example")
    assert a.sources == ()
    de = ask(db, "Wie wird das Wetter morgen?", language="de")
    assert de.text.startswith("Ich kann Fragen zu den extrahierten Ergebnissen beantworten, zum Beispiel")


def test_uses_current_run_not_an_older_one(db):
    a = ask(db, "what is the formulation of paper 1")
    assert "MILP" in a.text and "quadratic" not in a.text


def test_spoken_text_is_short_and_text_is_full(db):
    long = ExtractionRecord.empty([f.name for f in FIELDS])
    long.fields["solver"] = claim("word " * 200, "a long quote that is only on screen", 2)
    done_run(db, 4, long)
    a = ask(db, "which solver does paper 4 use")
    assert len(a.spoken) <= 280 and len(a.text) > 1000
    assert "a long quote that is only on screen" in a.text and "a long quote" not in a.spoken
    b = ask(db, "which solver does paper 1 use")
    assert "Gurobi 9.5" in b.spoken and "we use Gurobi" not in b.spoken


def test_hostile_text_in_values_is_passed_through_unchanged(db):
    a = ask(db, "what are the economics of paper 2")
    assert HOSTILE in a.text and a.sources[0].evidence[0].quote == "prices are " + HOSTILE


def test_message_tables_have_the_same_sentences_in_english_and_german():
    assert set(MESSAGES["en"]) == set(MESSAGES["de"])
    for key, en in MESSAGES["en"].items():
        de = MESSAGES["de"][key]
        assert sorted(re.findall(r"{(\w+)}", en)) == sorted(re.findall(r"{(\w+)}", de)), key
