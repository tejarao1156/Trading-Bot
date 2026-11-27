"""The header's session chip named a close (or open) that was no longer ahead.

`sessionChip` printed `market closed · closes 16:00` on `market_open:
false` whether the wall clock was 09:00 -- before the open, where "closes
16:00" is at least true in direction -- or 19:36, three and a half hours AFTER
that same close had already happened. Checked live at 2026-09-24 19:36 ET
against `/api/status.session.close` == `2026-09-24T16:00:00-04:00`: the chip
would have read as though the market were still going to close, hours after
it did. Before the open on a trading day it printed the close instead of the
next open at all (docs/audit/UI-LINE-BY-LINE.md, finding 6).
"""
from test_dashboard_render import _node_eval

NAMES = ["sessionChip"]

SESSION = (
    '{open:"2026-09-24T09:30:00-04:00",close:"2026-09-24T16:00:00-04:00",'
    'early_close:false}'
)


def test_a_close_that_already_happened_is_named_in_the_past_not_the_future():
    # 19:36 ET, the exact live observation the finding was measured against.
    now = "2026-09-24T19:36:00-04:00"
    chip = _node_eval(NAMES, f'sessionChip({SESSION},false,"{now}")')
    assert "closed at 16:00" in chip["text"], (
        f"a close 3.5h in the past is still named as an upcoming one: {chip['text']!r}")
    assert "closes 16:00" not in chip["text"], (
        "the chip still reads as though 16:00 were still ahead")


def test_before_the_open_the_chip_names_the_open_not_the_close():
    now = "2026-09-24T06:00:00-04:00"
    chip = _node_eval(NAMES, f'sessionChip({SESSION},false,"{now}")')
    assert "opens 09:30" in chip["text"], (
        f"before the open the chip still names the close, not the next open: "
        f"{chip['text']!r}")
    assert "16:00" not in chip["text"]


def test_between_the_open_and_close_the_ordinary_wording_is_unchanged():
    # `market_open` is False here (e.g. a halt) but the wall clock is still
    # inside the session -- the close really is still ahead.
    now = "2026-09-24T12:00:00-04:00"
    chip = _node_eval(NAMES, f'sessionChip({SESSION},false,"{now}")')
    assert "closes 16:00" in chip["text"]


def test_an_early_close_already_past_still_says_half_day():
    half = ('{open:"2026-11-27T09:30:00-05:00",close:"2026-11-27T13:00:00-05:00",'
            'early_close:true}')
    now = "2026-11-27T15:00:00-05:00"
    chip = _node_eval(NAMES, f'sessionChip({half},false,"{now}")')
    assert "closed at 13:00" in chip["text"]
    assert "half day" in chip["text"].lower() or "early" in chip["text"].lower()


def test_market_open_true_is_completely_unaffected_by_the_new_third_argument():
    """Regression guard on the existing behaviour `sessionChip(s, true)` had
    before `now` existed: a market known to be open must never say "closed
    at" no matter what the wall clock reads."""
    now = "2026-09-24T19:36:00-04:00"
    chip = _node_eval(NAMES, f'sessionChip({SESSION},true,"{now}")')
    assert chip["text"] == "market open · closes 16:00"
    assert chip["cls"] == ""         # layout C, step 7 (26 Nov 2026, his answer 8): grey is normal; green is for money, so "open" is no longer green


def test_a_missing_now_argument_still_works_from_the_wall_clock():
    """No third argument at all -- the production call site's shape -- must
    not raise. Using a session decades in the past exercises the "already
    closed" branch without depending on when this test happens to run."""
    old = ('{open:"2020-01-02T09:30:00-05:00",close:"2020-01-02T16:00:00-05:00",'
           'early_close:false}')
    chip = _node_eval(NAMES, f"sessionChip({old},false)")
    assert "closed at 16:00" in chip["text"]
