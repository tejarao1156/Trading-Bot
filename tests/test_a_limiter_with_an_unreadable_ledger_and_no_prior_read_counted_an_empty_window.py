"""Build group DATA-HOUSEKEEPING, item 1 (WO-E-NR2-FOLLOW C2): a limiter that has never
read the ledger and finds it unreadable cannot see the other writers on the key.

The WO-E-NR2 Opus review (probe P5): process B sent 40 requests, the ledger was then
overwritten with bytes that are not UTF-8, and a freshly started process A counted an empty
window and sent 48 more inside seven seconds -- 88 requests in one true window against the
vendor's 60, the 429 that opens the reader's breaker for 900 s.

The rule these tests pin, as semantics and not as a recipe:

* A limiter that has NEVER read the ledger successfully and finds it unreadable treats ONE
  60 s window as full for the writers it cannot see: ``remaining`` answers 0 until 60 s
  after the first such failure (judged on the ``now`` the caller passes), then counts its
  own sends from memory as before, and its first ``record`` repairs the file.
* A MISSING file is a first run, not an unreadable one.
* Once any read has succeeded (a missing-file read counts) an unreadable file keeps
  yesterday's behaviour: count from memory, warn once, no blind window.
* The blind window is spent once per process until a successful read. Re-armed each minute
  it would be a limiter that never sends, never writes and never repairs the file.

No network, no credentialed SDK, nothing that can place an order.
"""
from __future__ import annotations

import datetime as dt
import json
import logging
import os
from pathlib import Path

import pytest

from tbot.data import webull_chain
from tbot.data.webull_chain import _RollingRequestLimiter
from tests.test_webull_chain_production_cap import (
    NOW,
    _burst,
    _refuse_every_write,
    _widest_window,
)

LIMIT = 48


def _secs(n: float) -> dt.datetime:
    return NOW + dt.timedelta(seconds=n)


def _unreadable(path: Path, kind: str) -> None:
    """Put an unreadable ledger at ``path`` (the parent exists)."""
    if kind == "not_utf8":
        path.write_bytes(b"\xff\xfe\x00\x80 not utf-8 \xc3\x28")
    elif kind == "truncated_json":
        path.write_text('[[1790000000.0, "writer"], [1790000001.0, "wri')
    elif kind == "not_a_list":
        path.write_text(json.dumps({"stamps": [1, 2, 3]}))
    elif kind == "deeply_nested":
        path.write_bytes(b"[" * 200_000 + b"]" * 200_000)
    elif kind == "directory":
        path.mkdir()
    elif kind == "no_permission":
        path.write_text("[]")
        path.chmod(0o000)
    else:  # pragma: no cover
        raise AssertionError(kind)


UNREADABLE_KINDS = ["not_utf8", "truncated_json", "not_a_list", "deeply_nested",
                    "directory"]
if os.geteuid() != 0:  # root ignores file modes
    UNREADABLE_KINDS.append("no_permission")


def _second_process_over(tmp_path: Path, kind: str):
    """The review's probe P5: B sent 40, the file became unreadable, A started fresh."""
    path = tmp_path / "rate" / "option_snapshot.json"
    other = _RollingRequestLimiter(LIMIT, path)
    for _ in range(40):
        other.record(NOW)
    assert path.exists()
    path.unlink()
    _unreadable(path, kind)
    return path, other


@pytest.mark.parametrize("kind", UNREADABLE_KINDS)
def test_a_second_process_over_an_unreadable_ledger_counted_an_empty_window(
    tmp_path: Path, kind: str,
):
    """P5: B had sent 40 and A, fresh over a file it cannot read, sent 48 more in seven
    seconds (88 in one true window). A limiter that has never read the ledger treats one
    60 s window as full for the writers it cannot see."""
    path, _other = _second_process_over(tmp_path, kind)
    try:
        fresh = _RollingRequestLimiter(LIMIT, path)

        sent = _burst(fresh, _secs(7))

        assert sent == [], (
            f"{len(sent)} requests sent over a ledger ({kind}) the process could not "
            "read: 40 from another writer plus these is past the vendor's 60 in one window")
        assert fresh.remaining(_secs(7)) == 0
        assert fresh.remaining(_secs(30)) == 0
        assert fresh.remaining(_secs(66.9)) == 0, "the blind window ended early"
    finally:
        if kind == "no_permission":
            path.chmod(0o600)


@pytest.mark.parametrize("kind", UNREADABLE_KINDS)
def test_the_blind_window_never_ended_or_never_repaired_the_ledger(tmp_path: Path, kind: str):
    """After the one blind window the limiter sends from memory (never past its own cap) and
    its first record() repairs the file, so the next reader sees a ledger again."""
    path, _other = _second_process_over(tmp_path, kind)
    try:
        fresh = _RollingRequestLimiter(LIMIT, path)
        assert fresh.remaining(NOW) == 0                  # the first failure, at NOW

        assert fresh.remaining(_secs(60.0)) == LIMIT, "still blind after the window"
        if kind == "directory":
            return        # os.replace cannot put a file over a directory: nothing to repair
        sent = _burst(fresh, _secs(61))
        assert len(sent) == LIMIT
        assert _widest_window(sent) <= LIMIT
        on_disk = json.loads(path.read_text())
        assert len(on_disk) == LIMIT and all(w == fresh._writer for _s, w in on_disk), (
            "the first record() after the window did not repair the ledger")
    finally:
        if kind == "no_permission" and path.exists():
            path.chmod(0o600)


def test_the_blind_window_was_judged_on_a_clock_the_caller_did_not_pass(tmp_path: Path):
    """``remaining(now)`` is judged on the ``now`` it is handed, never a wall or monotonic
    clock of its own: replay and the suite drive the limiter on fake time."""
    path = tmp_path / "rate" / "option_snapshot.json"
    path.parent.mkdir()
    _unreadable(path, "not_utf8")
    limiter = _RollingRequestLimiter(LIMIT, path)

    assert limiter.remaining(_secs(0)) == 0
    assert limiter.remaining(_secs(59.99)) == 0
    assert limiter.remaining(_secs(60.0)) == LIMIT      # exactly 60 s after the first failure
    # no real time passed between those calls: only the argument moved the answer


def test_the_blind_window_re_armed_every_minute(tmp_path: Path, monkeypatch):
    """The blind window is spent ONCE per process until a successful read. If it re-armed
    each time it expired the limiter would never send, never write and never repair the
    file. Here the file can never be repaired (every write is refused), so the file stays
    unreadable for the whole run, and the limiter must still send in the second, third and
    fourth minutes -- from memory, under its own cap."""
    path = tmp_path / "rate" / "option_snapshot.json"
    path.parent.mkdir()
    _unreadable(path, "not_utf8")
    _refuse_every_write(monkeypatch)
    limiter = _RollingRequestLimiter(LIMIT, path)
    assert limiter.remaining(_secs(0)) == 0

    sent: list[dt.datetime] = []
    for minute in (1, 2, 3, 4):
        at = _secs(60 * minute + 1)
        sent += _burst(limiter, at)

    assert len(sent) == 4 * LIMIT, (
        f"{len(sent)} sent over four minutes: the limiter went blind again after the "
        "window it had already spent")
    assert _widest_window(sent) <= LIMIT


def test_a_missing_ledger_was_treated_as_unreadable(tmp_path: Path):
    """A MISSING file is a first run (nobody has sent yet), not an unreadable one: the
    very first ``remaining`` on a clean machine is the full window. Also a ledger whose
    directory is a plain file (``ENOTDIR``): no writer can ever have written there, so
    there is no one to be blind to."""
    fresh = _RollingRequestLimiter(LIMIT, tmp_path / "rate" / "option_snapshot.json")
    assert fresh.remaining(NOW) == LIMIT
    assert len(_burst(fresh, NOW)) == LIMIT

    blocked = tmp_path / "blocked"
    blocked.write_text("a file where the directory should be")
    under_a_file = _RollingRequestLimiter(LIMIT, blocked / "option_snapshot.json")
    assert under_a_file.remaining(NOW) == LIMIT


def test_a_limiter_that_had_read_the_ledger_went_blind_when_it_became_unreadable(
    tmp_path: Path, caplog,
):
    """The review's probe P4 must not change: readable, unreadable, readable again. Once any
    read has succeeded an unreadable file keeps today's behaviour -- the sends already seen
    and the process's own stay counted from memory, one warning, NO blind window."""
    path = tmp_path / "rate" / "option_snapshot.json"
    other = _RollingRequestLimiter(LIMIT, path)
    for _ in range(40):
        other.record(NOW)
    mine = _RollingRequestLimiter(LIMIT, path)
    assert mine.remaining(_secs(1)) == 8                  # a successful read

    path.write_bytes(b"\xff\xfe\x00\x80 not utf-8")        # now unreadable
    with caplog.at_level(logging.WARNING, logger=webull_chain.log.name):
        caplog.clear()
        assert mine.remaining(_secs(2)) == 8, "the memory of the 40 was lost or a blind window opened"
        sent = _burst(mine, _secs(3))
        assert len(sent) == 8
        assert mine.remaining(_secs(4)) == 0
    assert len([r for r in caplog.records if "rate ledger" in r.getMessage()]) == 1

    # readable again (the writer that wrote it repaired it): the count carries on
    path.write_text("[]")
    assert mine.remaining(_secs(5)) == 0                  # 40 foreign + 8 own still inside
    assert mine.remaining(_secs(62)) == LIMIT - 8         # 8 of its own sends, at +3 s, remain


def test_a_missing_file_read_did_not_count_as_a_successful_read(tmp_path: Path):
    """A missing file IS a successful read (of an empty ledger). A limiter that started on a
    clean machine and later meets a corrupt file keeps today's behaviour: no blind window."""
    path = tmp_path / "rate" / "option_snapshot.json"
    limiter = _RollingRequestLimiter(LIMIT, path)
    assert limiter.remaining(NOW) == LIMIT                # the missing-file read

    path.parent.mkdir(parents=True, exist_ok=True)
    _unreadable(path, "truncated_json")

    assert limiter.remaining(_secs(10)) == LIMIT, (
        "a limiter that had read the (missing) ledger went blind on a later corrupt file")


def test_a_clock_stepped_back_during_the_blind_window_ended_it_for_ever_or_early(
    tmp_path: Path,
):
    """The window is judged on the caller's ``now``, so a clock that steps back could
    either end the window early or keep it shut for as long as the step. A step inside the
    skew allowance the limiter already tolerates (120 s) stays blind; a step past it, such as
    a wall clock corrected by an hour, must not leave the limiter blind for an hour."""
    path = tmp_path / "rate" / "option_snapshot.json"
    path.parent.mkdir()
    _unreadable(path, "not_utf8")
    limiter = _RollingRequestLimiter(LIMIT, path)
    assert limiter.remaining(_secs(0)) == 0

    assert limiter.remaining(_secs(-5)) == 0, "a one-second NTP step ended the blind window"
    assert limiter.remaining(_secs(-3600)) == LIMIT, (
        "a clock stepped back an hour left the limiter blind for the hour")


@pytest.mark.parametrize("step_back_s, blind", [(100, True), (120, True), (121, False),
                                                (200, False)])
def test_the_blind_window_kept_a_step_back_past_the_skew_allowance_or_dropped_one_inside_it(
    tmp_path: Path, step_back_s: int, blind: bool,
):
    """The edge, not only the extremes: the allowance is the ledger's own 120 s
    (``_LEDGER_MAX_FUTURE_S``), inclusive. A step back of 100 s or exactly 120 s is skew and
    the limiter stays blind; 121 s or 200 s is a corrected clock, and a limiter blind for the
    length of that step would send nothing for as long. An allowance wider or narrower than
    the ledger's is a different rule from the one this limiter documents."""
    path = tmp_path / "rate" / "option_snapshot.json"
    path.parent.mkdir()
    _unreadable(path, "not_utf8")
    limiter = _RollingRequestLimiter(LIMIT, path)
    assert limiter.remaining(_secs(0)) == 0

    got = limiter.remaining(_secs(-step_back_s))

    assert got == (0 if blind else LIMIT), (
        f"a clock stepped back {step_back_s} s: remaining {got}, expected "
        f"{'0 (skew, still blind)' if blind else f'{LIMIT} (a corrected clock, not blind)'}")


def test_a_ledger_removed_between_the_stat_and_the_read_was_called_unreadable(
    tmp_path: Path, monkeypatch,
):
    """The file exists for the ``os.stat`` and is gone for the read (another process removed
    it in between). Nobody has a ledger there to have sent from, so this is a first run and
    not an unreadable file: the limiter does not sit out a blind window it cannot account for."""
    path = tmp_path / "rate" / "option_snapshot.json"
    path.parent.mkdir()
    path.write_text("[]")
    real_read_text = Path.read_text

    def vanished(self, *args, **kwargs):
        if self == path:
            raise FileNotFoundError(path)
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", vanished)
    limiter = _RollingRequestLimiter(LIMIT, path)

    assert limiter.remaining(NOW) == LIMIT, "a file that vanished mid-read blinded the limiter"
    assert limiter.remaining(_secs(1)) == LIMIT


# ---------------------------------------------------------------- equivalence on a readable file
def _decisions(limiter_class) -> list[int]:
    """Two to three writers on ONE readable ledger under ONE shared clock, with restarts and
    a deleted file: the answer of every ``remaining`` the stream asks."""
    import random
    import tempfile

    rng = random.Random(20261004)
    out: list[int] = []
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "rate" / "option_snapshot.json"
        writers = [limiter_class(LIMIT, path), limiter_class(LIMIT, path)]
        t = 0.0
        for _step in range(220):
            t += int(rng.random() * 9)                    # 0..8 s, shared by every writer
            at = NOW + dt.timedelta(seconds=t)
            roll = rng.random()
            if roll < 0.04:
                writers[int(rng.random() * len(writers))] = limiter_class(LIMIT, path)
            elif roll < 0.06 and path.exists():
                path.unlink()
            elif roll < 0.08 and len(writers) < 3:
                writers.append(limiter_class(LIMIT, path))
            who = writers[int(rng.random() * len(writers))]
            left = who.remaining(at)
            out.append(left)
            for _ in range(min(left, int(rng.random() * 30))):
                who.record(at)
    return out


# The answer of every remaining() in that stream, produced by the limiter as it was BEFORE
# the blind window existed (base_tsla 852e636). On a readable file the new limiter must make
# the same decision at every step.
_BASE_DECISIONS_ON_A_READABLE_FILE_SHA256 = (
    "6dbb05df6874c3f90d87813e747117c6b576babee1ac0e8fa5854b1390247309"
)


def test_a_readable_ledger_gave_different_decisions_after_the_blind_window_was_added():
    """Requirement zero: with a readable file under one shared clock the new limiter decides
    exactly as the old one did, at every step of a stream with restarts and a deleted file.
    The stream's answers are pinned by their digest (the base class produced them)."""
    import hashlib

    got = _decisions(_RollingRequestLimiter)
    digest = hashlib.sha256(json.dumps(got).encode()).hexdigest()
    assert max(got) == LIMIT and min(got) == 0, "the stream no longer reaches both extremes"
    assert digest == _BASE_DECISIONS_ON_A_READABLE_FILE_SHA256, digest
