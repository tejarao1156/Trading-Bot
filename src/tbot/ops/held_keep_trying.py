"""The boot wiring and the boot line of ``held_read_keep_trying`` (HELD-READ-EVERY-5S, 22 Nov 2026).

``held_read_keep_trying`` makes the held read -- the idle-gap watch between cycles and the engine's in-cycle read --
keep trying: a timeout, a connection error or a server error holds nothing, a rate limit (HTTP 429) holds it 60 s
(then 120, 300, 900 s when repeated with no answer between) and a refused credential (HTTP 401 or 403) holds it
60 s. The behaviour lives in ``tbot.data.webull_quotes`` (the gate and the state), ``tbot.data.webull_held_read``
(the in-cycle retry) and ``tbot.data.webull_chain`` (the idle loop's gate). This module is the paper-only switch
between them and the configuration, and the line that says at every boot what is on and where the value came from:

* :func:`apply_held_keep_trying` is the SECOND lock behind ``HELD_READ_KEEP_TRYING_PINNED``: it turns the reader's flag
  on only for an exact ``True`` on exactly the paper profile, in a process that is not a reporting one, over a reader
  that has the flag.
* :func:`report_held_keep_trying` writes one INFO line, the way the other switches do (value and source, what it does,
  what it does not claim, how to put it back).

WRITER / CYCLE: ``app.build`` calls both once at boot. READER / VISIBLE: the operator, in the boot log. It places no
order and imports no order path (``tests/test_held_keep_trying_reader.py`` reads the names).
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from tbot.config import HELD_READ_KEEP_TRYING_PINNED, held_keep_trying_on
from tbot.data.webull_chain import SNAPSHOT_REQUESTS_PER_60S
from tbot.data.webull_quotes import (
    HELD_AUTH_RETRY_S,
    HELD_RATE_LIMIT_LADDER_S,
    WebullQuotes,
)
from tbot.storage.config_sync import value_sources

log = logging.getLogger(__name__)

__all__ = ["KEY", "apply_held_keep_trying", "report_held_keep_trying"]

KEY = next(iter(HELD_READ_KEEP_TRYING_PINNED))
"""``held_read_keep_trying``, read from its pin so this file does not spell the key a second time."""


def apply_held_keep_trying(config: Mapping[str, Any], quotes: WebullQuotes | None, *,
                           read_only: bool) -> bool:
    """Switch the Webull reader's keep-trying mode to what the configuration says. Returns whether it is ON.

    ON only when :func:`tbot.config.held_keep_trying_on` says so (``held_read_keep_trying`` **is** ``True`` and the
    profile **is** ``paper``: the second lock behind ``HELD_READ_KEEP_TRYING_PINNED``), the process is not a reporting
    one (``--status``, ``--lab``: it must not read a venue the service is limited on) and the reader has
    ``set_held_keep_trying``. In every other case the flag is set OFF (when the reader has the method). Never
    raises: this runs in ``build``."""
    try:
        can = quotes is not None and hasattr(quotes, "set_held_keep_trying")
        on = bool(can and not read_only and held_keep_trying_on(config))
        if can and quotes is not None:
            quotes.set_held_keep_trying(on)
        return on
    except Exception:
        log.exception("could not switch the held read's keep-trying mode; the held read runs as in row 19")
        return False


def _source(config: Mapping[str, Any], built_in: Mapping[str, Any], rows: Mapping[str, Any],
            env: Mapping[str, str] | None) -> str:
    """Where the value came from, and what the profile did to it if it changed it."""
    source = str(value_sources((KEY,), built_in, rows, env=env)[KEY])
    asked = built_in.get(KEY)
    if source.startswith("settings row"):
        asked = rows[KEY]
    elif source == "environment":
        raw = (env or {}).get(f"TBOT_{KEY.upper()}")
        asked = str(raw).strip().lower() in ("1", "true", "yes", "on")
    if KEY in config and asked is not None and config[KEY] != asked:
        return (f"{source}, asked {asked!r}, held to {config[KEY]!r} by the "
                f"{config.get('profile', '?')} profile")
    return source


def report_held_keep_trying(config: Mapping[str, Any], built_in: Mapping[str, Any],
                            rows: Mapping[str, Any], env: Mapping[str, str] | None, *,
                            applied: bool, read_only: bool, quotes_present: bool) -> str:
    """Log, at INFO, one line: whether the held read keeps trying, where the value came from, what it does and what it
    does not claim; or, when OFF, why and that the held read then stops as in row 19. Returns the line (for a test).
    Never raises: this runs in ``build``.

    ``applied`` is what :func:`apply_held_keep_trying` returned; ``read_only`` says this is a reporting process;
    ``quotes_present`` whether the process holds a Webull data reader at all."""
    try:
        source = _source(config, built_in, rows, env)
        values = f"{KEY}={config.get(KEY)!r} [{source}]"
        ladder = ", ".join(f"{w:.0f}" for w in HELD_RATE_LIMIT_LADDER_S[1:])
        if applied:
            line = (
                f"held_read_keep_trying ON (paper only). The held read does not stop for a slow host: a timeout, a "
                f"connection error or a server error holds nothing, so the idle-gap watch tries again at every step "
                f"(held_watch_seconds) while a lot is held and the exchange is in session, and the engine's in-cycle "
                f"read tries once more after a failed request. The shared pause and the held read's own ladder no "
                f"longer hold it. A rate limit (HTTP 429, from any request) holds it "
                f"{HELD_RATE_LIMIT_LADDER_S[0]:.0f} s, counted from the answer, and then {ladder} s when repeated with "
                f"no answer between; a refused credential (HTTP 401 or 403) holds it {HELD_AUTH_RETRY_S:.0f} s and is "
                f"drawn red. The chain scan, the listing, the stock print and the entry read keep every pause (900 s "
                f"after a 429). One request in flight at a time; the in-cycle read counts on the shared option window "
                f"({SNAPSHOT_REQUESTS_PER_60S} a minute), and the idle-gap watch keeps its own ceiling of 12 a minute. "
                f"No order is placed by it. NOT claimed: a read every 5 s through the whole minute (one thread: about "
                f"5 to 6 reads a minute, and one before each exit decision), any edge, or that the vendor allows this "
                f"rate (a 429 is still possible). Values and sources: {values}. Rollback: set held_read_keep_trying "
                f"to false, then restart")
        else:
            if read_only:
                why = "this is a reporting process, which must not read a venue the service is limited on"
            elif config.get("profile") == "prod":
                why = "this is a prod profile, which keeps it off"
            elif config.get("profile") != "paper":
                why = (f"this is not the paper profile (profile {config.get('profile')!r}); it runs on exactly the "
                       f"paper profile")
            elif config.get(KEY) is not True:
                why = "held_read_keep_trying is not true"
            elif not quotes_present:
                why = "there is no Webull data reader in this process, so there is nothing to read with"
            else:
                why = "the Webull reader cannot switch it on"
            line = (f"held_read_keep_trying OFF ({why}). The held read stops for the shared pause, its own ladder and a "
                    f"rate limit (900 s) as in row 19. Values and sources: {values}. To start it, set "
                    f"held_read_keep_trying to true and restart")
        log.info("%s", line)
        return line
    except Exception:
        log.exception("could not report the keep-trying held read; trading is unaffected")
        return ""
