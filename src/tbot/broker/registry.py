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

*Arming is a host action.* `TBOT_VENUE`, the venue's arm key and
`TBOT_ALLOW_REAL_MONEY` are read from ``host_env`` -- the process environment as
it was before ``load_dotenv`` -- never from configuration and never from `.env`.
A value in a settings table is a value a deploy can carry to a machine that
never agreed to it, and this repo has already had a venue switch live in `.env`
while the process that mattered never saw it. Credentials, which are meant to
come from `.env`, are read from the merged ``env``.

*Nothing is silent.* A half-configured venue says so and returns `None` rather
than quietly falling back. *"A half-configured venue that quietly falls back to
the simulator is the same failure as a dashboard that looks fine while the feed
is dead: the operator believes one thing is happening and another is."*

*Added: real money is named as real money.* `Venue.real_money` is a property of
the row, not a comment. A venue that can lose actual money requires its own
second switch, `TBOT_ALLOW_REAL_MONEY`, because one typo in one variable should
never be the only thing between a paper account and a funded one.

*Added: no spelling of "nothing" reaches a venue.* An unset, empty, misspelled
or unknown `TBOT_VENUE` all produce the same answer -- `None`. So does a switch
written ``=0``, ``=false``, ``=no`` or ``=off``: a switch is on only when it
says 1, true or yes, the spelling `webull_armed` uses.

`None` means *no venue from this selection*, not *run the simulator*. What runs
instead is `app._desk_broker`'s decision, and it halts: trades execute only at
Webull paper, and no simulator is substituted for a venue -- the fallback that,
on 2026-09-22, "closed" six Webull calls with simulator fills.

---

**Status: registered but not yet wired.** `app.py` still calls `_live_broker`
directly. That change is deliberately separate, because a change to which broker
trades deserves its own regression run rather than riding along with this file.
Wiring it means three things, each pinned by a test here: pass the pre-dotenv
environment as ``host_env``, route ``None`` through `_desk_broker`, and replace
`test_the_registry_is_wired_somewhere_nobody_checked` with a test that the
wiring preserves every refusal.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from tbot.broker.base import Broker
from tbot.config import ConfigError, load_config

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
"""Which venue to trade at. Unset, empty or unknown all mean no venue; what
runs instead is `app._desk_broker`'s decision, never this module's."""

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
    be built is a venue that does not trade, and `app._desk_broker` decides
    what does. A venue that raises would take the process with it.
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


_ON = ("1", "true", "yes")
"""The one spelling of "on" for a host switch in this system.

`webull.webull_armed` and `data.sources` (``TBOT_ALLOW_YAHOO``) spell it exactly
this way, and `test_an_arm_switch_written_false_arms_the_venue` pins this file
to `webull_armed` for every spelling an operator might write.
"""

_WHAT_TRADES_INSTEAD = (
    "Nothing reaches a venue from this selection; the desk halts "
    "(`app._desk_broker`): trades execute only at Webull paper, and no other "
    "venue or simulator is used.")
"""Said at every refusal, in place of "the simulator trades".

That promise was the fallback `_desk_broker` was written to refuse: on
2026-09-22 a simulator substituted for an unarmed venue "closed" six Webull
calls with simulator fills. Once this module is wired, ``None`` goes through
`_desk_broker`, and a log line that promises the simulator sends the operator
looking for the wrong thing.

G-V1 (P8) went further than the book-held-at-a-venue case this used to name:
`_desk_broker` never hands a production process a simulator at all, so the
sentence no longer implies that a simulator might trade a book that is not
held at a venue.
"""


def _switched_on(env: Mapping[str, str], key: str) -> bool:
    """Is host switch ``key`` ON? ``=false`` is off, not "set".

    The registry once asked only whether the value was non-blank, so an operator
    who wrote ``TBOT_ALLOW_WEBULL=false`` to disarm the venue armed it, and
    ``TBOT_ALLOW_REAL_MONEY=0`` consented to real money. Anything that is not an
    explicit "on" is off: a switch that guards a venue fails closed.
    """
    return str(env.get(key, "") or "").strip().lower() in _ON


def _webull_sandbox(env: Mapping[str, str]) -> Broker | None:
    """Webull's paper venue. Real orders, simulated money.

    Imported inside the function: the SDK is an optional extra, and a host that
    has not asked for the venue must not need it installed to start the bot.
    """
    try:
        from tbot.broker.webull import (
            PAPER_ACCOUNT_ID_ENV,
            PAPER_APP_KEY_ENV,
            PAPER_APP_SECRET_ENV,
            PROTECTIVE_ORDERS_KEY,
            PROTECTIVE_VENUE_BUDGET_LIMIT_60S,
            WebullBroker,
            legacy_trading_env_names_present,
            protective_orders_armed,
            webull_credentials,
            webull_session_scoped_protective_coid_enabled,
            webull_true_leg_quantity_enabled,
        )
    except ImportError as exc:                       # pragma: no cover - env
        log.error("the Webull adapter cannot be imported (%s). %s", exc,
                  _WHAT_TRADES_INSTEAD)
        return None
    creds = webull_credentials(env)
    if creds is None:
        legacy = legacy_trading_env_names_present(env)
        legacy_note = (f" ({', '.join(legacy)} are set but ignored for "
                       f"trading -- only the _PAPER names arm this venue)"
                       if legacy else "")
        log.error("%s=webull, but %s, %s and %s are not all present.%s %s",
                  VENUE_KEY, PAPER_APP_KEY_ENV, PAPER_APP_SECRET_ENV,
                  PAPER_ACCOUNT_ID_ENV, legacy_note, _WHAT_TRADES_INSTEAD)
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
    #
    # **And it is parsed by the parser that publishes it.** This line once
    # accepted only 1/true/yes while `load_config` also accepts 'on', so
    # `=on` armed the config -- and `/api/protection` with it -- and not this
    # adapter: the 2026-09-21 shape again, by a different road. The live path
    # reads it as `protective_orders_armed(load_config(env))`; so does this.
    # A spelling `load_config` rejects stops the live process from starting
    # rather than guess on or off, and here it stops the venue being built.
    key = f"TBOT_{PROTECTIVE_ORDERS_KEY.upper()}"
    try:
        protective = protective_orders_armed(
            load_config({key: str(env.get(key, "") or "")}))
    except ConfigError as exc:
        log.error("%s=webull, but %s is not a boolean, and the standing sell "
                  "is not guessed on or off (%s). %s", VENUE_KEY, key, exc,
                  _WHAT_TRADES_INSTEAD)
        return None
    # `webull_true_leg_quantity` (DESIGN-exits-v2-prereqs §EXV-1.1): read off
    # the merged config, off by default, and off in practice today -- see
    # `webull_true_leg_quantity_enabled`'s own docstring for why `config.py`
    # cannot yet arm it (that key lands with exits v2 G-F) and why that is
    # exactly the requirement, not a gap: only an operator's hand, after
    # reading back a real 2-lot fill at the venue, may ever turn this on.
    #
    # Round 2 N1: `load_config(env)` here reads the *whole* merged
    # environment, unlike the scoped, single-key `load_config` just above it
    # for the protective switch. Any malformed `TBOT_*` variable anywhere in
    # `env` -- not only one this venue reads -- used to raise `ConfigError`
    # uncaught out of this function, into `broker_from_env`'s own blanket
    # `except Exception`, which names nothing beyond "venue selection
    # failed". Local, named refusal instead, exactly like the neighbouring
    # one: a config that will not parse refuses this venue with the variable
    # named, never an unnamed failure the operator has to go read a
    # traceback to place.
    #
    # `webull_session_scoped_protective_coid` (webull-2#8, CP1-3) is read off
    # the same merged config, in the same guarded read: it is a real
    # `config.DEFAULTS` key (default on), and before this line it was passed by
    # neither construction, so the fix for the reused protective
    # client_order_id could never take effect.
    try:
        merged = load_config(env)
        true_leg_quantity = webull_true_leg_quantity_enabled(merged)
        session_scoped_coid = webull_session_scoped_protective_coid_enabled(
            merged)
    except ConfigError as exc:
        log.error("%s=webull, but the merged environment does not parse as "
                  "config (%s), so webull_true_leg_quantity cannot be read "
                  "either. %s", VENUE_KEY, exc, _WHAT_TRADES_INSTEAD)
        return None
    try:
        return WebullBroker(
            **creds, protective_orders_enabled=protective,
            # Passed explicitly rather than left to the constructor's own
            # default (EX-B N4): this registry is what decides every other
            # construction argument, and the venue budget belongs beside
            # them rather than as an implicit fallback nothing here names.
            protective_venue_budget_limit_60s=PROTECTIVE_VENUE_BUDGET_LIMIT_60S,
            true_leg_quantity=true_leg_quantity,
            session_scoped_protective_coid=session_scoped_coid)
    except Exception as exc:
        log.error("the Webull adapter could not be constructed (%s: %s). %s",
                  type(exc).__name__, exc, _WHAT_TRADES_INSTEAD)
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
    """Venue names that can be selected. The simulator is not one of them:
    whether it runs when none is selected is `app._desk_broker`'s decision."""
    return sorted(VENUES)


def broker_from_env(env: Mapping[str, str], *,
                    host_env: Mapping[str, str]) -> Broker | None:
    """The venue this host asked for, or ``None`` -- no venue from here.

    ``None`` is the answer for every ambiguity -- unset, empty, unknown, not
    armed, half-credentialled, or a funded venue without explicit consent. There
    is no spelling of "nothing" that reaches a venue, and every refusal is
    logged with what was missing. ``None`` does **not** mean "run the
    simulator": the caller routes it through `app._desk_broker`, which halts
    rather than substitute a simulator for a book already held at a venue.

    **Two mappings, because they answer two different questions.** ``host_env``
    is the process environment *as it was before* ``load_dotenv`` -- the one
    `app._WEBULL_ARMED_AT_START` reads -- and only it can select a venue, arm it
    or consent to real money. ``env`` is the merged environment, where
    credentials and ordinary settings are meant to arrive from ``.env``; it is
    what the venue is built from. Reading the switches from ``env`` would arm
    the bot from the operator's ``.env``, which on this machine contains
    ``TBOT_ALLOW_WEBULL=1``. ``host_env`` has no default so that no caller can
    get this wrong by omission.

    Never raises. A venue that cannot be built is a venue that does not trade.
    """
    try:
        wanted = str(host_env.get(VENUE_KEY, "") or "").strip().lower()
        if not wanted or wanted == "simulator":
            return None

        venue = VENUES.get(wanted)
        if venue is None:
            log.error("%s=%r is not a venue this build can reach. Known: %s. "
                      "%s", VENUE_KEY, wanted,
                      ", ".join(registered()) or "none", _WHAT_TRADES_INSTEAD)
            return None

        if venue.arm_key and not _switched_on(host_env, venue.arm_key):
            log.error("%s=%s, but %s is not on (1, true or yes) for this host. "
                      "Arming a venue is a host decision, not a file's. %s",
                      VENUE_KEY, venue.name, venue.arm_key,
                      _WHAT_TRADES_INSTEAD)
            return None

        if venue.real_money and not _switched_on(host_env, REAL_MONEY_KEY):
            # Two switches, deliberately. Selecting a venue and consenting to
            # lose real money are different decisions -- and `=0` is a refusal.
            log.error("%s=%s can lose REAL MONEY and %s is not on (1, true or "
                      "yes). Refusing. %s", VENUE_KEY, venue.name,
                      REAL_MONEY_KEY, _WHAT_TRADES_INSTEAD)
            return None

        broker = venue.build(env)
        if broker is None:
            return None
        log.warning("venue %s is live%s: orders from this process reach it",
                    venue.name, " -- REAL MONEY" if venue.real_money else "")
        return broker
    except Exception:
        log.exception("venue selection failed. %s", _WHAT_TRADES_INSTEAD)
        return None
