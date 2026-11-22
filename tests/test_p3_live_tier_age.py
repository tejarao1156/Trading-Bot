"""P3-2 (W3-PAGE, 21 Nov 2026): the Switches page drew "read -5 s ago", and said "default" before a live tier was read.

Both are notes of the W2-PAGE verifier (`~/tbot-wt/p21-w2-page/VERIFY.md`, section 2).

N3. `_live_age_s` returned `(now - then)` with no sign check. A live-tier stamp ahead of the request clock (the host's
clock stepped back: NTP, a wake from sleep) gave a negative age, and the row said `live tier (what /api/status serves,
read -5 s ago)`. A stamp 3 seconds ahead says only that the read was very recent. "0 s ago" would be a number
nobody measured, so a negative age is UNKNOWN: no age is drawn, and the page says so. An old stamp is still shown
(`read 86400 s ago`): a stale read must look stale. `strategy_tiers.age_s` (served by `/api/status`) had the same
sign and gets the same rule.

N1. With no live tier read yet (every start, for up to about 120 seconds, until the first cycle publishes one) the
source cell read `boot value (default; the live tier has not been read yet)`. The word "default" there is the origin
of the boot copy and not the state, but it was the word the W1 review asked to be gone. The origin is still said, in
other words.

**`liveTier` (fix round, F2 of the review).** `liveTier(st, strategy)` in the page (`index.html`) is the one reader of
`strategy_tiers.age_s` that decides something: it returns the tier the last cycle read, or `null` when the tier is
old, and the global strip says "Paused by you" only from a tier it returns. It read `age_s: null` as current: the
test was `age_s != null && age_s > TIER_MAX_AGE_S`, so an unknown age (the stamp ahead of the clock, which P3-2 now
serves as `null`) and an old server's negative age both passed as fresh, and a tier was trusted for as long as the
stamp stayed in the future. It now reads an age that is null, not a number, negative or over the bound as no tier:
the strip then says nothing about a pause, which is what "unknown" means. Unknown is not fresh.
`test_a_tier_with_an_unknown_age_was_read_as_current` pins it, and the strip test beside it pins the visible effect.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.config import load_config
from tbot.web import api as api_mod
from tbot.web.api import DashboardState, _strategy_tiers_payload
from tests.page_harness import js, run_page

NOW = dt.datetime(2026, 10, 2, 12, 0, tzinfo=dt.UTC)
TIERS = {"long_term": "shadow", "opening_drive": "shadow", "macd_rsi": "shadow", "signal_desk": "shadow"}


def _state(tmp_path, *, read_at=None, config=None) -> DashboardState:
    state = DashboardState(config={**load_config({}), "data_dir": str(tmp_path), **(config or {})})
    if read_at is not None:
        state.live_tiers, state.live_tiers_at = dict(TIERS), read_at
    return state


def _row(body, name="long_term_mode") -> dict:
    return next(r for r in body["modes"] if r["name"] == name)


# ================================================================================ N3: the sign of the age
@pytest.mark.parametrize("ahead_s", [0.5, 5.0, 29.0, 3600.0])
def test_a_future_live_tier_stamp_drew_a_negative_age(tmp_path, ahead_s):
    state = _state(tmp_path, read_at=NOW + dt.timedelta(seconds=ahead_s))
    row = _row(api_mod._switches_payload(state, NOW))
    assert row["live"] is True and row["state"] == "shadow", row
    assert row["live_age_s"] is None, f"a read {ahead_s} s in the future was served as an age: {row['live_age_s']}"
    assert row["source"] == "live tier (what /api/status serves)", row["source"]
    assert "-" not in row["source"], row["source"]


def test_a_future_age_in_the_fallback_branch_was_served_as_a_negative_number():
    """No usable `as_of` (a naive or missing stamp): the age comes from `age_s`, and it too may be negative."""
    live = {"tiers": TIERS, "as_of": None, "age_s": -5.0}
    assert api_mod._live_age_s(live, NOW) is None
    live = {"tiers": TIERS, "as_of": "2026-10-02T12:00:05", "age_s": -5.0}          # naive: cannot be compared
    assert api_mod._live_age_s(live, NOW) is None


def test_a_read_that_is_not_in_the_future_kept_its_age(tmp_path):
    """The fix must not hide a stale read, and a read this instant is age 0."""
    for age_s, expected in ((0.0, 0.0), (40.0, 40.0), (86400.0, 86400.0)):
        state = _state(tmp_path, read_at=NOW - dt.timedelta(seconds=age_s))
        row = _row(api_mod._switches_payload(state, NOW))
        assert row["live_age_s"] == expected, (age_s, row["live_age_s"])
        assert f"read {expected:g} s ago" in row["source"], row["source"]


def test_the_status_route_served_a_negative_tier_age(tmp_path):
    """`/api/status` `strategy_tiers.age_s` comes from `_age(at)` on the real clock: a stamp ahead of it is unknown."""
    ahead = _state(tmp_path, read_at=dt.datetime.now(dt.UTC) + dt.timedelta(seconds=5))
    served = _strategy_tiers_payload(ahead)
    assert served["age_s"] is None, served["age_s"]
    assert served["as_of"] is not None, "the stamp itself is still served"
    behind = _state(tmp_path, read_at=dt.datetime.now(dt.UTC) - dt.timedelta(seconds=40))
    assert 39.0 < _strategy_tiers_payload(behind)["age_s"] < 60.0


def _draw(tmp_path, modes) -> str:
    return run_page(f"renderSwitchModes({js(modes)}); __out=__els['switch-modes'].innerHTML;", tmp_path=tmp_path)


def _page_row(html: str, name: str = "long_term_mode") -> str:
    row = html[html.index(name):]
    return row[:row.index("</tr>")]


def test_the_page_drew_a_negative_age_from_an_older_server(tmp_path):
    """The page is read from disk at each request and the API at start: an older server can still serve -5. The page
    draws no age for it, and says the age is unknown."""
    state = _state(tmp_path, read_at=NOW - dt.timedelta(seconds=40))
    modes = api_mod._switches_payload(state, NOW)["modes"]
    for row in modes:
        if row["name"] == "long_term_mode":
            row["live_age_s"] = -5.0
    cell = _page_row(_draw(tmp_path, modes))
    assert "read -5" not in cell and "-5 s" not in cell, cell
    assert "age unknown" in cell, cell


def test_the_page_drew_a_live_tier_with_no_age_as_if_it_had_one(tmp_path):
    state = _state(tmp_path, read_at=NOW + dt.timedelta(seconds=5))
    cell = _page_row(_draw(tmp_path, api_mod._switches_payload(state, NOW)["modes"]))
    assert "live tier, age unknown" in cell and "s ago" not in cell, cell


def test_the_page_kept_the_age_of_a_normal_read(tmp_path):
    state = _state(tmp_path, read_at=NOW - dt.timedelta(seconds=40))
    cell = _page_row(_draw(tmp_path, api_mod._switches_payload(state, NOW)["modes"]))
    assert "live tier, read 40 s ago" in cell and "age unknown" not in cell, cell


# ================================================================================ N1: the word "default"
@pytest.mark.parametrize("origin", ["built-in", "settings table", "environment", "origin not known"])
def test_the_boot_value_said_default_before_the_live_tier_was_read(tmp_path, origin):
    """No live tier read yet: the source cell names the boot copy and where it came from, never "default"."""
    cfg = {**load_config({}), "data_dir": str(tmp_path)}
    pinned, rows = set(), {}
    if origin == "settings table":
        rows = {"opening_drive_mode": cfg["opening_drive_mode"]}
    elif origin == "environment":
        pinned = {"opening_drive_mode"}
    elif origin == "origin not known":          # not the built-in word, no row, not set in the environment
        cfg = {**cfg, "opening_drive_mode": "act" if cfg["opening_drive_mode"] != "act" else "shadow"}
    served = api_mod._switch_modes(cfg, pinned, rows, None, NOW)
    for key in ("long_term_mode", "opening_drive_mode", "macd_rsi_mode", "signal_desk_mode"):
        row = next(r for r in served if r["name"] == key)
        assert row["live"] is False
        assert "default" not in row["source"].lower(), (key, row["source"])
        assert row["source"].startswith("boot value (") and "live tier has not been read yet" in row["source"]
    row = next(r for r in served if r["name"] == "opening_drive_mode")
    assert origin in row["source"], (origin, row["source"])


def test_a_mode_with_no_live_tier_to_read_kept_its_origin_word(tmp_path):
    """The other five modes have no live tier: their source is still one of the three origins, as before."""
    served = api_mod._switches_payload(_state(tmp_path), NOW)
    for key in ("held_read_mode", "held_watch_mode", "exit_trend_mode", "chart_gate_mode", "earnings_blackout_mode"):
        assert _row(served, key)["source"] in ("default", "environment", "settings table"), key


# ================================================================================ F2: liveTier read null as current
def _live_tier(tmp_path, age_s, tier="shadow"):
    block = {"tiers": {"long_term": tier}, "as_of": "2026-10-02T12:00:00+00:00", "age_s": age_s}
    return run_page(f"__out=[liveTier({js({'strategy_tiers': block})}, 'long_term'), TIER_MAX_AGE_S];",
                    tmp_path=tmp_path)


def test_a_tier_with_an_unknown_age_was_read_as_current(tmp_path):
    """The one reader of `strategy_tiers.age_s` that decides something (see the module docstring). Unknown is not
    fresh: a null age, a negative one (an older server) and one over the bound are no tier; a read of zero or more
    seconds, inside the bound, is the tier."""
    _, bound = _live_tier(tmp_path, 10.0)
    for age in (None, -5.0, -0.5):
        assert _live_tier(tmp_path, age)[0] is None, f"age_s {age!r} was read as a current tier"
    assert _live_tier(tmp_path, bound + 1)[0] is None, "an old tier was read as current"
    for age in (0.0, 10.0, bound):
        assert _live_tier(tmp_path, age)[0] == "shadow", f"age_s {age!r} was not read as a current tier"


def test_the_strip_said_paused_by_you_on_a_tier_of_unknown_age(tmp_path):
    """The visible effect: a hand pause is announced only from a tier whose age is known."""
    from tests import ui3_support as S
    from tests.ui7_support import status

    def strip(age_s):
        st = status()
        tiers = {**st["strategy_tiers"]["tiers"], "long_term": "shadow"}
        st["strategy_tiers"] = {**st["strategy_tiers"], "tiers": tiers, "age_s": age_s,
                                "since": {"long_term": "2026-11-17T19:12:00+00:00"}}
        body = (f"__responses={js(S.routes(**{'/api/status': st}))};\nawait refresh();\n"
                "__out=[__els.gstrip.hidden, __els.gstrip.innerHTML];")
        return run_page(body, tmp_path=tmp_path)

    assert "Paused by you" in strip(5.0)[1], "the premise: a known age announces the pause"
    assert "Paused by you" not in strip(None)[1], "a tier of unknown age was announced as a pause"
