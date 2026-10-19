"""The recorded chains the opening drive's contract selection is replayed on.

Fifteen real books, none of them hand-built:

* the Cboe capture of 3 Sep 2026 (``tsla_chain_20260903.json.gz``, 4,720 rows),
* the twelve ``webull_chain`` books the bot's real drive entries of 28 Sep-1 Oct
  2026 were decided on (``open_clock_real_entries.json.gz``, 435-467 rows each),
* the two full chains of ``cost_alternatives_snapshots.json`` (28 and 29 Sep).

This module builds snapshots, readings and the volatility-term variants, and
imports nothing from the funnel code, so it can be run against an older commit to
produce the frozen picks in ``fixtures/no_contract_funnel_golden_43f05cf.json``.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import gzip
import json
from collections.abc import Callable
from functools import cache
from pathlib import Path
from types import SimpleNamespace

from tbot.compute.opening_drive import DriveReading
from tbot.compute.volatility import VolReading
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, OptionQuote, parse_cboe
from tbot.market_calendar import ET
from tests.legacy_entry_horizon import LEGACY_ENTRY_HORIZON

FIXTURES = Path(__file__).parent / "fixtures"
CBOE = FIXTURES / "tsla_chain_20260903.json.gz"
ENTRIES = FIXTURES / "open_clock_real_entries.json.gz"
ALTERNATIVES = FIXTURES / "cost_alternatives_snapshots.json"
GOLDEN = FIXTURES / "no_contract_funnel_golden_43f05cf.json"

CBOE_ASOF = dt.date(2026, 9, 3)
CBOE_INGEST = dt.datetime(2026, 9, 3, 13, 50, 0, tzinfo=dt.UTC)
NAN = float("nan")


@dataclasses.dataclass(frozen=True)
class Recorded:
    name: str
    snapshot: ChainSnapshot
    asof: dt.date
    at: dt.datetime

    def reading(self, right: str) -> DriveReading:
        return DriveReading(
            at=self.at, fires=True, in_window=True,
            direction="up" if right == "C" else "down", move=0.0042,
            session_open=None, last=self.snapshot.spot, why="recorded chain")

    def with_quotes(self, quotes: list[OptionQuote]) -> Recorded:
        return dataclasses.replace(
            self, snapshot=dataclasses.replace(self.snapshot, quotes=quotes))


def _f(value: object) -> float:
    return NAN if value is None else float(value)  # type: ignore[arg-type]


def _quote(r: dict) -> OptionQuote:
    """One recorded row as the ``OptionQuote`` the drive reads; absent stays NaN/None."""
    return OptionQuote(
        occ_symbol=r["occ_symbol"], root=r.get("root") or r["occ_symbol"][:-15],
        expiry=dt.date.fromisoformat(r["expiry"]), right=r["right"],
        strike=float(r["strike"]), bid=_f(r["bid"]), ask=_f(r["ask"]),
        bid_size=r.get("bid_size"), ask_size=r.get("ask_size"),
        last=_f(r.get("last")), volume=_f(r.get("volume")),
        open_interest=_f(r.get("open_interest")), iv=_f(r.get("iv")),
        delta=_f(r["delta"]), gamma=_f(r.get("gamma")), theta=r.get("theta"),
        vega=_f(r.get("vega")),
        volume_known=r.get("volume") is not None,
        open_interest_known=r.get("open_interest") is not None,
        iv_known=r.get("iv") is not None, vega_known=r.get("vega") is not None)


def _gunzip(path: Path) -> bytes:
    with gzip.open(path, "rb") as fh:
        return fh.read()


def _decode(block: dict) -> list[dict]:
    return [{**block["common"], **dict(zip(block["fields"], row, strict=True))}
            for row in block["rows"]]


@cache
def recorded_chains() -> tuple[Recorded, ...]:
    out: list[Recorded] = []

    snap = parse_cboe(_gunzip(CBOE), ingest_ts=CBOE_INGEST, asof=CBOE_ASOF)
    out.append(Recorded("cboe-2026-09-03", snap, CBOE_ASOF,
                        CBOE_INGEST.astimezone(ET)))

    with gzip.open(ENTRIES, "rt") as fh:
        entries = json.load(fh)["entries"]
    for e in entries:
        ingest = dt.datetime.fromisoformat(e["snapshot_ingest_ts"])
        snap = ChainSnapshot(
            source="webull_chain", snapshot_ts=ingest, ingest_ts=ingest,
            spot=e["underlying_last"], quotes=[_quote(r) for r in e["rows"]])
        stamp = ingest.astimezone(ET)
        out.append(Recorded(f"webull-{stamp:%Y-%m-%d-%H%M}", snap,
                            dt.date.fromisoformat(e["market_date"]), ingest))

    for c in json.loads(ALTERNATIVES.read_text())["cases"]:
        rows = _decode(c["snapshot"])
        ingest = dt.datetime.fromisoformat(rows[0]["ingest_ts"])
        snap = ChainSnapshot(
            source="webull_chain",
            snapshot_ts=dt.datetime.fromisoformat(rows[0]["snapshot_ts"]),
            ingest_ts=ingest, spot=rows[0]["underlying_last"],
            quotes=[_quote(r) for r in rows])
        out.append(Recorded(f"alt-{c['market_date']}", snap,
                            dt.date.fromisoformat(c["market_date"]), ingest))
    return tuple(out)


# ----------------------------------------------------- volatility term variants
def vol(expiry: dt.date, *, rich: bool, asof: dt.date) -> VolReading:
    """A reading whose premium over realised is +30 points (RICH at EVERY band the drive's key
    allows, 0.25 at most) or +1 (FAIR).

    Re-aimed at DEFAULT-BAND (16 Oct 2026): the rich reading was +20, over the old paper band of
    0.09 and so skipped, but UNDER the new paper default of 0.25, so the "every expiry is rich"
    variants stopped being rich at the shipped configuration. +30 is over every legal band."""
    return VolReading(expiry=expiry, dte=(expiry - asof).days,
                      implied=0.60 if rich else 0.31, realised=0.30, contracts=40)


def vols_for(rec: Recorded, kind: str | None) -> dict | None:
    """``None`` (no surface), every expiry RICH, or the nearest expiry FAIR and the rest
    RICH -- the shape of the live surface on 13 Oct 2026."""
    if kind is None:
        return None
    expiries = sorted({q.expiry for q in rec.snapshot.quotes
                       if (q.expiry - rec.asof).days >= 1})
    if kind == "all_rich":
        return {e: vol(e, rich=True, asof=rec.asof) for e in expiries}
    if kind == "front_fair":
        return {e: vol(e, rich=(i > 0), asof=rec.asof) for i, e in enumerate(expiries)}
    raise ValueError(kind)


# ------------------------------------------------------------- offered prices
def shifted_offer(q: OptionQuote) -> float:
    """A limit ten cents above the recorded ask: what a shifted mark does."""
    return round(q.ask + 0.10, 2)


OFFERS: dict[str, Callable[[OptionQuote], float] | None] = {
    "recorded": None, "shifted": shifted_offer}

@dataclasses.dataclass(frozen=True)
class Variant:
    """One way of making a recorded chain refuse at a particular stage."""

    config: dict
    vols: str | None = None
    rows: str | None = None           # None | "stale" | "calls_only"
    expect: str | None = None
    """The stage that should be first to empty the funnel on EVERY recorded chain, where
    the variant is built to make one stage bind regardless of the book (``None`` where it
    depends on the chain)."""

    def apply(self, rec: Recorded, right: str) -> tuple[Recorded, dict | None]:
        """The chain as this variant leaves it, and the term structure to hand over."""
        out = rec
        if self.rows == "stale":
            # Every row's own venue quote time is an hour before the official open.
            from tbot.market_calendar import session_for

            opened = session_for(rec.at.astimezone(ET).date()).open
            before = opened - dt.timedelta(hours=1)
            out = rec.with_quotes([dataclasses.replace(q, quoted_at=before)
                                   for q in rec.snapshot.quotes])
        elif self.rows == "calls_only":
            out = rec.with_quotes([q for q in rec.snapshot.quotes if q.right == "C"])
        return out, vols_for(out, self.vols)


VARIANTS: dict[str, Variant] = {
    "shipped": Variant({}),
    "front-fair": Variant({}, vols="front_fair"),
    "front-fair-loose-decay": Variant({"theta_budget": 0.31}, vols="front_fair"),
    "tight-liquidity": Variant({"max_spread_fraction": 0.001, "min_open_interest": 1e9}),
    "tight-cost": Variant({"quick_profit_dollars": 2.0}),
    "all-rich": Variant({}, vols="all_rich", expect="rich"),
    "no-decay-allowed": Variant({"theta_budget": 1e-9}, expect="decay"),
    "no-window": Variant({"max_dte": 0}, expect="window"),
    "stale-rows": Variant({}, rows="stale", expect="open"),
    "calls-only-book": Variant({}, rows="calls_only"),     # empty on the put side: "side"
}
BUDGETS: dict[str, float | None] = {"none": None, "cap138": 137.95}

BASE = {**load_config({}), **LEGACY_ENTRY_HORIZON}
"""The drive's configuration as shipped, no environment overlaid -- at the two-hour entry decay
horizon the frozen picks were taken under (43f05cf, a 65% a day ceiling).

The shipped horizon became the ladder's one hour on 13 Oct 2026 (a 130% ceiling,
``tests/legacy_entry_horizon.py``), which moves most of these picks BY DESIGN and is covered by
``tests/test_entry_decay_horizon.py``; the funnel's agreement with the selection is the subject
here and is judged at the horizon the golden file records."""


def scenarios():
    """Every recorded chain x right x variant x budget x offer, with what each needs.

    1,200 of them; ``key`` is the name the frozen picks are filed under.
    """
    for rec0 in recorded_chains():
        for right in ("C", "P"):
            for vname, variant in VARIANTS.items():
                rec, vols = variant.apply(rec0, right)
                cfg = {**BASE, **variant.config}
                for bname, budget in BUDGETS.items():
                    for oname, offer in OFFERS.items():
                        yield SimpleNamespace(
                            key="|".join((rec0.name, right, vname, bname, oname)),
                            rec=rec, right=right, variant=variant, vname=vname,
                            reading=rec.reading(right), cfg=cfg, vols=vols,
                            budget=budget, offer=offer)


def select_kwargs(s, offered=None) -> dict:
    """The keyword arguments ``select_contract`` / ``drive_funnel`` take for scenario ``s``."""
    return dict(asof=s.rec.asof, config=dict(s.cfg), vols=s.vols, budget=s.budget,
                offered=offered if offered is not None else s.offer)
