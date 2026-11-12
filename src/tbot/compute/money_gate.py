"""The one question every paper-only strategy must ask before it may act:
would this cycle's order be able to move real money?

:func:`tbot.shadow_learning.compute.opening_drive.read_drive` already answers this, and its
own module docstring says what the answer actually protects: "the ceiling
that exists for real money was off at exactly the moment real money could
move". Two checks do the whole job --

* ``config["profile"] == PROD``. :func:`tbot.config.active_profile` (read
  into ``config["profile"]`` by :func:`tbot.config.enforce_profile` on every
  construction) already collapses a configured real-money venue, an
  unrecognised ``TBOT_PROFILE`` and a ``TBOT_PROFILE=paper`` sitting beside
  live credentials all onto ``PROD`` -- so this one comparison is the
  question "whose money is this", asked the way the rest of the bot already
  asks it, never "which venue" or "which network".
* dry run being off with no reading of where the desk's orders actually go.
  Nothing fills in dry run, so a strategy refused there could never write the
  durable record that stops it re-firing after a restart -- see
  ``OpeningDriveLog`` -- and a caller that submits orders and says nothing
  about where they land has not shown they stay inside this process, which is
  the backstop this second check exists for. Unknown is not zero.

The opening drive is left to ask these two questions inline -- moving them
out from under it risks the one thing
``test_the_profile_is_read_off_config_not_taken_from_a_caller`` guards, which
reads ``read_drive``'s own source for ``config.get("profile"``. This module
exists so a **second** paper-only strategy (the live signal desk,
:mod:`tbot.shadow_learning.compute.signal_desk`) asks the identical question through the
identical code, rather than a second, driftable copy of it -- "do not invent
a second, different way of asking the same question." A cross-check test,
``test_the_signal_desk_gate_agrees_with_the_drives_gate``, asserts the two
implementations can never disagree.
"""

from __future__ import annotations

from tbot.config import PROD

__all__ = ["real_money_refusal"]


def real_money_refusal(config: dict, *, venue_is_remote: bool | None) -> str | None:
    """``None`` when a paper-only strategy may act this cycle; else why not.

    Read off ``config`` exactly as :func:`tbot.shadow_learning.compute.opening_drive.read_drive`
    does -- never taken from a caller, so nothing can hand this a friendlier
    profile than the bot is actually running under.

    ``venue_is_remote`` is the backstop, not the primary question: ``True``
    when the desk's broker is on the far side of a network, ``False`` when the
    venue is this process, and ``None`` when this cycle has no reading of it at
    all. It only matters when dry run is off, because nothing fills in dry run
    and there is therefore nothing for it to be a reading of.
    """
    profile = str(config.get("profile", PROD)).strip().lower() or PROD
    if profile == PROD:
        return ("prod: this is a paper-only lab strategy with no measured "
                "edge, and it does not run where the operator's own money "
                "can move")
    if not bool(config.get("dry_run", True)) and venue_is_remote is None:
        return ("dry run is off and this cycle has no reading of where the "
                "desk's orders go, so it cannot be shown whose money is at "
                "risk")
    return None
