#!/usr/bin/env python
"""The daily rule review: what the session runs when the operator says "run the checks" (W3-REVIEW, DR-5 to DR-7).

    ./.venv/bin/python scripts/daily_rule_review.py                     # the last closed session (and any marked day first)
    ./.venv/bin/python scripts/daily_rule_review.py --date 2026-11-24   # a named session
    ./.venv/bin/python scripts/daily_rule_review.py --export-to docs/rules-daily   # also copy the day files and the ledger

His words (21 Nov 2026, ET): 19:42:31 "end of the day i will ask it run the checks you have to run it" (no startup job: this is a
command, not a job); 19:32:37 "ONE run after the close" (Friday adds the week); 19:23:24 "last 10 days trades and what all changes
you made, so that you don't repeat the same"; 19:40:04 "every day check if traded or not if not change rules"; 19:44:20 "Not
stopping it"; about 19:34 (D3) "go with a": the run writes the DATA folder and the files are copied into the repo.

**What it reads:** the ledger (`tbot.sqlite3`, `mode=ro`, `query_only`), the option book's part and book files, the log, the settings
cache. **What it writes:** `<data_dir>/rules-daily/<date>.md` and `.json`, and rows of `<data_dir>/change_ledger.jsonl` (the change
row BEFORE any change, the verdicts, the boot check). **It never writes a setting.** A step is applied by
`scripts/apply_shadow_step.py <change id>` (one writer), never here. It never switches a shadow strategy off. Paper changes are
listed for his yes and never become a ledger row.

**The money lens (22 Nov 2026; his 11:55:47 ET words "if working good else if not worked and you already made that change and it didnt
work you can try in a diffeent way. and if a rule is working and making money never mess it").** Each run also writes a SECOND verdict,
`money_ok` or `money_lost`, ONCE per loosening step, when its money window has closed (5 clean sessions, or the next change of the same
strategy; a `verdict` event with a new word, no new event name: the code of before this build skips it). A `money_lost` step blocks its key
and direction for the 10-session look-back; the review never undoes a step. The profit lock (a strategy in profit over the clean sessions of its last 10
gets no step after a losing streak) is in the day file and the JSON for every strategy. The money sample leaves out the desk's mirror rows,
the drive's experiment arms and rows graded by the old window, never adds own and what-if rows, and is "before fees" (`rule_review`).

**What it learns from trades (DR-LEARN, 22 Nov 2026; his words of 14:02:51, 14:04:48, 14:07:37 and 14:07:58 ET).** Each run also writes
the trade book (a card for every paper lot and every practice window of all four strategies, section 1c), a "why no trade" block for every
strategy, the fixed list of splits S1 to S11 (an evidence step for the shadow strategies, one step a day, the first pass of the fixed order
wins) and a promotion-progress line per strategy. A shadow strategy that is **frozen for promotion** (`<data_dir>/rules-daily/
promotion_freeze.json`, written only by `scripts/review_freeze.py`) gets no step. `long_term` (paper) gets the same analysis and only
NAMED PROPOSALS for his one-word yes: never a ledger row, never applied. What this part adds is written ONLY into the day file and its JSON.

**Day final test.** A day is judged only when it is final (`rule_review.day_finality`): after that day's close plus 30 minutes from the
exchange calendar, with an in-session snapshot in the last 5 minutes, no due row ungraded, every table readable. Otherwise the run
says `day not final: <why>`, writes a marker, judges nothing and proposes nothing; the NEXT run finishes the marked day first. (The
book's last snapshots are on disk the moment they are taken: only their compaction waits for a restart. README rule 1 had that wrong.)

**Exit codes.** 0 a record was written (or nothing was owed); 2 a usage or data error; 3 refused (market hours: from 09:20 to five
minutes after that day's own close, from the calendar); 4 a day was not final.
It runs at `nice 19`.
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime as dt
import json
import os
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.learning import change_ledger_door as door
from tbot.market_calendar import ET, is_trading_day, session_for
from tbot.ops import change_ledger as ledger
from tbot.ops.build_id import parse_start_reason
from tbot.research import change_response as cr
from tbot.research import cycle_spots as cs
from tbot.research import eod_review as er
from tbot.research import evening_arms as ea
from tbot.research import fair_price_null as fp
from tbot.research import host_clock_lines as hcl
from tbot.research import paper_changes as pcs
from tbot.research import practice_splits as ps
from tbot.research import promotion_freeze as pf
from tbot.research import rule_review as rr
from tbot.research import rule_review_record as rec
from tbot.research import stop_pair as sp
from tbot.research import target_record as tgt
from tbot.research import trade_book as tb
from tbot.storage.shadow import all_degraded_windows, load_shadow_predictions

NICE = 19
BOOT_LOOKBACK_DAYS = 120
"""How far back the bot's `process start` rows are read: a step written within the look-back of any run is covered (the ten-session
window is about 14 calendar days; a change older than that is `expired` and needs no boot)."""
EXIT_OK = 0
EXIT_ERROR = 2
EXIT_REFUSED = 3
EXIT_NOT_FINAL = 4
REPO = Path(__file__).resolve().parents[1]
MARKER = "not_final-{day}.json"


def _default_data_dir() -> Path:
    from tbot.config import load_config

    return Path(str(load_config()["data_dir"])).expanduser()


def _bot_boot_time(ledger_db: Path) -> dt.datetime | None:
    """The bot's latest start: the modified time of its lock file, rewritten at every start (the rule loop's own reading)."""
    try:
        return dt.datetime.fromtimestamp((ledger_db.parent / "tbot.lock").stat().st_mtime, tz=dt.UTC)
    except OSError:
        return None


def _reconcile_planned(data_dir: Path, clock: dt.datetime, settings: dict) -> list[str]:
    """A `planned` row whose applier stopped between the plan and the write (a crash, a lost connection): `written` when the settings
    cache holds the new value, else `abandoned`. A fact about the settings table, not a judgment of a day."""
    lines: list[str] = []
    for cid, event, detail in rr.reconcile_planned(list(door.read_ledger(data_dir).rows), settings):
        ledger.append_event(data_dir, cid, event, clock, detail)
        lines.append(f"{cid}: {event} (reconciled against the settings cache)")
    return lines


def _reconcile_live(data_dir: Path, clock: dt.datetime, ledger_db: Path, settings: dict, boots: list | None) -> list[str]:
    """Stamp each `written` row the bot has started on. ``live`` is the time of the FIRST start after the write: the bot's own
    `process start` row (``boots``), else the scheduled 06:00 ET restart or the lock file's time when that is earlier (said in the
    event's ``boot_source``). The run's own time is kept as ``recorded_by_run``. A fact about the bot's starts, not a judgment of a
    day, so it is written for a day that is not final too (fix round 2, V-1)."""
    lines: list[str] = []
    for cid, event, detail in rr.reconcile_live(list(door.read_ledger(data_dir).rows), _bot_boot_time(ledger_db), settings, boots=boots):
        ledger.append_event(data_dir, cid, event, dt.datetime.fromisoformat(detail["boot"]),
                            {**detail, "recorded_by_run": clock.astimezone(dt.UTC).isoformat()})
        lines.append(f"{cid}: {event} (the first start after the write: {detail['boot']}; {detail['boot_source'].split(':')[0]})")
    return lines


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        with contextlib.suppress(OSError):
            tmp.unlink()


def seed_ledger(data_dir: Path, clock: dt.datetime) -> int:
    """Write the dated seeds once (idempotent by change id): each as `proposed`, `planned`, `written` at the time of the record.

    A seed whose text was changed after it was written is NOT written again and does NOT stop the run (review note N4): the ids
    are fixed and the ledger refuses other content under an id, so the ledger's own row is kept and the run says so."""
    wrote = 0
    for seed in rr.SEED_CHANGES:
        try:
            written = ledger.append_change(data_dir, seed)
        except ledger.LedgerError as exc:
            print(f"WARNING: the seed {seed['change_id']} differs from the row the ledger already holds: the ledger's row is kept "
                  f"({exc})")
            continue
        if written:
            wrote += 1
            at = seed["proposed_at"]
            ledger.append_event(data_dir, seed["change_id"], "planned", at)
            ledger.append_event(data_dir, seed["change_id"], "written", at, {"seed": True, "recorded_by_run": clock.isoformat()})
    return wrote


def _week_lines(day: dt.date, practice: dict, ledger_rows: Sequence[door.LedgerRow], verdicts: dict,
                money: dict | None = None) -> list[str]:
    nxt = rr.next_session_after(day).date
    if nxt.isocalendar()[:2] == day.isocalendar()[:2]:
        return []
    week = [d for d in rr.sessions_back(day, 7) if d.isocalendar()[:2] == day.isocalendar()[:2]]
    lines = [f"The week of {week[0]:%d %b} to {week[-1]:%d %b} ({len(week)} sessions, from the exchange calendar)."]
    for strategy in er.SHADOW_STRATEGIES:
        cells = []
        for d in week:
            p = practice.get((strategy, d))
            cells.append("-" if p is None else f"{d:%a} {p.label} {rec.practice_count_words(p)}")
        lines.append(f"`{strategy}`: " + "; ".join(cells))
    start = week[0].isoformat()
    for r in ledger_rows:
        if r.strategy in er.SHADOW_STRATEGIES and r.day >= start and r.kind == "setting":
            v = verdicts.get(r.change_id)
            mv = (money or {}).get(r.change_id)
            lines.append(f"change `{r.change_id}` `{r.key}` {r.old} -> {r.new}: {r.state}; "
                         f"{(v.verdict + ' (' + v.note + ')') if v else 'no verdict yet'}"
                         + (f"; money: {mv.verdict} ({mv.note})" if mv else ""))
    lines.append("Paper changes of the week are listed in section 5 for his yes; none is applied.")
    return lines


class LearningInputs:
    """What DR-LEARN reads beyond the old review, each ``None`` when it could not be read (said in the day file, never an empty list).
    A plain class: the review's tests load this script by file path, and a dataclass looks its module up by name."""

    def __init__(self, *, macd_readings=None, desk_readings=None, move_features=None, decision_features=None, postmortems=None, trips=None,
                 lot_paths=None, lt_features=None, eligibility=None, notes=()):
        self.macd_readings = macd_readings
        self.desk_readings = desk_readings
        self.move_features = move_features
        self.decision_features = decision_features
        self.postmortems = postmortems
        self.trips = trips
        self.lot_paths = lot_paths
        self.lt_features = lt_features
        self.eligibility = eligibility if eligibility is not None else {}
        self.notes = tuple(notes)


def _round_trips(conn: object) -> list | None:
    try:
        from tbot.storage.roundtrips import read_round_trips

        read = read_round_trips(conn)
    except Exception:                                       # one section must not take the record down
        return None
    return read[0] if read is not None else None


def _read_learning_inputs(conn, day: dt.date, sessions: Sequence[dt.date], clock: dt.datetime) -> LearningInputs:
    """Every read DR-LEARN needs, on the read-only connection. A table that cannot be read is ``None`` and is said."""
    notes: list[str] = []

    def safe(name: str, fn):
        try:
            return fn()
        except Exception as exc:                            # sqlite3.Error, or a schema that is not ours
            notes.append(f"{name} could not be read ({type(exc).__name__}): what needs it says so and shows no zero")
            return None

    first = sessions[0] if sessions else day
    trips = _round_trips(conn)
    if trips is None:
        notes.append("the round trips could not be read")
    wanted = None if trips is None else [t for t in trips if getattr(t, "venue", None) == "webull"
                                           and (t.closed_on == day or (str((t.why_bought or {}).get("strategy") or "") == "long_term"
                                                                       and t.closed_on >= ps.LONG_TERM_BREAK))]
    eligibility: dict = {}
    try:
        from tbot.learning.tier_promotion import compute_eligibility

        for strategy in er.SHADOW_STRATEGIES:
            eligibility[strategy] = compute_eligibility(conn, strategy, now=clock)
    except Exception as exc:
        notes.append(f"the promotion progress could not be read ({type(exc).__name__})")
    return LearningInputs(
        macd_readings=safe("macd_rsi_bar", lambda: er.load_macd_readings(conn, first, day)),
        desk_readings=safe("signal_desk_decision_features", lambda: er.load_desk_readings(conn, first, day)),
        move_features=safe("shadow_decision_features", lambda: er.load_move_features(conn)),
        decision_features=safe("shadow_decision_features", lambda: er.load_decision_features(conn, day)),
        postmortems=safe("trade_postmortem", lambda: er.load_paper_cards(conn, day)),
        trips=trips, lot_paths=er.load_lot_paths(conn, wanted) if wanted is not None else None,
        lt_features=safe("long_term_decision_features", lambda: er.load_long_term_features(conn, ps.LONG_TERM_BREAK, day)),
        eligibility=eligibility, notes=tuple(dict.fromkeys(notes)))


def _long_term_lots(trips: Sequence, lot_paths: dict | None, day: dt.date) -> list:
    """The closed `long_term` lots of the same-day regime as :class:`practice_splits.LotInput`, each with its recorded bids."""
    out = []
    for t in trips:
        if getattr(t, "venue", None) != "webull" or str((t.why_bought or {}).get("strategy") or "") != "long_term":
            continue
        if not (ps.LONG_TERM_BREAK <= t.closed_on <= day):
            continue
        path = (lot_paths or {}).get((t.occ_symbol, t.closed_at))
        out.append(ps.LotInput(t.closed_on, t.occ_symbol, t.opened_at, t.closed_at, float(t.entry_price), float(t.exit_price),
                               int(t.quantity), float(t.net), tuple(path.samples) if path is not None else ()))
    return out


BOOK_COLUMNS = ["bid", "ask", "spot", "quote_age_s", "carried", "source"]
"""The option-book columns the lot readers need (F12, F14). ``snapshot_key``, ``occ_symbol``, ``recorded_at`` and ``snapshot_ts`` come with them."""


def _day_lots(trips: Sequence | None, day: dt.date) -> list:
    """The closed `long_term` lots of ``day`` at the Webull venue, same-day regime only (a lot held overnight is another strategy)."""
    return [t for t in (trips or ()) if getattr(t, "venue", None) == "webull"
            and str((t.why_bought or {}).get("strategy") or "") == "long_term" and t.closed_on == day and t.closed_on >= ps.LONG_TERM_BREAK]


def _read_lot_book(book_root: Path, day: dt.date, occ_symbols: Sequence[str]) -> tuple[dict[str, list[dict]] | None, str | None]:
    """The recorded book rows of the day for ``occ_symbols``, by contract, oldest first: ONE filtered read that F12 (the entry state) and F14
    (the bids after a sale) share. ``(None, why)`` when it cannot be read (unknown is not "no rows")."""
    wanted = sorted(set(occ_symbols))
    if not wanted:
        return {}, None
    try:
        from tbot.storage.option_book import load_option_book

        frame = load_option_book(book_root, day, day, columns=BOOK_COLUMNS, occ_symbols=wanted)
    except Exception as exc:                                  # a book that cannot be read is said, never a zero
        return None, f"the option book of {day} could not be read ({type(exc).__name__}: {str(exc)[:120]})"
    out: dict[str, list[dict]] = {occ: [] for occ in wanted}
    skipped = frame.attrs.get("skipped_files") if hasattr(frame, "attrs") else None
    for record in frame.to_dict("records"):
        stamp = record.get("snapshot_ts")
        if stamp is None or not hasattr(stamp, "to_pydatetime"):
            continue
        record = dict(record)
        record["snapshot_ts"] = stamp.to_pydatetime()
        out.setdefault(str(record.get("occ_symbol")), []).append(record)
    for rows in out.values():
        rows.sort(key=lambda r: r["snapshot_ts"])
    return out, (f"{len(skipped)} option-book file(s) were unreadable and skipped" if skipped else None)


def _number(value: object) -> float | None:
    try:
        number = float(value)                                  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def _flag(value: object) -> bool | None:
    return value if isinstance(value, bool) else None


def _flatten(session) -> tuple[dt.datetime, str | None]:
    """The same-day sale time the replays use: the exchange calendar's close less 20 minutes (15:40, or 12:40 on a 13:00 close), and a
    sentence when the bot flattens earlier that day (the two days before a release and a release day: 30 minutes). The replays do not
    model the early flatten and say so."""
    flatten_at = session.close - dt.timedelta(minutes=20)
    note = None
    try:
        from tbot.risk.exits import ExitRules, event_aware_rules

        early = event_aware_rules(session.open, ExitRules(), None)
        if early.close_before_end_min != ExitRules().close_before_end_min:
            note = (f"On this day the bot flattens {early.close_before_end_min:g} minutes before the close (a release is near), "
                    f"not {ExitRules().close_before_end_min:g}. The replay flattens at {flatten_at:%H:%M} ET and does not model "
                    "that; the lot's own sale time is in its row.")
    except Exception:
        note = None
    return flatten_at, note


def _stop_pair(day: dt.date, trips: Sequence | None, lot_paths: dict | None, settings: dict, session,
               book: dict[str, list[dict]] | None, book_note: str | None, out_dir: Path) -> sp.StopPairDay | None:
    """F14: the day's paper lots replayed at a 15% stop and at a 20% stop. Never raises (the caller also wraps it).

    The held path is the lot's recorded bids (``position_price_snapshot``, through ``LotPath``); the continuation is the option book's rows
    of the contract after the real exit. A lot with no readable book is left out with the reason, never filled from the post-exit trace."""
    try:
        target = float(settings["long_term_take_profit_fraction"])
    except (KeyError, TypeError, ValueError):
        return None
    stop_now = _number(settings.get("long_term_stop_fraction"))
    flatten_at, flatten_note = _flatten(session)
    lots: list[sp.StopPairLot] = []
    for t in _day_lots(trips, day):
        path = (lot_paths or {}).get((t.occ_symbol, t.closed_at))
        held = tuple(sp.PathPoint(at, _number(bid), _number(age)) for at, bid, age in (path.samples if path is not None else ()))
        rows = None if book is None else book.get(t.occ_symbol, [])
        # No held path is not "a held path with no bid": a replay from the book alone would start after the real sale (review of 24 Nov, F14 1).
        no_path = ("the held paths could not be read, so there is no path of the hold" if lot_paths is None else
                   "no held path was recorded for this lot (the position-price record has no entry for it)" if path is None else None)
        after = () if rows is None else tuple(
            sp.PathPoint(r["snapshot_ts"], _number(r.get("bid")), _number(r.get("quote_age_s")), _flag(r.get("carried"))) for r in rows
            if str(r.get("source") or "webull").startswith("webull"))
        lots.append(sp.StopPairLot(t.occ_symbol, int(t.quantity), t.opened_at, t.closed_at, float(t.entry_price), float(t.exit_price),
                                   float(t.net), str((t.why_sold or {}).get("reason") or "") or None,
                                   str((t.why_sold or {}).get("detail") or "") or None, held, after,
                                   no_path or ("the option book could not be read, so there is no path after the sale" if rows is None
                                               else None)))
    notes = [book_note] if book_note else []
    records: dict[dt.date, dict | None] = {}
    cursor = sp.WEEK_START
    while cursor < day:
        if is_trading_day(cursor):
            try:
                loaded = json.loads((out_dir / f"{cursor.isoformat()}.json").read_text(encoding="utf-8"))
                records[cursor] = loaded if isinstance(loaded, dict) else None
            except (OSError, ValueError):
                records[cursor] = None
        cursor += dt.timedelta(days=1)
    built = sp.build_day(day, lots, target=target, flatten_at=flatten_at, stop_now=stop_now, flatten_note=flatten_note, notes=notes)
    return dataclasses.replace(built, week=sp.trend_lines(day, records))


# ------------------------------------------------------------------------------------------------ W3: the evening arms table
class ArmsReport(NamedTuple):
    """What ``_arms_report`` hands the day record: the lines of section 5b (his target, the arms, the running table, the judging), the lines of section 5c
    (the paper changes and how each responded), the JSON keys and the sessions that have a lot."""

    lines: tuple[str, ...]
    change_lines: tuple[str, ...]
    json: dict
    sessions: tuple[dt.date, ...]
    version: str
    arm_lots: dict | None = None
    """``{day: ((ArmLot, entry order id), ...)}`` of every session of the era (the gap-max practice copy replays the same lots)."""
    clean_days: frozenset = frozenset()
    """The sessions that are clean for the family reads (not degraded, the host clock read ok, the replay matching the bot)."""


def _arm_lot(trip, path, rows, spots_at, entry_order, starts, book_note: str | None, *, paths_unreadable: bool = False) -> ea.ArmLot:
    """One closed paper lot as the arms table reads it: the held path, the book after the real exit, the entry record's price, the dials of the entry
    instant and the bot's own starts inside the day. A path that could not be read is a ``path_why``, never an empty path read as a hold."""
    from tbot.research.what_if_ladder import LONG_TERM_LADDER, dials_at

    held = tuple(sp.PathPoint(at, _number(bid), _number(age)) for at, bid, age in (path.samples if path is not None else ()))
    after: list[sp.PathPoint] = []
    spots: dict[dt.datetime, float] = {}
    for p in held:
        known = spots_at(p.at) if spots_at is not None else None
        if known is not None:
            spots[p.at] = known
    for r in rows or ():
        if not str(r.get("source") or "webull").startswith("webull"):
            continue
        point = sp.PathPoint(r["snapshot_ts"], _number(r.get("bid")), _number(r.get("quote_age_s")), _flag(r.get("carried")))
        after.append(point)
        spot = _number(r.get("spot"))
        if spot is not None and spot > 0:
            spots[point.at] = spot
    record = ((entry_order or {}).get("entry_record") or {}) if isinstance(entry_order, dict) else {}
    needed = record.get("needed") if isinstance(record, dict) and isinstance(record.get("needed"), dict) else {}
    why: str | None = None
    if paths_unreadable:
        why = "the held paths could not be read, so there is no path of the hold"
    elif path is None:
        why = "no held path was recorded for this lot (the position-price record has no entry for it)"
    elif rows is None:
        why = book_note or "the option book could not be read, so there is no path after the sale"
    closes = session_for(trip.closed_on)
    end = closes.close if closes is not None else trip.closed_at
    restarts = tuple(sorted(s.at for s in (starts or ()) if not getattr(s, "dry_run", False) and trip.opened_at < s.at <= end))
    return ea.ArmLot(
        day=ea.eastern_day(trip.closed_at), occ_symbol=trip.occ_symbol, quantity=int(trip.quantity), opened_at=trip.opened_at, closed_at=trip.closed_at,
        paid=float(trip.entry_price), exit_price=_number(trip.exit_price), net=float(trip.net), fees=float(trip.fees),
        reason=str((trip.why_sold or {}).get("reason") or "") or None, detail=str((trip.why_sold or {}).get("detail") or "") or None,
        decided_at=(entry_order or {}).get("at") if isinstance(entry_order, dict) else None, held=held, continuation=tuple(after), spots=spots,
        entry_spot=_number(needed.get("spot")), entry_delta=_number(needed.get("delta")), entry_bid=_number(needed.get("bid")),
        dials=dials_at(LONG_TERM_LADDER, trip.opened_at), restarts=restarts, path_why=why)


def _judging_json(judgements: dict) -> dict:
    return {name: {"verdict": j.verdict, "windows": j.windows, "sessions": j.sessions, "excluded_sessions": j.excluded_sessions, "read": j.read,
                   "mean": j.mean, "t": j.t, "p_help": j.p_help, "p_hurt": j.p_hurt, "note": j.note,
                   "conditions": {k: [ok, text] for k, (ok, text) in j.conditions.items()}} for name, j in judgements.items()}


def _stats_json(s: cr.PeriodStats) -> dict:
    return {"lots": s.lots, "sessions": s.sessions, "windows": s.windows, "wins": s.wins, "stops": s.stops, "net": s.net, "mean": s.mean,
            "stop_share": s.stop_share, "loss_per_stop": s.loss_per_stop, "lots_per_session": s.lots_per_session, "firings": dict(s.firings),
            "floor": s.floor_word}


def _arms_report(day: dt.date, *, trips: Sequence | None, lot_paths: dict | None, settings: dict, data_dir: Path, out_dir: Path, book_for, inputs,
                 changed_files: Sequence[str] | None = None, previous_version: str | None = None, settings_are_current: bool = True) -> ArmsReport:
    """W3: the evening comparison table. Every session of the same-day era is recomputed from the lots and the book it is handed (a missed evening leaves
    no hole), through the live exit function with the rules in force at each lot's entry; the table then prints his target, the arms, the judging read
    and the paper changes with the response to each. Reads and writes nothing of its own (it only checks which day files exist); never raises for a bad
    lot (that lot is left out with the cause). The settings are compared with the grader's dials and the entry record only when they are the settings of
    the SAME day (``settings_are_current``: the run's clock is that session's Eastern date): a catch-up run of a past session reads today's settings, which
    say nothing about that session, so no LABEL CONFLICT is printed for it (found on the real ledger: 25 Nov read against the 10% stop of 27 Nov)."""
    all_lots = [t for t in (trips or ()) if getattr(t, "venue", None) == "webull"
                and str((t.why_bought or {}).get("strategy") or "") == "long_term" and ps.LONG_TERM_BREAK <= t.closed_on <= day]
    days = sorted({t.closed_on for t in all_lots})
    starts = [s if isinstance(s, pcs.StartRow) else pcs.StartRow(s) for s in (inputs.starts or ())]
    notes: list[str] = []
    if inputs.starts is None:
        notes.append(getattr(inputs, "starts_note", None) or "the bot's own start rows could not be read: no live-from instant and no period can be derived (unknown, not 'no change')")
    if getattr(inputs, "final_bars_note", None):
        notes.append(inputs.final_bars_note)
    # the arms version: the previous day file's version names the change (and, when it differs, restarts the count today); the first day of the run of
    # day files that carry the CURRENT version is the day the count starts from (a missed evening is not a change of version)
    current_version = ea.arms_version()
    prior_version, version_start = _arms_version_start(_previous_arms_versions(out_dir, day), current_version, day)
    if previous_version is None:
        previous_version = prior_version
    arm_days: dict[dt.date, ea.ArmsDay] = {}
    gm_lots: dict[dt.date, tuple] = {}
    for d in days:
        day_trips = [t for t in all_lots if t.closed_on == d]
        book, book_note = book_for(d, [t.occ_symbol for t in day_trips])
        spots_at = ea.cycle_spots_from_rows(inputs.chain_rows.get(d, ()))
        lots = []
        for t in day_trips:
            path = (lot_paths or {}).get((t.occ_symbol, t.closed_at))
            rows = None if book is None else book.get(t.occ_symbol, [])
            order = inputs.entry_orders.get(getattr(t, "entry_order_id", None))
            lots.append(_arm_lot(t, path, rows, spots_at, order, starts, book_note, paths_unreadable=lot_paths is None))
        gm_lots[d] = tuple(zip(lots, (getattr(t, "entry_order_id", None) for t in day_trips), strict=True))
        stops = dict(inputs.entry_stops or {})
        for t in day_trips:
            order = inputs.entry_orders.get(getattr(t, "entry_order_id", None))
            needed = ((order or {}).get("entry_record") or {}).get("needed") if isinstance((order or {}).get("entry_record"), dict) else None
            known = _number((needed or {}).get("stop_fraction")) if isinstance(needed, dict) else None
            if known is not None:
                stops[t.occ_symbol] = known
        arm_days[d] = ea.build_day(d, lots, settings=settings if d == day and settings_are_current else None, entry_stops=stops, slot_refusals=inputs.slot_refusals.get(d),
                                   cutoff_candidates=None, previous_version=previous_version if d == day else None)
    if day not in arm_days:
        arm_days[day] = ea.build_day(day, [], settings=settings if settings_are_current else None, entry_stops=None, slot_refusals=inputs.slot_refusals.get(day), previous_version=previous_version)
    version = current_version
    today = arm_days[day]
    # clean sessions: not degraded (over the whole era), the host clock READ ok that day (unknown is not clean), and the replay matching the bot
    clean: set[dt.date] = set()
    excluded_notes: list[str] = []
    for d in days:
        state = (inputs.clock_states or {}).get(d)
        word = state.lower() if isinstance(state, str) else ""
        mismatch = [r for r in arm_days[d].rows if r.model_ok is False]
        if d in (inputs.degraded or ()):
            excluded_notes.append(f"{d:%a %d %b}: a degraded session: shown, kept out of the family read.")
        elif word in ("fast", "slow", "suspect"):
            excluded_notes.append(f"{d:%a %d %b}: clock suspect (the host clock read {state}): shown, kept out of the family read.")
        elif word != "ok":
            if d >= ea.FIRST_COUNTED_DAY:
                excluded_notes.append(f"{d:%a %d %b}: the host clock was not measured (no fill with a send time that day, or the ledger could not be read): "
                                      "unknown is not clean, so the session is shown and kept out of the family read.")
        elif mismatch:
            excluded_notes.append(f"{d:%a %d %b}: the replay does not match the bot on {len(mismatch)} lot(s): shown, kept out of the family read.")
        else:
            clean.add(d)
    paired = {arm: [pl for d in days for pl in ea.paired_lots(arm_days[d].rows, arm)] for arm in ea.FAMILY}
    judgements = ea.judge_family(paired, clean_days=clean, first_day=version_start)
    # his target and the record apart from his hand sells
    real = [tgt.real_lot_from(t.closed_at, net=float(t.net), hand_sale=str((t.why_sold or {}).get("reason") or "") == "operator_manual") for t in all_lots]
    target = tgt.target_record(real)
    # the paper changes, each loaded by the first start after it was on disk
    periods = pcs.group_periods(pcs.PAPER_CHANGES, starts)
    try:
        from tbot.config import DEFAULTS

        defaults = dict(DEFAULTS)
    except Exception:
        defaults = {}
    unlisted = pcs.unlisted_findings(settings or {}, defaults=defaults, changed_files=list(changed_files or ()))
    disagree = pcs.dials_disagreements(starts)
    # before and after, one block per period (restart group)
    by_period: list[tuple[pcs.Period, list[ea.ArmLot]]] = []
    flat_lots = [r.lot for d in days for r in arm_days[d].rows if not r.lot.modelled]
    for period in periods:
        end = period.end
        by_period.append((period, [lot for lot in flat_lots if lot.opened_at >= period.start and (end is None or lot.opened_at < end)]))
    responses: list[cr.ChangeResponse] = []
    closes = {d: (float(b[-1][4]) if b else None) for d, b in (inputs.bars or {}).items()}
    period_lots = [lots for _, lots in by_period]
    for i, (period, lots_after) in enumerate(by_period):
        before_lots, before_index = cr.before_period(period_lots, i)
        before_label = None if before_index is None or before_index == i - 1 else "+".join(by_period[before_index][0].ids)
        market = tuple(cr.market_day(d, (inputs.bars or {}).get(d), previous_close=(inputs.previous_close or {}).get(d))
                       for d in sorted({lot.day for lot in lots_after}))
        for change in period.changes:
            paired_effect = cr.paired_effect(lots_after, change, "next")
            responses.append(cr.ChangeResponse(change, cr.period_stats(before_lots), cr.period_stats(lots_after), paired_effect, market,
                                               bool(unlisted) and i == len(by_period) - 1, cr.direction_share(lots_after, closes), before_label))
    # text
    lines: list[str] = list(tgt.render_target_lines(target))
    lines += ["", "The arms for this session:", *ea.render_lines(today)]
    for text in notes + excluded_notes:
        lines.append(text)
    missing = [d for d in days if d != day and not (out_dir / f"{d.isoformat()}.json").is_file()]
    if missing:
        lines.append("Sessions with no day file of its own (recomputed here, so the running table has no hole): " + ", ".join(f"{d:%a %d %b}" for d in missing) + ".")
    lines.append("")
    counted = [d for d in days if d >= ea.FIRST_COUNTED_DAY and d in clean and ea.counted_days(arm_days[d].rows)]
    lines.append(f"Sessions counted in the family read so far: {len(counted)} (from {ea.FIRST_COUNTED_DAY:%a %d %b %Y}, clean sessions with a lot that could be replayed).")
    lines.append("The read of the family (pre-registered: K = 3, two looks, one-sided alpha 0.025 with Holm; sessions before Mon 30 Nov 2026 are in-sample history and never counted):")
    lines += ea.render_judging_lines(judgements)
    for finding in unlisted:
        lines.append(finding)
    change_lines = ["The dated log of the paper changes the table holds (not every paper change: the 20 and 21 Nov joins, D12 and the 26 Nov builds have no row). `live_from` is read from the bot's own start rows, never typed.", ""]
    change_lines += pcs.render_change_log(periods) if periods else ["- No change is dated: no `process start` row of the bot could be read after any change was written (unknown, not 'no change')."]
    change_lines += pcs.pending_lines()                                  # built and not live: PENDING, never a period (no go-live record exists)
    for finding in unlisted + [f"TABLE DISAGREES WITH THE GRADER'S DIALS: {x}" for x in disagree]:
        change_lines.append(finding)
    change_lines.append("")
    change_lines.append("How each change responded (before and after, the paired replay of the previous value where one exists, the market beside it):")
    for resp in responses:
        change_lines += cr.render_change_lines(resp)
    if not responses:
        change_lines.append("- No lot has been traded since any change went live in this record.")
    report_json = {
        "arms": {"version": version, "label_conflict": today.label_conflict, "day": ea.to_json(today)},
        "history": {"sessions": len(days), "counted_sessions": [d.isoformat() for d in counted], "days": {d.isoformat(): ea.to_json(arm_days[d]) for d in days}},
        "judging": _judging_json(judgements),
        "target": tgt.target_json(target),
        "paper_changes": {
            "changes": [{"id": c.id, "kind": c.kind, "summary": c.summary, "entry": c.entry, "commit": c.commit, "written_at": c.written_at.isoformat(),
                         "live_from": (lambda found: None if found is None else {"at": found.at.isoformat(), "source": found.source})(pcs.derive_live_from(c, starts)),
                         "keys": {k: list(v) for k, v in c.keys.items()}, "aim": c.aim, "measure": c.measure,
                         "replayable": c.replay is not None, "pending": bool(c.pending)} for c in pcs.PAPER_CHANGES],
            "periods": [{"ids": list(p.ids), "start": p.start.isoformat(), "end": p.end.isoformat() if p.end else None} for p in periods],
            "unlisted": list(unlisted), "dials_disagreements": list(disagree)},
        "before_after": [{"id": r.change.id, "before": _stats_json(r.before), "after": _stats_json(r.after), "unlisted": r.unlisted,
                          "before_period": r.before_label,
                          "paired": None if r.paired is None else {"replayable": r.paired.replayable, "total": r.paired.total, "lots": r.paired.lots,
                                                                      "why": r.paired.why},
                          "market": [{"day": m.day.isoformat(), "open": m.open_px, "close": m.close, "gap_pct": m.gap_pct,
                                      "close_to_close_pct": m.close_to_close_pct, "open_to_close_pct": m.open_to_close_pct,
                                      "range_pct": m.range_pct, "up_minutes": m.up_minutes} for m in r.market_after]} for r in responses],
        "notes": notes + excluded_notes,
    }
    return ArmsReport(tuple(lines), tuple(change_lines), report_json, tuple(days), version, gm_lots, frozenset(clean))


# ------------------------------------------------------------------------------------------------ the gap-max practice copy (7 Dec 2026)
def _previous_gm_versions(out_dir: Path, day: dt.date, *, key: str = "version", short: str = "gm") -> dict:
    """``{date: version}`` of every EARLIER day file that SAYS its version of the practice copy (the family's ``gap_max.<key>``, or the ``gap_max_versions.<short>`` that the evening
    writes even when its block faulted). A file that cannot be read, a file from before this build and an evening whose block faulted say nothing: they are left out (no
    information, never a change of version)."""
    out: dict = {}
    try:
        names = sorted(out_dir.glob("????-??-??.json"))
    except OSError:
        return out
    for path in names:
        try:
            when = dt.date.fromisoformat(path.stem)
            if when >= day:
                continue
            loaded = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, AttributeError):
            continue
        if not isinstance(loaded, dict):
            continue
        block = loaded.get("gap_max")
        named = loaded.get("gap_max_versions")
        version = block.get(key) if isinstance(block, dict) else None
        if not (isinstance(version, str) and version):
            version = named.get(short) if isinstance(named, dict) else None
        if isinstance(version, str) and version:
            out[when] = version
    return out


def _gap_max_starts(out_dir: Path, day: dt.date) -> tuple[dt.date, dt.date]:
    """``(the day the practice exit's count starts, the day the target family's count starts)``: the first day of the run of day files that carry the CURRENT version of each family.
    A changed constant of one family restarts only that family's count."""
    from tbot.research import gap_max_shadow as gm

    _, gm_start = _arms_version_start(_previous_gm_versions(out_dir, day), gm.gm_version(), day)
    _, tp_start = _arms_version_start(_previous_gm_versions(out_dir, day, key="tp_version", short="tp"), gm.tp_version(), day)
    return gm_start, tp_start


def _counted_days(day: dt.date) -> list[dt.date]:
    """The sessions from the first counted day of the practice copy through ``day`` (the exchange calendar's)."""
    from tbot.research import gap_max_shadow as gm

    out: list[dt.date] = []
    cursor = gm.FIRST_COUNTED_DAY
    while cursor <= day:
        if session_for(cursor) is not None:
            out.append(cursor)
        cursor += dt.timedelta(days=1)
    return out


def _gap_max_inputs(conn, day: dt.date) -> dict:
    """The practice copy's ledger reads (made while the connection is open): the gate's record on each entry order and the fills of the ``long_term`` lots, for the sessions from
    the first counted day through ``day`` (earlier days are history and are not read)."""
    from tbot.research import gap_max_shadow as gm

    rules: dict = {}
    fills: dict = {}
    for d in _counted_days(day):
        rules.update(gm.load_entry_rules(conn, d))
        fills[d] = gm.load_fills(conn, d)
    return {"rules": rules, "fills": fills}


def _gap_max_report(day: dt.date, arms: ArmsReport, inputs: dict, *, data_dir: Path, out_dir: Path, log_path: Path | None = None, previous_close: float | None = None):
    """Section 5e: every lot opened from the first counted day on, replayed with the practice exit and with the target arms (own counts), judged by the pre-registered rule. A lot is read
    on the bars and the parity of the day it was OPENED. One fault is the caller's note."""
    from tbot.research import gap_max_shadow as gm

    if not arms.arm_lots:
        raise RuntimeError("the arms table holds no lot to replay")
    gm_start, tp_start = _gap_max_starts(out_dir, day)
    by_open = gm.group_by_opening_day(arms.arm_lots)
    finals = gm.load_finals(data_dir, day) if by_open else {}
    practice: dict[dt.date, list] = {}
    targets: dict[dt.date, list] = {}
    for d, lots in by_open.items():
        session = session_for(d)
        if session is None or not lots:
            continue
        practice[d], targets[d] = gm.evaluate_day(lots, finals.get(d, ()), gm.load_prior(data_dir, d, session.open), session.open, session.close, inputs["rules"])
    context: dict = {}
    s = session_for(day)
    if log_path is not None and previous_close and s is not None:
        read = gm.read_log_since(log_path, since=s.open - dt.timedelta(minutes=30))
        spots = gm.parse_spot_lines(read.text)
        move = gm.overnight_move(spots, prev_close_at=dt.datetime.combine(day - dt.timedelta(days=1), dt.time(16, 0), tzinfo=ET), prev_close=previous_close, until=s.open,
                                 coverage=read.coverage)
        context["overnight move"] = f"{move.pct:+.2f}%" if move.pct is not None else f"unknown ({move.why})"
    fills = [dict(f, day=d) for d in sorted(inputs["fills"]) if gm.FIRST_COUNTED_DAY <= d <= day for f in inputs["fills"][d]]
    return gm.build_report(practice, clean_days=set(arms.clean_days), first_day=gm_start, version_start=gm_start, tp_version_start=tp_start, targets=targets,
                           fills=fills, context=context, day=day)


def _load_starts(conn, since: dt.datetime) -> list[pcs.StartRow] | None:
    """The bot's own ``process start`` rows with the build each named (E2): ``None`` when the table cannot be read."""
    try:
        out = []
        for row in conn.execute("SELECT at, reason FROM capability_event WHERE reason LIKE ? AND at >= ? ORDER BY at",
                                (er.PROCESS_START_PREFIX + "%", since.astimezone(dt.UTC).isoformat())):
            when = er._aware(row["at"])
            if when is None:
                continue
            named = parse_start_reason(str(row["reason"]))
            out.append(pcs.StartRow(when, named.commit, named.code, named.dry_run))
        return out
    except Exception:
        return None


def _previous_session(day: dt.date) -> dt.date:
    """The trading session before ``day``, from the exchange calendar (Thanksgiving and weekends are the calendar's)."""
    cursor = day - dt.timedelta(days=1)
    for _ in range(14):
        if is_trading_day(cursor):
            return cursor
        cursor -= dt.timedelta(days=1)
    return day - dt.timedelta(days=1)


def _previous_closes(days: Sequence[dt.date], bars: dict, load) -> dict:
    """``{day: the close of the PREVIOUS TRADING SESSION}``. The first build read the previous day of the LIST, which is the previous session only while
    every session had a closed lot. A session that is not in ``bars`` is read through ``load(date)`` (``None`` when it has no bar): unknown, never zero."""
    out: dict = {}
    seen: dict = {}
    for d in days:
        prior = _previous_session(d)
        rows = bars.get(prior) if prior in bars else None
        if prior not in bars:
            if prior not in seen:
                try:
                    seen[prior] = load(prior)
                except Exception:
                    seen[prior] = None
            rows = seen[prior]
        out[d] = float(max(rows, key=lambda b: b[0])[4]) if rows else None
    return out


def _era_capability_events(conn, days: Sequence[dt.date]) -> list:
    """The capability events across the whole era: the review's loader looks a fixed number of days back from the day it is given, so it is asked at
    steps of 20 days (its look-back is 25) and the answers are joined."""
    if not days:
        return []
    out: set = set()
    low, cursor = min(days), max(days)
    while True:
        out.update(er.load_capability_events(conn, cursor))
        if cursor <= low:
            break
        cursor = max(low, cursor - dt.timedelta(days=20))
    return sorted(out)


def _era_degraded_days(era_days: Sequence[dt.date], windows: Sequence, events: Sequence) -> frozenset:
    """The degraded sessions of the WHOLE era (a ledger window, or capability L2 or worse, that leaves under half a session usable). The first build worked
    this out over the 10-session look-back only, so a degraded session further back counted as clean."""
    every = list(windows)
    for d in era_days:
        session = session_for(d)
        if session is not None:
            every += er.bad_level_windows(events, session)
    return frozenset(rr.degraded_session_days(list(era_days), every))


def _previous_arms_versions(out_dir: Path, day: dt.date) -> dict:
    """``{date: arms.version}`` of every EARLIER day file (``None`` for a file that cannot be read or has no ``arms`` key)."""
    out: dict = {}
    try:
        names = sorted(out_dir.glob("????-??-??.json"))
    except OSError:
        return out
    for path in names:
        try:
            when = dt.date.fromisoformat(path.stem)
        except ValueError:
            continue
        if when >= day:
            continue
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            version = (loaded.get("arms") or {}).get("version") if isinstance(loaded, dict) else None
        except (OSError, ValueError, AttributeError):
            version = None
        out[when] = version if isinstance(version, str) and version else None
    return out


def _arms_version_start(versions: dict, current: str, day: dt.date) -> tuple[str | None, dt.date]:
    """``(the previous day file's version, the first day of the run of day files that carry ``current`` and end at the latest earlier file)``. A version
    no earlier file carries starts ``day``; a file with another version (or none) ends the run; a missed evening has no file and does not end it."""
    earlier = sorted(d for d in versions if d < day)
    if not earlier:
        return None, day
    start = day
    for d in reversed(earlier):
        if versions[d] != current:
            break
        start = d
    return versions[earlier[-1]], start


def _arms_inputs(conn, data_dir: Path, days: Sequence[dt.date], degraded_days) -> object:
    """The inputs of the arms table beyond the lots: entry orders, chain rows, the bot's start rows, the bars and each session's previous close.
    Every read is wrapped: a part that cannot be read is said (unknown, not zero)."""
    import types

    entry_orders: dict = {}
    chain_rows: dict = {}
    bars: dict = {}
    notes: list[str] = []
    for d in days:
        try:
            for order in er.load_entry_orders(conn, d):
                entry_orders[str(order["order_id"])] = order
        except Exception as exc:
            notes.append(f"the entry orders of {d} could not be read ({type(exc).__name__}): the entry record is unknown for that day")
        try:
            chain_rows[d] = cs.load_chain_rows(conn, d)
        except Exception as exc:
            chain_rows[d] = []
            notes.append(f"the chain rows of {d} could not be read ({type(exc).__name__}): the stock price at each reading is unknown for that day")
        session = session_for(d)
        try:
            loaded = er.load_final_bars(data_dir / "bars" / f"webull-{d.isoformat()}.jsonl", session=session)
            bars[d] = [(b.ts, b.o, b.hi, b.lo, b.c) for b in loaded.bars] or None
        except Exception:
            bars[d] = None

    def _load_prior(prior_day: dt.date):
        prior_session = session_for(prior_day)
        if prior_session is None:
            return None
        loaded_prior = er.load_final_bars(data_dir / "bars" / f"webull-{prior_day.isoformat()}.jsonl", session=prior_session)
        return [(b.ts, b.o, b.hi, b.lo, b.c) for b in loaded_prior.bars] or None

    previous = _previous_closes(sorted(days), bars, _load_prior)
    starts = _load_starts(conn, dt.datetime.combine(min(days) - dt.timedelta(days=3), dt.time(0, 0), tzinfo=ET)) if days else []
    return types.SimpleNamespace(entry_orders=entry_orders, chain_rows=chain_rows, starts=starts,
                                 starts_note=None if starts is not None else "the bot's start rows could not be read", bars=bars,
                                 previous_close=previous, slot_refusals={}, entry_stops={}, clock_states={d: hcl.day_state(conn, d) for d in days}, degraded=frozenset(degraded_days),
                                 final_bars_note="; ".join(notes) or None)


def _paper_files_changed(starts: Sequence | None) -> list[str]:
    """The files of the paper path that changed since the last LISTED build (the last row of the change table that names a commit), read offline from git
    (``git diff --name-only``, no network, no write): an UNLISTED PAPER CHANGE is printed, never absorbed. The build compared is the one the newest
    non-dry start row names (E2), else the checkout's HEAD. Any failure is an empty list and a stated absence is not claimed: the settings check still runs."""
    import subprocess

    last = next((c.commit for c in reversed(pcs.PAPER_CHANGES) if c.commit), None)
    if last is None:
        return []
    named = next((s.commit for s in reversed(list(starts or ())) if getattr(s, "commit", None) and not getattr(s, "dry_run", False)), None)
    env = {**os.environ, "GIT_CEILING_DIRECTORIES": str(REPO.parent), "GIT_OPTIONAL_LOCKS": "0"}
    try:
        done = subprocess.run(["git", "-C", str(REPO), "diff", "--name-only", f"{last}..{named or 'HEAD'}"], capture_output=True, text=True, env=env,
                              timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return []
    return [line.strip() for line in done.stdout.splitlines() if line.strip()] if done.returncode == 0 else []


def _fair_price(day: dt.date, trips: Sequence | None, settings: dict, data_dir: Path, session, book: dict[str, list[dict]] | None,
                book_note: str | None, out_dir: Path) -> fp.FairPriceDay | None:
    """F12: the day's paper lots against a fair-price null. Never raises (the caller also wraps it)."""
    lots = _day_lots(trips, day)
    try:
        target = float(settings["long_term_take_profit_fraction"])
        stop = float(settings["long_term_stop_fraction"])
    except (KeyError, TypeError, ValueError):
        return None
    flatten_at, flatten_note = _flatten(session)
    notes: list[str] = []
    closes: list[tuple[dt.datetime, float]] = []
    try:
        bars = er.load_final_bars(data_dir / "bars" / f"webull-{day.isoformat()}.jsonl", session=session)
        closes = [(b.ts, b.c) for b in bars.bars]
        if not closes:
            notes.append("No final 1-minute bars are stored for this session: the realised drift is unknown, not zero.")
    except Exception as exc:
        notes.append(f"The stored bars could not be read ({type(exc).__name__}): the realised drift is unknown, not zero.")
    if book_note:
        notes.append(book_note)
    inputs: list[fp.LotInput] = []
    for t in lots:
        rows = None if book is None else book.get(t.occ_symbol, [])
        entry, why = (None, "the option book could not be read") if rows is None else fp.entry_state(
            [fp.EntryRow(r["snapshot_ts"], _number(r.get("bid")), _number(r.get("ask")), _number(r.get("spot")),
                         _number(r.get("quote_age_s")), _flag(r.get("carried")), r.get("source")) for r in rows], t.opened_at)
        inputs.append(fp.LotInput(t.occ_symbol, int(t.quantity), t.opened_at, t.closed_at, float(t.entry_price), float(t.fees),
                                  float(t.net), str((t.why_sold or {}).get("reason") or "") or None, entry, why))
    records: dict[dt.date, dict | None] = {}
    cursor = ps.LONG_TERM_BREAK
    while cursor < day:
        if is_trading_day(cursor):
            try:
                loaded = json.loads((out_dir / f"{cursor.isoformat()}.json").read_text(encoding="utf-8"))
                records[cursor] = loaded if isinstance(loaded, dict) else None
            except (OSError, ValueError):
                records[cursor] = None
        cursor += dt.timedelta(days=1)
    built = fp.build_day(day, inputs, target=target, stop=stop, flatten_at=flatten_at, closes=closes, flatten_note=flatten_note,
                         notes=notes)
    return dataclasses.replace(built, trend=fp.trend_lines(day, records, ps.LONG_TERM_BREAK))


def run_day(day: dt.date, *, clock: dt.datetime, data_dir: Path, out_dir: Path, log_path: Path, propose: bool
            ) -> tuple[int, list[Path]]:
    """Judge one session. Returns ``(exit code, files written)``."""
    ledger_db = data_dir / "tbot.sqlite3"
    if not ledger_db.is_file():
        print(f"ERROR: no ledger at {ledger_db}")
        return EXIT_ERROR, []
    session = session_for(day)
    if session is None or not is_trading_day(day):
        print(f"ERROR: {day} is not a trading day in the exchange calendar")
        return EXIT_ERROR, []
    notes: list[str] = []
    book_root = data_dir / "parquet"
    index = er.book_snapshot_index(book_root, day)
    # a second listing: a compaction that ran during the first read removes parts after it writes the merged book
    again = er.book_snapshot_index(book_root, day)
    if len(again) != len(index):
        notes.append(f"the day's book listing changed while it was read ({len(index)} then {len(again)} snapshots): read again")
        index = er.book_snapshot_index(book_root, day)
    settings, settings_note = er.load_effective_settings(data_dir)
    notes.append(settings_note)
    log_facts = er.scan_log(log_path if log_path.is_file() else None, day)
    conn = er.open_readonly(ledger_db)
    try:
        unreadable: list[str] = []
        try:                                       # the durable record of the bot's starts (None: not readable, so the fallback is said)
            boots: list[dt.datetime] | None = er.load_process_starts(conn, clock - dt.timedelta(days=BOOT_LOOKBACK_DAYS))
        except Exception:
            boots = None
        try:
            history = load_shadow_predictions(conn, end=day)
        except Exception as exc:                           # sqlite3.Error and a schema that is not ours
            history = []
            unreadable.append(f"shadow_prediction ({type(exc).__name__})")
        today_rows = [r for r in history if r.market_date == day]
        finality = rr.day_finality(day=day, now=clock, snapshot_times=[t for t, _ in index], rows=today_rows,
                                   unreadable=unreadable)
        if not finality.final:
            marker = out_dir / MARKER.format(day=day.isoformat())
            _write_atomic(marker, json.dumps({"day": day.isoformat(), "checked_at": clock.astimezone(dt.UTC).isoformat(),
                                              "reasons": list(finality.reasons)}, indent=1) + "\n")
            recorded = (_reconcile_planned(data_dir, clock, settings) + _reconcile_live(data_dir, clock, ledger_db, settings, boots)
                        if propose else [])
            print(f"{day}: {finality.line()}. Nothing was judged or proposed. The next run finishes this day first ({marker}).")
            for line in recorded:
                print(f"  recorded, not judged: {line}")
            return EXIT_NOT_FINAL, [marker]
        review = er.build_review(
            conn, day, now=clock, snapshot_times=[t for t, _ in index], bar_set=None, resolver=None, settings=settings,
            settings_note=settings_note, previous_changes=(),
            trades_by_kind=("trades by kind: not part of the rule review",), notes=notes, log_facts=log_facts,
            round_trips=None)
        sessions = rr.sessions_back(day)
        windows = list(all_degraded_windows(conn))
        ledger_windows = list(windows)
        events = er.load_capability_events(conn, day)
        for d in sessions:
            s = session_for(d)
            if s is not None:
                windows += er.bad_level_windows(events, s)
        practice = rr.window_practice(history, sessions, windows)
        try:
            silence = er.load_desk_silence(conn, day)
        except Exception:
            silence = None
        bars_raw = er.load_macd_bars(conn, day)
        learn = _read_learning_inputs(conn, day, sessions, clock)
        # W3 (27 Nov 2026): the arms table's own reads (entry orders, chain rows, the bot's start rows, the bars) are made HERE, while the connection is open:
        # the first build read them after the ``finally`` below closed it, every one raised ProgrammingError, and the table printed "could not be read" for
        # ever (found on the real ledger of 27 Nov, the same mistake the Kill-3 version read had).
        arms_inputs: object | None = None
        arms_inputs_error: str | None = None
        try:
            era_days = sorted({t.closed_on for t in (learn.trips or ()) if getattr(t, "venue", None) == "webull"
                               and str((t.why_bought or {}).get("strategy") or "") == "long_term" and ps.LONG_TERM_BREAK <= t.closed_on <= day} | {day})
            era_degraded = _era_degraded_days(era_days, ledger_windows, _era_capability_events(conn, era_days))
            arms_inputs = _arms_inputs(conn, data_dir, era_days, era_degraded)
        except Exception as exc:
            arms_inputs_error = f"{type(exc).__name__}: {str(exc)[:160]}"
        gm_inputs: dict | None = None
        gm_inputs_error: str | None = None
        try:
            gm_inputs = _gap_max_inputs(conn, day)
        except Exception as exc:
            gm_inputs_error = f"{type(exc).__name__}: {str(exc)[:160]}"
        # MONEY-FIGURES: long_term's parameter version, for the Kill-3 report. Read HERE: the connection is closed below, and a read on a
        # closed connection is "could not be read" for ever (the review of 25 Nov 2026 found exactly that).
        try:
            kill3_version = er.read_kill3_version(conn)
        except Exception:
            kill3_version = None
        try:
            auto_rows = [dict(r) for r in conn.execute(
                "SELECT id, strategy, key, old_value, new_value, independent_n, applied_at "
                "FROM strategy_parameter_auto_promotion ORDER BY id")]
        except Exception:                                  # a table this ledger lacks is no rows, said below
            auto_rows = []
    finally:
        conn.close()
    bars = [b for b in bars_raw if not any(w.covers(er._aware(b.get("closes_at")) or session.open) for w in windows)]

    events_written: list[str] = []
    if propose:
        seeded = seed_ledger(data_dir, clock)
        if seeded:
            events_written.append(f"seeded {seeded} dated change(s) of 18 to 21 Nov 2026 (retro, by the operator)")
        rows = list(door.read_ledger(data_dir).rows)
        for change in rr.auto_changes(auto_rows):          # the second automatic writer of shadow keys (Q4)
            if ledger.append_change(data_dir, change):
                at = change["proposed_at"]
                ledger.append_event(data_dir, change["change_id"], "planned", at)
                ledger.append_event(data_dir, change["change_id"], "written", at, {"source": "strategy_parameter_auto_promotion"})
                events_written.append(f"{change['change_id']}: recorded from shadow auto-promotion ({change['key']})")
        events_written.extend(_reconcile_planned(data_dir, clock, settings))     # a crash between the plan and the write
        seen_file = out_dir / "settings_seen.json"
        watched = rr.watched_settings(settings)
        try:
            previous = json.loads(seen_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            previous = None
        rows = list(door.read_ledger(data_dir).rows)
        for change in rr.detect_hand_changes(previous, watched, rows, day=day, at=clock):
            if ledger.append_change(data_dir, change):
                ledger.append_event(data_dir, change["change_id"], "planned", clock)
                ledger.append_event(data_dir, change["change_id"], "written", clock, {"found": "settings diff"})
                events_written.append(f"{change['change_id']}: an undocumented change found by the settings diff ({change['key']})")
                for stepped, by in rr.reversals_by_hand(rows, change):      # he rolled a step back by hand: it did not stand
                    ledger.append_event(data_dir, stepped, "reversed", clock, {"by": by, "note": "the settings record shows the "
                                                                              "value it replaced was put back by hand"})
                    events_written.append(f"{stepped}: reversed by hand ({by})")
        _write_atomic(seen_file, json.dumps(watched, indent=1, sort_keys=True, default=str) + "\n")
        rows = list(door.read_ledger(data_dir).rows)
        for cid in rr.stale_proposals(rows, day):
            ledger.append_event(data_dir, cid, "abandoned", clock, {"why": "never applied; superseded by a later run"})
            events_written.append(f"{cid}: abandoned (never applied)")
        # the first start after each write (B1, V-1): `live` is the time of THAT start, never the latest one
        events_written.extend(_reconcile_live(data_dir, clock, ledger_db, settings, boots))
    read = door.read_ledger(data_dir)
    if read.complaint:
        notes.append(read.complaint)
    rows = list(read.rows)
    degraded_days = rr.degraded_session_days(sessions, windows)
    if review.quality.degraded:
        degraded_days = degraded_days | {day}
    verdicts = rr.judge_changes(rows, practice, sessions, day, degraded_days=degraded_days)
    money = rr.judge_money(rows, practice, sessions, day, verdicts, degraded_days=degraded_days)
    if propose:
        # A verdict is written ONCE (fix round, B3): a change that has a terminal verdict is never given a second one, and an
        # `expired` change (outside the look-back) is not written at all. `insufficient` may be followed by one terminal verdict.
        written = {r.change_id: {e.detail.get("verdict") for e in r.events if e.event == "verdict"} for r in rows}
        for cid, v in verdicts.items():
            if v.verdict in ("pending", "not_live", "operator", "auto", "expired"):
                continue
            have_words = written.get(cid, set())
            if have_words & rr.TERMINAL or v.verdict in have_words:
                continue
            ledger.append_event(data_dir, cid, "verdict", clock, {
                "verdict": v.verdict, "note": v.note, "n_before": v.n_before, "n_after": v.n_after,
                "session": v.session.isoformat() if v.session is not None else None})
            events_written.append(f"{cid}: verdict {v.verdict}")
        # The SECOND verdict (22 Nov 2026) is written once too, when its money window has closed: a stored one stands, `pending`,
        # `insufficient` and `expired` are never written. It follows the first verdict of the same change, which is never rewritten.
        for cid, mv in money.items():
            if mv.verdict not in rr.MONEY_TERMINAL or mv.stored or written.get(cid, set()) & rr.MONEY_TERMINAL:
                continue
            ledger.append_event(data_dir, cid, "verdict", clock, mv.detail)
            events_written.append(f"{cid}: money verdict {mv.verdict}")
        rows = list(door.read_ledger(data_dir).rows)

    freeze = pf.read_freeze(data_dir)
    clean_days = tuple(d for d in sessions if d <= day and d not in degraded_days)
    # Fix round 1 (review N8): an unexpected row in a DR-LEARN part must not stop the run. The split list, the trade book and the paper
    # replay are each wrapped; a part that fails gives nothing (no evidence step, no card, no proposal) and the day file says so, with the
    # cause. The day file is still written, so a ledger row written by `_propose` below always has its day file.
    split_results: dict[str, list] = {strategy: [] for strategy in er.SHADOW_STRATEGIES}
    try:
        split_inputs = rr.build_split_inputs(history, clean_days, windows, move_features=learn.move_features,
                                             desk_readings=learn.desk_readings, macd_readings=learn.macd_readings)
    except Exception as exc:
        split_inputs = None
        notes.append(f"the inputs of the fixed split list could not be built ({type(exc).__name__}: {str(exc)[:160]}): no split was "
                     "tested and no evidence step is possible today (unknown, not 'no split passed')")
    for strategy in er.SHADOW_STRATEGIES if split_inputs is not None else ():
        try:
            split_results[strategy] = ps.evaluate_splits(strategy, split_inputs, settings)
        except Exception as exc:
            notes.append(f"the fixed split list of {strategy} could not be evaluated ({type(exc).__name__}: {str(exc)[:160]}): no "
                         "evidence step for it today (unknown, not 'no split passed')")
    today_readings = [b for b in (learn.macd_readings or ()) if str(b.get("day")) == day.isoformat()]
    rsi_today = [float(b["rsi"]) for b in today_readings if isinstance(b.get("rsi"), int | float) and not isinstance(b.get("rsi"), bool)
                 and not er.reading_in_windows(b, windows)]       # a degraded reading is no reach (fix round 1, SHOULD-FIX-2)
    ctx = rr.StepContext(day=day, settings=settings, ledger=rows, verdicts=verdicts, window=sessions, practice=practice,
                         degraded=review.quality.degraded, money=money, degraded_days=frozenset(degraded_days),
                         splits=split_results, freeze=freeze)
    cond_of = {
        "opening_drive": rr.drive_conditions(review.funnels.get("opening_drive"), settings),
        "signal_desk": rr.desk_conditions(review.funnels.get("signal_desk"), silence, settings, rsi_today if learn.macd_readings is not None else None),
        "macd_rsi": rr.macd_conditions(bars, settings),
    }
    strategies: list[rec.StrategyDay] = []
    code_items: list[str] = []
    for strategy in er.SHADOW_STRATEGIES:
        today = practice.get((strategy, day)) or rr.DayPractice(strategy, day, 0, 0, 0.0, 0, 0, 0.0)
        streak = rr.losing_streak(practice, strategy, [d for d in sessions if d <= day], degraded_days=degraded_days)
        marker = rr.worst_group(strategy, [r for r in history if r.market_date in streak], windows) if streak else None
        decision = rr.decide(strategy, today=today, conditions=cond_of[strategy], ctx=ctx, marker=marker)
        change_id = None
        if isinstance(decision, rr.StepProposal):
            if propose:
                change_id = _propose(data_dir, day, clock, decision, rows)
        else:
            code_items.extend(decision.code_items)
        code_items.extend(rr.widen_items(strategy, split_results[strategy]))      # a dial at its end: his word, whatever the day decided
        lock = rr.profit_lock(practice, strategy, [d for d in sessions if d <= day], degraded_days=degraded_days)
        why = rec.why_facts(strategy, review=review, settings=settings, bars_today=today_readings,
                            rows_today=[r for r in history if r.market_date == day])
        strategies.append(rec.StrategyDay(
            strategy, today, tuple(cond_of[strategy]), decision, change_id, rec.default_window(practice, strategy, sessions), lock,
            lock.sample, tuple(split_results[strategy]), why, learn.eligibility.get(strategy), freeze.entry(strategy),
            freeze.reason_for(strategy)))
    paper = tuple(er.paper_lines(review.paper_closed, review.funnels.get("long_term"), unreadable="trade_postmortem" in review.failed_reads))
    # MONEY-FIGURES (25 Nov 2026): the Kill-3 report, from the SAME function the end-of-day review calls, so the words are one text.
    # A report: it stops nothing and nothing below reads it. Wrapped like the other paper sections: a failure is a note.
    try:
        kill3 = tuple(er.kill3_lines(learn.trips, day, version=kill3_version))
    except Exception as exc:
        kill3 = ()
        notes.append(f"the Kill-3 report could not be built ({type(exc).__name__}: {str(exc)[:160]}): no line is printed (unknown, not "
                     "'no lot')")
    try:
        book = tb.build_cards(day, trips=learn.trips, postmortems=learn.postmortems, lot_paths=learn.lot_paths, rows=review.day_rows,
                              features=learn.decision_features, macd_bars=today_readings, desk_readings=learn.desk_readings,
                              long_term_features=learn.lt_features, settings=settings, windows=windows,
                              entry_records=review.entry_records)
    except Exception as exc:
        book = None
        notes.append(f"the trade book could not be built ({type(exc).__name__}: {str(exc)[:160]}): no card is listed (unknown, not 'no "
                     "trade')")
    # F12: the day's paper lots against a modelled fair-price null. Wrapped like the trade book: a failure is a note, never a failed record.
    day_lots = _day_lots(learn.trips, day)
    book_rows, book_note = _read_lot_book(book_root, day, [t.occ_symbol for t in day_lots]) if day_lots else ({}, None)
    try:
        fair = _fair_price(day, learn.trips, settings, data_dir, session, book_rows, book_note, out_dir)
        if fair is None and learn.trips is not None:
            notes.append("the fair-price null was not built: the stop or target setting could not be read (unknown, not zero)")
    except Exception as exc:
        fair = None
        notes.append(f"the fair-price null could not be built ({type(exc).__name__}: {str(exc)[:160]}): no line is printed (unknown, not "
                     "'no lot')")
    # W3 (27 Nov 2026): F14's 15%-against-20% table is replaced by the evening arms table (every arm through the live exit function, the baseline read
    # from the rules in force at each lot's entry, his target and the rules-only record, the judging read and the paper changes). Wrapped like the null.
    pair = None
    arms: ArmsReport | None = None
    try:
        if arms_inputs is None:
            raise RuntimeError(f"the arms table's inputs could not be read ({arms_inputs_error})")
        arms_inputs.degraded = frozenset(arms_inputs.degraded) | frozenset(degraded_days)
        arms = _arms_report(day, trips=learn.trips, lot_paths=learn.lot_paths, settings=settings, data_dir=data_dir, out_dir=out_dir,
                            book_for=lambda d, occs: _read_lot_book(book_root, d, occs) if occs else ({}, None), inputs=arms_inputs,
                            changed_files=_paper_files_changed(arms_inputs.starts), settings_are_current=clock.astimezone(ET).date() == day)
        if learn.trips is None:
            notes.append("the round trips could not be read: the arms table has no lot (unknown, not 'no lot')")
    except Exception as exc:
        arms = None
        notes.append(f"the arms table could not be built ({type(exc).__name__}: {str(exc)[:160]}): no line is printed (unknown, not 'no lot')")
    # The gap-max practice copy (7 Dec 2026): its own guarded block. A fault is one note and the day file is still written.
    gap_max = None
    gap_max_versions = None
    try:                                          # the versions are written even when the block below faults: a faulted evening still says which rule it ran under
        from tbot.research import gap_max_shadow as _gm_names

        gap_max_versions = {"gm": _gm_names.gm_version(), "tp": _gm_names.tp_version()}
    except Exception:
        gap_max_versions = None
    try:
        if arms is None or gm_inputs is None:
            raise RuntimeError(f"the inputs are not there ({gm_inputs_error or 'the arms table was not built'})")
        gap_max = _gap_max_report(day, arms, gm_inputs, data_dir=data_dir, out_dir=out_dir, log_path=log_path,
                                  previous_close=((getattr(arms_inputs, "previous_close", None) or {}).get(day)))
    except Exception as exc:
        gap_max = None
        notes.append(f"the gap-max practice copy could not be built ({type(exc).__name__}: {str(exc)[:160]}): no line is printed (unknown, not 'no change')")
    paper_notes: list[str] = []
    lots = []
    break_days = [d for d in sessions if d >= ps.LONG_TERM_BREAK and d <= day]
    try:
        lots = _long_term_lots(learn.trips, learn.lot_paths, day) if learn.trips is not None else []
        paper_results = tuple(ps.evaluate_long_term(lots, settings, break_days)) if learn.trips is not None else ()
        proposals = tuple(rr.paper_proposals(day, paper_results, lots=len(ps.lot_windows(lots)), sessions=len(break_days)))
    except Exception as exc:
        paper_results, proposals = (), ()
        paper_notes.append(f"the long_term replay could not be computed ({type(exc).__name__}: {str(exc)[:160]}): no paper proposal "
                           "today (unknown, not 'no evidence')")
    paper_notes.extend(rec.long_term_why(review, rec.why_facts("long_term", review=review, settings=settings)))
    if learn.trips is None:
        paper_notes.append("the round trips could not be read: no paper proposal was computed (unknown, not zero)")
    elif not lots:
        paper_notes.append(f"no closed `long_term` lot since the same-day regime began ({ps.LONG_TERM_BREAK:%d %b %Y}): nothing to replay")
    paper_notes.extend(learn.notes)
    freeze_lines = tuple(rec.freeze_lines(freeze, learn.eligibility, settings))
    record = rec.DayRecord(
        day=day, generated_at=clock, finality=finality, quality_text=review.quality.excluded_text if not review.quality.degraded
        else "; ".join(review.quality.reasons), sessions=tuple(sessions), strategies=tuple(strategies), ledger=tuple(rows),
        verdicts=verdicts, paper_lines=paper, notes=tuple(notes), week=tuple(_week_lines(day, practice, rows, verdicts, money)),
        events_written=tuple(events_written), code_items=tuple(dict.fromkeys(code_items)), money=money, book=book,
        paper_results=paper_results, paper_proposals=proposals, paper_notes=tuple(paper_notes), freeze_lines=freeze_lines,
        splits_k=sum(ps.splits_tested(r) for r in split_results.values()), fair_price=fair, stop_pair=pair, arms=arms, gap_max=gap_max, gap_max_versions=gap_max_versions, kill3_lines=kill3)
    md = out_dir / f"{day.isoformat()}.md"
    js = out_dir / f"{day.isoformat()}.json"
    _write_atomic(md, rec.render_markdown(record))
    _write_atomic(js, json.dumps(rec.record_json(record), indent=1, default=str) + "\n")
    marker_file = out_dir / MARKER.format(day=day.isoformat())
    with contextlib.suppress(OSError):
        marker_file.unlink()
    return EXIT_OK, [md, js]


def _propose(data_dir: Path, day: dt.date, clock: dt.datetime, step: rr.StepProposal, rows: Sequence[door.LedgerRow]) -> str:
    """Write the change row BEFORE any change. Idempotent: the same step on the same day reuses its row; another step of the
    strategy that is still only `proposed` is abandoned first."""
    iso = day.isoformat()
    same_day = [r for r in rows if r.strategy == step.strategy and r.kind == "setting" and r.day == iso]
    for r in same_day:
        if r.state == "proposed" and (r.key != step.key or r.new != step.new):
            ledger.append_event(data_dir, r.change_id, "abandoned", clock, {"why": "another step proposed by a later run of the day"})
    for r in same_day:
        if r.key == step.key and r.new == step.new and r.old == step.old and r.state in ("proposed", "planned", "written", "live"):
            return r.change_id
    existing = {r.change_id: r for r in rows}
    cid = ledger.new_change_id(iso, step.strategy, step.key, existing)
    ledger.append_change(data_dir, {
        "change_id": cid, "kind": "setting", "strategy": step.strategy, "key": step.key, "old": step.old, "new": step.new,
        "intent": step.intent, "looser_sign": step.looser_sign, "looser_sign_cite": step.cite, "condition": step.condition,
        "reason": step.reason, "expected_effect": step.expected_effect, "check_after_sessions": 1, "rollback": step.rollback,
        "evidence": step.evidence, "proposed_at": clock, "by": "daily_rule_review", "day": iso})
    return cid


def _marked_days(out_dir: Path) -> list[dt.date]:
    days = []
    for p in sorted(out_dir.glob("not_final-*.json")):
        with contextlib.suppress(ValueError):
            days.append(dt.date.fromisoformat(p.stem.removeprefix("not_final-")))
    return days


def main(argv: Sequence[str] | None = None, *, now: dt.datetime | None = None) -> int:
    parser = argparse.ArgumentParser(description="The daily rule review: read-only on the bot's data; writes the data folder.")
    parser.add_argument("--date", help="Eastern session date, YYYY-MM-DD (default: the last closed session)")
    parser.add_argument("--data-dir", default=None, help="the bot's data folder (default: the configured one); opened read-only")
    parser.add_argument("--out-dir", default=None, help="where the day files and markers go (default: <data-dir>/rules-daily)")
    parser.add_argument("--log", default=str(REPO / "logs" / "tbot.err.log"), help="the bot's own log, read once")
    parser.add_argument("--no-propose", action="store_true",
                        help="write the day record only: no seed, no ledger row, no event (a look, not a run)")
    parser.add_argument("--export-to", default=None, metavar="DIR",
                        help="also copy the day files and the ledger into DIR (the repo's docs/rules-daily), after the run")
    args = parser.parse_args(argv)

    clock = now or dt.datetime.now(ET)
    why = er.refusal(clock)
    if why is not None:
        print(f"REFUSED: {why}. Nothing was read or written. Run it after the close.")
        return EXIT_REFUSED
    try:
        target = dt.date.fromisoformat(args.date) if args.date else er.last_closed_session(clock)
    except ValueError as exc:
        print(f"ERROR: {exc}")
        return EXIT_ERROR
    with contextlib.suppress(OSError, AttributeError):
        os.setpriority(os.PRIO_PROCESS, 0, NICE)
    data_dir = Path(args.data_dir).expanduser() if args.data_dir else _default_data_dir()
    out_dir = Path(args.out_dir).expanduser() if args.out_dir else data_dir / "rules-daily"
    log_path = Path(args.log).expanduser()
    owed = sorted({*(d for d in _marked_days(out_dir) if d < target), target})
    code = EXIT_OK
    written: list[Path] = []
    for day in owed:
        rc, files = run_day(day, clock=clock, data_dir=data_dir, out_dir=out_dir, log_path=log_path, propose=not args.no_propose)
        written += files
        if rc == EXIT_ERROR:
            return rc
        if rc == EXIT_NOT_FINAL:
            code = EXIT_NOT_FINAL
    for path in written:
        print(path)
    if args.export_to:
        dest = Path(args.export_to).expanduser()
        for path in written:
            if path.suffix in (".md", ".json") and not path.name.startswith("not_final"):
                _write_atomic(dest / path.name, path.read_text(encoding="utf-8"))
        copied = ledger.export_copy(data_dir, dest / "ledger.jsonl")
        freeze_file = pf.freeze_path(data_dir)
        if freeze_file.is_file():                          # the freeze travels with the day files (DR-LEARN): a copy, never the original
            _write_atomic(dest / pf.FREEZE_NAME, freeze_file.read_text(encoding="utf-8"))
        print(f"copied the day files and {copied} ledger line(s){' and the freeze file' if freeze_file.is_file() else ''} into {dest}; "
              "commit them when he says so")
    return code


if __name__ == "__main__":
    raise SystemExit(main())
