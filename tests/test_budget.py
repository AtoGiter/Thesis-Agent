from datetime import datetime

import pytest

from thesis_agent.core.budget import BudgetExceeded, BudgetGuard


def _guard(conn, cap=10.0, when=datetime(2026, 11, 15)):
    return BudgetGuard(conn, cap_eur=cap, now=lambda: when)


def test_check_passes_under_cap(conn):
    _guard(conn).check(1.0)


def test_check_blocks_when_estimate_exceeds_remaining(conn):
    g = _guard(conn)
    g.record(9.50, "batch")
    with pytest.raises(BudgetExceeded, match="10"):
        g.check(0.60)


def test_exact_cap_allowed(conn):
    g = _guard(conn)
    g.record(9.00, "batch")
    g.check(1.00)


def test_free_mode_blocks_any_paid_call(conn):
    g = _guard(conn, cap=0.0)
    with pytest.raises(BudgetExceeded):
        g.check(0.01)
    g.check(0.0)


def test_spend_resets_next_month(conn):
    _guard(conn, when=datetime(2026, 11, 30)).record(9.99, "old")
    dec = _guard(conn, when=datetime(2026, 12, 1))
    assert dec.spent_this_month() == 0.0 and dec.remaining() == 10.0


def test_record_accumulates(conn):
    g = _guard(conn)
    g.record(1.25, "a")
    g.record(2.00, "b")
    assert g.spent_this_month() == pytest.approx(3.25)
    assert g.remaining() == pytest.approx(6.75)


def test_negative_amounts_rejected(conn):
    g = _guard(conn)
    with pytest.raises(ValueError):
        g.record(-1.0, "x")
    with pytest.raises(ValueError):
        g.check(-1.0)
