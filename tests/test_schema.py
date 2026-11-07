import sqlite3

import pytest
from pydantic import ValidationError

from thesis_agent.config import Settings
from thesis_agent.core.schema import FIELD_NAMES, SECTORS, Claim, ExtractionRecord


def test_empty_record_has_every_field_as_none():
    rec = ExtractionRecord.empty()
    assert set(rec.fields) == set(FIELD_NAMES)
    assert all(v is None for v in rec.fields.values())
    assert rec.limitations == [] and rec.sector is None


def test_field_names_and_sectors_are_the_spec_values():
    assert len(FIELD_NAMES) == 16 and "solver" in FIELD_NAMES
    assert SECTORS == ("same sector", "analogous process industry", "building/other")


def test_claim_requires_quote_and_page():
    with pytest.raises(ValidationError):
        Claim(value="LP", page=1)
    with pytest.raises(ValidationError):
        Claim(value="LP", quote="uses linear programming", page=0)


def test_claim_defaults_unverified_author_stated():
    c = Claim(value="LP", quote="uses linear programming", page=3)
    assert c.verified is False and c.kind == "author-stated"


def test_record_round_trips_json():
    rec = ExtractionRecord.empty()
    rec.fields["solver"] = Claim(value="Gurobi", quote="solved with Gurobi 9", page=2, verified=True)
    rec.limitations.append(Claim(value="small case", quote="only one plant", page=5, kind="agent-inferred"))
    assert ExtractionRecord.model_validate_json(rec.model_dump_json()) == rec


def test_record_ignores_extra_keys_from_the_model():
    rec = ExtractionRecord.model_validate({"fields": {"solver": None}, "surprise": 1})
    assert set(rec.fields) == set(FIELD_NAMES)


def test_extractions_table_status_check(conn):
    conn.execute("INSERT INTO papers (sha256, path, filename) VALUES ('a', '/x', 'a.pdf')")
    conn.execute("INSERT INTO papers (sha256, path, filename) VALUES ('b', '/x', 'b.pdf')")
    sql = (
        "INSERT INTO extractions (paper_id, status, provider, model, prompt_version, created_at) "
        "VALUES (?, ?, 'p', 'm', 'v1', 't')"
    )
    conn.execute(sql, (1, "done"))
    with pytest.raises(sqlite3.IntegrityError, match="CHECK"):
        conn.execute(sql, (2, "weird"))


def test_settings_defaults():
    s = Settings()
    assert (s.llm_provider, s.max_pages, s.chunk_chars) == ("ollama", 80, 12000)
    assert s.monthly_cap_eur == 0.0 and s.llm_model is None


def test_new_fields_for_contribution_methodology_results_outlook():
    for name in ("contribution", "methodology", "main_results", "outlook_and_future_work"):
        assert name in FIELD_NAMES
    assert len(FIELD_NAMES) == len(set(FIELD_NAMES)) == 16


def test_claim_can_carry_several_evidence_passages():
    from thesis_agent.core.schema import Evidence
    c = Claim(value="x", quote="first passage of the paper", page=2,
              evidence=[Evidence(quote="first passage of the paper", page=2),
                        Evidence(quote="second passage of the paper", page=5)])
    assert [e.page for e in c.evidence] == [2, 5]
    assert Claim(value="x", quote="first passage of the paper", page=2).evidence == []
