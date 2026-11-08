"""Which paper and which field a question means (rule-based; no model calls)."""
from thesis_agent.assistant.resolve import detect_language, pick_option, resolve_fields, resolve_papers
from pathlib import Path

from thesis_agent.fields import FieldSpec, load_fields

SHIPPED = Path(__file__).resolve().parent.parent / "config" / "fields.yaml"

FILES = {
    1: "Smith2021_MPC_heat_pump_kiln.pdf",
    2: "Mueller2022_MPC_battery_storage.pdf",
    3: "Lee2023_MPC_chiller_plant.pdf",
    4: "Kim2020_scheduling_glass_furnace.pdf",
}


def add_papers(conn):
    for i, name in FILES.items():
        conn.execute("INSERT INTO papers (id, sha256, path, filename) VALUES (?,?,?,?)",
                     (i, f"sha{i}", f"/p/{name}", name))
    conn.commit()


def ids(rows):
    return [r["id"] for r in rows]


def test_paper_number_in_digits_words_and_german_words(conn):
    add_papers(conn)
    for text in ("which solver does paper 3 use", "which solver does paper three use",
                 "Welchen Löser nutzt Paper drei?", "Nummer drei bitte", "Paper Nr. 3", "Nummer 3"):
        assert ids(resolve_papers(conn, text, [])) == [3], text
    assert ids(resolve_papers(conn, "compare paper 1 and 4", [])) == [1, 4]
    assert ids(resolve_papers(conn, "Paper vier", [2])) == [4]


def test_paper_number_up_to_thirty_and_unknown_number_gives_nothing(conn):
    add_papers(conn)
    assert resolve_papers(conn, "paper twenty-seven", []) == []
    assert resolve_papers(conn, "Paper fünf", []) == []  # there is no paper 5


def test_title_words_pick_the_right_paper(conn):
    add_papers(conn)
    assert ids(resolve_papers(conn, "what is the solver of the battery paper", [])) == [2]
    assert ids(resolve_papers(conn, "summarise the MPC heat pump paper", [])) == [1]
    assert ids(resolve_papers(conn, "Was ist neu im Glass-Furnace Paper?", [])) == [4]


def test_ambiguous_title_returns_several_papers(conn):
    add_papers(conn)
    assert ids(resolve_papers(conn, "which solver does the MPC paper use", [])) == [1, 2, 3]


def test_this_paper_uses_the_last_one(conn):
    add_papers(conn)
    for text in ("which solver does this paper use", "what does it use", "Welchen Löser nutzt dieses Paper?"):
        assert ids(resolve_papers(conn, text, [2])) == [2], text
    assert resolve_papers(conn, "which solver does it use", []) == []
    assert resolve_papers(conn, "hello there", [2]) == []  # no reference at all: the caller decides


def test_pick_option_reads_ordinals_in_both_languages():
    names = ["a.pdf", "b.pdf", "c.pdf"]
    assert pick_option("the first one", names) == 0
    assert pick_option("number two", names) == 1
    assert pick_option("das zweite", names) == 1
    assert pick_option("Die dritte bitte", names) == 2
    assert pick_option("2", names) == 1
    assert pick_option("b.pdf", names) == 1
    assert pick_option("number five", names) is None
    assert pick_option("which solver does paper 2 use", names) is None


def spec(name, label, aliases=()):
    return FieldSpec(name=name, label=label, group="g", question=f"{name}?", aliases=list(aliases))


def test_umlauts_and_case_do_not_matter_for_fields():
    fields = [spec("solver", "Solver"), spec("main_results", "Main results", ["Ergebnisse"]),
              spec("fuels_and_emissions", "Fuels and emissions", ["Brennstoffe"])]
    assert [f.name for f in resolve_fields("WHICH SOLVER?", fields)] == ["solver"]
    assert [f.name for f in resolve_fields("Welche ERGEBNISSE?", fields)] == ["main_results"]
    assert [f.name for f in resolve_fields("main results please", fields)] == ["main_results"]
    assert [f.name for f in resolve_fields("main_results", fields)] == ["main_results"]
    assert [f.name for f in resolve_fields("welche Brennstoffe", fields)] == ["fuels_and_emissions"]
    assert resolve_fields("resolver", fields) == []  # whole words only


def test_field_aliases_from_fields_yaml_are_used(tmp_path):
    p = tmp_path / "fields.yaml"
    p.write_text("fields:\n  - name: solver\n    label: Solver\n    group: g\n    question: Which solver?\n"
                 "    aliases: [Löser, optimiser]\n  - name: objective\n    label: Objective\n    group: g\n"
                 "    question: What is minimised?\n    aliases: [Zielfunktion, goal]\n", encoding="utf-8")
    fields = load_fields(p)
    assert [f.name for f in resolve_fields("Welchen löser nutzt Paper 5?", fields)] == ["solver"]
    assert [f.name for f in resolve_fields("welchen Loeser", fields)] == ["solver"]
    assert [f.name for f in resolve_fields("Was ist die Zielfunktion?", fields)] == ["objective"]


def test_longer_alias_wins_over_a_word_inside_it():
    fields = [spec("horizon_and_timestep", "Horizon and timestep", ["prediction horizon"]),
              spec("forecasting", "Forecasting", ["prediction"])]
    assert [f.name for f in resolve_fields("what is the prediction horizon", fields)] == ["horizon_and_timestep"]
    assert [f.name for f in resolve_fields("how is the prediction made", fields)] == ["forecasting"]


def test_detect_language_german_and_english():
    assert detect_language("Welchen Löser nutzt Paper fünf?") == "de"
    assert detect_language("Was ist neu in diesem Paper?") == "de"
    assert detect_language("Fasse Paper 2 zusammen") == "de"
    assert detect_language("Which solver does paper five use?") == "en"
    assert detect_language("summarise paper 2") == "en"
    assert detect_language("") == "en"
    assert detect_language("Gurobi") == "en"


# ---- review fix round ------------------------------------------------------------------------------

def test_generic_domain_words_and_a_single_weak_title_word_do_not_beat_the_last_paper(conn):
    add_papers(conn)
    # "heat" and "demand" are generic, so nothing is named and the caller stays with the last paper (answers test)
    assert resolve_papers(conn, "what solver is used for the heat demand", [2]) == []
    assert resolve_papers(conn, "what is the energy model of the plant", []) == []  # generic words only
    assert ids(resolve_papers(conn, "which solver is used in the kiln", [2])) == [2]  # one weak word: keep last
    assert ids(resolve_papers(conn, "which solver is used in the kiln", [])) == [1]
    assert ids(resolve_papers(conn, "which solver does the kiln paper use", [2])) == [1]  # named as a paper


def test_no_and_nr_need_a_dot_or_a_digit(conn):
    add_papers(conn)
    assert resolve_papers(conn, "no one knows the solver", []) == []
    assert ids(resolve_papers(conn, "Nr. drei", [])) == [3]
    assert ids(resolve_papers(conn, "no 2 please", [])) == [2]
    assert ids(resolve_papers(conn, "nr 4", [])) == [4]


def test_and_continuation_does_not_read_quantities_as_papers(conn):
    add_papers(conn)
    for i in range(5, 25):
        conn.execute("INSERT INTO papers (id, sha256, path, filename) VALUES (?,?,?,?)", (i, f"s{i}", f"/p{i}", f"x{i}.pdf"))
    conn.commit()
    assert ids(resolve_papers(conn, "paper 1 and 24 hours", [])) == [1]
    assert ids(resolve_papers(conn, "papers 1 and 3", [])) == [1, 3]
    assert ids(resolve_papers(conn, "paper 1 and paper 24", [])) == [1, 24]
    assert ids(resolve_papers(conn, "paper 1 and 99", [])) == [1]  # a continuation that is no paper is dropped


def test_words_shared_by_english_and_german_do_not_count_as_english():
    assert detect_language("Solver Paper fünf") == "de"
    assert detect_language("Ergebnisse Paper zwei") == "de"
    assert detect_language("results paper two") == "en"


def test_ordinals_out_of_range_are_still_recognised_as_picks():
    from thesis_agent.assistant.resolve import looks_like_pick
    names = ["a.pdf", "b.pdf", "c.pdf"]
    assert pick_option("the fourth one", names) is None and looks_like_pick("the fourth one")
    assert pick_option("das fünfte", names) is None and looks_like_pick("das fünfte")
    assert looks_like_pick("number 7") and not looks_like_pick("which solver does paper 2 use")


def test_singular_and_plural_aliases_pick_their_own_field():
    fields = load_fields(SHIPPED)
    assert [f.name for f in resolve_fields("Welche Anlagen werden modelliert?", fields)] == ["system_assets"]
    assert [f.name for f in resolve_fields("In welcher Anlage wurde es getestet?", fields)] == ["setting_and_sector"]
    assert [f.name for f in resolve_fields("which plant was it tested in", fields)] == ["setting_and_sector"]
    assert [f.name for f in resolve_fields("what is the setting", fields)] == ["setting_and_sector"]
