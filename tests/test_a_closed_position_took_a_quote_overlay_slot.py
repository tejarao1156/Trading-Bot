"""Closed contracts took the measured-quote slots meant for open positions.

`measured_quote_candidates` serves three groups and the first is "open
positions: an exit is priced every cycle". The cycle handed it
`held=list(portfolio.positions)`, and the portfolio never deletes a closed
entry -- `apply_fill` rebuilds the book with the position at quantity 0 -- so
every contract the book had ever traded and that was still listed took a slot
ahead of every ranked candidate, skipping every filter on the way. Reproduced
by the refuters: open then close one contract, and with `limit=1` the closed
contract took the slot from the ranked one. With 25 closed contracts all twenty
slots went to positions that no longer exist.

Both directions, through the real chain fetch the engine calls: a closed
contract is not asked about for being "held", and an open one still is --
first, as the docstring promises.
"""
import datetime as dt

from tbot.broker.base import Fill
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.chain_router import ChainSelection
from tests.test_the_quote_overlay_is_reached_from_the_cycle import (
    NOW,
    SNAP_TS,
    FakeQuotes,
    _book,
)

EXPIRY = dt.date(2026, 9, 11)
CLOSED = "TSLA260911C00400000"
OPEN = "TSLA260911C00405000"


def _expensive(strike: float) -> OptionQuote:
    """Over any cap, so nothing but "held" can put it on the list."""
    return OptionQuote(
        occ_symbol=f"TSLA260911C{int(strike * 1000):08d}", root="TSLA",
        expiry=EXPIRY, right="C", strike=strike, bid=9.00, ask=9.10,
        bid_size=None, ask_size=None, last=9.05, volume=12000.0,
        open_interest=9000.0, iv=0.44, delta=0.22, gamma=0.012, theta=-0.06,
        vega=0.0, vega_known=False)


def _fill(occ: str, qty: int, minute: int) -> Fill:
    return Fill(occ_symbol=occ, quantity=qty, price=9.05, fees=0.0,
                filled_at=SNAP_TS - dt.timedelta(minutes=60 - minute),
                venue="simulator")


def test_a_closed_position_took_a_quote_overlay_slot(tmp_path):
    from tbot.app import build

    base = _book()
    book = ChainSnapshot(
        source=base.source, snapshot_ts=base.snapshot_ts,
        ingest_ts=base.ingest_ts, spot=base.spot,
        quotes=[*base.quotes, _expensive(400.0), _expensive(405.0)],
        publisher_stamped=False, assumed_delay_s=900.0,
        greeks_source="solved")
    quotes = FakeQuotes()
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"},
                quotes_source=quotes)
    try:
        app.dashboard.chain_router.fetch = lambda now: ChainSelection(
            snapshot=book, chosen="nasdaq_chain", quality=0.63)
        pf = app.engine.portfolio
        pf.apply_fill(_fill(CLOSED, 1, 0), fill_key="t:closed:buy")
        pf.apply_fill(_fill(CLOSED, -1, 5), fill_key="t:closed:sell")
        pf.apply_fill(_fill(OPEN, 1, 10), fill_key="t:open:buy")
        assert CLOSED in pf.positions and CLOSED not in {
            p.occ_symbol for p in pf.open_positions}, \
            "the fixture did not leave a closed entry in the book"
        app.engine.fetch_chain(NOW)
    finally:
        app.close()

    assert quotes.asked, "the overlay was never asked"
    asked = quotes.asked[0]
    assert CLOSED not in asked, (
        "a position closed earlier took a measured-quote slot as if it were "
        "open")
    assert asked[0] == OPEN, (
        "the open position was not asked about first; the exit it prices "
        "every cycle lost its slot")
