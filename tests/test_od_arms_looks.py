"""The two looks of the opening-drive arms reader (S1 of the review, 22 Nov 2026).

The first design read the pass rule on every night from the 30th paired session on, with no alpha spending: the chance that a
null arm crossed at some night from the 30th to the 60th session was about 0.07 for one arm. The pre-registered rule reads it
at exactly two looks, the 30th and the 60th paired judged session, at 0.025 each (Holm over the K arms at each look). Between
the looks nothing is judged. Kill (c) is judged at the looks only, from the state at that look. Every test is named after a
mistake the reader could make.
"""
from __future__ import annotations

import numpy as np
import pytest

from tbot.research import od_arms
from tbot.shadow_learning.rules import stats
from tests._od_arms_support import ARM, CONTROL, build, lot, read, row, text, winner


def _flop(i: int, *, bad: bool = True):
    """A session after a look where the arm loses $500 and the control makes $8."""
    return [row(ARM, i, -500.0 if bad else 20.0, s=-1.0, r=-1.0), row(CONTROL, i, 8.0)], lot(ARM, i, 1)


def _winner_then_flops(n_win: int, n_flop: int):
    rows, lots = winner(n_win)
    for i in range(n_win, n_win + n_flop):
        r, ls = _flop(i)
        rows += r
        lots += ls
    return rows, lots


# =============================================================== the first day a verdict word may appear
@pytest.mark.parametrize("n, start", [(29, "INSUFFICIENT"), (30, "LOOK 1: PASS"), (31, "LOOK 1: PASS"),
                                      (45, "LOOK 1: PASS"), (59, "LOOK 1: PASS"), (60, "PASS at look 1"),
                                      (61, "PASS at look 1"), (90, "PASS at look 1")])
def test_the_reader_judged_every_night_from_the_30th_session(tmp_path, n, start):
    """A verdict word may first appear on the night the 30th paired judged session is read, not before and not on every night
    after. Between the looks (31 to 59) the label says so."""
    rows, lots = winner(n)
    result = read(build(tmp_path, rows, lots))[0]
    assert result.label.startswith(start), (n, result.label)
    out = text(build(tmp_path / "t", rows, lots))
    between = "between looks: not judged" in out.lower()
    assert between is (30 <= n < 60), (n, between)
    assert ("cannot change" in out) is (30 <= n < 60), "the line under the figures says they are the first look's"
    assert len(result.looks) == sum(1 for look in od_arms.LOOK_SESSIONS if n >= look)


def test_a_late_session_changed_the_verdict_of_the_first_look(tmp_path):
    """Look 1 reads the FIRST 30 paired sessions. Fifteen disastrous sessions after it change the count and nothing else: the
    figures, the p, the Holm p and the verdict of look 1 are what they were on the 30th night."""
    rows30, lots30 = winner(30)
    rows45, lots45 = _winner_then_flops(30, 15)
    at30 = read(build(tmp_path / "a", rows30, lots30))[0]
    at45 = read(build(tmp_path / "b", rows45, lots45))[0]
    assert at45.paired == 45 and at30.paired == 30
    a, b = at30.looks[0], at45.looks[0]
    for field in ("paired", "arm_mean_net", "control_mean_net", "mean_difference", "without_best", "arm_lots",
                  "mean_paired_s", "mean_paired_r", "p", "holm_p", "tests", "passed"):
        assert getattr(a, field) == getattr(b, field), field
    assert at45.label.startswith("LOOK 1: PASS") and "PASS" in at30.label
    assert "between looks: not judged" in text(build(tmp_path / "c", rows45, lots45)).lower()


def test_the_second_look_read_more_than_the_first_60_sessions(tmp_path):
    """Look 2 reads the first 60 paired sessions; sessions after the 60th are not read for a verdict."""
    rows60, lots60 = _winner_then_flops(30, 30)
    rows75, lots75 = _winner_then_flops(30, 45)
    at60 = read(build(tmp_path / "a", rows60, lots60))[0]
    at75 = read(build(tmp_path / "b", rows75, lots75))[0]
    assert len(at60.looks) == len(at75.looks) == 2
    a, b = at60.looks[1], at75.looks[1]
    for field in ("paired", "arm_mean_net", "mean_difference", "without_best", "arm_lots", "p", "holm_p", "tests", "passed"):
        assert getattr(a, field) == getattr(b, field), field
    assert at60.label == at75.label
    assert "after the 60th are not read" in text(build(tmp_path / "c", rows75, lots75))


# ============================================================================ kill (c) at the looks
def _mild(n: int, *, good_after: int | None = None):
    """A noisy arm: positive mean, never clears Holm at 0.0125. From ``good_after`` on, a clear winner."""
    rows, lots = [], []
    for i in range(n):
        if good_after is not None and i >= good_after:
            rows += [row(ARM, i, 30.0 + i % 3, s=2.0, r=2.0), row(CONTROL, i, 8.0)]
        else:
            rows += [row(ARM, i, 4.0 if i % 2 else -2.0, s=1.0, r=1.0), row(CONTROL, i, 0.5)]
        lots += lot(ARM, i, 1)
    return rows, lots


def test_an_arm_that_passed_at_the_first_look_was_stopped_for_no_pass(tmp_path):
    """(c) is "no pass at a pre-set look". The first design used the state of the night: an arm that passed on day 30 and was
    undecided on day 60 was stopped for "no pass in 60 sessions". It passed at look 1; that stands."""
    rows, lots = _winner_then_flops(30, 30)
    result = read(build(tmp_path, rows, lots))[0]
    assert result.looks[0].passed is True and result.looks[1].passed is False
    assert result.kill is None and result.label.startswith("PASS at look 1"), result.label


def test_an_arm_that_never_passed_was_not_stopped_at_the_60th(tmp_path):
    rows, lots = _mild(45)
    mid = read(build(tmp_path / "a", rows, lots))[0]
    assert mid.looks[0].passed is False and mid.looks[0].kill is None
    assert mid.kill is None and mid.label.startswith("LOOK 1: NOT PASSED"), mid.label
    rows, lots = _mild(60)
    end = read(build(tmp_path / "b", rows, lots))[0]
    assert end.looks[1].passed is False
    assert end.kill is not None and end.kill.startswith("(c)") and end.label.startswith("STOPPED"), (end.kill, end.label)


def test_an_arm_that_passed_only_at_the_second_look_was_called_stopped(tmp_path):
    rows, lots = _mild(60, good_after=30)
    result = read(build(tmp_path, rows, lots))[0]
    assert result.looks[0].passed is False and result.looks[1].passed is True, [look.tests for look in result.looks]
    assert result.label.startswith("PASS at look 2") and result.kill is None


def test_a_losing_arm_was_read_past_the_30th_paired_session(tmp_path):
    """(a): at the 30th paired session the mean difference or the arm's own mean net is at or below zero: stop. The first 30
    sessions are read, so later wins do not undo it."""
    rows, lots = [], []
    for i in range(45):
        a = -5.0 if i < 30 else 50.0
        rows += [row(ARM, i, a, s=2.0, r=2.0), row(CONTROL, i, -1.0 if i < 30 else 5.0)]
        lots += lot(ARM, i, 1)
    result = read(build(tmp_path, rows, lots))[0]
    assert result.label.startswith("STOPPED") and result.kill and result.kill.startswith("(a)")


# =================================================================== the error of two looks, simulated
def test_the_family_error_of_two_looks_was_not_five_percent():
    """Null arms (iid normal paired differences), two arms, the one-sided t of the first 30 and of the first 60 sessions. The
    reader's p is a bootstrap-t, which tracks the t. Holm at 0.025 over two arms at each look rejects when the smaller p is at most
    0.0125. The two looks together stay under 0.05; reading the same rule every night from the 30th to the 60th at the first design's
    level (0.025 for the better of two arms, 0.05 Holm) did not. These are the numbers the note quotes."""
    rng = np.random.default_rng(20261122)
    sims, arms, length = 40_000, od_arms.FAMILY_K, 60
    x = rng.standard_normal((sims, arms, length))

    def t_at(n: int) -> np.ndarray:
        part = x[:, :, :n]
        return part.mean(axis=2) / (part.std(axis=2, ddof=1) / np.sqrt(n))

    per_look = od_arms.LOOK_ALPHA / od_arms.FAMILY_K
    crosses = [(t_at(n) >= stats.student_t_quantile(1.0 - per_look, n - 1)).any(axis=1) for n in od_arms.LOOK_SESSIONS]
    two_looks = float((crosses[0] | crosses[1]).mean())
    first = float(crosses[0].mean())
    # the first design: every night from the 30th to the 60th, p <= 0.025 for the better of two arms
    daily = np.zeros(sims, dtype=bool)
    for n in range(30, length + 1):
        daily |= (t_at(n) >= stats.student_t_quantile(1.0 - 0.05 / arms, n - 1)).any(axis=1)
    nightly = float(daily.mean())
    assert 0.020 <= first <= 0.030, first
    assert 0.030 <= two_looks <= 0.050, two_looks
    assert nightly > 0.09, nightly
    assert two_looks < nightly / 2


def test_the_note_gave_a_different_family_error_than_the_simulation():
    """The note quotes the simulation's numbers to the digit it prints; a change of the looks or of the level moves them."""
    from tests._od_arms_support import ROOT
    note = (ROOT / "docs" / "research" / "opening-drive-arms-preregistration-2026-11-22.md").read_text(encoding="utf-8")
    flat = " ".join(note.split())
    assert "about 0.043 for the two looks together" in flat and "about 0.14" in flat
    assert "The level is 0.025 at each look" in flat
    assert "exactly two looks" in flat and "between looks: not judged" in flat
