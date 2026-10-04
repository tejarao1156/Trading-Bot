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

    cfg = load_config(env={})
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
            decision = evaluate(intent, ctx)
            assert len(decision.verdicts) == len(RULES) == 18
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
