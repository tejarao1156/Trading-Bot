"""The replay's direction is decided by the price it sells at.

`replay_drive_history` computes ``move = (close - open) / open``, takes the sign
of that as the direction, enters at ``open`` and exits at ``close``. The same
number chooses the side and settles the trade, so it buys a call at the open on
exactly the days that closed up.

Measured on real one-minute bars bought for this purpose (Databento
XNAS.ITCH, TSLA, 2018-09 to 2024-09, 1,518 sessions): direction-from-the-close
wins 98.7%, against ~50% for the forward return from an entry the live rule
could have made. A verdict of "ADMITTED, 56.7%, lower bound 54.6%" was reported
off this replay on 2026-09-17 and is withdrawn.

The replay is not deleted, because it still measures what it was built for --
the shape of the modelled option payoff. These tests fail the build if anyone
reads a *direction* result out of it again.
"""
from __future__ import annotations

import datetime as dt
import pathlib

import tbot.learning.backfill as bf
from tbot.learning.backfill import DailyBar, replay_drive_history


def _bars(moves: list[float], *, open_px: float = 100.0) -> list[DailyBar]:
    day = dt.date(2024, 1, 2)
    out = []
    for i, m in enumerate(moves):
        out.append(DailyBar(date=day + dt.timedelta(days=i), open=open_px,
                            close=open_px * (1.0 + m)))
    return out


def test_the_replay_always_picks_the_side_the_day_closed_on():
    """Which is the whole defect, stated as an executable fact.

    Not a bug to be fixed in place -- the replay has no intraday price to decide
    on, so there is nothing it could decide differently. It is a limit on what
    the output means, and it has to stay visible.
    """
    up = replay_drive_history(_bars([+0.02] * 5), threshold=0.0030)
    assert [t.direction for t in up if t.fires] == ["up"] * 5
    down = replay_drive_history(_bars([-0.02] * 5), threshold=0.0030)
    assert [t.direction for t in down if t.fires] == ["down"] * 5

    # And the same number settles the trade: a day that closed up is a call
    # that was bought at that day's open. Direction and outcome are one fact.
    assert all(t.move > 0 for t in up if t.fires)
    assert all(t.move < 0 for t in down if t.fires)


def test_the_module_says_the_direction_is_read_off_the_outcome():
    """The docstring is the only place a reader learns this. Guard it.

    It previously described the difference as one of *how often* the rule fires,
    which framed a validity problem as a frequency one -- and a win rate was
    reported off it as though it were evidence about direction.
    """
    doc = bf.__doc__ or ""
    assert "READ OFF THE OUTCOME" in doc, (
        "the docstring no longer warns that the signal knows its own outcome")
    assert "withdrawn" in doc, (
        "the docstring no longer records that the 56.7% verdict was withdrawn")


def test_no_caller_treats_a_replay_win_rate_as_a_direction_claim():
    """`claim_from_real_ledger` exists for the real ledger; this one does not.

    Named after the thing that must not come back: a `Claim` built from
    `replay_drive_history`'s output and handed to `admits`, which is exactly how
    the withdrawn verdict was produced.
    """
    root = pathlib.Path(bf.__file__).resolve().parents[1]
    offenders = []
    for path in [*root.rglob("*.py")]:
        if path.name == "backfill.py":
            continue
        text = path.read_text()
        if "replay_drive_history" in text and "admits(" in text:
            offenders.append(path.name)
    assert offenders == [], (
        f"{offenders} build an evidence Claim from the replay, whose direction "
        f"is decided by the price it exits at")


# ---------------------------------------------------------------------------
# Same defect class, different module: a true sentence whose consequence is
# hidden by the sentence beside it.
# ---------------------------------------------------------------------------
def test_the_shadow_loop_does_not_claim_to_record_every_cycle():
    """It records only cycles where a strategy proposed something.

    `result.priced_candidates` is appended inside `Engine.tick`'s loop over
    proposed intents, so a cycle with no proposal records nothing -- which is
    the cycle whose data would be worth the most. Measured 2026-09-17: fifteen
    consecutive live cycles proposed nothing and `shadow_prediction` held 0 rows
    for the day, while the module's docstring said "Every cycle -- trading or
    not". An empty table must not read as "nothing was happening".
    """
    import tbot.learning.shadow as sh

    doc = sh.__doc__ or ""
    assert "Every cycle -- trading or not -- this records" not in doc, (
        "the docstring claims a coverage the module does not have")
    assert "records nothing on a cycle where no strategy proposed" in doc, (
        "the docstring no longer states when it records nothing")


def test_the_break_even_field_warns_that_it_is_payoff_shaped():
    """A constant break-even turns the gate into a rubber stamp for asymmetry.

    Measured 2026-09-17 over 998 sessions: `target 1% / stop 3%` hits 65.2% and
    `admits` ADMITTED it at a 60.1% lower bound when handed break_even=0.529 --
    a rule whose drift-adjusted expectancy is -0.024% per trade. 52.9% is the
    break-even of the symmetric +50%/-50% option pair it was measured on, and an
    exit rule changes the payoff shape it describes.

    Guarded as documentation rather than as code because the gate cannot infer a
    payoff shape from a win count; only the caller knows it. The docstring is
    the only place that warning can live, so it must not quietly disappear.
    """
    from tbot.learning.evidence import Claim

    doc = Claim.__dataclass_fields__["break_even"].__doc__ or ""
    if not doc:
        import pathlib

        import tbot.learning.evidence as ev
        doc = pathlib.Path(ev.__file__).read_text()
    assert "PAYOFF SHAPE" in doc, (
        "the break-even field no longer warns that a constant admits losing "
        "asymmetric rules")
    assert "lottery-ticket-selling" in doc
