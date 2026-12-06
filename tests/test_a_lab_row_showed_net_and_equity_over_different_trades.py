"""S8 and N4 of the Shadow-tab fixes (22 Nov 2026): the Lab row's TRADES, NET and EQUITY.

The mistake. On the live page the Lab row of ``K0946_call_hold30m`` read TRADES 21, NET
-$63.64 and EQUITY $5,111.27 on a $5,000 book. The three figures describe two sets of
trades. ``trades`` and ``net`` come from ``LabBook.metrics()``, which counts only the
trades taken while the desk could act (``taken_while_healthy``: capability L3 or L4).
``equity`` comes from the whole portfolio, so it also holds the trade that was taken
outside that set. The row's own note then said "0 of 22 of its trades also cleared the
live bar": its numerator counted judged trades and its denominator counted all of them.

The fix is data and words, in ``lab.py``:

* ``BookStanding.unjudged_trades`` and ``unjudged_net`` say what the row left out, so the
  three figures reconcile: ``equity - capital - net == unjudged_net`` for a book with no
  open position (checked on a replay of the live journal on 22 Nov: all 21 books that
  have trades, to the cent);
* the exploring note divides by the judged count, the number the TRADES column shows;
* the "excluded" note says how many trades remain judged.

Every test drives the real replay path: rows go into a ``LabJournal``, ``StrategyLab.replay``
rebuilds the portfolios and the trades, and ``leaderboard`` builds the standing. Nothing here
sets a field by hand that the live code computes.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import re

import pytest

from tbot.config import load_config
from tbot.shadow_learning.research.lab import (
    BookSpec,
    LabBook,
    StrategyLab,
)
from tbot.shadow_learning.research.lab_gates import LIVE
from tbot.shadow_learning.research.lab_journal import LabJournal

T0 = dt.datetime(2026, 11, 18, 15, 0, tzinfo=dt.UTC)          # 10:00 ET, a Wednesday
CAPITAL = 5000.0
ENTRY_FEE = 0.65
EXIT_FEE = 0.65


def _spec(book_id: str = "T_a", **overrides) -> BookSpec:
    base = dict(book_id=book_id, name="a fixture book", dte_min=1, dte_max=45,
                max_cost_per_contract=800.0, max_hold_hours=2.0,
                target_fraction=0.50, hypothesis="a fixture, not a strategy",
                capital=CAPITAL)
    base.update(overrides)
    return BookSpec(**base)


def _lab(*specs: BookSpec) -> StrategyLab:
    cfg = load_config({"TBOT_DATA_DIR": "/tmp/p22-shadowtab-lab-unused"})
    return StrategyLab(config=cfg, books=[LabBook.build(s) for s in specs],
                       journal=LabJournal(path=None))


def _round_trip(lab: StrategyLab, book_id: str, i: int, *, entry: float, exit: float,
                level: str | None, act_threshold: float = 0.0,
                entry_fee: float = ENTRY_FEE, exit_fee: float = EXIT_FEE) -> float:
    """Write the ``open`` and ``close`` rows of one round trip, as the live loop does.

    ``level=None`` leaves the key out, which is a row written before the field existed.
    Returns the trade's net after fees, in dollars.
    """
    occ = f"TSLA261218C{300000 + 1000 * i:08d}"
    opened_at = T0 + dt.timedelta(minutes=10 * i)
    closed_at = opened_at + dt.timedelta(minutes=5)
    lab.journal.append({
        "key": f"{book_id}|open|{occ}|{opened_at:%Y%m%dT%H%M}",
        "event": "open", "book": book_id, "ts": opened_at.isoformat(), "occ": occ,
        "entry": entry, "quantity": 1, "fees": entry_fee, "friction": 0.0,
        "spread": 0.05, "dte": 30, "delta": 0.4, "confidence": 0.6,
        "carried_by": "chart", "unusual": False, "theo": None,
        "act_threshold": act_threshold, "gates": "live", "trigger": "signal",
        "scheduled_at": "",
        **({"capability_level": level} if level is not None else {}),
    })
    fees = entry_fee + exit_fee
    net = (exit - entry) * 100.0 - fees
    close = {
        "key": f"{book_id}|close|{occ}|{closed_at:%Y%m%dT%H%M}",
        "event": "close", "book": book_id, "ts": closed_at.isoformat(), "occ": occ,
        "opened_at": opened_at.isoformat(), "entry": entry, "exit": exit,
        "quantity": 1, "fees": round(fees, 6), "exit_fees": exit_fee, "spread": 0.05,
        "friction": 0.0, "net": round(net, 2), "held_hours": 0.083,
        "reason": "target", "dte": 30, "delta": 0.4, "carried_by": "chart",
        "confidence": 0.6, "unusual": False, "theo": None,
        "act_threshold": act_threshold, "gates": "live", "trigger": "signal",
        "scheduled_at": "",
        **({"capability_level": level} if level is not None else {}),
    }
    lab.journal.append(close)
    return net


def _standing(lab: StrategyLab, book_id: str):
    lab.replay()
    return next(s for s in lab.leaderboard() if s.spec.book_id == book_id)


# --------------------------------------------------------------------------- S8
def test_a_lab_book_net_and_trades_disagreed_with_its_equity():
    """TRADES, NET and EQUITY described two sets of trades, and nothing said so.

    Two judged trades (L4) and one taken at L2. The portfolio holds all three. The row's
    ``trades`` and ``net`` hold two. The standing must say what it left out, and the three
    figures must reconcile to the cent.
    """
    lab = _lab(_spec())
    kept_1 = _round_trip(lab, "T_a", 0, entry=2.00, exit=2.60, level="L4")
    kept_2 = _round_trip(lab, "T_a", 1, entry=3.00, exit=2.80, level="L3")
    left_out = _round_trip(lab, "T_a", 2, entry=1.00, exit=2.75, level="L2")

    s = _standing(lab, "T_a")

    # The premise: without the new fields the three figures disagree by the left-out trade.
    assert s.metrics.n_trades == 2, "the judged set must hold the two healthy trades"
    assert s.open_positions == 0
    assert abs((s.equity - CAPITAL) - s.metrics.total_pnl) > 100.0, (
        "the fixture cannot show the defect: equity and net already agree")

    # The fix: the standing names what the row left out ...
    assert s.unjudged_trades == 1
    assert s.unjudged_net == pytest.approx(left_out, abs=0.005)
    # ... and the three figures reconcile.
    assert s.metrics.total_pnl == pytest.approx(kept_1 + kept_2, abs=0.005)
    assert s.equity - CAPITAL - s.metrics.total_pnl == pytest.approx(s.unjudged_net, abs=0.005), (
        "equity less capital less net must equal the net of the trades outside the judged set")


def test_a_book_with_nothing_outside_the_judged_set_says_so_with_zeros():
    """No trade left out: the fields are 0 and 0.0, never None, and equity matches net."""
    lab = _lab(_spec())
    _round_trip(lab, "T_a", 0, entry=2.00, exit=2.60, level="L4")

    s = _standing(lab, "T_a")

    assert (s.unjudged_trades, s.unjudged_net) == (0, 0.0)
    assert s.equity - CAPITAL == pytest.approx(s.metrics.total_pnl, abs=0.005)


def test_an_unknown_level_trade_was_not_counted_outside_the_judged_set():
    """A trade whose level was never recorded is not judged, so it is left out and named.

    "Unknown is not the favourable value": ``usable_for_learning`` is False for ``""``. The
    row for it must not vanish from the reconciliation either.
    """
    lab = _lab(_spec())
    _round_trip(lab, "T_a", 0, entry=2.00, exit=2.60, level="L4")
    old_row_net = _round_trip(lab, "T_a", 1, entry=2.00, exit=2.30, level=None)
    blank_net = _round_trip(lab, "T_a", 2, entry=2.00, exit=1.50, level="")

    s = _standing(lab, "T_a")

    assert s.metrics.n_trades == 1
    assert s.unjudged_trades == 2
    assert s.unjudged_net == pytest.approx(old_row_net + blank_net, abs=0.005)
    assert s.equity - CAPITAL - s.metrics.total_pnl == pytest.approx(s.unjudged_net, abs=0.005)


def test_an_open_position_is_not_part_of_the_unjudged_net():
    """The new fields are realised money only; an open position's mark is not in them.

    With an open lot, ``equity`` also holds the lot at its mark, so the reconciliation above
    does not hold. The fields must still say only what closed trades left out.
    """
    lab = _lab(_spec())
    left_out = _round_trip(lab, "T_a", 0, entry=1.00, exit=1.50, level="L2")
    occ = "TSLA261218C00390000"
    opened_at = T0 + dt.timedelta(hours=2)
    lab.journal.append({
        "key": f"T_a|open|{occ}|{opened_at:%Y%m%dT%H%M}", "event": "open", "book": "T_a",
        "ts": opened_at.isoformat(), "occ": occ, "entry": 4.00, "quantity": 1,
        "fees": ENTRY_FEE, "friction": 0.0, "spread": 0.05, "dte": 30, "delta": 0.4,
        "confidence": 0.6, "carried_by": "chart", "unusual": False, "theo": None,
        "act_threshold": 0.0, "gates": "live", "trigger": "signal", "scheduled_at": "",
        "capability_level": "L4"})

    lab.replay()
    s = next(x for x in lab.leaderboard(marks={occ: 6.00}) if x.spec.book_id == "T_a")

    assert s.open_positions == 1
    assert s.unjudged_trades == 1
    assert s.unjudged_net == pytest.approx(left_out, abs=0.005)


def test_the_unjudged_fields_survived_the_ranked_branch():
    """A book that reaches the 30-trade floor is ranked through ``dataclasses.replace``.

    The standing is rebuilt there to add the score. The fields must come through it: a
    ranked row that lost them would show the old disagreement on the books that matter most.
    """
    lab = _lab(_spec())
    for i in range(30):
        _round_trip(lab, "T_a", i, entry=1.00, exit=1.12, level="L4")
    left_out = _round_trip(lab, "T_a", 30, entry=1.00, exit=1.50, level="L2")

    s = _standing(lab, "T_a")

    assert s.score is not None, "the fixture did not reach the ranked branch"
    assert s.unjudged_trades == 1
    assert s.unjudged_net == pytest.approx(left_out, abs=0.005)


def test_each_book_reports_only_its_own_unjudged_trades():
    """Two books on one lab: a trade outside the judged set belongs to one book only."""
    lab = _lab(_spec("T_a"), _spec("T_b"))
    left_out = _round_trip(lab, "T_a", 0, entry=1.00, exit=2.00, level="L2")
    _round_trip(lab, "T_b", 1, entry=1.00, exit=2.00, level="L4")

    lab.replay()
    standings = {s.spec.book_id: s for s in lab.leaderboard()}

    assert (standings["T_a"].unjudged_trades, standings["T_b"].unjudged_trades) == (1, 0)
    assert standings["T_a"].unjudged_net == pytest.approx(left_out, abs=0.005)
    assert standings["T_b"].unjudged_net == 0.0


def test_the_text_report_hid_the_trade_outside_the_judged_set():
    """``StrategyLab.report()`` printed ``net`` and ``equity`` on one line with no bridge."""
    lab = _lab(_spec("T_a"), _spec("T_b"))
    _round_trip(lab, "T_a", 0, entry=1.00, exit=2.75, level="L2")
    _round_trip(lab, "T_b", 1, entry=1.00, exit=2.00, level="L4")
    lab.replay()

    text = lab.report()
    line_a = next(ln for ln in text.splitlines() if "T_a" in ln and "equity" in ln)
    line_b = next(ln for ln in text.splitlines() if "T_b" in ln and "equity" in ln)

    assert "1 trade outside the judged set" in line_a, line_a
    assert "net +$173.70" in line_a, line_a
    assert "outside the judged set" not in line_b, line_b


def test_a_negative_unjudged_net_is_written_with_its_sign_before_the_dollar_sign():
    """Money sign rule of the page (S23): ``-$76.08``, never ``$-76.08``."""
    lab = _lab(_spec("T_a"))
    _round_trip(lab, "T_a", 0, entry=2.00, exit=1.25, level="L2")
    lab.replay()

    line = next(ln for ln in lab.report().splitlines() if "T_a" in ln and "equity" in ln)

    assert "net -$76.30" in line, line
    assert "$-" not in line, line


def _report_line(lab: StrategyLab, book_id: str) -> str:
    lab.replay()
    return next(ln for ln in lab.report().splitlines() if book_id in ln and "equity" in ln)


def test_two_trades_outside_the_judged_set_were_written_as_2_trade():
    """REVIEW-1 A4: the bracket's plural. Two left-out trades read "2 trades outside"."""
    lab = _lab(_spec("T_a"))
    _round_trip(lab, "T_a", 0, entry=1.00, exit=2.00, level="L2")
    _round_trip(lab, "T_a", 1, entry=1.00, exit=2.00, level="L2")

    line = _report_line(lab, "T_a")

    assert "[2 trades outside the judged set, net +$197.40]" in line, line
    assert "2 trade outside" not in line, line


def test_a_zero_unjudged_net_was_written_with_a_minus_sign():
    """REVIEW-1 A3: a trade outside the judged set that netted exactly $0 reads "+$0.00".

    A zero is not a loss: "-$0.00" would tell the reader the left-out trade lost money.
    The fixture is a round trip at one price with no fees, so its net is exactly 0.0.
    """
    from tbot.shadow_learning.research.lab import _signed_money

    lab = _lab(_spec("T_a"))
    net = _round_trip(lab, "T_a", 0, entry=2.00, exit=2.00, level="L2",
                      entry_fee=0.0, exit_fee=0.0)
    assert net == 0.0, "the fixture must net exactly zero"

    line = _report_line(lab, "T_a")

    assert "[1 trade outside the judged set, net +$0.00]" in line, line
    assert "-$0.00" not in line, line
    assert _signed_money(0.0) == "+$0.00"
    assert _signed_money(-0.0) == "+$0.00", "a negative zero is still zero"


def test_an_unjudged_net_of_a_thousand_dollars_lost_its_thousands_separator():
    """REVIEW-1 A18: "+$1,098.70", as the page writes money, never "+$1098.70".

    A real unjudged net reached $174.91 on 22 Nov; one big left-out trade crosses $1,000.
    """
    lab = _lab(_spec("T_a"), _spec("T_b"))
    _round_trip(lab, "T_a", 0, entry=1.00, exit=12.00, level="L2")      # +1,098.70
    _round_trip(lab, "T_b", 1, entry=12.00, exit=1.00, level="L2")      # -1,101.30

    lab.replay()
    lines = lab.report().splitlines()
    line_a = next(ln for ln in lines if "T_a" in ln and "equity" in ln)
    line_b = next(ln for ln in lines if "T_b" in ln and "equity" in ln)

    assert "net +$1,098.70]" in line_a, line_a
    assert "net -$1,101.30]" in line_b, line_b
    assert "1098.70" not in line_a and "1101.30" not in line_b


# --------------------------------------------------------------------------- N4
def _exploring_spec(book_id: str = "T_x") -> BookSpec:
    return _spec(book_id, gates="explore")


def test_the_lab_note_counted_a_trade_the_table_did_not():
    """The exploring note's fraction mixed two populations.

    ``cleared_live_bar()`` counts judged trades. The note divided by ``len(self.trades)``,
    which also holds the trade taken at L2. On the live page: "0 of 22" beside TRADES 21.
    The denominator must be the number the TRADES column shows.
    """
    lab = _lab(_exploring_spec())
    bar = max(LIVE.act_threshold, 0.5)
    _round_trip(lab, "T_x", 0, entry=2.00, exit=2.60, level="L4", act_threshold=bar)
    _round_trip(lab, "T_x", 1, entry=2.00, exit=2.20, level="L4", act_threshold=0.10)
    _round_trip(lab, "T_x", 2, entry=2.00, exit=2.40, level="L2", act_threshold=bar)

    s = _standing(lab, "T_x")
    assert s.spec.is_exploring
    assert s.metrics.n_trades == 2 and s.unjudged_trades == 1, "the fixture has no unjudged trade"
    note = next(f for f in s.readiness.failures if "this book explores" in f)
    found = re.search(r"(\d+) of (\d+) of its judged trades also cleared the live bar", note)

    assert found, f"the note lost its fraction or its wording: {note!r}"
    cleared, of = int(found.group(1)), int(found.group(2))
    assert of == s.metrics.n_trades, (
        f"the note divides by {of}; the TRADES column shows {s.metrics.n_trades}")
    assert cleared == s.cleared_live_bar == 1


def test_the_note_fraction_is_unchanged_when_every_trade_is_judged():
    """No trade outside the judged set: the fraction is what it always was (60 of 60 judged)."""
    lab = _lab(_exploring_spec())
    for i in range(60):
        _round_trip(lab, "T_x", i, entry=2.00, exit=2.30, level="L4", act_threshold=0.30)
    s = _standing(lab, "T_x")

    note = next(f for f in s.readiness.failures if "this book explores" in f)

    assert "0 of 60 of its judged trades also cleared the live bar" in note, note


def test_the_excluded_note_did_not_say_how_many_trades_were_judged():
    """"1 of this book's 22 round trips are excluded" left the reader to subtract.

    The note must say how many remain, so that 22 less 1 can be matched to the TRADES column.
    """
    lab = _lab(_spec())
    for i in range(3):
        _round_trip(lab, "T_a", i, entry=2.00, exit=2.30, level="L4")
    _round_trip(lab, "T_a", 3, entry=2.00, exit=2.30, level="L2")
    s = _standing(lab, "T_a")

    note = next(n for n in s.readiness.notes if "excluded from the verdict" in n)

    assert "1 of this book's 4 round trips are excluded from the verdict" in note, note
    assert "The 3 that remain are the ones the leaderboard counts and grades" in note, note
    assert s.metrics.n_trades == 3


def test_the_new_fields_default_to_nothing_left_out_and_the_standing_stays_frozen():
    """A caller that builds a ``BookStanding`` without the new fields gets 0 and 0.0.

    The two fields are additive: every older call site (and every test that builds a
    standing by hand) keeps working, and says "nothing left out", which is what it
    used to claim.
    """
    from tbot.shadow_learning.research.lab import BookStanding

    defaults = {f.name: f.default for f in dataclasses.fields(BookStanding)}
    assert defaults["unjudged_trades"] == 0
    assert defaults["unjudged_net"] == 0.0

    lab = _lab(_spec())
    lab.replay()
    s = lab.leaderboard()[0]
    with pytest.raises(dataclasses.FrozenInstanceError):
        s.unjudged_trades = 5      # type: ignore[misc]
