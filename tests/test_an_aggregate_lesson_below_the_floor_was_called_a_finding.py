"""Eleven trades on two days are a description, not a lesson.

CLAUDE.md section 5: nothing adapts below its sample floor, thirty observations
minimum. One observation here is one Eastern market date per strategy (the MC-1
rule): the six trades of Monday 28 Sep shared one move and one drift in implied
volatility and are one observation, not six. The floor is imported from
``money_confidence`` so the two cannot drift apart.
"""
import ast
import datetime as dt
import inspect

from tbot.learning import money_confidence
from tbot.learning import postmortem as pm
from tests.postmortem_support import golden, run


def _row(day, *, strategy="opening_drive", status="complete", move=0.0, vol=0.0, decay=0.0,
         spread=0.0, venue=0.0, unexplained=0.0, fees=0.12, net=None, **extra):
    gross = move + vol + decay + spread + venue + unexplained
    return {"status": status, "strategy": strategy, "market_date": day, "move_usd": move,
            "volatility_usd": vol, "decay_usd": decay, "spread_usd": spread,
            "venue_fill_usd": venue, "unexplained_usd": unexplained, "fees": fees,
            "net": gross - fees if net is None else net, **extra}


def _golden_rows():
    rows = []
    for trade in golden():
        out = run(trade)
        rows.append({"status": out.status, "strategy": "opening_drive",
                     "market_date": trade["market_date"], "move_usd": out.move_usd,
                     "volatility_usd": out.volatility_usd, "decay_usd": out.decay_usd,
                     "spread_usd": out.spread_usd, "venue_fill_usd": out.venue_fill_usd,
                     "unexplained_usd": out.unexplained_usd, "fees": out.fees, "net": out.net})
    return rows


def test_two_days_of_trades_were_stated_as_a_lesson():
    out = pm.aggregate(_golden_rows())["opening_drive"]

    assert out["status"] == "insufficient"
    assert out["n_days"] == 2 and out["n_trades"] == 11
    assert out["floor_days"] == 30 and out["needed"] == 28
    assert out["lesson"] is None
    assert out["unit"] == "explained market dates"
    # the sums are still there, as a description
    d = out["description"]
    assert d["net"] == -56.32 and d["net_at_the_quote"] == -67.32
    assert d["fees"] == -1.32 and d["venue_fill"] == 11.0


def test_six_trades_on_one_day_counted_as_six_observations():
    rows = [_row("2026-09-28", vol=-10.0) for _ in range(6)]

    out = pm.aggregate(rows)["opening_drive"]

    assert out["n_trades"] == 6
    assert out["n_days"] == 1, "six trades on one date are one observation"
    assert out["status"] == "insufficient" and out["needed"] == 29


def test_the_floor_was_retyped_instead_of_imported():
    """The default is the NAME money_confidence exports, not a copy of its value.

    Read from the source rather than by reloading the module: a literal 30 equals
    FLOOR_DAYS today, so comparing values passes with the floor retyped.
    """
    tree = ast.parse(inspect.getsource(pm))
    imported = [n for n in ast.walk(tree)
                if isinstance(n, ast.ImportFrom) and n.module == "tbot.learning.money_confidence"
                and any(a.name == "FLOOR_DAYS" for a in n.names)]
    assert imported, "FLOOR_DAYS must be imported from money_confidence"
    func = next(n for n in ast.walk(tree)
                if isinstance(n, ast.FunctionDef) and n.name == "aggregate")
    kwonly = dict(zip((a.arg for a in func.args.kwonlyargs), func.args.kw_defaults, strict=True))
    default = kwonly["floor_days"]
    assert isinstance(default, ast.Name) and default.id == "FLOOR_DAYS", ast.dump(default)
    assert pm.FLOOR_DAYS is money_confidence.FLOOR_DAYS
    assert pm.aggregate([_row("2026-09-01")])["opening_drive"]["floor_days"] == money_confidence.FLOOR_DAYS


def _days(n, **kw):
    start = dt.date(2026, 8, 3)
    return [(start + dt.timedelta(days=i)).isoformat() for i in range(n)]


def test_a_bucket_with_one_day_in_it_reported_a_percentage():
    """40 explained days, but only one of them had a stale bar: the conditional
    lesson 'entries on an old bar lose to time and volatility' rests on ONE date."""
    days = _days(40)
    rows = [_row(d, vol=-9.0, conditions={"bar_age_s": 600.0 if d == days[0] else 60.0})
            for d in days]

    whole = pm.aggregate(rows)["opening_drive"]
    stale = pm.aggregate(rows, bucket=lambda r: r["conditions"]["bar_age_s"] > 300)["opening_drive"]

    assert whole["status"] == "sufficient"
    assert stale["n_days"] == 1
    assert stale["status"] == "insufficient" and stale["lesson"] is None
    assert stale["needed"] == 29


def test_thirty_days_with_seven_losers_is_seven_observations_of_a_loss():
    days = _days(30)
    rows = [_row(d, vol=-9.0 if i < 7 else 0.0, move=0.0 if i < 7 else 20.0)
            for i, d in enumerate(days)]

    out = pm.aggregate(rows)["opening_drive"]

    assert out["status"] == "sufficient" and out["n_days"] == 30
    assert out["lesson"] is None, "a share of 7 losing days is not a finding"


def test_at_the_floor_the_lesson_is_a_sentence_about_past_days_only():
    days = _days(30)
    rows = [_row(d, vol=-9.0, decay=-2.0, move=1.0) for d in days]

    out = pm.aggregate(rows)["opening_drive"]

    assert out["status"] == "sufficient" and out["needed"] == 0
    assert out["lesson"] == ("On 30 of 30 losing days (100%) time decay and volatility together "
                             "were the largest cost. This describes 30 past days and forecasts nothing.")


def test_a_partial_row_is_never_added_into_a_bundle():
    partial = dict(_row("2026-09-29", status="partial"), volatility_usd=None)
    rows = [_row("2026-09-28", vol=-10.0), partial, _row("2026-09-30", status="unavailable")]

    out = pm.aggregate(rows)["opening_drive"]

    assert out["n_days"] == 1 and out["n_trades"] == 1


def test_strategies_are_kept_apart_and_unattributed_has_a_name():
    rows = [_row("2026-09-28", strategy="opening_drive"), _row("2026-09-28", strategy=None),
            _row("2026-09-28", strategy="trend")]

    out = pm.aggregate(rows)

    assert sorted(out) == ["opening_drive", "trend", "unattributed"]
    assert all(v["n_days"] == 1 for v in out.values())


def test_nothing_in_nothing_out_and_garbage_rows_are_ignored():
    assert pm.aggregate([]) == {}
    assert pm.aggregate([None, 3, "x", {"status": "complete"}])["unattributed"]["n_trades"] == 1
