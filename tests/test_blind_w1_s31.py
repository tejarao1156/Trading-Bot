"""`account_snapshot.buying_power` and `friction_spent_today` had no test that could fail.

Blind run W1, survivor 31 (app-1 #13). `App._record_account` writes two columns
that nothing asserted on a book where getting them wrong shows:

* ``buying_power`` is ``book.float_equity(marks)`` -- equity with the swept
  reserve taken out, the number R2, R7 and R15 size against. On a book with no
  reserve it equals ``equity``, so every existing test would have passed with
  the column written as ``equity``.
* ``friction_spent_today`` is ``book.friction_spent(market_date(now))``. The
  only existing check read it as ``0.0`` on a flat book at 14:00 UTC, where the
  Eastern and UTC dates agree, so writing ``0.0`` or keying it by the UTC date
  also passed.

The auditor reinstated both mutations (``equity(marks)`` and ``0.0``) and ran
nine test modules covering the app, storage, the Postgres mirror and the float:
every one passed. The durable account curve is what `tbot --status` prints and
what the Postgres mirror copies, and it would have been corrupted silently.

The numbers below are worked by hand from the fills rather than read back off
the book, so the test does not merely restate the implementation.
"""
import datetime as dt

import pytest

from tbot import app as app_mod
from tbot.broker.base import Fill
from tbot.compute.timeto import market_date
from tbot.market_calendar import ET
from tbot.storage.trades import account_curve

SYMBOL = "TSLA260925C00370000"

# 20:30 and 21:34 Eastern on Friday 2026-09-18. The UTC date is already the
# 19th for both, which is the hour at which a UTC-keyed friction reads zero.
BUY_AT = dt.datetime(2026, 9, 18, 20, 30, tzinfo=ET).astimezone(dt.UTC)
SELL_AT = dt.datetime(2026, 9, 18, 20, 45, tzinfo=ET).astimezone(dt.UTC)
NOW = dt.datetime(2026, 9, 18, 21, 34, tzinfo=ET).astimezone(dt.UTC)


def _build(tmp_path):
    app = app_mod.build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    return app


def test_account_snapshot_buying_power_was_written_as_equity_and_friction_as_zero_or_utc_keyed(
        tmp_path):
    # The premise the mutation hides behind, stated so it cannot drift.
    assert NOW.date() == dt.date(2026, 9, 19)
    assert market_date(NOW) == dt.date(2026, 9, 18)

    app = _build(tmp_path)
    try:
        portfolio = app.engine.portfolio
        start = portfolio.book.cash
        assert portfolio.reserve == 0.0
        # Swept profit is anything above the float, which is the starting cash.
        assert portfolio.float_amount == pytest.approx(start)

        # Buy 2 at $1.25 with a $0.10 spread, then sell 1 at $3.25: a $200
        # realised gain, swept into the reserve, and one contract still held.
        assert portfolio.apply_fill(Fill(
            occ_symbol=SYMBOL, quantity=2, price=1.25, fees=0.65,
            filled_at=BUY_AT, spread_at_fill=0.10), fill_key="s31-buy")
        assert portfolio.apply_fill(Fill(
            occ_symbol=SYMBOL, quantity=-1, price=3.25, fees=0.65,
            filled_at=SELL_AT, spread_at_fill=0.10), fill_key="s31-sell")

        # cash   = start - 250 - 0.65 + 325 - 0.65           = start + 73.70
        # sweep  = equity at cost (73.70 + 125) above float  = 198.70
        # marked = start + 73.70 + 200 (1 contract at $2.00)  = start + 273.70
        # float  = marked - reserve                           = start + 75.00
        # spread = 0.10*100*2/2 + 0.10*100*1/2               = 15.00, on the 18th
        assert portfolio.reserve == pytest.approx(198.70)
        app.engine.marks = lambda: {SYMBOL: 2.00}

        assert app._record_account(NOW) is True

        count, _first, last = account_curve(app.conn)
        assert count == 1
        assert last["equity"] == pytest.approx(start + 273.70)
        assert last["buying_power"] == pytest.approx(start + 75.00), (
            "buying_power must be float_equity -- equity less the swept "
            "reserve -- not equity")
        assert last["buying_power"] != pytest.approx(last["equity"])
        assert last["equity"] - last["buying_power"] == pytest.approx(198.70)
        assert last["cash"] == pytest.approx(start + 73.70)
        assert last["unrealized_pnl"] == pytest.approx(75.00)
        assert last["realized_pnl"] == pytest.approx(198.70)

        assert last["friction_spent_today"] == pytest.approx(15.00), (
            "friction_spent_today must be the Eastern market day's friction; "
            "at 21:34 ET the UTC date is tomorrow and holds none")
        assert last["friction_spent_today"] == pytest.approx(
            portfolio.book.friction_spent(market_date(NOW)))
        assert portfolio.book.friction_spent(NOW.date()) == 0.0
    finally:
        app.close()
