"""``scripts/compare_webull_chain.py`` judged agreement on numbers that were not
comparable. Four ways, found by reading the code and confirmed live:

* A one-sided Webull row (bid 0.0) passed ``quote_from_snapshot``, which rejects
  only an ABSENT bid or ask. Its "mid" was half the ask, so ``|mid - premium|``
  was large and the agreement median said two books disagreed when they did not.
* A crossed row (bid > ask) produced a negative spread, and ``min()`` reported it
  as "tightest in the ladder".
* ``_spot()`` asked ``/api/market`` for ``underlying_realtime`` and
  ``underlying_last``, which it does not serve. Measured by read-only curl:
  both absent, ``spot`` 379.15 (the delayed chain's), ``realtime_spot``
  378.53. The ladder was centred on the delayed number.
* Section 3 compared the bot's premiums against a live Webull mid without asking
  how old the bot's chain was. ``/api/market`` serves ``stale`` for exactly
  this; the script never read it, so a chain from yesterday's close could be
  scored as "disagreement" with this minute's book.

Every test drives ``main()`` end to end with the dashboard and the venue
replaced, so the wiring is exercised and not only a helper. Each guard is
tested in both directions: a good quote and a fresh chain are still compared.
"""
from __future__ import annotations

import datetime as dt
import importlib.util
import os
import pathlib
import sys
from typing import ClassVar

import pytest

from tbot.data.chain import occ_symbol
from tbot.data.webull_quotes import quote_from_snapshot

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "compare_webull_chain.py"
EXPIRY = dt.date(2026, 9, 25)


def _load():
    """Import the script by path without letting it touch this process's env.

    The script calls ``load_dotenv`` at import. In the main checkout that is the
    operator's real ``.env``, and leaking ``TBOT_WEBULL_QUOTES`` or a key into
    the test process would change what every later test sees. The environment is
    restored exactly as it was.
    """
    saved = dict(os.environ)
    try:
        spec = importlib.util.spec_from_file_location("compare_webull_chain", SCRIPT)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
    finally:
        os.environ.clear()
        os.environ.update(saved)
    return module


cmp = _load()


def _market(**over):
    """``/api/market`` as the live service serves it, fresh and in session."""
    body = {"available": True, "source": "cboe_delayed",
            "spot": 380.0, "realtime_spot": 380.0,
            "snapshot_ts": "2026-09-23T14:30:00+00:00",
            "data_age_s": 900.0, "age_at_least_s": 900.0,
            "age_is_measured": False, "assumed_delay_s": 900.0,
            "stale": False}
    body.update(over)
    return body


def _contracts(prems: dict[tuple[float, str], float]):
    return {"available": True, "spot": 380.0, "asof": "2026-09-23",
            "forward_contracts": [
                {"expiry": EXPIRY.isoformat(), "strike": k, "right": r,
                 "premium": p} for (k, r), p in prems.items()]}


class FakeVenue:
    """Stands in for ``WebullQuotes``. Records what it was asked for."""

    asked: ClassVar[list[str]] = []
    books: ClassVar[dict[tuple[float, str], tuple[float, float]]] = {}

    @classmethod
    def from_env(cls):
        return cls()

    def snapshot(self, symbols):
        FakeVenue.asked = list(symbols)
        out = {}
        for (strike, right), (bid, ask) in FakeVenue.books.items():
            sym = occ_symbol("TSLA", EXPIRY, right, strike)
            if sym in symbols:
                out[sym] = quote_from_snapshot(
                    {"symbol": sym, "bid": bid, "ask": ask,
                     "bid_size": 10, "ask_size": 10})
        return out


def _run(monkeypatch, capsys, market, contracts, books, width=0):
    FakeVenue.books = books
    FakeVenue.asked = []
    routes = {"/api/market": market, "/api/contracts": contracts}
    monkeypatch.setattr(cmp, "_api", lambda path: routes.get(path))
    monkeypatch.setattr(cmp, "WebullQuotes", FakeVenue)
    monkeypatch.setattr(sys, "argv", ["compare_webull_chain.py",
                                      "--expiry", EXPIRY.isoformat(),
                                      "--width", str(width)])
    rc = cmp.main()
    return rc, capsys.readouterr().out


def _median_line(out: str) -> str | None:
    for line in out.splitlines():
        if "|mid - bot premium|" in line:
            return line
    return None


# ------------------------------------------------ finding 78: one-sided/crossed
def test_a_one_sided_webull_quote_is_not_compared_as_if_its_mid_were_half_the_ask(
        monkeypatch, capsys):
    """Call 380: two-sided, mid 2.85 against premium 2.85 -- they agree.
    Put 380: bid 0.00, ask 4.00, premium 3.90. Read as a quote its "mid" is
    2.00 and the diff 1.90, which with two rows IS the reported median."""
    rc, out = _run(monkeypatch, capsys, _market(),
                   _contracts({(380.0, "C"): 2.85, (380.0, "P"): 3.90}),
                   {(380.0, "C"): (2.80, 2.90), (380.0, "P"): (0.0, 4.00)})
    assert rc == 0
    line = _median_line(out)
    assert line is not None, out
    assert "median $0.000" in line and "over 1 contracts" in line, (
        f"a one-sided quote was scored as disagreement:\n{out}")
    assert "one-sided/crossed" in out


def test_a_crossed_webull_quote_is_not_reported_as_the_tightest_spread(
        monkeypatch, capsys):
    rc, out = _run(monkeypatch, capsys, _market(),
                   _contracts({(380.0, "C"): 2.85, (380.0, "P"): 2.95}),
                   {(380.0, "C"): (2.80, 2.90), (380.0, "P"): (3.00, 2.90)})
    assert rc == 0
    tight = [ln for ln in out.splitlines() if "tightest in the ladder" in ln]
    assert tight, out
    assert "$-" not in tight[0], f"a crossed book was called tightest:\n{out}"
    assert "$0.100" in tight[0]


def test_a_two_sided_quote_is_still_compared(monkeypatch, capsys):
    """The other direction: the guard must not drop a real two-sided market,
    including a locked one (bid == ask), which is a price, not an error."""
    rc, out = _run(monkeypatch, capsys, _market(),
                   _contracts({(380.0, "C"): 2.85, (380.0, "P"): 3.10}),
                   {(380.0, "C"): (2.80, 2.90), (380.0, "P"): (3.00, 3.00)})
    assert rc == 0
    line = _median_line(out)
    assert line is not None and "over 2 contracts" in line, out
    assert "one-sided/crossed" not in out


# ------------------------------------------ finding 79: which spot, which instant
def test_the_ladder_is_centred_on_the_realtime_spot_not_the_delayed_chain_spot(
        monkeypatch, capsys):
    """The values measured live: chain 379.15, real time 378.5275. On a $2.50
    grid the first centres at 380.0 and the second at 377.5."""
    _run(monkeypatch, capsys, _market(spot=379.15, realtime_spot=378.5275),
         _contracts({}), {})
    centre = occ_symbol("TSLA", EXPIRY, "C", 377.5)
    assert FakeVenue.asked and FakeVenue.asked[0] == centre, (
        f"ladder centred on the delayed chain spot: asked {FakeVenue.asked}")


def test_a_chain_spot_fallback_is_named_as_the_delayed_chain(monkeypatch, capsys):
    """No real-time consensus: the chain's number is still usable to place a
    ladder, but it must say what it is rather than print as "spot"."""
    rc, out = _run(monkeypatch, capsys,
                   _market(spot=380.0, realtime_spot=None),
                   _contracts({(380.0, "C"): 2.85}),
                   {(380.0, "C"): (2.80, 2.90)})
    assert rc == 0
    assert FakeVenue.asked[0] == occ_symbol("TSLA", EXPIRY, "C", 380.0)
    assert "delayed chain" in out


def test_a_stale_bot_chain_is_not_scored_as_agreement_with_a_fresh_webull_mid(
        monkeypatch, capsys):
    """The live dashboard at the time of the finding: ``stale`` True, the chain
    ~14 hours behind. A premium that old against a live mid measures time,
    not whether two sources agree."""
    rc, out = _run(monkeypatch, capsys,
                   _market(stale=True, data_age_s=50921.6,
                           age_at_least_s=77821.6),
                   _contracts({(380.0, "C"): 2.10}),
                   {(380.0, "C"): (2.80, 2.90)})
    assert rc == 0
    assert _median_line(out) is None, (
        f"a stale chain was scored against a live book:\n{out}")
    assert "stale" in out


def test_an_unknown_chain_age_is_not_read_as_fresh(monkeypatch, capsys):
    """Unknown is not zero: a market body with no ``stale`` field is not a
    fresh chain."""
    market = _market()
    del market["stale"]
    rc, out = _run(monkeypatch, capsys, market,
                   _contracts({(380.0, "C"): 2.85}),
                   {(380.0, "C"): (2.80, 2.90)})
    assert rc == 0
    assert _median_line(out) is None, out


def test_a_fresh_bot_chain_is_still_scored(monkeypatch, capsys):
    rc, out = _run(monkeypatch, capsys, _market(),
                   _contracts({(380.0, "C"): 2.85}),
                   {(380.0, "C"): (2.80, 2.90)})
    assert rc == 0
    line = _median_line(out)
    assert line is not None and "over 1 contracts" in line, out


@pytest.mark.parametrize("market", [None, {"available": False}])
def test_no_spot_from_the_dashboard_still_exits_cleanly(monkeypatch, capsys, market):
    rc, out = _run(monkeypatch, capsys, market, _contracts({}), {})
    assert rc == 2
    assert "no spot" in out
