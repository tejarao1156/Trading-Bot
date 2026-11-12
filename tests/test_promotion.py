"""Baseline coverage for `tbot.learning.promotion`.

The named-after-the-mistake regressions each have their own file (see
`test_a_strategy_was_promoted_on_in_sample_trades.py` and its siblings). This
file is the ordinary "does the thing do what it says" coverage: `ALL_PATHS`'s
membership, `path_of`'s refusal to guess, `PATH_KEYS`'s per-path shape, and
`evaluate`'s stock behaviour (an empty book, a floor-short book, `n_trials`).
"""

from __future__ import annotations

import datetime as dt

from tbot.learning import promotion as p
from tbot.learning.reflection import Outcome, Reflection
from tbot.shadow_learning.compute.opening_drive import STRATEGY as OPENING_DRIVE_STRATEGY
from tbot.shadow_learning.compute.signal_desk import LIVE_SIGNALS

ET = dt.timezone(dt.timedelta(hours=-4))


SINCE_BEFORE_EVERY_TRADE = {path: dt.date(2025, 12, 1) for path in p.ALL_PATHS}
"""Round-3 (RB2): a path with no evidence cutoff is judged on NO evidence, so
a test about some other filter names a cutoff that predates every trade it
builds -- otherwise its "nothing changed" comparison would compare zero with
zero and could never fail."""


def _reflection(decision_id: str, *, at: dt.datetime, net: float,
               carried_by: str = "opening_drive", venue: str | None = "webull",
               impaired: bool = False, provisional: bool = False,
               friction: float | None = 5.0, fees: float | None = 1.0,
               ) -> Reflection:
    outcome = Outcome(realised_pnl=net, friction=friction, fees=fees,
                      holding_s=600.0)
    return Reflection(
        decision_id=decision_id, resolved_at=at + dt.timedelta(seconds=600),
        direction="up", event_class="x", sources=(carried_by,),
        outcome=outcome, lesson="", venue=venue, provisional=provisional,
        impaired=impaired, carried_by=carried_by)


def _book(path: str, n: int, *, win_net: float = 30.0, loss_net: float = -20.0,
         win_every: int = 3, start: dt.date = dt.date(2026, 1, 1),
         venue: str = "webull"):
    """``n`` independent, priced, ledgered round trips for ``path``, one per
    day, spread across enough days to clear the 15-trading-day floor too."""
    refs, rtn, opened = [], {}, {}
    for i in range(n):
        did = f"{path}-{i}"
        day = start + dt.timedelta(days=i)
        at = dt.datetime(day.year, day.month, day.day, 10, 0, tzinfo=ET)
        net = loss_net if (i % win_every == 0) else win_net
        refs.append(_reflection(did, at=at, net=net, carried_by=path,
                                venue=venue))
        rtn[did] = net
        opened[did] = at.date()
    return refs, rtn, opened


# --------------------------------------------------------------- ALL_PATHS

def test_all_paths_has_seventeen_members():
    assert len(p.ALL_PATHS) == 17


def test_all_paths_contains_the_drive_and_every_desk_tag():
    assert OPENING_DRIVE_STRATEGY in p.ALL_PATHS
    for name in LIVE_SIGNALS:
        assert name in p.ALL_PATHS
        assert f"{name}_inverted" in p.ALL_PATHS


def test_all_paths_contains_the_three_instrument_names_and_two_composites():
    assert {"news", "chart", "structure"} <= p.ALL_PATHS
    assert {"news+chart", "news+structure"} <= p.ALL_PATHS
    # chart and structure read one instrument and can never corroborate, so
    # neither of these composites can ever form.
    assert "chart+structure" not in p.ALL_PATHS
    assert "structure+chart" not in p.ALL_PATHS


# ------------------------------------------------------------------ path_of

def test_path_of_refuses_an_unstamped_path():
    assert p.path_of(None) is None
    assert p.path_of({}) is None
    assert p.path_of({"carried_by": None}) is None
    assert p.path_of({"carried_by": 7}) is None


def test_path_of_refuses_a_name_no_producer_stamps():
    assert p.path_of({"carried_by": "not_a_real_path"}) is None


def test_path_of_accepts_every_member_of_all_paths():
    for path in p.ALL_PATHS:
        assert p.path_of({"carried_by": path}) == path


# ---------------------------------------------------------------- PATH_KEYS

def test_path_keys_has_an_entry_for_every_path():
    assert set(p.PATH_KEYS) == p.ALL_PATHS


def test_desk_tag_and_its_inverse_share_one_key_set():
    for name in LIVE_SIGNALS:
        assert p.PATH_KEYS[name] == p.PATH_KEYS[f"{name}_inverted"]


def test_a_desk_tags_keys_include_its_own_switch_and_not_a_sibling_signals():
    from tbot.shadow_learning.compute.signal_desk import SIGNAL_CONFIG_KEYS

    assert SIGNAL_CONFIG_KEYS["momentum"] in p.PATH_KEYS["momentum"]
    assert SIGNAL_CONFIG_KEYS["macd_cross"] not in p.PATH_KEYS["momentum"]


def test_a_composites_keys_are_the_union_of_its_components():
    assert (p.PATH_KEYS["news+chart"]
           == p.PATH_KEYS["news"] | p.PATH_KEYS["chart"])
    assert (p.PATH_KEYS["news+structure"]
           == p.PATH_KEYS["news"] | p.PATH_KEYS["structure"])


def test_no_path_key_is_a_clamp_or_risk_key():
    for keys in p.PATH_KEYS.values():
        assert not (keys & p.EXCLUDED_CLAMP_KEYS)


# ------------------------------------------------------------- fingerprint_of

def test_fingerprint_of_is_deterministic_and_config_sensitive():
    cfg_a = {"capital": 1000.0, "max_position_fraction": 0.25}
    cfg_b = {"capital": 2000.0, "max_position_fraction": 0.25}
    fp_a1 = p.fingerprint_of(p.OPENING_DRIVE, cfg_a)
    fp_a2 = p.fingerprint_of(p.OPENING_DRIVE, cfg_a)
    fp_b = p.fingerprint_of(p.OPENING_DRIVE, cfg_b)
    assert fp_a1 == fp_a2
    assert fp_a1 != fp_b


def test_fingerprint_of_ignores_keys_outside_path_keys():
    cfg_a = {"capital": 1000.0, "drawdown_halt_fraction": 0.30}
    cfg_b = {"capital": 1000.0, "drawdown_halt_fraction": 0.05}
    assert (p.fingerprint_of(p.OPENING_DRIVE, cfg_a)
           == p.fingerprint_of(p.OPENING_DRIVE, cfg_b))


# ---------------------------------------------------------------- evaluate

def test_evaluate_on_an_empty_book_is_not_ready_for_every_path():
    verdicts = p.evaluate([], starting_capital=1000.0)
    assert set(verdicts) == p.ALL_PATHS
    assert all(not v.ready for v in verdicts.values())


def test_evaluate_scopes_to_the_requested_paths_only():
    verdicts = p.evaluate([], starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE,
                          paths=frozenset({p.OPENING_DRIVE}))
    assert set(verdicts) == {p.OPENING_DRIVE}


def test_evaluate_defaults_n_trials_to_the_full_search_width():
    refs, rtn, opened = _book(p.OPENING_DRIVE, 35)
    verdicts = p.evaluate(refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
                          opened_of=opened, paths=frozenset({p.OPENING_DRIVE}))
    assert verdicts[p.OPENING_DRIVE].n_trials == len(p.ALL_PATHS)


def test_evaluate_honours_an_explicit_n_trials():
    refs, rtn, opened = _book(p.OPENING_DRIVE, 35)
    verdicts = p.evaluate(refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
                          opened_of=opened, paths=frozenset({p.OPENING_DRIVE}),
                          n_trials=1)
    assert verdicts[p.OPENING_DRIVE].n_trials == 1


def test_evaluate_excludes_an_unledgered_lesson_rather_than_trusting_its_own_pnl():
    at = dt.datetime(2026, 1, 5, 10, 0, tzinfo=ET)
    refs = [_reflection("no-ledger-row", at=at, net=9999.0,
                        carried_by=p.OPENING_DRIVE)]
    verdicts = p.evaluate(refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net={},
                          opened_of={"no-ledger-row": at.date()},
                          paths=frozenset({p.OPENING_DRIVE}))
    assert verdicts[p.OPENING_DRIVE].trades == 0


# ---------------------------------------------------------------- PromotionBook

def test_open_book_admits_every_path_and_nothing_else():
    book = p.PromotionBook.open()
    for path in p.ALL_PATHS:
        assert book.admits(path)
    assert not book.admits("not_a_real_path")
    assert not book.admits(None)
    assert book.promoted == p.ALL_PATHS


def test_from_verdicts_admits_only_a_ready_matching_fingerprint():
    refs, rtn, opened = _book(p.OPENING_DRIVE, 35)
    verdicts = p.evaluate(refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
                          opened_of=opened,
                          paths=frozenset({p.OPENING_DRIVE}))
    assert verdicts[p.OPENING_DRIVE].ready
    fps = {p.OPENING_DRIVE: "fp-1"}
    book = p.PromotionBook.from_verdicts(
        verdicts, running_fingerprint_of=fps, frozen_fingerprint_of=fps)
    assert book.admits(p.OPENING_DRIVE)
    assert book.reason(p.OPENING_DRIVE) is None
    for other in p.ALL_PATHS - {p.OPENING_DRIVE}:
        assert not book.admits(other)
        assert book.reason(other) == "no verdict for today's market date"


def test_from_verdicts_refuses_a_fingerprint_mismatch():
    refs, rtn, opened = _book(p.OPENING_DRIVE, 35)
    verdicts = p.evaluate(refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
                          opened_of=opened,
                          paths=frozenset({p.OPENING_DRIVE}))
    book = p.PromotionBook.from_verdicts(
        verdicts, running_fingerprint_of={p.OPENING_DRIVE: "running"},
        frozen_fingerprint_of={p.OPENING_DRIVE: "frozen"})
    assert not book.admits(p.OPENING_DRIVE)
    assert "fingerprint mismatch" in book.reason(p.OPENING_DRIVE)


# -------------------------------------------------------------- PathReadiness

def test_evaluate_returns_the_independent_window_count_whether_or_not_ready():
    """Round-2 review (N1): the count used to live only inside a failure
    string, absent once the floor cleared. `record_promotion_verdict
    (independent_windows=...)` and sec 3.8's panel both need it every time,
    ready or not.
    """
    refs, rtn, opened = _book(p.OPENING_DRIVE, 35)
    verdict = p.evaluate(refs, starting_capital=1000.0,
                         evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
                         opened_of=opened,
                         paths=frozenset({p.OPENING_DRIVE}))[p.OPENING_DRIVE]
    assert verdict.ready, verdict.summary()
    assert verdict.independent_windows == 35


def test_path_readiness_delegates_unknown_attributes_to_the_wrapped_readiness():
    verdicts = p.evaluate([], starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE,
                          paths=frozenset({p.OPENING_DRIVE}))
    verdict = verdicts[p.OPENING_DRIVE]
    assert verdict.independent_windows == 0
    assert verdict.ready is False
    assert verdict.trades == 0
    assert isinstance(verdict.summary(), str)


# ------------------------------------------------------- disallowed_venues

def test_a_real_venue_is_excluded_by_default_without_being_named():
    """Round-2 review (N2): a bare `frozenset()` default meant blending was
    allowed unless every caller remembered to name the live venue. The
    default now excludes it without being asked.
    """
    at = dt.datetime(2026, 1, 5, 10, 0, tzinfo=ET)
    refs = [_reflection("live-1", at=at, net=500.0, venue="webull-live")]
    verdicts = p.evaluate(refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE,
                          round_trip_net={"live-1": 500.0},
                          opened_of={"live-1": at.date()},
                          paths=frozenset({p.OPENING_DRIVE}))
    assert verdicts[p.OPENING_DRIVE].trades == 0


def test_disallowed_venues_entries_are_normalised_on_both_sides():
    """A caller that names the live venue in a different case or with
    surrounding whitespace must exclude the same evidence as the canonical
    spelling -- not fail to match and silently admit it."""
    at = dt.datetime(2026, 1, 5, 10, 0, tzinfo=ET)
    refs = [_reflection("live-1", at=at, net=500.0, venue="webull-live")]
    verdicts = p.evaluate(refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE,
                          round_trip_net={"live-1": 500.0},
                          opened_of={"live-1": at.date()},
                          disallowed_venues=frozenset({"  WEBULL-LIVE  "}),
                          paths=frozenset({p.OPENING_DRIVE}))
    assert verdicts[p.OPENING_DRIVE].trades == 0


def test_from_verdicts_demotes_regardless_of_readiness():
    refs, rtn, opened = _book(p.OPENING_DRIVE, 35)
    verdicts = p.evaluate(refs, starting_capital=1000.0,
                          evidence_since=SINCE_BEFORE_EVERY_TRADE, round_trip_net=rtn,
                          opened_of=opened,
                          paths=frozenset({p.OPENING_DRIVE}))
    fps = {p.OPENING_DRIVE: "fp-1"}
    book = p.PromotionBook.from_verdicts(
        verdicts, running_fingerprint_of=fps, frozen_fingerprint_of=fps,
        demoted=frozenset({p.OPENING_DRIVE}))
    assert not book.admits(p.OPENING_DRIVE)
    assert "demoted" in book.reason(p.OPENING_DRIVE)


def test_evaluate_states_that_the_caller_withholds_cross_venue_lessons():
    """Round-3 (RN2, the round-2 note's N3): `evaluate` does not itself apply
    `LearningLoop.withhold_cross_venue`, so its contract must say the caller
    does -- RM-H wires it from this docstring, and a caller that skipped it
    would grade a split-venue trip as a real one."""
    assert "LearningLoop.withhold_cross_venue" in (p.evaluate.__doc__ or "")
