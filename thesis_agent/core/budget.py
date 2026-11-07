"""Monthly API budget, enforced in code. Cap 0 (free mode) blocks every paid call."""
import sqlite3
from datetime import datetime
from typing import Callable


class BudgetExceeded(Exception):
    """Raised when a paid call would push this month's spend over the cap."""


class BudgetGuard:
    def __init__(
        self,
        conn: sqlite3.Connection,
        cap_eur: float,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self.conn = conn
        self.cap_eur = cap_eur
        self.now = now

    def spent_this_month(self) -> float:
        prefix = self.now().strftime("%Y-%m")
        row = self.conn.execute(
            "SELECT COALESCE(SUM(eur), 0) FROM spend WHERE substr(at, 1, 7) = ?", (prefix,)
        ).fetchone()
        return float(row[0])

    def remaining(self) -> float:
        return self.cap_eur - self.spent_this_month()

    def check(self, estimated_eur: float) -> None:
        if estimated_eur < 0:
            raise ValueError("estimated_eur must not be negative")
        if estimated_eur > self.remaining() + 1e-9:
            raise BudgetExceeded(
                f"Monthly cap {self.cap_eur:g} EUR, spent {self.spent_this_month():.2f} EUR, "
                f"requested {estimated_eur:.2f} EUR."
            )

    def record(self, eur: float, note: str) -> None:
        if eur < 0:
            raise ValueError("eur must not be negative")
        self.conn.execute(
            "INSERT INTO spend (at, eur, note) VALUES (?, ?, ?)", (self.now().isoformat(), eur, note)
        )
        self.conn.commit()
