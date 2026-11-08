"""Answers from stored, code-verified results only (temp database; no model calls, no network)."""
import re
from pathlib import Path

import pytest

from thesis_agent.assistant.answers import answer
from thesis_agent.assistant.messages import MESSAGES
from thesis_agent.assistant.types import Answer
from thesis_agent.core.limits import DEFAULT_VOICE_MAX_SPOKEN_CHARS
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


LIMIT = 700  # an optional cap, set explicitly: the tests below pin what a cap does


def ask(conn, text, language="en", last=(), clarification=None, spoken_max=LIMIT) -> Answer:
    return answer(conn, text, FIELDS, language, list(last), clarification=clarification, spoken_max=spoken_max)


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
    assert len(a.spoken) <= LIMIT and len(a.text) > 1000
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


# ---- review fix round ------------------------------------------------------------------------------

def test_weak_title_word_keeps_the_last_paper(db):
    a = ask(db, "what solver is used for the heat demand", last=[2])
    assert a.text.startswith("Paper 2 does not state solver.") and a.paper_ids == (2,)


def test_out_of_range_pick_asks_the_open_question_again(db):
    q = ask(db, "which formulation does the MPC paper use")
    again = ask(db, "the fourth one", clarification=q.clarification)
    assert again.question == q.question and again.options == q.options
    assert again.clarification == q.clarification and again.sources == ()
    de = ask(db, "das fünfte", language="de", clarification=q.clarification)
    assert de.question.startswith("Welches meinen Sie:") and de.clarification == q.clarification


def test_field_question_about_all_papers_lists_each_read_paper(db):
    a = ask(db, "which formulation do the papers use", last=[1])
    assert "MILP with binary" in a.text and "Linear program" in a.text
    assert {s.paper_id for s in a.sources} == {1, 2} and a.paper_ids == (1, 2)
    de = ask(db, "Welchen Löser nutzen alle Paper?", language="de")
    assert "Gurobi 9.5" in de.text and "Paper 2 macht keine Angabe zu Solver." in de.text


def test_all_papers_list_is_capped_at_five(db):
    names = [f.name for f in FIELDS]
    for i in range(5, 12):
        db.execute("INSERT INTO papers (id, sha256, path, filename) VALUES (?,?,?,?)", (i, f"s{i}", f"/p{i}", f"x{i}.pdf"))
        rec = ExtractionRecord.empty(names)
        rec.fields["solver"] = claim(f"Solver{i}", f"we use Solver{i}", 1)
        done_run(db, i, rec)
    a = ask(db, "which solver do all papers use")
    assert len({s.paper_id for s in a.sources}) <= 5 and "and 4 more" in a.text  # 9 read papers, 5 shown
    assert len(a.spoken) <= LIMIT


def test_spoken_help_is_its_own_short_text(db):
    for lang, word in (("en", "help"), ("de", "Hilfe")):
        h = ask(db, word, language=lang)
        assert len(h.spoken) <= LIMIT and h.spoken[-1] in ".?!" and not h.spoken.endswith("…")
        assert h.spoken != h.text and len(h.text) > len(h.spoken)


def test_which_papers_use_it_asks_what_to_look_for(db):
    for text, lang in (("which papers use it", "en"), ("which papers use x?", "en"), ("Welche Paper verwenden es?", "de"),
                       ("which papers use that", "en"), ("Welche Paper nutzen das?", "de")):
        a = ask(db, text, language=lang)
        assert a.question and a.sources == (), text
    assert ask(db, "which papers use it").question.startswith("Which word should I look for?")


# ---- reviewed values (the owner's review wins, the model's sources stay labelled as the model's) -------

from thesis_agent.store.reviews import add_own_note, add_review, claim_ids  # noqa: E402
from thesis_agent.store.runs import current_run  # noqa: E402


def _cid(conn, paper_id, field):
    fields, lims = claim_ids(conn, current_run(conn, paper_id)["id"])
    return lims[0] if field == "limitation" else fields[field]


def test_edited_value_is_shown_as_your_edit_with_the_model_value_and_model_sources(db):
    add_review(db, _cid(db, 1, "solver"), "edit", edited_value="HiGHS")
    a = ask(db, "which solver does paper 1 use")
    assert "Solver: HiGHS (your edit; the model said Gurobi 9.5)" in a.text
    assert "The model's sources:" in a.text and "we use Gurobi 9.5" in a.text
    assert a.text.index("The model's sources:") < a.text.index("we use Gurobi 9.5")
    (src,) = a.sources
    assert src.backs == "model_value" and src.evidence[0].quote == "we use Gurobi 9.5"
    assert "HiGHS" in a.spoken and "your edit" in a.spoken and "we use" not in a.spoken
    de = ask(db, "Welchen Löser nutzt Paper 1?", language="de")
    assert "Solver: HiGHS (Ihre Änderung; das Modell sagte Gurobi 9.5)" in de.text
    assert "Quellen des Modells:" in de.text and "Ihre Änderung" in de.spoken


def test_approved_value_is_marked_and_keeps_its_sources(db):
    add_review(db, _cid(db, 1, "solver"), "approve")
    a = ask(db, "which solver does paper 1 use")
    assert "Solver: Gurobi 9.5 (approved by you)" in a.text and a.sources[0].backs == "value"
    assert "The model's sources:" not in a.text and "approved by you" in a.spoken
    de = ask(db, "Welchen Löser nutzt Paper 1?", language="de")
    assert "Solver: Gurobi 9.5 (von Ihnen bestätigt)" in de.text


def test_edit_after_approve_and_approve_after_edit_both_show_the_edit(db):
    cid = _cid(db, 1, "solver")
    add_review(db, cid, "approve")
    add_review(db, cid, "edit", edited_value="HiGHS")
    add_review(db, cid, "approve")
    a = ask(db, "which solver does paper 1 use")
    assert "HiGHS (your edit; the model said Gurobi 9.5)" in a.text and a.sources[0].backs == "model_value"


def test_a_note_alone_leaves_the_model_value_unmarked(db):
    """There is no reject or clear action: a note is the only review that is neither edit nor approve."""
    add_review(db, _cid(db, 1, "solver"), "note", note="check this")
    a = ask(db, "which solver does paper 1 use")
    assert "Solver: Gurobi 9.5\n" in a.text and "your edit" not in a.text and "approved" not in a.text
    assert a.sources[0].backs == "value"


def test_own_note_is_shown_as_not_quote_verified_and_without_sources(db):
    add_own_note(db, current_run(db, 2)["id"], "solver", "CPLEX, says the appendix")
    a = ask(db, "which solver does paper 2 use")
    assert "Solver: CPLEX, says the appendix (your own note; not checked against the paper)" in a.text
    assert a.sources == () and "your own note" in a.spoken
    de = ask(db, "Welchen Löser nutzt Paper 2?", language="de")
    assert "(Ihre eigene Notiz; nicht am Paper geprüft)" in de.text
    add_review(db, _cid_own(db, 2, "solver"), "edit", edited_value="CPLEX 12")
    assert "Solver: CPLEX 12 (your own note; not checked against the paper)" in ask(db, "which solver does paper 2 use").text


def _cid_own(conn, paper_id, field):
    from thesis_agent.store.reviews import own_notes
    return own_notes(conn, current_run(conn, paper_id)["id"])[field][0]


def test_edited_limitation_and_search_use_the_reviewed_value(db):
    add_review(db, _cid(db, 1, "limitation"), "edit", edited_value="Tested on one kiln only")
    lim = ask(db, "what are the limitations of paper 1")
    assert "Tested on one kiln only (your edit; the model said Only one plant was tested)" in lim.text
    assert lim.sources[0].backs == "model_value"
    found = ask(db, "which papers mention one kiln")
    assert found.sources and found.sources[0].backs == "model_value" and "your edit" in found.text
    add_review(db, _cid(db, 1, "solver"), "edit", edited_value="HiGHS")
    assert ask(db, "which papers use Gurobi").sources == ()  # the owner's edit replaced it


LONG = "very long reviewed value " * 20  # about 500 characters


@pytest.mark.parametrize("lang,question", [("en", "which solver does paper 1 use"), ("de", "Welchen Löser nutzt Paper 1?")])
def test_long_edited_value_keeps_its_mark_in_spoken_text(db, lang, question):
    cid = _cid(db, 1, "solver")
    add_review(db, cid, "edit", edited_value=LONG)
    a = ask(db, question, language=lang)
    mark = "(your edit)" if lang == "en" else "(Ihre Änderung)"
    assert mark in a.spoken and len(a.spoken) <= LIMIT and LONG.strip() in a.text


@pytest.mark.parametrize("lang", ["en", "de"])
def test_long_approved_value_keeps_its_mark_in_spoken_text(db, lang):
    long = ExtractionRecord.empty([f.name for f in FIELDS])
    long.fields["solver"] = claim(LONG, "a quote", 2)
    done_run(db, 4, long)
    add_review(db, _cid(db, 4, "solver"), "approve")
    a = ask(db, "which solver does paper 4 use", language=lang)
    mark = "(approved by you)" if lang == "en" else "(von Ihnen bestätigt)"
    assert mark in a.spoken and len(a.spoken) <= LIMIT


@pytest.mark.parametrize("lang", ["en", "de"])
def test_long_own_note_keeps_its_mark_in_spoken_text(db, lang):
    add_own_note(db, current_run(db, 2)["id"], "solver", LONG)
    a = ask(db, "which solver does paper 2 use", language=lang)
    mark = "(your own note)" if lang == "en" else "(Ihre eigene Notiz)"
    assert mark in a.spoken and len(a.spoken) <= LIMIT


SMALL = 280  # a small setting: long values are cut, the marks must still survive
MID = "a fairly long stored value that takes up a good part of what can be said aloud in one go " * 2


@pytest.mark.parametrize("lang,more", [("en", "More on screen."), ("de", "Mehr auf dem Bildschirm.")])
def test_multi_value_spoken_lists_only_whole_values_with_their_marks(db, lang, more):
    rec = ExtractionRecord.empty([f.name for f in FIELDS])
    for name in ("contribution", "main_results", "methodology"):
        rec.fields[name] = claim(MID, "a quote", 2)
    done_run(db, 4, rec)
    add_review(db, _cid(db, 4, "methodology"), "edit", edited_value="EDITED " + MID)
    a = ask(db, "summarise paper 4", language=lang, spoken_max=SMALL)
    assert len(a.spoken) <= SMALL and a.spoken.endswith(more)
    mark = "(your edit)" if lang == "en" else "(Ihre Änderung)"
    assert "EDITED" not in a.spoken or mark in a.spoken  # an edit is never said without its mark
    assert not a.spoken[: -len(more)].rstrip().endswith("…")  # no value cut off before "More on screen."
    short = ask(db, "summarise paper 1", language=lang, spoken_max=SMALL)  # fits: said whole, no "more"
    assert not short.spoken.endswith(more) and len(short.spoken) <= SMALL


def test_all_papers_spoken_keeps_marks_and_says_more_on_screen(db):
    for pid in (3, 4):
        rec = ExtractionRecord.empty([f.name for f in FIELDS])
        rec.fields["solver"] = claim(f"Solver{pid} " + MID, f"we use Solver{pid}", 1)
        done_run(db, pid, rec)
    add_review(db, _cid(db, 4, "solver"), "edit", edited_value="EDITED " + MID)
    a = ask(db, "which solver do all papers use", spoken_max=SMALL)
    assert len(a.spoken) <= SMALL and a.spoken.endswith("More on screen.")
    assert "EDITED" not in a.spoken or "(your edit)" in a.spoken


SENT = "This sentence is exactly fifty characters long, ok. "  # 50 characters


def _plain_answer_with(db, text, lang="en", limit=None):
    rec = ExtractionRecord.empty([f.name for f in FIELDS])
    rec.fields["solver"] = claim(text, "a quote", 2)
    done_run(db, 4, rec)
    q = "which solver does paper 4 use" if lang == "en" else "Welchen Löser nutzt Paper 4?"
    kw = {} if limit is None else {"spoken_max": limit}
    return answer(db, q, FIELDS, lang, [], **kw)


def test_default_is_no_limit():
    assert DEFAULT_VOICE_MAX_SPOKEN_CHARS == 0


def test_without_a_limit_the_whole_answer_is_spoken_with_marks(db):
    a = _plain_answer_with(db, (SENT * 40).strip())  # 2000 characters of value, no cap given
    assert (SENT * 40).strip() in a.spoken and "More on screen" not in a.spoken and "…" not in a.spoken
    cid = _cid(db, 1, "solver")
    add_review(db, cid, "edit", edited_value=(SENT * 30).strip())
    e = answer(db, "which solver does paper 1 use", FIELDS, "en", [])
    assert e.spoken.endswith("(your edit).") and (SENT * 30).strip() in e.spoken
    assert "page" not in e.spoken.lower() and "we use" not in e.spoken  # quotes and pages stay on screen


def test_an_answer_of_560_characters_fits_a_cap_of_700_whole(db):
    a = _plain_answer_with(db, (SENT * 11).strip(), limit=LIMIT)  # about 560 characters of value
    assert len(a.spoken) > 560 and "More on screen" not in a.spoken and (SENT * 11).strip() in a.spoken


@pytest.mark.parametrize("lang,more", [("en", "More on screen."), ("de", "Mehr auf dem Bildschirm.")])
def test_a_1500_character_answer_is_cut_at_a_sentence_with_more_on_screen(db, lang, more):
    a = _plain_answer_with(db, (SENT * 30).strip(), lang, limit=LIMIT)
    assert len(a.spoken) <= LIMIT and a.spoken.endswith(more)
    body = a.spoken[: -len(more)].rstrip()
    assert body.endswith(".") and not body.endswith("…")
    assert len(a.text) > 1400


def test_list_of_long_values_is_spoken_by_whole_values(db):
    rec = ExtractionRecord.empty([f.name for f in FIELDS])
    for name in ("contribution", "main_results", "methodology"):
        rec.fields[name] = claim((SENT * 6).strip(), "q", 2)  # 300 characters each
    done_run(db, 4, rec)
    a = ask(db, "summarise paper 4")
    assert len(a.spoken) <= LIMIT and a.spoken.endswith("More on screen.")
    assert not a.spoken[: -len("More on screen.")].rstrip().endswith("…")


def test_the_limit_follows_the_setting(db):
    full = _plain_answer_with(db, (SENT * 11).strip(), limit=LIMIT)
    short = answer(db, "which solver does paper 4 use", FIELDS, "en", [], spoken_max=150)
    assert len(short.spoken) <= 150 < len(full.spoken) and short.spoken.endswith("More on screen.")


@pytest.mark.parametrize("lang", ["en", "de"])
def test_edit_mark_survives_a_small_limit(db, lang):
    cid = _cid(db, 1, "solver")
    add_review(db, cid, "edit", edited_value=LONG)
    q = "which solver does paper 1 use" if lang == "en" else "Welchen Löser nutzt Paper 1?"
    a = answer(db, q, FIELDS, lang, [], spoken_max=150)
    mark = "(your edit)" if lang == "en" else "(Ihre Änderung)"
    assert mark in a.spoken and len(a.spoken) <= 150


def test_a_single_overlong_sentence_is_cut_at_a_word_with_more_on_screen():
    from thesis_agent.assistant.answers import _plain
    p = _plain("word " * 100, "en", [], limit=150)
    assert len(p.spoken) <= 150 and p.spoken.endswith(" More on screen.") and "…" not in p.spoken
    assert not p.spoken[: -len(" More on screen.")].endswith(" ")
