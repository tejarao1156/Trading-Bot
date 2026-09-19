#!/usr/bin/env python
"""What PRD T6 did to the data score, measured over the bot's own recorded book.

T6 changed ``assess_data``'s greek term from ``len(snap.usable_for_gex()) /
total`` -- gamma AND open interest, over the WHOLE chain -- to gamma alone over
the tradeable band. That term is 0.25 of a score which MULTIPLIES every
contract's confidence and which gates ``is_tradeable`` at 0.60, so the size of
the change is a trading-path fact and has to be measured rather than asserted.

WHY THIS SCRIPT EXISTS, which is the uncomfortable part.
    The commit that made the change reported "old median 0.640 -> new median
    0.708, ratio 1.1062 (min 0.537->0.604, max 0.655->0.722)" over 2,963
    recorded snapshots, under the heading "IT WAS MEASURED". Half of that is a
    measurement and half is not, and this script separates them.

    The NEW triple is real: 0.604 / 0.708 / 0.722 reproduces here EXACTLY.
    The OLD triple is not. Its three deltas are +0.067, +0.068 and +0.067 --
    one constant to within a rounding unit, and that constant is
    ``0.25 * (1.0 - 0.732)``, with 0.732 the PRD's whole-book figure for ONE
    live 2,293-row book. Holding the greek term at 0.732 over these same
    snapshots returns 0.537 / 0.640 / 0.655, the retracted triple, exactly;
    that reproduction is computed on every run and reported under
    ``retracted.reproduced_from_the_constant`` rather than asserted here.

    A before-distribution that is the after-distribution with one term pinned
    is an arithmetic shift wearing a measurement's clothes.

WHAT IS ON DISK AND WHAT IS NOT.
    EXACT. The NEW term is fully reconstructible. The traded band
    (``TradeableBand.from_config``: 1-45 DTE, 0.08 <= |delta| <= 0.65) is a
    strict subset of the RECORDING band the option-book parquet holds
    (``option_book_min_abs_delta`` 0.02 to ``option_book_max_abs_delta`` 0.70,
    DTE <= ``max_dte``), so every row the new term scores is on disk. So are
    the two terms beside it: ``chain_summary`` records the quotable share
    (``contracts_usable / contracts_seen``) and the age the score was computed
    at, per snapshot, as the engine saw them.

    NOT ON DISK. The OLD term is not, and cannot be made so. It needed the
    WHOLE book -- every deep-ITM and far-wing row -- and the parquet holds only
    the recording band. ``chain_summary.contracts_usable`` does not rescue it:
    that column is ``len(snap.quotable())`` (``storage/history.py:144``), the
    two-sided share, not ``usable_for_gex()``.

    THE STAND-IN, and its direction. The closest reconstructible thing is
    ``gamma > 0 AND open_interest > 0`` over the RECORDED band. That band
    excludes precisely the deep-ITM and far-wing rows whose coverage is worst,
    so the stand-in OVERSTATES the old term -- median 0.946 here against the
    PRD's whole-book 0.732 on its one live book. An overstated old term means
    an understated lift. Every figure this script prints under "bounded" is
    therefore a LOWER bound, and it says so in the output rather than leaving a
    reader to work it out.

Read-only. It opens the operator's SQLite with ``mode=ro`` and the parquet
dataset for reading; it writes nothing but its own JSON artefact, and only when
asked with ``--write``.

Run::

    ./.venv/bin/python scripts/measure_t6_greek_term.py
    ./.venv/bin/python scripts/measure_t6_greek_term.py --write
"""
from __future__ import annotations

import argparse
import collections
import datetime as dt
import json
import os
import pathlib
import sqlite3
import statistics as st
import sys

SRC = pathlib.Path(__file__).resolve().parents[1] / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from tbot.compute.confidence import (  # noqa: E402
    DEFAULT_BAND,
    TradeableBand,
    assess_data,
)
from tbot.config import DEFAULTS  # noqa: E402
from tbot.data.chain import ChainSnapshot, OptionQuote  # noqa: E402

ARTEFACT = (pathlib.Path(__file__).resolve().parents[1] / "docs" / "measurements"
            / "t6_greek_term_over_the_recorded_book.json")

# The constant the retracted figures were produced from, and the offset it
# implies. Written down because the offset is the signature: a before/after
# whose min, median and max all move by the SAME amount is a constant, not a
# distribution, and that is the only thing that made the substitution visible.
RETRACTED_CONSTANT = 0.732
GREEK_WEIGHT = 0.25
RETRACTED_OFFSET = round(GREEK_WEIGHT * (1.0 - RETRACTED_CONSTANT), 3)

# One source is what every recorded snapshot had, and `assess_data` charges
# 0.85 for it. Held fixed so the ONLY thing that differs between the two scores
# below is the greek term.
ONE_SOURCE_AGREEMENT = 0.85

# The two triples the retracted claim quoted, as (min, median, max), so the
# reproduction below is a comparison against the published numbers rather than
# against a memory of them.
RETRACTED_OLD = {"min": 0.537, "median": 0.640, "max": 0.655}
RETRACTED_NEW = {"min": 0.604, "median": 0.708, "max": 0.722}
RETRACTED_POPULATION = 2963


def _how_it_was_shown(from_constant: list[float], new_scores: list[float],
                      joined: int) -> str:
    """State what this run actually reproduced, rather than what it once did.

    Computed, not typed: the population grows every cycle the bot runs, so a
    sentence claiming an exact match has to be re-earned on each run or it
    becomes the same kind of remembered figure this whole artefact exists to
    replace.
    """
    def cmp(values: list[float], claimed: dict) -> tuple[str, float]:
        got = _summary(values)
        worst = max(abs(got[k] - claimed[k]) for k in ("min", "median", "max"))
        return ("EXACTLY" if worst == 0.0
                else f"to within {worst:.3f}"), worst

    new_word, _ = cmp(new_scores, RETRACTED_NEW)
    old_word, _ = cmp(from_constant, RETRACTED_OLD)
    return (
        f"over {joined} snapshots (the claim quoted {RETRACTED_POPULATION}): "
        f"the retracted NEW triple "
        f"{RETRACTED_NEW['min']}/{RETRACTED_NEW['median']}/{RETRACTED_NEW['max']} "
        f"reproduces from this replay {new_word}, which is why the NEW side is "
        f"believed; the retracted OLD triple "
        f"{RETRACTED_OLD['min']}/{RETRACTED_OLD['median']}/{RETRACTED_OLD['max']} "
        f"reproduces {old_word} from the SAME snapshots with the greek term "
        f"held at the constant, which is why the OLD side is not a measurement"
    )


def _score(*, age: float, greek: float, quotable: float,
           max_staleness_s: float) -> float:
    """``assess_data``'s arithmetic, over terms read off the record.

    Not a paraphrase on trust: :func:`_check_the_closed_form` runs this against
    ``assess_data`` itself on a constructed snapshot before any of it is
    believed, and the script exits non-zero if they disagree.
    """
    freshness = max(0.0, 1.0 - age / max(max_staleness_s, 1.0))
    return round(min(max(0.35 * freshness + GREEK_WEIGHT * greek
                         + 0.20 * quotable + 0.20 * ONE_SOURCE_AGREEMENT,
                         0.0), 1.0), 3)


def _check_the_closed_form(max_staleness_s: float) -> None:
    """Prove the closed form above IS `assess_data`, on a snapshot it can score.

    A measurement script that reimplements the thing it measures has measured
    its own copy. One fully-covered, fully-quotable, in-band contract makes
    every term 1.0 except freshness, so agreement with `assess_data` pins the
    weights and the rounding together.
    """
    at = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)
    quote = OptionQuote(
        occ_symbol="TSLA260925C00370000", root="TSLA",
        expiry=dt.date(2026, 9, 25), right="C", strike=370.0,
        bid=5.0, ask=5.2, bid_size=None, ask_size=None, last=5.1,
        volume=10.0, open_interest=500.0, iv=0.44,
        delta=0.45, gamma=0.012, theta=-0.05, vega=0.22,
    )
    for age in (0.0, 900.0, 5000.0):
        # `data_age_s` is derived, not a field: the age is
        # `ingest_ts - snapshot_ts`, which is the only way a snapshot can carry
        # one honestly.
        snap = ChainSnapshot(
            source="nasdaq_chain", snapshot_ts=at,
            ingest_ts=at + dt.timedelta(seconds=age),
            spot=368.0, quotes=[quote])
        theirs = assess_data(snap, max_staleness_s=max_staleness_s,
                             band=DEFAULT_BAND)
        mine = _score(age=age, greek=theirs.greek_coverage,
                      quotable=theirs.quotable_share,
                      max_staleness_s=max_staleness_s)
        if mine != theirs.score:
            raise SystemExit(
                f"the closed form has drifted from assess_data at age {age}: "
                f"{mine} vs {theirs.score}")


def _summary(values: list[float]) -> dict:
    return {"n": len(values), "min": round(min(values), 4),
            "median": round(st.median(values), 4), "max": round(max(values), 4)}


def measure(home: pathlib.Path) -> dict:
    import pyarrow.dataset as ds

    band = TradeableBand.from_config(DEFAULTS)
    max_staleness_s = float(DEFAULTS["max_chain_staleness_s"])
    record_lo = float(DEFAULTS["option_book_min_abs_delta"])
    record_hi = float(DEFAULTS["option_book_max_abs_delta"])
    _check_the_closed_form(max_staleness_s)

    conn = sqlite3.connect(f"file:{home / 'tbot.sqlite3'}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    summary_by_key: dict[tuple[str, str], dict] = {}
    for row in conn.execute(
            "SELECT snapshot_ts, source, contracts_seen, contracts_usable, "
            "data_age_s FROM chain_summary"):
        summary_by_key[(row["source"], row["snapshot_ts"])] = dict(row)
    conn.close()

    dataset = ds.dataset(home / "parquet" / "option_book", format="parquet",
                         partitioning="hive")
    names = ["snapshot_ts", "source", "dte", "delta", "gamma",
             "open_interest", "open_interest_known"]
    table = dataset.to_table(columns=names)
    col = {n: table.column(n).to_pylist() for n in names}

    # per (source, snapshot_ts): recorded n, recorded gamma&oi,
    #                            band n, band gamma>0, band oi published & >0
    tally: dict[tuple, list[int]] = collections.defaultdict(lambda: [0, 0, 0, 0, 0])
    for i in range(table.num_rows):
        dte, delta = col["dte"][i], col["delta"][i]
        if dte is None or delta is None:
            continue
        a = abs(delta)
        gamma = col["gamma"][i] or 0.0
        oi = col["open_interest"][i] or 0.0
        oi_known = col["open_interest_known"][i]
        if not (record_lo <= a <= record_hi):
            continue
        v = tally[(col["source"][i], col["snapshot_ts"][i])]
        v[0] += 1
        if gamma > 0 and oi > 0:
            v[1] += 1
        if band.dte_min <= dte <= band.dte_max and band.abs_delta_min <= a <= band.abs_delta_max:
            v[2] += 1
            if gamma > 0:
                v[3] += 1
            if oi_known and oi > 0:
                v[4] += 1

    per_source: dict[str, dict[str, list]] = collections.defaultdict(
        lambda: {"band_gamma": [], "band_oi": [], "band_n": [], "stand_in": []})
    old_scores: list[float] = []
    new_scores: list[float] = []
    from_constant: list[float] = []
    crossings: list[dict] = []
    stamps: list[str] = []
    joined = 0
    for (source, ts), (rec_n, rec_usable, band_n, band_g, band_oi) in tally.items():
        key = (source, ts.replace(tzinfo=dt.UTC).isoformat())
        row = summary_by_key.get(key)
        if row is None or not rec_n or not row["contracts_seen"]:
            continue
        joined += 1
        stamps.append(key[1])
        stand_in = rec_usable / rec_n
        # The empty-band fallback is `assess_data`'s own: the whole-book metric.
        new_greek = (band_g / band_n) if band_n else stand_in
        bucket = per_source[source]
        bucket["stand_in"].append(stand_in)
        bucket["band_gamma"].append(new_greek)
        if band_n:
            bucket["band_oi"].append(band_oi / band_n)
            bucket["band_n"].append(band_n)
        age = float(row["data_age_s"] or 0.0)
        quotable = row["contracts_usable"] / row["contracts_seen"]
        old = _score(age=age, greek=stand_in, quotable=quotable,
                     max_staleness_s=max_staleness_s)
        new = _score(age=age, greek=new_greek, quotable=quotable,
                     max_staleness_s=max_staleness_s)
        old_scores.append(old)
        new_scores.append(new)
        # The retracted "old" distribution, replayed as what it actually was:
        # this snapshot's NEW score with the greek term held at the constant.
        # Rounded per snapshot exactly as `assess_data` rounds, because that
        # rounding is why one of the three quoted figures is off by 0.001.
        freshness = max(0.0, 1.0 - age / max(max_staleness_s, 1.0))
        constant_raw = (0.35 * freshness + GREEK_WEIGHT * RETRACTED_CONSTANT
                        + 0.20 * quotable + 0.20 * ONE_SOURCE_AGREEMENT)
        from_constant.append(round(min(max(constant_raw, 0.0), 1.0), 3))
        if old < 0.60 <= new:
            crossings.append({"source": source, "snapshot_ts": key[1],
                              "data_age_s": age, "old": old, "new": new,
                              "inside_r9": age <= max_staleness_s})

    inside_r9 = [c for c in crossings if c["inside_r9"]]
    return {
        "what": ("PRD T6: what scoring the greek term over the tradeable band "
                 "did to the data score, over the bot's own recorded book"),
        "regenerate_with": "./.venv/bin/python scripts/measure_t6_greek_term.py --write",
        "measured_at": dt.datetime.now(dt.UTC).isoformat(),
        "population": {
            "store": str(home),
            "chain_summary_rows": len(summary_by_key),
            "option_book_rows": table.num_rows,
            "snapshots_joined": joined,
            "first_snapshot_ts": min(stamps),
            "last_snapshot_ts": max(stamps),
        },
        "config": {
            "traded_band": band.describe(),
            "recording_band_abs_delta": [record_lo, record_hi],
            "max_chain_staleness_s": max_staleness_s,
            "agreement_held_at": ONE_SOURCE_AGREEMENT,
        },
        "exact": {
            "note": ("reconstructible without assumption: the traded band is a "
                     "strict subset of the recording band the parquet holds"),
            "traded_band_gamma": {s: _summary(v["band_gamma"])
                                  for s, v in sorted(per_source.items())},
            "traded_band_open_interest": {s: _summary(v["band_oi"])
                                          for s, v in sorted(per_source.items())
                                          if v["band_oi"]},
            "traded_band_contracts": {s: _summary([float(x) for x in v["band_n"]])
                                      for s, v in sorted(per_source.items())
                                      if v["band_n"]},
        },
        "bounded": {
            "old_term_is_not_on_disk": (
                "the old term needed the WHOLE book; the parquet holds only the "
                "recording band, and chain_summary.contracts_usable is "
                "len(snap.quotable()) (storage/history.py:144), not usable_for_gex()"),
            "stand_in": ("gamma > 0 AND open_interest > 0 over the RECORDED band "
                         f"({record_lo}-{record_hi} |delta|)"),
            "stand_in_direction": (
                "the recording band excludes the deep-ITM and far-wing rows whose "
                "coverage is worst, so the stand-in OVERSTATES the old term and "
                "every figure here is a LOWER bound on the lift"),
            "stand_in_value": {s: _summary(v["stand_in"])
                               for s, v in sorted(per_source.items())},
            "score_old": _summary(old_scores),
            "score_new": _summary(new_scores),
            "ratio_of_medians": round(st.median(new_scores) / st.median(old_scores), 4),
            "distinct_per_snapshot_deltas": len(
                {round(n - o, 4) for o, n in zip(old_scores, new_scores, strict=True)}),
            "crossings_of_the_is_tradeable_floor": len(crossings),
            "crossings_inside_r9": len(inside_r9),
            "crossings": crossings[:20],
        },
        "retracted": {
            "claim": ("old median 0.640 -> new median 0.708, ratio 1.1062 "
                      "(min 0.537->0.604, max 0.655->0.722); 36 snapshots cross "
                      "the 0.60 floor, 9 of them inside R9"),
            "where": "commit 7c091da's message and the T6 test docstrings",
            "why_it_is_not_a_measurement": (
                f"the three pairs differ by +{RETRACTED_OFFSET:.3f}, +0.068 and "
                f"+{RETRACTED_OFFSET:.3f} -- one constant to within a rounding "
                f"unit, and that constant is {GREEK_WEIGHT:.2f} * (1.0 - "
                f"{RETRACTED_CONSTANT:.3f}). The old greek term was held "
                f"CONSTANT at the PRD's whole-book figure for ONE live "
                f"2,293-row book. `reproduced_from_the_constant` is the "
                f"demonstration, not the arithmetic: holding the term at "
                f"{RETRACTED_CONSTANT:.3f} over THESE snapshots returns the "
                f"retracted triple"),
            "constant": RETRACTED_CONSTANT,
            "offset": RETRACTED_OFFSET,
            "retracted_old_triple": RETRACTED_OLD,
            "retracted_new_triple": RETRACTED_NEW,
            "reproduced_from_the_constant": _summary(from_constant),
            "how_that_was_shown": _how_it_was_shown(
                from_constant, new_scores, joined),
            "is_the_constant_an_upper_bound": (
                "NO. It is one book's figure, not a ceiling on any other book's, "
                "so 36 and 9 are what that constant produces and not a proven "
                "upper bound on the true values"),
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--home", default=os.environ.get("TBOT_DATA_DIR",
                                                     "~/.trading-bot"))
    ap.add_argument("--write", action="store_true",
                    help=f"overwrite {ARTEFACT.name} with this run's figures")
    args = ap.parse_args(argv)

    home = pathlib.Path(args.home).expanduser()
    if not (home / "tbot.sqlite3").exists():
        print(f"no store at {home}; nothing to measure", file=sys.stderr)
        return 2

    report = measure(home)
    print(json.dumps(report, indent=2, sort_keys=False))
    if args.write:
        ARTEFACT.parent.mkdir(parents=True, exist_ok=True)
        ARTEFACT.write_text(json.dumps(report, indent=2, sort_keys=False) + "\n")
        print(f"\nwrote {ARTEFACT}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
