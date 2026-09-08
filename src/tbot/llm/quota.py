"""Quota ledger for free model tiers.

The constraint this exists to respect: OpenRouter allows 20 requests a minute
and **50 a day** on free models, rising to 1,000 after a one-time credit
purchase. The daily cap is **account-wide across every free model**, so rotating
between them buys nothing. Only a different provider adds budget.

Three properties matter:

* **Persistent.** A restart mid-session must not reset the counters and blow
  through a rolling daily window.
* **Single writer.** Two processes, or a retry racing a timeout, would otherwise
  double-spend the same budget.
* **Reset comes from the provider.** The window may be rolling rather than
  midnight, so an observed reset header is trusted over any assumption.
"""

from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path

__all__ = ["ProviderQuota", "QuotaExceeded", "QuotaLedger"]


class QuotaExceeded(RuntimeError):
    """Raised when every configured provider is out of budget."""


@dataclass(frozen=True, slots=True)
class ProviderQuota:
    """What one provider allows. Numbers live in config, never hard-coded.

    Providers change these without notice: OpenRouter cut its free daily
    allowance from 200 to 50 in 2025, and other tiers have been withdrawn
    entirely. Treat any number here as a default to be overridden by an observed
    header.
    """

    name: str
    requests_per_minute: int
    requests_per_day: int
    tokens_per_day: int | None = None
    is_free: bool = True
    cost_per_million_input: float = 0.0
    cost_per_million_output: float = 0.0


class QuotaLedger:
    """Tracks spend per provider, durably and under a lock."""

    def __init__(self, path: str | Path, *, quotas: dict[str, ProviderQuota]):
        self.path = Path(path)
        self.quotas = quotas
        self._lock = threading.Lock()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.path), isolation_level=None,
                                     check_same_thread=False)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute(
            """CREATE TABLE IF NOT EXISTS quota (
                   provider TEXT NOT NULL,
                   window_day TEXT NOT NULL,
                   requests INTEGER NOT NULL DEFAULT 0,
                   tokens INTEGER NOT NULL DEFAULT 0,
                   spend_usd REAL NOT NULL DEFAULT 0,
                   reset_at TEXT,
                   recent_json TEXT NOT NULL DEFAULT '[]',
                   PRIMARY KEY (provider, window_day))"""
        )

    def close(self) -> None:
        self._conn.close()

    # ------------------------------------------------------------------ state
    def _row(self, provider: str, day: str) -> sqlite3.Row:
        self._conn.execute(
            "INSERT OR IGNORE INTO quota (provider, window_day) VALUES (?,?)",
            (provider, day),
        )
        self._conn.row_factory = sqlite3.Row
        return self._conn.execute(
            "SELECT * FROM quota WHERE provider=? AND window_day=?", (provider, day)
        ).fetchone()

    @staticmethod
    def _day(now: dt.datetime) -> str:
        return now.astimezone(dt.UTC).date().isoformat()

    def usage(self, provider: str, now: dt.datetime) -> tuple[int, int, float]:
        """``(requests, tokens, spend)`` used today."""
        with self._lock:
            row = self._row(provider, self._day(now))
            return row["requests"], row["tokens"], row["spend_usd"]

    def reset_at(self, provider: str, now: dt.datetime) -> dt.datetime | None:
        with self._lock:
            row = self._row(provider, self._day(now))
            return dt.datetime.fromisoformat(row["reset_at"]) if row["reset_at"] else None

    # ------------------------------------------------------------- decisions
    def available(self, provider: str, now: dt.datetime) -> tuple[bool, str]:
        """Whether a call may be made, and why not if it may not."""
        quota = self.quotas.get(provider)
        if quota is None:
            return False, f"unknown provider {provider}"
        with self._lock:
            row = self._row(provider, self._day(now))

            reset = dt.datetime.fromisoformat(row["reset_at"]) if row["reset_at"] else None
            if reset is not None and now < reset:
                return False, f"rate limited until {reset:%H:%M:%S}"

            if row["requests"] >= quota.requests_per_day:
                return False, f"daily cap {quota.requests_per_day} reached"
            if quota.tokens_per_day is not None and row["tokens"] >= quota.tokens_per_day:
                return False, f"daily token cap {quota.tokens_per_day} reached"

            recent = [dt.datetime.fromisoformat(t) for t in json.loads(row["recent_json"])]
            cutoff = now - dt.timedelta(minutes=1)
            recent = [t for t in recent if t > cutoff]
            if len(recent) >= quota.requests_per_minute:
                return False, f"per-minute cap {quota.requests_per_minute} reached"
        return True, ""

    def record(
        self, provider: str, now: dt.datetime, *,
        tokens: int = 0, spend_usd: float = 0.0,
        reset_at: dt.datetime | None = None,
    ) -> None:
        """Book one call. Called whether it succeeded or not.

        A rejected request still consumes budget on some providers, so failures
        are counted too. Under-counting is how a bot silently exceeds a cap.
        """
        with self._lock:
            day = self._day(now)
            row = self._row(provider, day)
            recent = [dt.datetime.fromisoformat(t) for t in json.loads(row["recent_json"])]
            cutoff = now - dt.timedelta(minutes=1)
            recent = [t for t in recent if t > cutoff]
            recent.append(now)
            self._conn.execute(
                """UPDATE quota SET requests=requests+1, tokens=tokens+?,
                       spend_usd=spend_usd+?, recent_json=?,
                       reset_at=COALESCE(?, reset_at)
                   WHERE provider=? AND window_day=?""",
                (tokens, spend_usd,
                 json.dumps([t.isoformat() for t in recent]),
                 reset_at.isoformat() if reset_at else None,
                 provider, day),
            )

    def mark_exhausted(self, provider: str, now: dt.datetime,
                       until: dt.datetime | None = None) -> None:
        """Stop calling a provider until its window resets.

        Honours an observed reset time rather than assuming midnight, because
        the window may be rolling.
        """
        until = until or (now.astimezone(dt.UTC) + dt.timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        with self._lock:
            day = self._day(now)
            self._row(provider, day)
            self._conn.execute(
                "UPDATE quota SET reset_at=? WHERE provider=? AND window_day=?",
                (until.isoformat(), provider, day),
            )

    def spend_today(self, now: dt.datetime) -> float:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(spend_usd),0) AS s FROM quota WHERE window_day=?",
                (self._day(now),),
            ).fetchone()
            return float(row[0] if not isinstance(row, sqlite3.Row) else row["s"])
