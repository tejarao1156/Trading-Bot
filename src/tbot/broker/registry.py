"""Which venue trades, chosen by name, so a new broker is an adapter not an edit.

**The gap this closes.** `app._live_broker` is hardcoded to `WebullBroker`:
arming it is a host action and the credentials are checked, but the *class* is
fixed. Adding Interactive Brokers or any other venue meant editing the selection
logic itself, which is the thing that should never have to change.

Here a venue is a row. Adding one is: write the adapter, add the row. The
selection logic is closed to modification, and a venue that is not registered
cannot be reached however the environment is set.

---

**Every safety property of the old path is preserved, and two are added.**

*Arming is a host action.* `TBOT_VENUE` is read from the process environment, not
from configuration. A value in a settings table is a value a deploy can carry to
a machine that never agreed to it, and this repo has already had a venue switch
live in `.env` while the process that mattered never saw it.

*Nothing is silent.* A half-configured venue says so and returns `None` rather
than quietly falling back. *"A half-configured venue that quietly falls back to
the simulator is the same failure as a dashboard that looks fine while the feed
is dead: the operator believes one thing is happening and another is."*

*Added: real money is named as real money.* `Venue.real_money` is a property of
the row, not a comment. A venue that can lose actual money requires its own
second switch, `TBOT_ALLOW_REAL_MONEY`, because one typo in one variable should
never be the only thing between a paper account and a funded one.

*Added: the default is the simulator, always.* An unset, empty, misspelled or
unknown `TBOT_VENUE` all produce the same answer -- `None`, and the caller runs
the simulator. There is no spelling of "nothing" that reaches a venue.

---

**Status: registered but not yet wired.** `app.py` still calls `_live_broker`
directly. That one-line change is deliberately separate, because `app.py` is
being edited concurrently and because a change to which broker trades deserves
its own regression run rather than riding along with this file.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from tbot.broker.base import Broker

__all__ = [
    "REAL_MONEY_KEY",
    "VENUES",
    "VENUE_KEY",
    "Venue",
    "broker_from_env",
    "registered",
]

log = logging.getLogger(__name__)

VENUE_KEY = "TBOT_VENUE"
"""Which venue to trade at. Unset, empty or unknown all mean the simulator."""

REAL_MONEY_KEY = "TBOT_ALLOW_REAL_MONEY"
"""The second switch a funded venue needs, on top of its own arming key.

Deliberately separate from `TBOT_VENUE`. Selecting a venue and consenting to
lose real money are two different decisions and should take two deliberate acts;
one typo in one variable must never be the whole distance between a paper
account and a funded one.
"""


@dataclass(frozen=True, slots=True)
class Venue:
    """One tradeable venue: how to build it, and what it costs to be wrong."""

    name: str
    build: Callable[[Mapping[str, str]], Broker | None]
    """Construct the adapter, or return ``None`` having said why.

    Returning ``None`` rather than raising is the contract: a venue that cannot
    be built is a venue that does not trade, and the loop continues on the
    simulator. A venue that raises would take the process with it.
    """
    real_money: bool = False
    """Whether an order here can lose actual money.

    A property of the row, not a comment, because `broker_from_env` refuses to
    build one of these without `TBOT_ALLOW_REAL_MONEY`. Webull's SANDBOX is
    False; Webull production would be a separate row with this True, because
    production has no paper mode -- `api.webull.com` is real money and there is
    nothing to rehearse against.
    """
    arm_key: str | None = None
    """An additional host switch this venue requires, beyond `TBOT_VENUE`."""
    note: str = ""


def _webull_sandbox(env: Mapping[str, str]) -> Broker | None:
    """Webull's paper venue. Real orders, simulated money.

    Imported inside the function: the SDK is an optional extra, and a host that
    has not asked for the venue must not need it installed to start the bot.
    """
    try:
        from tbot.broker.webull import (
            PROTECTIVE_ORDERS_KEY,
            WebullBroker,
            webull_credentials,
        )
    except ImportError as exc:                       # pragma: no cover - env
        log.error("the Webull adapter cannot be imported (%s); the simulator "
                  "trades", exc)
        return None
    creds = webull_credentials(env)
    if creds is None:
        log.error("%s=webull, but WEBULL_APP_KEY, WEBULL_APP_SECRET and "
                  "WEBULL_ACCOUNT_ID are not all present. The simulator "
                  "trades; nothing reaches a venue.", VENUE_KEY)
        return None
    # **The standing-sell switch travels with the broker, or it does not
    # exist.** This factory has no config dict, so it reads the same key off
    # the environment that `config.load_config` maps it from -- `TBOT_` plus
    # the upper-cased key, exactly the mapping in `config.py`. Omitting it
    # leaves the adapter on its `False` default, and `protect()` then returns
    # NONE *without asking the venue* while `/api/protection` reports
    # `armed: true`. Measured on the live process 2026-09-21: 18 cycles, one
    # unprotected position, and no log line anywhere, because the disarmed
    # return is silent by design.
    protective = str(
        env.get(f"TBOT_{PROTECTIVE_ORDERS_KEY.upper()}", "")
    ).strip().lower() in ("1", "true", "yes")
    try:
        return WebullBroker(**creds, protective_orders_enabled=protective)
    except Exception as exc:
        log.error("the Webull adapter could not be constructed (%s: %s); the "
                  "simulator trades", type(exc).__name__, exc)
        return None


VENUES: dict[str, Venue] = {
    "webull": Venue(
        name="webull",
        build=_webull_sandbox,
        real_money=False,
        arm_key="TBOT_ALLOW_WEBULL",
        note="paper account at api.sandbox.webull.com; real orders, simulated money",
    ),
}
"""Every venue this bot can reach. Adding one is a row, not an edit.

**Not registered, and each for a stated reason rather than an oversight:**

* ``webull_production`` -- `api.webull.com` is REAL MONEY and has **no paper
  mode**; there is nothing to rehearse against. It would be its own row with
  ``real_money=True``. Not added until the readiness gate passes and a
  protective order has been placed and read back at a venue, neither of which is
  true today (see `docs/NOTE-live-trading-readiness.md`).
* ``ibkr`` -- a documented options API, technically the strongest choice, and it
  requires TWS or the Gateway to be running. That is an operational dependency
  this bot does not have; the adapter is easy, the daemon is the work.
* ``robinhood`` -- **no official options API**. Every route is an unofficial or
  reverse-engineered client, which is a terms-of-service question before it is
  an engineering one. This repository's rule: *"Terms of service are respected.
  Sources that prohibit automated access are disabled by default with the reason
  stated in code."*
"""


def registered() -> list[str]:
    """Venue names that can be selected. The simulator is not one of them: it is
    what runs when none is."""
    return sorted(VENUES)


def broker_from_env(env: Mapping[str, str]) -> Broker | None:
    """The venue this host asked for, or ``None`` to run the simulator.

    ``None`` is the answer for every ambiguity -- unset, empty, unknown, not
    armed, half-credentialled, or a funded venue without explicit consent. There
    is no spelling of "nothing" that reaches a venue, and every refusal is
    logged with what was missing.

    Never raises. A venue that cannot be built is a venue that does not trade.
    """
    try:
        wanted = str(env.get(VENUE_KEY, "") or "").strip().lower()
        if not wanted or wanted == "simulator":
            return None

        venue = VENUES.get(wanted)
        if venue is None:
            log.error("%s=%r is not a venue this build can reach. Known: %s. "
                      "The simulator trades.", VENUE_KEY, wanted,
                      ", ".join(registered()) or "none")
            return None

        if venue.arm_key and not str(env.get(venue.arm_key, "") or "").strip():
            log.error("%s=%s, but %s is not set on this host. Arming a venue is "
                      "a host decision, not a file's. The simulator trades.",
                      VENUE_KEY, venue.name, venue.arm_key)
            return None

        if venue.real_money and not str(
                env.get(REAL_MONEY_KEY, "") or "").strip():
            # Two switches, deliberately. Selecting a venue and consenting to
            # lose real money are different decisions.
            log.error("%s=%s can lose REAL MONEY and %s is not set. Refusing. "
                      "The simulator trades.", VENUE_KEY, venue.name,
                      REAL_MONEY_KEY)
            return None

        broker = venue.build(env)
        if broker is None:
            return None
        log.warning("venue %s is live%s: orders from this process reach it",
                    venue.name, " -- REAL MONEY" if venue.real_money else "")
        return broker
    except Exception:
        log.exception("venue selection failed; the simulator trades")
        return None
