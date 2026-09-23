"""The dashboard kept serving the last ranked list after the thesis had gone.

`state.signals`, `signals_at`, `signals_threshold` and `signals_cap` were
written in exactly one place, after three early returns in `propose` -- no
thesis, an empty funnel, and nothing clearing the entry constraints -- and
nothing anywhere cleared them. So once the engine stopped considering a
contract, `/api/signals` went on serving it with `available=True` and its
actionable count, `/api/watchlist` graded rows against it, and the page printed
only HH:MM:SS with no date and no stale flag. Reproduced by the refuters: cycle
1 at 15:50 published two puts, cycle 2 at 15:55 hit the empty-funnel return,
and afterwards `state.signals` still held both with `signals_at` 15:50.

Stale data must be visibly stale. The fix publishes what THIS cycle ranked --
nothing, on a cycle that ranked nothing -- stamped with this cycle's time.
"""
import datetime as dt

from tbot.app import _make_proposer
from tbot.config import load_config
from tbot.data.chain import ChainSnapshot
from tbot.engine import CycleResult
from tbot.ops.health import Level
from tbot.web.api import DashboardState
from tests.test_entry_selection import DAY, SPOT, TS, _book, _cluster, _quote

LATER = TS + dt.timedelta(minutes=5)
FRONT = DAY + dt.timedelta(days=8)
BACK = DAY + dt.timedelta(days=15)


def _cycle(proposer, quotes, at):
    snap = ChainSnapshot(source="cboe_delayed", snapshot_ts=at, ingest_ts=at,
                         spot=SPOT, quotes=quotes, publisher_stamped=True)
    result = CycleResult(at=at, level=Level.L4_FULL, market_open=True)
    return proposer(snap, [_cluster()], result), result


def test_last_cycles_signals_were_served_as_this_cycles():
    cfg = load_config(env={}) | {"signal_desk_enabled": False}
    state = DashboardState(config=cfg)
    proposer = _make_proposer(cfg, state)

    tradeable = _book((FRONT, 0.45), (BACK, 0.45),
                      buy=[_quote(390.0, "P", FRONT, bid=1.48, ask=1.52,
                                  delta=-0.22, theta=-0.10),
                           _quote(385.0, "P", BACK, bid=1.48, ask=1.52,
                                  delta=-0.25, theta=-0.08)])
    _cycle(proposer, tradeable, TS)
    assert state.signals, "the fixture published nothing; this proves nothing"
    assert state.signals_at == TS

    # Only the $900 anchors: the funnel is empty and propose returns early.
    anchors_only = _book((FRONT, 0.45), (BACK, 0.45), buy=[])
    _cycle(proposer, anchors_only, LATER)
    assert not state.signals, (
        "a cycle that ranked nothing left the previous cycle's ranked list "
        "published as current")
    assert state.signals_at == LATER, (
        "the published signals carry a stamp from a cycle that is over")


def test_a_cycle_that_ranks_contracts_still_publishes_them():
    """The other direction: clearing at the top of `propose` must not blank a
    cycle that goes on to rank something."""
    cfg = load_config(env={}) | {"signal_desk_enabled": False}
    state = DashboardState(config=cfg)
    proposer = _make_proposer(cfg, state)
    tradeable = _book((FRONT, 0.45), (BACK, 0.45),
                      buy=[_quote(390.0, "P", FRONT, bid=1.48, ask=1.52,
                                  delta=-0.22, theta=-0.10)])
    _cycle(proposer, tradeable, TS)
    _cycle(proposer, tradeable, LATER)
    assert state.signals and state.signals_at == LATER
    assert state.signals_cap is not None and state.signals_threshold is not None
