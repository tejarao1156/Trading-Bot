"""Configuration as editable rows, with bounds that a row cannot argue with.

The operator asked for the settings to live in Postgres tables rather than in
Python, so they can be changed without a deploy. They can. What follows is the
part that makes that safe.

**A config table is a second path to changing trading behaviour.** The dashboard
is deliberately read-only for exactly this reason -- an interface that can act on
the bot bypasses the risk engine. A settings table does not bypass the risk
engine, it *feeds* it, which is different and in one way more dangerous: a bad
value there does not look like an order, it looks like a policy, and it is
obeyed silently on the next cycle.

So every row is checked before it is believed:

**Type.** A value whose type does not match the built-in default is refused.
``max_cost_per_contract`` arriving as the string ``"800"`` is a bug in whatever
wrote it, and coercing it quietly would hide that bug until something divided by
it.

**Bounds.** Every safety-relevant key has a hard range that no row can leave.
These are not preferences; they are the limits the risk engine was designed
around, and a row that exceeds one is rejected and logged rather than clamped.
Clamping would let a request for 100% of the account read, in the log, as
though 25% had been asked for.

**Unknown keys are refused.** A key that no built-in default declares cannot
change any behaviour -- nothing reads it -- so accepting one would create a table
full of settings that appear to work and do nothing. That is the failure this
project has already had in the other direction, where twenty declared keys were
read nowhere.

**Local last-known-good.** The overlay is cached on disk, so an unreachable
Supabase means the previous configuration, not the built-in defaults. Silently
reverting to defaults during an outage would change position sizing and risk
limits at the exact moment the operator has least visibility.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tbot.storage.db import declare_cycle_seconds

log = logging.getLogger(__name__)

__all__ = ["BOUNDS", "NEVER_SHARED", "NOT_YET_READ", "ConfigTable",
           "validate_overlay"]

NOT_YET_READ: frozenset[str] = frozenset({
    # Fees. The schedule is declared and the simulator charges its own numbers;
    # until it reads these, setting one changes nothing about what a trade costs.
    "fee_occ_per_contract", "fee_orf_per_contract",
    "fee_taf_per_contract_sell", "fee_sec_per_million_sell",
    # Cadence. The loop runs on `cycle_seconds`; these two are read by nothing.
    "chain_poll_seconds", "news_poll_seconds",
    # Source switches. `sources.py` carries `enabled` on each spec and tells the
    # operator in prose that TBOT_SOURCE_CBOE_ENABLED turns Cboe off. Nothing
    # reads the config key, so the prose is wrong and the switch is inert.
    "source_cboe_enabled", "source_alpaca_enabled",
    "source_x_syndication_enabled", "source_google_news_enabled",
    # Pattern-day-trade handling, declared and never consulted.
    "day_trade_policy",
})
"""Declared in DEFAULTS and read by no part of the system, so not offered here.

`seed` wrote 49 of the 57 built-in keys as editable rows, and eleven of them
were these: settings an operator can change, that are stored, coerced, handed to
the system and then consulted by nothing. This module already refuses an
*unknown* key for exactly that reason -- "nothing reads it, so it would appear to
work and do nothing" -- and then seeded eleven keys in that state itself.

`tests/test_config.py` keeps the authoritative ledger of them, calls each one "a
promise not yet kept", and fails if a key is added with no reader. This list is
the same ledger seen from the settings table, held to the same rule by
`test_the_unread_list_only_holds_keys_that_are_really_unread`: wiring a key up
means deleting its line here, and until then the operator is not offered a
control that does nothing.
"""

NEVER_SHARED: frozenset[str] = frozenset({
    # Machine-specific paths. A shared table is the wrong home for these by
    # definition, and the consequence is not theoretical: seeding every key
    # meant one process's temporary directory was served back to another as
    # policy, so a second run wrote into the first one's database. Caught by a
    # test that had two runs share a table.
    "data_dir", "sqlite_path", "parquet_dir",
    # Credentials. They belong in .env at mode 600, never in a table that
    # anyone with read access to the project's database can select from.
    "supabase_url", "supabase_db_url", "supabase_service_key",
    "openrouter_api_key", "alpaca_api_key", "alpaca_api_secret", "fred_api_key",
    # Identity and mode. Changing what the bot trades, or whether it is in
    # learning mode, from a row is a bigger decision than a settings table
    # should be able to make on its own.
    "symbol", "dry_run",
    # Exposure is a host decision, never a row in a shared table.
    "bind_host", "learning_mode",
})
"""Keys that never travel through the settings table, in either direction.

Two different reasons, and both are absolute. Paths are properties of a machine
and a shared table cannot hold them coherently. Credentials belong in a
mode-600 file rather than in a database that anyone with read access can query.
Mode flags are excluded because flipping `dry_run` from a row is a larger
decision than a settings table should be able to make by itself.
"""

BOUNDS: dict[str, tuple[float, float]] = {
    # Money at risk. The upper bounds are the limits the risk engine was built
    # around, not opinions -- R2 sizes against `max_position_fraction`, and the
    # exit rules were derived for a book bounded by `max_cost_per_contract`.
    "capital": (100.0, 1_000_000.0),
    "max_cost_per_contract": (10.0, 5_000.0),
    "max_position_fraction": (0.01, 0.50),
    "max_total_exposure_fraction": (0.05, 0.95),
    "max_concurrent_positions": (1, 20),
    "daily_trading_budget": (10.0, 100_000.0),
    "max_trades_per_day": (1, 500),
    "daily_friction_budget_fraction": (0.001, 0.25),
    "kill_switch_daily_loss_fraction": (0.005, 0.50),
    # The cumulative drawdown halt, as a share of the float. The floor is the
    # part that matters: below about 5% the halt fires on ordinary variance and
    # an operator who has to clear it several times a week stops reading it,
    # which is how a control becomes a formality. The ceiling leaves it able to
    # protect something -- at 0.95 the float is all but gone before it speaks.
    #
    # Zero is deliberately *outside* the range, so a row cannot disable the
    # halt. Turning the one control that waits for a human into a no-op is a
    # larger decision than a shared settings table should be able to make on its
    # own; `TBOT_DRAWDOWN_HALT_FRACTION=0` on the host still does it, which is
    # this host speaking about this host.
    "drawdown_halt_fraction": (0.05, 0.95),
    # The consecutive-losing-days halt, and both bounds are load-bearing.
    #
    # The fraction floors at 0.02 because below that ordinary friction trips it
    # -- a day of round trips runs $15-46, which is 3-9% of a $500 float -- and
    # a halt that fires on the cost of trading is a halt an operator clears
    # daily and then stops reading. It ceilings at 0.50 because a day losing
    # half the float has already armed the cumulative halt, so anything above
    # that is unreachable code wearing the name of a safety rule.
    #
    # The day count floors at **2** because 1 would turn this into a permanent
    # version of the daily kill switch: one bad day would stop the desk until a
    # human cleared it, which is a different control with a different remedy and
    # is not what the operator asked for. It ceilings at 30, past which a streak
    # is a drawdown and the other halt has long since fired.
    #
    # Zero is outside both ranges, deliberately, so a shared settings table
    # cannot disable the control. `TBOT_CONSECUTIVE_LOSS_DAYS=0` on the host
    # still does, which is this host speaking about this host.
    "consecutive_loss_day_fraction": (0.02, 0.50),
    "consecutive_loss_days": (2, 30),
    # Decision quality.
    #
    # The floor was 0.50, on the reasoning that "a threshold at or below a coin
    # flip is not a threshold". That conflated two different quantities. This
    # number is not a win rate: it is the product of five factors each at most
    # 1.0 -- conviction, flow, precedent, chart and data quality -- so 0.45 of it
    # does not mean a 45% chance of being right. With good data and flow the
    # quality terms alone multiply to about 0.80, which caps the product well
    # below any win-rate reading of it.
    #
    # 0.30 is the honest floor: below that the product can be cleared with no
    # conviction at all, which would make it not a threshold. The upper bound is
    # unchanged.
    "learning_act_threshold": (0.30, 0.99),
    # The chart path's ceiling once money can move. The effective cap is the
    # lower of this and 0.80 of the acting threshold, so a row here can only
    # ever tighten it -- but a row of 0.0 would silence the chart entirely and a
    # row of 1.0 would read as permission it cannot actually grant, and neither
    # is a setting anyone should be able to write by accident.
    "chart_cap": (0.05, 0.95),
    "min_premium": (0.05, 50.0),
    "max_spread_fraction": (0.005, 0.50),
    "max_dte": (0, 365),
    "single_leg_delta_min": (0.01, 0.95),
    # The opening drive, which is the proposer that actually trades. Eight of
    # the thirteen round trips in the recorded book came from it and none came
    # from the news path, so these seven keys were the only editable numbers on
    # the live money path with no bound at all: `apply_overlay` accepts any
    # number for a key that is not listed here, and a settings row is obeyed
    # silently.
    #
    # **`opening_drive_start_min` floors at 15.0 because it is coupled to
    # `ASSUMED_DELAY_S` by arithmetic and by nothing else.** The chain the
    # proposal is priced from is 900s behind, so at open+16 the freshest
    # content is stamped one minute after the bell; at open+14 it is stamped
    # one minute *before* it, which is the previous session's book wearing
    # today's timestamp. Measured, not argued: all nine opening-window Nasdaq
    # books in the recorded store are 100.0% identical -- mid for mid, on 20-34
    # shared contracts -- to the previous session's last book, while the very
    # next book after open+15m is 0.0% identical on 538-558. The default sits
    # one minute above the floor, and that minute is the whole margin.
    #
    # The ceiling is 60.0 because a "drive" that starts an hour after the open
    # is not the strategy this was measured as; the operator wanting a later
    # entry wants a different proposer.
    "opening_drive_start_min": (15.0, 60.0),
    # The end of the window, in minutes after the same official open. 390 is
    # 16:00 ET, the close itself, past which the window cannot mean anything.
    # The floor is 16.0 so a row cannot put the end at or below the start's own
    # floor and silence the strategy by arithmetic -- `start <= local < end` on
    # an empty interval never fires and logs nothing anyone would read as a
    # fault.
    "opening_drive_end_min": (16.0, 390.0),
    # How old the bar the entry is measured from may be. 900 is the same
    # delay again: a bar older than the chain's own lag is not a reading of
    # this session. One minute is the floor because that is one bar, and a
    # threshold below the sampling interval refuses every cycle.
    "opening_drive_max_bar_age_s": (60.0, 900.0),
    # The share of the desk's per-contract budget this proposer may spend.
    # 1.0 is the ceiling and means "all of it" -- the risk engine's own caps
    # still apply above this, so a row here can tighten and never loosen. The
    # floor keeps a row from silencing the strategy with a budget no contract
    # can fit inside.
    "opening_drive_max_cost_fraction": (0.05, 1.0),
    # Entries per session. One is the strategy as designed and measured; the
    # ceiling is the operator's own all-day paper setting with room above it,
    # and zero is outside the range because a row that means "off" should say
    # so in `opening_drive_enabled`, where it is visible as a switch rather
    # than as an arithmetic accident.
    "opening_drive_max_fires_per_day": (1, 20),
    # The move that counts as a drive, as a fraction of the official open.
    # 0.0005 is about $0.18 on a $360 underlying -- below the tick-level noise
    # the threshold exists to reject -- and 0.05 is a 5% gap, past which the
    # day is a news event and not an opening-range breakout.
    "opening_drive_move_threshold": (0.0005, 0.05),
    # Freshness. Beyond these the data is not what the gates assume it is.
    "max_chain_staleness_s": (30, 7_200),
    "max_underlying_staleness_s": (5, 3_600),
    "cycle_seconds": (5, 3_600),
    # The news stage's share of ingest. The upper bound is arithmetic, not
    # taste: ingest is budgeted at 15s (`Engine.ingest_deadline_s`) and the
    # chain is fetched first, so a row setting this above 15 would be obeyed
    # silently and would put the stage back outside the budget it exists to fit
    # inside. The floor is one second, below which a feed on a healthy
    # connection would be cut off mid-body every cycle.
    "news_stage_deadline_s": (1.0, 15.0),
    # Sockets and threads, not politeness -- the per-host floor is enforced by
    # the fetcher whatever this says. One means the feeds are polled one after
    # another again, which is the escape hatch back to the old behaviour; the
    # ceiling is twice the number of feeds that exist.
    "news_max_concurrency": (1, 32),
    # How rarely one spot source may be asked. The upper bound is arithmetic,
    # not taste: a source's reading must still be young enough to vote when its
    # next turn comes, and `tbot.data.spot.MAX_READING_AGE_S` is 300s against a
    # worst gap of `interval + N x cycle_seconds`, which at two sources on a
    # 60-second loop leaves 300 - 120 = 180. Past that a gated source ages out
    # of the vote between its own turns, the spot stops being corroborated, and
    # the mark correction silently switches itself off. The floor is one cycle,
    # below which the rotation already asks no more often anyway.
    "spot_poll_min_interval_s": (60.0, 180.0),
    "expiry_close_before_end_min": (1.0, 240.0),
    # The model layer, bounded because the loop has to fit around it. A row
    # setting the timeout to 600 would be obeyed silently and would stop the
    # bot: measured 2026-09-08, one free model answered in 167 seconds inside a
    # 60-second cycle. The upper bounds are below the cycle, not opinions.
    "llm_timeout_s": (1, 30),
    "llm_cycle_budget_s": (1.0, 45.0),
    "llm_daily_call_cap": (0, 1_000),
    "llm_spend_ceiling_usd": (0.0, 50.0),
}
"""Hard ranges no configuration row may leave.

A value outside one is refused and logged, never clamped: clamping would let a
request for half the account appear in the log as though a quarter had been
asked for, which is the sort of quiet accommodation that makes a limit
meaningless.
"""


def validate_overlay(overlay: dict[str, Any], defaults: dict[str, Any],
                     ) -> tuple[dict[str, Any], list[str]]:
    """Keep the rows that are safe to believe. Report the rest.

    Returns ``(accepted, complaints)``. Nothing raises: a malformed settings
    table must degrade to the previous configuration, not stop the bot.
    """
    accepted: dict[str, Any] = {}
    complaints: list[str] = []

    for key, value in overlay.items():
        if key in NEVER_SHARED:
            complaints.append(
                f"{key}: never read from the settings table -- it is a path, a "
                f"credential, or a mode flag")
            continue
        if key not in defaults:
            complaints.append(
                f"{key}: no such setting; nothing reads it, so it would appear "
                f"to work and do nothing")
            continue
        if key in NOT_YET_READ:
            # Same reason as the line above, one step later: the key exists in
            # DEFAULTS but no part of the system consults it, so a row here
            # would put a value into the overlay that changes nothing. Rows
            # written by an earlier build are refused rather than obeyed.
            complaints.append(
                f"{key}: declared but not yet honoured; nothing reads it, so "
                f"setting it would appear to work and do nothing")
            continue

        want = type(defaults[key])
        # bool before int: bool is a subclass of int, and a True arriving for a
        # numeric setting would otherwise pass as 1.
        if isinstance(defaults[key], bool):
            if not isinstance(value, bool):
                complaints.append(f"{key}: expected a boolean, got {type(value).__name__}")
                continue
        elif isinstance(defaults[key], (int, float)):
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                complaints.append(
                    f"{key}: expected a number, got {type(value).__name__} "
                    f"({value!r})")
                continue
        elif not isinstance(value, want):
            complaints.append(
                f"{key}: expected {want.__name__}, got {type(value).__name__}")
            continue

        if key in BOUNDS:
            lo, hi = BOUNDS[key]
            if not (lo <= value <= hi):
                complaints.append(
                    f"{key}: {value} is outside the safe range {lo} to {hi}; "
                    f"refused rather than clamped")
                continue

        accepted[key] = value

    return accepted, complaints


@dataclass
class ConfigTable:
    """Settings read from Postgres, cached locally, checked before use."""

    mirror: Any = None
    cache_path: Path | None = None
    complaints: list[str] = field(default_factory=list)

    TABLE = "bot_config"
    DDL = """
        CREATE TABLE IF NOT EXISTS bot_config (
            key         TEXT PRIMARY KEY,
            value_json  TEXT NOT NULL,
            category    TEXT NOT NULL DEFAULT 'general',
            note        TEXT,
            updated_at  TEXT NOT NULL
        )
    """

    def ensure(self, defaults: dict[str, Any] | None = None) -> bool:
        if self.mirror is None or not getattr(self.mirror, "enabled", False):
            return False
        if not self.mirror.apply_schema(self.DDL):
            return False
        self.purge_excluded(defaults)
        return True

    def purge_excluded(self, defaults: dict[str, Any] | None = None) -> int:
        """Delete rows an older version left behind: excluded keys, and dead ones.

        Refusing to *read* a path or a credential leaves it inert but still
        sitting in the table, and for a credential inert is not the same as
        gone. This ran for real: an earlier build seeded every key, so
        `sqlite_path`, `data_dir` and `dry_run` were in the table before the
        exclusion existed.

        Keys that no longer exist in ``defaults`` go too. A setting that was
        renamed or removed leaves a row nothing reads, and every start then logs
        it refused -- which trains the reader to ignore a warning that exists to
        be read. Seen live: `llm_cycle_budget_s` was refused on every cycle long
        after the key had gone. The project's own config audit already refuses to
        let a *pending* list keep stale entries, for exactly this reason; the
        table deserves the same.
        """
        if self.mirror is None or not getattr(self.mirror, "connect", None):
            return 0
        if not self.mirror.connect():
            return 0
        # `NOT_YET_READ` goes too: an earlier build seeded eleven keys nothing
        # consults, and leaving them in the table means the operator keeps being
        # shown controls that do nothing. They come back the moment one is
        # wired up and its line here is deleted.
        doomed = set(NEVER_SHARED) | set(NOT_YET_READ)
        try:
            with self.mirror._conn.cursor() as cur:
                if defaults is not None:
                    cur.execute(f'SELECT key FROM "{self.TABLE}"')
                    doomed |= {k for (k,) in cur.fetchall() if k not in defaults}
                cur.execute(f'DELETE FROM "{self.TABLE}" WHERE key = ANY(%s)',
                            (list(doomed),))
                removed = cur.rowcount or 0
        except Exception as exc:
            log.info("could not purge excluded settings: %s", type(exc).__name__)
            return 0
        if removed:
            log.warning("removed %d excluded setting(s) left by an earlier "
                        "version", removed)
        return removed

    def seed(self, defaults: dict[str, Any], *, now: str,
             categories: dict[str, str] | None = None) -> int:
        """Write the built-in defaults as rows, without overwriting edits.

        ``ON CONFLICT DO NOTHING``, so seeding is safe to run at every start and
        an operator's change is never reverted by a redeploy.
        """
        if not self.ensure(defaults):
            return 0
        cats = categories or {}
        written = 0
        for key, value in defaults.items():
            if key in NEVER_SHARED or key in NOT_YET_READ:
                continue
            ok = self.mirror.write(self.TABLE, {
                "key": key, "value_json": json.dumps(value),
                "category": cats.get(key, "general"),
                "note": None, "updated_at": now,
            }, conflict_key="key")
            written += int(bool(ok))
        return written

    def load(self, defaults: dict[str, Any]) -> dict[str, Any]:
        """The accepted overlay: Postgres if reachable, else the last good one.

        An unreachable database yields the previous configuration rather than
        the built-in defaults. Silently reverting during an outage would change
        position sizing and risk limits at the moment the operator has least
        visibility into why.

        This is also the one place in the system where the *effective* cadence
        becomes known -- built-in default, environment override, then this
        table on top -- so it tells the store, which keys an unstamped chain
        snapshot by the cycle it was fetched in and cannot do that correctly
        without knowing how long a cycle is. A bucket frozen at 60 while the
        loop ran at the configured minimum of 5 discarded eleven snapshots in
        every twelve, silently. `migrate()` runs before this, which is why the
        cadence is declared rather than passed to `connect`.
        """
        raw = self._from_postgres()
        source = "postgres"
        if raw is None:
            raw = self._from_cache()
            source = "local cache"
        if raw is None:
            self._declare_cadence(defaults, {})
            return {}

        accepted, complaints = validate_overlay(raw, defaults)
        self._declare_cadence(defaults, accepted)
        self.complaints = complaints
        for c in complaints:
            log.warning("config row refused (%s): %s", source, c)
        if accepted and source == "postgres":
            self._to_cache(raw)
        if accepted:
            log.info("%d settings loaded from %s%s", len(accepted), source,
                     f", {len(complaints)} refused" if complaints else "")
        return accepted

    # ------------------------------------------------------------- internals
    @staticmethod
    def _declare_cadence(defaults: dict[str, Any],
                         accepted: dict[str, Any]) -> None:
        """Hand the effective `cycle_seconds` to the storage layer.

        Refused values never reach here: `accepted` has already been through
        the type check and the hard bound, so an out-of-range row leaves the
        cadence at whatever the previous layer said rather than becoming it.
        """
        seconds = accepted.get("cycle_seconds", defaults.get("cycle_seconds"))
        if seconds is None:
            return
        try:
            declare_cycle_seconds(seconds)
        except (TypeError, ValueError) as exc:
            log.warning("cadence not usable for keying snapshots: %s", exc)

    def _from_postgres(self) -> dict[str, Any] | None:
        if self.mirror is None or not self.mirror.connect():
            return None
        try:
            with self.mirror._conn.cursor() as cur:
                cur.execute(f'SELECT key, value_json FROM "{self.TABLE}"')
                rows = cur.fetchall()
        except Exception as exc:
            log.info("could not read the settings table: %s", type(exc).__name__)
            return None
        out: dict[str, Any] = {}
        for key, blob in rows:
            try:
                out[key] = json.loads(blob)
            except (TypeError, ValueError):
                # A single unparseable row must not discard the rest of the
                # table; it is refused individually and named.
                log.warning("config row %r holds unparseable JSON", key)
        return out

    def _from_cache(self) -> dict[str, Any] | None:
        if self.cache_path is None or not self.cache_path.exists():
            return None
        try:
            return json.loads(self.cache_path.read_text())
        except (OSError, ValueError) as exc:
            log.warning("last-known-good settings unreadable: %s", exc)
            return None

    def _to_cache(self, raw: dict[str, Any]) -> None:
        if self.cache_path is None:
            return
        try:
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(raw, indent=1, default=str))
            tmp.replace(self.cache_path)
        except OSError as exc:
            log.warning("could not cache the settings: %s", exc)
