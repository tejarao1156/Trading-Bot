"""The consecutive-losing-days halt: the slow bleed the drawdown halt misses.

The operator asked for this in dollars -- "if you lose $250 two consecutive
days, wait for my approval to start again" -- and the dollars do not work. The
float is $500 and :mod:`tbot.risk.drawdown` already halts at
``float_equity <= $250``, so the *first* $250 day arms that halt and a second
one can never happen. Implemented literally this control would be unreachable
code wearing the name of a safety rule, which is worse than not having it: it
would appear in the configuration, on the dashboard and in this docstring, and
it would never once fire.

So it is built as the operator's *intent* rather than their arithmetic: **two
consecutive trading days the bot actually traded, each losing at least
``consecutive_loss_day_fraction`` of the float, arm the same kind of approval
halt the drawdown uses.** At the current $500 float that is $50 a day.

It is a **pattern** trigger, not an amount trigger, and that is the whole
reason it exists. Lose $100 on Monday and $100 on Tuesday and the float is down
40% with the cumulative halt untouched -- it wants 50% -- while the daily kill
switch reset overnight and said nothing either. Two days is not a sample, it is
a shape, and the shape is the evidence.

What a losing day costs at this float, measured
-----------------------------------------------
That last sentence was written without anyone comparing the threshold to the
loss **one trade** is sized to take, and at a $500 float the two overlap.
``consecutive_loss_day_fraction`` was justified against friction alone --
config.py says "it is well above ordinary friction -- a full day of round trips
runs $15-46, under 10% of $500" and ``config_table.BOUNDS`` floors the key at
0.02 for the same reason -- and nothing compared it to the stop. It should
have: ``max_position_fraction`` 0.50 against a $250 ``max_cost_per_contract``
puts $250 in one contract, ``ExitRules.stop_fraction`` is 0.50, so a stopped
trade at the desk's cap loses $125 = **25.0%** of the float, and on the Opening
Drive's half-size budget $62.50 = **12.5%**. Both are above the 10% that makes
a day qualify. The live ledger agrees: the one round trip on it,
TSLA260916C00385000 bought at 1.22 on 2026-09-14 and stopped at 0.57, realised
-$65.00 plus $0.08 of fees -- $65.08, **13.0%** of the float.

So at this size "two consecutive days each losing a tenth of the float" is, in
practice, "two stopped trades in a row", and an operator should read it that
way. That is recorded here rather than repaired, because **every repair is
worse**:

* Above 12.5% the Opening Drive -- the only path that has ever traded live --
  can no longer produce a qualifying day at all, whatever it loses.
* Above 25% two qualifying days are more than half the float, and
  ``drawdown_halt_fraction`` has already latched at 50%. The suggested 0.30
  makes two days 60%, which cannot be reached without the cumulative halt
  firing first. That is exactly the "unreachable code wearing the name of a
  safety rule" this module was built to avoid, and it would be invisible: the
  key would still be in config, still on the dashboard, still in this
  docstring, and it would never once fire.

The threshold is therefore pinned from below rather than raised, by
``test_the_losing_day_threshold_is_never_raised_above_one_ordinary_stop``,
which fails the build if the stop, the sizing or the fraction moves the pair
apart. The cost of leaving it is opportunity: a coin-flip pair of sessions
arms an approval halt at roughly 1 in 4, and clearing it is a documented
one-line operator act. The cost of the alternative is a control that never
fires, and that is the one this desk cannot pay.

Every figure is a **ratio in configuration**, never the example's dollars.
``consecutive_loss_day_fraction`` and ``consecutive_loss_days`` are the whole
specification. Hard-coding $50 would break the moment the float moved, silently
and in the loosening direction.

Why it fires on n=2, and why that is not a violation of the sample floor
-----------------------------------------------------------------------
"Nothing adapts below its sample floor. Thirty observations minimum." That rule
governs *statistics* -- a win rate, a calibration, a learned weight, anything
the system adapts its behaviour from as though it had measured something. This
is not a statistic and it adapts nothing. It is a risk control, and a risk
control's job is to act on the first evidence that the thing it guards against
may be happening, precisely because waiting for significance costs the money it
exists to protect. Thirty consecutive 10% losing days is a float that no longer
exists.

So: **n=2 is the design, not an oversight.** Do not "fix" this by raising it to
a sample floor. If it ever needs to be less twitchy, that is what
``consecutive_loss_days`` is for, and it is bounded below at 2 in
:data:`tbot.storage.config_table.BOUNDS` so a row cannot turn it into a daily
halt that never resets.

What counts as a day
--------------------
See :func:`losing_streak`. In short: an Eastern date on which the book actually
closed money out. A weekend does not break a streak, an untraded day does not
break a streak, and a day that only opened a position does not break one
either. Each is the *absence* of evidence, and absence is not a win.

Off on paper (PAPER-LOSS-HALTS-OFF, 18 Nov 2026)
------------------------------------------------
On a PAPER profile whose ``paper_loss_halts_enabled`` is False (the shipped default),
``Engine._consecutive_loss_gate`` takes :func:`losing_streak` as a reading, logs it, and does not
arm or write this latch (not even ``land_pending``); a latch file already armed is ignored and
obeyed again when the switch is True. A prod profile, or any real-money venue's credentials, is
pinned True. This module changed only this note and no behaviour.
"""

from __future__ import annotations

import datetime as dt
import logging
import os
from dataclasses import dataclass
from typing import Any

from tbot.risk.drawdown import DrawdownHalt

log = logging.getLogger(__name__)

__all__ = [
    "CLEAR_COMMAND",
    "FILENAME",
    "ConsecutiveLossHalt",
    "LossDay",
    "LossStreak",
    "losing_streak",
    "main",
]

CLEAR_COMMAND = "python -m tbot.risk.losing_streak --clear"
"""The operator's act, named in the halt message, the log and the CLI.

Its own command and its own latch file, deliberately: see
:class:`ConsecutiveLossHalt`. ``tbot --clear-halt`` runs both and prints both.
"""

FILENAME = "losing_streak_halt.json"
"""Beside ``drawdown_halt.json`` in the data directory, and *not* the same file.

Two conditions, two latches. The reasoning is in :class:`ConsecutiveLossHalt`.
"""

_MAX_LISTED = 4
"""How many days the message spells out before it starts counting instead.

An unbounded list would grow with the run, and the run is exactly what grows
when this control is doing its job. Four is enough to show a pattern; the halt
file and the log line carry every day either way, and :meth:`LossStreak.describe`
says how many were elided rather than quietly dropping them.

This is the second half of a fix. The first is that :meth:`ConsecutiveLossHalt.arm`
puts the **clear command in the opening clause**, before any of the evidence:
``app._record_refusals`` truncates a rejection detail at 400 characters, and the
first draft of this message put the remedy last, where an eight-day run pushed
it off the end -- so the rejection table held a halt with no way out of it. A
warning that names a problem and not its remedy gets read once, and this
repository has already paid for that with a settings row logged as refused on
every cycle until nobody read the log.
"""


# ------------------------------------------------------------- the reading
@dataclass(frozen=True, slots=True)
class LossDay:
    """One Eastern trading day the book closed money out on, and how it went."""

    day: dt.date
    realised: float
    """Profit and loss closed out that day. Negative is a loss."""
    friction: float
    """Bid-ask paid that day, from ``Portfolio.friction_by_day``.

    Reported, never subtracted. See :attr:`lost`.
    """
    float_amount: float
    """The mandate the loss is measured against. See :func:`losing_streak`."""
    fees: float = 0.0
    """Commission paid that day, from ``Portfolio.fees_by_day``."""

    @property
    def lost(self) -> float:
        """Dollars the account got smaller by. Negative when the day was up.

        **Costs count, but each one only once**, exactly as
        ``Portfolio.day_loss_fraction`` counts them and for the reason stated
        there. This subtracted ``friction`` -- a whole round trip of bid-ask --
        from ``realised``, which is built out of fill prices that had already
        crossed that spread. The same dollars were charged twice, so this halt
        fired at roughly half the loss it claimed.

        ``friction`` is still carried on the day and still rendered, because
        "how much bid-ask did the day burn" is a real question and R7's budget
        asks it. It is simply not the same question as "how much did the
        account lose", and answering one with the other was the bug.
        """
        return -(self.realised - self.fees)

    @property
    def fraction(self) -> float:
        """:attr:`lost` as a share of the float. Zero on a day that was up."""
        if self.float_amount <= 0:
            return 0.0
        return max(0.0, self.lost / self.float_amount)

    def describe(self) -> str:
        return f"{self.day.isoformat()} lost ${self.lost:,.2f} ({self.fraction:.1%})"

    def as_json(self) -> dict[str, Any]:
        return {
            "day": self.day.isoformat(),
            "realised": round(self.realised, 2),
            "friction": round(self.friction, 2),
            "fees": round(self.fees, 2),
            "lost": round(self.lost, 2),
            "fraction": round(self.fraction, 4),
        }


@dataclass(frozen=True, slots=True)
class LossStreak:
    """The run of qualifying losing days ending at the most recent traded day.

    Pure and computed fresh every cycle off the book, like
    :class:`tbot.risk.drawdown.FloatState` and for the same reason: account
    state is recomputed for every candidate, never once per tick.
    """

    days: tuple[LossDay, ...]
    """Oldest first, so the message reads as the story it is. Empty when the
    most recent traded day did not itself lose enough to qualify."""
    required: int
    """``consecutive_loss_days``. Zero or less disables the halt."""
    fraction: float
    """``consecutive_loss_day_fraction``. Zero or less disables the halt."""
    float_amount: float
    traded_days: int = 0
    """How many days the book has ever closed money out on. Reported because
    "one day is not two" is the answer on a new book, and an operator needs to
    see the difference between "no streak" and "no history"."""

    @property
    def enabled(self) -> bool:
        return self.required > 0 and self.fraction > 0.0

    @property
    def breached(self) -> bool:
        return self.enabled and len(self.days) >= self.required

    @property
    def total_lost(self) -> float:
        return sum(d.lost for d in self.days)

    @property
    def total_fraction(self) -> float:
        if self.float_amount <= 0:
            return 0.0
        return max(0.0, self.total_lost / self.float_amount)

    @property
    def day_keys(self) -> tuple[str, ...]:
        """The streak's Eastern dates as ISO strings. What a clear signs off."""
        return tuple(d.day.isoformat() for d in self.days)

    def describe(self) -> str:
        if not self.enabled:
            return ("the consecutive-losing-days halt is disabled "
                    f"(consecutive_loss_days={self.required}, "
                    f"consecutive_loss_day_fraction={self.fraction})")
        if not self.days:
            return (f"no losing streak: the most recent of {self.traded_days} "
                    f"traded day(s) did not lose {self.fraction:.0%} of the "
                    f"${self.float_amount:,.2f} float")
        shown = self.days[-_MAX_LISTED:]
        elided = len(self.days) - len(shown)
        earlier = f"{elided} earlier day(s) not shown, then " if elided else ""
        return (
            f"{len(self.days)} consecutive trading day(s) the bot traded, each "
            f"losing at least {self.fraction:.0%} of the "
            f"${self.float_amount:,.2f} float: {earlier}"
            + ", ".join(d.describe() for d in shown)
            + f"; ${self.total_lost:,.2f} in all, "
              f"{self.total_fraction:.1%} of the float. The limit is "
              f"{self.required} such day(s) in a row."
        )

    def as_json(self) -> dict[str, Any]:
        return {
            "days": [d.as_json() for d in self.days],
            "required": self.required,
            "fraction": self.fraction,
            "float": round(self.float_amount, 2),
            "total_lost": round(self.total_lost, 2),
            "total_fraction": round(self.total_fraction, 4),
            "traded_days": self.traded_days,
            "breached": self.breached,
        }


def losing_streak(portfolio, config: dict) -> LossStreak:
    """Read the run of qualifying losing days off a book. Pure; never raises.

    **What counts as a day, and why.** The sequence walked here is
    ``Portfolio.realised_by_day`` -- the Eastern dates on which the book
    actually *closed money out*. Three consequences, and each is a decision:

    *A weekend does not break a streak.* Friday and Monday are adjacent in this
    sequence because Saturday is not in it. The market being shut is not
    evidence about the strategy, and a rule that reset over a weekend would be
    a rule the calendar could switch off two days in seven.

    *A day the bot did not trade does not break a streak.* It is skipped, not
    counted as a win. An untraded day is the absence of evidence and is very
    often the system being degraded -- an outage, a dead critical source
    pinning the ladder at L2, a restart loop -- and "periods when the system
    was degraded are excluded; an outage is not a market condition" is already
    the rule everywhere else in this repository. Counting it as a reprieve
    would let a two-day bleed be erased by the bot being broken in the middle
    of it, which is exactly backwards.

    *A day that only opened a position does not break one either.*
    ``realised_by_day`` gains a key only on a fill that closes something, so a
    day the bot bought and held has no outcome yet and is skipped. Reading
    ``friction_by_day`` as well would have made such a day "active" carrying a
    small friction-only loss, which is below the threshold, which would break a
    genuine streak on the strength of an opening commission. That asymmetry was
    found by reading ``apply_fill`` rather than by guessing at it.

    **What breaks a streak** is an active day that did not itself lose the
    threshold: a winner, a flat day, or a day that lost less than the limit.
    The reading is literal -- *each* of the N days must breach -- and the gap is
    stated rather than hidden: 10%, then 9%, then 10% does not fire here. That
    run is a cumulative drawdown and is the other halt's job.

    **Measured against the float, not against current equity.** The float is the
    mandate; fills never move it, and only a recorded capital event does, from
    its effective date on. So each day's threshold is the float in force on that
    day (``Portfolio.float_on``) and the streak is a pure function of the ledger:
    a replay gives the identical answer, which matters because the latch is
    durable and re-evaluated from a rebuilt book on every restart. Measuring
    against *current* float equity would make the same two days halt or not
    depending on when the question was asked, and would shrink the threshold
    exactly as the account shrank.
    """
    try:
        required = int(config.get("consecutive_loss_days", 0) or 0)
    except (TypeError, ValueError):
        required = 0
    try:
        fraction = float(config.get("consecutive_loss_day_fraction", 0.0) or 0.0)
    except (TypeError, ValueError):
        fraction = 0.0
    amount = float(getattr(portfolio, "float_amount", None)
                   or portfolio.starting_cash)
    # **Each day against the float that was in force on THAT day.** A capital
    # event moves the float from its effective date on; measuring a past day
    # against today's float would let a deposit turn a 6% day into a 4.6% one
    # that stops counting toward a streak (a deposit erasing a losing streak),
    # and a withdrawal turn a 4% day into a 6% one that starts one. A stand-in
    # without `float_on` has a float that never moved, which is `amount`.
    float_on = getattr(portfolio, "float_on", None)

    traded = sorted(portfolio.realised_by_day)
    run: list[LossDay] = []
    if required > 0 and fraction > 0.0:
        for day in reversed(traded):
            candidate = LossDay(
                day=day,
                realised=portfolio.realised_on(day),
                friction=portfolio.friction_spent(day),
                fees=getattr(portfolio, "fees_on", lambda _d: 0.0)(day),
                float_amount=float(float_on(day)) if callable(float_on) else amount,
            )
            if candidate.fraction < fraction:
                break
            run.append(candidate)
    return LossStreak(
        days=tuple(reversed(run)),
        required=required,
        fraction=fraction,
        float_amount=amount,
        traded_days=len(traded),
    )


# -------------------------------------------------------------- the latch
class ConsecutiveLossHalt(DrawdownHalt):
    """A latched, durable refusal to open, armed by a run of losing days.

    **Its own file, and not the drawdown's.** Sharing one latch would mean the
    one documented clear command lifted whichever condition happened to be
    standing, including one the operator had never been shown -- and the two
    clears do genuinely different things. A drawdown clear records the equity it
    was acknowledged at and re-arms below it; a streak has no equity level at
    all, it has a set of *days*, and ``resume_below`` cannot express that. One
    file with both meanings crammed into it would eventually clear a condition
    nobody had read.

    Everything else is inherited, because everything else was already paid for:
    the tempfile + ``fsync`` + ``os.replace`` write, the one-episode idempotency
    that keeps ``armed_at`` from walking forward every cycle, and -- the one
    that matters most -- an unreadable file reading as **HALTED** rather than as
    absent. Only :meth:`arm` and :meth:`clear` differ, because only the
    condition differs.
    """

    what = "consecutive losing days halt"
    clear_command = CLEAR_COMMAND

    def arm(self, streak: LossStreak, now: dt.datetime) -> bool:   # type: ignore[override]
        """Latch the halt. ``False`` if it was already standing or not due.

        The signature differs from the base class on purpose: the base latches
        on a :class:`~tbot.risk.drawdown.FloatState` and this one on a
        :class:`LossStreak`. They are the same latch over different evidence,
        and nothing calls them polymorphically -- ``Engine`` holds each in its
        own field and hands each its own reading.

        **A streak that is not breached is refused, loudly**, exactly as the
        drawdown's is and for the same reason: the first version of that one
        armed on whatever it was handed and shut a whole, undrawn $500 float on
        its first cycle. A control that can stop the desk on no evidence is
        worse than no control.
        """
        if not streak.breached:
            log.error("refused to arm a consecutive-losing-days halt on a book "
                      "with no qualifying streak: %s", streak.describe())
            return False
        current = self.record()
        if current.halted:
            # A halt standing only in this process's memory -- because the data
            # directory was unwritable when it armed -- is retried here. Both
            # latches write to the same directory with the same inherited
            # `_write`, so whatever takes one takes the other, and a full
            # volume removed both approval controls in the same instant.
            self._persist_pending()
            return False
        latest = streak.day_keys[-1]
        if latest in current.acknowledged_days:
            # The operator has already seen this streak and said continue. See
            # :meth:`clear`. Re-arming would make the remedy a no-op: the desk
            # would stop again on the next cycle having moved no money, and the
            # one documented command in the system would do nothing while
            # looking like an action.
            log.info("consecutive losing days halt not re-armed: %s was "
                     "cleared at %s and no new losing day has closed since",
                     latest, current.cleared_at)
            return False
        # The remedy first, then the evidence. See :data:`_MAX_LISTED`: the
        # recorded refusal is cut at 400 characters and a long run used to push
        # the command off the end, leaving a halt in the table with no way out
        # of it. Everything after the first clause can be truncated and the
        # operator still knows what to run.
        reason = (
            f"consecutive losing days halt -- no new position is opened; exits "
            f"still run; this survives restarts and the turn of the trading "
            f"day; clear it with `{self.clear_command}`. It fired on: "
            f"{streak.describe()} This is a pattern and not a total -- it "
            f"measures the shape of the last sessions, never how much of the "
            f"float is gone, which is the cumulative drawdown halt's job and "
            f"its own command."
        )
        # The earlier wording asserted that the drawdown halt "has not fired",
        # which this module has no way of knowing: the two latches are separate
        # files and nothing here reads the other one. It was true in the case
        # this control is *for* and false the moment both conditions held at
        # once, and a halt message that states something false about the state
        # of the desk is worse than one that says less.
        return self._latch({
            "halted": True,
            "armed_at": now.astimezone(dt.UTC).isoformat(),
            "reason": reason,
            "state": streak.as_json(),
            "acknowledged_days": list(current.acknowledged_days),
        }, reason)

    def land_pending(self) -> bool:
        """Retry a halt held only in memory, on a cycle that does not arm.

        ``True`` when one reached disk on this call. Silent and cheap on every
        ordinary cycle, and it never raises.

        :meth:`arm` retries the write only while the streak is still breached,
        and ``Engine._consecutive_loss_gate`` calls it only then. But while the
        halt stands the book can still *close* -- exits run -- and one exit in
        profit on a later day breaks the streak. From that cycle ``arm`` is
        never called again, so a halt that armed against an unwritable data
        directory stayed in this process's memory for good: another process
        read "not halted", the operator had nothing to clear, and a restart
        lifted a halt that requires a person (BLIND-RUN-A 2026-09-22,
        survivor 35). The drawdown latch closed the same hole from its own
        non-arming branch, ``expire_acknowledgement``.

        **``record()`` first, then persist**, for the reason that method gives:
        ``record()`` is what notices an operator's clear written by a second
        process and drops the memory latch. Persisting first would write the
        stale latch back over the clear.
        """
        try:
            self.record()
            return self._persist_pending()
        except Exception:
            log.exception("the %s held in memory could not be retried; it is "
                          "asked again next cycle", self.what)
            return False

    def clear(self, *, by: str = "operator",
              now: dt.datetime | None = None) -> bool:
        """The operator's act. ``False`` if nothing was halted.

        Not callable from the dashboard, from a cycle, or from anything the bot
        can reach -- the dashboard is read-only and enforced so by test, and a
        route that cleared this would be a second path into the market.

        **What a clear means.** The streak is still there the moment the latch
        is lifted: those two days really did happen and clearing does not undo
        them. Left at that, the next cycle would arm again on the same two days
        and the remedy would be a no-op. So a clear is an acknowledgement of
        **these days** and no further ones: ``acknowledged_days`` records them,
        and :meth:`arm` refuses while the streak's most recent day is one of
        them. The instant a *new* losing day closes, the streak's most recent
        day is one the operator has not seen and the halt arms again.

        This is the streak's analogue of the drawdown's ``resume_below``, and it
        has to be a different field because a run of days is not a level.

        A record with no stored state is hand-edited. It acknowledges nothing,
        which means the next cycle may arm again at once -- stated here and
        printed by :func:`main` rather than papered over, because the
        alternative is a clear that silently forgives days nobody identified.
        """
        current = self.record()
        if not current.halted:
            return False
        at = (now or dt.datetime.now(dt.UTC)).astimezone(dt.UTC).isoformat()
        armed = current.state or {}
        days = tuple(str(d.get("day")) for d in (armed.get("days") or ())
                     if isinstance(d, dict) and d.get("day"))
        ok = self._write({
            "halted": False,
            "armed_at": current.armed_at,
            "reason": current.reason,
            "state": current.state,
            "cleared_at": at,
            "cleared_by": by,
            "acknowledged_days": list(days),
        })
        if ok:
            # The episode is over for this process too; see
            # `DrawdownHalt.clear`. A memory latch left standing would survive
            # the operator's own act and shut the desk until a restart.
            self._armed = None
            self._armed_payload = None
            log.warning("consecutive losing days halt cleared by %s at %s; the "
                        "desk may open positions again, and it arms again on "
                        "the next losing day after %s",
                        by, at, days[-1] if days else "(no days recorded)")
        return ok


# ------------------------------------------------------------------- CLI
def _default_path(config: dict | None = None):
    from pathlib import Path

    from tbot.config import load_config

    cfg = config if config is not None else load_config()
    return Path(cfg["data_dir"]) / FILENAME


def _other_halt_standing() -> str | None:
    """The *drawdown* halt's reason, if it stands. Imported late, on purpose.

    ``drawdown`` must not import this module at load time -- this one imports it
    -- so the cross-check is a function-local import on both sides. It exists
    because a clear that returned success while the desk was still shut by the
    other condition would be a lie told by an exit code, and an operator would
    walk away believing the bot was trading.
    """
    try:
        from tbot.risk.drawdown import CLEAR_COMMAND as DD_CLEAR
        from tbot.risk.drawdown import FILENAME as DD_FILE
        from tbot.risk.drawdown import DrawdownHalt

        record = DrawdownHalt(_default_path().with_name(DD_FILE)).record()
        if not record.halted:
            return None
        return (f"the cumulative drawdown halt is ALSO standing and this "
                f"command did not touch it: {record.reason or record.describe()}"
                f"\nLift that one separately with: {DD_CLEAR}")
    except Exception as exc:                                # pragma: no cover
        return (f"the cumulative drawdown halt could not be read "
                f"({type(exc).__name__}); check it with: "
                f"python -m tbot.risk.drawdown")


def main(argv: list[str] | None = None,
         *, halt: ConsecutiveLossHalt | None = None) -> int:
    """Report the halt, and clear it when the operator says so.

    Without ``--clear`` it only reads, and exits non-zero while a halt stands,
    so it can be used as a check. It exits non-zero after a successful clear as
    well if the *drawdown* halt is still standing, because the desk is still
    shut and an exit code of zero would say otherwise.

    ``halt`` is an injection point for the tests; the operator supplies none.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m tbot.risk.losing_streak",
        description="Report, and optionally clear, the consecutive-losing-days "
                    "halt. Clearing is an operator decision: the bot cannot "
                    "clear it, and neither can the dashboard. It does not "
                    "touch the cumulative drawdown halt, which has its own "
                    "command.")
    parser.add_argument("--clear", action="store_true",
                        help="lift the halt so the bot may open positions again")
    parser.add_argument("--by", default=os.environ.get("USER", "operator"),
                        help="who is clearing it, recorded in the file")
    args = parser.parse_args(argv)

    cross_check = halt is None
    if halt is None:
        halt = ConsecutiveLossHalt(_default_path())
    current = halt.record()
    print(f"consecutive losing days halt file: {halt.path}")
    print(f"  {current.describe()}")
    if current.state:
        print("  the days that tripped it:" if current.halted
              else "  the days that tripped the last halt:")
        for row in current.state.get("days") or []:
            if isinstance(row, dict):
                # Formatted as money rather than printed as the raw JSON float:
                # "lost $65.0" reads as a transcription error next to a column
                # of proper amounts, and this panel exists to be believed.
                print(f"    {row.get('day')}  "
                      f"lost ${float(row.get('lost') or 0):,.2f}  "
                      f"({float(row.get('fraction') or 0):.1%} of the float)")
        print(f"    limit: {current.state.get('required')} day(s) in a row at "
              f"{float(current.state.get('fraction') or 0):.0%} of a "
              f"${float(current.state.get('float') or 0):,.2f} float")

    if not current.halted:
        return 0
    if not args.clear:
        print(f"\nnothing was written. To lift this halt: {CLEAR_COMMAND}")
        return 1
    if not halt.clear(by=args.by):
        print("\nthe halt could not be cleared; it still stands")
        return 1

    after = halt.record()
    print(f"\ncleared by {args.by}. The bot may open positions again on its "
          f"next cycle; exits were never stopped.")
    if after.acknowledged_days:
        # Said plainly, because the alternative reading -- "the streak rule is
        # off" -- is wrong and would be discovered at the worst moment.
        print(f"\nThis acknowledges {', '.join(after.acknowledged_days)} and no "
              f"further day. The halt arms again the moment another day closes "
              f"out a loss that continues the run.")
    else:
        print("\nWARNING: this halt file carried no record of which days armed "
              "it, so nothing has been acknowledged and the next cycle may arm "
              "it again immediately. That means the file was hand-edited; "
              "check it before trusting this clear.")
    if cross_check:
        other = _other_halt_standing()
        if other:
            print(f"\nTHE DESK IS STILL SHUT: {other}")
            return 1
    return 0


if __name__ == "__main__":                          # pragma: no cover
    raise SystemExit(main())
