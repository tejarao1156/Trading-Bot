"""`/api/freshness` re-asked the loop's question with different inputs.

BLIND-RUN-BCD-W5 survivor 56. The panel recomputes ``refusal_reason`` so it
"cannot invent a reason the loop did not have" -- and then fed it
``underlying_last`` where the loop feeds ``correction_spot``, the gap to ONE
quote where the loop takes ``spot_rotation.gap_against`` (the widest gap across
every fresh source: "a check that quotes its friendliest source is not a
check"), and ``underlying_last_ts`` where the loop reads ``liveness_ts``. When
a rotation source disagreed by more than $0.75 and ``view.quote`` agreed, the
loop refused the correction and the panel showed no refusal.
"""
import datetime as dt
from types import SimpleNamespace

from fastapi.testclient import TestClient

from tbot.web import api
from tbot.web.api import DashboardState, create_app


def _snap():
    # The clock is read here, not at import: the suite can run minutes after
    # collection, and a module-level `now` ages every stamp by that much.
    now = dt.datetime.now(dt.UTC)
    return SimpleNamespace(
        quotes=[], spot=350.0, underlying_last=351.0, underlying_realtime=True,
        correction_spot=351.2, correction_available=True,
        correction_unavailable_reason=None,
        underlying_last_ts=now - dt.timedelta(seconds=400),
        liveness_ts=now - dt.timedelta(seconds=5),
        data_age_s=900.0, age_is_measured=False)


class _Rotation:
    def __init__(self, gap):
        self.gap = gap
        self.asked = []

    def gap_against(self, live, now):
        self.asked.append(live)
        return self.gap


def test_the_panel_fed_the_refusal_different_inputs_from_the_loop(monkeypatch):
    seen = {}

    def spy(**kw):
        seen.update(kw)
        return "the live spot is uncorroborated"

    monkeypatch.setattr(api, "refusal_reason", spy)
    st = DashboardState(config={})
    st.snapshot = _snap()
    st.quote = SimpleNamespace(last=351.05)        # the one friendly quote agrees
    st.spot_rotation = _Rotation(1.40)             # the rotation does not
    body = TestClient(create_app(st)).get("/api/freshness").json()
    assert seen["live_spot"] == 351.2, "fed underlying_last, not correction_spot"
    assert seen["spot_disagreement"] == 1.40, "fed the one friendly quote's gap"
    assert st.spot_rotation.asked == [351.2]
    assert seen["live_spot_age_s"] < 60, "aged off underlying_last_ts, not liveness_ts"
    assert body["correction_refused_because"] == "the live spot is uncorroborated"
    assert body["spot_disagreement"] == 1.40, "the page is shown a different gap"


def test_the_loops_gap_is_what_the_panel_serves_even_when_the_quote_agrees(
        monkeypatch):
    """The other direction: a rotation that agrees is not turned into a veto."""
    monkeypatch.setattr(api, "refusal_reason", lambda **kw: None)
    st = DashboardState(config={})
    st.snapshot = _snap()
    st.quote = SimpleNamespace(last=351.2)
    st.spot_rotation = _Rotation(0.05)
    body = TestClient(create_app(st)).get("/api/freshness").json()
    assert body["spot_disagreement"] == 0.05
    assert body["correction_refused_because"] is None
