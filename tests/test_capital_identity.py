"""The capital ledger must change nothing while it holds no events (CAPITAL-CORE).

``docs/audit/research/capital-ledger.md`` section 4.9. The claim that lets
``capital_events_enabled`` ship ON: with zero ``capital_event`` rows, or with the
switch off, every figure and every order decision is exactly what it was.

**How the claim is proved, and why it can be believed.** Two files were produced
by the UNCHANGED code, in the first commit of this group, before a line of
``src`` was edited:

* ``tests/fixtures/ledger_fills_2026-10-03.json`` -- the 93 fill rows of the
  live ledger (occ, qty, price, fees, spread, filled_at, idempotency key, venue,
  spread_estimated), exported from a SQLite backup-API copy taken from a
  ``mode=ro`` source. Nothing in it names a person or an account.
* ``tests/fixtures/capital_identity_golden.json`` -- what the old code computed
  from those rows: the book at each of the ten close dates, the float and
  losing-streak readings, the proposer's cap, and the verdict (passed and reason
  text) of all eighteen rules over a grid of intents.

The test replays the fixture with the code under test and demands the same JSON,
byte for byte. The verifier regenerates the golden at the merge base
(``python tests/test_capital_identity.py --write PATH`` with the base checkout's
``src`` on the path) and diffs it, to prove it came from the old code.

Nothing in :func:`build_golden` uses a name that did not exist when it was
generated: it is a pure function of the fixture and of APIs the old code had.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import json
import sys
from pathlib import Path

import pytest

FIXTURES = Path(__file__).parent / "fixtures"
FILLS = FIXTURES / "ledger_fills_2026-10-03.json"
GOLDEN = FIXTURES / "capital_identity_golden.json"

ASKS = [round(0.50 + 0.05 * i, 2) for i in range(51)]      # 0.50 .. 3.00
HELD_LOTS = (0, 1, 2)


def fixture_rows() -> list:
    """The 93 recorded fills, as ``rebuild_portfolio`` is handed them."""
    from tbot.broker.base import VENUE_UNKNOWN, Fill

    out = []
    for i, r in enumerate(json.loads(FILLS.read_text())):
        out.append((
            f"fixture-order-{i}", r["idempotency_key"],
            Fill(occ_symbol=r["occ"], quantity=int(r["qty"]),
                 price=float(r["price"]), fees=float(r["fees"]),
                 filled_at=dt.datetime.fromisoformat(r["filled_at"]),
                 spread_at_fill=r["spread"], repriced_estimate=None,
                 venue=r["venue"] or VENUE_UNKNOWN,
                 spread_estimated=bool(r["spread_estimated"]))))
    return out


def config() -> dict:
    from tbot.config import load_config
    from tests.legacy_caps import LEGACY_CAPS
    from tests.legacy_cost_gate import LEGACY_COST_GATE
    from tests.legacy_friday import LEGACY_FRIDAY

    # The golden was produced by the code as it stood at the merge base, whose R6 was ten times
    # friction. The claim under test is that capital events move nothing, not what R6 says, so the
    # rule grid is judged at the gate the golden was made under (the operator's 2026-10-05
    # override changed the shipped gate; tests/test_quick_profit_cost_gate.py covers that one).
    #
    # And at the position share it was made under: R2's cap is a figure in the golden
    # (``affordable_cap`` 233.73 on a $934.92 float, 172.27 on $689.08), and the shipped share
    # became 0.40 on 13 Oct 2026, paper only. tests/legacy_caps.py;
    # tests/test_the_operator_caps.py covers what ships.
    #
    # And at the $250 per-contract cap, the 15-trade day and the 45-day window it was made under:
    # R2's per-position cap is in the golden too, and FRIDAY-MODE (19 Oct 2026) took the paper cap
    # to $1,500. tests/legacy_friday.py; tests/test_friday_mode_capital.py covers what ships.
    cfg = load_config(env={}) | LEGACY_COST_GATE | LEGACY_CAPS | LEGACY_FRIDAY
    cfg["capital"] = 1000.0
    return cfg


def close_dates(rows: list) -> list[dt.date]:
    """The Eastern dates on which the ledger closed a position, oldest first."""
    from tbot.compute.timeto import market_date

    return sorted({market_date(f.filled_at) for _o, _k, f in rows if f.quantity < 0})


def _jsonable(value):
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: _jsonable(getattr(value, f.name))
                for f in dataclasses.fields(value)}
    if isinstance(value, dict):
        return {str(k.isoformat() if isinstance(k, (dt.date, dt.datetime)) else k):
                _jsonable(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, (dt.date, dt.datetime)):
        return value.isoformat()
    return value


def book_fingerprint(pf) -> dict:
    """Every figure a decision reads off a book, and the exclusion record."""
    book = pf.book
    exclusion = _jsonable(pf.mandate_exclusion)
    exclusion.pop("as_of", None)
    return {
        "cash": book.cash,
        "reserve": book.reserve,
        "float": pf.float_amount,
        "float_cash": pf.float_cash,
        "float_equity": pf.float_equity(None),
        "equity": pf.equity(None),
        "realised_pnl": book.realised_pnl,
        "fees_paid": book.fees_paid,
        "realised_by_day": _jsonable(dict(book.realised_by_day)),
        "fees_by_day": _jsonable(dict(book.fees_by_day)),
        "friction_by_day": _jsonable(dict(book.friction_by_day)),
        "positions": {occ: _jsonable(pos) for occ, pos in sorted(book.positions.items())},
        "mandate_exclusion": exclusion,
        "real_desk": pf.real_desk,
    }


def _account(pf, held_lots: int, ask: float):
    """The AccountState the engine builds, with the held cost set for the grid."""
    from tbot.compute.timeto import market_date  # noqa: F401  (documentation)
    from tbot.risk.order import AccountState

    cash = pf.float_cash
    equity = pf.float_equity(None)
    held = ({} if held_lots == 0
            else {"TSLA260918C00380000": held_lots * ask * 100.0})
    last_day = max(pf.book.friction_by_day, default=None)
    return AccountState(
        equity=equity, cash=cash, buying_power=max(cash, 0.0),
        account_type="margin",
        friction_spent_today=pf.friction_spent(last_day) if last_day else 0.0,
        open_positions=len(pf.open_positions),
        maintenance_excess=equity, held_cost_by_occ=held)


def rule_grid(pf, table: list[str]) -> dict:
    """Verdict (rule, passed, reason text) of all eighteen rules over the grid.

    Each distinct verdict string is stored once in ``table`` and a case is the
    list of its indexes, so the golden stays small enough to read in a diff.
    """
    from tbot.risk.rules import RULES, RuleContext, evaluate
    from tests.test_risk_rules import ASOF, TRADING_TS, quote, single_leg

    cfg = config()
    index: dict[str, int] = {}
    cases: dict[str, list[int]] = {}
    for held_lots in HELD_LOTS:
        for ask in ASKS:
            q = quote(bid=round(ask * 0.97, 2), ask=ask, last=ask)
            intent = single_leg(quote=q, limit_price=ask, quantity=1)
            ctx = RuleContext(account=_account(pf, held_lots, ask), config=cfg,
                              now=TRADING_TS, asof=ASOF)
            # The eighteen rules this golden was recorded with. Rule 19 (the model
            # may only lower, LLM-JEV) is switched off by default and is a different
            # question -- whether capital events move a decision -- so it is not part
            # of this identity; it has its own tests (tests/test_jev_hook.py). R20 and
            # R21 (LONG-TERM, 27-28 Oct 2026) are the long-term strategy's own daily-fire
            # cap and capital envelope: a no-op for every intent in this grid (none
            # carries meta["strategy"] == LONG_TERM), a different question again, and
            # the golden predates both -- including them would move every case's
            # verdict list for a reason that has nothing to do with capital events.
            # R22 (LONG-TERM-ONE-SIDE, wave 3, 21 Nov 2026) is the same kind of rule and is
            # excluded for the same reason: a no-op for this untagged grid, and newer than the
            # golden. Do not re-record the golden for it.
            # R23 (LONG-TERM-FIRST-ENTRY, 27 Nov 2026) is the same kind of rule and is excluded for the same reason: a no-op for this
            # untagged grid, and newer than the golden. Do not re-record the golden for it.
            _excluded_names = ("r20_long_term_daily_limits", "r21_long_term_capital_envelope",
                               "r22_long_term_one_side", "r23_long_term_first_entry")
            eighteen = [r for r in RULES
                        if getattr(r, "rule_code", None) != "R19"
                        and r.__name__ not in _excluded_names]
            decision = evaluate(intent, ctx, rules=eighteen)
            assert len(decision.verdicts) == len(eighteen) == 18
            ids = []
            for v in decision.verdicts:
                text = f"{v.rule}|{int(v.passed)}|{v.detail}"
                if text not in index:
                    index[text] = len(table)
                    table.append(text)
                ids.append(index[text])
            cases[f"held{held_lots}:ask{ask:.2f}"] = ids
    return cases


def readings(pf) -> dict:
    from tbot.app import affordable_cap
    from tbot.risk.drawdown import float_state
    from tbot.risk.losing_streak import losing_streak

    cfg = config()
    return {
        "float_state": float_state(pf, cfg, None).as_json(),
        "losing_streak": losing_streak(pf, cfg).as_json(),
        "affordable_cap": affordable_cap(cfg, pf, None),
    }


def _conn(tmp_path):
    from tbot.storage.db import connect, migrate

    conn = connect(tmp_path / "identity.sqlite3")
    migrate(conn)
    return conn


def replay(conn, rows):
    from tbot.storage.trades import rebuild_portfolio

    return rebuild_portfolio(conn, 1000.0, fills=rows,
                             as_of=dt.datetime(2026, 10, 3, tzinfo=dt.UTC))


def build_golden(conn) -> dict:
    """The whole golden: a pure function of the fixture and the code under test."""
    from tbot.compute.timeto import market_date

    rows = fixture_rows()
    dates = close_dates(rows)
    assert len(dates) == 10, dates
    table: list[str] = []
    books = {}
    for day in dates:
        prefix = [r for r in rows if market_date(r[2].filled_at) <= day]
        pf = replay(conn, prefix)
        books[day.isoformat()] = {
            "book": book_fingerprint(pf),
            "readings": readings(pf),
            "rules": rule_grid(pf, table),
        }
    whole = replay(conn, rows)
    return {"close_dates": [d.isoformat() for d in dates],
            "verdicts": table,
            "books": books,
            "final": {"book": book_fingerprint(whole), "readings": readings(whole)}}


def dump(payload: dict) -> str:
    return json.dumps(payload, sort_keys=True, separators=(",", ":")) + "\n"


def first_difference(a, b, path: str = "") -> str | None:
    """Where two parsed golden trees first disagree, for a failure message."""
    if type(a) is not type(b):
        return f"{path}: {type(a).__name__} vs {type(b).__name__}"
    if isinstance(a, dict):
        for key in sorted(set(a) | set(b)):
            if key not in a or key not in b:
                return f"{path}/{key}: present in only one"
            found = first_difference(a[key], b[key], f"{path}/{key}")
            if found:
                return found
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f"{path}: length {len(a)} vs {len(b)}"
        for i, (x, y) in enumerate(zip(a, b, strict=True)):
            found = first_difference(x, y, f"{path}[{i}]")
            if found:
                return found
        return None
    return None if a == b else f"{path}: {a!r} vs {b!r}"


# ------------------------------------------------------------------- the tests
def test_zero_capital_events_changed_a_figure_or_a_decision(tmp_path):
    """The identity property: the fixture replays to the old code's JSON, byte for byte."""
    conn = _conn(tmp_path)
    fresh = dump(build_golden(conn))
    golden = GOLDEN.read_text()
    if fresh != golden:
        where = first_difference(json.loads(golden), json.loads(fresh))
        pytest.fail("a figure or a rule verdict moved with zero capital events; "
                    f"first difference at {where}")


def test_the_recorded_ledger_no_longer_replays_to_the_cent(tmp_path):
    """864.19 / 175.11 / 689.08, and the cap and mandate shifts read off them."""
    conn = _conn(tmp_path)
    pf = replay(conn, fixture_rows())
    assert round(pf.cash, 2) == 864.19
    assert round(pf.reserve, 2) == 175.11
    assert round(pf.float_equity(None), 2) == 689.08
    assert pf.float_amount == 1000.0
    from tbot.app import affordable_cap

    assert round(affordable_cap(config(), pf, None), 2) == 172.27
    ex = pf.mandate_exclusion
    assert (ex.shift_cash, ex.shift_reserve, ex.shift_float_equity) == (65.08, 65.08, 0.0)
    assert pf.real_desk is True


def _quiet_app(sub: Path, **env):
    import tbot.app as app_mod

    app = app_mod.build({"TBOT_DATA_DIR": str(sub), "TBOT_DRY_RUN": "true", **env})
    app.engine.fetch_chain = lambda now: None
    app.engine.fetch_news = lambda now: []
    app.engine.marks = lambda: {}
    app.engine.reconciled = True
    app.quote_reader = None
    app.spot_rotation = None
    if app.dashboard is not None:
        app.dashboard.regime_reader = None
    return app


def test_capital_events_switched_off_still_moved_the_book(tmp_path):
    """Off means off: the table is on disk, and the book is the event-free book.

    The recorded fills plus a deposit, a release and a withdrawal sit in the
    ledger; with ``capital_events_enabled`` false the booted book is exactly the
    golden's (the code before any capital event existed), and neither the boot
    replay nor the live pickup applies a thing.
    """
    from tbot.storage.capital import record_capital_events
    from tests._capital_cli_support import seed_fixture_fills
    from tests._capital_support import SUNDAY_NOON, stored_event

    golden = json.loads(GOLDEN.read_text())["final"]["book"]
    seed = _quiet_app(tmp_path)
    seed_fixture_fills(seed.conn)
    record_capital_events(seed.conn, [
        stored_event(kind="deposit", cents=13582, recorded_at=SUNDAY_NOON),
        stored_event(kind="reserve_release", cents=17511, recorded_at=SUNDAY_NOON),
        stored_event(kind="withdrawal", cents=5000, recorded_at=SUNDAY_NOON)])
    seed.close()

    off = _quiet_app(tmp_path, TBOT_CAPITAL_EVENTS_ENABLED="false")
    try:
        assert off.config["capital_events_enabled"] is False
        assert book_fingerprint(off.engine.portfolio) == golden, (
            "the switch is off and the book still moved")
        off._apply_capital_events(dt.datetime(2026, 10, 4, 17, 0, tzinfo=dt.UTC))
        assert book_fingerprint(off.engine.portfolio) == golden, (
            "the live pickup applied an event with the switch off")
        assert off.engine.portfolio.book.capital == ()
    finally:
        off.close()

    on = _quiet_app(tmp_path)
    try:
        assert on.config["capital_events_enabled"] is True
        assert book_fingerprint(on.engine.portfolio) != golden, "the switch on applied nothing"
        assert on.engine.portfolio.float_amount == pytest.approx(1000.0 + 135.82 + 175.11 - 50.0)
    finally:
        on.close()


def _r2_verdict(app):
    """What R2 says about a one-contract order on a $1,000 account, off THIS app's config.

    An idle ``run_once`` never proposes an order, so the loop alone cannot show that
    an empty capital table leaves the sizing rules as they were. R2 is where the
    "capital record unknown" hold is read: ask it directly, with the engine's own
    configuration object (the hold travels in it).
    """
    from tbot.risk.order import AccountState
    from tbot.risk.rules import RuleContext, r2_max_position
    from tests.test_risk_rules import ASOF, TRADING_TS, quote, single_leg

    account = AccountState(equity=1000.0, cash=1000.0, buying_power=1000.0,
                           held_cost_by_occ={})
    ctx = RuleContext(account=account, config=app.engine.config, now=TRADING_TS, asof=ASOF)
    verdict = r2_max_position(single_leg(quote=quote(), limit_price=1.42, quantity=1), ctx)
    return verdict.passed, verdict.detail


def test_the_loop_is_identical_with_the_capital_ledger_on_and_off(tmp_path):
    """Requirement zero, run for real: with an empty table the switch changes nothing.

    Several real ``run_once`` cycles on the recorded fills, switch on against
    switch off: the same cycle summaries, the same levels, and the same book, field
    for field. Only a row in the table can make the two differ -- and then it must:
    the SAME running application is handed a deposit afterwards, and the switch on
    picks it up on its next cycle (once) while the switch off does not move at all.

    Two defects this used to let through, because four idle cycles never reach the
    sizing rules and never see a row: an EMPTY capital table marking the sizing base
    unknown (R2 then refuses every entry, and the identity claim is false), and the
    live pickup being deleted from the loop (switch on and switch off look the same
    until a row exists).
    """
    from tbot.storage.capital import record_capital_events
    from tests._capital_cli_support import seed_fixture_fills
    from tests._capital_support import SUNDAY_NOON, stored_event

    runs = {}
    for label, flag in (("on", "true"), ("off", "false")):
        sub = tmp_path / label
        sub.mkdir()
        seeder = _quiet_app(sub)
        seed_fixture_fills(seeder.conn)
        seeder.close()
        app = _quiet_app(sub, TBOT_CAPITAL_EVENTS_ENABLED=flag)
        try:
            # An empty table is KNOWN to be empty: nothing is unknown, and R2 sizes as before.
            assert "capital_record_unknown" not in app.config, (
                "an empty capital table was booted as an unreadable one")
            r2_empty = _r2_verdict(app)
            assert r2_empty[0], r2_empty
            summaries = []
            for i in range(4):
                at = dt.datetime(2026, 10, 4, 17, 0, tzinfo=dt.UTC) + i * dt.timedelta(minutes=1)
                result = app.run_once(at)
                summaries.append((str(app.engine.ladder.level), result.summary()))
            assert "capital_record_unknown" not in app.config
            idle = book_fingerprint(app.engine.portfolio)
            capital_idle = app.engine.portfolio.book.capital

            # Now a row exists. Same process, two more cycles.
            record_capital_events(app.conn, [stored_event(
                kind="deposit", cents=13582, recorded_at=SUNDAY_NOON)])
            for i in range(4, 6):
                at = dt.datetime(2026, 10, 4, 17, 0, tzinfo=dt.UTC) + i * dt.timedelta(minutes=1)
                app.run_once(at)
            runs[label] = {
                "summaries": summaries, "idle": idle, "capital_idle": capital_idle,
                "r2": r2_empty, "after": book_fingerprint(app.engine.portfolio),
                "keys": [c.event_key for c in app.engine.portfolio.book.capital],
                "cash": app.engine.portfolio.cash, "float": app.engine.portfolio.float_amount,
            }
        finally:
            app.close()
    assert runs["on"]["summaries"] == runs["off"]["summaries"]
    assert runs["on"]["idle"] == runs["off"]["idle"]
    assert runs["on"]["capital_idle"] == runs["off"]["capital_idle"] == ()
    assert runs["on"]["r2"] == runs["off"]["r2"]

    # Off means off: the row is in the table and the book did not move.
    assert runs["off"]["after"] == runs["off"]["idle"] and runs["off"]["keys"] == []
    # On means on: the running application took the deposit in, exactly once.
    assert len(runs["on"]["keys"]) == 1, runs["on"]["keys"]
    assert runs["on"]["cash"] == pytest.approx(runs["off"]["cash"] + 135.82), (
        "the switch is on and the loop never picked the recorded deposit up")
    assert runs["on"]["float"] == pytest.approx(runs["off"]["float"] + 135.82)


def test_the_capital_events_switch_ships_on_as_a_new_key():
    """ON by default, through a NEW key (a settings row seeded from an older default
    outranks a changed default), with a one-line rollback."""
    from tbot.config import DEFAULTS, load_config
    from tbot.storage.config_table import validate_overlay

    assert DEFAULTS["capital_events_enabled"] is True
    assert load_config(env={})["capital_events_enabled"] is True
    assert load_config(env={"TBOT_CAPITAL_EVENTS_ENABLED": "false"})[
        "capital_events_enabled"] is False
    accepted, complaints = validate_overlay({"capital_events_enabled": False}, DEFAULTS)
    assert accepted == {"capital_events_enabled": False} and not complaints


if __name__ == "__main__":                              # pragma: no cover
    # `python tests/test_capital_identity.py --write PATH`: how the golden is made.
    # Run with the checkout under test first on sys.path; the verifier runs it at
    # the merge base and diffs the output against the committed golden.
    import tempfile

    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "src"), str(root)]
    if len(sys.argv) != 3 or sys.argv[1] != "--write":
        raise SystemExit("usage: test_capital_identity.py --write PATH")
    out = Path(sys.argv[2])
    if out.exists():
        raise SystemExit(f"{out} already exists; refusing to overwrite")
    with tempfile.TemporaryDirectory() as tmp:
        out.write_text(dump(build_golden(_conn(Path(tmp)))))
    print(f"wrote {out}")
