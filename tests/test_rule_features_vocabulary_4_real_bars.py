"""The vocabulary 4 features against the REAL recorded bars (24 Nov 2026), read only.

The research brief of 24 Nov (section 2.2) measured the overnight gap of TSLA over the 40 sessions 29 Sep to 23 Nov 2026 with a
script written without the new code: the last regular-session bar's close to the next session's 09:30 bar's open. Two tests
hold the feature to those numbers, and one holds the OLD features to what they read before vocabulary 4 (a digest of their values
at 15-minute steps over the 41 recorded sessions, computed on ``c349e90f`` before any edit).

**Two of the tests below are hindsight tests (review of 24 Nov, SHOULD-FIX 3):** they read each bar's LAST ``final`` line and ignore
when it was written, so they prove the arithmetic against an independent oracle and say nothing about what a replay reads at an
instant. What a replay reads goes through ``BarTape.load`` and ``final_at``, as the loop does; the one test that does it is
``test_a_gap_was_read_before_the_open_bar_was_final_on_the_recorded_sessions`` (the 09:30 bar was final 7 to 63 s after its minute on the
sessions of 28 Oct to 23 Nov, so the gap is unknown at 09:31:05 and known by 09:32:30).

Skipped when the recording is not on the machine (a fresh clone, the suite's ``git archive`` export): nothing here writes, and
nothing here reads anything but ``bars/webull-YYYY-MM-DD.jsonl`` of the bot's data folder (market data only; the folder is taken
from the password database as ``tests/conftest.py`` does). The recording's own recorder is not used: the reader below turns
the ``version`` and ``final`` lines into bars itself, so an error in ``BarBook`` cannot hide behind itself.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import itertools
import json
import os
import pwd
from pathlib import Path

import pytest

from tbot.config import DEFAULTS
from tbot.data.bars import Bar
from tbot.market_calendar import ET, session_for
from tbot.shadow_learning.rules import features
from tbot.storage.bar_book import BarBook

BARS_DIR = Path(pwd.getpwuid(os.getuid()).pw_dir) / ".trading-bot" / "bars"
FIRST, LAST = dt.date(2026, 9, 28), dt.date(2026, 11, 23)
OLD_FEATURES = ("rsi5", "macd_hist5", "macd_hist_slope5", "adx5", "drive_adx5", "momentum_regime", "move_from_open_pct",
                "minute_of_day", "session_range_pos", "vwap_gap_pct")

# The brief's measured gaps (section 2.2), sorted, percent; 29 Sep to 23 Nov, 40 sessions.
BRIEF_GAPS = [-4.69, -3.22, -2.90, -2.54, -1.99, -1.79, -1.55, -1.28, -1.12, -1.10, -1.09, -0.80, -0.63, -0.52, -0.39, -0.31,
              -0.06, 0.30, 0.37, 0.42, 0.57, 0.62, 0.62, 0.67, 0.67, 0.78, 0.86, 1.13, 1.23, 1.34, 1.52, 1.58, 1.61, 1.71,
              1.75, 1.79, 1.82, 2.09, 3.16, 8.39]

# sha256 of the old features' values (rounded to 9 places, with their reasons) at 15-minute steps over the 41 sessions
# (``old_feature_digest``), computed on c349e90f (the base of vocabulary 4) BEFORE any edit.
OLD_FEATURE_DIGEST = "ad0539c820bc6edc5ae6d7ac65dfe404f4050a3ab63446bee7475ab847935b36"
OLD_FEATURE_INSTANTS = 1042

pytestmark = pytest.mark.skipif(
    not all((BARS_DIR / f"webull-{d}.jsonl").exists() for d in (FIRST, LAST)),
    reason="the recorded bars of 28 Sep to 23 Nov 2026 are not on this machine")


def _trading_days() -> list[dt.date]:
    out, day = [], FIRST
    while day <= LAST:
        if session_for(day) is not None:
            out.append(day)
        day += dt.timedelta(days=1)
    return out


def read_session(day: dt.date) -> list[Bar]:
    """The final 1-minute bars of ``day`` from the recorder's file: each ``final`` line names the version (its content hash) the
    bar book confirmed; the last confirmation of a minute wins."""
    versions: dict[tuple[str, str], dict] = {}
    final: dict[str, str] = {}
    with open(BARS_DIR / f"webull-{day}.jsonl", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row.get("kind") == "version" and row.get("interval") == "1m":
                versions[(row["bar_ts"], row["content_hash"])] = row
            elif row.get("kind") == "final" and row.get("interval") == "1m":
                final[row["bar_ts"]] = row["content_hash"]
    out = []
    for stamp, content in final.items():
        v = versions[(stamp, content)]
        out.append(Bar(ts=dt.datetime.fromisoformat(stamp), open=v["o"], high=v["h"], low=v["l"], close=v["c"],
                       volume=v["v"]))
    return sorted(out, key=lambda b: b.ts)


@pytest.fixture(scope="module")
def sessions() -> dict[dt.date, list[Bar]]:
    return {d: read_session(d) for d in _trading_days()}


def _tape(sessions: dict[dt.date, list[Bar]], day: dt.date) -> list[Bar]:
    days = sorted(sessions)
    i = days.index(day)
    out: list[Bar] = []
    for d in days[max(0, i - features.SEED_SESSIONS + 1): i + 1]:
        out += sessions[d]
    return out


def _gap_oracle(sessions: dict[dt.date, list[Bar]]) -> dict[dt.date, float]:
    """The brief's definition, written without the feature: the 09:30 bar's open over the last bar's close of the session
    before it in the recording (every trading day from 28 Sep has a file, so the file before is the day before)."""
    days = sorted(sessions)
    out = {}
    for prev, day in itertools.pairwise(days):
        open_bar = next(b for b in sessions[day] if b.ts.astimezone(ET) == session_for(day).open.astimezone(ET))
        out[day] = (open_bar.open / sessions[prev][-1].close - 1.0) * 100.0
    return out


# ------------------------------------------------------------------------------------ the gap
def test_the_recording_holds_what_the_brief_measured(sessions):
    """41 sessions, 40 gaps, 390 bars each from 29 Sep (28 Sep holds 15:30 to 15:59 only), the last bar of each the session's
    last minute: the facts the feature rests on."""
    assert len(sessions) == 41
    for day, bars in sessions.items():
        want = 30 if day == FIRST else 390
        assert len(bars) == want, (day, len(bars))
        assert bars[-1].ts.astimezone(ET) == (session_for(day).close - dt.timedelta(minutes=1)).astimezone(ET), day


def test_a_gap_on_the_23_nov_session_was_not_8_39_percent(sessions):
    """The real-data oracle: 23 Nov opened +8.39% over Friday's last bar close (and 4 Nov opened -4.69%). Hindsight: every bar
    of the session is handed in, whenever the bar book made it final."""
    for day, want in ((dt.date(2026, 11, 23), 8.39), (dt.date(2026, 11, 4), -4.69)):
        now = session_for(day).open + dt.timedelta(minutes=1, seconds=5)
        fs = features.compute_bar_features(_tape(sessions, day), now=now, config=DEFAULTS)
        assert round(fs.values["gap_pct"], 2) == want, (day, fs.values["gap_pct"], fs.reasons.get("gap_pct"))


def test_a_gap_was_not_the_one_the_brief_measured_on_every_recorded_session(sessions):
    """All 40 gaps equal an oracle written without the feature to the last bit of float arithmetic, and sorted they are the
    brief's list to the two places it gave. Hindsight, by design: each bar is handed in as soon as its minute has ended, which
    is NOT what a replay reads at 09:31:05 (the 09:30 bar is final later; see the point-in-time test below)."""
    oracle = _gap_oracle(sessions)
    got = {}
    for day in sorted(sessions)[1:]:
        now = session_for(day).open + dt.timedelta(minutes=1, seconds=5)
        fs = features.compute_bar_features(_tape(sessions, day), now=now, config=DEFAULTS)
        assert fs.values["gap_pct"] == pytest.approx(oracle[day], abs=1e-9), (day, fs.reasons.get("gap_pct"))
        got[day] = fs.values["gap_pct"]
    assert len(got) == 40
    assert [round(v, 2) for v in sorted(got.values())] == BRIEF_GAPS
    assert dt.date(2026, 9, 28) not in got


def test_the_gap_was_unknown_on_the_first_recorded_session(sessions):
    """28 Sep has no earlier session in the recording: unknown, never a gap against 0 or against itself."""
    now = session_for(FIRST).open + dt.timedelta(minutes=1, seconds=5)
    fs = features.compute_bar_features(_tape(sessions, FIRST), now=now, config=DEFAULTS)
    assert fs.values["gap_pct"] is None and fs.reasons["gap_pct"]


def _open_bar_final_at(day: dt.date) -> dt.datetime:
    """When the bar book first wrote the ``final`` line of the 09:30 bar of ``day``, from the raw file."""
    want = session_for(day).open.astimezone(ET)
    best = None
    with open(BARS_DIR / f"webull-{day}.jsonl", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            if row.get("kind") == "final" and row.get("interval") == "1m" \
                    and dt.datetime.fromisoformat(row["bar_ts"]).astimezone(ET) == want:
                at = dt.datetime.fromisoformat(row["final_at"])
                best = at if best is None or at < best else best
    assert best is not None, day
    return best


def test_a_gap_was_read_before_the_open_bar_was_final_on_the_recorded_sessions(sessions):
    """SHOULD-FIX 3 (and 1) of the review: the semantics an arm sees. Through ``BarTape.load`` (``final_at`` counts, as in the
    loop; the recording is read, nothing is written), the gap is unknown at 09:31:05 exactly when the 09:30 bar was not yet
    final, and equals the oracle at 09:32:30. On every session from 28 Oct the bar was final 7 to 63 s after its minute (this
    reading allows up to 90 s; 30 Oct is the one session of those whose open bar was never final by the loop's cutoff), so an arm gated on ``gap_pct`` cannot enter at the 09:31:05 observation."""
    book = BarBook(BARS_DIR.parent)
    oracle = _gap_oracle(sessions)
    checked = unknown_at_0931 = 0
    never_served = []
    for day in sorted(sessions):
        if day < dt.date(2026, 10, 28):
            continue
        final_at = _open_bar_final_at(day)
        open_ts = session_for(day).open
        cutoff = session_for(day).close + dt.timedelta(minutes=5)
        tape = features.BarTape.load(book, "TSLA", "webull", as_of=cutoff, sessions=features.SEED_SESSIONS)
        early = open_ts + dt.timedelta(minutes=1, seconds=5)
        late = open_ts + dt.timedelta(minutes=2, seconds=30)
        if final_at > cutoff:
            # 30 Oct: the bar book finalised the open bar days later (262,761 s): nothing of that day was served by the cutoff
            never_served.append(day)
            fs = features.compute_bar_features(tape.one_minute_at(late), now=late, config=DEFAULTS)
            assert fs.values["gap_pct"] is None, day
            continue
        lag = (final_at - (open_ts + dt.timedelta(minutes=1))).total_seconds()
        assert 0.0 < lag <= 90.0, (day, lag)
        fs = features.compute_bar_features(tape.one_minute_at(early), now=early, config=DEFAULTS)
        assert (fs.values["gap_pct"] is None) == (final_at > early), (day, lag, fs.values["gap_pct"])
        fs = features.compute_bar_features(tape.one_minute_at(late), now=late, config=DEFAULTS)
        assert fs.values["gap_pct"] == pytest.approx(oracle[day], abs=1e-9), (day, fs.reasons.get("gap_pct"))
        checked += 1
        unknown_at_0931 += final_at > early
    assert never_served == [dt.date(2026, 10, 30)], never_served
    assert checked == 18, checked
    assert unknown_at_0931 == checked, "every one of these sessions finalised the open bar after 09:31:05"


# ----------------------------------------------------------------------------- the returns, real bars
def test_a_return_on_real_bars_differed_from_an_independent_reading(sessions):
    """(Hindsight, as above.) At every 5th minute of three real sessions, the 15- and 30-minute returns equal a plain reading of the day's bar
    list (the bar 15 and 30 positions earlier: the recording has no holes inside these sessions, so position and stamp
    agree) and are unknown only where the plain reading has no earlier bar."""
    for day in (dt.date(2026, 10, 9), dt.date(2026, 11, 20), dt.date(2026, 11, 23)):
        bars = sessions[day]
        assert len(bars) == 390
        tape = _tape(sessions, day)
        for k in range(0, 389, 5):
            now = bars[k].ts + dt.timedelta(minutes=1, seconds=5)
            fs = features.compute_bar_features(tape, now=now, config=DEFAULTS)
            for n, name in ((15, "ret15_pct"), (30, "ret30_pct")):
                if k >= n:
                    assert fs.values[name] == pytest.approx((bars[k].close / bars[k - n].close - 1.0) * 100.0, abs=1e-9), \
                        (day, k, name)
                else:
                    assert fs.values[name] is None, (day, k, name)


# --------------------------------------------------------------------------- the old features did not move
def _digest_instants(sessions):
    for day in sorted(sessions):
        session = session_for(day)
        tape = _tape(sessions, day)
        n = 30 if day == FIRST else 390
        first = 360 if day == FIRST else 0
        for minute in range(first + 1, first + n + 1, 15):
            yield day, minute, tape, session.open + dt.timedelta(minutes=minute, seconds=5)


def old_feature_digest(sessions) -> tuple[str, int]:
    """sha256 of the old features' values (rounded, with reasons) at 15-minute steps over the recorded sessions."""
    h = hashlib.sha256()
    count = 0
    for day, minute, tape, now in _digest_instants(sessions):
        fs = features.compute_bar_features(tape, now=now, config=DEFAULTS)
        row = {name: (round(fs.values[name], 9) if isinstance(fs.values[name], float) else fs.values[name])
               for name in OLD_FEATURES}
        row["why"] = {name: fs.reasons.get(name) for name in OLD_FEATURES}
        h.update(json.dumps([str(day), minute, row], sort_keys=True).encode())
        count += 1
    return h.hexdigest(), count


def test_adding_vocabulary_4_changed_what_the_old_features_read_on_real_instants(sessions):
    """The differential of the brief (section 4.2): the ten features the vocabulary had before read, at 15-minute steps over
    all 41 recorded sessions, exactly what they read on c349e90f."""
    digest, count = old_feature_digest(sessions)
    assert count == OLD_FEATURE_INSTANTS and count > 900
    assert digest == OLD_FEATURE_DIGEST
