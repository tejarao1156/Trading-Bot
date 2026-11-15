"""LONG-TERM (27 Oct 2026): the read-only dashboard panel."""
import datetime as dt

from tbot.paper_trading.compute.long_term import DIRECTION_SOURCE_CAVEAT, NO_BACKTEST_CAVEAT
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.paper_trading.web import long_term_view

NOW = dt.datetime(2026, 10, 27, 12, 0, tzinfo=dt.UTC)


def test_the_page_never_raises_with_no_log_and_no_portfolio():
    out = long_term_view.payload({}, None, None, NOW)
    assert out["available"] is True
    assert out["n_open"] == 0
    assert out["n_closed_trades"] == 0


def test_the_page_carried_both_caveats_verbatim():
    out = long_term_view.payload({}, None, None, NOW)
    assert DIRECTION_SOURCE_CAVEAT in out["paper_experiment"]
    assert NO_BACKTEST_CAVEAT in out["paper_experiment"]


def test_below_the_sample_floor_the_page_says_insufficient_and_shows_no_rate():
    log = LongTermLog(path=None)
    out = long_term_view.payload({}, log, None, NOW)
    assert out["insufficient"] is True
    assert "INSUFFICIENT" in out["label"]
    assert "win_rate" not in out
    assert "mean_pnl" not in out


def test_a_broken_reader_answers_available_false_never_raises():
    class _Explodes:
        lots = property(lambda self: (_ for _ in ()).throw(RuntimeError("boom")))

    out = long_term_view.payload({}, _Explodes(), None, NOW)
    assert out["available"] is False
    assert "note" in out


def test_the_dashboard_cannot_act_on_the_bot_through_this_module():
    """The view module exposes exactly one function, and it takes no broker, no order type and
    no venue -- CLAUDE.md section 7, "the dashboard is read-only"."""
    import inspect

    source = inspect.getsource(long_term_view)
    for forbidden in ("submit(", "broker.", "OrderIntent", "place_order"):
        assert forbidden not in source, f"{forbidden!r} found in a read-only view module"
