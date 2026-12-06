"""The cumulative drawdown halt: the one refusal that waits for a human.

Nothing else in this system waits for a person. Every other control resolves
itself -- the capability ladder recomputes from live health each cycle, the
venue halt clears when the venue answers, the daily kill switch resets with the
Eastern date. That is correct for a condition the machine can observe the end
of. It is wrong for this one, because the condition here is not "something is
broken", it is "the strategy has lost half the float", and no amount of waiting
tells you whether that is variance or a broken thesis. Only the operator can
say, so only the operator clears it.

Three properties, and each exists because the alternative has a named failure:

**Cumulative, not daily.** ``Engine._kill_switch`` measures one Eastern date of
realised loss and resumes the next morning. A strategy losing 10% a day is
inside that gate every single day and is gone in a fortnight. This one measures
against the float itself, so every day's loss is still on the books tomorrow.

**Durable.** The latch is a file, written the way ``Checkpoint.save`` writes --
temporary file in the same directory, ``fsync``, ``os.replace`` -- so a halt
survives the restart, and a crash mid-write leaves either the whole old file or
the whole new one. This bot has restarted twenty-two times in a fortnight. A
halt held in memory is a halt that lasts until the next crash, which is not a
halt.

**It stops opens and never exits.** A halted desk may not add risk and must
still be able to shed it. ``F4``'s venue halt stops both, and correctly -- there
the venue is unreachable, so an exit cannot be sent either -- but here the venue
is reachable and we are simply choosing not to buy. A bot that cannot close what
it holds has the failure backwards.

What the halt trips on
----------------------
``realised_float_equity``: cash plus open positions **at cost**, less the
reserve. Not the marked figure, and the reason is the reserve. The sweep
ratchets on realised profit only -- an unrealised gain swept into a reserve that
cannot give it back would shrink the float on noise -- so a halt that tripped on
an unrealised *loss* would be measuring the two sides of the same account with
different rulers. It would also mean one bad print could latch the desk shut
until a human noticed.

The gap between the two readings is bounded and small: it is the unrealised
profit and loss on the open positions, and at a $500 float with
``max_concurrent_positions`` 1 and a $250 per-position cap the most it can ever
be is $250. The exit rules run every cycle and are never gated by this halt, so
a position that really has collapsed is closed on its stop, which realises the
loss, which arms the halt. The halt is at most one exit behind the truth, and
the marked figure is reported beside it so the gap is visible rather than
implied.

Off on paper (PAPER-LOSS-HALTS-OFF, 18 Nov 2026)
------------------------------------------------
On a PAPER profile whose ``paper_loss_halts_enabled`` is False (the shipped
default), ``Engine._drawdown_gate`` takes :func:`float_state` as a reading, logs it,
and does not arm, write or obey this latch; ``expire_acknowledgement`` keeps running. A
prod profile, or any real-money venue's credentials, is pinned True and keeps everything this
docstring says. This module changed only this note and no behaviour.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import math
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tbot.config import DEFAULTS, PROD, PROD_CEILINGS
from tbot.risk.portfolio import Book

log = logging.getLogger(__name__)

__all__ = ["CLEAR_COMMAND", "DrawdownHalt", "FloatState", "float_state", "main"]

CLEAR_COMMAND = "python -m tbot.risk.drawdown --clear"
"""The operator's act. Named in the halt message, the log and the dashboard.

A warning that names a problem and not its remedy gets read once -- this
repository has already paid for that with a settings row logged as refused on
every cycle until nobody read the log any more. ``config_sync.REMEDY`` is the
same idea and the same shape, deliberately: one module, one command, printed
everywhere the condition is mentioned.
"""

FILENAME = "drawdown_halt.json"
"""Beside ``lessons.json`` and ``checkpoint.json`` in the data directory."""


# ------------------------------------------------------------- the reading
@dataclass(frozen=True, slots=True)
class FloatState:
    """The operator's three numbers, and where they stand against the halt.

    Pure and computed fresh. Nothing here is cached, because every one of these
    moves as orders fill, and this project has already paid for a single
    snapshot of account state taken once per tick.
    """

    float_amount: float
    """The mandate. The only money that ever trades, and it never grows."""
    reserve: float
    """Profit swept out. Ratchets up; never returns money to the float."""
    equity: float
    """The whole book, marked. Float plus reserve plus what is up or down."""
    float_equity: float
    """``equity - reserve``, marked. What every risk rule sizes off."""
    realised_float_equity: float
    """``equity at cost - reserve``. What the halt below trips on."""
    halt_fraction: float
    halt_level: float
    """``float_amount * (1 - halt_fraction)``. At or below it, the desk stops."""

    @property
    def breached(self) -> bool:
        # `<=`, so the operator's worked example halts at exactly 250 against a
        # 250 level rather than one cent short of it.
        return self.realised_float_equity <= self.halt_level

    @property
    def distance_to_halt(self) -> float:
        """Dollars of further realised loss the float can take. Negative once
        the halt is breached, which is how far past it the book is."""
        return self.realised_float_equity - self.halt_level

    @property
    def drawdown_fraction(self) -> float:
        """How much of the float is gone, as a share of it. Zero when whole."""
        if self.float_amount <= 0:
            return 0.0
        return max(0.0, (self.float_amount - self.realised_float_equity)
                   / self.float_amount)

    def describe(self) -> str:
        return (
            f"float ${self.float_amount:,.2f}, reserve ${self.reserve:,.2f}, "
            f"float equity ${self.realised_float_equity:,.2f} "
            f"(${self.float_equity:,.2f} marked), "
            f"{self.drawdown_fraction:.1%} of the float drawn down against a "
            f"{self.halt_fraction:.0%} limit, halt level "
            f"${self.halt_level:,.2f}"
        )

    def as_json(self) -> dict[str, Any]:
        return {
            "float": round(self.float_amount, 2),
            "reserve": round(self.reserve, 2),
            "equity": round(self.equity, 2),
            "float_equity": round(self.float_equity, 2),
            "realised_float_equity": round(self.realised_float_equity, 2),
            "halt_fraction": self.halt_fraction,
            "halt_level": round(self.halt_level, 2),
            "distance_to_halt": round(self.distance_to_halt, 2),
            "drawdown_fraction": round(self.drawdown_fraction, 4),
            "breached": self.breached,
        }


def _halt_fraction(config: dict) -> float:
    """The configured fraction, or the default for this profile if it is not one.

    **Only zero switches the halt off.** This used to be ``fraction > 0`` and
    nothing else, so every value that was not above zero -- ``-0.5``, ``nan``
    (``nan > 0`` is False), ``-inf`` -- put the level at ``-inf`` exactly as
    zero does, and ``1.5`` or ``inf`` put it below any book. The halt read
    ``breached: false`` for ever and ``/api/drawdown`` served that, even on a
    prod host whose ceiling is "tightened, never widened", because the clamp
    asked ``nan > 0.30``.

    ``load_config`` and the settings table's bounds now refuse all of these
    upstream; this is the reader refusing them too, because it is the one
    place every path meets, and a config dict built by hand reaches it
    directly. The fallback is the shipped default, or prod's ceiling on a prod
    config, never anything looser -- and it is said at ERROR on every read,
    because a limit that is not the one the operator believes is in force
    should not be quiet about it.
    """
    raw = config.get("drawdown_halt_fraction", 0.0)
    try:
        fraction = float(raw or 0.0)
    except (TypeError, ValueError):
        fraction = math.nan
    if 0.0 <= fraction <= 1.0:               # False for NaN, which is the point
        return fraction
    fallback = DEFAULTS["drawdown_halt_fraction"]
    if config.get("profile") == PROD:
        fallback = min(fallback, PROD_CEILINGS["drawdown_halt_fraction"])
    log.error("drawdown_halt_fraction=%r is not a fraction of the float between "
              "0 and 1, and read as one it would never halt; the halt is held "
              "at %s instead. Zero is the only value that switches it off",
              raw, fallback)
    return fallback


def float_state(portfolio, config: dict,
                marks: dict[str, float] | None = None) -> FloatState:
    """Read the split off a book. Pure, and it never raises on a missing key.

    ``drawdown_halt_fraction`` of zero disables the halt, which is the one
    reading of "no limit" that cannot be confused with "halt immediately". It
    is not the default and a guard test fails if it ever becomes one.
    """
    fraction = _halt_fraction(config)
    # **One book, read once.** The float is on the published book beside the cash
    # and the reserve, because a capital event changes cash and float together and
    # three separate attribute reads could pair the new cash with the old float
    # for the length of one statement (capital ledger, design 4.3). A stand-in
    # without a real book (a test double, a hand-built object) is read the old way.
    book = getattr(portfolio, "book", None)
    if isinstance(book, Book) and book.float_amount is not None:
        amount = float(book.float_amount or portfolio.starting_cash)
        reserve = float(book.reserve)
        marked = book.equity(marks)
        at_cost = book.equity()
    else:
        amount = float(getattr(portfolio, "float_amount", None)
                       or portfolio.starting_cash)
        reserve = float(getattr(portfolio, "reserve", 0.0))
        marked = portfolio.equity(marks)
        at_cost = portfolio.equity()
    return FloatState(
        float_amount=amount,
        reserve=reserve,
        equity=marked,
        float_equity=marked - reserve,
        realised_float_equity=at_cost - reserve,
        halt_fraction=fraction,
        # A zero fraction puts the level below any equity a halt could mean, so
        # `breached` is false rather than "everything is at or below zero".
        halt_level=(amount * (1.0 - fraction)) if fraction > 0 else float("-inf"),
    )


# -------------------------------------------------------------- the latch
@dataclass(frozen=True, slots=True)
class HaltRecord:
    """One halt episode, as it stands on disk."""

    halted: bool
    armed_at: str | None = None
    reason: str = ""
    cleared_at: str | None = None
    cleared_by: str = ""
    state: dict[str, Any] | None = None
    resume_below: float | None = None
    """Float equity under which a cleared halt arms again. See :meth:`clear`.

    ``None`` on a record that has never been cleared, which means the ordinary
    halt level applies.
    """
    acknowledged_days: tuple[str, ...] = ()
    """Eastern dates a clear has already been signed off on. See
    :meth:`tbot.risk.losing_streak.ConsecutiveLossHalt.clear`.

    Empty for this halt, always: a cumulative drawdown is a level and is
    acknowledged with ``resume_below``. It lives on the shared record because
    the losing-streak latch is the same file format written by the same atomic
    writer, and a streak has no equity level to resume below -- what it has is
    a set of days the operator has already looked at. Two fields rather than
    one overloaded one, because "below $250" and "those two days" are not the
    same kind of fact and a reader that confused them would re-arm a halt the
    operator had just cleared.
    """

    def describe(self) -> str:
        if not self.halted:
            if self.cleared_at:
                resume = ("" if self.resume_below is None else
                          f", and arms again below ${self.resume_below:,.2f}")
                seen = ("" if not self.acknowledged_days else
                        f", acknowledging {', '.join(self.acknowledged_days)}")
                return (f"not halted (last halt cleared at {self.cleared_at}"
                        f"{' by ' + self.cleared_by if self.cleared_by else ''}"
                        f"{resume}{seen})")
            return "not halted"
        return f"HALTED since {self.armed_at}: {self.reason}"


def _cleared_after(stored: HaltRecord, armed: HaltRecord) -> bool:
    """Did the file's clear happen after this process armed the episode?

    Both stamps are UTC ISO-8601 written by this module, so they parse; the
    string comparison is the fallback for a hand-edited file, and it orders the
    same format correctly. A record with no ``cleared_at`` at all is not a
    clear -- it is a file that is missing or was never written -- and must not
    lift a halt this process is holding.
    """
    if not stored.cleared_at:
        return False
    if not armed.armed_at:
        # A halt with no arming stamp cannot be ordered against the clear. The
        # conservative reading is that the clear is the newer act: the operator
        # did something deliberate, and the alternative traps the desk shut.
        return True
    try:
        return (dt.datetime.fromisoformat(stored.cleared_at)
                >= dt.datetime.fromisoformat(armed.armed_at))
    except (TypeError, ValueError):
        return str(stored.cleared_at) >= str(armed.armed_at)


class DrawdownHalt:
    """A latched, durable refusal to open new positions.

    One episode at a time. ``arm`` on a book that is already halted writes
    nothing and returns ``False``: the natural key of a halt is the episode it
    belongs to, and an episode is open from the moment it is armed until an
    operator clears it, so re-arming is the same event and a second write would
    move ``armed_at`` forward every cycle -- turning "halted since 10:14" into
    "halted since a moment ago", which is the one fact the record exists to
    keep. Restarts and retries therefore cannot duplicate it.

    Never raises. A latch that could fail a cycle would be a new way to stop
    trading rather than a control on it -- but an unreadable file is treated as
    **halted**, not as absent, which is the opposite of how ``Checkpoint``
    treats a damaged file and is deliberate. A checkpoint that cannot be read
    costs some memory of the last run; a halt that cannot be read and is assumed
    clear puts money back in the market on the strength of a corrupt file.
    """

    what: str = "drawdown halt"
    """What this latch is, in the log lines and the unreadable-file message.

    A class attribute rather than a literal because
    :class:`tbot.risk.losing_streak.ConsecutiveLossHalt` is the same latch over
    a different condition, and a streak halt that logged itself as a drawdown
    halt would send an operator to the wrong numbers and the wrong command.
    """
    clear_command: str = CLEAR_COMMAND
    """The operator act that lifts *this* latch. Overridden by the subclass."""

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self._armed: HaltRecord | None = None
        """The episode this process latched, held whether or not it was written.

        **The unwritable case used to invert the class's central claim.** An
        unreadable file reads as HALTED, for the reason above. A file that
        could not be *written* did the opposite: :meth:`_write` caught the
        exception, logged "The halt still stands for this process; it may not
        survive a restart" and returned ``False``; :meth:`arm` returned that
        ``False``; ``Engine._drawdown_gate`` discarded it and re-read the file,
        which was not there, so :meth:`record` said not halted, the gate
        returned ``None`` and the cycle went on to propose and submit. Nothing
        anywhere held the halt, so the sentence the log printed was false.

        Executed against these modules on a book at $211.26 of float equity --
        57.7% drawn down, ``state.breached`` True -- with the data directory
        removed: ``arm() -> False``, ``record().halted -> False``,
        ``is_halted() -> False``, for **both** latches at once, each printing
        the reassuring line every sixty seconds while R2 allowed a $105
        contract against $211 of equity and ``/api/drawdown`` served
        ``latched: false``.

        The trigger is ordinary. ``~/.trading-bot`` also holds a 4.1MB and
        growing SQLite WAL, so a full volume fails every ``mkstemp``; an
        unmounted volume, a permissions change or a directory moved during
        maintenance do the same, and ``__init__`` below already swallows a
        failed ``mkdir`` as a warning, so the process starts happily with an
        unwritable path.

        This field makes the log line true. It is not a substitute for the
        file: :meth:`_persist_pending` retries the write on every arming cycle,
        so the halt reaches disk within one cycle of the volume coming back and
        the operator has a file to clear.
        """
        self._armed_payload: dict[str, Any] | None = None
        """Exactly what :meth:`_write` should put on disk once it can."""
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:                       # never fatal
            log.warning("drawdown halt directory unavailable: %s", exc)

    # ------------------------------------------------------------- reading
    def record(self) -> HaltRecord:
        """What the file says -- or what this process latched when it could not
        be written. A damaged file reads as halted.

        The file wins whenever it has something to say. The memory latch only
        answers for a halt this process armed and could not write, and it stops
        answering the moment an operator's clear appears in the file, because
        the bot runs under launchd and the clear arrives from a second process:
        a memory latch that outlived a cleared file would make the one
        documented remedy in the system a no-op until the next restart.
        """
        stored = self._stored_record()
        armed = self._armed
        if armed is None or stored.halted:
            return stored
        if _cleared_after(stored, armed):
            # The operator has acted on this episode in another process.
            self._armed = None
            self._armed_payload = None
            return stored
        return armed

    def _stored_record(self) -> HaltRecord:
        """What the file says, and only the file."""
        try:
            if not self.path.exists():
                return HaltRecord(halted=False)
            raw = json.loads(self.path.read_text())
            if not isinstance(raw, dict):
                raise ValueError("not an object")
            return HaltRecord(
                halted=bool(raw.get("halted", False)),
                armed_at=raw.get("armed_at"),
                reason=str(raw.get("reason", "")),
                cleared_at=raw.get("cleared_at"),
                cleared_by=str(raw.get("cleared_by", "")),
                state=raw.get("state") if isinstance(raw.get("state"), dict) else None,
                resume_below=(None if raw.get("resume_below") is None
                              else float(raw["resume_below"])),
                acknowledged_days=tuple(
                    str(d) for d in (raw.get("acknowledged_days") or ())),
            )
        except Exception as exc:
            log.error("the %s file is unreadable (%s); the desk "
                      "stays shut until it is cleared with: %s", self.what, exc,
                      self.clear_command)
            return HaltRecord(
                halted=True, armed_at=None,
                reason=(f"the {self.what} file at {self.path} could not be "
                        f"read ({type(exc).__name__}). A halt that cannot be "
                        f"read is treated as standing, never as absent. "
                        f"{self.clear_command}"))

    def is_halted(self) -> bool:
        return self.record().halted

    # ------------------------------------------------------------- writing
    def arm(self, state: FloatState, now: dt.datetime) -> bool:
        """Latch the halt. ``False`` if one was already standing.

        ``True`` means a halt now stands, which is not the same as "a file was
        written": a halt this process could not write is held in memory and
        retried, and it still stops the desk. See :meth:`_latch`.

        Idempotent on the episode, which is the natural key: see the class
        docstring. The state that tripped it is written with it, so the message
        an operator reads hours later carries the numbers as they were rather
        than as they have since become.

        **A state that is not breached is refused, loudly.** The first version
        of this armed on whatever it was handed, because the caller was trusted
        to have tested ``breached`` and did not -- so the very first cycle
        halted a whole, undrawn $500 float at 0.0% drawdown, wrote the latch to
        disk, and every later run started shut. It was caught by the Opening
        Drive's tests rather than by anything here, which is the argument for
        the condition living with the latch as well as at the gate: a control
        that can shut the desk on no evidence is worse than no control.
        """
        if not state.breached:
            log.error("refused to arm a drawdown halt on a book that is not "
                      "drawn down: %s", state.describe())
            return False
        current = self.record()
        if current.halted:
            # One episode, one write -- except when the write never landed. A
            # halt standing only in memory is retried here, on the arming cycle
            # that is already running, so it reaches disk within sixty seconds
            # of the volume coming back instead of dying at the next restart.
            self._persist_pending()
            return False
        # Compared at the cent, because that is the precision `resume_below`
        # was written at. `clear` takes it from `as_json`, which rounds to two
        # places, and this compared the *unrounded* equity against it: $211.2678
        # was acknowledged as $211.27 and the unchanged book then read as below
        # it, so the next cycle re-armed and the operator's clear did nothing
        # whenever the sub-cent part rounded up -- about half the time, since
        # every live fill carries fractional-cent fees. `round(x, 2)` is the
        # same function `as_json` applied, so an unchanged book always compares
        # equal to what it was acknowledged at, and a book a cent under it
        # still arms. Read here rather than fixed in `clear` so a record
        # already on disk from before this line is read correctly too.
        if (current.resume_below is not None
                and round(state.realised_float_equity, 2)
                >= current.resume_below):
            # The operator has already seen this drawdown and said continue.
            # Re-arming on it would make the clear a no-op: the desk would stop
            # again on the next cycle, having moved no money, and the one
            # documented remedy in the system would do nothing. See
            # :meth:`clear` for what the acknowledgement actually means.
            #
            # It is an acknowledgement of **an episode**, and
            # :meth:`expire_acknowledgement` is what ends the episode. Without that this refusal was
            # permanent: `resume_below` is always strictly below the halt
            # level -- the halt arms *past* its level, because it is evaluated
            # after the loss is realised and the overshoot is the size of the
            # position that crossed it -- and nothing ever refreshed it. A
            # clear at $130 on a $250 level therefore turned a 50% halt into a
            # 74% one for the life of the account: executed against this
            # module, a book recovered to a whole $500 float and then drawn
            # down again read breached at $250.00, at $200.00 and at $150.00
            # with `halted` False the whole way, and first armed again at
            # $129.99. $120 of the float -- 24% -- unprotected on every future
            # episode, with the desk opening positions all the way down.
            log.info("drawdown halt not re-armed: %s was cleared at "
                     "$%.2f and the book has not fallen below it",
                     current.cleared_at, current.resume_below)
            return False
        reason = (
            f"cumulative drawdown halt: {state.describe()}. No new position "
            f"will be opened. Exits still run. This survives restarts and the "
            f"turn of the trading day. Clear it with: {self.clear_command}"
        )
        return self._latch({
            "halted": True,
            "armed_at": now.astimezone(dt.UTC).isoformat(),
            "reason": reason,
            "state": state.as_json(),
        }, reason)

    # ------------------------------------------------- holding the episode
    def _latch(self, payload: dict[str, Any], reason: str) -> bool:
        """Put the episode on disk, and hold it here whichever way that goes.

        ``True`` means *a halt now stands*, which is the question every caller
        is actually asking -- not "did a file get written". The old return
        value was the write's, and ``Engine._drawdown_gate`` discarded it and
        re-read the file anyway, so on a failed write the desk went on buying
        with an ERROR line claiming the halt still stood. See :attr:`_armed`.

        One implementation, both latches: :class:`ConsecutiveLossHalt` arms on
        a different reading and writes a different payload, but "hold what you
        could not write" is the same rule and two copies of it is exactly the
        parallel predicate this repository has paid for before.
        """
        written = self._write(payload)
        self._armed = HaltRecord(
            halted=True,
            armed_at=payload.get("armed_at"),
            reason=reason,
            state=payload.get("state") if isinstance(
                payload.get("state"), dict) else None,
            resume_below=payload.get("resume_below"),
            acknowledged_days=tuple(payload.get("acknowledged_days") or ()),
        )
        self._armed_payload = dict(payload)
        if written:
            log.error("%s", reason)
        else:
            log.error("%s -- and the %s file at %s could not be written, so "
                      "this halt is held in memory by this process and retried "
                      "every cycle. Fix the data directory: until the write "
                      "lands, a restart loses the latch and the condition has "
                      "to re-arm from the book.", reason, self.what, self.path)
        return True

    def _persist_pending(self) -> bool:
        """Retry a halt that is standing in memory because the write failed.

        ``True`` when one reached disk on this call. Silent and cheap when
        there is nothing pending, which is every ordinary cycle.

        An *unreadable* file is left alone: it already reads as halted, and
        overwriting it would destroy the evidence of whatever damaged it.
        """
        if self._armed is None or self._armed_payload is None:
            return False
        if self._stored_record().halted:
            return False
        if not self._write(self._armed_payload):
            return False
        log.warning("the %s that has stood only in this process's memory since "
                    "%s is now written to %s; it will survive a restart, and "
                    "it can be cleared with: %s",
                    self.what, self._armed.armed_at, self.path,
                    self.clear_command)
        return True

    def expire_acknowledgement(self, state: FloatState) -> bool:
        """Drop a standing ``resume_below`` once the drawdown it named is over.

        ``True`` when one was dropped, which is at most once per episode.

        **An acknowledgement has to expire when the condition that produced it
        does.** ``clear`` records the float equity the halt armed at, and
        because the halt always arms *past* its level -- it is evaluated after
        the loss is realised, so the overshoot is the size of the position that
        crossed it, up to the whole per-position cap -- ``resume_below`` is
        always strictly below ``halt_level``. Nothing refreshed it, so one
        clear permanently lowered the halt to wherever the book happened to be
        standing. Measured against this module: a clear at $130 on a $250 level
        left the desk trading down to $129.99 on **every future episode**,
        including one starting from a fully recovered $500 float, so the 50%
        rule the operator configured had silently become a 74% one and $120 of
        the float was unprotected for the life of the account.

        The condition for expiry is the plain one: the book has climbed back
        above the halt level, so the drawdown that was acknowledged is over and
        the next one is a new fact the operator has not seen. Deliberately
        ``>`` and not ``>=`` -- ``breached`` is ``<=``, so at exactly the level
        the desk is halted rather than recovered, and the two must agree.

        One write, on the transition, and none at all on an ordinary cycle: the
        record is read every cycle anyway by the gate that calls this.

        Never raises, like everything else on this latch, and a write that
        fails leaves the acknowledgement standing -- which is the conservative
        direction here, since the alternative is a halt arming off a file that
        could not be updated.
        """
        try:
            # The gate's other branch. While a halt stands the book cannot
            # open, so the only thing that can move it back above the halt
            # level is an exit -- and on that cycle `arm` is not called, so
            # this is the one place left that can land a halt still held in
            # memory. Without it a write failure could leave the desk shut with
            # no file for the operator to clear.
            # `record()` FIRST, then persist.
            #
            # This ran the other way round, and the order is the whole
            # difference. `record()` is the only thing that drops an in-memory
            # latch an operator has already cleared from a *second* process --
            # `tbot --clear-halt` writes the file, and this process learns that
            # by re-reading it. Persisting first wrote the stale latch back to
            # disk before this process had any chance to notice the clear, so
            # an operator's clear could be silently undone by the very next
            # cycle and the desk would stay shut with no way out short of a
            # restart.
            #
            # Persisting a genuinely pending latch is still necessary -- a halt
            # held only in memory because a write failed must reach disk or the
            # operator has no file to clear -- so it still happens, just after
            # this process has re-read what the file actually says.
            current = self.record()
            self._persist_pending()
            if current.halted or current.resume_below is None:
                return False
            if state.halt_fraction <= 0:
                return False
            if state.realised_float_equity <= state.halt_level:
                return False
            ok = self._write({
                "halted": False,
                "armed_at": current.armed_at,
                "reason": current.reason,
                "state": current.state,
                "cleared_at": current.cleared_at,
                "cleared_by": current.cleared_by,
                "resume_below": None,
                "acknowledged_days": list(current.acknowledged_days),
            })
            if ok:
                log.warning(
                    "the %s acknowledgement at $%.2f has expired: float equity "
                    "is back to $%.2f, above the $%.2f halt level, so the next "
                    "drawdown is a new one and the ordinary level applies again",
                    self.what, current.resume_below,
                    state.realised_float_equity, state.halt_level)
            return ok
        except Exception:
            log.exception("the %s acknowledgement could not be expired; it "
                          "still stands", self.what)
            return False

    def clear(self, *, by: str = "operator",
              now: dt.datetime | None = None) -> bool:
        """The operator's act. ``False`` if nothing was halted.

        Deliberately not callable from the dashboard, from a cycle, or from any
        code path the bot itself can reach. The dashboard is read-only and
        enforced so by test; a route that cleared this would be a second path
        into the market, which is precisely what that rule exists to prevent.

        **What a clear means, and why it is not simply "off".** The condition
        that armed the halt is usually still true at the moment it is lifted:
        the float really is down by half, and lifting the latch does not undo
        that. Left there, the next cycle would arm it again, having moved no
        money, and the one documented remedy in the whole system would be a
        no-op that looked like an action -- which is worse than no remedy,
        because the operator would have to discover the uselessness themselves.

        So a clear is an acknowledgement of **this** drawdown and no further
        one. ``resume_below`` records the float equity it was acknowledged at,
        and the halt arms again the moment the book falls under that. The desk
        gets to trade from where it stands; it does not get a second free half
        of the float.

        "**This** drawdown" is an episode and not a level, and the difference
        is what :meth:`expire_acknowledgement` exists for. Left as a level the
        acknowledgement never ended: ``resume_below`` is always below the halt
        level, so one clear at $130 on a $250 level permanently turned a 50%
        halt into a 74% one, applied to every future episode including one
        beginning from a fully recovered float. The acknowledgement is dropped
        the moment realised float equity climbs back above ``halt_level``,
        because at that point the drawdown it acknowledged is over.

        The figure comes from the state the halt was armed with, because that
        is the number the operator was shown. Between arming and clearing only
        an exit can have moved the book -- entries were refused the whole time
        -- so if an exit realised a further loss the book is now *below* the
        acknowledged level and arms again at once, which is the right answer: a
        loss taken after the operator looked is a fact they have not seen.

        A record with no stored state is hand-edited; it falls back to the halt
        level, which is the conservative reading and is stated rather than
        guessed at silently.
        """
        current = self.record()
        if not current.halted:
            return False
        at = (now or dt.datetime.now(dt.UTC)).astimezone(dt.UTC).isoformat()
        armed_state = current.state or {}
        resume = armed_state.get("realised_float_equity",
                                 armed_state.get("halt_level"))
        ok = self._write({
            "halted": False,
            "armed_at": current.armed_at,
            "reason": current.reason,
            "state": current.state,
            "cleared_at": at,
            "cleared_by": by,
            "resume_below": None if resume is None else float(resume),
        })
        if ok:
            # The episode is over for this process too. A memory latch left
            # standing here would survive the operator's own act and shut the
            # desk until the next restart.
            self._armed = None
            self._armed_payload = None
            log.warning("drawdown halt cleared by %s at %s; the desk may open "
                        "positions again, and this halt arms again below %s",
                        by, at,
                        "the halt level" if resume is None else f"${resume:,.2f}")
        return ok

    def _write(self, payload: dict[str, Any]) -> bool:
        """Atomic, on the ``Checkpoint.save`` pattern.

        A half-written halt file is worse than none: it looks valid and is not,
        and this one is read to decide whether money may move. Temporary file in
        the same directory, ``fsync``, then ``os.replace`` -- a rename inside one
        filesystem is atomic, so a reader sees the whole old file or the whole
        new one and never a prefix.
        """
        try:
            fd, tmp = tempfile.mkstemp(dir=self.path.parent, suffix=".tmp")
            with os.fdopen(fd, "w") as fh:
                json.dump(payload, fh, indent=2, default=str)
                fh.flush()
                os.fsync(fh.fileno())
            os.replace(tmp, self.path)
            return True
        except Exception as exc:
            log.error("could not write the %s file at %s (%s). "
                      "The halt still stands for this process; it may not "
                      "survive a restart.", self.what, self.path, exc)
            return False


# ------------------------------------------------------------------- CLI
def _default_path(config: dict | None = None) -> Path:
    from tbot.config import load_config

    cfg = config if config is not None else load_config()
    return Path(cfg["data_dir"]) / FILENAME


def _streak_halt_standing() -> str | None:
    """The consecutive-losing-days halt's reason, if it stands.

    A function-local import, and it has to be: ``losing_streak`` imports
    :class:`DrawdownHalt` from here at module load, so the dependency can only
    run the other way inside a call. Kept rather than dropped because clearing
    one of the two approval halts and reporting success while the other still
    shuts the desk is a false statement made by an exit code.
    """
    try:
        from tbot.risk.losing_streak import CLEAR_COMMAND as STREAK_CLEAR
        from tbot.risk.losing_streak import FILENAME as STREAK_FILE
        from tbot.risk.losing_streak import ConsecutiveLossHalt

        record = ConsecutiveLossHalt(
            _default_path().with_name(STREAK_FILE)).record()
        if not record.halted:
            return None
        return (f"the consecutive losing days halt is ALSO standing and this "
                f"command did not touch it: {record.reason or record.describe()}"
                f"\nLift that one separately with: {STREAK_CLEAR}")
    except Exception as exc:                                # pragma: no cover
        return (f"the consecutive losing days halt could not be read "
                f"({type(exc).__name__}); check it with: "
                f"python -m tbot.risk.losing_streak")


def main(argv: list[str] | None = None, *, halt: DrawdownHalt | None = None) -> int:
    """Report the halt, and clear it when the operator says so.

    Without ``--clear`` it only reads, and exits non-zero while a halt stands,
    so it can be used as a check. ``halt`` is an injection point for the tests;
    the operator supplies none.
    """
    import argparse

    parser = argparse.ArgumentParser(
        prog="python -m tbot.risk.drawdown",
        description="Report, and optionally clear, the cumulative drawdown "
                    "halt. Clearing is an operator decision: the bot cannot "
                    "clear it, and neither can the dashboard.")
    parser.add_argument("--clear", action="store_true",
                        help="lift the halt so the bot may open positions again")
    parser.add_argument("--by", default=os.environ.get("USER", "operator"),
                        help="who is clearing it, recorded in the file")
    args = parser.parse_args(argv)

    cross_check = halt is None
    if halt is None:
        halt = DrawdownHalt(_default_path())
    current = halt.record()
    print(f"drawdown halt file: {halt.path}")
    print(f"  {current.describe()}")
    if current.state:
        # Labelled, because on a cleared halt this is the book as it was when
        # the halt was armed, not the book now -- and an unlabelled table of
        # numbers under "not halted" reads as the current state, which is the
        # kind of quiet wrongness this project treats as a defect.
        print("  the book as it was when that halt was armed:"
              if not current.halted else "  the book that tripped it:")
        for key, value in current.state.items():
            print(f"    {key:<24} {value}")

    if not current.halted:
        return 0
    if not args.clear:
        print(f"\nnothing was written. To lift this halt: {CLEAR_COMMAND}")
        return 1
    if halt.clear(by=args.by):
        after = halt.record()
        if after.resume_below is None:
            # **No figure, no acknowledgement, and no promise.** An unreadable
            # file reads as halted, and a hand-edited one may carry no book;
            # either way `clear` had nothing to acknowledge and stored
            # `resume_below: null`, so on a book still past the level the next
            # cycle arms again. This printed "The bot may open positions
            # again" regardless and exited 0 -- the operator told the desk was
            # open a minute before it shut. The CLI has no rebuilt book, so it
            # cannot say which way the next cycle goes; it says both, and what
            # to do if it re-arms. Same shape as `losing_streak.main`.
            print(f"\ncleared by {args.by}; exits were never stopped.")
            print("\nWARNING: this halt file carried no record of the book that "
                  "armed it (it was unreadable or hand-edited), so this clear "
                  "acknowledges no drawdown. The ordinary halt level applies: "
                  "if float equity is still at or below it, the halt arms again "
                  "on the bot's next cycle and the desk stays shut. If it does, "
                  f"run {CLEAR_COMMAND} again -- the re-armed record carries "
                  "the book, and that clear acknowledges it.")
        else:
            print(f"\ncleared by {args.by}. The bot may open positions again on "
                  f"its next cycle; exits were never stopped.")
        if after.resume_below is not None:
            # Said plainly, because the alternative reading -- "the halt is off"
            # -- is wrong and would be discovered at the worst moment.
            print(f"\nThis acknowledges THIS drawdown and no further one: the "
                  f"halt arms again the moment float equity falls below "
                  f"${after.resume_below:,.2f}.")
            state = after.state or {}
            fl = state.get("float")
            if fl:
                # **Never "lower TBOT_CAPITAL".** This used to print it (and then
                # "archive the ledger", as a two-step), and that instruction
                # double-charges every loss the ledger holds. It now points at
                # `python -m tbot.capital`, the one place money is added or taken
                # out, which the whole system follows (capital ledger, design 4.6).
                # `storage.trades.rebuild_portfolio` replays every fill ever
                # recorded onto the new `starting_cash`, so the historical
                # losses are taken a second time out of a smaller opening
                # balance. Executed: a $500 float that has lost $250 over five
                # round trips replays to cash $119.60; restarted with
                # TBOT_CAPITAL=250 against the same ledger it replays to cash
                # **-$130.40** on an account that really holds $119.60, with
                # buying power $0.00, `/api/drawdown` reporting a 152%
                # drawdown, and every equity-sized gate reading a negative
                # number while `affordable_cap` falls back to the declared cap
                # and ranks contracts R2 will reject.
                #
                # gaps.md 7.4 records the same mechanism in the raising
                # direction -- $667 of profit would have opened the book at
                # $1,666 -- and the remedy applied there was to archive the
                # ledger by hand. Nothing on this path archives anything, and
                # this is the one moment in the system's life when an operator
                # is most likely to follow the instruction: at maximum
                # drawdown, under a standing halt.
                print(f"\nThe float is still ${float(fl):,.2f}. Do NOT lower "
                      f"TBOT_CAPITAL, or the capital row in the settings table, "
                      f"to trade at the size that is left: the book is rebuilt by "
                      f"replaying every fill in the trade ledger "
                      f"({Path(halt.path).parent}) onto the new capital, so "
                      f"lowering it charges this drawdown a second time and can "
                      f"open the book with negative cash.")
                print("Money you put in or take out is recorded as a capital "
                      "event instead, which moves the float without touching "
                      "the loss history:")
                print("  python -m tbot.capital add|remove|release-reserve "
                      "AMOUNT --dry-run")
                print("It counts from the next session. It does not lift this "
                      "halt, and it cannot shrink the float without moving "
                      "the cash.")
        if cross_check:
            other = _streak_halt_standing()
            if other:
                # Non-zero after a *successful* clear, on purpose. This command
                # lifts one of two conditions that wait for a person, and an
                # exit code of zero while the other still stands would tell a
                # script -- and an operator reading the last line -- that the
                # desk is trading when it is not.
                print(f"\nTHE DESK IS STILL SHUT: {other}")
                return 1
        return 0
    print("\nthe halt could not be cleared; it still stands")
    return 1


if __name__ == "__main__":                          # pragma: no cover
    raise SystemExit(main())
