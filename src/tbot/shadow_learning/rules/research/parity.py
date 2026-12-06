"""Decision parity: does the interpreter decide what the bot decided? (LEARNING-LOOP T1.4 (a),
register R2b-B1.)

The acceptance gate of the replay engine. At each real ``long_term`` entry the bot made, take the
snapshot the entry was decided on (the recorded book's own copy of it), the closed bars as the bar
book had them then, and the bot's own state of that moment read from its ledger (the lots open,
the entries already made that day, the contracts cooling off). Ask the interpreter, as the
``long_term@base`` rule, what it would buy. The two should agree on the direction and on the
contract.

**What this is and is not.** A wiring check on a handful of rows (the ledger holds a dozen real
``long_term`` entries as this is written), reported row by row and labelled "wiring check, not
evidence". It says whether the interpreter reads the same inputs the same way; it says nothing
about whether the strategy makes money. A row that disagrees is shown with the reason found, and
a disagreement stays a disagreement: no row is dropped to make the count look better.

**Known sources of a difference, named so a reader can tell a wiring fault from them:**

* the configuration frozen for the replay is the one the bot runs NOW, and a dial that moved
  since the entry (``long_term_max_fires_per_day`` went from 5 to 10 on 5 Nov 2026) reads as
  the new value;
* the interpreter's cool-off map is rebuilt from the ledger's closed lots by the replay's own
  rule (a profit sale holds its contract for the re-buy window, a loss for the hold limit), not
  read from the engine's live memory of the same;
* the recorded snapshot holds the rows the recorder kept; the live decision saw the rows the
  chain fetch returned, which can carry repriced values the recorder did not write.

**The ledger is opened read only** (``mode=ro``, ``query_only``); nothing here writes it.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.rules import adapters, interpret
from tbot.shadow_learning.rules.research import inputs

__all__ = ["LABEL", "LedgerLot", "ParityRow", "check_decision_parity", "ledger_long_term_lots",
           "open_read_only", "parity_row", "render"]

LABEL = "wiring check, n={n}, not evidence"

NEARBY_S = 600.0
"""How far before the fill the nearest earlier recorded snapshot may be, for the secondary
reading of an entry whose own snapshot was not recorded."""

_PROFIT_REASONS = frozenset({"long_term_target"})


@dataclass(frozen=True)
class LedgerLot:
    """One real ``long_term`` lot from the ledger's post-mortem table.

    ``market_date`` is the ledger column of that name and it is the day the trip CLOSED, not the
    day it was bought (four of the twelve real lots were held overnight; their column reads the
    next session). Every lookup of "the entry's day" uses ``entry_date`` instead (register
    R2b-B1, G7 review B1)."""

    trip_key: str
    occ: str
    market_date: dt.date
    opened_at: dt.datetime
    closed_at: dt.datetime | None
    entry_snapshot_ts: dt.datetime | None
    net: float | None
    exit_reason: str | None

    @property
    def bet(self) -> str:
        return "up" if self.occ[-9] == "C" else "down"

    @property
    def entry_date(self) -> dt.date:
        """The Eastern date of the fill: the session whose book and bars the entry was decided
        on. Never ``market_date``, which is the close date of the trip."""
        return self.opened_at.astimezone(ET).date()

    @property
    def closed_date(self) -> dt.date | None:
        """The Eastern date of the sale, or None while the lot is open."""
        return None if self.closed_at is None else self.closed_at.astimezone(ET).date()


def _stamp(text: str | None) -> dt.datetime | None:
    if not text:
        return None
    value = dt.datetime.fromisoformat(text)
    if value.tzinfo is None:
        raise ValueError(f"ledger stamp {text!r} is naive; every stamp must carry a zone")
    return value


def open_read_only(path: str | Path) -> sqlite3.Connection:
    """The ledger, opened so that nothing can write it: ``mode=ro`` and ``query_only``."""
    uri = Path(path).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=1.0)
    conn.execute("PRAGMA query_only = 1")
    return conn


def ledger_long_term_lots(path: str | Path) -> list[LedgerLot]:
    """Every ``long_term`` row of ``trade_postmortem``, oldest first. Read only."""
    conn = open_read_only(path)
    try:
        rows = conn.execute(
            "SELECT trip_key, occ_symbol, market_date, opened_at, closed_at, entry_snapshot_ts, "
            "net, conditions_json FROM trade_postmortem WHERE strategy = 'long_term' "
            "ORDER BY opened_at").fetchall()
    finally:
        conn.close()
    lots = []
    for trip_key, occ, day, opened, closed, snap, net, conditions in rows:
        try:
            reason = json.loads(conditions or "{}").get("exit_reason")
        except ValueError:
            reason = None
        lots.append(LedgerLot(
            trip_key=trip_key, occ=occ, market_date=dt.date.fromisoformat(day),
            opened_at=_stamp(opened), closed_at=_stamp(closed), entry_snapshot_ts=_stamp(snap),
            net=None if net is None else float(net), exit_reason=reason))
    return lots


@dataclass(frozen=True)
class ParityRow:
    """One entry, the bot's decision beside the interpreter's."""

    n: int
    trip_key: str
    opened_at: dt.datetime
    live_occ: str
    live_bet: str
    snapshot_found: bool
    decision_at: dt.datetime | None
    stage: str
    interp_bet: str | None
    interp_occ: str | None
    same_direction: bool | None
    same_contract: bool | None
    note: str
    nearby_at: dt.datetime | None = None
    nearby_bet: str | None = None
    nearby_occ: str | None = None
    nearby_same_contract: bool | None = None
    """When the entry's own snapshot is not in the recorded book: what the interpreter says on the
    nearest EARLIER recorded snapshot (within ``NEARBY_S`` seconds of the fill). Another
    snapshot, so never counted in the same-contract figure; shown so a reader sees whether the
    missing row would have mattered."""


def _book_for(lot: LedgerLot, others: Sequence[LedgerLot], now: dt.datetime,
              plain: dict) -> interpret.RuleBook:
    """The bot's own state at the entry, from the ledger, as the interpreter's rule book."""
    earlier = [o for o in others if o.opened_at < lot.opened_at]
    open_now = [o for o in earlier if o.closed_at is None or o.closed_at > lot.opened_at]
    # fills made on the entry's own Eastern day (an overnight lot bought yesterday is not today's
    # fill) and sales made on that day (a lot bought yesterday and sold this morning is cooling
    # off today): read from the two stamps, never from the ledger's close-date column
    same_day = [o for o in earlier if o.entry_date == lot.entry_date]
    closed = [o for o in earlier if o.closed_at is not None and o.closed_at <= lot.opened_at]
    cooled: dict[str, dt.datetime] = {}
    session = session_for(lot.entry_date)
    for o in closed:
        if o.closed_date != lot.entry_date or o.net is None:
            continue
        if o.exit_reason in _PROFIT_REASONS and o.net > 0:
            until = o.closed_at + dt.timedelta(
                minutes=float(plain["reentry_after_profit_cooloff_minutes"]))
        elif o.net < 0:
            until = o.closed_at + dt.timedelta(hours=float(plain["max_hold_hours"]))
        else:
            continue
        cooled[o.occ] = min(until, session.close) if session is not None else until
    last_sale = max((o.closed_at for o in closed), default=None)
    return interpret.RuleBook(
        open_occ=frozenset(o.occ for o in open_now), open_lots=len(open_now),
        fires_today=len(same_day), last_sale_at=last_sale, cooled=cooled)


def _decide(obs: inputs.Observation, lot: LedgerLot, ledger: Sequence[LedgerLot],
            frozen: inputs.FrozenInput, plan: interpret.Plan) -> interpret.EntryDecision:
    chain = adapters.chain_snapshot_from_book(obs.snapshot)
    view = interpret.build_view(
        now=obs.at, one_minute=frozen.tape.one_minute_at(obs.at), snapshot=chain,
        frozen=plan.frozen)
    return interpret.decide_entry(plan, view, _book_for(lot, ledger, obs.at, plan.plain))


def parity_row(n: int, lot: LedgerLot, ledger: Sequence[LedgerLot], frozen: inputs.FrozenInput | None,
               plan: interpret.Plan, *, why_no_input: str = "") -> ParityRow:
    """One row: freeze result and ledger in, the interpreter's decision at the entry out."""
    base = {"n": n, "trip_key": lot.trip_key, "opened_at": lot.opened_at, "live_occ": lot.occ,
            "live_bet": lot.bet}
    if frozen is None:
        return ParityRow(**base, snapshot_found=False, decision_at=None, stage="no_input",
                         interp_bet=None, interp_occ=None, same_direction=None,
                         same_contract=None,
                         note=why_no_input or "the recorded book of this session cannot be read")
    wanted = lot.entry_snapshot_ts
    match = None
    if wanted is not None:
        for obs in frozen.observations:
            if abs((obs.snapshot.taken_at - wanted).total_seconds()) < 0.002:
                match = obs
                break
    if match is None:
        near = None
        for obs in frozen.observations:
            gap = (lot.opened_at - obs.at).total_seconds()
            if 0.0 <= gap <= NEARBY_S:
                near = obs                                 # the latest one at or before the fill
        what = ("the ledger row carries no entry snapshot stamp" if wanted is None
                else f"the recorded book has no snapshot at {wanted}")
        row = dict(note=f"{what} for this session (it holds {len(frozen.observations)})")
        extra: dict = {}
        if near is not None:
            got = _decide(near, lot, ledger, frozen, plan)
            extra = dict(nearby_at=near.at, nearby_bet=got.bet,
                         nearby_occ=None if got.quote is None else got.quote.occ_symbol)
            extra["nearby_same_contract"] = (None if not got.enters
                                             else extra["nearby_occ"] == lot.occ)
            row["note"] += (f"; the nearest earlier recorded snapshot is "
                            f"{(lot.opened_at - near.at).total_seconds():.0f} s before the fill "
                            f"({got.stage})")
        return ParityRow(**base, snapshot_found=False, decision_at=None, stage="no_snapshot",
                         interp_bet=None, interp_occ=None, same_direction=None,
                         same_contract=None, **row, **extra)
    decision = _decide(match, lot, ledger, frozen, plan)
    bet = decision.bet
    occ = None if decision.quote is None else decision.quote.occ_symbol
    same_direction = None if bet is None else bet == lot.bet
    same_contract = occ == lot.occ if decision.enters else False
    note = decision.reason if not decision.enters or not same_contract else ""
    if decision.enters and not same_contract:
        note = (f"the interpreter picked {occ}; {note}".rstrip("; ")
                if note else f"the interpreter picked {occ}")
    return ParityRow(**base, snapshot_found=True, decision_at=match.at, stage=decision.stage,
                     interp_bet=bet, interp_occ=occ, same_direction=same_direction,
                     same_contract=same_contract, note=note)


def check_decision_parity(*, ledger_path: str | Path, book_root: str | Path,
                          data_dir: str | Path, plan: interpret.Plan) -> list[ParityRow]:
    """Every real ``long_term`` entry in the ledger, checked. One row each, none dropped."""
    lots = ledger_long_term_lots(ledger_path)
    frozen_by_day: dict[dt.date, inputs.FrozenInput | str] = {}
    rows = []
    for n, lot in enumerate(lots, start=1):
        day = lot.entry_date                       # the day it was bought, not the day it closed
        if day not in frozen_by_day:
            try:
                frozen_by_day[day] = inputs.freeze_session(
                    book_root=book_root, data_dir=data_dir, session=day)
            except inputs.FrozenInputError as exc:
                frozen_by_day[day] = str(exc)
        got = frozen_by_day[day]
        if isinstance(got, str):
            rows.append(parity_row(n, lot, lots, None, plan, why_no_input=got))
        else:
            rows.append(parity_row(n, lot, lots, got, plan))
    return rows


def _et(value: dt.datetime | None) -> str:
    return "-" if value is None else value.astimezone(ET).strftime("%d %b %H:%M:%S")


def _yn(value: bool | None) -> str:
    return "-" if value is None else ("yes" if value else "NO")


def _environment_line(plan: interpret.Plan) -> str:
    """Which configuration the freeze read, in one line: the cache file and which ``TBOT_*``
    names the environment gave (never their values). A reader can then tell a dial the
    LaunchAgent sets from one this freeze read as its default (G7 review N7)."""
    provenance = plan.frozen.record().get("provenance", {})
    names = provenance.get("environment_names")
    cache = provenance.get("settings_cache")
    if names is None:
        return ("* Frozen configuration: its provenance records no environment, so which `TBOT_*` "
                "values it read is not known from this file.")
    cache_text = ("" if not cache else
                  f" and the cached settings rows (`{cache}`, SHA-256 "
                  f"{str(provenance.get('settings_cache_sha256', ''))[:12]})")
    if not names:
        return ("* Frozen configuration: the built-in defaults" + cache_text + ". **No `TBOT_*` "
                "environment value was supplied**, so a dial the bot's LaunchAgent sets in its "
                "environment is read here as its default or its cached row, not as the bot ran it.")
    return ("* Frozen configuration: the built-in defaults" + cache_text + " and these `TBOT_*` "
            f"environment names (values not shown): {', '.join(f'`{n}`' for n in names)}.")


def render(rows: Sequence[ParityRow], *, plan: interpret.Plan, ledger_path: str | Path,
           book_root: str | Path) -> str:
    """The table, in plain words, with the label and what was and was not compared."""
    n = len(rows)
    both = sum(1 for r in rows if r.same_direction and r.same_contract)
    compared = sum(1 for r in rows if r.snapshot_found)
    direction = sum(1 for r in rows if r.same_direction)
    contract = sum(1 for r in rows if r.same_contract)
    lines = [
        f"# Decision parity: the interpreter against the {n} real `long_term` entries",
        "",
        f"**{LABEL.format(n=n)}.** It shows whether the interpreter reads the same inputs the "
        "same way the bot did. It is not a result about the strategy.",
        "",
        f"* Rule: `{plan.rule_id}` version {plan.rule.version} (hash {plan.rule.rule_hash}).",
        f"* Ledger (read only): `{ledger_path}`, table `trade_postmortem`, strategy "
        "`long_term`.",
        f"* Recorded book (read only): `{book_root}`, tier `webull_chain`.",
        _environment_line(plan),
        f"* Compared on the entry's own recorded snapshot: **{compared} of {n}** ({n - compared} "
        "had no recorded snapshot of its own; those are NOT compared and are shown, not "
        "dropped).",
        f"* Same direction: **{direction} of {n}**. Same contract: **{contract} of {n}**. "
        f"Same direction and contract: **{both} of {n}**.",
        "",
        "| # | Entry (ET) | Bot bought | Snapshot found | Interpreter | Same direction | "
        "Same contract | Nearest earlier snapshot (not the entry's own) | Note |",
        "|---|---|---|---|---|---|---|---|---|",
    ]
    for r in rows:
        said = (f"{r.stage}" if r.interp_occ is None
                else f"{r.interp_bet} {r.interp_occ}")
        if r.interp_occ is None and r.interp_bet is not None:
            said = f"{r.stage} (bet {r.interp_bet})"
        near = "-"
        if r.nearby_at is not None:
            near = (f"{_et(r.nearby_at)}: {r.nearby_bet or '-'} {r.nearby_occ or 'no contract'}"
                    f" (same contract: {_yn(r.nearby_same_contract)})")
        lines.append(
            f"| {r.n} | {_et(r.opened_at)} | {r.live_bet} {r.live_occ} | "
            f"{'yes' if r.snapshot_found else 'NO'} | {said} | {_yn(r.same_direction)} | "
            f"{_yn(r.same_contract)} | {near} | {r.note.replace('|', '/')} |")
    lines += ["", "## Sources of a difference that are not wiring faults", "",
              "* The frozen configuration is the one the bot runs now; a dial that moved since "
              "an entry reads as its new value.",
              "* The cool-off map is rebuilt from the ledger's closed lots by the replay's own "
              "rule, not read from the engine's memory.",
              "* The recorded snapshot holds the rows the recorder kept, not necessarily every "
              "value the live chain fetch had.", ""]
    return "\n".join(lines)
