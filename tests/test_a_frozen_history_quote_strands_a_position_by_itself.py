"""The history-layer fallback is not "fetched this cycle" either.

BLIND-RUN-DEFERRED survivor engine-3#5. ``_held_quote_map``'s docstring names
three layers -- the winning snapshot, the app's own cross-snapshot history
fallback, and this engine's remembered last print -- and says
``allow_remembered=False`` exists so ``_mark_the_unsellable`` "sees only books
fetched this cycle". The code only gated the *third* layer on that flag. The
second layer (``self.held_quotes``, wired in production to
``app.get_held_quotes``, which walks back through recent snapshots with no age
bound of its own) was consulted unconditionally -- so a single historical
bid-less print, handed back unchanged cycle after cycle because the winning
snapshot never re-quotes the contract, was counted as five independent
bid-less readings and could strand -- write down to $0.00, lifting the L1
freeze -- a position from one real observation.

``test_a_remembered_quote_never_strands_a_position_by_itself`` (in
``test_exits_and_marks.py``) proves the third layer is gated; it never
exercises the second, because the test engine there is built with no
``held_quotes`` callable (defaults to ``_no_fallback_quotes``, which returns
nothing). This test wires a fallback that behaves like the live one -- it
hands back the same quote object every time it is asked -- to exercise the
layer that test cannot reach.
"""
import datetime as dt

from tests.test_exits_and_marks import HELD, NOW, _book, _engine, _snap
from tests.test_risk_rules import quote


def test_a_frozen_history_quote_never_strands_a_position_by_itself():
    dead = quote(occ_symbol=HELD, bid=0.0, ask=0.05)
    pf = _book()
    # `app.get_held_quotes`'s shape: asked afresh every cycle, and it keeps
    # answering with the same print for as long as no fresher snapshot ever
    # carries the contract again.
    def frozen_history(missing):
        return {HELD: dead} if HELD in missing else {}

    eng = _engine(pf, None, held_quotes=frozen_history)

    at = NOW
    marks: dict = {}
    lines: list = []
    for _ in range(6):
        at += dt.timedelta(minutes=1)
        marks, lines = eng._mark_the_unsellable({}, _snap([], at),
                                                 market_open=True)

    assert marks.get(HELD) is None, (
        "the history-layer fallback's single frozen print was counted as "
        f"independent bid-less readings and stranded the position: {marks}, "
        f"{lines}")
    assert not lines
