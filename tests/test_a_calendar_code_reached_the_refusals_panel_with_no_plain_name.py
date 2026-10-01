"""CAL-51 added a refusal code the refusals panel could not name (G-V1, refused 01:02 ET 29 Sep).

`app._refusal_code` now returns ``CALENDAR_STALE`` for the engine's "deliveries calendar: ..." and
"macro calendar: ..." lines (a hand-written list that has stopped covering the present; it refuses no
order). `web.api._SYNTHETIC_REFUSALS` is the one place the "Refusals it recorded, by reason" panel gets its
plain wording from, and it had no entry, so the row would have read "CALENDAR_STALE - no plain name yet"
on the first morning the unconfirmed Q3 deliveries date lapsed (Fri 2 Oct 09:01 ET).

The generic guard (`test_every_refusal_code_has_a_plain_name`) already caught it at the merge gate. This one
is the producer's own test: it drives the real engine line through the real code and the real page.
"""
from tbot.app import _refusal_code
from tbot.web.api import _refusal_plain
from tests.page_harness import js, run_page

ENGINE_LINE = ("deliveries calendar: CALENDAR_STALE: Q3 2026 deliveries was pencilled in for 2026-10-02 "
               "and never confirmed, and that date has passed")


def test_a_calendar_code_reached_the_refusals_panel_with_no_plain_name(tmp_path):
    code = _refusal_code(ENGINE_LINE)
    assert code == "CALENDAR_STALE"
    plain = _refusal_plain(code)
    assert plain, "the panel has no wording for the code the producer now emits"
    assert plain != _refusal_plain("NO_CANDIDATE"), "it must not read as 'nothing worth buying'"
    assert "refused nothing" in plain, "the wording must say this row refused no order"
    body = {"available": True, "total": 1, "recent": [],
            "rules": [{"rule_code": code, "count": 1, "plain": plain,
                       "last_seen": "2026-10-02T09:02:00-04:00", "detail": ENGINE_LINE}],
            "today": {"total": 1, "by_rule": {code: 1}, "undated": 0}, "writer": None}
    out = run_page(f"renderRefusals({js(body)}); __out=__els['refusals'].innerHTML;", tmp_path=tmp_path)
    assert plain in out
    assert "no plain name yet" not in out
