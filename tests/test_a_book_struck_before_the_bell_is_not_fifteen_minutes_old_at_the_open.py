"""The calendar floor went to zero at 09:30 while the book was still yesterday's.

THE MISTAKE
    ``age_at_least_s`` floors a vendor's claimed age by the time since the
    exchange last closed, and ``seconds_since_last_close`` answers a flat
    ``0.0`` once the session is open. So the floor was judged at the instant the
    book was *read*, not at the instant it was *struck*. From 09:30 to 09:45 ET
    a book that claims the standard 900-second delay was struck between 09:15
    and 09:30 -- before the bell -- and for options that is the previous
    session's book: there is no options market before the open to have moved
    it. Measured by running it, before the fix, on an ordinary Tuesday:

        09:29 ET   62,940s   (the floor, correctly: closed since Monday 16:00)
        09:30 ET      900s   (the same book, one minute later, "15 minutes old")
        09:44 ET      900s

    The book did not get 17 hours younger when the bell rang. The dashboard
    header and ``ChainRouter.max_age_s`` both read this number, so for the first
    fifteen minutes of every session the page called the prior close's book
    fifteen minutes old and the router's 1,200-second ceiling admitted it.
    ``nasdaq_chain.quotes_struck_at`` already makes exactly this call for
    pricing -- a 09:35 book struck at 09:20 is clamped back to the prior close,
    as a stated conservative assumption -- and the age floor disagreed with the
    pricing clock about the same book.

    The fix judges the floor at the instant the claim itself says the book was
    struck: ``claimed + seconds_since_last_close(now - claimed)``. In session
    after 09:45 that is ``claimed + 0.0``, exactly as before; out of session it
    equals the old ``max`` term. It only moves where the claimed stamp falls
    in closed time and "now" does not.

THE SECOND HALF OF THE FINDING
    The docstring named three callers "that must read the same number or they
    are not the same gate", the first being ``risk.rules.r9_quote_freshness``.
    R9 does not call it. A caller list that names a function which does not
    call is the "claimed in prose, not in code" defect this repository already
    paid for once in ``ChainRouter.max_age_s``. The list is now parsed and held
    to the AST in both directions.

REQUIREMENT ZERO, in both directions below: a book struck inside the session is
not re-aged by one second, a measured age is never floored, and the function
still never raises on any input.
"""

from __future__ import annotations

import ast
import datetime as dt
import importlib
import inspect
import math
import pathlib
import re
import textwrap

import pytest

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.chain_router import ChainRouter
from tbot.market_calendar import ET, age_at_least_s

UTC = dt.UTC
SRC = pathlib.Path(__file__).resolve().parents[1] / "src"

# Monday 2026-09-21 closed 16:00 EDT = 20:00Z. Tuesday 2026-09-22 opens 09:30.
MON_CLOSE = dt.datetime(2026, 9, 21, 20, 0, tzinfo=UTC)
# Friday 2026-09-18 closed 16:00 EDT = 20:00Z; Monday 2026-09-21 opens 09:30.
FRI_CLOSE = dt.datetime(2026, 9, 18, 20, 0, tzinfo=UTC)


def _et(y, mo, d, h, mi, s=0):
    return dt.datetime(y, mo, d, h, mi, s, tzinfo=ET)


def _since(close_utc: dt.datetime, now: dt.datetime) -> float:
    """Instant arithmetic through UTC, so the expectation cannot share a
    wall-clock defect with the code under test."""
    return (now.astimezone(UTC) - close_utc).total_seconds()


# ------------------------------------------------------------ the defect
@pytest.mark.parametrize("minute", [30, 31, 35, 44])
def test_a_pre_bell_book_is_as_old_as_the_close_it_was_struck_after(minute):
    """09:30-09:44 with a 900s claim: the book is from before the bell."""
    now = _et(2026, 9, 22, 9, minute)
    got = age_at_least_s(900.0, now)
    true_floor = _since(MON_CLOSE, now)
    assert got == true_floor, (
        f"at 09:{minute} ET a book claiming 900s was struck at "
        f"{(now - dt.timedelta(seconds=900)).time()}, before the 09:30 bell, so "
        f"it cannot be younger than Monday's 16:00 close: {true_floor:,.0f}s. "
        f"The floor said {got:,.0f}s")


def test_the_floor_does_not_fall_seventeen_hours_when_the_bell_rings():
    """The discontinuity itself, stated as a monotonicity property.

    The same 900-second book, read one minute apart across the open, must not
    get younger. Before the fix it fell from 62,940s to 900s in one minute.
    """
    before = age_at_least_s(900.0, _et(2026, 9, 22, 9, 29))
    after = age_at_least_s(900.0, _et(2026, 9, 22, 9, 30))
    assert before == 62_940.0
    assert after >= before + 60.0, (before, after)


def test_monday_morning_counts_the_whole_weekend():
    now = _et(2026, 9, 21, 9, 35)
    assert age_at_least_s(900.0, now) == _since(FRI_CLOSE, now) == 236_100.0


def test_the_day_after_an_early_close_counts_from_that_close():
    """2026-11-27 closes at 13:00 ET (the exchange calendar says so, not a list),
    and Monday 2026-11-30 09:35 ET is a pre-bell book struck after it."""
    early_close = dt.datetime(2026, 11, 27, 18, 0, tzinfo=UTC)   # 13:00 EST
    now = _et(2026, 11, 30, 9, 35)
    assert age_at_least_s(900.0, now) == _since(early_close, now)


def test_a_pre_bell_book_across_a_dst_weekend_counts_real_seconds():
    """Friday 2026-10-30 16:00 EDT to Monday 2026-11-02 09:35 EST."""
    now = _et(2026, 11, 2, 9, 35)
    expected = _since(dt.datetime(2026, 10, 30, 20, 0, tzinfo=UTC), now)
    assert expected == 239_700.0
    assert age_at_least_s(900.0, now) == expected


# ------------------------------------------------ requirement zero: no change
@pytest.mark.parametrize("hh,mm", [(9, 45), (9, 46), (10, 0), (12, 30),
                                   (15, 59)])
def test_a_book_struck_inside_the_session_is_not_re_aged(hh, mm):
    """The other direction. From 09:45:00 a 900s book was struck at or after
    09:30:00 -- inside the session -- and must read exactly 900, as before.
    09:45:00 is the boundary: the stamp lands on the bell itself, and the
    session is ``[open, close)``."""
    assert age_at_least_s(900.0, _et(2026, 9, 22, hh, mm)) == 900.0


def test_a_short_claim_just_after_the_bell_is_judged_the_same_way():
    """The rule is about the stamp, not about the 900. A 60s claim at 09:30:30
    was struck at 09:29:30 -- pre-bell -- and at 09:31:00 at 09:30:00, inside."""
    pre = _et(2026, 9, 22, 9, 30, 30)
    assert age_at_least_s(60.0, pre) == _since(MON_CLOSE, pre)
    assert age_at_least_s(60.0, _et(2026, 9, 22, 9, 31, 0)) == 60.0


def test_a_measured_age_is_never_floored_even_before_the_bell_is_behind_it():
    assert age_at_least_s(900.0, _et(2026, 9, 22, 9, 35), measured=True) == 900.0


def test_out_of_session_answers_are_unchanged():
    """The old term was ``max(claimed, since(now))``; out of session the new
    term reproduces it exactly, so every overnight number stays where it was."""
    for now, close in ((_et(2026, 9, 18, 22, 21), FRI_CLOSE),
                       (_et(2026, 9, 20, 13, 0), FRI_CLOSE),
                       (_et(2026, 9, 22, 9, 29), MON_CLOSE)):
        assert age_at_least_s(900.0, now) == _since(close, now)
    # And a claim older than the closure is the claim, untouched.
    now = _et(2026, 9, 21, 20, 0)                           # 4h after close
    assert age_at_least_s(20 * 3600.0, now) >= 20 * 3600.0


@pytest.mark.parametrize("claim", [math.inf, math.nan, 1e15, -5.0, 0.0])
def test_the_floor_never_raises_on_a_nonsense_claim(claim):
    """Never raises: ``now - timedelta(seconds=inf)`` would, and the router
    and the page both read this inside a cycle."""
    got = age_at_least_s(claim, _et(2026, 9, 22, 9, 35))
    assert got is not None
    if claim == math.inf:
        assert got == math.inf


def test_a_naive_now_still_returns_the_claim_rather_than_raising():
    assert age_at_least_s(900.0, dt.datetime(2026, 9, 22, 9, 35)) == 900.0


# ------------------------------------------------------- the router consumer
def _quote(strike: float) -> OptionQuote:
    return OptionQuote(
        occ_symbol=f"TSLA260925C{int(strike * 1000):08d}",
        root="TSLA", expiry=dt.date(2026, 9, 25), right="C", strike=strike,
        bid=1.0, ask=1.1, bid_size=10, ask_size=10, last=1.05,
        volume=100, open_interest=500,
        iv=0.5, delta=0.5, gamma=0.01, theta=-0.05, vega=0.1,
    )


def _assumed(source: str, at: dt.datetime, age_s: float = 900.0) -> ChainSnapshot:
    return ChainSnapshot(
        source=source, snapshot_ts=at, ingest_ts=at, spot=400.0,
        quotes=[_quote(380.0 + i) for i in range(40)],
        publisher_stamped=False, assumed_delay_s=age_s)


def _router() -> ChainRouter:
    return ChainRouter(
        fetchers=[("cboe_delayed", lambda now: _assumed("cboe_delayed", now))],
        max_age_s=1200.0, min_tradeable=1, min_quality=0.0,
        min_quotable_share=0.0)


def test_the_router_flags_a_pre_bell_book_and_still_hands_it_on():
    """The consumer that matters: the ceiling. At 09:35 the book is flagged
    beyond the ceiling -- and still returned, so marks and exits keep a book."""
    now = _et(2026, 9, 22, 9, 35)
    sel = _router().fetch(now)
    assert sel.ok and sel.snapshot is not None
    assert sel.beyond_ceiling, "a book struck before the bell cleared 20 minutes"
    assert sel.age_s == _since(MON_CLOSE, now)


def test_the_router_is_untouched_once_the_book_is_a_session_book():
    sel = _router().fetch(_et(2026, 9, 22, 9, 46))
    assert sel.ok and not sel.beyond_ceiling and sel.age_s == 900.0


# ------------------------------------------------ the caller list, held to code
READ_BY = "**Read by:**"


def _read_by_names() -> list[str]:
    doc = inspect.getdoc(age_at_least_s) or ""
    assert READ_BY in doc, "age_at_least_s no longer states who reads it"
    block = doc.split(READ_BY, 1)[1].split("\n\n", 1)[0]
    return re.findall(r"``([A-Za-z_][\w.]*)``", block)


def _resolve(dotted: str):
    parts = dotted.split(".")
    for cut in range(len(parts), 0, -1):
        try:
            obj = importlib.import_module("tbot." + ".".join(parts[:cut]))
        except ImportError:
            continue
        for attr in parts[cut:]:
            obj = getattr(obj, attr)
        return obj
    raise AssertionError(f"{dotted} named as a reader and does not exist")


def _calls_floor(func) -> bool:
    tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            name = f.id if isinstance(f, ast.Name) else getattr(f, "attr", "")
            if name == "age_at_least_s":
                return True
    return False


def _visit(node, prefix: list[str], found: set[str]) -> None:
    for child in ast.iter_child_nodes(node):
        if isinstance(child, ast.ClassDef):
            _visit(child, [*prefix, child.name], found)
        elif isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for n in ast.walk(child):
                if (isinstance(n, ast.Call)
                        and (getattr(n.func, "id", None)
                             or getattr(n.func, "attr", None))
                        == "age_at_least_s"):
                    found.add(".".join([*prefix, child.name]))
                    break


def _callers_in_src() -> set[str]:
    """Every function under ``src`` whose body calls ``age_at_least_s``."""
    found: set[str] = set()
    for path in (SRC / "tbot").rglob("*.py"):
        if path.name == "market_calendar.py":
            continue
        mod = ".".join(path.relative_to(SRC / "tbot").with_suffix("").parts)
        _visit(ast.parse(path.read_text()), [mod], found)
    return found


def test_the_floor_names_no_reader_that_does_not_read_it():
    """``r9_quote_freshness`` was named as a reader. It is not one."""
    names = _read_by_names()
    assert names, "the Read by block names nobody"
    for dotted in names:
        func = _resolve(dotted)
        assert _calls_floor(func), (
            f"age_at_least_s's docstring names {dotted} as a reader of this "
            f"floor, and {dotted} does not call it. A gate claimed in prose is "
            f"not a gate")


def test_every_reader_of_the_floor_is_named():
    """The other direction: a new caller must be added to the list, so the
    list stays a statement about the code and not about the day it was written.
    """
    named = set(_read_by_names())
    assert _callers_in_src() == named, (
        f"callers in src: {sorted(_callers_in_src())}; named: {sorted(named)}")
