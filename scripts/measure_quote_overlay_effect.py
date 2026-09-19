#!/usr/bin/env python
"""What the measured-staleness overlay does to the trade score, on real books.

``age_is_measured`` feeding ``assess_data`` is a TRADING-PATH change: the data
score is ``0.35*freshness + 0.25*greeks + 0.20*two_sided + 0.20*agreement`` and
it MULTIPLIES every contract's confidence --
``conviction * flow * precedent * regime * gamma * data``. So the effect has to
be measured on real data before it is merged, exactly as the news fix was, and
"more honest" is not an argument that it is harmless.

**What is real here and what is modelled.** Both are named because conflating
them is the failure this whole change exists to prevent.

REAL
    The books. Either a live fetch of the bot's own Nasdaq chain -- the same
    client, the same parameters, the same source the loop polls every cycle --
    or the repository's captured Cboe response of 2026-09-03, 4,720 contracts.
    The candidate selection, which is ``app.measured_quote_candidates`` itself
    rather than a copy. The scoring, which is ``compute.confidence.assess_data``
    itself. The config, loaded the way the bot loads it.

MODELLED, and unavoidably so
    What Webull would have answered. The venue is disarmed here and arming it
    is a host action, so the vendor's own numbers cannot be fetched from this
    script. The model is the BEST case -- every asked contract answered, with a
    complete greek set, an open interest and sizes at the book's own prices --
    because the best case is the upper bound on the benefit, and an upper bound
    is the honest thing to put against a claimed one.

    The stamp age is **swept** rather than assumed. The venue declares
    ``delay_minutes: 15``, but in the one row captured live from it
    ``quote_time`` and ``last_trade_time`` were byte-identical
    (``1789761599000``, 15:59:59 Eastern), so it is not established that the
    field dates a quote rather than a trade. On an illiquid contract those are
    days apart. The sweep is what a single unreplicated observation supports.

Run::

    ./.venv/bin/python scripts/measure_quote_overlay_effect.py --live
    ./.venv/bin/python scripts/measure_quote_overlay_effect.py        # fixture only
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from tbot.app import decision_levels, measured_quote_candidates
from tbot.compute.confidence import assess_data
from tbot.compute.timeto import market_date
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot, parse_cboe
from tbot.data.quote_overlay import Overlay, apply_overlay
from tbot.risk.portfolio import affordable_cap
from tbot.risk.rules import passes_liquidity

FIXTURE = Path(__file__).resolve().parents[1] / "tests" / "fixtures" / \
    "tsla_chain_20260903.json.gz"

# The sweep. 900 is the venue's declared delay and the constant the system has
# been assuming all along; the rest bracket it on both sides because one
# captured row cannot settle what the field means.
STAMP_AGES_S = (60.0, 900.0, 1200.0, 1800.0, 3600.0, 23400.0)


def _fixture_book() -> ChainSnapshot:
    """The captured Cboe response of 2026-09-03. 4,720 real contracts."""
    payload = json.loads(gzip.decompress(FIXTURE.read_bytes()))
    return parse_cboe(payload, asof=dt.date(2026, 9, 3),
                      ingest_ts=dt.datetime(2026, 9, 3, 13, 50, tzinfo=dt.UTC))


def _live_book(spot: float | None) -> ChainSnapshot | None:
    """One real Nasdaq chain, fetched the way the loop fetches it.

    One request to a source this bot already polls every sixty seconds. The
    spot comes from the live store's most recent recorded snapshot rather than
    being invented: inventing one mis-solves the implied volatility of every
    contract in the book, which is precisely the number being measured.
    """
    from tbot.data.nasdaq_chain import NasdaqChainClient

    if spot is None:
        spot = _recorded_spot()
    if not spot:
        print("no recorded spot to solve against; skipping the live book")
        return None
    now = dt.datetime.now(dt.UTC)
    client = NasdaqChainClient()
    try:
        return client.fetch("TSLA", spot=spot, asof=market_date(now),
                            ingest_ts=now)
    finally:
        client.close()


def _recorded_spot() -> float | None:
    """The newest spot the running bot has written down. Read-only."""
    import sqlite3
    path = Path.home() / ".trading-bot" / "tbot.sqlite3"
    if not path.exists():
        return None
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        # Ordered in SQL on a column that is a number, never on an ISO string:
        # comparing timestamps as TEXT has bitten this repository three times.
        row = conn.execute(
            "SELECT spot, snapshot_ts FROM chain_summary "
            "ORDER BY rowid DESC LIMIT 1").fetchone()
    finally:
        conn.close()
    if row:
        print(f"  spot {row[0]:.2f} as recorded at {row[1]}")
        return float(row[0])
    return None


def _best_case_overlay(snap: ChainSnapshot, symbols: list[str],
                       age_s: float) -> dict[str, Overlay]:
    """What a vendor that answered every symbol perfectly would have sent.

    Prices are the book's own, so the sizes transfer; a vendor quoting a
    different market would transfer none and score strictly lower. The greeks
    are a complete set and the open interest is a real figure, which is the
    ceiling on what filling gaps can be worth.
    """
    stamp = snap.ingest_ts - dt.timedelta(seconds=age_s)
    by_symbol = {q.occ_symbol: q for q in snap.quotes}
    out: dict[str, Overlay] = {}
    for sym in symbols:
        q = by_symbol.get(sym)
        if q is None:
            continue
        out[sym] = Overlay(
            source="webull_quotes", quoted_at=stamp, bid=q.bid, ask=q.ask,
            bid_size=1.0, ask_size=2.0,
            # A plausible complete set. The values do not matter to any term
            # of the score -- `usable_for_gex` asks only that gamma and open
            # interest are above zero -- and inventing precise ones would dress
            # a model up as a measurement.
            iv=q.iv or 0.30, delta=q.delta or 0.30, gamma=q.gamma or 0.01,
            theta=q.theta or -0.20, vega=q.vega or 0.10,
            open_interest=q.open_interest if q.open_interest_known else 500.0)
    return out


def _r9_refusals(snap: ChainSnapshot, symbols: list[str], config: dict) -> int:
    """How many of the asked contracts ``r9_quote_freshness`` would refuse.

    The rule itself, evaluated on a real intent, rather than a comparison this
    script writes out by hand: the whole complaint this answers is that a
    number was claimed to reach a gate it did not reach.

    ``underlying_age_s`` is ``snapshot.data_age_s`` at both live construction
    sites -- ``tbot.app.underlying_age_s`` returns exactly that and nothing
    else -- so it is passed as that here too. It matters for the rule's *other*
    half: ``lag = underlying_age_s - quote_age_s`` is 0 before the overlay and
    can only go NEGATIVE as the measured age rises, so a negative lag against a
    positive ``max_underlying_staleness_s`` can never flip a refusal into a
    pass. Only the absolute check can move, and only toward refusing.
    """
    from tbot.risk.order import Leg, OrderIntent, Side
    from tbot.risk.rules import RuleContext, r9_quote_freshness

    wanted = set(symbols)
    ctx = RuleContext(account=None, config=config, now=snap.ingest_ts,
                      asof=market_date(snap.snapshot_ts))
    n = 0
    for q in snap.quotes:
        if q.occ_symbol not in wanted:
            continue
        intent = OrderIntent(
            legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
            limit_price=max(q.mid or 0.01, 0.01), submitted_at=snap.ingest_ts,
            profit_target=1000.0,
            quote_age_s=snap.quote_age_for(q),
            underlying_age_s=snap.data_age_s)
        if not r9_quote_freshness(intent, ctx).passed:
            n += 1
    return n


def _report_greek_branch_reach(snap: ChainSnapshot, symbols: list[str],
                               config: dict, asof: dt.date, cap: float) -> None:
    """Whether the greek-set fill branch has any traffic on this book.

    ``apply_overlay`` fills a greek set only where ``quote.iv <= 0``, which is
    the condition ``nasdaq_chain._build`` leaves behind when its solve fails.
    A row like that reaches the branch only if it is also in the asked sample,
    and the asked sample is chosen by ``measured_quote_candidates``, which
    requires a mid, a dte inside ``max_dte``, a premium above ``min_premium``,
    a cost under the affordable cap and a spread inside ``max_spread_fraction``.

    Printed rather than assumed. On both books measured on 2026-09-19 the
    answer is zero, and a guarded branch with no live traffic should say so on
    every run rather than be discovered by a reviewer.
    """
    wanted = set(symbols)
    asked_no_iv = sum(1 for q in snap.quotes
                      if q.occ_symbol in wanted and q.iv <= 0)
    max_dte = int(config.get("max_dte", 45))
    min_premium = float(config.get("min_premium", 0.0))
    max_spread = float(config.get("max_spread_fraction", 1.0))
    eligible = 0
    for q in snap.quotes:
        if q.iv > 0:
            continue
        mid = q.mid
        frac = q.spread_fraction
        if (mid is not None and mid > 0 and 0 <= q.dte(asof) <= max_dte
                and mid >= min_premium and mid * 100.0 <= cap
                and frac is not None and frac <= max_spread):
            eligible += 1
    total_no_iv = sum(1 for q in snap.quotes if q.iv <= 0)
    print(f"  greek-set branch reach: {total_no_iv} rows have iv<=0, "
          f"{eligible} of those clear dte/premium/cap/spread, "
          f"{asked_no_iv} are in the {len(symbols)} asked")
    if asked_no_iv == 0:
        print("    -> the greek-set fill branch fires ZERO times on this "
              "book; every gain below is open interest")


def report(name: str, snap: ChainSnapshot, config: dict) -> None:
    asof = market_date(snap.snapshot_ts)
    before = assess_data(snap)
    # The engine's own cap, not a number this script chose: "rank only
    # what you can buy" applies to what is asked about too.
    cap = affordable_cap(config)
    symbols = measured_quote_candidates(snap, config=config, cap=cap, asof=asof)

    print()
    print("=" * 78)
    print(f"{name}: {len(snap.quotes)} contracts, source {snap.source!r}, "
          f"asof {asof}")
    print(f"  assumed age {snap.data_age_s:.0f}s  "
          f"age_is_measured {snap.age_is_measured}")
    print(f"  BEFORE  data {before.score:.3f}   freshness-in "
          f"{before.staleness_s:.0f}s  greeks {before.greek_coverage:.3f}  "
          f"two-sided {before.quotable_share:.3f}")
    print(f"  candidates asked about: {len(symbols)} of {len(snap.quotes)} "
          f"({len(symbols) / max(len(snap.quotes), 1):.2%} of the book)")

    # The dash rate, re-measured rather than recalled. "36.8% of quoted rows
    # for volume and 28.9% for open interest" is quoted in eight places in this
    # tree from a 2026-09-09 capture that is no longer on disk, and it is the
    # opening justification of `data/quote_overlay.py`. Two populations that
    # get confused: the WHOLE book, printed here, and the in-band subset the
    # option-book recorder keeps, which is a different and much lower number.
    quoted = [q for q in snap.quotes if q.bid > 0 and q.ask > 0]
    if quoted:
        vol_dash = sum(1 for q in quoted if not q.volume_known)
        oi_dash = sum(1 for q in quoted if not q.open_interest_known)
        print(f"  unpublished on {len(quoted)} two-sided quoted rows: "
              f"volume '--' {vol_dash} ({vol_dash / len(quoted):.1%}), "
              f"open interest '--' {oi_dash} ({oi_dash / len(quoted):.1%})")

    # WHY the book is short of greeks, because "31% carry none" is one number
    # covering two different problems with different fixes. `usable_for_gex`
    # needs gamma > 0 AND open interest > 0.
    no_gamma = sum(1 for q in snap.quotes if q.gamma <= 0)
    oi_unknown = sum(1 for q in snap.quotes
                     if q.gamma > 0 and not q.open_interest_known)
    oi_real_zero = sum(1 for q in snap.quotes if q.gamma > 0
                       and q.open_interest_known and q.open_interest <= 0)
    print(f"  greek gap: {no_gamma} rows have no gamma, {oi_unknown} have gamma "
          f"but an UNPUBLISHED open interest, {oi_real_zero} have a genuine "
          f"zero open interest")
    print("    (a genuine zero is not a gap -- it is a contract with no "
          "exposure, and no vendor can fill it)")

    # Whether the greek-set branch of `apply_overlay` has any live traffic at
    # all. It fires on `quote.iv <= 0`, so a no-gamma row only reaches it if it
    # ALSO clears mid/dte/premium/cap/spread and gets into the asked sample.
    # Printed on every run rather than asserted once, because "a component
    # built, tested and never called is not a feature" is checkable and this is
    # how it stays checked.
    _report_greek_branch_reach(snap, symbols, config, asof, cap)

    if not symbols:
        print("  nothing clears the hard constraints on this book; "
              "no request would be made and nothing changes")
        return

    print()
    print(f"  {'stamp age':>10}  {'data':>6}  {'delta':>7}  {'trade x':>8}  "
          f"{'greeks':>7}  {'measured?':>9}  {'R9 blocks':>9}")
    for age in STAMP_AGES_S:
        out, rep = apply_overlay(snap, _best_case_overlay(snap, symbols, age),
                                 asked=symbols)
        after = assess_data(out)
        delta = after.score - before.score
        ratio = after.score / before.score if before.score else float("nan")
        # The HARD gate, not the soft score. `quote_age_s` on every OrderIntent
        # in the tree is `snapshot.quote_age_for(quote)`, and R9 refuses above
        # `max_chain_staleness_s`. Counted over the asked contracts, because
        # those are the only rows whose age can have moved.
        blocked = _r9_refusals(out, symbols, config)
        was_blocked = _r9_refusals(snap, symbols, config)
        print(f"  {age:>9.0f}s  {after.score:>6.3f}  {delta:>+7.3f}  "
              f"{ratio:>7.3f}x  {after.greek_coverage:>7.3f}  "
              f"{after.staleness_is_measured!s:>9}  "
              f"{was_blocked:>4} -> {blocked:<4}")
        if age == 900.0:
            print(f"      {rep.describe()}")
            # The effect nobody asked for, and the one that changes WHICH
            # contract is bought rather than how confident the bot is about
            # it. R3 gates on `open_interest >= min_open_interest`, and an
            # unpublished figure becomes a conservative zero that fails it.
            # Filling that figure can only ever ADMIT contracts, never refuse
            # them, so it is a loosening and has to be counted as one.
            #
            # BEST CASE, and the number below is a consequence of the model's
            # own choice and NOT an upper bound on a plausible vendor answer.
            # `_best_case_overlay` writes `open_interest=500.0` where the book
            # published none, and `min_open_interest` is read out below: every
            # row whose only failure was the unpublished figure is admitted by
            # construction. A vendor answering 150 would admit none of them.
            # Quote this as "what filling every unpublished open interest with
            # a figure above the gate would admit", never as a measured
            # loosening.
            was = sum(1 for q in snap.quotes if passes_liquidity(q, config))
            now_ = sum(1 for q in out.quotes if passes_liquidity(q, config))
            print(f"      R3-liquid contracts in the whole book: {was} -> "
                  f"{now_} ({now_ - was:+d}) -- BEST CASE: the model answers "
                  f"open interest 500 against min_open_interest "
                  f"{config['min_open_interest']:.0f}, so every row blocked "
                  f"only by an unpublished figure is admitted by construction")

    # The greek half on its own, because the PRD's "+0.078" assumes the WHOLE
    # book reaches 100% coverage and the venue answers twenty symbols a
    # request. Both cannot be true at once, and this is the arithmetic.
    perfect = (0.35 * max(0.0, 1.0 - snap.data_age_s / 1200.0)
               + 0.25 * 1.0 + 0.20 * before.quotable_share + 0.20 * 0.85)
    print()
    print(f"  greek coverage {before.greek_coverage:.3f} -> 1.000 across the "
          f"WHOLE book would give data {perfect:.3f} "
          f"({perfect - before.score:+.3f})")
    print(f"  ...which needs {len(snap.quotes)} contracts at 20 a request = "
          f"{-(-len(snap.quotes) // 20)} requests a cycle")

    # And what that does to the trade score the bot has actually recorded.
    # `score_contract` closes the product as
    # `conviction * flow * precedent * regime * gamma * data`, so the data term
    # is a straight multiplier and the change is exactly the ratio above. The
    # `min(1.0, ...)` clamp cannot bind anywhere near these levels.
    observed = _observed_confidences()
    if observed:
        best900, _ = apply_overlay(snap, _best_case_overlay(snap, symbols, 900.0),
                                   asked=symbols)
        worst, _ = apply_overlay(snap, _best_case_overlay(snap, symbols, 3600.0),
                                 asked=symbols)
        up = assess_data(best900).score / before.score
        down = assess_data(worst).score / before.score
        lo, hi = min(observed), max(observed)
        mid = sorted(observed)[len(observed) // 2]
        print()
        print(f"  the {len(observed)} trade scores this bot has actually "
              f"recorded run {lo:.4f} to {hi:.4f}, median {mid:.4f}")
        # ESTIMATE, and the label is not modesty. The scores are real and
        # recorded; the multiplier is computed from TODAY's book, whose greek
        # coverage and two-sided share are not those of the books that produced
        # them. What is sound is the FORM: `score_contract` closes the product
        # as `conviction * flow * precedent * regime * gamma * data`
        # (compute/decision.py), so the data term is a straight multiplier and
        # the `min(1.0, ...)` clamp does not bind at these levels. What is an
        # assumption is that the ratio transfers. Never quote the rows below as
        # a measurement of what the bot did.
        print("    PROJECTION: today's ratio applied to those past scores. "
              "The scores are recorded; the ratio is from this book, not "
              "theirs.")
        print(f"    at a 900s stamp  -> {lo * up:.4f} to {hi * up:.4f}, "
              f"median {mid * up:.4f}")
        print(f"    at a 3600s stamp -> {lo * down:.4f} to {hi * down:.4f}, "
              f"median {mid * down:.4f}")
        # Counted rather than asserted. An earlier draft of this line claimed
        # "the 0.40 bar is cleared by neither", which was simply false -- the
        # recorded maximum is above it -- and a specific, plausible and wrong
        # statement is worse on a report than none.
        # The bar this configuration actually acts on, from
        # `decision_levels`, not the module constant: learning mode is on
        # permanently here and lowers it.
        bar = decision_levels(config)[1]
        n0 = sum(1 for c in observed if c >= bar)
        n1 = sum(1 for c in observed if c * up >= bar)
        n2 = sum(1 for c in observed if c * down >= bar)
        print(f"    clearing the {bar:.2f} act threshold: {n0} measured, "
              f"{n1} projected at a 900s stamp, {n2} projected at a 3600s "
              f"stamp")


def _observed_confidences() -> list[float]:
    """Every trade score the live Strategy Lab has written down. Read-only.

    Real recorded output, not a simulation: `best_confidence` on a `beat`
    event is the highest score any contract reached in that five-minute
    bucket. Absent file, empty list -- this is a report, not a gate.
    """
    path = Path.home() / ".trading-bot" / "lab_events.jsonl"
    if not path.exists():
        return []
    out: list[float] = []
    with path.open() as fh:
        for line in fh:
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            if ev.get("event") == "beat" and ev.get("best_confidence") is not None:
                out.append(float(ev["best_confidence"]))
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--live", action="store_true",
                    help="also fetch one real Nasdaq chain (one request)")
    ap.add_argument("--spot", type=float, default=None)
    args = ap.parse_args(argv)

    config = load_config({"TBOT_DATA_DIR": tempfile.mkdtemp()})
    print("config: max_dte", config.get("max_dte"),
          "min_premium", config.get("min_premium"),
          "max_spread_fraction", config.get("max_spread_fraction"),
          "min_open_interest", config.get("min_open_interest"),
          "cap", f"{affordable_cap(config):.0f}")

    report("captured Cboe book 2026-09-03", _fixture_book(), config)
    if args.live:
        book = _live_book(args.spot)
        if book is not None:
            report("live Nasdaq chain", book, config)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
