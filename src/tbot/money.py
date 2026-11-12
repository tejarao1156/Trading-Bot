"""The single switch between paper money and real money.

``TBOT_MONEY`` is read here, and here alone, at process import -- before
``load_dotenv()`` merges ``.env`` into the environment, the same way
``app._WEBULL_ARMED_AT_START`` reads ``TBOT_ALLOW_WEBULL`` (``app.py:236``). A
value that arrived through a file rather than the host's own process
environment must never decide which account real orders reach, so
:func:`money_mode` and :func:`load_live_credentials` both read only the
mapping they are given, never ``.env``, and :func:`load_live_credentials`
copies **only** the three named live-credential keys out of the file it
reads -- never anything else the file happens to contain, including a stray
``TBOT_MONEY`` line.

Design: ``docs/audit/DESIGN-real-money-switch.md``, sections 2 and 4.4.

This module selects **values**. It contains no strategy, no risk rule and no
order. Everything here is either a pure function of its arguments or an
explicit, narrow read of one file, and every side effect is disclosed in the
function's own docstring. Nothing here is wired into the running bot: that is
build group RM-H. Until RM-H runs, ``money_mode`` is called nowhere, and
paper's behaviour is unchanged by this file's mere existence.
"""

from __future__ import annotations

import logging
import math
import os
import stat
from collections.abc import Iterable, Mapping, MutableMapping
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol

from tbot.compute.timeto import market_date

log = logging.getLogger(__name__)

__all__ = [
    "DEFAULT_LIVE_VENUE",
    "LIVE_ACCOUNT_ID_ENV",
    "LIVE_APP_KEY_ENV",
    "LIVE_APP_SECRET_ENV",
    "LIVE_CREDENTIALS_FILENAME",
    "LIVE_CREDENTIAL_NAMES",
    "MONEY_KEY",
    "PROD_FIRST_SESSIONS",
    "FirstSessionsRefused",
    "MoneyMode",
    "first_sessions_clamp",
    "load_live_credentials",
    "money_mode",
    "sessions_seen",
]

MONEY_KEY = "TBOT_MONEY"
"""The switch's env name. Read in exactly one place: :func:`money_mode`.

Not a config key: it is not in ``tbot.config.DEFAULTS``, so
``tbot.config.ENV_OVERRIDES`` cannot generate a settable name for it and
``storage.config_table.validate_overlay`` refuses it from a settings row the
same way it refuses any other key outside ``DEFAULTS``. A durable, shared
store must never be able to answer "whose money is this" -- that is exactly
the failure ``enforce_profile`` (``config.py:1415-1473``) already guards for
``TBOT_PROFILE``, and this switch gets the same protection by never being a
config key at all.
"""


class MoneyMode(StrEnum):
    """The two values the switch may resolve to. Frozen: nothing may add a third
    member and no code outside this module compares against the raw strings.
    """

    PAPER = "paper"
    REAL = "real"


def money_mode(host_env: Mapping[str, str] | None = None) -> MoneyMode | None:
    """Which desk this process is: ``MoneyMode.PAPER``, ``MoneyMode.REAL``, or
    ``None`` for "no venue".

    Pure over ``host_env`` (``os.environ`` when omitted). Three rules, and the
    order is the safety property, mirroring ``config.active_profile``:

    1. Absent or empty means :data:`MoneyMode.PAPER`. That is today's plist
       (no ``TBOT_MONEY`` line exists on the live host), so the 07:00 restart
       boots exactly as it does today.
    2. ``"paper"`` or ``"real"`` (case-insensitive, surrounding whitespace
       stripped) mean exactly that.
    3. Anything else is refused: logged at ERROR and returned as ``None``,
       never silently read as paper or as real. "No spelling of 'nothing'
       reaches a venue" (``broker/registry.py:34-37``): a typo in this switch
       must cost a halted desk, never a desk that trades under the wrong
       limits. The registry's row selector (RM-D) treats ``None`` the same
       way ``path_of`` treats an unrecognised path -- as inadmissible, never
       defaulted.

    Never raises.
    """
    source = os.environ if host_env is None else host_env
    try:
        raw = (source.get(MONEY_KEY) or "").strip().lower()
    except Exception as exc:                        # pragma: no cover - guard
        log.error("could not read %s (%s); reading it as %s, which trades "
                  "nothing new", MONEY_KEY, type(exc).__name__, MoneyMode.PAPER)
        return MoneyMode.PAPER
    if not raw:
        return MoneyMode.PAPER
    if raw == MoneyMode.PAPER.value:
        return MoneyMode.PAPER
    if raw == MoneyMode.REAL.value:
        return MoneyMode.REAL
    log.error("%s=%r is neither %r nor %r; no venue arms on a spelling that "
              "is not one of the two the switch knows",
              MONEY_KEY, raw, MoneyMode.PAPER.value, MoneyMode.REAL.value)
    return None


# --------------------------------------------------------- live credentials

LIVE_APP_KEY_ENV = "WEBULL_APP_KEY_LIVE"
LIVE_APP_SECRET_ENV = "WEBULL_APP_SECRET_LIVE"
LIVE_ACCOUNT_ID_ENV = "WEBULL_ACCOUNT_ID_LIVE"

LIVE_CREDENTIAL_NAMES: tuple[str, ...] = (
    LIVE_APP_KEY_ENV, LIVE_APP_SECRET_ENV, LIVE_ACCOUNT_ID_ENV)
"""The only three names :func:`load_live_credentials` will ever copy out of the
credentials file into the process environment. Naming convention parallel to
``broker.webull.PAPER_APP_KEY_ENV`` et al. (``webull.py:956-958``), so RM-E's
``_LIVE`` reader reads the same three names this module writes.
"""

LIVE_CREDENTIALS_FILENAME = "venue-live.env"
"""Lives at ``$TBOT_DATA_DIR/venue-live.env`` -- never the shared ``.env``, and
never read by :func:`tbot.storage.postgres.load_dotenv`. The paper process
never holds this path or these names.
"""


def load_live_credentials(
        host_env: MutableMapping[str, str], *, money: MoneyMode) -> bool:
    """Read the real desk's credentials file and put its three names into
    ``host_env``. Returns whether it did.

    ``money`` is the mode the caller already decided -- once, at process
    start, the same single read :func:`money_mode` itself performs -- and is
    never re-derived here by calling ``money_mode(host_env)`` again. Section
    2.2 of the design requires exactly one call to ``money_mode`` in the
    running process (at module level in ``app.py``); a second call here,
    against whatever ``host_env`` happens to hold at the moment this function
    runs (potentially after ``load_dotenv`` has merged ``.env`` into it), is
    the regression ``test_the_credentials_loader_read_the_switch_again``
    guards: it would let a file the operator can edit re-decide the switch a
    second time, after the one place that switch is supposed to be read.

    A no-op, returning ``False``, unless ``money`` is :data:`MoneyMode.REAL`
    -- so calling this unconditionally at every boot is safe, and the paper
    desk's environment is never touched by it. When money is real, every one
    of these must hold or nothing is loaded and the real desk arms no venue
    (B1, ``DESIGN-real-money-switch.md`` section 2.6):

    * ``TBOT_DATA_DIR`` is set in ``host_env``;
    * ``$TBOT_DATA_DIR/venue-live.env`` exists and is a regular file;
    * it is **not** group- or world-readable or -writable (mode & 0o077 == 0)
      -- ``test_the_live_credentials_file_was_world_readable`` is the
      regression this guards: a credentials file anyone else on the machine
      can read is not a credentials file, whatever its content says;
    * it is owned by this process's user;
    * it contains all three of :data:`LIVE_CREDENTIAL_NAMES`, each non-empty.

    Only those three names are ever read out of the file and copied into
    ``host_env`` -- **not** whatever else the file contains, which is what
    keeps a stray ``TBOT_MONEY=`` line inside ``venue-live.env`` from ever
    reaching :func:`money_mode` a second time
    (``test_the_money_switch_was_read_from_a_file``). An existing value under
    one of the three names is overwritten, with a WARNING, because this file
    is the one source of truth for them and a stale ambient value must not
    silently win.

    Never prints or logs a credential's value, only its name and the file's
    path. Never raises: every failure is caught, logged at ERROR, and read as
    "load nothing", which is the safe direction -- RM-D/RM-E then find no
    credentials and arm no venue.
    """
    try:
        if money is not MoneyMode.REAL:
            return False

        data_dir = (host_env.get("TBOT_DATA_DIR") or "").strip()
        if not data_dir:
            log.error("TBOT_MONEY=real but TBOT_DATA_DIR is not set; the real "
                      "desk has no path to its credentials file and arms no "
                      "venue -- there is no ~/.trading-bot or cwd fallback")
            return False

        path = Path(data_dir).expanduser() / LIVE_CREDENTIALS_FILENAME
        try:
            st = path.stat()
        except OSError as exc:
            log.error("could not stat %s (%s); the real desk arms no venue",
                      path, type(exc).__name__)
            return False

        if not stat.S_ISREG(st.st_mode):
            log.error("%s is not a regular file; the real desk arms no venue",
                      path)
            return False
        if st.st_mode & 0o077:
            log.error("%s is group- or world-readable or -writable; refusing "
                      "to load live credentials from a file anyone else on "
                      "this machine could read, and the real desk arms no "
                      "venue", path)
            return False
        if st.st_uid != os.getuid():
            log.error("%s is not owned by this process's user; refusing to "
                      "load live credentials from a file this process does "
                      "not own, and the real desk arms no venue", path)
            return False

        try:
            raw = path.read_text()
        except OSError as exc:
            log.error("could not read %s (%s); the real desk arms no venue",
                      path, type(exc).__name__)
            return False

        found: dict[str, str] = {}
        for line in raw.splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            if key in LIVE_CREDENTIAL_NAMES:
                found[key] = value.strip().strip('"').strip("'")

        missing = [name for name in LIVE_CREDENTIAL_NAMES if not found.get(name)]
        if missing:
            log.error("%s is missing %s; the real desk arms no venue",
                      path, ", ".join(missing))
            return False

        for name in LIVE_CREDENTIAL_NAMES:
            if host_env.get(name):
                log.warning("%s was already set before %s was read; the "
                           "file's value replaces it", name, path)
            host_env[name] = found[name]
        return True
    except Exception as exc:                        # pragma: no cover - guard
        log.error("could not load live credentials (%s); the real desk arms "
                  "no venue", type(exc).__name__)
        return False


# ------------------------------------------------------- first-sessions ceiling

class _VenueFill(Protocol):
    """The two fields :func:`sessions_seen` reads. A structural type, not
    ``broker.base.Fill`` itself, so this module -- imported at process start,
    before ``load_dotenv`` -- never has to import the broker package."""

    filled_at: Any
    venue: str


DEFAULT_LIVE_VENUE = "webull-live"
"""The fill-venue label RM-E's live adapter stamps (``DESIGN`` section 2.3,
"Fill venue label"). Provenance never blends: only fills stamped exactly this
label count toward the real desk's own sessions.
"""

PROD_FIRST_SESSIONS = 5
"""While the real desk's own ledger holds fewer than this many distinct
Eastern market dates with a live fill -- or the count is unknown --
:func:`first_sessions_clamp` applies its ceilings. Operator decision D5."""


@dataclass(frozen=True, slots=True)
class FirstSessionsRefused:
    """What :func:`first_sessions_clamp` returns, **instead of** ``cfg``, when it
    cannot prove every first-sessions ceiling landed.

    Not a ``dict`` and not falsy-by-accident: a caller that treats the return
    value as the configuration fails at its first ``.get``, so a refusal can
    never pass for a clamp that succeeded. B12 (design section 2.6) is the
    caller that acts on it: entries halted, exits run. The ``cfg`` passed in
    has also been halted in place wherever that was possible -- see
    :data:`_HALT_CEILINGS` -- so a caller that ignores the return value
    entirely still runs with no entry the consumers would admit.
    """

    reason: str


def sessions_seen(fills: Iterable[_VenueFill], *,
                   venue: str = DEFAULT_LIVE_VENUE) -> int:
    """How many distinct Eastern market dates hold a fill at ``venue``.

    Pure. Counts *sessions*, not fills or lots: several fills on one Eastern
    date count once, because the first-sessions ceiling exists to bound the
    number of days the desk has been live, not the number of trades on them.

    Every ``fill.filled_at`` must be timezone-aware -- ``market_date`` raises
    on a naive timestamp, deliberately: CLAUDE.md section 1, "a naive datetime
    is an error, not a default-to-UTC". This function does not catch that
    error and turn it into a silent zero, because a naive fill timestamp in
    the real ledger is itself the defect to surface. The caller (RM-H, at the
    single call site after ``apply_overlay``) is the one wrapping the strict
    ledger read, and "a failure of that read means tight" is enforced there,
    not by this function swallowing it.
    """
    return len({
        market_date(fill.filled_at)
        for fill in fills
        if fill.venue == venue
    })


def _is_number(value: Any) -> bool:
    """A real, finite number -- never a bool, never NaN or an infinity.

    An ``int`` is finite by construction and is never handed to
    ``math.isfinite``, which raises ``OverflowError`` on one too large for a
    float (a 401-digit count). Comparing such an int against a float ceiling
    is exact in Python and does not raise.
    """
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return True
    return isinstance(value, float) and math.isfinite(value)


def _first_sessions_daily_budget(capital: Any, fraction: Any) -> float | None:
    """``capital * max_position_fraction`` -- $250 at the recommended $1,000
    float and 0.25 fraction (D5) -- or ``None`` when that cannot be known.

    ``None``, never 0.0: R16 asks ``if budget:`` (``risk/rules.py``
    ``r16_operator_limits``), so a 0.0 budget is *no* budget, the loosest there
    is. ``test_an_unknown_capital_set_a_no_limit_first_sessions_budget`` is the
    regression: a missing, malformed, non-positive or non-finite capital or
    fraction, or a product that is not a finite positive number (two negatives
    multiply to a positive; ``float(10**400)`` raises ``OverflowError``), is an
    unknown ceiling, and the caller refuses on it. Never raises.
    """
    if not (_is_number(capital) and _is_number(fraction)):
        return None
    try:
        capital_f = float(capital)
        fraction_f = float(fraction)
        budget = capital_f * fraction_f
    except (ArithmeticError, TypeError, ValueError):
        return None
    if not (capital_f > 0 and fraction_f > 0):
        return None
    if not math.isfinite(budget) or budget <= 0:
        return None
    return budget


_ZERO_IS_NO_LIMIT = frozenset({"max_trades_per_day", "daily_trading_budget"})
"""Clamped keys whose consumer reads exactly zero as *no limit*.

Per key, from the consumer, never "every zero is loose". R16 asks ``if
budget:`` and ``if max_trades and ...`` (``risk/rules.py``,
``r16_operator_limits``), so 0 -- and only 0 -- switches either check off.
A *negative* is truthy there, and every spend or count exceeds it, so it
refuses everything: tighter than any ceiling, and kept as written, the same
reading ``config._CEILINGS`` gives it. Not in this set:
``max_concurrent_positions``, where R15's ``open >= max_open`` makes 0 refuse
every entry (``test_a_zero_concurrent_cap_was_loosened``), and
``opening_drive_max_fires_per_day``, which ``shadow_learning/compute/opening_drive.py`` reads
as ``max(1, limit)`` so that 0 is already the ceiling of 1.
"""

_HALT_CEILINGS: dict[str, float] = {
    "max_concurrent_positions": 0,
    "max_trades_per_day": 2,
    "daily_trading_budget": -1.0,
    "opening_drive_max_fires_per_day": 1,
}
"""The ceilings a refusal applies: no entry any consumer would admit.

``max_concurrent_positions`` 0 refuses every entry in R15 (``open >=
max_open``), whatever it costs or pays -- the one reading that halts credits
as well as debits. A -1.0 budget refuses every debit in R16 (``config.py``'s
``_CEILINGS`` uses -1 the same way, as the finite stand-in for "refuses
everything"). The other two stay at their D5 values, already at or below
every first-sessions ceiling. Exits never pass through R15 or R16, so this
halts entries and leaves exits running -- B12's action (design section 2.6).
"""


def _loose(key: str, asked: Any, ceiling: float) -> bool:
    """Whether ``asked`` admits more than ``ceiling`` does, as the key's own
    consumer reads it. Unknown is not room: a missing, non-numeric or
    non-finite value is loose. Never raises."""
    if not _is_number(asked):
        return True
    if key in _ZERO_IS_NO_LIMIT and asked == 0:
        return True
    return asked > ceiling


def _tighten(cfg: dict[str, Any], ceilings: Mapping[str, float]) -> None:
    """Lower every key in ``cfg`` that is looser than its ceiling, in one
    ``dict.update``. Reads through ``cfg.get``; may raise, and the caller's
    guard turns that into a refusal.

    One ``dict.update`` -- never a per-key ``cfg[key] = ceiling`` -- so that a
    ``cfg`` whose own ``__setitem__`` is overridden can never abort part way
    and leave a later key loose: ``dict.update`` on a ``dict`` writes straight
    into the table without calling an overridden ``__setitem__``
    (``test_a_failing_clamp_left_the_first_sessions_loose``). On a mapping
    that is not a ``dict`` it raises ``TypeError``, and the clamp refuses.
    """
    to_tighten = {key: ceiling for key, ceiling in ceilings.items()
                  if _loose(key, cfg.get(key), ceiling)}
    if to_tighten:
        dict.update(cfg, to_tighten)


def _refuse(reason: str) -> FirstSessionsRefused:
    log.error("REFUSED the first-sessions ceiling: %s. The real desk's entries "
              "are halted (B12); exits run", reason)
    return FirstSessionsRefused(reason)


def first_sessions_clamp(
        cfg: dict[str, Any], *, money: MoneyMode, sessions_seen: int | None,
) -> dict[str, Any] | FirstSessionsRefused:
    """Tighten, never loosen, the real desk's first five sessions. Mutates
    ``cfg`` in place, the same convention as ``config.enforce_profile``, and
    returns it -- or returns :class:`FirstSessionsRefused` when it cannot
    prove the ceilings landed.

    A no-op when ``money`` is :data:`MoneyMode.PAPER` -- paper's ceilings are
    never touched by this function, whatever ``sessions_seen`` says, and it
    returns ``cfg`` exactly as it came in.

    When ``money`` is :data:`MoneyMode.REAL`: while ``sessions_seen`` is
    ``None`` or below :data:`PROD_FIRST_SESSIONS`, four keys are clamped down
    to at most:

    * ``max_concurrent_positions``: 1
    * ``max_trades_per_day``: 2
    * ``daily_trading_budget``: ``capital * max_position_fraction``
    * ``opening_drive_max_fires_per_day``: 1

    Exactly like ``enforce_profile``, a value already at or below its ceiling
    is left exactly as it was -- this only ever lowers
    (``test_the_first_sessions_clamp_loosened_a_value``). "At or below" is
    read the way each key's own consumer reads it (:data:`_ZERO_IS_NO_LIMIT`):
    0 on ``max_trades_per_day`` or ``daily_trading_budget`` is R16's *no
    limit* and is clamped to the ceiling
    (``test_a_zero_trade_cap_meant_no_limit_in_the_first_sessions``,
    ``test_a_zero_daily_budget_meant_no_limit_in_the_first_sessions``), while
    0 concurrent positions refuses every entry in R15 and is kept
    (``test_a_zero_concurrent_cap_was_loosened``). A missing, non-numeric or
    non-finite value is looser than any ceiling -- unknown is not room -- and
    so is an unknown session count
    (``test_an_unknown_session_count_relaxed_the_clamp``).

    **Fail-tight, on every path.** Afterwards either every clamped key is at or
    below its ceiling and ``cfg`` is returned, or the function has refused:

    * the budget ceiling cannot be known (``capital`` or
      ``max_position_fraction`` missing, malformed, non-positive, non-finite
      or overflowing) -- never read as 0.0, which R16 treats as no budget;
    * anything raised, while *computing* the ceilings (a ``get`` that raises)
      or while *writing* them (a ``cfg`` that is not a ``dict``).

    A refusal returns :class:`FirstSessionsRefused`, which the caller (B12)
    cannot mistake for the configuration, and halts ``cfg`` in place with
    :data:`_HALT_CEILINGS` wherever it can be written: through the
    never-loosen rule when ``cfg`` can still be read, and by a blind
    ``dict.update`` when it cannot. The blind write may replace a value that
    was tighter still on ``max_trades_per_day`` or ``daily_trading_budget``;
    it lands atomically with ``max_concurrent_positions = 0``, so R15 already
    refuses every entry those two keys could have limited. "Leave the
    configuration in hand" is never an outcome
    (``test_a_failing_ceiling_computation_left_the_first_sessions_loose``,
    ``test_a_failing_clamp_left_the_first_sessions_loose``,
    ``test_first_sessions_clamp_never_raises_when_cfg_is_hostile``).

    Once seasoned (``sessions_seen >= PROD_FIRST_SESSIONS``), this is a no-op:
    the ceiling relaxes only at the next restart that reads a higher count,
    which is what the daily 07:00 kickstart is for.

    Never raises.
    """
    try:
        if money is not MoneyMode.REAL:
            return cfg
        seasoned = (isinstance(sessions_seen, int)
                    and sessions_seen >= PROD_FIRST_SESSIONS)
        if seasoned:
            return cfg
        budget = _first_sessions_daily_budget(
            cfg.get("capital"), cfg.get("max_position_fraction"))
        if budget is None:
            _tighten(cfg, _HALT_CEILINGS)
            return _refuse("the daily-budget ceiling (capital x "
                           "max_position_fraction) cannot be known from this "
                           "configuration")
        _tighten(cfg, {
            "max_concurrent_positions": 1,
            "max_trades_per_day": 2,
            "daily_trading_budget": budget,
            "opening_drive_max_fires_per_day": 1,
        })
        return cfg
    except Exception as exc:                        # guard: see docstring
        try:
            dict.update(cfg, _HALT_CEILINGS)
            where = "entries halted in the configuration itself"
        except Exception:
            where = "and the configuration could not be written at all"
        return _refuse(f"could not apply it ({type(exc).__name__}); {where}")
