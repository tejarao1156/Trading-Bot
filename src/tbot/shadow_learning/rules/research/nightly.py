"""The nightly runner of the rule loop (LEARNING-LOOP T3.1 and T3.4; registers R3a-F5, R3a-F18,
R3b-S3, R3b-S12 as they touch this module).

``python scripts/rule_loop.py nightly`` replays every active registered rule and control on each
final session that has not been replayed, in date order (the exchange calendar, never a list),
carrying open lots from night to night; writes the results, the lots, the exit value record and
the stage verdicts to ``rule_loop.sqlite3``; and writes the report file. It trades nothing.

**Where it may run.** It starts only from 16:20 to 05:30 Eastern, never from 05:45 to 06:15 (the
book files are compacted at the 06:00 restart), and stops BETWEEN steps when 09:00 Eastern passes,
when the 05:45 window is reached, when its 45-minute budget is spent, or when free swap falls under
1 GB (plan P23). A refused start writes nothing.

**When a session is final.** A session D is replayed only when BOTH hold: (1) the clock is at or
past 06:15 Eastern of the next TRADING day after D (the exchange calendar, so a Friday waits for
Monday), and (2) the bot has restarted since D's cutoff (the close plus five minutes), which the
runner reads from the modified time of the bot's lock file, rewritten at every start (in the folder
of the bot's resolved ``sqlite_path``, as the bot locks it: :func:`bot_lock_path`). The
bot's recorder COMPACTS a session's last snapshots into one book file only at its next restart
(file times of the merged ``book-*`` files: on this host the next weekday morning, so every Friday's
tail was merged the following Monday). **Corrected 21 Nov 2026 (W3-REVIEW, measured):** the snapshots
themselves are NOT written late. Each is written as its own part file at its own cycle, 9 to 66 s after
its stamp, and every reader reads part files (``recorded_at`` of the 15:44 to 15:58 snapshots of 20 Nov).
This rule keeps waiting for the restart because a compaction that runs while a reader lists the folder
can hide snapshots, not because the tail is unwritten. A freeze during it can miss rows and skip the day. A
missing or unreadable lock means nothing can be called final: the run says it is WAITING and writes
no row. A session that is not final is tried again the next night. This replaces the earlier plan
text ("after midnight use ``research_daily.input_dates``"), which named a session the recorder had
not finished.

**The switch.** ``rule_loop_enabled`` is read from the configuration resolved the way the bot
resolves it (defaults, the ``TBOT_*`` values, the cached settings rows, the profile clamp). A
missing key means OFF, and the output says so: a switch that is not there is never read as on. A
settings cache that is missing or unreadable also means OFF (the operator's rollback row lives
there, and a rollback row must always win): the run says "the nightly stays off until it can read
the operator's settings", writes nothing and exits 0. An explicit ``TBOT_RULE_LOOP_ENABLED`` in the
environment still works either way. Three more cases read OFF, each with a stated reason: credentials
for a real-money venue in the environment (the bot would run as prod, and prod runs the loop OFF;
only the names are looked at), a settings row for the switch that the bot's own checks refuse (a
text ``"false"``: the bot then runs its default, but a rollback row must always win), and an
environment value the bot cannot parse (the run says so and exits 0 instead of raising).

**What it reads and writes.** It reads the recorded book and bars (read only), the rule registry,
and the live ledger ONLY through a backup copy (``research_daily.snapshot_ledger``) kept under its
own folder. It writes only ``<out_dir>/rule_loop.sqlite3`` (and the sqlite journal beside it),
``<out_dir>/rule_loop/`` and ``<out_dir>/rules/`` (the registry's ``retired`` lines). It opens no
socket, calls no model, places no order and writes no setting. A re-run of a session on the same
frozen input writes the same rows: the instants in the rows come from the session (its frozen-input
cutoff) and from the registry log's registration stamps, which were fixed when a rule was
registered; none is read from the clock at run time except the ``run`` row's start and finish
stamps, the only wall-clock values, which a re-run comparison leaves out. Each session is one
transaction.

**Judged and degraded sessions** (T3.1, R2c-B4, R3b-S12). A degraded session adds nothing to a
rule's clock and drops no P&L: the change across it is carried into the next judged session's net,
a lot that closes in it is counted in that session, a lot OPENED in it is "not counted" with all its
P&L. An out-of-band lot that cannot be priced is closed at the intrinsic value (zero when out of
the money), labelled ``modelled``; the report shows the share of net that came from carried,
modelled and stale prices. The carry rule was decided on 17 Nov 2026 (D5, decision P28): keep as
built, read from the operator's "yes to all" at 22:51 ET, which is a reading and not his words about
the rule. CLAUDE.md section 5 holds the dated entry and says what is not claimed.

**The monthly learner step** (T3.3, ``learner.py``). Once a night, before the replay, the analyser
looks at the closed lots already in the loop database. Below its floors it writes the word
``insufficient`` to its own state file (``<out_dir>/rule_loop/learner_state.json``) and nothing else;
once they are met it acts at most once a calendar month, and a finding is a new version of one rule
(origin ``learner``, registered as observed, no ``paper_setting``; held while its parent is in the
forward test). It never fails the night. The
nightly report also carries the tier drift check (T3.8, ``drift.py``): it reads the own book and the
local bought-data cache, read only, and buys nothing.

**Unreplayed sessions with no recording** (the bot was down, no judging-tier snapshot, no bars)
are stored as skipped sessions with the reason; the next replay says the gap is known. A file that
exists and cannot be read fails the run: the run is recorded failed and the nightly stops.
"""
from __future__ import annotations

import contextlib
import datetime as dt
import fcntl
import itertools
import json
import math
import re
import sqlite3
import statistics
import subprocess
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tbot.config import (
    PROD,
    RULE_LOOP_PINNED,
    ConfigError,
    env_set_keys,
    load_config,
    real_money_venues,
)
from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.ops.instance_lock import lock_dir_for, lock_path_for
from tbot.research import research_daily
from tbot.shadow_learning.rules import frozen as fz
from tbot.shadow_learning.rules import interpret, stats, store
from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import vocabulary as vocab
from tbot.shadow_learning.rules.research import (
    drift,
    exit_record,
    gates,
    inputs,
    learner,
    loop_db,
    macd_cross_record,
    replay,
    report,
    runner,
    stage_engine,
)

__all__ = [
    "DEADLINE", "START_FROM", "START_UNTIL", "NightlyConfig", "NightlyResult", "SwitchReading",
    "active_at", "bot_lock_path", "bot_restart_time", "coverage_minutes", "free_swap_mb",
    "latest_completed_session", "read_switch", "refuse_start", "run_nightly", "session_minutes",
    "stop_reason",
]

START_FROM = dt.time(16, 20)
START_UNTIL = dt.time(5, 30)
DEADLINE = dt.time(9, 0)
SWAP_FLOOR_MB = 1024.0
BUDGET_MINUTES = 45.0
REPLAY_DIR = "nightly_state"
LEDGER_COPY = "ledger_copy.sqlite3"
LOCK_NAME = "nightly.lock"
EXIT_DONE, EXIT_REFUSED, EXIT_FAILED = 0, 1, 2


# ------------------------------------------------------------------------------ the config
@dataclass
class NightlyConfig:
    """Everything one nightly run needs, with the paths injectable (tests use ``tmp_path``)."""

    out_dir: Path
    """Where the three written locations live: ``rule_loop.sqlite3``, ``rule_loop/``, ``rules/``."""
    data_dir: Path
    """The bot's data folder: its ``bars/`` is read only."""
    book_root: Path
    rules_root: Path
    trials_json: Path
    config_cache: Path
    env: Mapping[str, str] = field(default_factory=dict)
    ledger_path: Path | None = None
    bot_lock: Path | None = None
    """The bot's lock file: its modified time is the bot's last start, which a session's finality
    needs. ``None`` finds it the way the bot does (:func:`bot_lock_path`)."""
    sqlite_path: Path | None = None
    """The bot's resolved ``sqlite_path``, when the caller knows it. ``None``: ``TBOT_SQLITE_PATH``
    from ``env``, else ``<data_dir>/tbot.sqlite3``, as the bot resolves it."""
    float_dollars: float = 5000.0
    swap_floor_mb: float = SWAP_FLOOR_MB
    budget_minutes: float = BUDGET_MINUTES
    max_sessions: int | None = None
    rerun_session: dt.date | None = None
    s6_resamples: int = stats.S6_RESAMPLES
    list_c: gates.ListCProvider = field(default=lambda rule_id, version: None)
    switch_values: Mapping[str, Any] | None = None
    """The resolved configuration, when the caller has it (tests); otherwise it is resolved from
    ``env`` and ``config_cache``."""
    dead_families_path: Path | None = None
    """The research ledger's dead-family list, for the monthly learner step (T3.3). ``None`` or a
    file that is not there: the learner finds nothing and says the list is not loaded."""
    bought_cache: Path | None = None
    """The local bought-data cache the tier drift check (T3.8) reads, read only. It is scanned only
    when a bought-tier replay of the controls exists (none does yet: see ``_tier_drift``). ``None``:
    no cache was named, and the drift check says so."""


@dataclass
class NightlyResult:
    """What the run did: the lines to print and the exit code."""

    lines: list[str] = field(default_factory=list)
    exit_code: int = EXIT_DONE
    sessions: list[dt.date] = field(default_factory=list)
    report_path: Path | None = None

    def say(self, line: str) -> None:
        self.lines.append(line)


# ----------------------------------------------------------------------------- the guards
def refuse_start(now: dt.datetime) -> str | None:
    """Why the nightly may not START at ``now``, or ``None``. 16:20-05:30 Eastern only, and never
    05:45-06:15 (the book files are compacted at the 06:00 restart)."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    forbidden = inputs.refuse_in_forbidden_hours(now)
    if forbidden is not None:
        return forbidden
    local = now.astimezone(ET).time()
    if local >= START_FROM or local < START_UNTIL:
        return None
    return (f"the nightly starts from {START_FROM:%H:%M} to {START_UNTIL:%H:%M} Eastern; it is "
            f"{local:%H:%M}")


def deadline_for(start: dt.datetime) -> dt.datetime:
    """09:00 Eastern after ``start``: the same day for a run started after midnight, the next
    day for one started in the evening."""
    local = start.astimezone(ET)
    day = local.date() + dt.timedelta(days=1) if local.time() >= START_FROM else local.date()
    return dt.datetime.combine(day, DEADLINE, tzinfo=ET)


def stop_reason(now: dt.datetime, *, started: dt.datetime, budget_minutes: float,
                swap_mb: float | None, swap_floor_mb: float) -> str | None:
    """Why the run must stop before its next step, or ``None``."""
    if now >= deadline_for(started):
        return f"{DEADLINE:%H:%M} Eastern has passed"
    forbidden = inputs.refuse_in_forbidden_hours(now)
    if forbidden is not None:
        return forbidden
    if (now - started).total_seconds() / 60.0 >= budget_minutes:
        return f"the {budget_minutes:g}-minute budget is spent"
    if swap_mb is None:
        return "free swap could not be read (an unknown is not a pass)"
    if swap_mb < swap_floor_mb:
        return (f"free swap is {swap_mb:.0f} MB, under the {swap_floor_mb:.0f} MB floor "
                "(P23: the live bot comes first)")
    return None


_SWAP_FREE = re.compile(r"free\s*=\s*([0-9.]+)\s*([KMGT])", re.IGNORECASE)
_UNIT_MB = {"K": 1 / 1024, "M": 1.0, "G": 1024.0, "T": 1024.0 * 1024.0}


def free_swap_mb() -> float | None:
    """Free swap in MB from ``sysctl vm.swapusage``, or ``None`` when it cannot be read."""
    try:
        done = subprocess.run(["sysctl", "-n", "vm.swapusage"], capture_output=True, text=True,
                              timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    match = _SWAP_FREE.search(done.stdout or "")
    if done.returncode != 0 or match is None:
        return None
    return float(match.group(1)) * _UNIT_MB[match.group(2).upper()]


@dataclass(frozen=True)
class SwitchReading:
    """The nightly's switch and how it was read."""

    on: bool
    detail: str


def read_switch(values: Mapping[str, Any]) -> SwitchReading:
    """``rule_loop_enabled`` from the resolved configuration. A missing key is OFF, and says so."""
    if "rule_loop_enabled" not in values:
        return SwitchReading(False, "rule_loop_enabled is not in the configuration: the nightly "
                                    "is OFF (a switch that is missing is never read as on)")
    value = values.get("rule_loop_enabled")
    if value is True:
        return SwitchReading(True, "rule_loop_enabled is true")
    return SwitchReading(False, f"rule_loop_enabled is {value!r}: the nightly is OFF")


SWITCH_KEY = "rule_loop_enabled"


def _names_key(complaint: str, key: str) -> bool:
    """Whether a ``validate_overlay`` complaint is about ``key``: every complaint opens with the
    key (or, for a refused ordering, the comma-separated keys) and a colon."""
    return key in complaint.partition(":")[0].split(", ")


def _resolved_values(cfg: NightlyConfig) -> tuple[Mapping[str, Any], list[str]]:
    """The configuration as the bot resolves it, without Postgres (the cached rows stand in).

    **A rollback row must always win.** ``rule_loop_enabled`` is ON by default on a paper profile,
    and the operator turns it off with a settings row, which only the settings cache carries. With
    no readable cache (missing, unreadable, an empty file or not an object) that row cannot be
    seen, so the switch is forced OFF and the note says why; reading it as the default would run
    the nightly over a rollback. (A readable cache of ``{}`` is a cache with no switch row: the
    bot never writes one, but it holds no rollback, so the default applies.) A row for the switch
    that the bot's own checks REFUSE (the text ``"false"``, which ``validate_overlay`` will not
    take for a boolean) leaves the bot on its default, ON; the nightly cannot tell what the row
    meant, so it forces OFF and says which row was refused and why, whatever the environment says.
    The environment line ``TBOT_RULE_LOOP_ENABLED`` is the operator's own word on the command line
    and still works in both directions for a row the bot can read, or no cache: an explicit true
    may turn the nightly on with no cache, an explicit false turns it off. An empty value is no
    instruction (``config.env_set_keys``).

    **The profile pin applies to what the environment says, and to what it holds.** Credentials
    for a real-money venue make the bot run as prod, and prod runs the loop OFF
    (``config.RULE_LOOP_PINNED``). ``frozen.tbot_environment`` keeps only ``TBOT_*`` names, so
    the resolver never sees such a credential; the venues are read here from the whole
    environment (``config.real_money_venues``: the names only, never a value) and the pin is
    applied after the resolution, over everything else.

    Raises ``config.ConfigError`` for an environment value the bot cannot parse and
    ``frozen.FrozenConfigError`` for one that is not text; :func:`run_nightly` reads both as OFF."""
    if cfg.switch_values is not None:
        return cfg.switch_values, []
    notes: list[str] = []
    rows: Mapping[str, Any] = {}
    unread: str | None = None
    environment = fz.tbot_environment(cfg.env)
    try:
        rows, _digest = fz.read_settings_cache(cfg.config_cache)
    except fz.FrozenConfigError as exc:
        unread = str(exc)
    resolved = fz.resolve_config(environment, rows)
    merged: Mapping[str, Any] = resolved.merged
    if unread is not None:
        base = f"settings cache not read ({unread}): the configuration is the defaults and the " \
               "environment only"
        if "rule_loop_enabled" in env_set_keys(environment):
            notes.append(f"{base}; the switch is TBOT_RULE_LOOP_ENABLED from the environment, the "
                         "operator's own word")
        else:
            merged = {**merged, "rule_loop_enabled": False}
            notes.append(f"{base}; the nightly stays off until it can read the operator's "
                         "settings")
    for complaint in resolved.rows_refused:
        if _names_key(complaint, SWITCH_KEY):
            merged = {**merged, SWITCH_KEY: False}
            notes.append(f"a settings row for {SWITCH_KEY} was refused ({complaint}): the bot "
                         "runs its default, but a rollback row must always win, so the nightly "
                         "stays off until the row is fixed")
    venues = real_money_venues(cfg.env)
    if venues:
        merged = {**merged, "profile": PROD, **RULE_LOOP_PINNED}
        notes.append(f"credentials for {', '.join(venues)} are present in the environment (only "
                     "the names were looked at): the bot would run as prod, and prod runs the "
                     "loop OFF, so the nightly is OFF")
    return merged, notes


# --------------------------------------------------------------------------- the calendar
FINAL_AFTER = inputs.FORBIDDEN_TO
"""A session is final from this Eastern time of the next trading day (the end of the bot's 06:00
restart window), and only after the bot has restarted since the session's cutoff."""


def _next_trading_day(day: dt.date) -> dt.date:
    cursor = day
    for _ in range(14):
        cursor += dt.timedelta(days=1)
        if is_trading_day(cursor):
            return cursor
    raise ValueError(f"no trading day in the 14 days after {day}")


def bot_lock_path(cfg: NightlyConfig) -> Path:
    """The bot's lock file for ``cfg``, found the way the bot finds it.

    An explicit ``bot_lock`` wins. Otherwise it is the folder of the bot's resolved ``sqlite_path``
    (``instance_lock.lock_dir_for``, the function the bot locks with), NOT ``data_dir``: the bot
    can be started with ``TBOT_SQLITE_PATH`` set on its own, and then it locks that file's folder
    and rewrites the lock there. The path is ``cfg.sqlite_path``, else ``TBOT_SQLITE_PATH`` from
    ``cfg.env`` (empty is not set), else ``<data_dir>/tbot.sqlite3``, which is the bot's own
    default."""
    if cfg.bot_lock is not None:
        return Path(cfg.bot_lock)
    sqlite = (cfg.sqlite_path or (cfg.env.get("TBOT_SQLITE_PATH") or None)
              or Path(cfg.data_dir) / "tbot.sqlite3")
    return lock_path_for(lock_dir_for({"sqlite_path": str(sqlite)}))


def bot_restart_time(lock_path: Path | str | None) -> dt.datetime | None:
    """When the bot last started: the modified time of its lock file, which it rewrites at every
    start, as an aware Eastern instant. ``None`` when there is no file or it cannot be read: the
    caller must not guess a restart."""
    if lock_path is None:
        return None
    try:
        stamp = Path(lock_path).stat().st_mtime
    except OSError:
        return None
    return dt.datetime.fromtimestamp(stamp, ET)


def latest_completed_session(now: dt.datetime, *, last_restart: dt.datetime | None
                             ) -> dt.date | None:
    """The newest trading session that is FINAL at ``now``, or ``None``.

    Final means both: ``now`` is at or past 06:15 Eastern of the next trading day after the session,
    and ``last_restart`` (the bot's last start, :func:`bot_restart_time`) is at or after the
    session's cutoff (its close plus five minutes). The recorder compacts a session's snapshots into
    one book file at the bot's next restart (each snapshot is on disk at its own cycle). No restart time
    is "not final" for every session. A restart LATER than ``now`` is no restart (clock skew, or a
    lock file restored from a backup): it is unknown, not "newer than every cutoff"."""
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    if last_restart is None or last_restart > now:
        return None
    day = now.astimezone(ET).date()
    for _ in range(21):
        when = session_for(day)
        if when is not None:
            ready = dt.datetime.combine(_next_trading_day(day), FINAL_AFTER, tzinfo=ET)
            cutoff = when.close + inputs.CUTOFF_AFTER_CLOSE
            if now >= ready and last_restart >= cutoff:
                return day
        day -= dt.timedelta(days=1)
    return None


def session_minutes(day: dt.date) -> int:
    """The length of the session in minutes (390, or 210 on a 13:00 close)."""
    when = session_for(day)
    if when is None:
        raise ValueError(f"{day} is not a trading session")
    return round((when.close - when.open).total_seconds() / 60.0)


def coverage_minutes(day: dt.date, share: float) -> int:
    """Covered minutes: the share of the session's OWN length."""
    return round(share * session_minutes(day))


def _trading_days(start: dt.date, end: dt.date) -> list[dt.date]:
    out, day = [], start
    while day <= end:
        if is_trading_day(day):
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def _days_back(end: dt.date, count: int) -> list[dt.date]:
    """The ``count`` trading days up to and including ``end``, oldest first."""
    out, day = [], end
    while len(out) < count and day > dt.date(2018, 1, 1):
        if is_trading_day(day):
            out.append(day)
        day -= dt.timedelta(days=1)
    return list(reversed(out))


# -------------------------------------------------------------------------- the registry
@dataclass(frozen=True)
class Registered:
    """A registered rule version and when it was registered (the log's own stamp)."""

    rule: sc.Rule
    registered_at: dt.datetime

    @property
    def key_prefix(self) -> str:
        return f"{self.rule.rule_id}.v{self.rule.version}.{(self.rule.rule_hash or '')[:12]}"

    @property
    def is_control(self) -> bool:
        return self.rule.status_wanted == "control"


def load_registry(rules_root: Path) -> list[Registered]:
    """Every registered rule version with its registration instant. Raises
    ``store.RegistryDamaged`` for a registry that fails its own checks."""
    events = store.read_log(rules_root)
    at = {(e["rule_id"], e["version"], e["hash"]): dt.datetime.fromisoformat(e["at"])
          for e in events if e["event"] == "registered"}
    out: list[Registered] = []
    for item in store.registered_rules(rules_root):
        rule = item.rule
        stamp = at.get((rule.rule_id, rule.version, rule.rule_hash))
        if stamp is not None:
            out.append(Registered(rule, stamp))
    return sorted(out, key=lambda r: (r.registered_at, r.rule.rule_id, r.rule.version))


def active_at(registry: Sequence[Registered], opens: dt.datetime, retired: set[str]
              ) -> list[Registered]:
    """The latest version of each rule registered before ``opens`` and not retired before it. A
    version registered after the open is not in this session, and a rule retired by a later
    night's check is still in the sessions before it: a re-run of a session sees the rules the
    first run saw."""
    latest: dict[str, Registered] = {}
    for item in registry:
        if item.registered_at >= opens or item.rule.rule_id in retired:
            continue
        have = latest.get(item.rule.rule_id)
        if have is None or item.rule.version > have.rule.version:
            latest[item.rule.rule_id] = item
    return sorted(latest.values(), key=lambda r: (r.registered_at, r.rule.rule_id))


def _facts(item: Registered, plan: interpret.Plan | None) -> stage_engine.RuleFacts:
    rule = item.rule
    exit_block = rule.data["exit"]
    risk = plan.risk if plan is not None else (rule.data.get("risk") or {})
    return stage_engine.RuleFacts(
        rule_id=rule.rule_id, version=rule.version, rule_hash=rule.rule_hash or "",
        origin=rule.origin, status_wanted=rule.status_wanted, base=rule.base,
        overnight=bool(exit_block["overnight"]),
        max_hold_minutes=int(exit_block["max_hold_minutes"]),
        max_open_lots=int(risk.get("max_open_lots", 1)),
        paper_setting=rule.data.get("paper_setting"),
        registered_at=item.registered_at)


# ----------------------------------------------------------------------------- the session
def _realised_volatility(closes: Sequence[float], minutes: int = 390) -> float | None:
    """The standard deviation of one-minute log returns, scaled to a session of ``minutes``;
    ``None`` under 30 bars."""
    if len(closes) < 30:
        return None
    returns = [math.log(b / a) for a, b in itertools.pairwise(closes) if a > 0.0 and b > 0.0]
    if len(returns) < 29:
        return None
    return statistics.pstdev(returns) * math.sqrt(float(minutes))


def _session_bars(frozen: inputs.FrozenInput) -> list:
    return [b for b in frozen.tape.one_minute_at(frozen.cutoff)
            if b.ts.astimezone(ET).date() == frozen.session and b.is_regular_session]


LABEL_VIRTUAL_REPLAY = report.LABEL_VIRTUAL


def _lot_rows(item: Registered, rs: replay.RuleSession, tier: str) -> list[dict[str, Any]]:
    by_no: dict[int, dict[str, Any]] = {}
    for group in (rs.lots_opened, rs.lots_open_at_end, rs.lots_closed, rs.lots_not_counted):
        for lot in group:
            by_no[int(lot["lot_no"])] = lot
    out = []
    for no, lot in sorted(by_no.items()):
        out.append({
            "rule_id": item.rule.rule_id, "version": item.rule.version, "tier": tier,
            "session_date": rs.session.isoformat(), "lot_no": no,
            "rule_hash": item.rule.rule_hash,
            "kind": "control" if item.is_control else "rule", "occ": lot["occ"],
            "opt_right": lot["right"], "strike": lot["strike"], "expiry": lot["expiry"],
            "opened_at": _utc(lot["opened_at"]), "opened_session": lot["opened_session"],
            "entry_ask": lot["entry_ask"], "buy_fees": lot["buy_fees"], "status": lot["status"],
            "counted": 1 if lot["counted"] else 0,
            "contribution": rs.contributions.get(str(no)), "net_so_far": lot["net_so_far"],
            "closed_at": _utc(lot["closed_at"]), "exit_bid": lot["exit_bid"],
            "exit_reason": lot["exit_reason"], "exit_detail": lot["exit_detail"] or None,
            "sell_fees": lot["sell_fees"], "price_basis": lot["price_basis"], "pnl": lot["pnl"],
        })
    return out


def _utc(text: str | None) -> str | None:
    return None if text is None else dt.datetime.fromisoformat(text).astimezone(dt.UTC).isoformat()


def _result_row(item: Registered, rs: replay.RuleSession, tier: str,
                session_reasons: Sequence[str] = ()) -> dict[str, Any]:
    carried = rs.carried_in_net if rs.judged else None
    exposure = rs.judged and (rs.exposure or bool(rs.carried_in_net))
    reason = None
    if not rs.judged:
        why = [*session_reasons, *rs.degraded_reasons]
        reason = "degraded: " + ("; ".join(why) if why else "the session was not judged")
    elif not rs.lots_opened and not rs.lots_not_counted and not exposure:
        reason = rs.reason_for_no_trade
    labels = [LABEL_VIRTUAL_REPLAY, *rs.not_as_live]
    if rs.not_point_in_time:
        labels.append("NOT POINT-IN-TIME: the session's bars were final hours late")
    return {
        "rule_id": item.rule.rule_id, "version": item.rule.version, "tier": tier,
        "session_date": rs.session.isoformat(), "judged": 1 if rs.judged else 0,
        "exposure": 1 if exposure else 0, "lots": len(rs.contributions),
        "net": rs.session_net if rs.judged else None,
        "closed_net": rs.closed_lot_net if rs.judged else None, "carried_net": carried,
        "reason_none": reason, "rule_hash": item.rule.rule_hash,
        "kind": "control" if item.is_control else "rule", "raw_net": rs.raw_net,
        "modelled_net": rs.modelled_net, "stale_marks": rs.stale_marks,
        "paired_json": json.dumps(rs.paired, sort_keys=True),
        "controls_json": json.dumps(rs.controls, sort_keys=True, default=str),
        "labels_json": json.dumps(labels),
    }


# ----------------------------------------------------------------------------- the runner
class _Stop(Exception):
    """The run stops between steps; the message is the reason."""


def run_nightly(cfg: NightlyConfig, *, now: dt.datetime,
                clock: Callable[[], dt.datetime] | None = None,
                swap_free_mb: Callable[[], float | None] = free_swap_mb,
                freeze: Callable[..., inputs.FrozenInput] = inputs.freeze_session
                ) -> NightlyResult:
    """One nightly run. ``now`` is its start; ``clock`` (default: a clock that stays at ``now``)
    is read between steps for the deadline and the budget."""
    result = NightlyResult()
    clock = clock or (lambda: now)
    why = refuse_start(now)
    if why is not None:
        result.say(f"REFUSED: {why}")
        result.exit_code = EXIT_REFUSED
        return result
    try:
        values, cfg_notes = _resolved_values(cfg)
    except (ConfigError, fz.FrozenConfigError) as exc:
        result.say(f"OFF: the configuration could not be resolved ({exc}); the nightly stays off "
                   "until it can be. Nothing was replayed and nothing was written.")
        return result
    for note in cfg_notes:
        result.say(f"note: {note}")
    switch = read_switch(values)
    if not switch.on:
        result.say(f"OFF: {switch.detail}. Nothing was replayed and nothing was written.")
        return result
    swap = swap_free_mb()
    why = stop_reason(now, started=now, budget_minutes=cfg.budget_minutes, swap_mb=swap,
                      swap_floor_mb=cfg.swap_floor_mb)
    if why is not None:
        result.say(f"REFUSED: {why}")
        result.exit_code = EXIT_REFUSED
        return result
    folder = report.report_dir(cfg.out_dir)
    folder.mkdir(parents=True, exist_ok=True)
    lock_fd = (folder / LOCK_NAME).open("w")
    try:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            result.say("REFUSED: another nightly run holds the lock")
            result.exit_code = EXIT_REFUSED
            return result
        try:
            _run_locked(cfg, now=now, clock=clock, swap_free_mb=swap_free_mb, freeze=freeze,
                        values=values, result=result)
        except store.RegistryDamaged as exc:
            result.say(f"FAILED: the rule registry is damaged: {exc}")
            result.exit_code = EXIT_FAILED
        except runner.RunRefused as exc:
            result.say(f"REFUSED: {exc}")
            result.exit_code = EXIT_REFUSED
        except (loop_db.LoopDbError, sqlite3.Error, replay.StateError,
                inputs.FrozenInputError) as exc:
            result.say(f"FAILED: {exc}")
            result.exit_code = EXIT_FAILED
    finally:
        with contextlib.suppress(OSError):
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        lock_fd.close()
    return result


def _run_locked(cfg: NightlyConfig, *, now: dt.datetime, clock: Callable[[], dt.datetime],
                swap_free_mb: Callable[[], float | None],
                freeze: Callable[..., inputs.FrozenInput], values: Mapping[str, Any],
                result: NightlyResult) -> None:
    conn = loop_db.open_db(cfg.out_dir)
    try:
        registry = load_registry(cfg.rules_root)
        _reconcile_retirements(conn, cfg, now, result)
        spend, spend_notes = _spend(cfg)
        spend_notes = [*spend_notes, *_learner_step(conn, cfg, registry, now=now, clock=clock,
                                                    swap_free_mb=swap_free_mb, result=result)]
        sessions, plan_notes = _pending_sessions(conn, cfg, registry, now)
        waiting = [n for n in plan_notes if n.startswith("waiting:")]
        result.lines.extend(f"WAITING: {n[len('waiting: '):]}" if n.startswith("waiting:")
                            else f"note: {n}" for n in plan_notes)
        if waiting:
            return
        if not sessions:
            result.say("nothing to replay: every completed session has been replayed")
            return
        last_ok: dict[str, Any] | None = None
        stopped: str | None = None
        failed: dict[str, Any] | None = None
        for index, day in enumerate(sessions):
            if index > 0:
                why = stop_reason(clock(), started=now, budget_minutes=cfg.budget_minutes,
                                  swap_mb=swap_free_mb(), swap_floor_mb=cfg.swap_floor_mb)
                if why is not None:
                    stopped = why
                    break
            try:
                last_ok = _process_session(conn, cfg, registry, day, now=clock(), freeze=freeze,
                                           result=result, values=values)
            except (inputs.FrozenInputError, replay.StateError, runner.RunRefused) as exc:
                _record_failure(conn, day, str(exc), now)
                result.say(f"FAILED {day}: {exc}")
                result.exit_code = EXIT_FAILED
                failed = _failed_report_inputs(day, str(exc))
                break
            result.sessions.append(day)
            # one report for each processed session, written as its transaction ends, so the file
            # of a night's earlier sessions says what the database said then
            _write_report(conn, cfg, registry, last_ok, now=clock(), spend=spend,
                          extra_notes=spend_notes, result=result)
        remaining = len(sessions) - len(result.sessions) - (1 if failed is not None else 0)
        if stopped is not None:
            result.say(f"STOPPED before {sessions[len(result.sessions)]}: {stopped}; "
                       f"{remaining} session(s) remain for the next night")
            result.exit_code = max(result.exit_code, EXIT_REFUSED)
            if last_ok is not None:
                _write_report(conn, cfg, registry, last_ok, now=clock(), spend=spend,
                              extra_notes=[*spend_notes, f"stopped early: {stopped}"],
                              result=result)
        if failed is not None:
            _write_report(conn, cfg, registry, failed, now=clock(), spend=spend,
                          extra_notes=spend_notes, result=result)
    finally:
        conn.close()


def _learner_step(conn, cfg: NightlyConfig, registry: Sequence[Registered], *,
                  now: dt.datetime, clock: Callable[[], dt.datetime],
                  swap_free_mb: Callable[[], float | None], result: NightlyResult) -> list[str]:
    """The monthly learn-from-mistakes step (T3.3). It runs once a night and acts at most once a
    calendar month (below its floors it writes only the word ``insufficient`` to its own state
    file). It is a step between the replay's own steps: it never fails the night. Returns the notes
    for the report. A re-run of one session (``--rerun``) skips it."""
    if cfg.rerun_session is not None:
        return []
    why = stop_reason(clock(), started=now, budget_minutes=cfg.budget_minutes,
                      swap_mb=swap_free_mb(), swap_floor_mb=cfg.swap_floor_mb)
    if why is not None:
        result.say(f"learner: not run tonight: {why}")
        return [f"the monthly learner step did not run ({why}); it runs on a later night"]
    dead: vocab.DeadFamilies | None = None
    if cfg.dead_families_path is not None:
        try:
            dead = vocab.load_dead_families(cfg.dead_families_path)
        except ValueError as exc:
            result.say(f"learner: the dead-family list could not be read ({exc})")
    try:
        outcome = learner.run_monthly(
            conn, out_dir=cfg.out_dir, rules_root=cfg.rules_root, trials_json=cfg.trials_json,
            registry=[item.rule for item in registry], retired=stage_engine.retired_ids(conn),
            dead_families=dead, tier=inputs.adapters.JUDGING_TIER, now=now)
    except learner.LearnerStateDamaged as exc:
        line = f"learner: STOPPED, its state file is damaged and is not reset: {exc}"
    except Exception as exc:         # a failing stage is recorded and the night goes on (CLAUDE.md 6)
        line = f"learner: FAILED ({type(exc).__name__}: {exc}); the replay below goes on"
    else:
        for text in outcome.lines():
            result.say(text)
        if outcome.status in ("finding", "already_ran") and outcome.finding is not None:
            finding = outcome.finding
            how = ("registered as observed" if outcome.registered
                   else "moot: its parent was retired" if finding.get("moot")
                   else "held: its parent is in the forward test" if finding.get("pending")
                   else "NOT registered")
            return [f"learner {outcome.month}: {outcome.status}; the finding is {how}"]
        return []
    result.say(line)
    return [line]


def _tier_drift(conn, cfg: NightlyConfig,
                bought_replay: drift.TierReplay = drift.bought_tier_not_built) -> dict[str, Any]:
    """The tier drift check (T3.8) for the report: the sessions held in both the own book and the
    local bought data, and how many the controls could be compared on. Nothing is bought.

    While the bought-tier replay of the controls does not exist (``drift.bought_tier_not_built``),
    no session can be compared, so the bought-data cache is NOT scanned (a scan reads the end of
    every cached file, and of a compressed one the whole file) and the report line says so. With a
    replay, the cache is scanned. A failure of any part is said in the line: the report is written."""
    unavailable = {"status": "insufficient", "sessions": 0, "floor": drift.FLOOR_SESSIONS,
                   "label": drift.LABEL}
    if bought_replay is drift.bought_tier_not_built:
        return {**unavailable, "scanned": False, "reads": (
            "insufficient (0 sessions): the bought-tier replay of the controls (T1.4 bought.py) "
            "is not built, so the bought-data cache is not scanned and nothing can be compared")}
    try:
        bought, bought_note = drift.bought_sessions(cfg.bought_cache)
        own_dates = drift.own_book_dates(cfg.book_root)
        return drift.check(own_dates=own_dates, bought=bought, bought_note=bought_note,
                           own=drift.own_replay_from_db(conn, inputs.adapters.JUDGING_TIER),
                           bought_replay=bought_replay)
    except Exception as exc:         # a failing add-on is said in the report; the report is written
        return {**unavailable, "reads": f"insufficient (0 sessions): the drift check failed "
                                        f"({type(exc).__name__}: {exc})"}


def _failed_report_inputs(day: dt.date, why: str) -> dict[str, Any]:
    return {"session": day, "run_id": None, "run_complete": False, "waits": {},
            "not_replayable": {}, "coverage": None,
            "notes": [f"the run for {day} FAILED: {why}"]}


def _record_failure(conn, day: dt.date, why: str, now: dt.datetime) -> None:
    run_id = f"{day.isoformat()}#failed"
    with loop_db.transaction(conn):
        loop_db.insert_rows(conn, "run", [{
            "run_id": run_id, "session_date": day.isoformat(), "started_at": loop_db.utc_iso(now),
            "completed_at": None, "frozen_input_hash": None, "status": "failed"}])
        conn.execute("INSERT OR REPLACE INTO meta(key, value) VALUES ('last_failure', ?)",
                     (json.dumps({"session": day.isoformat(), "reason": why,
                                  "at": loop_db.utc_iso(now)}),))


def _reconcile_retirements(conn, cfg: NightlyConfig, now: dt.datetime,
                           result: NightlyResult) -> None:
    """Every RETIRED stage row has its ``retired`` line in the registry log (a crash between the
    two leaves one behind; the line is written when next seen)."""
    for rule_id, version, reason in conn.execute(
            "SELECT rule_id, version, reason FROM stage WHERE stage = ? ORDER BY entered_at",
            (stage_engine.RETIRED,)).fetchall():
        try:
            if store.retire(cfg.rules_root, rule_id, version=version, reason=reason or "retired",
                            now=now):
                result.say(f"registry: retired {rule_id} (S5/S6 verdict from the loop database)")
        except ValueError as exc:
            result.say(f"note: {exc}")


def _databento_budget_usd(cfg: NightlyConfig) -> float | None:
    """The Databento spend ceiling as THIS computer reads it, for the report's spend line.

    ``databento_budget_usd`` is a host-only key (``config_table.HOST_ONLY``): its reader,
    ``data/databento_cli.py``, takes ``load_config()`` on the host's own environment and never a
    settings row, and the settings table refuses a row for it. It is read here the same way, by
    ``load_config`` on the environment the nightly was given (the ``TBOT_*`` names only), and NOT
    from the resolved ``values``: those are the settings chain, where a row would have been
    overlaid had the table not refused it, and a read from them is a read a row could silently
    change (``tests/test_a_settings_row_the_reader_cannot_use_was_accepted.py`` pins this form).
    ``None`` when the environment cannot be parsed or holds no number: the report then shows no
    guard, as it always did for a missing one."""
    try:
        budget = load_config(dict(fz.tbot_environment(cfg.env)))["databento_budget_usd"]
    except (ConfigError, fz.FrozenConfigError, KeyError):
        return None
    if isinstance(budget, bool) or not isinstance(budget, (int, float)):
        return None
    return float(budget)


def _spend(cfg: NightlyConfig) -> tuple[dict[str, Any] | None, list[str]]:
    """Counted bought-data dollars from a backup COPY of the live ledger, replaced each night."""
    if cfg.ledger_path is None:
        return None, ["the ledger was not named: spend is not shown"]
    folder = report.report_dir(cfg.out_dir)
    copy = folder / LEDGER_COPY
    copy.unlink(missing_ok=True)
    try:
        research_daily.snapshot_ledger(cfg.ledger_path, copy)
    except research_daily.LedgerCopyError as exc:
        return None, [f"the ledger could not be copied ({exc}): spend is not shown"]
    conn = sqlite3.connect(f"{copy.resolve().as_uri()}?mode=ro", uri=True, timeout=5.0)
    try:
        row = conn.execute(
            "SELECT COALESCE(SUM(CASE WHEN state = 'SETTLED' THEN MAX(COALESCE(settled_usd, 0.0), "
            "reserved_usd) WHEN state = 'RESERVED' THEN reserved_usd ELSE 0 END), 0.0) "
            "FROM databento_spend").fetchone()
    except sqlite3.Error as exc:
        return None, [f"the ledger copy has no spend table ({exc}): spend is not shown"]
    finally:
        conn.close()
    return ({"counted_dollars": round(float(row[0]), 4),
             "guard_dollars": _databento_budget_usd(cfg)}, [])


def _pending_sessions(conn, cfg: NightlyConfig, registry: Sequence[Registered],
                      now: dt.datetime) -> tuple[list[dt.date], list[str]]:
    notes: list[str] = []
    lock = bot_lock_path(cfg)
    restart = bot_restart_time(lock)
    latest = latest_completed_session(now, last_restart=restart)
    done = {dt.date.fromisoformat(r[0]) for r in conn.execute(
        "SELECT session_date FROM session").fetchall()}
    if latest is None and cfg.rerun_session is None:
        if restart is None:
            why = (f"the bot's lock file {lock} is missing or unreadable, so no session can be "
                   "called final (the recorder compacts a session's snapshots at the bot's "
                   "restart)")
        elif restart > now:
            why = (f"the bot's lock file {lock} is stamped {restart:%a %d %b %H:%M} ET, later than "
                   "now (clock skew, or a file restored from a backup): no restart can be read "
                   "from it, so no session can be called final")
        else:
            why = (f"no session is final yet: the bot last started {restart:%a %d %b %H:%M} ET, "
                   "and a session is final after a restart that follows its close, from 06:15 "
                   "Eastern of the next trading day")
        return [], [f"waiting: {why}"]
    if cfg.rerun_session is not None:
        newest = max(done) if done else None
        if cfg.rerun_session != newest:
            raise runner.RunRefused(
                f"--rerun {cfg.rerun_session}: only the newest replayed session "
                f"({newest}) can be run again; the sessions after an older one were made from "
                "its first run")
        return [cfg.rerun_session], [f"re-running {cfg.rerun_session} from the state it started "
                                     "from; the same input gives the same rows"]
    if not registry:
        return [], ["no rule is registered: nothing to replay"]
    if done:
        start = max(done) + dt.timedelta(days=1)
        first = None
    else:
        first = min(r.registered_at for r in registry)
        start = first.astimezone(ET).date()
    sessions: list[dt.date] = []
    for day in _trading_days(start, latest):
        if day in done:
            continue
        if first is not None and (session_for(day) is None or session_for(day).open <= first):
            continue
        sessions.append(day)
    if cfg.max_sessions is not None and len(sessions) > cfg.max_sessions:
        notes.append(f"{len(sessions)} sessions are pending; this run takes the first "
                     f"{cfg.max_sessions} (--max-sessions)")
        sessions = sessions[: cfg.max_sessions]
    return sessions, notes


def _macd_cross_session(frozen: inputs.FrozenInput, day: dt.date,
                        result: NightlyResult) -> dict[str, Any]:
    """The MACD-cross record of one session (T1.5): a stated gap when it cannot be built, never an
    exception in the loop."""
    try:
        return macd_cross_record.session_record(
            frozen.tape.one_minute_at(frozen.cutoff), session=day, cutoff=frozen.cutoff)
    except Exception as exc:                  # the record is no part of the replay
        why = f"{type(exc).__name__}: {exc}"
        result.say(f"{day}: the macd_cross record could not be built ({why}); the replay goes on")
        return {"session": day.isoformat(), "horizon_minutes": macd_cross_record.HORIZON_MINUTES,
                "bars_read": 0, "crosses": [], "base": {"up": 0, "down": 0, "tie": 0},
                "note": None, "error": why}


def _macd_cross_summary(conn, day: dt.date) -> dict[str, Any]:
    """The report's ``macd_cross_record``: every replayed session up to ``day``, summed."""
    records: list[Any] = []
    for (notes,) in conn.execute(
            "SELECT notes_json FROM session WHERE recorded = 1 AND session_date <= ? "
            "ORDER BY session_date", (day.isoformat(),)).fetchall():
        try:
            doc = json.loads(notes or "{}")
        except ValueError:
            doc = {}
        records.append(doc.get("macd_cross") if isinstance(doc, dict) else None)
    try:
        return macd_cross_record.summarise(records)
    except (ValueError, TypeError, AttributeError) as exc:    # a row a hand damaged
        return {"label": macd_cross_record.LABEL, "status": "insufficient", "windows": 0,
                "horizon_minutes": macd_cross_record.HORIZON_MINUTES, "hit_rate": None,
                "reads": f"insufficient: the session records could not be summed ({exc})",
                "error": str(exc)}


def _process_session(conn, cfg: NightlyConfig, registry: Sequence[Registered], day: dt.date, *,
                     now: dt.datetime, freeze: Callable[..., inputs.FrozenInput],
                     result: NightlyResult, values: Mapping[str, Any]) -> dict[str, Any]:
    """One session: freeze, replay, write one transaction. Returns what the report needs."""
    when = session_for(day)
    assert when is not None
    tier = inputs.adapters.JUDGING_TIER
    retired = stage_engine.retired_ids(conn, before=when.open)
    active = active_at(registry, when.open, retired)
    out = Path(cfg.out_dir) / report.REPORT_DIR / REPLAY_DIR
    state_before = replay.load_state(out / "state.json")
    # ---- a session with nothing recorded is skipped and said, not failed
    try:
        frozen = freeze(book_root=cfg.book_root, data_dir=cfg.data_dir, session=day)
    except inputs.FrozenInputError as exc:
        if exc.kind not in ("no_snapshot", "no_bars"):
            raise
        vol = close = None
        not_pit = False
        if exc.kind == "no_snapshot":
            # no chain, but the session's own bars say how volatile it was: it stays in the
            # volatility calendar, or the quartile weights lean to the calm days the chain covered
            day_bars, not_pit = inputs.own_day_bars(data_dir=cfg.data_dir, session=day)
            closes_ = [b.close for b in day_bars]
            vol = _realised_volatility(closes_, session_minutes(day))
            close = closes_[-1] if vol is not None else None
        _store_skipped(conn, day, tier, str(exc), exc.kind, vol=vol, close=close,
                       not_point_in_time=not_pit)
        result.say(f"{day}: SKIPPED, not recorded ({exc.kind}): {exc}")
        return {"session": day, "run_id": None, "run_complete": False, "waits": {},
                "not_replayable": {}, "coverage": {
                    "tier": tier, "minutes": 0, "share": 0.0 if exc.kind == "no_snapshot" else None,
                    "judged": False, "reason": f"not recorded: {exc}"},
                "notes": [f"{day} was not recorded and was skipped: {exc}"], "active": active}
    plans: list[interpret.Plan] = []
    plan_of: dict[int, interpret.Plan] = {}
    by_key: dict[str, Registered] = {}
    not_replayable: dict[str, str] = {}
    for item in active:
        try:
            plan = interpret.plan_for(item.rule, float_dollars=cfg.float_dollars)
        except interpret.NotReplayable as exc:
            not_replayable[item.rule.rule_id] = f"not replayable: {exc}"
            continue
        plans.append(plan)
        plan_of[id(item)] = plan
        by_key[replay.rule_key(plan)] = item
    all_by_prefix = {r.key_prefix: r for r in registry}
    run_out: set[str] = set()
    for key, rule_state in sorted(state_before.rules.items()):
        if key.endswith("#controls") or not rule_state.open_lots or key in by_key:
            continue
        item = all_by_prefix.get(key)
        if item is None:
            raise replay.StateError(
                f"{key} has open lots and its rule file is not registered or no longer loads: "
                "its lots cannot be run out, and no P&L is dropped silently")
        try:
            plan = interpret.plan_for(item.rule, float_dollars=cfg.float_dollars)
        except interpret.NotReplayable as exc:
            raise replay.StateError(f"{key} has open lots and cannot be replayed: {exc}") from exc
        plans.append(plan)
        by_key[key] = item
        run_out.add(key)
    if not plans:
        # every rule is retired or cannot be replayed, and none holds a lot: nothing to replay, and
        # the session is still processed, so the nightly does not stall on it
        why = "no rule was active in this session (all retired or not replayable)"
        closes_ = [b.close for b in _session_bars(frozen)]
        vol = _realised_volatility(closes_, session_minutes(day))
        _store_skipped(conn, day, tier, why, "no_rules", vol=vol,
                       close=closes_[-1] if vol is not None else None,
                       not_point_in_time=frozen.not_point_in_time)
        result.say(f"{day}: SKIPPED, {why}")
        return {"session": day, "run_id": None, "run_complete": False, "waits": {},
                "not_replayable": not_replayable, "coverage": {
                    "tier": tier, "minutes": None, "share": None, "judged": False,
                    "reason": why},
                "notes": [f"{day}: {why}"], "active": active}
    watch_cols = ("rule_id", "version", "tier", "lot_no", "occ", "expiry", "sold_at", "sold_bid",
                  "entry_ask", "until_at", "active", "ended_on")
    watches = [exit_record.watch_from_row(dict(zip(watch_cols, row, strict=True)))
               for row in conn.execute(
                   f"SELECT {', '.join(watch_cols)} FROM exit_watch WHERE sold_at < ? AND "
                   "(ended_on IS NULL OR ended_on >= ?) ORDER BY rule_id, version, lot_no",
                   (loop_db.utc_iso(when.open), day.isoformat())).fetchall()]
    recorder = exit_record.ExitRecorder(
        session=day, tier=tier,
        key_map={k: (v.rule.rule_id, v.rule.version) for k, v in by_key.items()},
        hold_minutes={k: int(v.rule.data["exit"]["max_hold_minutes"]) for k, v in by_key.items()},
        watches=watches)
    gap = [d for d in _trading_days(
        (state_before.last_session or day) + dt.timedelta(days=1), day - dt.timedelta(days=1))
        ] if state_before.last_session is not None else []
    skipped = {dt.date.fromisoformat(r[0]) for r in conn.execute(
        "SELECT session_date FROM session WHERE recorded = 0").fetchall()}
    allow_gap = bool(gap) and all(d in skipped for d in gap)
    rerun = state_before.last_session is not None and state_before.last_session >= day
    done = runner.run_replay(
        session=day, plans=plans, book_root=cfg.book_root, data_dir=cfg.data_dir, out_dir=out,
        now=now, params=replay.ReplayParams(float_dollars=cfg.float_dollars),
        allow_gap=allow_gap, rerun=rerun, frozen=frozen, observer=recorder,
        run_out=frozenset(run_out))
    res = done.result
    value_rows, watch_rows = recorder.finish(when.close)
    bars = _session_bars(frozen)
    closes = [b.close for b in bars]
    run_id = f"{day.isoformat()}#{frozen.digest[:12]}"
    cutoff = frozen.cutoff
    cross_record = _macd_cross_session(frozen, day, result)
    try:
        trials_total = store.trial_count(cfg.rules_root, cfg.trials_json).total
    except (store.TrialCountError, store.RegistryDamaged):
        trials_total = None
    non_controls = [r for r in active if not r.is_control]
    facts = [_facts(r, plan_of.get(id(r))) for r in non_controls]
    ctx = stage_engine.StageContext(
        session=day, cutoff=cutoff, run_id=run_id, rules=facts,
        trading_days=_days_back(day, 400), list_c=cfg.list_c, resamples=cfg.s6_resamples,
        trials_total=trials_total)
    with loop_db.transaction(conn):
        loop_db.insert_rows(conn, "run", [{
            "run_id": run_id, "session_date": day.isoformat(), "started_at": loop_db.utc_iso(now),
            "completed_at": None, "frozen_input_hash": frozen.digest, "status": "running"}])
        loop_db.insert_rows(conn, "session", [{
            "session_date": day.isoformat(), "tier": tier, "recorded": 1,
            "judged": 1 if res.judged else 0, "coverage": res.coverage,
            "reason": "; ".join(res.degraded_reasons) or None,
            "frozen_input_hash": frozen.digest,
            "not_point_in_time": 1 if frozen.not_point_in_time else 0,
            "realised_vol": _realised_volatility(closes, session_minutes(day)),
            "close_price": closes[-1] if closes else None,
            "notes_json": json.dumps({"cutoff_utc": loop_db.utc_iso(cutoff),
                                      "counts": frozen.counts, "notes": list(frozen.notes),
                                      "rules_not_applied": res.rules_not_applied,
                                      "macd_cross": cross_record},
                                     sort_keys=True)}])
        if closes:
            loop_db.insert_rows(conn, "daily_close", [{
                "session_date": day.isoformat(), "close_price": closes[-1],
                "source": "webull one-minute bars, last regular bar"}])
        # a re-run replaces the session's own rows; the verdicts keep their keys (INSERT OR IGNORE)
        for table in ("session_result", "lot", "exit_value"):
            conn.execute(f"DELETE FROM {table} WHERE session_date = ?", (day.isoformat(),))
        for key, rs in sorted(res.rules.items()):
            item = by_key[key]
            loop_db.insert_rows(conn, "session_result",
                                [_result_row(item, rs, tier, res.degraded_reasons)])
            loop_db.insert_rows(conn, "lot", _lot_rows(item, rs, tier))
        loop_db.insert_rows(conn, "exit_value", value_rows)
        loop_db.insert_rows(conn, "exit_watch", watch_rows)
        events = stage_engine.apply_stage_gates(conn, ctx, tier=tier)
        conn.execute("UPDATE run SET completed_at = ?, status = 'complete' WHERE run_id = ?",
                     (loop_db.utc_iso(now), run_id))
    for rule_id, version, reason in events.retired:
        with contextlib.suppress(ValueError):
            store.retire(cfg.rules_root, rule_id, version=version, reason=reason, now=now)
    result.say(f"{day}: {'JUDGED' if res.judged else 'DEGRADED'}, coverage "
               f"{res.coverage:.0%}, {len(res.rules)} rule/control book(s), input "
               f"{frozen.digest[:12]}")
    for line in events.retired:
        result.say(f"  retired {line[0]} v{line[1]}: {line[2]}")
    for rule_id, version, how in events.entered_forward:
        result.say(f"  forward test: {rule_id} v{version} ({how})")
    for rule_id, version, look, outcome in events.judged:
        result.say(f"  S6 look {look} of {rule_id} v{version}: {outcome}")
    for rule_id, version in events.promoted:
        result.say(f"  S6 PASS with a paper_setting: promotion row for {rule_id} v{version} "
                   "(approved = 0; the operator approves)")
    return {
        "session": day, "run_id": run_id, "run_complete": True, "waits": events.waits,
        "not_replayable": not_replayable,
        "coverage": {"tier": tier, "minutes": coverage_minutes(day, res.coverage),
                     "share": res.coverage, "judged": res.judged,
                     "reason": ("; ".join(res.degraded_reasons) if res.degraded_reasons
                                else f"coverage {res.coverage:.0%} meets the "
                                     f"{inputs.COVERAGE_FLOOR:.0%} line")},
        "notes": [*events.notes, *( [res.rules_not_applied[0]] if res.rules_not_applied else [])],
        "active": active, "trials_total": trials_total,
    }


def _store_skipped(conn, day: dt.date, tier: str, why: str, kind: str, *,
                   vol: float | None = None, close: float | None = None,
                   not_point_in_time: bool = False) -> None:
    with loop_db.transaction(conn):
        loop_db.insert_rows(conn, "session", [{
            "session_date": day.isoformat(), "tier": tier, "recorded": 0, "judged": 0,
            "coverage": 0.0 if kind == "no_snapshot" else None, "reason": why,
            "frozen_input_hash": None, "not_point_in_time": 1 if not_point_in_time else 0,
            "realised_vol": vol,
            "close_price": close, "notes_json": json.dumps({"kind": kind})}])
        if close is not None:
            loop_db.insert_rows(conn, "daily_close", [{
                "session_date": day.isoformat(), "close_price": close,
                "source": "webull one-minute bars, last regular bar (no chain this day)"}])


def _write_report(conn, cfg: NightlyConfig, registry: Sequence[Registered], info: dict[str, Any],
                  *, now: dt.datetime, spend: dict[str, Any] | None, extra_notes: Sequence[str],
                  result: NightlyResult) -> None:
    day: dt.date = info["session"]
    when = session_for(day)
    assert when is not None
    active = info.get("active")
    if active is None:
        active = active_at(registry, when.open, stage_engine.retired_ids(conn, before=when.open))
    facts_rules, facts_controls = [], []
    for item in active:
        try:
            plan = interpret.plan_for(item.rule, float_dollars=cfg.float_dollars)
        except interpret.NotReplayable:
            plan = None
        (facts_controls if item.is_control else facts_rules).append(_facts(item, plan))
    tier = inputs.adapters.JUDGING_TIER
    try:
        trials_total = info.get("trials_total")
        if trials_total is None:
            trials_total = store.trial_count(cfg.rules_root, cfg.trials_json).total
    except (store.TrialCountError, store.RegistryDamaged):
        trials_total = None
    sessions_done = conn.execute("SELECT COUNT(*) FROM session WHERE recorded = 1").fetchone()[0]
    size = sum(p.stat().st_size for p in [loop_db.db_path(cfg.out_dir),
                                          *(Path(cfg.out_dir) / report.REPORT_DIR / REPLAY_DIR
                                            ).rglob("*")] if p.is_file())
    growth = {"sessions_replayed": sessions_done, "bytes_now": size,
              "bytes_per_100_sessions": (round(size / sessions_done * 100) if sessions_done
                                         else None),
              "note": "the loop database and the carried-state files together, scaled to 100 "
                      "sessions; an estimate from what has been replayed so far"}
    inputs_ = report.ReportInputs(
        session=day, run_id=info.get("run_id"), run_complete=bool(info.get("run_complete")),
        rules=facts_rules, controls=facts_controls, trials_total=trials_total,
        canary_ok=stage_engine.canary_passed(conn), waits=info.get("waits", {}),
        not_replayable=info.get("not_replayable", {}), coverage=info.get("coverage"),
        spend=spend, notes=[*info.get("notes", []), *extra_notes], growth=growth, tier=tier,
        macd_cross_record=_macd_cross_summary(conn, day),
        learner=learner.summary(cfg.out_dir),
        tier_drift=_tier_drift(conn, cfg))
    body = report.build_report(conn, inputs_, now=now)
    dated, _latest, trimmed = report.write_report(cfg.out_dir, body)
    result.report_path = dated
    result.say(f"wrote {dated}")
    for note in trimmed:
        result.say(f"note: {note}")


