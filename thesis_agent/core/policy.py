"""Confidentiality and budget policy for model calls."""
import sqlite3
from typing import Protocol

from thesis_agent.core.budget import BudgetExceeded, BudgetGuard
from thesis_agent.core.guard import assert_sendable


class ProviderPolicyError(Exception):
    """The call is not allowed by the confidentiality or budget rules."""


class _PolicyProvider(Protocol):
    name: str
    model: str
    remote: bool


def ensure_allowed(
    conn: sqlite3.Connection,
    provider: _PolicyProvider,
    paper_id: int,
    budget: BudgetGuard | None,
    estimated_eur: float = 0.0,
) -> None:
    """Local providers always pass. Remote ones need an 'unclassified' paper and budget headroom."""
    if not provider.remote:
        return
    if budget is None:
        raise ProviderPolicyError("A remote provider needs a budget guard.")
    assert_sendable(conn, paper_id)
    if budget.cap_eur <= 0:
        raise BudgetExceeded("Monthly cap is 0 EUR (free mode): remote or paid providers are locked.")
    budget.check(estimated_eur)
