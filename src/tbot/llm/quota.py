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

Two more, added when the paid models arrived, because this ledger's habits were
the model they were written against:

* **A read never writes.** ``usage``, ``available``, ``reset_at`` and
  ``spend_today`` used to ``INSERT OR IGNORE`` a row for the day before reading
  it, so every dashboard poll on a weekend created one: 6 of the 24 rows on file
  were weekends with no request on them, and a row proved nothing about activity.
  Only :meth:`record` and :meth:`mark_exhausted` create rows.
* **A corrupt file does not stop the boot.** The constructor used to raise on a
  garbage file, which is a launchd crash loop for an optional layer. It now builds
  a ledger in a ``broken`` state: nothing is available, nothing is recorded, and
  spend is *unknown* (``None``), never zero.

The day this ledger is keyed by is the **provider's own** UTC window, named as such
(:meth:`provider_window_day`): the provider owns that clock and sends its own
reset. It is not the Eastern market date, which is what the model layer's own
budget (``tbot.llm.spend``) is keyed by.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import logging
import sqlite3
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

__all__ = ["ProviderQuota", "QuotaExceeded", "QuotaLedger"]

log = logging.getLogger(__name__)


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
        self._conn: sqlite3.Connection | None = None
        self.broken: str | None = None
        """Why the file could not be used, or ``None``. A broken ledger refuses
        every call and records nothing; the process still boots."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._conn = sqlite3.connect(str(self.path), isolation_level=None,
                                         check_same_thread=False)
            self._conn.row_factory = sqlite3.Row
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
        except (sqlite3.Error, OSError) as exc:
            self._break(exc)

    def _break(self, exc: BaseException) -> None:
        self.broken = f"{type(exc).__name__}: {exc}"
        log.error("model quota ledger %s is unreadable (%s); the old model layer "
                  "reports itself unavailable and the process still boots",
                  self.path, self.broken)
        if self._conn is not None:
            with contextlib.suppress(sqlite3.Error):
                self._conn.close()
            self._conn = None

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None

    # ------------------------------------------------------------------ state
    _DEFAULTS: ClassVar[dict] = {"requests": 0, "tokens": 0, "spend_usd": 0.0,
                                 "reset_at": None, "recent_json": "[]"}

    def _peek(self, provider: str, day: str) -> dict:
        """The day's row, or the defaults of a row that does not exist yet.

        A SELECT and nothing else. Callers hold the lock and have checked that
        the ledger is not broken.
        """
        row = self._conn.execute(
            "SELECT * FROM quota WHERE provider=? AND window_day=?", (provider, day)
        ).fetchone()
        return dict(row) if row is not None else dict(self._DEFAULTS)

    def _ensure_row(self, provider: str, day: str) -> None:
        """Create the day's row. Only :meth:`record` and :meth:`mark_exhausted` do."""
        self._conn.execute(
            "INSERT OR IGNORE INTO quota (provider, window_day) VALUES (?,?)",
            (provider, day),
        )

    @staticmethod
    def provider_window_day(now: dt.datetime) -> str:
        """The provider's own UTC window for ``now``. Raises on a naive ``now``.

        This was ``_day``, and a naive value was silently read as local time by
        ``astimezone``: the wrong day for several hours every evening, with
        nothing to say so.
        """
        if now.tzinfo is None:
            raise ValueError("timestamp must be timezone-aware")
        return now.astimezone(dt.UTC).date().isoformat()

    def usage(self, provider: str, now: dt.datetime) -> tuple[int, int, float] | None:
        """``(requests, tokens, spend)`` used today, or ``None`` when the ledger is
        broken: unknown is not zero."""
        day = self.provider_window_day(now)
        with self._lock:
            if self.broken is not None:
                return None
            try:
                row = self._peek(provider, day)
            except sqlite3.Error as exc:
                self._break(exc)
                return None
            return row["requests"], row["tokens"], row["spend_usd"]

    def reset_at(self, provider: str, now: dt.datetime) -> dt.datetime | None:
        day = self.provider_window_day(now)
        with self._lock:
            if self.broken is not None:
                return None
            try:
                row = self._peek(provider, day)
            except sqlite3.Error as exc:
                self._break(exc)
                return None
            return dt.datetime.fromisoformat(row["reset_at"]) if row["reset_at"] else None

    # ------------------------------------------------------------- decisions
    def available(self, provider: str, now: dt.datetime) -> tuple[bool, str]:
        """Whether a call may be made, and why not if it may not."""
        quota = self.quotas.get(provider)
        if quota is None:
            return False, f"unknown provider {provider}"
        day = self.provider_window_day(now)
        with self._lock:
            if self.broken is not None:
                return False, f"ledger unreadable: {self.broken}"
            try:
                row = self._peek(provider, day)
            except sqlite3.Error as exc:
                self._break(exc)
                return False, f"ledger unreadable: {self.broken}"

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
        are counted too. Under-counting is how a bot silently exceeds a cap. A
        broken ledger books nothing.
        """
        day = self.provider_window_day(now)
        with self._lock:
            if self.broken is not None:
                return
            try:
                self._ensure_row(provider, day)
                row = self._peek(provider, day)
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
            except sqlite3.Error as exc:
                self._break(exc)

    def mark_exhausted(self, provider: str, now: dt.datetime,
                       until: dt.datetime | None = None) -> None:
        """Stop calling a provider until its window resets.

        Honours an observed reset time rather than assuming midnight, because
        the window may be rolling.
        """
        until = until or (now.astimezone(dt.UTC) + dt.timedelta(days=1)).replace(
            hour=0, minute=0, second=0, microsecond=0
        )
        day = self.provider_window_day(now)
        with self._lock:
            if self.broken is not None:
                return
            try:
                self._ensure_row(provider, day)
                self._conn.execute(
                    "UPDATE quota SET reset_at=? WHERE provider=? AND window_day=?",
                    (until.isoformat(), provider, day),
                )
            except sqlite3.Error as exc:
                self._break(exc)

    def spend_today(self, now: dt.datetime) -> float | None:
        """Dollars booked in today's provider window, or ``None`` when unknown."""
        day = self.provider_window_day(now)
        with self._lock:
            if self.broken is not None:
                return None
            try:
                row = self._conn.execute(
                    "SELECT COALESCE(SUM(spend_usd),0) AS s FROM quota WHERE window_day=?",
                    (day,),
                ).fetchone()
            except sqlite3.Error as exc:
                self._break(exc)
                return None
            return float(row["s"])
