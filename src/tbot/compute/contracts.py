"""Compact per-contract views: this week, and the forward months.

Two tables, both small enough to read at a glance, because the full chain is
about 1,000 rows and no one can watch that.

* **This week**: the contracts actually being traded now, with premium, volume,
  open interest, gamma and a direction read.
* **Forward**: one row per expiry out to two months, so the shape of the book
  over time is visible without listing every strike.
"""

from __future__ import annotations

import datetime as dt
import statistics as st
from dataclasses import dataclass

from tbot.compute.flow import is_unusual
from tbot.compute.gex import contract_gex
from tbot.data.chain import ChainSnapshot, OptionQuote

__all__ = ["ContractRow", "ExpiryRow", "forward_table", "week_table"]


@dataclass(frozen=True, slots=True)
class ContractRow:
    """One contract, as the dashboard shows it."""

    occ_symbol: str
    strike: float
    right: str
    expiry: dt.date
    dte: int
    premium: float                # mid, per share
    cost: float                   # per contract
    bid: float
    ask: float
    spread_fraction: float | None
    volume: float
    open_interest: float
    vol_oi: float | None
    gex: float
    delta: float
    iv: float
    friction: float | None
    unusual: bool

    @property
    def bias(self) -> str:
        """What this contract's activity implies, from flow alone.

        Deliberately weak language. Volume above open interest means fresh
        positioning, and a call carries an upward lean, but neither says who
        opened it or why. Direction from flow is a hint, never a conclusion.
        """
        if self.vol_oi is None or self.vol_oi < 1.0:
            return "neutral"
        return "up" if self.right == "C" else "down"


@dataclass(frozen=True, slots=True)
class ExpiryRow:
    """One expiry, summarised."""

    expiry: dt.date
    dte: int
    calls: int
    puts: int
    call_oi: float
    put_oi: float
    call_volume: float
    put_volume: float
    net_gex: float
    atm_iv: float | None

    @property
    def put_call_oi(self) -> float | None:
        return None if self.call_oi == 0 else self.put_oi / self.call_oi

    @property
    def put_call_volume(self) -> float | None:
        return None if self.call_volume == 0 else self.put_volume / self.call_volume

    @property
    def lean(self) -> str:
        """Which way this expiry's activity leans, or that nothing is known.

        ``"unknown"`` rather than ``"neutral"`` with no call volume to divide
        by. Neutral is a measurement -- puts and calls traded in balance --
        and the absence of one is not it. Worse, the two readings pointed
        opposite ways in the case that actually occurs: at the open, before the
        first call of an expiry prints, an expiry carrying only put volume is as
        put-leaning as a book gets, and it was published to the dashboard as
        evenly balanced.
        """
        ratio = self.put_call_volume
        if ratio is None:
            return "unknown"
        if ratio < 0.7:
            return "up"
        if ratio > 1.3:
            return "down"
        return "neutral"


def _row(q: OptionQuote, spot: float, asof: dt.date) -> ContractRow:
    vol_oi = (q.volume / q.open_interest) if q.open_interest > 0 else None
    # `is_unusual` rather than a copy of its four conditions. The two were
    # written out separately here and in compute/flow.py, which is the parallel
    # predicate this repository has already been bitten by once: the proposer's
    # liquidity test and R3's drifted apart and proposed a contract the risk
    # engine rejected on every cycle. One rule, one implementation.
    return ContractRow(
        occ_symbol=q.occ_symbol,
        strike=q.strike,
        right=q.right,
        expiry=q.expiry,
        dte=(q.expiry - asof).days,
        premium=q.mid or q.last,
        cost=(q.mid or q.last) * 100.0,
        bid=q.bid,
        ask=q.ask,
        spread_fraction=q.spread_fraction,
        volume=q.volume,
        open_interest=q.open_interest,
        vol_oi=vol_oi,
        gex=contract_gex(q, spot) if q.gamma > 0 else 0.0,
        delta=q.delta,
        iv=q.iv,
        friction=q.round_trip_friction(),
        unusual=is_unusual(q),
    )


def week_table(snap: ChainSnapshot, asof: dt.date, *, max_dte: int = 7,
               limit: int = 14, near_spot: float = 0.10) -> list[ContractRow]:
    """The contracts being traded this week, busiest first.

    Filtered to strikes near spot, because a far wing with one lot of volume
    tells you nothing and crowds out what does.
    """
    rows = [
        _row(q, snap.spot, asof)
        for q in snap.quotes
        if 0 <= (q.expiry - asof).days <= max_dte
        and q.volume > 0
        and abs(q.strike - snap.spot) / snap.spot <= near_spot
    ]
    rows.sort(key=lambda r: -(r.volume * r.premium))
    return rows[:limit]


def forward_table(snap: ChainSnapshot, asof: dt.date, *, max_dte: int = 65
                  ) -> list[ExpiryRow]:
    """One row per expiry out to about two months."""
    by_expiry: dict[dt.date, list[OptionQuote]] = {}
    for q in snap.quotes:
        dte = (q.expiry - asof).days
        if 0 <= dte <= max_dte:
            by_expiry.setdefault(q.expiry, []).append(q)

    out: list[ExpiryRow] = []
    for expiry, quotes in sorted(by_expiry.items()):
        # The median, matching `storage.history._atm_iv` and for its written
        # reason: one stale or crossed wing must not move the recorded value.
        # Two ATM readings of the same book by two different rules is one too
        # many. On the live Cboe book the two agree closely -- the largest
        # mean-median gap across every expiry on 2026-09-08 was 0.99%, at the
        # 0-day expiry where the near-spot smile is steepest -- so this is
        # robustness against the quote that has not arrived yet, not a
        # correction of a number that is currently wrong.
        atm = [
            q.iv for q in quotes
            if q.iv > 0 and abs(q.strike - snap.spot) / snap.spot <= 0.03
        ]
        out.append(ExpiryRow(
            expiry=expiry,
            dte=(expiry - asof).days,
            calls=sum(1 for q in quotes if q.right == "C"),
            puts=sum(1 for q in quotes if q.right == "P"),
            call_oi=sum(q.open_interest for q in quotes if q.right == "C"),
            put_oi=sum(q.open_interest for q in quotes if q.right == "P"),
            call_volume=sum(q.volume for q in quotes if q.right == "C"),
            put_volume=sum(q.volume for q in quotes if q.right == "P"),
            net_gex=sum(contract_gex(q, snap.spot) for q in quotes
                        if q.gamma > 0 and q.open_interest > 0),
            atm_iv=st.median(atm) if atm else None,
        ))
    return out
