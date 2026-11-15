"""Multi-round daily LLM council discussion (MULTI-ROUND-DISCUSSION, 9 Nov 2026): the
operator's own words, "10 or 15 turns, but intelligent turns... it has to intelligently
stop."

``run_discussion_rounds`` owns the stopping rule in isolation from any real model call --
tested here with a fake ``ask_round`` callback, exactly the shape
``tests/test_parameter_candidates.py``'s own dispatcher tests use a fake handler for. The
real wiring (``tbot.llm.shadow.Shadow._run_daily_review``) is covered by the existing
``tests/test_daily_review_discussion_cannot_reach_the_live_desk.py`` for the live-desk
unreachability property; this file is about the stopping rule's own correctness.
"""
from __future__ import annotations

from tbot.llm.daily_review_discussion import (
    MAX_DISCUSSION_ROUNDS,
    MIN_ROUNDS_BEFORE_STABILITY_CHECK,
    DiscussionReply,
    discussion_is_stable,
    run_discussion_rounds,
)

# --------------------------------------------------------------------- discussion_is_stable


def test_stable_when_every_models_reply_is_identical_both_rounds():
    previous = {"m1": "the funnel looks fine", "m2": "no objection"}
    current = {"m1": "the funnel looks fine", "m2": "no objection"}
    assert discussion_is_stable(previous, current) is True


def test_not_stable_when_any_models_reply_changed():
    previous = {"m1": "the funnel looks fine", "m2": "no objection"}
    current = {"m1": "actually I think it's too strict", "m2": "no objection"}
    assert discussion_is_stable(previous, current) is False


def test_whitespace_only_differences_still_read_as_stable():
    previous = {"m1": "the funnel looks fine"}
    current = {"m1": "  the funnel looks fine  "}
    assert discussion_is_stable(previous, current) is True


def test_not_stable_when_a_model_dropped_out_or_a_new_one_appeared():
    previous = {"m1": "x", "m2": "y"}
    assert discussion_is_stable(previous, {"m1": "x"}) is False
    assert discussion_is_stable(previous, {"m1": "x", "m2": "y", "m3": "z"}) is False


def test_an_empty_current_is_never_stable():
    assert discussion_is_stable({"m1": "x"}, {}) is False


def test_an_empty_previous_is_never_stable():
    """Defence in depth: `run_discussion_rounds` also gates this with
    `MIN_ROUNDS_BEFORE_STABILITY_CHECK`, but this function must not trip on a first-round
    comparison against nothing even if called directly."""
    assert discussion_is_stable({}, {"m1": "x"}) is False


# --------------------------------------------------------------------------- run_discussion_rounds


def test_stops_early_once_every_reply_stabilises():
    """The primary stopping signal: once the panel stops changing its wording, the
    discussion ends well short of the hard ceiling."""
    calls: list[int] = []

    def ask_round(round_number, previous_round_replies):
        calls.append(round_number)
        return {"m1": "always the same answer", "m2": "always the same answer too"}

    final, rounds_run = run_discussion_rounds(ask_round, max_rounds=15)

    assert rounds_run == MIN_ROUNDS_BEFORE_STABILITY_CHECK == 2
    assert calls == [1, 2]
    assert final == {"m1": "always the same answer", "m2": "always the same answer too"}


def test_a_single_round_never_reads_as_converged():
    """`MIN_ROUNDS_BEFORE_STABILITY_CHECK` requires at least 2 rounds before the stability
    check can even fire -- round 1 alone, however repetitive, must still run round 2."""
    calls: list[int] = []

    def ask_round(round_number, previous_round_replies):
        calls.append(round_number)
        return {"m1": "same"}

    _final, rounds_run = run_discussion_rounds(ask_round, max_rounds=15)
    assert rounds_run >= 2
    assert len(calls) >= 2


def test_stops_at_the_hard_ceiling_when_replies_keep_changing():
    """The backstop: a panel that never settles still stops, bounded, rather than running
    forever."""
    calls: list[int] = []

    def ask_round(round_number, previous_round_replies):
        calls.append(round_number)
        return {"m1": f"round {round_number}'s own different answer"}

    final, rounds_run = run_discussion_rounds(ask_round, max_rounds=5)

    assert rounds_run == 5
    assert calls == [1, 2, 3, 4, 5]
    assert final == {"m1": "round 5's own different answer"}


def test_the_default_hard_ceiling_matches_the_operators_own_number():
    assert MAX_DISCUSSION_ROUNDS == 15


def test_stops_immediately_on_an_empty_round_rather_than_repeating_nothing():
    """A round whose own `ask_round` returns nothing (every reply refused, or the prompt
    itself could not be built) ends the loop -- there is no reply to feed forward, and
    repeating an empty round would only burn more calls for the same nothing."""
    calls: list[int] = []

    def ask_round(round_number, previous_round_replies):
        calls.append(round_number)
        return {}

    final, rounds_run = run_discussion_rounds(ask_round, max_rounds=15)
    assert rounds_run == 1
    assert calls == [1]
    assert final == {}


def test_an_empty_round_after_real_rounds_does_not_discard_them():
    """INTEGRATION-AUDIT-9NOV: the real failure mode -- two healthy rounds of real replies,
    then a transient refusal on round 3. The board must still get rounds 1-2's actual text,
    never an empty mapping; `test_stops_immediately_on_an_empty_round_rather_than_repeating_
    nothing` above only exercises an empty ROUND 1, which cannot distinguish this from the
    bug (`previous` is `{}` either way at round 1)."""
    def ask_round(round_number, previous_round_replies):
        if round_number < 3:
            return {"m1": f"round {round_number} answer", "m2": f"round {round_number} reply"}
        return {}

    final, rounds_run = run_discussion_rounds(ask_round, max_rounds=15)
    assert rounds_run == 3
    assert final == {"m1": "round 2 answer", "m2": "round 2 reply"}


def test_previous_round_replies_are_fed_forward_as_discussion_reply_objects():
    """`ask_round`'s second argument is a tuple of `DiscussionReply`, built from the
    PREVIOUS round's own output -- round 1 gets nothing (there is no previous round yet)."""
    seen_previous: list[tuple] = []

    def ask_round(round_number, previous_round_replies):
        seen_previous.append(previous_round_replies)
        if round_number == 1:
            return {"m1": "first answer"}
        return {"m1": "first answer"}        # stable from round 2 on

    run_discussion_rounds(ask_round, max_rounds=15)

    assert seen_previous[0] == ()
    assert seen_previous[1] == (DiscussionReply("m1", "first answer"),)


def test_a_custom_min_rounds_before_stability_check_is_honoured():
    calls: list[int] = []

    def ask_round(round_number, previous_round_replies):
        calls.append(round_number)
        return {"m1": "constant"}

    _final, rounds_run = run_discussion_rounds(
        ask_round, max_rounds=15, min_rounds_before_stability_check=4)
    assert rounds_run == 4
    assert calls == [1, 2, 3, 4]
