"""What the bot believed at the entry, against what was true at the fill.

On 1 Oct 2026 the opening drive saw +0.69% from the open on a bar 5.2 minutes old
and bought a call; at the fill the recorded spot was -0.06% from the open, 0.751
points away. Nothing on the trade row said so. The entry conditions put the two
side by side, with the realised volatility behind the IV comparison marked a
description when it rests on fewer than thirty one-minute returns.
"""
import datetime as dt

import pytest

from tbot.learning import postmortem as pm
from tests.postmortem_support import baseline, book_row, golden, when

EXPIRY = dt.date(2026, 10, 2)


def _conditions(trade=None, **kw):
    trade = trade or golden()[0]
    args = {"meta": trade["entry_meta"], "e": book_row(trade["entry_row"]),
            "spot_path": [], "iv_path": [], "expiry": EXPIRY}
    args.update(kw)
    return pm.entry_conditions(**args)


def test_the_move_the_bot_saw_and_the_move_at_the_fill_were_never_set_side_by_side():
    c = _conditions()

    assert c["move_seen"] == pytest.approx(-0.015783, abs=1e-6)
    assert c["move_at_fill"] == pytest.approx(362.2699 / 368.75 - 1.0)
    assert c["move_lag_pp"] == pytest.approx(0.179, abs=5e-4)
    assert c["bar_age_s"] == 414.0
    assert c["delta"] == -0.0908
    assert c["dte_days"] == 4
    assert c["iv"] == 0.5588
    assert c["theta_pct_of_mid_per_day"] == pytest.approx(41.5, abs=0.05)
    assert c["spread_pct_of_mid"] == pytest.approx(1.06, abs=0.01)
    assert c["move_exposure_per_1"] == pytest.approx(-9.08)
    assert c["vol_exposure_per_pt"] == pytest.approx(6.45)
    assert c["bot_richness"] == "fair"
    assert c["bot_premium_pts"] == pytest.approx(1.2966, abs=1e-4)
    assert 0.0 < c["years_to_expiry"] < 0.02


def test_a_call_bought_after_a_drop_the_stale_bar_did_not_show():
    """Today's call: seen +0.689% on a 5.2-minute-old bar, -0.062% at the fill."""
    meta = {"headline": "opening drive +0.69% from the open: +0.69% from the 356.81 open "
                        "clears +/-0.30% on a bar 5.2 minutes old",
            "drive": {"direction": "up", "move": 359.27 / 356.81 - 1.0,
                      "session_open": 356.81, "last": 359.27}}
    row = dict(golden()[0]["entry_row"], underlying_last=356.59)

    c = pm.entry_conditions(meta=meta, e=book_row(row), spot_path=[], iv_path=[], expiry=EXPIRY)

    assert c["move_at_fill"] == pytest.approx(-0.000617, abs=1e-6)
    assert c["move_lag_pp"] == pytest.approx(0.751, abs=1e-3)
    assert c["bar_age_s"] == pytest.approx(312.0)


def test_a_realised_volatility_from_few_returns_was_called_a_measurement():
    e = book_row(golden()[0]["entry_row"])
    start = e.snapshot_ts - dt.timedelta(minutes=60)

    def path(n_points):
        # a spot that wiggles +/-0.05% every minute
        return [(start + dt.timedelta(minutes=i), 360.0 * (1.0 + 0.0005 * (-1) ** i))
                for i in range(n_points)]

    few = _conditions(spot_path=path(17))          # 16 returns
    many = _conditions(spot_path=path(61))         # 60 returns

    assert few["realised_n"] == 16 and few["realised_sufficient"] is False
    assert many["realised_n"] >= 30 and many["realised_sufficient"] is True
    assert few["realised_1h"] is not None
    assert few["iv_over_realised_1h"] == pytest.approx(0.5588 / few["realised_1h"])
    assert pm.MIN_RETURNS == 30


def test_no_spot_path_is_unknown_not_a_zero_volatility():
    c = _conditions(spot_path=[])
    assert c["realised_1h"] is None and c["iv_over_realised_1h"] is None
    assert c["realised_n"] == 0 and c["realised_sufficient"] is False


def test_the_realised_volatility_read_a_spot_from_after_the_entry():
    e = book_row(golden()[0]["entry_row"])
    start = e.snapshot_ts - dt.timedelta(minutes=30)
    inside = [(start + dt.timedelta(minutes=i), 360.0 + 0.1 * (i % 3)) for i in range(31)]
    future = [(e.snapshot_ts + dt.timedelta(minutes=1), 500.0)]

    assert (_conditions(spot_path=inside + future)["realised_1h"]
            == _conditions(spot_path=inside)["realised_1h"])


def test_the_iv_against_its_own_last_hour_uses_only_the_hour_before():
    e = book_row(golden()[0]["entry_row"])
    hour = [(e.snapshot_ts - dt.timedelta(minutes=m), iv)
            for m, iv in ((50, 0.55), (40, 0.56), (30, 0.57), (5, 0.55))]
    outside = [(e.snapshot_ts - dt.timedelta(minutes=90), 0.90),
               (e.snapshot_ts + dt.timedelta(minutes=2), 0.10)]

    c = _conditions(iv_path=hour + outside)

    assert c["own_last_hour_n"] == 4
    assert c["iv_minus_own_last_hour_pts"] == pytest.approx((0.5588 - 0.555) * 100.0, abs=1e-9)


def test_another_strategys_trade_has_no_drive_fields_and_keeps_the_rest():
    c = _conditions(meta={"strategy": "something_else"})
    for key in ("move_seen", "session_open", "move_at_fill", "move_lag_pp", "bar_age_s",
                "bot_richness", "bot_premium_pts"):
        assert c[key] is None, key
    assert c["iv"] == 0.5588 and c["dte_days"] == 4


def test_nothing_known_is_all_unknown_and_never_raises():
    c = pm.entry_conditions(meta=None, e=None, spot_path=[], iv_path=[], expiry=None)
    assert all(v in (None, 0, False) for v in c.values()), c


@pytest.mark.parametrize("sentence,seconds", [
    ("clears +/-0.30% on a bar 6.9 minutes old", 414.0),
    ("clears +/-0.30% on a webull 1m bar 1.5 minutes old", 90.0),
    ("clears +/-0.30% on a webull 5m bar 0.0 minutes old", 0.0),
])
def test_the_bar_age_is_read_out_of_either_headline_noun(sentence, seconds):
    assert pm.bar_age_s_from_headline(f"opening drive -1.58%: {sentence}") == seconds


@pytest.mark.parametrize("text", [None, "", "no age here", 12, "on a bar x minutes old"])
def test_a_headline_without_the_sentence_has_no_bar_age(text):
    assert pm.bar_age_s_from_headline(text) is None


def test_a_naive_snapshot_time_is_an_error_here_too():
    row = book_row(dict(baseline()["entry_row"], snapshot_ts="2026-09-28T09:46:55"))
    with pytest.raises(ValueError, match="naive datetime"):
        pm.entry_conditions(meta={}, e=row, spot_path=[], iv_path=[], expiry=EXPIRY)


def test_the_fixture_quote_times_are_aware():
    assert when(golden()[0]["entry_row"]["quoted_at"]).tzinfo is not None
