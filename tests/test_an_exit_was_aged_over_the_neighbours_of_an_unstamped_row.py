"""DATA-AGE-BAND, the exit-side ruling: a SELL never acts on an age inferred from neighbours.

The band reading of an unstamped row (``test_an_unstamped_row_was_aged_at_a_wing_it_
does_not_trade_beside.py``) is the age of a row's tradeable neighbours. For an
ENTRY that is a sound conservative inference: R9 refuses unless the row's whole band
is fresh. For a SELL it is not. CLAUDE.md section 4 has the quick-profit tier selling
only off "a fresh, printed bid (never a stale or a modelled one)", and section 2 has
an unknown take the conservative reading. An unstamped held row's bid is printed but
its age is unknown; borrowing the age of the rows beside it would let the exit act on
a number nobody measured. So everything that feeds a SELL keeps the WHOLE book's
oldest stamp -- what DATA-AGE F1 shipped -- and only the entry side reads the band.

``ChainSnapshot.quote_age_for(unstamped_scope=...)`` carries that: ``"band"`` (the
default, entries) or ``"whole_book"`` (exits), keyword-only so a call site reads as
intent. Every test is named after the mistake it prevents. The structural test at the
bottom is the one that fails the build rather than asking anyone to remember.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import inspect
import logging
import math
import pathlib
import random

import pytest

from tbot.data import chain as chain_module
from tbot.data.chain import (
    UNSTAMPED_BAND,
    UNSTAMPED_WHOLE_BOOK,
    ChainSnapshot,
    OptionQuote,
)
from tbot.risk.exits import ExitRules, quick_profit_bid
from tests.test_an_unstamped_row_was_aged_at_a_wing_it_does_not_trade_beside import (
    WING_AGE_S,
    _book,
    _hot,
    _random_book,
    _row,
    _whole_book_rule,
    _wings,
)

REPO = pathlib.Path(__file__).resolve().parents[1]
FRESH_NEIGHBOURS_S = 8.0     # the oldest of `_hot()`'s ages (3, 3, 4, 5, 6, 8)


def _scene() -> tuple[ChainSnapshot, OptionQuote]:
    """Six fresh tradeable rows, five warm wings (oldest 880 s), and one tradeable
    row the vendor sent without a ``quote_time`` -- the held contract."""
    unstamped = _row(age_s=None, delta=0.35)
    return _book([*_hot(), *_wings(), unstamped]), unstamped


# =========================================================================
# 1. the age an exit was handed
# =========================================================================
def test_an_exit_acted_on_an_age_its_neighbours_lent_an_unstamped_row():
    """The mistake the ruling closes: the band reading handed to a SELL. A held
    contract the vendor sent without a ``quote_time`` sits beside six rows 3 to 8
    seconds old and a warm wing 880 seconds old. Read over its band it is 8 s old
    and the quick-profit tier's 30 s gate passes -- on an age inferred from rows
    that are not the contract. Read over the whole book (F1) it is 880 s and the
    tier is withheld, as it was before this change.
    """
    snap, unstamped = _scene()
    rules = ExitRules(quick_profit_enabled=True)
    assert FRESH_NEIGHBOURS_S < rules.trail_max_quote_age_s < WING_AGE_S, (
        "the fixture's own premise: the two readings fall on opposite sides of "
        "the exit ladder's 30 s freshness gate")

    entry = snap.quote_age_for(unstamped)                       # the default: band
    exit_ = snap.quote_age_for(unstamped, unstamped_scope="whole_book")
    assert entry == pytest.approx(FRESH_NEIGHBOURS_S)
    assert exit_ == pytest.approx(WING_AGE_S) == pytest.approx(snap.measured_age_s)

    assert quick_profit_bid(1.32, 1.32, exit_, rules) is None, (
        "the quick-profit tier sold off a bid whose age was inferred from "
        "neighbours: an exit read the band")
    # The counter-case, so the gate is shown to be the age and nothing else.
    assert quick_profit_bid(1.32, 1.32, entry, rules) == pytest.approx(1.32)

    # And the exit scope does not loosen anything a stamped row says.
    stamped = snap.quotes[0]
    assert snap.quote_age_for(stamped, unstamped_scope="whole_book") == pytest.approx(
        snap.quote_age_for(stamped)) == pytest.approx(3.0)


def test_the_scope_that_names_the_entry_reading_is_the_default_and_keyword_only():
    """The default is the band reading the entry side was built on, and the scope
    can only be passed by name: ``quote_age_for(quote, "whole_book")`` would read as
    a second quote, and a call site must say which decision it feeds."""
    param = inspect.signature(ChainSnapshot.quote_age_for).parameters["unstamped_scope"]
    assert param.kind is inspect.Parameter.KEYWORD_ONLY
    assert param.default == UNSTAMPED_BAND == "band"
    assert UNSTAMPED_WHOLE_BOOK == "whole_book"

    snap, unstamped = _scene()
    assert snap.quote_age_for(unstamped) == snap.quote_age_for(
        unstamped, unstamped_scope="band") == pytest.approx(FRESH_NEIGHBOURS_S), (
        "an entry's default stopped being the band reading")


@pytest.mark.parametrize("scope", ["whole-book", "wholebook", "exit", "Band", "BAND",
                                   "", None, 0],
                         ids=["hyphen", "no_underscore", "exit", "capitalised",
                              "upper", "empty", "none", "zero"])
def test_a_mistyped_scope_read_the_band_on_an_exit(scope, monkeypatch, caplog):
    """A typo must fail on the side that refuses. ``quote_age_for`` sits inside the
    exit stage, where a raise skips the position's STOP for the cycle -- so a
    mistyped scope neither raises nor reads the loose band: it reads the whole
    book, and says so once in the log."""
    monkeypatch.setattr(chain_module, "_UNKNOWN_SCOPES_LOGGED", set())
    snap, unstamped = _scene()
    with caplog.at_level(logging.WARNING, logger="tbot.data.chain"):
        first = snap.quote_age_for(unstamped, unstamped_scope=scope)   # type: ignore[arg-type]
        second = snap.quote_age_for(unstamped, unstamped_scope=scope)  # type: ignore[arg-type]
    assert first == second == pytest.approx(WING_AGE_S), (
        f"unstamped_scope={scope!r} read {first}s: a mistyped scope took the band")
    warned = [r for r in caplog.records if "unstamped_scope" in r.getMessage()]
    assert len(warned) == 1, "the mistyped scope was not logged exactly once"


# =========================================================================
# 2. equivalence: the exit scope IS what F1 shipped, and moves nothing else
# =========================================================================
@pytest.mark.parametrize("seed", range(40))
def test_the_exit_scope_changed_a_book_with_no_unstamped_row(seed):
    """On a book with no unstamped row the two scopes, and the F1 rule, agree on
    every row alone and on every group: the scope is a statement about unstamped
    rows and cannot move a stamped one."""
    rng = random.Random(20_000 + seed)
    snap = _random_book(rng)
    assert all(q.quoted_at is not None for q in snap.quotes), "the premise"
    for q in snap.quotes:
        whole = snap.quote_age_for(q, unstamped_scope="whole_book")
        assert whole == snap.quote_age_for(q) == _whole_book_rule(snap, q)
    for _ in range(10):
        group = rng.sample(snap.quotes, rng.randint(2, 6))
        assert (snap.quote_age_for(*group, unstamped_scope="whole_book")
                == snap.quote_age_for(*group) == _whole_book_rule(snap, *group))


@pytest.mark.parametrize("seed", range(40))
def test_the_exit_scope_read_something_other_than_what_f1_shipped(seed):
    """With unstamped rows PRESENT, the exit scope is F1 byte for byte: every row,
    alone and in groups, equals the whole-book rule written out in the test --
    while the default (the band) may be lower and is never higher."""
    rng = random.Random(30_000 + seed)
    snap = _random_book(rng)
    rows = list(snap.quotes)
    for i in rng.sample(range(len(rows)), k=max(1, len(rows) // 5)):
        rows[i] = dataclasses.replace(rows[i], quoted_at=None)
    snap = dataclasses.replace(snap, quotes=rows)

    for q in snap.quotes:
        whole = snap.quote_age_for(q, unstamped_scope="whole_book")
        assert math.isfinite(whole)
        assert whole == _whole_book_rule(snap, q), (
            "the exit scope is not DATA-AGE F1's reading")
        assert snap.quote_age_for(q) <= whole, "the band read OLDER than the book"
    for _ in range(10):
        group = rng.sample(snap.quotes, rng.randint(2, 6))
        assert (snap.quote_age_for(*group, unstamped_scope="whole_book")
                == _whole_book_rule(snap, *group))


# =========================================================================
# 3. the real exit stage
# =========================================================================
def test_a_quick_profit_was_sold_off_an_age_inferred_from_neighbours():
    """Through ``Engine._run_exits``, the real exit stage: a held contract $12 up
    on a Webull book, the contract itself unstamped, six fresh stamped neighbours
    and a warm wing 880 s old. Before the ruling the engine asked for the band
    reading, read 8 s, and sold it as a ``quick_profit``. It must hold, as F1 did.

    Counter-case on the same book: the SAME contract stamped 3 s old is sold -- so
    the hold is the unknown age and nothing else about the scene.
    """
    from tests.test_exits_and_marks import NOW, _engine, _snap
    from tests.test_exits_and_marks import _book as held_book
    from tests.test_quick_profit_engine import EXPIRY, OCC, ON, Recorder
    from tests.test_risk_rules import quote

    def scene(held_stamped_age_s: float | None):
        def q(occ, strike, delta, age_s):
            return quote(
                occ_symbol=occ, expiry=EXPIRY, strike=strike, delta=delta, theta=-0.05,
                bid=1.32, ask=1.36,
                quoted_at=None if age_s is None else NOW - dt.timedelta(seconds=age_s))

        held = q(OCC, 380.0, 0.30, held_stamped_age_s)
        neighbours = [q(f"TSLA260925C00{385 + 5 * i}000", 385.0 + 5 * i, 0.32 + 0.02 * i,
                        3.0 + i) for i in range(6)]
        wing = q("TSLA260925C00500000", 500.0, 0.02, 880.0)
        base = _snap([held, *neighbours, wing], NOW)
        snap = dataclasses.replace(
            base, source="webull_chain", snapshot_ts=NOW - dt.timedelta(seconds=3),
            age_basis="measured_stamps", greeks_source="vendor")
        pf = held_book(OCC, price=1.20, at=NOW - dt.timedelta(minutes=30))
        broker = Recorder(clock=NOW)
        eng = _engine(pf, snap, broker=broker, exit_rules=ON)
        return eng, broker, held, snap, pf

    eng, broker, held, snap, pf = scene(None)
    assert held.quoted_at is None and snap.age_basis is not None
    assert snap.quote_age_for(held) == pytest.approx(8.0), (
        "the premise: the BAND reading of this contract is a fresh one "
        "(its six neighbours are stamped 3 to 8 s old)")
    assert snap.quote_age_for(held) < ON.trail_max_quote_age_s
    assert snap.quote_age_for(held, unstamped_scope="whole_book") == pytest.approx(880.0)

    lines = eng._run_exits(NOW, marks={OCC: held.mid}, snapshot=snap)
    assert broker.sent == [], (
        "the engine sold a quick profit off a bid whose age was inferred from "
        f"the rows beside it: {lines}")
    assert pf.positions[OCC].quantity == 1, "the lot was sold"

    eng2, broker2, held2, snap2, pf2 = scene(3.0)
    lines2 = eng2._run_exits(NOW, marks={OCC: held2.mid}, snapshot=snap2)
    assert len(broker2.sent) == 1 and "quick_profit" in lines2[0], lines2
    assert pf2.positions[OCC].quantity == 0


# =========================================================================
# 4. the structural guard: no exit-side read of the band, and no unclassified site
# =========================================================================
EXIT = "exit"
ENTRY = "entry"

#: Every place the tree asks a snapshot for a contract's age, and the decision the
#: age feeds. ``exit`` = anything that feeds a SELL (the trail's quote_age_s, the
#: quick-profit bid gate, the stop and target marks, a replay that mirrors the live
#: ladder); ``entry`` = an order intent a BUY is gated on (R9) or the funnel.
#: A new caller must be added here, deliberately, and say which.
CLASSIFIED: dict[tuple[str, str], str] = {
    ("src/tbot/engine.py", "Engine._run_exits"): EXIT,
    ("src/tbot/shadow_learning/research/lab.py", "StrategyLab._run_exits"): EXIT,
    ("src/tbot/app.py", "_opening_drive_intents"): ENTRY,
    ("src/tbot/app.py", "_macd_rsi_intents"): ENTRY,
    ("src/tbot/app.py", "_long_term_intents"): ENTRY,
    # LONG-TERM-GATE-FIRST-SHADOW (wave 3, 21 Nov 2026): the alternatives to the live long_term pick carry the
    # age R9 will read for an ENTRY, so they read the band, exactly as `_long_term_intents` does for the live
    # pick. Record only: an alternative is never submitted (the review of 22 Nov 2026, finding B3).
    ("src/tbot/app.py", "_long_term_gate_first_carrier"): ENTRY,
    # strategy_space removed 12 Nov 2026 -- _strategy_space_exit_context and
    # StrategySpaceRuntime._select no longer exist (see docs/LAYER-CLEANUP-PLAN-2026-11-12.md).
    ("src/tbot/app.py", "_make_proposer.propose"): ENTRY,
    ("src/tbot/shadow_learning/compute/signal_desk.py", "_best_intent"): ENTRY,
    ("src/tbot/shadow_learning/research/lab.py", "StrategyLab._run_entries"): ENTRY,
    ("scripts/measure_quote_overlay_effect.py", "_r9_refusals"): ENTRY,
    ("src/tbot/learning/parameter_candidates.py",
     "_resolve_long_term_candidates"): EXIT,
}

#: Functions that only an exit ladder calls. A site inside a function that calls
#: one of these is exit-side whatever the table says (independent evidence, so a
#: mislabelled row in ``CLASSIFIED`` cannot hide an exit-side read).
EXIT_LADDER_CALLS = {"should_exit", "quick_profit_bid", "trail_distance",
                     "update_high_water_mark", "_trail_step"}

SCANNED = ("src", "scripts", "research")


def _enclosing(node: ast.AST,
               parents: dict[ast.AST, ast.AST]) -> tuple[str, ast.AST | None]:
    """The dotted name of the classes and functions around ``node`` (``<module>``
    at top level), and the INNERMOST function node, if any."""
    names: list[str] = []
    inner: ast.AST | None = None
    cur = parents.get(node)
    while cur is not None:
        if isinstance(cur, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            names.append(cur.name)
            if inner is None and not isinstance(cur, ast.ClassDef):
                inner = cur
        cur = parents.get(cur)
    return ".".join(reversed(names)) or "<module>", inner


def _sites() -> tuple[list[dict], list[str]]:
    """Every use of ``quote_age_for`` under the scanned trees: the call sites with
    their enclosing function and keywords, and every use that is NOT a plain call
    (an alias, a ``getattr`` string), which cannot be classified and so fails."""
    sites: list[dict] = []
    odd: list[str] = []
    for top in SCANNED:
        for path in sorted((REPO / top).rglob("*.py")):
            rel = path.relative_to(REPO).as_posix()
            tree = ast.parse(path.read_text(), filename=rel)
            parents: dict[ast.AST, ast.AST] = {}
            for node in ast.walk(tree):
                for child in ast.iter_child_nodes(node):
                    parents[child] = node

            for node in ast.walk(tree):
                if isinstance(node, ast.Attribute) and node.attr == "quote_age_for":
                    call = parents.get(node)
                    where, fn = _enclosing(node, parents)
                    if not (isinstance(call, ast.Call) and call.func is node):
                        odd.append(f"{rel}:{node.lineno}: {where} uses "
                                   f"`quote_age_for` other than as a direct call")
                        continue
                    kw: dict[str, object] = {}
                    for k in call.keywords:
                        if k.arg is None:
                            kw["**"] = "<dynamic>"
                        elif isinstance(k.value, ast.Constant):
                            kw[k.arg] = k.value.value
                        else:
                            kw[k.arg] = "<non-constant>"
                    ladder = set()
                    if fn is not None:
                        for sub in ast.walk(fn):
                            if isinstance(sub, ast.Call):
                                f = sub.func
                                name = (f.id if isinstance(f, ast.Name)
                                        else f.attr if isinstance(f, ast.Attribute)
                                        else None)
                                if name in EXIT_LADDER_CALLS:
                                    ladder.add(name)
                    sites.append({"file": rel, "func": where, "line": node.lineno,
                                  "kw": kw, "ladder": ladder})
                elif (isinstance(node, ast.Constant)
                      and node.value == "quote_age_for"):
                    odd.append(f"{rel}:{node.lineno}: the name `quote_age_for` as a "
                               f"string (a getattr or a registry)")
    return sites, odd


def test_every_exit_in_the_tree_reads_the_whole_book_age_of_an_unstamped_row():
    """Fails the build rather than asking anyone to remember (the model is
    ``test_every_order_intent_in_the_tree_reads_the_per_contract_age``).

    Scans ``src/``, ``scripts/`` and ``research/`` for every use of
    ``quote_age_for`` and requires:

    1. **No unclassified caller.** A new site is added to ``CLASSIFIED`` by a
       person who has read what decision its age feeds.
    2. **Exit-side sites pass ``unstamped_scope="whole_book"``** as a literal.
    3. **Entry-side sites do not**: they read the band (absent or ``"band"``).
    4. **No stale row**: a classified site that no longer exists fails, so
       deleting a call cannot make this pass.
    5. **A site inside a function that calls the exit ladder** (``should_exit``,
       ``quick_profit_bid``, the trail) is exit-side whatever the table says.
    6. **No alias**: ``f = snapshot.quote_age_for`` and ``getattr(snap,
       "quote_age_for")`` cannot be classified, so they fail.
    """
    sites, odd = _sites()
    assert not odd, "an indirect use of quote_age_for cannot be classified:\n  " + "\n  ".join(odd)
    assert sites, "no call site found; this guard is reading nothing"

    problems: list[str] = []
    seen: set[tuple[str, str]] = set()
    for s in sites:
        key = (s["file"], s["func"])
        seen.add(key)
        where = f"{s['file']}:{s['line']} ({s['func']})"
        side = CLASSIFIED.get(key)
        scope = s["kw"].get("unstamped_scope")
        if side is None:
            problems.append(f"{where}: unclassified -- which decision does this age "
                            f"feed? add it to CLASSIFIED as exit or entry")
            continue
        if s["ladder"] and side != EXIT:
            problems.append(f"{where}: classified {side} but its function calls the "
                            f"exit ladder {sorted(s['ladder'])}")
        if side == EXIT and scope != UNSTAMPED_WHOLE_BOOK:
            problems.append(f"{where}: an exit-side read of the age must pass "
                            f"unstamped_scope={UNSTAMPED_WHOLE_BOOK!r}, found "
                            f"{scope!r} (the band is for entries only)")
        if side == ENTRY and scope not in (None, UNSTAMPED_BAND):
            problems.append(f"{where}: an entry-side read passes "
                            f"unstamped_scope={scope!r}; entries read the band")
    for key in CLASSIFIED:
        if key not in seen:
            problems.append(f"{key[0]} :: {key[1]}: classified but no longer calls "
                            f"quote_age_for (a deleted site, or a rename)")
    assert not problems, "\n".join(problems)

    # The two sites that matter most are there, so this cannot pass by reading nothing.
    exits = {(s["file"], s["func"]) for s in sites
             if CLASSIFIED.get((s["file"], s["func"])) == EXIT}
    assert ("src/tbot/engine.py", "Engine._run_exits") in exits
    assert ("src/tbot/shadow_learning/research/lab.py", "StrategyLab._run_exits") in exits
