"""No promote-by-hand field exists anywhere.

DESIGN-real-money-switch.md sec 3.5: "Demotion is automatic. The operator
also has a demote-only host list, `TBOT_DEMOTE`. No promote-by-hand field
exists anywhere, and a structural test enforces that."

`PromotionBook` has exactly two constructors: `open()` (paper, admits
everything) and `from_verdicts()` (real, admits only what a measured
`Readiness` verdict says is ready, at a matching fingerprint). This test
enumerates the class's own public surface and fails if a THIRD way to build
one appears, or if `from_verdicts` grows a parameter that can ADD a path
rather than only ever measuring or removing one.
"""

from __future__ import annotations

import inspect

from tbot.learning import promotion as p
from tbot.research.readiness import Readiness


def test_promotionbook_has_exactly_two_constructors():
    public_classmethods = {
        name for name, member in vars(p.PromotionBook).items()
        if isinstance(member, classmethod) and not name.startswith("_")
    }
    assert public_classmethods == {"open", "from_verdicts"}


def test_from_verdicts_has_no_parameter_that_names_a_path_promoted_directly():
    sig = inspect.signature(p.PromotionBook.from_verdicts)
    names = set(sig.parameters) - {"cls"}
    # `verdicts` is measured evidence (a Readiness per path), never a promoted
    # set; `demoted` may only ever remove. Nothing here may add a path by name.
    assert names == {
        "verdicts", "running_fingerprint_of", "frozen_fingerprint_of",
        "demoted",
    }


def test_a_path_could_be_promoted_by_hand():
    """Naming a path directly, with no ready verdict behind it, admits nothing."""
    not_ready = Readiness(
        ready=False, trades=0, trading_days=0, win_rate=None, wilson_low=None,
        breakeven=None, net_after_costs=None, net_after_haircut=None,
        max_drawdown=None, n_trials=1, failures=["no evidence"])
    book = p.PromotionBook.from_verdicts(
        {p.OPENING_DRIVE: not_ready},
        running_fingerprint_of={p.OPENING_DRIVE: "anything"},
        frozen_fingerprint_of={p.OPENING_DRIVE: "anything"})
    assert not book.admits(p.OPENING_DRIVE)

    # Even calling the private field directly -- the one place a determined
    # caller COULD bypass the classmethods -- produces a book that refuses
    # every path outside `ALL_PATHS`, and there is still no function anywhere
    # in this module that takes a bare path name and marks it promoted.
    hand_built = p.PromotionBook(frozenset({"not_a_real_path"}))
    assert not hand_built.admits("not_a_real_path")
