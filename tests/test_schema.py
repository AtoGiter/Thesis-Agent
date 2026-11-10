import sqlite3

import pytest
from pydantic import ValidationError

from thesis_agent.config import Settings
from thesis_agent.core.schema import SECTORS, Claim, ExtractionRecord


def test_empty_record_has_every_field_as_none():
    rec = ExtractionRecord.empty(["a", "solver"])
    assert set(rec.fields) == {"a", "solver"}
    assert all(v is None for v in rec.fields.values())
    assert rec.limitations == [] and rec.sector is None


def test_sectors_are_the_spec_values():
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
    rec = ExtractionRecord.empty(["solver"])
    rec.fields["solver"] = Claim(value="Gurobi", quote="solved with Gurobi 9", page=2, verified=True)
    rec.limitations.append(Claim(value="small case", quote="only one plant", page=5, kind="agent-inferred"))
    assert ExtractionRecord.model_validate_json(rec.model_dump_json()) == rec


def test_record_ignores_extra_keys_from_the_model():
    rec = ExtractionRecord.model_validate({"fields": {"solver": None}, "surprise": 1})
    assert set(rec.fields) == {"solver"}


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


def test_claim_can_carry_several_evidence_passages():
    from thesis_agent.core.schema import Evidence
    c = Claim(value="x", quote="first passage of the paper", page=2,
              evidence=[Evidence(quote="first passage of the paper", page=2),
                        Evidence(quote="second passage of the paper", page=5)])
    assert [e.page for e in c.evidence] == [2, 5]
    assert Claim(value="x", quote="first passage of the paper", page=2).evidence == []
