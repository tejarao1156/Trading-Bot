"""A per-host, per-route circuit breaker for the model layer.

CLAUDE.md: every network call has a timeout and a per-host breaker, so one slow
host cannot consume the cycle budget. ``ops/health.py`` has a ``CircuitBreaker``
whose state is plain dicts; the model layer calls from four pool threads at once
and cannot share it, so this one keeps its state behind a lock. ``health.py`` is
deliberately not edited, and this module does not import it: model health must
never be able to reach the capability ladder (a source registered there that is
impaired halves the bot's size).

Open means no HTTP call and no booking, and the instant it ends is visible.

What counts as a failure, and what does not, is decided in one place
(:func:`breaker_effect`) so the egress, the gate and the tests agree:

* **A failure** is a transport error, a read timeout after the request left, a
  5xx (including 529) and a 429.
* **A success** is any 200, including a reply that turns out to be REVIEW. One
  empty, truncated or prose answer is a property of that answer, not of the host,
  and benching the only pinned model for it would turn a bad answer into an
  outage (E-054).
* **Neither** is a 401 or 402 (the account's state, which pauses the account
  instead) and a 4xx shape error (which pauses the route instead).
"""

from __future__ import annotations

import datetime as dt
import threading
from dataclasses import dataclass
from enum import StrEnum

from tbot.llm import hours

__all__ = ["BreakerEffect", "HostBreaker", "breaker_effect"]

MAX_PROVIDER_RESET_S = 1800.0
"""A provider-supplied reset is honoured up to this far ahead (30 minutes)."""


class BreakerEffect(StrEnum):
    SUCCESS = "SUCCESS"
    FAILURE = "FAILURE"
    NEUTRAL = "NEUTRAL"


def breaker_effect(http_status: int | None, transport_error: str | None) -> BreakerEffect:
    """What one finished attempt means for the host's breaker."""
    if transport_error:
        return BreakerEffect.FAILURE
    if http_status is None:
        return BreakerEffect.NEUTRAL
    if http_status == 429 or http_status >= 500:
        return BreakerEffect.FAILURE
    if http_status == 200:
        return BreakerEffect.SUCCESS
    return BreakerEffect.NEUTRAL


@dataclass
class _State:
    consecutive: int = 0
    level: int = 0
    open_until: dt.datetime | None = None
    probing: bool = False
    probe_id: str | None = None


class HostBreaker:
    """Three consecutive failures open a key for 300 s, then 600, 1200, 1800.

    Keys are ``(host, route)`` tuples, so the chat route being down does not shut
    the decision route, and the listing GET has its own key. After the open period
    the next attempt is let through as a probe: a success resets everything, a
    failure re-opens for the next, longer period.
    """

    def __init__(self, *, threshold: int = 3, base_s: float = 300.0,
                 cap_s: float = 1800.0) -> None:
        self.threshold = threshold
        self.base_s = base_s
        self.cap_s = cap_s
        self._lock = threading.Lock()
        self._states: dict[tuple[str, str], _State] = {}

    def _now(self, now: dt.datetime | None) -> dt.datetime:
        return hours.wall_now() if now is None else now

    def allow(self, key: tuple[str, str], now: dt.datetime | None = None,
              *, probe_id: str | None = None) -> bool:
        """Whether a request may be made to ``key`` now."""
        at = self._now(now)
        with self._lock:
            state = self._states.get(key)
            if state is None or state.open_until is None:
                return True
            if at < state.open_until:
                return False
            if state.probing:
                return probe_id is not None and state.probe_id == probe_id
            state.probing = True
            state.probe_id = probe_id
            return True

    def until(self, key: tuple[str, str], now: dt.datetime | None = None
              ) -> dt.datetime | None:
        """When ``key`` closes again, or ``None`` if it is not open."""
        at = self._now(now)
        with self._lock:
            state = self._states.get(key)
            if state is None or state.open_until is None:
                return None
            if at < state.open_until or state.probing:
                return state.open_until
            return None

    def record_success(self, key: tuple[str, str]) -> None:
        with self._lock:
            self._states.pop(key, None)

    def record_failure(self, key: tuple[str, str], *, until: dt.datetime | None = None,
                       now: dt.datetime | None = None) -> None:
        """Count one failure. ``until`` is the provider's own reset instant (429).

        A provider instant opens the key at once and is capped at thirty minutes;
        it is authoritative, so it neither escalates nor is escalated.
        """
        at = self._now(now)
        with self._lock:
            state = self._states.setdefault(key, _State())
            state.consecutive += 1
            state.probing = False
            state.probe_id = None
            already_open = state.open_until is not None and at < state.open_until
            if until is not None:
                ceiling = at + dt.timedelta(seconds=MAX_PROVIDER_RESET_S)
                state.open_until = max(min(until, ceiling), state.open_until or at)
                return
            if already_open or state.consecutive < self.threshold:
                return
            seconds = min(self.base_s * (2 ** state.level), self.cap_s)
            state.open_until = at + dt.timedelta(seconds=seconds)
            state.level += 1

    def snapshot(self, now: dt.datetime | None = None) -> dict[str, dict]:
        """A copy for display, taken under the lock."""
        at = self._now(now)
        with self._lock:
            return {
                f"{host}/{route}": {
                    "consecutive_failures": s.consecutive,
                    "open_until": (s.open_until.isoformat()
                                   if s.open_until and at < s.open_until else None),
                    "level": s.level,
                }
                for (host, route), s in sorted(self._states.items())
            }
