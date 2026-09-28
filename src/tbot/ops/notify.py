"""Getting a human's attention when the loop cannot fix itself.

FM13 (``docs/specs/spec-supervision/failure-modes.md``, CAP-3/CAP-4): nothing
in ``src/`` had ever notified anyone of anything. A 61 MB log with 347 unread
``ERROR`` lines is not a notification path, it is a filing cabinet nobody
opens until they already suspect something is wrong.

**Disabled by default**, the same way the Postgres mirror is: absent
``TBOT_NOTIFY_WEBHOOK_URL`` (env), :func:`build_notifier` returns a
:class:`Notifier` whose :attr:`Notifier.enabled` is ``False`` and whose
:meth:`Notifier.notify` is a no-op that touches no network and returns
``False``. There is no credential this could leak by merely existing; a
webhook URL an operator pastes in is the whole configuration surface, and it
is read the same way every other ``TBOT_*`` setting is -- through the merged
environment ``build`` already assembles, never a second path.

**Never the loop's critical path.** Every send is one HTTP POST behind a
short timeout, wrapped in ``except Exception`` and logged rather than raised
-- exactly like every other network call this system makes. A notifier that
can crash the cycle it is reporting on reproduces the failure one level up,
which is the next failure mode this same spec names (CAP-5) and the reason
this module never lets a delivery failure become the caller's problem.

**Throttled per message**, not globally: a stage that fails every cycle --
the exact case a notifier exists for -- must not page the operator once a
minute forever, and a second, unrelated failure must still get through while
the first is being throttled.
"""
from __future__ import annotations

import datetime as dt
import logging
import os
import threading
from collections.abc import Callable

log = logging.getLogger(__name__)

NOTIFY_WEBHOOK_ENV = "TBOT_NOTIFY_WEBHOOK_URL"

DEFAULT_TIMEOUT_S = 5.0
"""Short and unconditional. A hung notification endpoint must cost this
process at most a few seconds, never a slot in a 60-second cycle budget."""

DEFAULT_MIN_INTERVAL_S = 300.0
"""The floor between two notifications carrying the same message text."""


def webhook_url(env: dict[str, str] | None = None) -> str:
    """The configured webhook, or ``""`` when notification is not armed.

    ``env`` defaults to ``os.environ``, exactly like :func:`tbot.config.load_config`,
    so a caller that already has the merged environment (``build``'s
    ``_merged_env``) gets the same answer a fresh read of ``os.environ``
    would -- one source of truth for what this host has armed.
    """
    source = os.environ if env is None else env
    return (source.get(NOTIFY_WEBHOOK_ENV) or "").strip()


class Notifier:
    """Posts a short message to a configured webhook, throttled per message.

    One instance per process, constructed once by :func:`build_notifier` and
    held on ``Application.notifier`` -- a module-level singleton would give
    every test the same throttle state as every other test's, which is
    exactly the kind of cross-test leakage this repository's tests are
    written to avoid.
    """

    def __init__(self, url: str = "", *, timeout_s: float = DEFAULT_TIMEOUT_S,
                 min_interval_s: float = DEFAULT_MIN_INTERVAL_S,
                 post: Callable[..., object] | None = None) -> None:
        self.url = url
        self.timeout_s = timeout_s
        self.min_interval_s = min_interval_s
        self._post = post
        self._lock = threading.Lock()
        self._last_sent: dict[str, dt.datetime] = {}

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    def notify(self, message: str, *, level: str = "error",
               now: dt.datetime | None = None) -> bool:
        """Send ``message`` unless disabled, empty, or sent too recently.

        Returns whether a send was attempted -- not a delivery guarantee.
        The request itself is best-effort: any failure is caught inside
        :meth:`_send` and logged, never raised, so a caller never has to
        guard this call in its own ``try``.
        """
        if not self.enabled or not message:
            return False
        at = now if now is not None else dt.datetime.now(dt.UTC)
        with self._lock:
            last = self._last_sent.get(message)
            if last is not None and (at - last).total_seconds() < self.min_interval_s:
                return False
            self._last_sent[message] = at
        self._send(message, level=level, at=at)
        return True

    def _send(self, message: str, *, level: str, at: dt.datetime) -> None:
        try:
            poster = self._post
            if poster is None:
                poster = _default_post
            poster(self.url,
                   json={"text": f"[tbot:{level}] {message}",
                         "level": level, "at": at.isoformat()},
                   timeout=self.timeout_s)
        except Exception as exc:
            # A cycle never raises, and neither does the thing telling an
            # operator that a cycle is in trouble.
            log.warning("notification could not be sent: %s: %s",
                        type(exc).__name__, exc)


def _default_post(url: str, *, json: dict, timeout: float) -> None:
    import httpx

    httpx.post(url, json=json, timeout=timeout)


def build_notifier(env: dict[str, str] | None = None) -> Notifier:
    """The notifier ``app.build()`` wires in: armed only when the host named a URL."""
    return Notifier(webhook_url(env))
