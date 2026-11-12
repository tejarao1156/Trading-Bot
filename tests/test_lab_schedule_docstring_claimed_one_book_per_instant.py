"""The independence argument in `lab_schedule` stated a rule the code does not enforce.

The module docstring said "no two scheduled books may share an entry minute
*and* a side". The rule that actually binds is `lab.MAX_SCHEDULED_PER_INSTANT`,
which is 3, and the shipped roster uses it: three call books at 09:46, three at
11:00, three at 12:30. A reader taking the docstring at its word would count
those as independent instants and over-count independent observations by up to
three times.

Nothing trades differently -- readiness is computed per book and never pooled --
so this is a documentation defect. It is guarded because the docstring is the
place a reviewer goes to learn what the schedule promises about independence,
and it had drifted from the constant that decides it.
"""
from collections import Counter

import tbot.shadow_learning.research.lab_schedule as lab_schedule
from tbot.shadow_learning.research.lab import MAX_SCHEDULED_PER_INSTANT, SCHEDULED_BOOKS


def test_lab_schedule_docstring_claimed_one_book_per_instant_and_side():
    doc = " ".join((lab_schedule.__doc__ or "").split())

    # The roster really does put more than one book on one (minute, side).
    busiest = max(Counter((s.schedule.minutes_after_open, s.schedule.side)
                          for s in SCHEDULED_BOOKS).values())
    assert 1 < busiest <= MAX_SCHEDULED_PER_INSTANT

    # So the docstring must not claim one book per instant and side...
    assert "no two scheduled books may share an entry minute" not in doc, (
        "lab_schedule's docstring claims one book per instant and side, but "
        f"the roster puts {busiest} books on one instant")
    # ...and must name the constant that does bind.
    assert "MAX_SCHEDULED_PER_INSTANT" in doc
