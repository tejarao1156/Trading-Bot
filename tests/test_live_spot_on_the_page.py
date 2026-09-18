"""The header must show a price that moves, and mark one that does not.

Reported by the operator, 2026-09-18: "tesla price i am not getting updates".
It was not frozen -- it was the CHAIN's underlying, carried at an assumed 900s
with `age_is_measured` False, so it only moved when the chain refreshed. At that
moment the bot was polling two independent real-time sources that agreed to two
cents on $363.20 while the header rendered $366.52, and `/api/market` had no
field capable of carrying the better number.

Rule 7: stale data is always visibly stale. A header showing a fifteen-minute-old
price with no age beside it is precisely the dashboard that looks fine while the
feed is behind.
"""
from __future__ import annotations

import pathlib

from tbot.web.api import _realtime_spot


def _Reading(source, age):
    """A REAL `SpotReading`, not a hand-rolled stand-in.

    The first version of this test used a double carrying `.name`, which
    `SpotReading` does not have. `_realtime_spot` read `.name`, defaulted to
    "?", and shipped "? ?" to the live header while this file stayed green.
    Building the genuine object is what makes the test able to fail.
    """
    import datetime as _dt

    from tbot.data.spot import SpotReading
    return SpotReading(price=1.0, source=source,
                       at=_dt.datetime.now(_dt.UTC) - _dt.timedelta(seconds=age),
                       conf=None)


class _Rotation:
    def __init__(self, price, fresh, disagree=0.02, raises=False):
        self._p, self._f, self._d, self._raises = price, fresh, disagree, raises

    def consensus(self, now):
        if self._raises:
            raise RuntimeError("boom")
        return self._p

    def fresh(self, now):
        return self._f

    def disagreement(self, now):
        return self._d


class _State:
    def __init__(self, rot):
        self.spot_rotation = rot


def test_the_live_price_is_served_when_sources_answer():
    got = _realtime_spot(_State(_Rotation(
        363.20, [_Reading("pyth", 0.4), _Reading("stockanalysis", 30.0)])))
    assert got["realtime_spot"] == 363.20
    assert got["realtime_sources"] == ["pyth", "stockanalysis"], (
        "source names came back wrong -- this is what rendered '? ?' live")
    assert got["realtime_age_s"] < 5.0, "the freshest source dates the quote"
    assert got["realtime_disagreement"] == 0.02


def test_no_live_source_never_falls_back_to_the_chains_own_price():
    """A fresh price and a 15-minute-old one must not share a field name.

    Falling back here is how a stale feed stops being visible: the header would
    render the chain's number under a name that promises it is live.
    """
    got = _realtime_spot(_State(_Rotation(None, [])))
    assert got["realtime_spot"] is None
    assert "why" in " ".join(got)
    assert "realtime_sources" not in got


def test_a_broken_rotation_does_not_take_the_panel_down():
    """A cycle never raises, and neither does a panel."""
    got = _realtime_spot(_State(_Rotation(1.0, [], raises=True)))
    assert got["realtime_spot"] is None


def test_no_rotation_at_all_is_reported_not_hidden():
    class _Bare:
        pass
    got = _realtime_spot(_Bare())
    assert got["realtime_spot"] is None


def test_the_market_endpoint_carries_the_field_and_the_page_reads_it():
    """Writer, carrier and reader -- the rule this repo is named after.

    `/api/market` had no field capable of holding a live price, so the header
    could not have shown one however it was written.
    """
    import tbot.web.api as api_mod

    src = pathlib.Path(api_mod.__file__).read_text()
    assert "**_realtime_spot(state)," in src, (
        "/api/market no longer merges the live spot into its payload")

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    assert "mk.realtime_spot" in page, "the header does not read the live price"
    assert 'chip($("c-spot"),"TSLA "+money(mk.realtime_spot)' in page
    assert '" old)","warn"' in page, (
        "the fallback no longer marks the chain's price as aged")


def test_the_header_never_renders_a_bare_chain_spot_again():
    """The exact line that caused the report, pinned so it cannot come back."""
    import tbot.web.api as api_mod

    page = (pathlib.Path(api_mod.__file__).parent / "static" / "index.html").read_text()
    assert 'chip($("c-spot"),"TSLA "+money(mk.spot));' not in page, (
        "the header renders the chain's 15-minute-old spot as though it were "
        "the current price")
