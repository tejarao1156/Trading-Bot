"""A STANDING, record-only shadow arm for selling option premium (S4, 8 Nov 2026 backlog
item, ``docs/AUDIT-2026-11-07-full-system-review.md`` sections 5/6: "every live strategy only
buys... the team's own VRP study tested [selling volatility] directly (8 structures, 33 real
sessions) and found 0 survived -- mainly from giving up the overnight premium").

**What could and could not be found.** The original one-off VRP study is referenced only in
that one audit document (its executive summary and its performance table) and in the status
file copied from it. A full search of this repository's history -- ``git log --all -S`` for
the literal strings ``"VRP"``, ``"volatility risk premium"``, ``"33 sessions"`` and ``"8
structures"``, across every branch, plus a scan of every file ever added under
``docs/audit/research/`` -- found no commit, module, script, test or research note that ever
built or ran it. Only the audit's own two-sentence summary exists. The exact 8 structures it
used, how it priced them, and what resolution rule it applied are therefore **not
reconstructable from this repository** -- they are not merely undocumented, they are not here.

**What this module does instead, stated rather than hidden.** It builds eight STANDARD,
named short-premium structures from professional options practice -- not a guess at what the
original study happened to use, but a reasoned, clearly-labelled substitute chosen to span
the structure families a vol-selling desk actually trades: one undefined-risk symmetric
structure at the money, two undefined-risk symmetric structures at two common delta bands,
two defined-risk vertical credit spreads, one defined-risk range structure that combines them,
one defined-risk range structure centered at the money, and one single-leg structure (the
simplest form of selling premium). See :data:`STRUCTURES` for the exact eight names.

**The one thing this DOES reuse from the original study, because it is this bot's own
constraint and not a guess:** every live proposer here is flattened by this session's own
close (CLAUDE.md section 4, every dated override, R17-SAME-DAY's own flatten clause) -- nothing
in this bot is ever held overnight. So every structure built here is opened and resolved
inside the SAME session, which forfeits exactly the overnight theta/vega carry a real
premium-selling desk relies on -- the literal mechanism the audit attributes the original
study's 0-of-8 result to. This arm therefore measures the same hypothesis the original study
measured, under the same operational constraint, without claiming to replicate its exact
methodology.

**NOT CLAIMED: any edge.** The audit's own number for the original study is 0 of 8 structures
survived, credence 0.35 -> 0.12. This module exists to keep tracking the SAME hypothesis
forward, continuously, against live quotes -- a hypothesis being measured, never a finding,
and never an instruction to trade on.

**Structural isolation.** This module imports nothing from ``tbot.engine``, ``tbot.risk``,
``tbot.broker``, ``tbot.capital``, ``tbot.money``, ``tbot.app``, or any live proposer
(``tbot.paper_trading.compute.long_term``, ``tbot.compute.decision``, ``tbot.compute.money_gate``,
``tbot.shadow_learning.compute.signal_desk``, ``tbot.shadow_learning.compute.opening_drive``, ``tbot.shadow_learning.compute.macd_rsi``,
``tbot.shadow_learning.strategy_space.live``) -- enforced by
``tests/test_vrp_shadow_cannot_reach_the_live_desk.py``, the same AST-based import-closure
check ``tests/test_parameter_candidates_cannot_reach_the_live_desk.py`` already uses. It never
builds an ``OrderIntent`` -- there is no such type anywhere in this module -- and every price
it reads is the chain snapshot's own ``bid``/``ask``, read, never sent anywhere. Pure
functions only: no I/O, no database, no network. :mod:`tbot.shadow_learning.storage.vrp_shadow` is the only
thing that writes what this module computes to disk.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
from dataclasses import dataclass

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.market_calendar import ET, session_for

__all__ = [
    "BUY",
    "FLATTEN_BEFORE_CLOSE_MIN",
    "MAX_DTE",
    "MAX_SNAPSHOT_AGE_S",
    "MIN_DTE",
    "MIN_QUOTABLE_IN_EXPIRY",
    "PRICING_BASIS",
    "SELL",
    "STRUCTURES",
    "TARGET_DELTA_STRANGLE_NARROW",
    "TARGET_DELTA_STRANGLE_WIDE",
    "StructureLeg",
    "StructurePlan",
    "build_structures",
    "flatten_reached",
    "front_expiry",
    "reprice",
]

SELL = "SELL"
BUY = "BUY"

MIN_DTE = 0
MAX_DTE = 7
"""The front-expiry window this arm builds structures in: short-dated, matching the universe
this bot already trades and already measured (CLAUDE.md DECAY-HORIZON, the 1-DTE-vs-6-8-DTE
finding). This is a stated choice, not the original study's own window -- which could not be
found (see the module docstring) -- so it is not claimed to reproduce it.
"""

MIN_QUOTABLE_IN_EXPIRY = 6
"""An expiry needs at least this many two-sided quotes before it is used at all. Six is the
fewest rows eight structures could plausibly need distinct strikes from (an ATM pair plus at
least one wing); below it a "front expiry" would really be one or two usable strikes wearing
an expiry's name.
"""

TARGET_DELTA_STRANGLE_NARROW = 0.16
TARGET_DELTA_STRANGLE_WIDE = 0.25
"""The two delta bands professional strangle/vertical-spread practice commonly quotes short
strikes at. Not fit to this chain's own data -- picked because they are the two figures a
desk actually says out loud, so a reader can recognise the structure without decoding a
tuned number.
"""

PRICING_BASIS = "bid_ask_cross_v1"
"""Names the one pricing convention every dollar figure this module produces was computed
under (schema.sql's own `pricing_basis` column). A future change to how a leg is priced gets
a new version string, so an old row's numbers are never silently relabelled.
"""

FLATTEN_BEFORE_CLOSE_MIN = 20.0
"""Minutes before the session close this arm is resolved. Restates (does not import)
``tbot.risk.exits.ExitRules.close_before_end_min``'s own default (20.0, 15:40 ET on a normal
day) -- restated rather than imported because this module must stay outside ``tbot.risk``
entirely (see the module docstring's structural-isolation paragraph). A live change to that
default does not automatically follow here; that is a stated limitation of keeping the import
wall intact, not an oversight.
"""

MAX_SNAPSHOT_AGE_S = 1200.0
"""The oldest a ``ChainSnapshot`` may be and still be treated as fresh enough to open a
structure on. Restates (does not import) ``tbot.config.DEFAULTS["max_chain_staleness_s"]``
(1200.0 -- 20 minutes), the exact ceiling ``tbot.risk.rules.r9_quote_freshness`` already gates
every live proposer's entry on, read against :attr:`ChainSnapshot.data_age_s`. Restated rather
than imported, the same choice ``FLATTEN_BEFORE_CLOSE_MIN`` above already makes and for the
same reason: this module must stay outside ``tbot.risk`` and ``tbot.config`` entirely (see the
module docstring's structural-isolation paragraph), so a live change to that default does not
automatically follow here.
"""

STRUCTURES = (
    "short_straddle",
    "short_strangle_16d",
    "short_strangle_25d",
    "bear_call_credit_spread",
    "bull_put_credit_spread",
    "iron_condor",
    "iron_butterfly",
    "cash_secured_put",
)
"""The eight structures this arm tracks, every session, by name:

* ``short_straddle`` -- sell the at-the-money call and put, same strike. Undefined risk,
  maximum premium, maximum sensitivity to a big move either way.
* ``short_strangle_16d`` / ``short_strangle_25d`` -- sell an out-of-the-money call and put,
  each near 16%/25% delta. Undefined risk, less premium than the straddle, two common
  practitioner delta bands tracked as separate structures rather than one tunable parameter.
* ``bear_call_credit_spread`` -- sell a ~25-delta call, buy the next strike out as a
  protective wing. Defined risk, a bet the underlying does not rally hard.
* ``bull_put_credit_spread`` -- sell a ~25-delta put, buy the next strike out as a
  protective wing. Defined risk, a bet the underlying does not sell off hard.
* ``iron_condor`` -- the call spread and the put spread above, combined. Defined risk on both
  sides, the textbook range-bound premium-selling structure.
* ``iron_butterfly`` -- sell the at-the-money straddle, buy a protective wing on each side.
  Defined risk, maximum premium among the defined-risk structures, narrowest profit range.
* ``cash_secured_put`` -- sell a single put at the money. The simplest, single-leg form of
  selling premium (the entry leg of a "wheel"); tracked alone because the other seven are all
  multi-leg and one single-leg structure is worth measuring on its own.
"""


@dataclass(frozen=True, slots=True)
class StructureLeg:
    """One leg of a structure, as actually opened -- fixed for the structure's whole life."""

    occ_symbol: str
    right: str              # "C" | "P"
    strike: float
    action: str              # SELL | BUY


@dataclass(frozen=True, slots=True)
class StructurePlan:
    """A structure, either freshly built off today's snapshot or read back from storage.

    ``credit_received`` is the pessimistic dollar credit (positive) or debit (negative) of
    opening every leg at once: a SELL leg priced at its own ``bid``, a BUY leg at its own
    ``ask``, times 100 per contract, one contract per leg. ``None`` only if a leg became
    unpriceable between selection and credit calculation (should not happen in the one
    builder here, :func:`build_structures`, which only ever selects already-quotable legs;
    kept nullable because a future caller reconstructing a plan from storage must not assume
    the number is always there).
    """

    structure: str
    expiry: dt.date
    dte: int
    legs: tuple[StructureLeg, ...]
    credit_received: float | None
    spot_at_open: float


def front_expiry(snapshot: ChainSnapshot, asof: dt.date, *,
                  min_dte: int = MIN_DTE, max_dte: int = MAX_DTE,
                  min_quotable: int = MIN_QUOTABLE_IN_EXPIRY) -> dt.date | None:
    """The nearest expiry inside ``[min_dte, max_dte]`` with a usable two-sided book.

    ``None`` when no expiry in the window has enough quotable rows -- never a guess at an
    expiry that cannot actually be priced.
    """
    candidates = sorted(e for e in snapshot.expiries() if min_dte <= (e - asof).days <= max_dte)
    for expiry in candidates:
        quotable = sum(1 for q in snapshot.quotes if q.expiry == expiry and q.mid is not None)
        if quotable >= min_quotable:
            return expiry
    return None


def _by_right(quotes: list[OptionQuote], right: str) -> list[OptionQuote]:
    return [q for q in quotes if q.right == right and q.mid is not None]


def _atm_pair(quotes: list[OptionQuote], spot: float
              ) -> tuple[OptionQuote, OptionQuote] | None:
    """The nearest-to-spot strike with BOTH a quotable call and a quotable put."""
    calls = {q.strike: q for q in _by_right(quotes, "C")}
    puts = {q.strike: q for q in _by_right(quotes, "P")}
    common = sorted(set(calls) & set(puts), key=lambda k: abs(k - spot))
    if not common:
        return None
    strike = common[0]
    return calls[strike], puts[strike]


def _strike_near_delta(quotes: list[OptionQuote], right: str,
                        target_abs_delta: float) -> OptionQuote | None:
    """The quotable row of ``right`` whose ``abs(delta)`` is closest to ``target_abs_delta``."""
    rows = _by_right(quotes, right)
    if not rows:
        return None
    return min(rows, key=lambda q: abs(abs(q.delta) - target_abs_delta))


def _wing_strike(quotes: list[OptionQuote], right: str, short_strike: float, *,
                  outward: str) -> OptionQuote | None:
    """The nearest DIFFERENT quotable strike beyond ``short_strike``.

    ``outward="up"`` for a call wing (further above spot than the short strike), ``"down"``
    for a put wing (further below). ``None`` when the book has no strike further out.
    """
    rows = _by_right(quotes, right)
    if outward == "up":
        further = [q for q in rows if q.strike > short_strike]
        return min(further, key=lambda q: q.strike) if further else None
    further = [q for q in rows if q.strike < short_strike]
    return max(further, key=lambda q: q.strike) if further else None


def _credit(leg_quotes: list[tuple[OptionQuote, str]]) -> float | None:
    """Pessimistic dollar credit of opening every leg: SELL at ``bid``, BUY at ``ask``."""
    total = 0.0
    for q, action in leg_quotes:
        if q.mid is None:
            return None
        total += q.bid * 100.0 if action == SELL else -(q.ask * 100.0)
    return total


def _plan(name: str, expiry: dt.date, dte: int, spot: float,
          leg_quotes: list[tuple[OptionQuote, str]]) -> StructurePlan:
    legs = tuple(StructureLeg(q.occ_symbol, q.right, q.strike, action)
                 for q, action in leg_quotes)
    return StructurePlan(structure=name, expiry=expiry, dte=dte, legs=legs,
                         credit_received=_credit(leg_quotes), spot_at_open=spot)


def build_structures(snapshot: ChainSnapshot, asof: dt.date
                      ) -> dict[str, StructurePlan | str]:
    """Every structure in :data:`STRUCTURES`, built fresh off ``snapshot`` -- or the reason it
    could not be built this cycle (a plain string, never a fabricated plan).

    Pure: reads only ``snapshot``/``asof``, mutates nothing, makes no I/O call.
    """
    out: dict[str, StructurePlan | str] = {}
    expiry = front_expiry(snapshot, asof)
    if expiry is None:
        reason = (f"no expiry {MIN_DTE}-{MAX_DTE} DTE with at least "
                  f"{MIN_QUOTABLE_IN_EXPIRY} quotable rows")
        return {name: reason for name in STRUCTURES}

    quotes = [q for q in snapshot.quotes if q.expiry == expiry]
    dte = (expiry - asof).days
    spot = snapshot.spot

    pair = _atm_pair(quotes, spot)
    short_call16 = _strike_near_delta(quotes, "C", TARGET_DELTA_STRANGLE_NARROW)
    short_put16 = _strike_near_delta(quotes, "P", TARGET_DELTA_STRANGLE_NARROW)
    short_call25 = _strike_near_delta(quotes, "C", TARGET_DELTA_STRANGLE_WIDE)
    short_put25 = _strike_near_delta(quotes, "P", TARGET_DELTA_STRANGLE_WIDE)
    call_wing25 = (_wing_strike(quotes, "C", short_call25.strike, outward="up")
                   if short_call25 is not None else None)
    put_wing25 = (_wing_strike(quotes, "P", short_put25.strike, outward="down")
                  if short_put25 is not None else None)

    if pair is None:
        out["short_straddle"] = "no at-the-money call/put pair both quotable"
        out["iron_butterfly"] = "no at-the-money call/put pair both quotable"
    else:
        atm_call, atm_put = pair
        out["short_straddle"] = _plan("short_straddle", expiry, dte, spot,
                                      [(atm_call, SELL), (atm_put, SELL)])
        call_wing_atm = _wing_strike(quotes, "C", atm_call.strike, outward="up")
        put_wing_atm = _wing_strike(quotes, "P", atm_put.strike, outward="down")
        if call_wing_atm is None or put_wing_atm is None:
            out["iron_butterfly"] = "no protective wing strike beyond the at-the-money strike"
        else:
            out["iron_butterfly"] = _plan(
                "iron_butterfly", expiry, dte, spot,
                [(atm_call, SELL), (atm_put, SELL),
                 (call_wing_atm, BUY), (put_wing_atm, BUY)])

    if short_call16 is None or short_put16 is None:
        out["short_strangle_16d"] = "no call/put near 16% delta both quotable"
    else:
        out["short_strangle_16d"] = _plan("short_strangle_16d", expiry, dte, spot,
                                          [(short_call16, SELL), (short_put16, SELL)])

    if short_call25 is None or short_put25 is None:
        out["short_strangle_25d"] = "no call/put near 25% delta both quotable"
    else:
        out["short_strangle_25d"] = _plan("short_strangle_25d", expiry, dte, spot,
                                          [(short_call25, SELL), (short_put25, SELL)])

    if short_call25 is None or call_wing25 is None:
        out["bear_call_credit_spread"] = "no 25-delta call, or no protective wing beyond it"
    else:
        out["bear_call_credit_spread"] = _plan(
            "bear_call_credit_spread", expiry, dte, spot,
            [(short_call25, SELL), (call_wing25, BUY)])

    if short_put25 is None or put_wing25 is None:
        out["bull_put_credit_spread"] = "no 25-delta put, or no protective wing beyond it"
    else:
        out["bull_put_credit_spread"] = _plan(
            "bull_put_credit_spread", expiry, dte, spot,
            [(short_put25, SELL), (put_wing25, BUY)])

    if None in (short_call25, call_wing25, short_put25, put_wing25):
        out["iron_condor"] = "needs both the call and the put credit spread's legs"
    else:
        out["iron_condor"] = _plan(
            "iron_condor", expiry, dte, spot,
            [(short_call25, SELL), (call_wing25, BUY),
             (short_put25, SELL), (put_wing25, BUY)])

    csp_quote = pair[1] if pair is not None else short_put25
    if csp_quote is None:
        out["cash_secured_put"] = "no put available to sell"
    else:
        out["cash_secured_put"] = _plan("cash_secured_put", expiry, dte, spot,
                                        [(csp_quote, SELL)])

    return out


def reprice(plan: StructurePlan, snapshot: ChainSnapshot) -> float | None:
    """The pessimistic dollar cost to close every leg of ``plan`` right now.

    A SELL-opened leg closes by buying back at its current ``ask``; a BUY-opened leg closes
    by selling at its current ``bid``. ``None`` when any leg's ``occ_symbol`` is missing from
    ``snapshot`` or is not quotable there -- never a fabricated figure for a leg this instant
    cannot price.
    """
    by_symbol = {q.occ_symbol: q for q in snapshot.quotes}
    total = 0.0
    for leg in plan.legs:
        q = by_symbol.get(leg.occ_symbol)
        if q is None or q.mid is None:
            return None
        total += q.ask * 100.0 if leg.action == SELL else -(q.bid * 100.0)
    return total


def _safe_to_open_structure(now: dt.datetime, snapshot: ChainSnapshot, *,
                            max_snapshot_age_s: float = MAX_SNAPSHOT_AGE_S) -> bool:
    """Whether a NEW structure may be opened this cycle -- the predicate a future live caller
    must run before :func:`build_structures`, not wired into that caller yet (see the module
    docstring; nothing in :mod:`tbot.app` calls this today).

    Refuses (returns ``False``) when any one of three things is true, and otherwise allows:

    1. ``now`` is not inside today's regular trading session -- before the open, at or after
       the close, checked the same way ``tbot.shadow_learning.compute.opening_drive`` and
       ``tbot.risk.exits`` already do (``session_for(...)`` then ``Session.contains``). This
       is the real bug this function exists to close: this arm's first live day opened all 8
       of its structures at 02:40 ET -- hours before the open, on what amounts to a 0-DTE
       basis for that session -- and every one resolved UNRESOLVABLE at 15:40 ET with no P&L,
       because nothing had ever checked whether the cycle opening them was inside a session.
    2. ``snapshot`` is not fresh enough for this cycle: its own ``data_age_s`` exceeds
       ``max_snapshot_age_s`` (:data:`MAX_SNAPSHOT_AGE_S`, restated from the exact ceiling
       ``tbot.risk.rules.r9_quote_freshness`` already gates every live proposer's entry on --
       see that constant's own docstring for why restated rather than imported).
    3. today is not a real trading day at all (a weekend or an exchange holiday) --
       ``session_for`` reads this from the exchange calendar, never a hand-rolled weekday
       check (CLAUDE.md section 1). In practice this is the same ``session is None`` branch
       that refuses case 1 on any non-trading day; it is named separately here only because
       the caller asked for it as its own condition.

    Pure: reads only its own arguments, mutates nothing, makes no I/O call. ``now`` must be
    timezone-aware (CLAUDE.md section 1: a naive datetime is an error, never a default-to-UTC).
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    local = now.astimezone(ET)
    session = session_for(local.date())
    if session is None or not session.contains(local):
        return False
    return snapshot.data_age_s <= max_snapshot_age_s


def flatten_reached(now: dt.datetime) -> bool:
    """Whether this session's flatten cutoff (``FLATTEN_BEFORE_CLOSE_MIN`` before the
    exchange-calendar close) has arrived.

    ``True`` when ``now``'s Eastern date is not a trading day at all (a weekend or an
    exchange holiday). There is no session today for a cutoff to be measured against, and a
    structure still open on a day with no session is unambiguously overdue to resolve, not
    merely unanswerable -- the honest, definite reading, not an estimate. Returning ``None``
    here used to collapse, at this function's one live caller (``app.py``'s
    ``reached = bool(_vrp_flatten_reached(at))``), into ``False`` ("not reached yet"): a
    structure still open going into a weekend or a holiday was therefore never flattened and
    stayed open forever, resolved by nothing, because the caller never asks again in a way
    that produces a different verdict. ``True`` makes the same caller resolve it instead, the
    same outcome every other non-pricing condition in this module already produces when a
    position cannot honestly be left open.

    ``now`` must be timezone-aware (CLAUDE.md section 1: a naive datetime is an error, never a
    default-to-UTC).
    """
    if now.tzinfo is None:
        raise ValueError("now must be timezone-aware")
    local = now.astimezone(ET)
    session = session_for(local.date())
    if session is None:
        return True
    cutoff = session.close - dt.timedelta(minutes=FLATTEN_BEFORE_CLOSE_MIN)
    return local >= cutoff


def leg_to_dict(leg: StructureLeg) -> dict[str, object]:
    """``StructureLeg`` as a plain dict, for JSON storage. The inverse of
    ``StructureLeg(**leg_to_dict(leg))``."""
    return dataclasses.asdict(leg)
