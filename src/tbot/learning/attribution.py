"""Why a trade won or lost, decomposed rather than asserted.

A win rate says how often, never why, and "how often" is the less useful half.
Two trades that both lost $40 can have nothing in common: one was wrong about
direction, the other was right and was eaten by decay while it waited. The first
says stop taking that setup; the second says take it and hold it for less time.
A learning loop that records only the outcome cannot tell them apart, so it
cannot produce either lesson.

So each closed position is split into the four things that actually moved the
money:

**Delta** -- the underlying moved and the option moved with it. This is the only
term that reflects whether the view was right.

**Theta** -- time passed. Measured on the live chain, this is the dominant cost
and it is not close: over contracts with volume, 7-45 days out, |delta| between
0.15 and 0.60 and inside the budget, median decay is **8.61% of premium per day**
against a **2.8%** round-trip spread. **A single day of decay costs three times
the entire bid-ask.** Any lesson that blames friction without first checking the
clock is blaming the smaller number.

**Vega** -- implied volatility moved. A position can be right about direction and
still lose because the move arrived with volatility collapsing, which is the
classic post-event experience and looks identical to being wrong if nobody
decomposes it.

**Friction** -- the spread crossed on the way in and out, plus fees. Real, and
routinely mistaken for the whole story.

The decomposition is a first-order one and does not close exactly; the remainder
is reported as ``unexplained`` rather than being silently spread across the four
terms to make them sum. A residual that grows is information -- it means the move
was large enough that second-order effects matter, and the greeks used were the
ones at entry.

Every term is optional. When the greeks needed to attribute a leg were never
recorded, that term is ``None`` and the verdict says which piece is missing.
Guessing it would produce a confident explanation of a trade nobody measured,
which is worse than admitting the trade is unexplained.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

__all__ = ["Attribution", "attribute"]


@dataclass(frozen=True, slots=True)
class Attribution:
    """One trade's profit and loss, split by cause. Dollars, per position."""

    net: float
    delta_pnl: float | None
    theta_pnl: float | None
    vega_pnl: float | None
    friction: float | None
    unexplained: float | None
    primary_cause: str
    lesson: str

    @property
    def direction_was_right(self) -> bool | None:
        """Whether the underlying went the way the trade needed.

        Deliberately separate from whether the trade made money. The gap between
        these two is the whole subject of this module.
        """
        return None if self.delta_pnl is None else self.delta_pnl > 0


def attribute(
    *,
    net: float,
    entry_price: float,
    exit_price: float,
    quantity: int,
    spot_in: float,
    spot_out: float | None,
    delta_at_entry: float | None,
    theta_at_entry: float | None,
    iv_in: float | None,
    iv_out: float | None,
    vega_at_entry: float | None,
    holding_days: float,
    friction: float | None,
) -> Attribution:
    """Split a closed position's profit and loss into its causes.

    First order, using the greeks recorded at entry. Those are the greeks the
    decision was actually made on, so an attribution built from them explains the
    decision rather than explaining the market after the fact.

    ``spot_out`` is ``None`` when the underlying was never observed within
    tolerance of the moment the position ended, and then the delta leg is
    unmeasured rather than zero. The caller used to substitute the entry spot,
    which made ``spot_out - spot_in`` exactly 0 and sent the verdict down one of
    two false branches: "profitable while the underlying went the wrong way" on
    a winner, and "wrong on direction: $0 lost on the move itself" on a loser.
    Both are confident sentences about a move nobody measured, and the module
    docstring's own rule is that guessing a term "would produce a confident
    explanation of a trade nobody measured, which is worse than admitting the
    trade is unexplained".
    """
    mult = 100.0 * max(1, abs(quantity))

    # EVERY TERM IS BOUNDED BY WHAT THE POSITION CAN ACTUALLY LOSE.
    #
    # These are first-order expansions and nothing in them knows what the
    # contract cost. A $100 long call held two days against a $1.00/day theta
    # computes -$200 of decay, which a long option cannot lose -- its floor is
    # zero. Reproduced on this module before the bound existed:
    #
    #     theta_pnl     -$200.00      (the stake is $100.00)
    #     unexplained   +$102.00      a phantom gain, balancing the impossible
    #     primary_cause  direction
    #     lesson        "wrong on direction: $0 lost on the move itself"
    #
    # The wrong figure is not the damage. The underlying had not moved at all,
    # and the verdict blamed direction -- because the residual that should have
    # exposed the bad term was absorbed as evidence instead. The learning loop
    # eats these, so a mis-attributed lesson moves the wrong weight in the
    # calibrator. This module's own rule already says a confident explanation
    # of a trade nobody measured is worse than admitting it is unexplained.
    #
    # Clipping is REPORTED, never silent: a term that had to be overruled is a
    # term the model got wrong, and the reader is told which and by how much.
    # Silently clipping would only swap one confident wrong number for another.
    floor = (None if entry_price is None or not math.isfinite(entry_price)
             else -abs(entry_price) * mult)
    clipped: list[tuple[str, float]] = []

    def bounded(name: str, x: float | None) -> float | None:
        if x is None or floor is None or x >= floor:
            return x
        clipped.append((name, x))
        return floor

    d_pnl = bounded("move", None if delta_at_entry is None or spot_out is None
                    else delta_at_entry * (spot_out - spot_in) * mult)
    t_pnl = bounded("decay", None if theta_at_entry is None
                    else -abs(theta_at_entry) * holding_days * mult)
    v_pnl = bounded("volatility",
                    None if (vega_at_entry is None or iv_in is None
                             or iv_out is None)
                    else vega_at_entry * (iv_out - iv_in) * 100.0 * mult)

    known = [x for x in (d_pnl, t_pnl, v_pnl) if x is not None]
    fric = friction
    explained = sum(known) - (fric or 0.0)
    unexplained = None if not known else net - explained

    # Which half is missing, so the verdict names it. "No delta was recorded"
    # and "the underlying was never observed at the exit" are different repairs.
    missing = ("no delta was recorded at entry" if delta_at_entry is None
               else "the underlying was never observed at the moment this "
                    "position ended")
    cause, lesson = _read(net=net, d=d_pnl, t=t_pnl, v=v_pnl, f=fric,
                          holding_days=holding_days, entry_price=entry_price,
                          quantity=quantity, unexplained=unexplained,
                          missing=missing)
    if clipped:
        # Named, with the figure the bound refused, so a reader can tell a term
        # the market produced from one the arithmetic did. `cause` is left
        # alone deliberately: the bound corrects the magnitude, and which term
        # dominates is still the model's answer to give.
        overruled = ", ".join(
            f"the {name} term at ${raw:,.0f}" for name, raw in clipped)
        lesson = (f"{lesson} First order put {overruled} on a "
                  f"${abs(entry_price) * mult:,.0f} position -- more than the "
                  f"contract can lose -- so it is reported at that bound.")
    return Attribution(net=net, delta_pnl=d_pnl, theta_pnl=t_pnl, vega_pnl=v_pnl,
                       friction=fric, unexplained=unexplained,
                       primary_cause=cause, lesson=lesson)


def _read(*, net, d, t, v, f, holding_days, entry_price, quantity,
          unexplained=None, missing="no delta was recorded at entry"
          ) -> tuple[str, str]:
    """Name the dominant cause and write the lesson it implies.

    Written by code rather than by a language model. The record itself has to be
    measurement; a model may add colour on top of it, never underneath it.
    """
    if d is None:
        return "unmeasured", (
            f"{missing}, so this trade cannot be explained. "
            f"It is excluded from any lesson rather than guessed at."
        )

    costs = {"theta": -(t or 0.0), "friction": (f or 0.0)}
    biggest_cost = max(costs, key=lambda k: costs[k])
    cost_total = sum(costs.values())
    stake = abs(entry_price) * 100.0 * max(1, abs(quantity))

    # A spread nobody measured is not a spread of zero, and every sentence below
    # states a cost total. `lessons.json.bak` on the live machine carries
    # `"friction": null` on all three decisions of 2026-09-08, so every one of
    # those totals omitted the largest cost in the system. The ledger prices one
    # of those round trips exactly -- entry spread $0.15 and exit spread $0.10 on
    # TSLA260916C00380000, $7.50 + $5.00 against a $115 move -- so the omission
    # is 11% of the trade, not a rounding difference. The number that is known is
    # still reported; what it is not allowed to do is pass itself off as the
    # whole cost.
    unpriced = (" The spread crossed was not measured, so the cost above is a "
                "floor and the net is a ceiling." if f is None else "")
    # Volatility nobody measured is not volatility of zero either. Until
    # learning-core#13 was closed, the loop passed `iv_out=g.get("iv_now")`
    # and nothing ever wrote `iv_now`, so on every live trade `v` was None.
    # The winning-on-a-wrong-move verdict printed that as `(v or 0)` --
    # "offset by $0 of volatility" -- and the live lessons.json carried the
    # sentence three times: a measured-sounding claim that volatility
    # contributed nothing, about a leg never observed. On a loss the same gap
    # is quieter and worse: the "volatility collapsed" verdict cannot fire
    # without `v`, so a loss to falling implied volatility is filed as a wrong
    # call or as decay with no word that the one term that separates them was
    # missing. `LearningLoop` now reads `iv_out` from a real per-contract IV
    # trail (`_iv_at`), so `v` is populated whenever that trail has a reading
    # within tolerance of the moment the position ended -- and this module's
    # own guard below still applies when it does not, which is why the guard
    # was written to key on the VALUE rather than trust a caller's promise.
    # The verdict itself is unchanged -- it rests on what was measured -- and
    # the reader is told what was not.
    unvolled = (" Implied volatility was not measured at both ends, so a "
                "volatility collapse cannot be ruled out." if v is None else "")

    if net > 0 and d > 0:
        share = cost_total / (d if d else 1.0)
        # The residual is stated rather than buried. `net` is the realised
        # profit and loss; `d` is one component of it, and vega plus everything
        # the recorded greeks do not explain sits between them. Written as a
        # bare "earned X, costs took Y, leaving Z" the sentence reads as a
        # subtraction, and on the live loop of 2026-09-08 that subtraction was
        # visibly false: "$181 earned, $1 of costs, leaving $196". A lesson
        # whose own arithmetic a reader can check and find wrong is worse than
        # no lesson, because it is specific and plausible.
        rest = net - (d - cost_total)
        word = "added" if rest > 0 else "took back"
        tail = (f" Volatility and what the entry greeks do not explain "
                f"{word} a residual ${abs(rest):,.0f}."
                if abs(rest) >= 1.0 else "")
        return "direction", (
            f"right on direction: the move earned ${d:,.0f} and costs took "
            f"${cost_total:,.0f} of it ({share:.0%}); the trade netted "
            f"${net:,.0f}.{tail}{unpriced}"
        )
    if net > 0 and d <= 0:
        offset = ("volatility was not measured, so what offset it "
                  "is unknown" if v is None
                  else f"offset by ${v:,.0f} of volatility")
        return "volatility" if (v or 0) > 0 else "other", (
            f"profitable while the underlying went the wrong way: ${d:,.0f} lost "
            f"on direction, {offset}. Do not read this as the view being right."
        )
    if d > 0:
        # The case the whole module exists for.
        return f"cost:{biggest_cost}", (
            f"the view was RIGHT -- the move earned ${d:,.0f} -- and the trade "
            f"still lost ${abs(net):,.0f}, because {biggest_cost} took "
            f"${costs[biggest_cost]:,.0f} over {holding_days:.2f} days. "
            f"The setup is not the problem; the holding cost is.{unpriced}"
            f"{unvolled}"
        )
    if (v or 0) < 0 and abs(v or 0) > abs(d):
        return "volatility", (
            f"volatility collapsed: ${abs(v):,.0f} lost to falling implied "
            f"volatility against ${abs(d):,.0f} on direction. Being right after "
            f"an event is not enough when the premium deflates with it."
        )
    if abs(d) < abs(t or 0.0):
        # Decay, not direction. This branch existed only as a fall-through to
        # "direction", so a position the underlying never moved against -- the
        # clock simply ate it -- was filed as a directional error and taught
        # the calibrator to distrust a view that was never tested.
        #
        # Reproduced: spot unchanged, delta term $0, decay the whole position.
        # The old verdict read "wrong on direction: $0 lost on the move
        # itself", which is a sentence about a move that did not happen. Those
        # two mistakes want opposite repairs -- a wrong view means change the
        # setup, and a right view eaten by the clock means shorten the hold or
        # buy more time -- so conflating them is the most expensive thing this
        # module can do.
        return "decay", (
            f"the clock, not the view: ${abs(t or 0.0):,.0f} of decay against "
            f"${abs(d):,.0f} on the move, over {holding_days:.2f} days on a "
            f"${stake:,.0f} position. Shorten the hold or buy more time; the "
            f"direction was never the thing that lost.{unpriced}{unvolled}"
        )
    return "direction", (
        f"wrong on direction: ${abs(d):,.0f} lost on the move itself, on a "
        f"${stake:,.0f} position. Costs of ${cost_total:,.0f} were the smaller "
        f"part. This setup is what needs re-examining, not the holding "
        f"time.{unpriced}{unvolled}"
    )
