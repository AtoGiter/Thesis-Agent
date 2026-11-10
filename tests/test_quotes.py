from thesis_agent.core.quotes import MIN_QUOTE_CHARS, normalize_text, verify_quote

P1 = "Introduction. The controller minimizes primary energy consumption in the plant."
P2 = "Method. A rolling horizon of 24 hours is used with hourly time steps."
P3 = "Results. The final schedule reduces gas use by twelve percent overall."
PAGES = [P1, P2, P3]


def test_min_quote_length_is_20():
    assert MIN_QUOTE_CHARS == 20


def test_exact_quote_found_on_claimed_page():
    assert verify_quote("A rolling horizon of 24 hours is used", PAGES, claimed_page=2) == 2


def test_wrong_page_is_corrected():
    assert verify_quote("reduces gas use by twelve percent", PAGES, claimed_page=1) == 3


def test_no_claimed_page_searches_in_order():
    assert verify_quote("minimizes primary energy consumption", PAGES) == 1


def test_line_break_hyphenation_matches():
    pages = ["The study shows that energy consump-\ntion is reduced by the controller."]
    assert verify_quote("energy consumption is reduced by the controller", pages) == 1


def test_real_hyphen_across_line_break_matches_either_way():
    pages = ["We use a model-\npredictive controller for the kiln and the dryer."]
    assert verify_quote("a model-predictive controller for the kiln", pages) == 1
    assert verify_quote("a model predictive controller for the kiln", pages) == 1


def test_ligature_and_curly_quotes_match():
    pages = ["Overall the ﬁnal “optimal” schedule is computed daily by the solver."]
    assert verify_quote('the final "optimal" schedule is computed daily', pages) == 1


def test_case_and_whitespace_insensitive():
    assert verify_quote("THE   CONTROLLER minimizes\nprimary energy", PAGES) == 1


def test_invented_quote_returns_none():
    assert verify_quote("the controller halves the carbon emissions of the plant", PAGES) is None


def test_short_quote_rejected_even_if_present():
    assert verify_quote("rolling horizon", PAGES) is None


def test_german_umlauts_match():
    pages = ["Die Wärmespeicher senken den Primärenergieverbrauch deutlich."]
    assert verify_quote("Die Wärmespeicher senken den Primärenergieverbrauch", pages) == 1


def test_quote_spanning_page_break_is_rejected():
    pages = ["The study shows that energy consumption is", "reduced by the controller in all cases."]
    assert verify_quote("energy consumption is reduced by the controller", pages) is None


def test_bad_claimed_page_is_ignored_not_crash():
    assert verify_quote("minimizes primary energy consumption", PAGES, claimed_page=99) == 1


def test_normalize_text_basics():
    assert normalize_text("  Hello\n\tWORLD ﬁne ") == "hello world fine"


def test_soft_hyphen_line_break_matches():
    pages = ["Energy consump\u00ad\ntion is reduced by the controller in every scenario."]
    assert verify_quote("Energy consumption is reduced by the controller", pages) == 1


def test_zero_width_characters_ignored():
    pages = ["The contro\u200bller minimizes the primary energy\ufeff consumption of the plant."]
    assert verify_quote("The controller minimizes the primary energy consumption", pages) == 1


def test_dropped_minus_sign_is_rejected():
    pages = ["The heat storage set point is set to \u221215 \u00b0C during the night hours."]
    assert verify_quote("heat storage set point is set to 15 \u00b0C during the night", pages) is None
    assert verify_quote("heat storage set point is set to -15 \u00b0C during the night", pages) == 1


def test_range_cannot_become_one_number():
    pages = ["The heat pump has a thermal power between 10\u201320 kW in this study."]
    assert verify_quote("heat pump has a thermal power between 1020 kW", pages) is None
    assert verify_quote("heat pump has a thermal power between 10-20 kW", pages) == 1


def test_negative_number_not_confused_with_positive():
    pages = ["The correlation coefficient was found to be -0.3 overall in the sample."]
    assert verify_quote("correlation coefficient was found to be 0.3 overall", pages) is None


_TBL = ("Runtime and savings flattened 21 14\n[[TABLE 1]]\n| Case | Hot | Cold |\n| --- | --- | --- |\n"
        "| Runtime(days) | 21 | 14 |\n| Saving | 7.77% | -36.35% |\n[[/TABLE]]")


def test_table_row_quote_verifies_when_all_cells_in_one_row():
    assert verify_quote("| Runtime(days) | 21 | 14 |", ["x", _TBL], 2) == 2
    assert verify_quote("Runtime(days) | 21 | 14", ["x", _TBL]) == 2


def test_table_row_quote_with_one_number_changed_is_rejected():
    assert verify_quote("| Runtime(days) | 22 | 14 |", [_TBL], 1) is None


def test_table_row_cells_must_be_in_order():
    assert verify_quote("| Runtime(days) | 14 | 21 |", [_TBL], 1) is None


def test_cells_from_different_rows_do_not_verify():
    assert verify_quote("| Runtime(days) | 7.77% | 14 |", [_TBL], 1) is None


def test_quote_without_pipe_still_strict():
    assert verify_quote("Runtime and savings flattened 21 14", [_TBL], 1) == 1
    assert verify_quote("Runtime and savings flattened 21 15", [_TBL], 1) is None


def test_percent_and_minus_signs_in_cells_survive():
    assert verify_quote("| Saving | 7.77% | -36.35% |", [_TBL], 1) == 1
    assert verify_quote("| Saving | 7.77% | 36.35% |", [_TBL], 1) is None
    assert verify_quote("| Saving | 7.77 | -36.35% |", [_TBL], 1) is None


def test_prose_quote_with_a_pipe_verifies_on_a_page_with_that_sentence():
    pages = ["Lemma 2. Assume the norm |x_k| is bounded for every iteration of the scheme."]
    assert verify_quote("the norm |x_k| is bounded for every iteration", pages) == 1
    pages = ["Recall that P(A|B) is the conditional probability of A given B."]
    assert verify_quote("P(A|B) is the conditional probability of A", pages) == 1


def test_prose_quote_with_a_pipe_that_is_not_on_the_page_is_rejected():
    pages = ["Lemma 2. Assume the norm |x_k| is bounded for every iteration of the scheme."]
    assert verify_quote("the norm |x_k| is unbounded for every iteration", pages) is None


def test_quote_with_a_pipe_matching_neither_way_is_rejected():
    pages = ["Nothing about that here. The controller minimizes primary energy consumption."]
    assert verify_quote("| Solver | HiGHS | 12 percent |", pages) is None
