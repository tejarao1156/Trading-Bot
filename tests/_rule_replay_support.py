"""Fixtures shared by the rule loop's replay tests (LEARNING-LOOP T1.3-T1.5, 17 Nov 2026).

Small synthetic books and bar files, built in a temporary folder. Nothing here reads the live
store. A bar file is written with the bot's own recorder (``BarBook``), so the replay reads
exactly the shape the bot writes. An option-book file is written with the bot's own schema.
"""
from __future__ import annotations

import copy
import datetime as dt
import json
import math
import random
from collections.abc import Iterable, Sequence
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from tbot.config import DEFAULTS
from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for
from tbot.research.option_book_replay import BookQuote, BookSnapshot
from tbot.shadow_learning.rules import schema as rules_schema
from tbot.shadow_learning.rules.frozen import FrozenConfig
from tbot.storage.bar_book import BarBook
from tbot.storage.config_table import NEVER_SHARED
from tbot.storage.option_book import DIR_NAME, SCHEMA

SESSIONS = [dt.date(2026, 11, 9), dt.date(2026, 11, 10), dt.date(2026, 11, 11),
            dt.date(2026, 11, 12), dt.date(2026, 11, 13), dt.date(2026, 11, 16)]
"""Six consecutive regular sessions (09:30-16:00 Eastern). Veterans Day trades."""

FINAL_LAG_S = 25.0
"""Seconds after a minute ends at which the recorded bar became final: the bar book confirms a
minute on the first cycle after it closes (the recorded 09:30 bar of 16 Nov 2026 was first seen
and final at 09:31:25)."""

SOURCE = "webull"


def minute_bars(day: dt.date, *, seed: int, start: float = 380.0, drift: float = 0.0,
                n: int = 390) -> list[Bar]:
    """``n`` one-minute bars of ``day`` from its open, a seeded random walk."""
    session = session_for(day)
    assert session is not None, f"{day} is not a session"
    rng = random.Random(seed)
    price = start
    out: list[Bar] = []
    for i in range(n):
        ts = (session.open + dt.timedelta(minutes=i)).astimezone(ET)
        step = rng.gauss(drift, 0.12)
        o = price
        c = max(1.0, o + step)
        hi = max(o, c) + abs(rng.gauss(0, 0.03))
        lo = min(o, c) - abs(rng.gauss(0, 0.03))
        out.append(Bar(ts=ts, open=round(o, 4), high=round(hi, 4), low=round(lo, 4),
                       close=round(c, 4), volume=float(1000 + rng.randrange(500))))
        price = c
    return out


def write_bars(data_dir: Path, bars_by_day: dict[dt.date, Sequence[Bar]], *,
               source: str = SOURCE, symbol: str = "TSLA", lag_s: float = FINAL_LAG_S,
               seen_early_s: float = 0.0) -> BarBook:
    """Record each bar as the bot does: a version, then a final line ``lag_s`` after its close.

    ``seen_early_s`` puts the version's first sight that many seconds BEFORE its final line (the
    bot saw the closed bar on one cycle and confirmed it final on a later one). The recorder
    writes closed bars only, so the first sight cannot precede the end of the bar's minute:
    ``seen_early_s`` may not exceed ``lag_s``. At the default 0 the two instants are one, as most
    of the live recording's bars are; a test of the final gate needs them apart, because with
    ``first_seen == final_at`` a reader that gated on first sight instead of on the final line
    could not be told apart (G7 review B6)."""
    if seen_early_s > lag_s:
        raise ValueError("a bar is recorded only once its minute has ended: "
                         f"seen_early_s {seen_early_s} may not exceed lag_s {lag_s}")
    book = BarBook(data_dir)
    for bars in bars_by_day.values():
        for bar in bars:
            seen = bar.ts + dt.timedelta(minutes=1, seconds=lag_s)
            first = seen - dt.timedelta(seconds=seen_early_s)
            book.record_versions(symbol=symbol, source=source, endpoint="api.webull.com",
                                 delay_minutes=0.0, bars=[bar], first_seen=first, at=first)
            book.record_final(symbol=symbol, source=source, endpoint="api.webull.com",
                              delay_minutes=0.0, bar=bar, final_at=seen, confirmed_by=seen)
    assert book.write_failures == 0, book.last_error
    return book


def occ(expiry: dt.date, right: str, strike: float, root: str = "TSLA") -> str:
    return f"{root}{expiry:%y%m%d}{right}{round(strike * 1000):08d}"


def book_quote(*, at: dt.datetime, expiry: dt.date, right: str = "C", strike: float = 390.0,
               bid: float | None = 4.0, ask: float | None = 4.1, delta: float | None = 0.40,
               iv: float | None = 0.50, iv_known: bool | None = True,
               open_interest: float | None = 2500.0, open_interest_known: bool | None = True,
               theta: float | None = -0.05, vega: float | None = 0.20,
               vega_known: bool | None = True, gamma: float | None = 0.01,
               spot: float | None = 380.0, source: str = "webull_chain",
               bid_size: float | None = 20.0, ask_size: float | None = 20.0,
               quote_age_s: float | None = 5.0, quoted_at: dt.datetime | None = None,
               publisher_stamped: bool | None = True, key: str | None = None,
               ingest_ts: dt.datetime | None = None,
               data_age_s: float | None = 3.0, age_is_measured: bool | None = True,
               assumed_delay_s: float | None = None) -> BookQuote:
    """One recorded row as the replay reads it."""
    mid = None if bid is None or ask is None or ask < bid else round((bid + ask) / 2.0, 6)
    return BookQuote(
        occ_symbol=occ(expiry, right, strike), snapshot_key=key or f"{source}@{at.isoformat()}",
        taken_at=at, source=source, expiry=expiry, right=right, strike=strike, bid=bid, ask=ask,
        bid_size=bid_size, ask_size=ask_size, recorded_mid=mid, theta=theta, delta=delta,
        greeks_source="vendor", spot=spot, underlying_realtime=True, data_age_s=data_age_s,
        age_is_measured=age_is_measured, assumed_delay_s=assumed_delay_s,
        quote_age_s=quote_age_s, field_sources=None,
        ingest_ts=ingest_ts or at + dt.timedelta(seconds=3), open_interest=open_interest,
        open_interest_known=open_interest_known, iv=iv, iv_known=iv_known, gamma=gamma,
        vega=vega, vega_known=vega_known,
        quoted_at=quoted_at if quoted_at is not None else at - dt.timedelta(seconds=5),
        publisher_stamped=publisher_stamped)


def book_snapshot(at: dt.datetime, quotes: Iterable[BookQuote], *,
                  source: str = "webull_chain") -> BookSnapshot:
    rows = {q.occ_symbol: q for q in quotes}
    return BookSnapshot(taken_at=at, snapshot_key=f"{source}@{at.isoformat()}", source=source,
                        session_date=at.astimezone(ET).date(), quotes=rows)


# ------------------------------------------------------------------ parquet option book
def _row(q: BookQuote, *, recorded_at: dt.datetime | str | None = "ingest") -> dict:
    ingest = q.ingest_ts or q.taken_at
    return {
        "snapshot_key": q.snapshot_key, "occ_symbol": q.occ_symbol, "root": "TSLA",
        "right": q.right, "strike": q.strike, "expiry": q.expiry,
        "dte": (q.expiry - q.taken_at.astimezone(ET).date()).days,
        "bid": q.bid, "ask": q.ask, "bid_size": q.bid_size, "ask_size": q.ask_size,
        "mid": q.recorded_mid, "last": None, "last_trade_at": None, "volume": None,
        "volume_known": False, "open_interest": q.open_interest,
        "open_interest_known": q.open_interest_known, "iv": q.iv, "iv_known": q.iv_known,
        "delta": q.delta, "gamma": q.gamma, "theta": q.theta, "vega": q.vega,
        "vega_known": q.vega_known, "snapshot_ts": q.taken_at, "ingest_ts": ingest,
        "market_date": q.taken_at.astimezone(ET).date(), "source": q.source, "spot": q.spot,
        "underlying_last": q.spot, "underlying_realtime": q.underlying_realtime,
        "data_age_s": q.data_age_s, "age_is_measured": q.age_is_measured,
        "assumed_delay_s": q.assumed_delay_s, "publisher_stamped": q.publisher_stamped,
        "greeks_source": q.greeks_source, "greeks_solved_at": None, "solved_rate": None,
        "solved_rate_source": None, "quoted_at": q.quoted_at, "quote_age_s": q.quote_age_s,
        "field_sources": q.field_sources,
        "recorded_at": ingest if recorded_at == "ingest" else recorded_at,
        "fetched_at": None, "carried": None,
        "session_phase": None, "book_scope": None,
        "delta_known": None, "gamma_known": None, "theta_known": None,
    }


def write_option_book(root: Path, quotes: Iterable[BookQuote], *, name: str = "book-0001-aaaa",
                      recorded_at: dt.datetime | str | None = "ingest") -> list[Path]:
    """Write ``quotes`` as parquet under ``root/option_book/date=<Eastern date>/``."""
    by_day: dict[dt.date, list[dict]] = {}
    for q in quotes:
        by_day.setdefault(q.taken_at.astimezone(ET).date(), []).append(
            _row(q, recorded_at=recorded_at))
    written: list[Path] = []
    for day, rows in by_day.items():
        directory = root / DIR_NAME / f"date={day.isoformat()}"
        directory.mkdir(parents=True, exist_ok=True)
        trimmed = [{f.name: r[f.name] for f in SCHEMA} for r in rows]
        path = directory / f"{name}.parquet"
        pq.write_table(pa.Table.from_pylist(trimmed, schema=SCHEMA), path)
        written.append(path)
    return written


def finite(x: float | None) -> bool:
    return x is not None and math.isfinite(x)


# ------------------------------------------------------------------ rules, chains, paths

SEED_DIR = Path(__file__).resolve().parents[1] / "rules" / "seed"
PRE_SAME_DAY_SEEDS = Path(__file__).resolve().parent / "fixtures" / "rule_seeds_before_same_day"
"""See ``tests/_rule_loop_support.PRE_SAME_DAY_SEEDS``: three seeds as they were before 18 Nov 2026."""
PRE_21_NOV_SEEDS = Path(__file__).resolve().parent / "fixtures" / "rule_seeds_before_21_nov"
"""See ``tests/_rule_loop_support.PRE_21_NOV_SEEDS``: ``macd_rsi@base`` as the SHIPPED DEFAULTS run it (the
live file follows the operator's shadow rows since 21 Nov 2026, so a default-freeze test reads this copy)."""


def make_frozen(**over) -> FrozenConfig:
    """A frozen config from the shipped defaults, with ``over`` laid over them.

    ``long_term_same_day_only`` is False unless ``over`` says otherwise: these tests exercise the
    replay on a ``long_term`` that carries a lot overnight and on one that does not, as they were
    written before LONG-TERM-SAME-DAY (18 Nov 2026); see ``_rule_loop_support.PRE_SAME_DAY_SEEDS``."""
    values = {k: v for k, v in DEFAULTS.items() if k not in NEVER_SHARED}
    values["long_term_same_day_only"] = False
    # 27 Nov 2026 (LONG-TERM-FIRST-ENTRY): R23 refuses a `long_term` buy before 09:50 ET when the freeze holds the key at 20.0, and these tests buy at
    # 09:3x ET; they were written for the first buy from 09:31 (the key's rollback value, 1.0). The replay applying R23 is tested in
    # `tests/test_long_term_first_entry.py`.
    values["long_term_first_entry_min"] = 1.0
    values.update(over)
    return FrozenConfig(values)


def make_rule(seed: str, frozen: FrozenConfig | None = None, **blocks):
    """A validated rule from ``rules/seed/<seed>.json`` with whole blocks replaced.

    ``blocks`` replaces a header field or merges into an object block: ``exit={"agree": 2}``
    changes that one key of the exit block; ``rule_id="x"`` replaces the header field.
    """
    before = next((folder / f"{seed}.json" for folder in (PRE_SAME_DAY_SEEDS, PRE_21_NOV_SEEDS)
                   if (folder / f"{seed}.json").exists()), SEED_DIR / f"{seed}.json")
    raw = json.loads(before.read_text(encoding="utf-8"))
    raw = copy.deepcopy(raw)
    if raw["status_wanted"] == "control" and set(blocks) - {"rule_id", "status_wanted"}:
        # a control copies a live strategy as the freeze runs it (G1's check); any changed block
        # is a different rule
        raw["status_wanted"] = "candidate"
        raw["rule_id"] = blocks.get("rule_id", seed.replace("@base", "@variant"))
    for key, value in blocks.items():
        if isinstance(value, dict) and isinstance(raw.get(key), dict) and key != "paper_setting":
            raw[key].update(value)
        else:
            raw[key] = value
    if blocks.get("status_wanted") is None and "rule_id" in blocks:
        raw["status_wanted"] = "candidate" if raw["status_wanted"] == "control" else raw[
            "status_wanted"]
    result = rules_schema.validate_rule(raw, frozen=frozen or make_frozen())
    assert isinstance(result, rules_schema.Refusal) is False, result
    return result


def path_bars(day: dt.date, closes: Sequence[float], start: float) -> list[Bar]:
    """One-minute bars of ``day`` whose closes are ``closes``; each opens at the last close."""
    open_at = session_for(day).open
    out: list[Bar] = []
    prev = start
    for i, close in enumerate(closes):
        ts = (open_at + dt.timedelta(minutes=i)).astimezone(ET)
        out.append(Bar(ts=ts, open=prev, high=max(prev, close) + 0.02,
                       low=min(prev, close) - 0.02, close=close, volume=1000.0))
        prev = close
    return out


def history_bars(seed: int = 7) -> list[Bar]:
    """Five earlier sessions of bars (9-13 Nov 2026), so the five-minute chart has converged."""
    return [b for d in SESSIONS[:-1] for b in minute_bars(d, seed=seed)]


def history_end() -> float:
    return history_bars()[-1].close


def down_then_flat() -> list[float]:
    """40 minutes down at 0.05 a minute, then 5 flat: on the history above, a MACD/RSI call
    signal at 10:15 (found by search; ``test_rule_interpreter`` pins that it still is one)."""
    p = history_end()
    closes = []
    for _ in range(40):
        p -= 0.05
        closes.append(p)
    closes.extend([p] * 20)
    return closes


def rising_open() -> list[float]:
    """A session that rises about 0.5% in its first 20 minutes and then holds."""
    start = history_end()
    closes = [start + (start * 0.005) * min(i + 1, 20) / 20 for i in range(60)]
    return closes


def chain(at: dt.datetime, *, spot: float = 380.0, expiry: dt.date = dt.date(2026, 12, 18),
          price_scale: float = 1.0, **over) -> list[BookQuote]:
    """A small recorded chain: calls and puts at several strikes and two expiries.

    The 395 and 400 calls and the 365 put are the ones inside long_term's delta band that cost
    under $1,000; spreads are a nickel on the far expiry and two cents on the near one, because the
    cost gate (R6) refuses a round trip dearer than a quarter of the target: a $20 spread on a
    $980 contract is refused by the live rules, as it should be."""
    rows = []
    for exp, mult, tick in ((expiry, 1.0, 0.05), (dt.date(2026, 11, 20), 0.35, 0.02)):
        for right, strike, ask, delta in (("C", 395.0, 9.8, 0.36), ("C", 370.0, 22.3, 0.70),
                                          ("C", 400.0, 8.1, 0.31), ("P", 365.0, 9.7, -0.35),
                                          ("P", 390.0, 21.3, -0.68)):
            px = round(ask * mult * price_scale, 2)
            rows.append(book_quote(at=at, expiry=exp, right=right, strike=strike,
                                   bid=round(px - tick, 2), ask=px, delta=delta, spot=spot,
                                   **over))
    return rows
