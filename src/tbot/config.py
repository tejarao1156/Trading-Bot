"""Configuration with a single env-override table and loud coercion.

Design follows TradingAgents (``default_config.py:10-69``): one table maps
environment variables to config keys, coercion is driven by the *type of the
existing default*, and an invalid value raises rather than silently falling back.
A silent fallback in a trading system means running with settings the operator
did not intend, which is the failure mode this guards against.

Empty strings are ignored, because an unset variable in a ``.env`` file arrives
as ``""`` and must not clobber a default.

A value that *parses* and means nothing -- ``nan``, a negative count, a zero
cadence, ``csh`` for an account type, ``3pm`` for a clock time -- is a second
class, and it does **not** raise. :func:`load_config` runs at boot, in the
dashboard and inside default factories, and a raise added there is a launchd
restart loop for as long as the ``.env`` is wrong. Such a value is refused at
ERROR naming the variable, and whichever reading is TIGHTER stands in its
place: usually the shipped default, the stricter ``cash`` for an account type,
and for a negative limit the negative itself, which refuses every trade that
limit governs. See :func:`_refuse_meaningless` and :data:`_CEILINGS`.
"""

from __future__ import annotations

import logging
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

log = logging.getLogger(__name__)

__all__ = [
    "DEFAULTS",
    "DRIVE_PROD_FLOORS",
    "DRIVE_REFIRE_GAP_PROD",
    "DRIVE_TRIGGER_PROD",
    "DRIVE_TRIGGER_RANGES",
    "DRIVE_TRIGGER_ROLLBACK",
    "DYN_LITE_RANGES",
    "EARNINGS_BLACKOUT_MODES",
    "ENTRY_DECAY_PROD_HOURS",
    "ENTRY_DECAY_RANGES",
    "ENTRY_DECAY_ROLLBACK",
    "ENV_OVERRIDES",
    "EXIT_FILL_PINNED",
    "EXIT_FILL_RANGES",
    "EXIT_FILL_ROLLBACK",
    "GIVEBACK_RANGES",
    "HELD_READ_KEEP_TRYING_PINNED",
    "HELD_READ_KEEP_TRYING_ROLLBACK",
    "HELD_READ_MODES",
    "HELD_READ_PINNED",
    "HELD_READ_ROLLBACK",
    "HELD_WATCH_ACT_REFUSAL",
    "HELD_WATCH_MODES",
    "HELD_WATCH_RANGES",
    "HELD_WATCH_ROLLBACK",
    "LEARNING_ARCHIVE_ROLLBACK",
    "LONG_TERM_ENTRY_GATES",
    "LONG_TERM_ENTRY_READ_MODES",
    "LONG_TERM_ENTRY_READ_PINNED",
    "LONG_TERM_ENTRY_READ_ROLLBACK",
    "LONG_TERM_ENTRY_RECORD_ROLLBACK",
    "LONG_TERM_FIRST_ENTRY_ROLLBACK",
    "LONG_TERM_GATE_FIRST_PINNED",
    "LONG_TERM_GATE_FIRST_ROLLBACK",
    "LONG_TERM_ONE_SIDE_PINNED",
    "LONG_TERM_ONE_SIDE_ROLLBACK",
    "LONG_TERM_PINNED",
    "LONG_TERM_PROFIT_FLOOR_PAUSE_PINNED",
    "LONG_TERM_PROFIT_FLOOR_PAUSE_ROLLBACK",
    "LONG_TERM_PROFIT_FLOOR_PINNED",
    "LONG_TERM_PROFIT_FLOOR_ROLLBACK",
    "LONG_TERM_R17_SPAN_LIFT_PINNED",
    "LONG_TERM_R17_SPAN_LIFT_ROLLBACK",
    "LONG_TERM_RANGES",
    "LONG_TERM_ROLLBACK",
    "LONG_TERM_SAME_DAY_PINNED",
    "LONG_TERM_SAME_DAY_ROLLBACK",
    "LONG_TERM_SESSION_END_STALE_PINNED",
    "LONG_TERM_SESSION_END_STALE_ROLLBACK",
    "LONG_TERM_STOP_SECOND_READING_PINNED",
    "LONG_TERM_STOP_SECOND_READING_ROLLBACK",
    "MACD_RSI_PINNED",
    "MACD_RSI_RANGES",
    "MACD_RSI_ROLLBACK",
    "MACD_RSI_WATCH_PINNED",
    "MACD_RSI_WATCH_RANGES",
    "MACD_RSI_WATCH_ROLLBACK",
    "MANUAL_CLOSE_FAST_LANE_PINNED",
    "MANUAL_CLOSE_FAST_LANE_ROLLBACK",
    "MANUAL_CLOSE_PINNED",
    "MANUAL_CLOSE_ROLLBACK",
    "NAN_REFUSED_DOWNSTREAM",
    "OPENING_DRIVE_EARN_BACK_PINNED",
    "PAPER",
    "PAPER_FRICTION_BUDGET_PINNED",
    "PAPER_FRICTION_BUDGET_ROLLBACK",
    "PAPER_LOSS_HALTS_PINNED",
    "PAPER_LOSS_HALTS_ROLLBACK",
    "PREVIOUS_CAPS",
    "PROD",
    "PROD_CEILINGS",
    "PROD_FLOORS",
    "PROD_HELD_WATCH",
    "PROD_PINNED",
    "PROFIT_TURN_ROLLBACK",
    "PROPOSER_TIER_MODES",
    "QUICK_PROFIT_RANGES",
    "QUICK_PROFIT_ROLLBACK",
    "R17_PINNED",
    "R17_ROLLBACK",
    "REAL_MONEY_VENUES",
    "RETIRED_MARKET_KEYS",
    "RETIRED_MODEL_KEYS",
    "RULE_LOOP_PINNED",
    "RULE_LOOP_ROLLBACK",
    "RULE_LOOP_SWITCHES",
    "RULE_PROMOTION_GATE_PINNED",
    "RULE_PROMOTION_GATE_ROLLBACK",
    "SHADOW_ARMS_ROLLBACK",
    "SHADOW_AUTO_PROMOTION_PINNED",
    "SHADOW_AUTO_PROMOTION_ROLLBACK",
    "SIGNAL_DESK_SHADOW_BAR_PINNED",
    "SIGNAL_DESK_SHADOW_BAR_ROLLBACK",
    "TREND_MODES",
    "TREND_ROLLBACK",
    "ZERO_MEANS_TSLA_DIAL",
    "AutoPromotedRow",
    "ConfigError",
    "active_profile",
    "auto_promoted_rows",
    "enforce_profile",
    "env_set_keys",
    "held_keep_trying_on",
    "load_config",
    "local_database_path",
    "paper_loss_halts_off",
    "paper_r7_off",
    "real_money_venues",
    "standing_rollback_rows",
]

PAPER = "paper"
PROD = "prod"

REAL_MONEY_VENUES: dict[str, tuple[str, ...]] = {
    "robinhood": ("HOOD_", "ROBINHOOD_"),
    "ibkr": ("IBKR_", "IB_GATEWAY_"),
}
"""Venues where a fill spends the operator's own money, by env-var prefix.

Webull is deliberately **not** here. Its account is a sandbox
(`api.sandbox.webull.com`), and production Webull reaches only the quotes host
through a class with no ``submit``; both facts are asserted by test. A venue
belongs in this table the moment a fill on it can lose real money, and adding
one is the whole of the work -- everything below keys off this.
"""


class ConfigError(ValueError):
    """Raised when an environment value cannot be coerced to the expected type."""


# --------------------------------------------------------------------------
# Defaults. Every value the system reads lives here, so a grep finds it.
# Values marked (PRD 7.2) are measured, not chosen — see docs/PRD.md.
# --------------------------------------------------------------------------
DEFAULTS: dict[str, Any] = {
    # --- instrument and account ---
    "symbol": "TSLA",
    # --- which objective function is in force ---
    #
    # `paper` or `prod`. The two are not the same product and never were. Paper
    # is here to LEARN, so it wants observations: the operator's instruction was
    # "we are afford to lose as much money we want but in that we have to learn
    # to make money". Prod is here to KEEP THE MONEY, where the instruction was
    # the opposite -- "making money is most imp part not losing". One set of
    # numbers cannot serve both, and pretending it can is how a learning setting
    # reaches real money.
    #
    # Set it with `TBOT_PROFILE` in `.env` like any other key. Two things make
    # it different from the rest:
    #
    #   * A real-money venue OVERRIDES it. Credentials for anything in
    #     `REAL_MONEY_VENUES` force prod whatever this says, because the
    #     dangerous direction is not "prod by mistake" -- that is merely tighter
    #     -- it is real money running under learning-phase limits.
    #   * Prod may only TIGHTEN. `PROD_CEILINGS` is applied as a clamp after the
    #     environment, so a stricter explicit value is kept and a looser one is
    #     refused and logged. Prod cannot be widened by a typo.
    #
    # Documented in a comment and not a string, because a `"""..."""` here is
    # concatenated with the next line's key by Python's implicit string joining
    # and becomes a dict KEY -- which silently ate `capital`, the float itself,
    # with no syntax error and nothing raised. See
    # `test_defaults_still_has_every_key_the_bot_sizes_off`.
    "profile": PAPER,
    "capital": 1000.0,   # operator, 2026-09-15: the float is $1,000
    # Half the float, and the halt is cumulative rather than daily: it measures
    # `float_equity` against the float itself, persists across days and across
    # restarts, and is lifted only by an operator running
    # `python -m tbot.risk.drawdown --clear`. $500 x (1 - 0.50) = $250, which is
    # one whole position at the per-position cap, lost completely.
    #
    # It is the number the operator chose, and the reason it is not lower is
    # arithmetic: with one concurrent position at $250, any fraction above 0.50
    # could be reached by a single trade going to zero, and a halt a single
    # ordinary loser can trip is not a halt, it is a one-trade-a-day rule
    # wearing one. Any fraction below 0.50 cannot be reached by one trade at
    # all, so the first thing it stops is the second trade.
    #
    # Read by `tbot.risk.drawdown.float_state`. Zero disables it, which is the
    # one reading of "no limit" that cannot be confused with "halt immediately";
    # a guard test fails if the default ever becomes zero.
    "drawdown_halt_fraction": 0.80,
    "account_type": "margin",           # "margin" | "cash"
    "day_trade_policy": "intraday_margin",  # intraday_margin | legacy_pdt | cash_account
    # --- position sizing ---
    # Every figure in this block is set by the $500 float above, and the history
    # underneath each is kept because it records what a larger account bought
    # and therefore what this one gives up.
    #
    # Operator's stated limits (2026-09-04): $500 of capital deployed per day,
    # at most 30 trades. The per-contract cap was $150 and the operator raised it
    # to $400 on 2026-09-07; the change had not been applied.
    #
    # Raised to $800 on 2026-09-08, on a measurement that reframed which
    # cost actually matters. Friction was assumed to be the dominant term; it is
    # not. Measured on the live chain over contracts with volume, 7-45 days out,
    # |delta| 0.15-0.60, above the premium floor:
    #
    #     budget   candidates   spread   theta/day   theta $/day   spread $ RT
    #      $400        25        2.8%      8.61%       $26.27         $8.59
    #      $800        75        2.4%      5.54%       $26.03        $11.06
    #
    # A day of decay costs three times the entire round trip. Dollar decay is
    # near constant across budgets, so a larger budget does not spend more on
    # theta -- it buys a bigger base for the same decay, which is what halves the
    # rate. It also triples the candidate set from 25 to 75, and a universe of 25
    # is too thin to rank anything meaningfully.
    #
    # $800 was 16% of a $5,000 account, inside the 25% per-position cap, and it
    # ran in learning mode where no money was at risk. Two implications followed
    # and are still not resolved: the hold length matters more than the spread
    # (at 8.61% a day, holding overnight costs more than eight round trips), and
    # the exit rules were derived for a cheaper, shorter-dated book. At $250 the
    # affordable book is shorter-dated again, which moves the second of those
    # back toward the book the exit rules were written for and the first of them
    # further out of reach -- neither has been re-measured at this size.
    #
    # It is not a cosmetic loosening. At $150 the affordable universe is almost
    # entirely short-dated -- the contracts that decay fastest -- and the exit
    # rules were derived for those. At $400 the reachable set includes 22-45 day
    # contracts whose target move is far harder inside the same two-hour hold:
    # +50% needs 0.94 sigma on a 2-day contract and 2.02 sigma on a 25-day one,
    # which is 34.7% against 4.3%. The cap and the hold are coupled, and raising
    # one without the other makes the target roughly eight times harder to hit.
    # Flagged here rather than silently adjusted, because the right hold length
    # is a measurement this run has not made yet.
    # The daily budget and the per-contract cap are coupled and were once left
    # contradicting each other. A $500 daily budget with an $800 contract cap
    # means no trade at the cap can ever be placed: R16 checks both, and the
    # first contract exhausts a budget it was individually allowed to exceed.
    # Measured on the live chain, that alone rejected 14 of 27 candidates.
    #
    # $500 is two contracts at the $250 cap, which is what "at most two
    # concurrent positions" already implies is acceptable. A test fails if the
    # daily budget ever drops below the per-contract cap again, because the
    # inconsistency is silent: it looks like the bot is being disciplined and it
    # is being prevented.
    # $450, and it is the largest number the other limits leave available.
    #
    # Two constraints bracket it and both are enforced by tests in
    # `tests/test_config.py`:
    #
    #   floor    >= max_cost_per_contract, or no trade at the per-contract cap
    #            could ever be placed: R16 checks both, and the first contract
    #            would exhaust a budget it was individually allowed to reach.
    #            That pair was left contradicting itself once before and
    #            rejected 14 of 27 live candidates in silence. $450 >= $250.
    #
    #   ceiling  daily_trading_budget * max_spread_fraction is the most a fully
    #            compliant day can cost in friction, exactly: R3 refuses a
    #            bid-ask above `max_spread_fraction` of mid and a round trip
    #            costs one full spread. That ceiling must stay strictly under
    #            R7's budget of `capital * daily_friction_budget_fraction`, or
    #            R7 fires on the last trade of precisely the day the other rules
    #            allow -- silently, looking like discipline. At a $500 float the
    #            friction budget is $25, so the budget must be under $500.
    #
    # $450 x 5% = $22.50 against a $25.00 friction budget: 11% of headroom,
    # which is the same ratio the $1,000 book had ($45 against $50). $500 would
    # make the two exactly equal, which is the contradiction itself.
    # FRIDAY-MODE (the operator, 19 Oct 2026, paper money): 900 -> 1500, to match the per-contract
    # cap below -- one $1,500 contract would otherwise exhaust a $900 day in R16 ("would spend
    # $1,500 today, over the $900"), and a test fails if the budget is ever below the cap. One new
    # trade a day (`max_trades_per_day` 1) means no more is needed, and the budget is the only
    # dollar cap on a day's total, so it is NOT raised above the cap. A prod profile keeps 900
    # (`PROD_CEILINGS`, from `PRE_FRIDAY`). A settings row of 900 outranks this value: the boot
    # names it (`tbot.risk.cost_gate.FRIDAY_KEYS`); docs/friday-mode.md has the deployment order.
    "daily_trading_budget": 1500.0,
    # Operator, 2026-09-17: "Max 20 trades." Previously 500, which was no
    # practical limit at all -- nothing in this bot's history has come close to
    # it, so it never refused anything. R16 (risk/rules.py) is the enforcement:
    # a request that would make trades_today reach 20 is refused before it
    # reaches the venue, whatever strategy proposed it. Independent of, and
    # no looser than, the drive's own opening_drive_max_fires_per_day (8 then,
    # 15 since 2026-10-13) and the
    # dollar ceilings (max_total_exposure_fraction, daily_trading_budget) --
    # a count cap, a dollar cap and a per-strategy cap are three different
    # questions and none of them makes the other two redundant.
    #
    # 2026-10-13, operator: "Max trades per day make it 15". 20 -> 15, on every
    # profile (a lower count is the safe direction, so prod needs no ceiling and
    # simply takes the lower number; the real desk's first five sessions are held
    # to 2 a day by `money.first_sessions_clamp` regardless). **What it will do,
    # measured, and what it will not:** R7's budget is 5% of the base, $17.24 on
    # the $344.88 trading base, and a round trip at the cost gate's $3.00
    # ceiling uses $3.00 of it, so the friction budget binds at about 5 to 6
    # trades -- well before 15. This count is the backstop for a day of cheap
    # round trips, not the thing that limits an ordinary day.
    #
    # A settings row seeded from the old default (20) OUTRANKS this value, and
    # `ConfigTable.seed` writes rows ON CONFLICT DO NOTHING, so the live table almost
    # certainly holds it. The boot names it (`tbot.risk.cost_gate.CAP_KEYS`);
    # deployment order is in CLAUDE.md section 4 and docs/gaps.md section 13.
    # FRIDAY-MODE (the operator, 19 Oct 2026): "max 1 new trade per day". 15 -> 1, the whole bot:
    # R16 is the one account-wide counter (it counts FILLED entries, is re-seeded from the ledger
    # after a restart, and never counts an exit), so the drive, MACD/RSI, the signal desk and the
    # news path shared the one trade. REVERTED, the operator, 27 Oct 2026: "if you make $10 trades
    # per day, we'll make $120"; "try multiple different strategies at a time". A whole-bot cap of
    # one trade a day directly contradicted that, so 1 -> 15, back to the 13 Oct 2026 value, and
    # this key leaves `PRE_FRIDAY` (it is CURRENT again, not a thing to roll back to). The two
    # fire caps below move with it, for the same reason they were coupled on 19 Oct ("a fire cap
    # above the day's trade cap is unreachable, so they drop it together"). A stale row seeded at
    # 1 is now the thing to clear; `tbot.risk.cost_gate.CAP_KEYS` names a row of the OLDER default
    # (20) as before, unchanged by this revert.
    "max_trades_per_day": 15,
    # $250: the per-position limit exactly, so the cap and the fraction agree
    # rather than one quietly making the other unreachable.
    # `capital x max_position_fraction` = $500 x 0.50 = $250, and
    # `config_table.BOUNDS` caps `max_position_fraction` at 0.50 -- no position
    # over half the account -- so $250 is the most a $500 float can put into one
    # trade under any setting a row could ask for.
    #
    # Unchanged in dollars from the $1,000 book, where it was $250 at a 25%
    # cap. The measured universe is therefore unchanged too: 101 affordable
    # contracts through the liquidity gate and 47 in the delta band on the live
    # chain 2026-09-14, with the highest reachable |delta| 0.356.
    # FRIDAY-MODE (the operator, 19 Oct 2026, paper money): 250 -> 1500, "per-trade limit up to
    # $1,500". **Not a capability on its own, and said so:** R6 refused every contract above
    # about $500 at a flat $12 tier (0 of 350,573 recorded Webull rows), so this number only
    # means something together with `quick_profit_fraction` below, which scales the gate. R2's cap
    # is `min(base x max_position_fraction, this)`: at the declared $1,000 capital the drive's
    # budget is 0.40 x 1,000 = $400 until the deposit is on the book (`lab_budget` reads the float
    # in force, FRIDAY-MODE item 4). A prod profile keeps 250 (`PROD_CEILINGS`). A row of 250
    # outranks this; the boot names it. Rollback: set `max_cost_per_contract` 250.
    "max_cost_per_contract": 1500.0,
    # 2026-10-13, operator: "you can increase the buying cap". 0.25 -> 0.40, on
    # PAPER money only: `PROD_CEILINGS` holds a prod profile (and any real-money
    # venue's credentials, which force prod) at the previous 0.25, so the real
    # desk's size is exactly what it was. **What it is worth, measured:** R2's cap
    # is `min(base x fraction, max_cost_per_contract)`, and the operator's
    # trading base on 13 Oct 2026 is $344.88 (the capital ledger, not `capital`
    # below), so the per-position cap moves from $86.22 to $137.95 -- the
    # fraction, not the $250 contract ceiling, is what binds on this account. The
    # identity this comment used to state ("the cap and the fraction agree") no
    # longer holds on paper at the configured $1,000 capital ($400 against $250),
    # by decision: at that float the $250 contract ceiling is the tighter of the
    # two, and R2 takes the lesser. A larger position is a larger loss on the
    # same stop (-50% of a $138 position is $69, 20% of the base); the
    # kill switch and the drawdown halt are sized on the float and are unchanged.
    #
    # Same stale-row hazard as the count above: a row of 0.25 outranks this.
    "max_position_fraction": 0.40,
    # Four on paper, one in prod. The operator's instruction, 2026-09-16:
    # "dont have to be 1 trade. We can do multiple trades. With max of $1000."
    #
    # Four is the float divided by the per-position cap: 4 x $250 = $1,000
    # exactly, against `max_total_exposure_fraction` of 1.00 below. The old rule
    # still holds -- a slot that can only ever produce a rejection is not a
    # limit -- and at these numbers the fourth slot is fully fundable, so it is
    # a real slot rather than a decorative one. A fifth would ask $1,250 against
    # a $1,000 ceiling and would be the decoration.
    #
    # The history is kept because it is the arithmetic, not the taste, that
    # moved: one was correct at a $500 float with a 60% ceiling ($300, so a
    # second position at the cap asked $500 and R15 refused it); two was correct
    # the moment the float doubled to $1,000 with that same 60% ceiling ($600);
    # four is correct once the ceiling itself goes to 100% at the operator's
    # instruction.
    #
    # **What this gives up is stated rather than hidden.** At four positions the
    # book can be 100% committed with no cash buffer, and CLAUDE.md's own
    # warning is about exactly this shape: "four positions each inside the 25%
    # per-position cap together committed 88% of the account". The difference is
    # that it is now chosen and bounded rather than discovered -- the drawdown
    # halt at 80% of float and the daily kill switch at 50% both fire long
    # before a fully committed book could be lost, and paper is buying
    # observations with money the operator has said it can lose. Prod clamps
    # this to one, where that trade is not on offer.
    # Five on paper, one in prod. Operator, 2026-09-17: "max parallel trades can
    # be 5."
    #
    # The standing rule -- a slot that can only ever produce a rejection is not
    # a limit -- is now checked against the RECORDED book rather than against
    # the cap, because the cap turned out to be the wrong yardstick. Measured on
    # the option book recorded 2026-09-17, 276 contracts affordable under the
    # $250 cap with dte>=1 and a two-sided market:
    #
    #     p10 $29    p25 $48    p50 $83    p75 $140    p90 $196
    #
    # Five at the median is $415 against a $950 ceiling; today's actual trade
    # cost $82. So a fifth slot is comfortably fundable at real prices. It is
    # NOT fundable at the $250 cap -- but neither is the fourth (4 x $250 =
    # $1,000 > $950), which is the point: `max_total_exposure_fraction` is the
    # binding control on the book as a whole, and the slot count only says how
    # many separate ideas may be open at once. That is the right way round.
    "max_concurrent_positions": 5,
    # As close to the whole float as the engine's own rail allows, at the
    # operator's instruction of 2026-09-16: "max of $1000". 0.95 x $1,000 =
    # $950, across up to 4 positions.
    #
    # **Not 1.00, and the missing 5% is not timidity.** `config_table.BOUNDS`
    # caps this key at 0.95 and the reason is arithmetic: fees are debited from
    # cash on every fill, so a book with 100% of the float in options has no
    # cash to pay its own costs and the next commission takes it negative. The
    # 5% held back is $50, which is exactly `daily_friction_budget_fraction` --
    # the most the day is allowed to spend on friction. The float can always
    # pay for its own trading.
    #
    # This key exists because of a measured need and that need has not gone
    # away: four positions each inside the 25% per-position cap together
    # committed 88% of the account, and a per-position limit says nothing about
    # the portfolio. What has changed is the answer, not the question -- the
    # ceiling is now set deliberately at the float rather than left at a
    # fraction of it, so the portfolio limit and the mandate are the same
    # number and neither can quietly exceed the other.
    #
    # It is the ONE cap that still binds the book as a whole. With it at 1.00
    # the protection against a total loss is no longer "not all the money is
    # deployed" but the two halts: `drawdown_halt_fraction` at 80% of float and
    # `kill_switch_daily_loss_fraction` at 50% in a day. Prod clamps this back
    # to 0.60, because "we can't afford to lose money" and a fully committed
    # book is the opposite of that.
    "max_total_exposure_fraction": 0.95,
    # --- liquidity gate (PRD 7.2 R3) ---
    # $0.50. The floor was only ever a proxy for "cheap options have terrible
    # spreads", and max_spread_fraction measures that directly. With the
    # operator's $150 per-contract cap a $2.00 floor left ZERO tradeable
    # contracts. Measured at $0.50: 39 contracts survive with a 3.4% median
    # spread and $4 round-trip friction, which is 8% of a $50 target and inside
    # the 10% rule. Below $0.25 the median spread is 100% of mid, which the
    # spread filter rejects anyway.
    "min_premium": 0.50,
    "max_spread_fraction": 0.05,
    "min_open_interest": 200,
    # --- instrument selection (PRD 7.2 R4/R5) ---
    # A $150 cap can only reach far out of the money: the highest delta
    # affordable on the live chain was 0.12. The band is widened to match,
    # because a rule that excludes everything affordable is not a rule, it is a
    # halt. Low delta means low probability per trade, which is a real cost of
    # the $150 limit and is stated rather than hidden.
    "single_leg_delta_min": 0.08,
    "single_leg_delta_max": 0.65,
    "spread_width_min": 15.0,
    "spread_width_max": 30.0,
    # The days-to-expiry ceiling on the candidate universe: the proposer ranks
    # only contracts expiring within this many days, and the dashboard's
    # candidate table shows the same window. Declared here because app.py was
    # already reading it. ENV_OVERRIDES is built from these keys, so while the
    # key was missing TBOT_MAX_DTE mapped to nothing and was dropped without a
    # word, which left 45 as a ceiling no operator could move.
    # FRIDAY-MODE (the operator, 19 Oct 2026, paper money): "expiries up to 90 days", 45 -> 90.
    # Three more things move with it and are NOT the same key: the chain fetch's warm band
    # (`chain_warm_max_dte`; the hot band stays 45), the recorder's band (`option_book_max_dte`)
    # and the volatility surface's window (`volatility.reading_dte`, which now follows this value;
    # until 19 Oct an expiry past 45 days had no reading and passed the rich-expiry skip as "not
    # rich"). A prod profile keeps 45 (`PROD_CEILINGS`). Rollback: set `max_dte` 45.
    "max_dte": 90,
    # The chain builder's WARM band, in days to expiry (FRIDAY-MODE item 5). Until 19 Oct 2026 it
    # was a literal 60 in `SelectionBand` and `app.py` passed no band, so `max_dte` never moved
    # the fetch. The HOT band stays 45 (a hot request is one of the ~24 a cycle; warm-only to 90
    # adds none, and the live scan is already near its 9.0 s budget). Warm rows are minutes old
    # (median 183 s on 19 Oct). Paper 90; prod keeps 60 (`PROD_CEILINGS`). Rollback: set 60.
    "chain_warm_max_dte": 90,
    # --- profit target and cost budget (PRD 7.2 R6/R7) ---
    #
    # QUICK-PROFIT: the operator's override of the cost gate and the exit ladder,
    # 2026-10-05, on this PAPER account (CLAUDE.md section 4 records it and the way
    # back). Four values, one decision:
    #
    #   target_friction_multiple  10.0 -> 4.0. R6 refuses a trade whose friction is
    #       more than 1/4 of its target instead of 1/10. Lowering it ALONE guts the
    #       gate (every producer states the target as friction x this multiple, so R6
    #       compares a number with itself); what keeps it a gate is the quick-profit
    #       tier below, which R6 takes as a term: friction above $3.00 is refused.
    #   quick_profit_enabled      the new exit tier, ON. A long lot whose BID is
    #       `quick_profit_dollars` above the price paid is sold instead of waiting for
    #       +50% or the clock. False restores the old ladder exactly.
    #   quick_profit_dollars      12.0, dollars PER CONTRACT (bid minus price paid).
    #   max_hold_hours            2.0 -> 1.0, trading hours; the ladder's TIME rung. A
    #       hold LIMIT, not a hard one-hour cap: a position the underlying is trending
    #       with is still carried past it to `ExitRules.max_hold_hours_ceiling` (4.0), as
    #       before. That ceiling is not one of these four keys; a hard hour would need it
    #       set equal to this.
    #
    # Chosen on paper money after the 49-trade record in
    # docs/audit/research/entry-timing.md (5 of 49 reached +50%; 22 two-hour time exits
    # lost $16.43 each). A hypothesis acted on by decision, not a finding: the in-sample
    # evidence is five independent windows.
    #
    # PAPER ONLY, AND ENFORCED (QUICK-PROFIT-2, F7): a prod profile -- or any real-money
    # venue's credentials, which force prod -- runs `target_friction_multiple` at 10 or
    # more, `quick_profit_enabled` off and `max_hold_hours` 2, whatever the environment or a
    # settings row says (`PROD_FLOORS`, `PROD_PINNED`, applied after both). All three
    # numbers are bounded for an environment line exactly as for a row
    # (`QUICK_PROFIT_RANGES`).
    #
    # The effective friction ceiling these make -- quick_profit_dollars over the multiple,
    # $3.00 shipped -- is logged at every boot with the SOURCE (default, settings row,
    # environment) of each value, and an ERROR below $2.00 (`tbot.risk.cost_gate`).
    #
    # Rollback, no deploy needed: SET settings rows `quick_profit_enabled` false,
    # `target_friction_multiple` 10, `max_hold_hours` 2 (or the TBOT_* variables), then a
    # restart. They are rows to keep, not rows to clear: these defaults ARE the override, so
    # deleting a rollback row re-seeds it (`config_sync` leaves them and names every key it
    # would clear). DEPLOYMENT ORDER: a row ALREADY IN the settings table for
    # `target_friction_multiple` (seeded at 10.0) outranks this default and under the $12
    # tier gives a $1.20 ceiling. Merge, clear that row BY NAME
    # (`python -m tbot.storage.config_sync --apply target_friction_multiple`), then start the
    # new process.
    "target_friction_multiple": 4.0,
    "quick_profit_enabled": True,
    "quick_profit_dollars": 12.0,
    # FRIDAY-MODE (the operator, 19 Oct 2026, paper money): "Take-profit scales with price". A
    # lot's take-profit is `max(quick_profit_dollars, quick_profit_fraction x price paid x 100)`
    # dollars a contract (`tbot.risk.exits.quick_profit_target`): a $1,500 contract sells at +$60,
    # a contract under $300 keeps the $12. The exit ladder AND the cost gate call that one
    # function, so R6 compares the figure the exit sells at. At 0.04 the gate's friction ceiling
    # for a $15.00 contract is $60 / 4 = $15.00, against $3.00 at the flat tier. **A hypothesis
    # acted on by decision, not a finding:** the 49-trade record that chose $12 was on cheap
    # contracts; the hit rate of a 4% target on a $1,500 contract is unmeasured, and the
    # repository's evidence on long-dated contracts is negative (M5, credence 0.5%). Bounds 0 to
    # 0.10; 0 is the pre-Friday tier. A prod profile is pinned to 0 (`PROD_PINNED`). Rollback: set
    # `quick_profit_fraction` 0.
    "quick_profit_fraction": 0.04,
    "max_hold_hours": 1.0,
    # A contract sold for a quick profit is not bought straight back for this many trading
    # minutes (QUICK-PROFIT-2, F10). A loss has had a cooling-off since the first week; a
    # profitable close had none, and exits run before entries inside one tick, so the desk
    # sold at the bid and bought the same contract at the ask in the same tick, paying the
    # spread again for one thesis. Same session only, like the loss rule. Bounded 5 to 120 in
    # `config.QUICK_PROFIT_RANGES`: a row cannot switch it off (the tier has its own switch).
    "reentry_after_profit_cooloff_minutes": 15.0,
    # --- the entry decay horizon (DECAY-HORIZON, 13 Oct 2026) ---
    #
    # The hold, in trading hours, that the two ENTRY-side decay filters price a contract
    # against: the opening drive's `select_contract` and the signal desk's candidate
    # universe refuse a contract that decays faster than
    # `theta_budget (0.20) x 6.5 session hours / entry_decay_horizon_hours` of its premium a
    # day. 2.0 (the old pinned horizon) is 65% a day; 1.0 is 130% a day.
    #
    # The operator, 13 Oct 2026, answering the diagnosis that the drive bought nothing from
    # 09:31 to 10:14: "Even short trades with profits are good". The funnel
    # (docs/audit/research/live-no-contract-2026-10-13.md): the cap, the rich-expiry skip and
    # this ceiling together left no contract; 0 of 84 affordable 14 Oct call observations sat
    # under 65% a day, and with the ceiling at 100% a pick existed on 41 of 44 recorded books.
    # The ladder's real hold limit has been one hour since 5 Oct and its +$12 tier has a median
    # first touch of 11 to 12 minutes, so a two-hour decay horizon no longer described the trade
    # the bot makes.
    #
    # **What this does NOT claim.** Admitting these contracts is a decision to take short
    # trades, not a measured edge: on the 22 live lots the QUICK-PROFIT ladder replays at -$167
    # (-$7.57 a lot, 9 winners of 22), and the repository's own tape put 1-DTE expectancy at
    # -$7.75 a trade against -$0.56 at 6-8 DTE (seven of nine real entries had been struck at
    # 95-97% a day). That was measured on a two-hour hold; a one-hour hold on these contracts
    # has not been measured forward. A hypothesis acted on by decision, paper money only.
    #
    # **A NEW key on purpose**, with its own bounds (0.5 to 4.0, `ENTRY_DECAY_RANGES`): a
    # settings row outranks a changed default (the R17D-A lesson) and a key nobody has seen has
    # no stale row to hold it off; `max_hold_hours` (the ladder's clock) is NOT read by the
    # entry filters and a row for it moves nothing here. **Paper only, and enforced:** a prod
    # profile, or any real-money venue's credentials, runs 2.0 whatever a row or a line says
    # (`PROD_PINNED`). Rollback needs no deploy: SET the row (or `TBOT_ENTRY_DECAY_HORIZON_HOURS`)
    # to 2.0 and restart; `standing_rollback_rows` keeps that row from a bare `config_sync
    # --apply`. A configuration that names no horizon at all (a registered research protocol's
    # pinned picker, a hand-built config) reads 2.0, the horizon these filters were derived on.
    "entry_decay_horizon_hours": 1.0,
    # --- the opening drive's rich-expiry band (DRIVE-NEXT-BEST, 13 Oct 2026) ---
    #
    # How many volatility points over the stock's realised volatility an expiry may be priced
    # before the OPENING DRIVE skips it as RICH. The shared `volatility.FAIR_BAND` is 0.05 and was
    # the drive's line until this key; **PAPER now buys through up to +9** (0.09), PROD stays at
    # the shared +5 whatever a row or a line says (`PROD_CEILINGS`, a `min`).
    #
    # Why: on the recorded 13 Oct books read as the next session (the 14 Oct expiry is 0-DTE and
    # refused; the only legal front is Fri 16 Oct) that expiry read RICH on 353 of 353 cycles
    # (+7.0 to +12.7 points, +7.8 median at 09:31 to 10:00 on the bot's displayed 28.7% realised
    # baseline; +6.0 to +7.0 on the reconstructed 29.9%) and the skip drops a whole expiry with no
    # fallback: with +5 the drive buys NOTHING 09:31 to 10:30 (55 of 55 firing cycles on the
    # rehearsal, "0 left after the rich-expiry skip (466 reached it; least rich: 16 Oct is +6.1 pts
    # over realised, the band is +5)"). At +9 the same hour buys four lots (first 09:32:47, C397.5
    # at 0.63); +8 buys the same four, +7 buys nothing: the headroom is 0.7 to 1.8 points.
    # (docs/audit/research/funnel-replay-2026-10-13.md section 4.2; docs/drive-next-best.md.)
    #
    # **A decision, not a measurement.** The operator, 13 Oct 2026: "If it is not able to buy,
    # then there's an issue with your thing, right?" The lead decided that paper pays the extra
    # four points rather than sit out. It is NOT a measured gain: the RICH-FREQUENCY study put the
    # part above the +5 line at about $10 to $16 of a $100 ask, a cost the drive now accepts, and
    # nothing here says the trade wins. The boot line says so (a WARNING), and so does the
    # Switches page. It is read ONLY by the drive (`tbot.compute.drive_next_best.drive_rich_band`):
    # the signal desk, the scoring and R10 keep `FAIR_BAND`. Bounds 0.05 to 0.25
    # (`RICH_BAND_RANGES`): below 0.05 there is no "rich" left to skip for, and 25 points is a
    # surface the drive should not be buying.
    #
    # **Paper only, and enforced:** a prod profile, or any real-money venue's credentials, keeps
    # 0.05 whatever a row or a line says (`PROD_CEILINGS`). Rollback needs no deploy: SET the row
    # (or `TBOT_OPENING_DRIVE_RICH_PREMIUM_MAX`) to 0.05 and restart. It is a row to **set**, not
    # clear: the built-in default is the decision, so deleting the row re-seeds 0.09, and
    # `standing_rollback_rows` (`RICH_BAND_ROLLBACK`) keeps the 0.05 row from a bare
    # `config_sync --apply`. The key is new (13 Oct), so no old default can have seeded a stale
    # 0.05: a row at 0.05 is the operator going back, and the boot says so.
    "opening_drive_rich_premium_max": 0.09,
    # --- the stop dial and the loser cut (STACK-1 / DYN-LITE, 13 Oct 2026) ---
    #
    # The operator, 13 Oct 2026, early morning: not to wait for 50% either way, because it can
    # be dynamic; "But you can put stop loss for minus 20%. So not 50%, but 20% or 25%." and
    # "Do it intelligently." What the replay allows
    # (docs/audit/research/wk-dynamic-exit-replay-2026-10-13.md) is smaller, and these four keys
    # are exactly that and no more -- **as STACK-1 shipped them, all four at the values the
    # ladder has always had**, so that merge changed no exit decision on any path
    # (tests/test_dyn_lite_equivalence.py). **PROFIT-TURN, below, moved one of them on paper
    # (`stop_fraction`) and left the loser cut off.**
    #
    #   stop_fraction              0.50 = the ladder's own stop (ExitRules.stop_fraction, which
    #       had no key: its dataclass default reached the engine). 0.10 to 0.50 as a row AND as
    #       a TBOT_ line. A 20 or 25 percent stop is acceptable ONLY together with the cut below:
    #       a 20% stop alone was worth -$171 / -$104 against no stop on two sets of real lots
    #       (the whipsawed ones), and with the cut it was never worse. The boot says so when it
    #       is tightened without it.
    #   loser_cut_enabled          False. The early cut of a long lot that never got into profit
    #       (ExitReason.LOSER_CUT); evidence below. Paper only and enforced: PROD_PINNED.
    #   loser_cut_minutes          10, trading minutes after the lot's own fill (3 to 60).
    #   loser_cut_reach_dollars    5.0, dollars a contract: a lot that has EVER printed a
    #       readable bid at or above paid + this is not cut (1 to 20).
    #
    # **What it is evidence for, and what it is not.** The only component with a consistent sign
    # on three sets of real lots (26, 20, 22; 6-7 session dates; 11-17 independent windows
    # against a floor of 30; all in-sample) was the early cut: +$55 / +$35 / +$42 against the
    # one-hour clock on the lots that never reached +$5. No design in the replay made money
    # (the best: -$24 / -$18 / -$92), no MACD or RSI exit was robust (the sign differed between
    # sets in 4 of 7 contrasts) and the repository's own 2,014-session study found reversal exits
    # worse than a plain hold. This ships the dials and the shadow arms (CUT5, CUT10, D7P5 in
    # `risk/exit_arms.py`) that collect the evidence; turning the cut ON is the operator's call,
    # by an environment line (a row would do, and is outranked by one).
    #
    # **All four are NEW keys on purpose.** A settings row outranks a changed default (the
    # R17D-A lesson), and a key nobody has seen has no stale row to hold it off. The first boot
    # of this build seeds the defaults as rows; arming is `TBOT_LOSER_CUT_ENABLED=true` or an
    # edit of the row, never a flip of the default in this file.
    #
    # --- PROFIT-TURN (operator, 13 Oct 2026, PAPER ONLY) -- the defaults above that moved.
    # His words, as written (13 Oct, ET; the full set with dates is docs/profit-turn.md section
    # 1 and CLAUDE.md section 4): early morning, "Doesn't matter if it is 10% or 5% profit. We
    # don't have to lose money. That's our main goal. Don't put hard stops on anything." and
    # "But you can put stop loss for minus 20%. So not 50%, but 20% or 25%."; about 13:16,
    # "Whenever you think that, whenever you see profits and or whenever you think it goes down,
    # you have to exit it. Whatever gains you got." Four decisions, one paragraph:
    #
    #   stop_fraction          0.50 -> 0.25. Prod: 0.50 pinned. **It ships WITHOUT the loser cut**
    #       (below), which the research's replay paired it with: a 20% stop alone was worth
    #       -$171 / -$104 against no stop on its two sets of real lots (the whipsawed ones). On
    #       the 11 / 14 lots of tests/profit_turn_replay.py the stop at 0.25 alone is +$4.00 (A)
    #       and -$5.00 (B) against the old ladder (next-bid pricing): a wash, below the 30-window
    #       floor. The boot says the stop is tighter than the ladder's own and the cut is off.
    #   loser_cut_enabled      **stays False**, as at 9e5245d (the lead's decision, 13 Oct, after
    #       the replay of the LIVE code). The 10-minute cut was the costly part: -$22.00 (A) and
    #       -$18.00 (B) against the old ladder, because three lots under their price at minute 11
    #       went on to +$12 to +$15 and were sold at a loss instead. The research's sets found the
    #       opposite sign on THEIR lots; both are below the floor, so neither is a finding. It was
    #       the lead's addition, not the operator's words. The dial, its bounds, the boot line,
    #       the prod pin and the rollback row all stay; turning it on is one row
    #       (`loser_cut_enabled` true) or `TBOT_LOSER_CUT_ENABLED=true`, then a restart; the
    #       shadow arms CUT5 and CUT10 keep collecting the evidence.
    #   giveback_enabled       NEW, True on paper: the GIVEBACK rung (see ExitRules). Prod: off,
    #       pinned. NOT the D7P5 shadow arm's "first reading below the previous one": that rule
    #       sells every gain at the first one-cent flicker once the book is read every second or
    #       two, so the live rung is a drawdown from the PEAK, which a one-cent flicker does not
    #       trip at any read rate. It is NOT invariant to the read rate: a faster read sees more
    #       peaks and sells more often (600 against 429 sales of 800 same-path hours read every
    #       second against every minute); the live cycle is 60 s.
    #   giveback_gate_dollars  NEW, 5.0, 3 to 12: the printed bid must have been this many dollars
    #       a contract above the price paid before the rung can sell.
    #   giveback_fraction      NEW, 0.25, 0.10 to 0.50: sold once the fresh printed bid is at
    #       least max(two ticks, this x the peak gain) below the highest one since the fill (a
    #       $8 peak gain sells at +$6 or lower, a $20 peak at +$15 or lower).
    #
    # **What this does NOT claim.** No design in the replay made money: the best was -$24 / -$18 /
    # -$92 against -$88 / -$100 / -$167 for the ladder as it ran then (that study's BASE arm at
    # the 50% stop) on its three sets of 20 to 26 real lots, in-sample, each below the
    # 30-independent-window floor (11 to 17). A give-back sells on noise and cuts
    # some winners that would have run; each round trip pays the spread plus about $0.12. On the
    # 11 / 14 recorded lots of tests/profit_turn_replay.py the ladder as it ships (give-back +
    # stop 0.25 + the chart-reading exit, cut OFF) is -$21.32 against the old -$29.32 (set A,
    # priced on the next bid) and -$53.68 against -$63.68 (set B); priced on the firing row's own
    # bid it is -$24.32 against -$22.32 on A (WORSE by $2.00) and -$55.68 against -$58.68 on B.
    # Every total is negative, the sets are 8 and 10 independent windows against a floor of 30,
    # and four lots (A) / six (B) differ from the old ladder at all. A hypothesis acted on by
    # the operator's decision, built to be measured (the shadow arms CUT5, CUT10 and D7P5 keep
    # collecting the evidence; D7P5 stays as defined and now measures the more sensitive
    # first-down-tick alternative), not a finding.
    #
    # **Rollback needs no deploy, and is rows to SET, not rows to clear:** `giveback_enabled`
    # false, `stop_fraction` 0.5 and `exit_trend_mode` off (`loser_cut_enabled` false is the
    # default already; its row is kept in the set so a stale `true` is one place to put back), or
    # the TBOT_* lines, then a restart. They are in `PROFIT_TURN_ROLLBACK` / `TREND_ROLLBACK` /
    # `standing_rollback_rows`, so a bare `config_sync --apply` leaves them. **Deployment
    # order:** a settings row seeded from an OLD default (`stop_fraction` 0.5 -- the STACK-1
    # first boot wrote it) outranks the new default, so: merge, clear `stop_fraction` by name
    # (`python -m tbot.storage.config_sync --apply stop_fraction`), then start. The boot names
    # the row and that command. (`loser_cut_enabled`'s seeded false IS the default now.)
    "stop_fraction": 0.25,
    "loser_cut_enabled": False,
    "loser_cut_minutes": 10.0,
    "loser_cut_reach_dollars": 5.0,
    "giveback_enabled": True,
    "giveback_gate_dollars": 5.0,
    "giveback_fraction": 0.25,
    # EXIT-FILL (13 Oct 2026), paper account only: how an exit the rules have ALREADY decided is
    # offered to the venue. The operator, 13 Oct 2026: "didn't exit in the right time as well when it
    # go profit". The +$12 tier fired twice on lot TSLA261014C00380000 on a fresh printed bid
    # ($1.40, then $1.38); both sells were struck AT that bid and were cancelled at the 5.5 s
    # deadline; the lot was sold at $1.12 by the clock, -$14. Of the 37 real-time Webull exit
    # orders in the ledger 11 were cancelled unfilled; a limit at the printed bid filled 20 of 28.
    # docs/exit-fill.md has the tables, the rule and what it does NOT claim.
    #
    #   exit_first_concession_ticks  3, 0 to 10: the FIRST offer of an exit is placed this many
    #       ticks under the printed bid (a must-fill rung -- stop, trail, session end, expiry,
    #       unpriceable -- twice that), never under 85% of the bid and never above it. A marketable
    #       sell executes at the venue's best bid, not at its limit, so this changes what is refused
    #       and not what comes back: on the paper venue 13 of 13 sells that filled with a limit
    #       under the printed bid filled ABOVE the limit. Zero is the limit at the printed bid.
    #   exit_retry_max_in_cycle      1, 0 to 2: when the venue declines an exit at the deadline and
    #       the cycle has at least `EXIT_RETRY_MIN_LEFT_S` left, re-read the freshest printed bid
    #       where a reader exists and offer it once more, `first_concession_ticks` further down,
    #       instead of waiting a 60 s cycle. Only after the previous order is CONFIRMED terminal and
    #       the venue says nothing rests on the contract (never two live sells on one lot). Zero is
    #       the cycle as it was.
    #
    # Both are NEW keys on purpose (a settings row outranks a changed default, and a key nobody has
    # seen has no stale row). **Paper only, and enforced:** a prod profile, or any real-money
    # venue's credentials, runs both at 0 whatever an environment line or a settings row says
    # (`EXIT_FILL_PINNED`). Rollback needs no deploy and is rows to SET, not rows to clear: both at
    # 0 (or `TBOT_EXIT_FIRST_CONCESSION_TICKS=0`, `TBOT_EXIT_RETRY_MAX_IN_CYCLE=0`), then a restart;
    # `standing_rollback_rows` keeps them from a bare `config_sync --apply`. A hypothesis acted on
    # by decision: it raises the chance a SELL the rules decided executes; it does not make the
    # exit a good one, and the sample (11 real-time declines) is below the 30-observation floor.
    "exit_first_concession_ticks": 3,
    "exit_retry_max_in_cycle": 1,
    # 5.0%, which is the ceiling `tests/test_config.py` calls churn, and at a
    # $500 float it is also the floor -- the two have met, and that is stated
    # rather than left to be discovered. It was 1%, then 2.5% against a
    # $2,000-$5,000 account, then 5.0% when the per-trade cap became $500.
    #
    # The fraction is applied to float equity, so the same percentage is a
    # different rule at every size: $125 a day at $5,000, $50 at $1,000, and
    # **$25.00 at the $500 float**. R7 is therefore closer to binding than it
    # has ever been here, and there is no room above it: the profile test
    # refuses anything over 5% of capital because above that the budget stops
    # capping churn and starts funding it.
    #
    # The ceiling a compliant day can cost is exact rather than estimated. R3
    # refuses any contract whose bid-ask exceeds `max_spread_fraction` of mid,
    # R16 caps the premium deployed in a day at `daily_trading_budget`, and a
    # round trip costs one full spread, so the day cannot cost more than
    # daily_trading_budget * max_spread_fraction = $450 * 5% = $22.50 whatever
    # the mix of contracts. $25.00 clears that by 11%. Equal would be the
    # self-contradicting pair: R7 firing on the last trade of precisely the day
    # the other limits allow, silently, looking like discipline -- which is why
    # `daily_trading_budget` is $450 and not $500, and why a test guards the
    # inequality rather than the numbers.
    #
    # What a round trip actually costs was measured in three places that do not
    # agree, recorded rather than reconciled away:
    #   * this bot's own fills, 2026-09-08 to 09-11 -- 12 fills, 6 round trips,
    #     single leg, one contract, under the $800 cap. Realised friction ran
    #     $6.50 to $12.50 a round trip, median $9.25, with a busiest session of
    #     $30.00 across three positions. The one entry inside the new $250 cap,
    #     a $228 contract on 09-11, cost $10.00 the round trip.
    #   * the live chain 2026-09-14, contracts inside the $250 cap and the delta
    #     band: $1 to $5 a round trip, median $4 over 47 contracts. The market
    #     was closed, so that is the closing book and not an intraday spread.
    #   * the standing repository figure, $15-46 a round trip, measured across
    #     the whole liquid book rather than the affordable part of it.
    # They disagree because they measure different books. The structural ceiling
    # above does not depend on which is right, and it is the one that binds.
    #
    # $25.00 buys between 2 and 6 round trips at the two measurements that
    # describe the book this float can actually reach: $4 median on the live
    # chain inside the $250 cap, and $10.00 for the one real fill this bot has
    # made inside it. It does **not** cover the $30.00 the busiest session of
    # 2026-09-08..09-11 cost, and it cannot: that session ran three concurrent
    # positions under an $800 cap on a $1,000 book, which is three times this
    # float's per-trade size and three times its concurrency. A budget sized for
    # a day this account is structurally unable to have would be no budget at
    # all. The honest statement is that at a $500 float the friction budget is
    # the binding limit on a busy day, by arithmetic, and the day it binds is a
    # day of six round trips on one position -- which is churn.
    "daily_friction_budget_fraction": 0.05,
    # --- freshness (PRD 7.2 R9) ---
    "max_underlying_staleness_s": 120,
    "max_chain_staleness_s": 1200,
    # --- expiry discipline (PRD 7.2 R11) ---
    "expiry_no_open_after": "15:00",
    # Minutes before the close, not a wall-clock time. The rule is "same-day
    # expiry is out at 15:30", and 16:00 minus 30 is 15:30 -- but on a 13:00 half
    # day a literal "15:30" is two and a half hours after the bell. Read by
    # ExitRules.expiry_close_before_end_min.
    "expiry_close_before_end_min": 30.0,
    # --- fees, keyed by effective date (PRD 7.4) ---
    "fee_occ_per_contract": 0.025,
    "fee_orf_per_contract": 0.0125,
    "fee_taf_per_contract_sell": 0.00329,
    "fee_sec_per_million_sell": 20.60,
    "commission_per_contract": 0.0,
    # --- cadence ---
    "cycle_seconds": 60,
    # --- the held-position watch (HELD-WATCH-A, 13 Oct 2026): the data plane and the publish half ---
    #
    # The operator, 13 Oct 2026: "the data is getting updated every one minute ... it has to update
    # every one or two seconds ... because in one minute, everything might change" and "I want
    # something real-time". The one gap in the loop is the idle wait after a cycle, so while a lot is
    # held that wait is spent reading the held contracts (one batched option request) and TSLA's print
    # (one stock request) every `held_watch_seconds`, and PUBLISHING the fresh marks to the dashboard.
    # It places no order and changes no exit decision (docs/held-watch.md): the engine still decides
    # once a cycle, on the cycle's own book. Part B (the engine acting on a tick) is a later group
    # behind `act`, which is RESERVED here and refused with "act is not built yet".
    #
    #   held_watch_mode                  "publish": read, publish, record. "off": the loop is the loop
    #       it was, byte for byte. Rows and TBOT_HELD_WATCH_MODE accept these two only. Rollback is ONE
    #       row to SET (not to clear: the default is `publish`), then a restart -- `config_sync` keeps
    #       it (`HELD_WATCH_ROLLBACK`). A prod profile never runs beyond `publish` (`PROD_HELD_WATCH`).
    #   held_watch_seconds               5.0. The idle sub-loop's cadence, 2 to 30. REST polling cannot
    #       fund 1 to 2 s without starving the chain scan (docs/audit/research/held-watch-2026-10-13.md:
    #       the scan alone is p50 28, p99 43 of the 48 cap); 1 to 2 s needs the push transport. A prod
    #       profile may not poll faster than this default (`PROD_HELD_WATCH`).
    #   held_watch_max_requests_per_60s  12, 6 to 24. The watch's OWN ceiling, beside the reservation
    #       that keeps it under `cap - the scan's own requests - 8`. Prod is held to 12.
    #   held_watch_suspend_warm          True. While a lot is held the scan's warm sweep (wings and GEX
    #       only; no exit reads it) yields its six batches so the scan and the watch fit one window.
    #
    # NEW keys on purpose: a settings row outranks a changed default, and a key nobody has seen has no
    # stale row to hold it off.
    "held_watch_mode": "publish",
    "held_watch_seconds": 5.0,
    "held_watch_max_requests_per_60s": 12,
    "held_watch_suspend_warm": True,
    # --- the held-contract read at the exit stage (HELD-WATCH-ACT, 17 Nov 2026) ---
    #
    # The chat message he answered (17 Nov 2026, 22:49 ET) listed rows L1 to L10; its row L2 read
    # "Stop and target act on the watcher's prices | The next night after R4, with your yes (my
    # advice: yes)". (The wording "Change B: ... (D3)" is the plan file's.) His answer, at 22:51 ET,
    # was "yes to all": one answer to a whole table, READ as yes to L2 (CLAUDE.md section 4,
    # HELD-WATCH-ACT, has the whole quotation and the reading). `act` is the shipped paper default
    # on that reading; the research brief advised one session in shadow first, which is not
    # followed: set `held_read_mode` to `shadow` for one session of logging first.
    # On 17 Nov a `long_term` lot could neither stop out nor
    # take profit for 69 cycles in a row, because the chain scan was refused and `long_term_exits.
    # decide` sells only off a fresh PRINTED bid. This is the engine's own, in-cycle answer: when a
    # held `long_term` lot has no fresh chain quote, ONE batched read of the held contracts is sent
    # just before the exit stage and the lot is priced off it, through the SAME exit decision and
    # the SAME order path as every other exit (`docs/audit/research/held-watch-act-2026-11-17.md`,
    # option 2). It does not read the watch's last tick (a tick is 8 to 190 s old at the exit stage
    # and the watch is silent exactly when the scan is failing), and it is not a second way to send
    # an order.
    #
    #   held_read_mode   "act": the read prices the lot's exit. "shadow": the read is sent and
    #       logged and decides nothing. "off": the exit stage is exactly what it was. A NEW key on
    #       purpose, beside `held_watch_mode`: a row seeded at that key's old default `publish`
    #       outranks a changed default, and a key nobody has seen has no stale row to hold it
    #       off. Rows and TBOT_HELD_READ_MODE accept these three only; an unreadable one reads
    #       `off`, never the nearest mode. Rollback is ONE row to SET (not to clear: the default
    #       is `act`), then a restart -- `config_sync` keeps it (`HELD_READ_ROLLBACK`). A prod
    #       profile, or any real-money venue's credentials, runs `off` whatever a row or a line
    #       says (`HELD_READ_PINNED`).
    "held_read_mode": "act",
    # --- the held read that keeps trying (HELD-READ-EVERY-5S, 22 Nov 2026, paper account only) ---
    # The operator, Sun 22 Nov 2026, 13:37:36 ET: "it have to keep on trying never stop trying it have to try
    # every 5 sec for holding items"; and 13:39:22 ET, to a short wait after "too many requests", "yes and
    # next item" (a reading, not his word about this key: CLAUDE.md section 4, HELD-READ-EVERY-5S). With this ON
    # the held read -- the idle-gap watch and the engine's in-cycle read -- stops for only two things: a rate limit
    # (HTTP 429: 60 s, then 120, 300, 900 s when repeated with no answer between, from the instant the 429 was
    # recorded) and a refusal of access (HTTP 401 or 403: 60 s). A timeout, a connection error or a server error
    # holds nothing: the next read is the next step (5 s in the idle gap). The shared pause and the held path's own
    # ladder do not hold it; the chain scan, the listing, the stock print and the entry read keep every pause. The
    # in-cycle read asks ONCE more after a failed request. No order site is added: the exit decision is still
    # `long_term_exits.decide`, once per lot per cycle. NOT claimed: every 5 s for the whole minute (one thread: about
    # 5 to 6 reads a minute), any edge, or that the vendor allows this rate. A new key, so no stale row can outrank it.
    #
    # **Paper only, and enforced:** a prod profile, or any real-money venue's credentials, runs `False` whatever a row
    # or a line says (`HELD_READ_KEEP_TRYING_PINNED`), and `tbot.ops.held_keep_trying` checks the exact profile again.
    # Rollback is one row to **set**, not clear: `held_read_keep_trying` False (or
    # `TBOT_HELD_READ_KEEP_TRYING=false`), then a restart (`HELD_READ_KEEP_TRYING_ROLLBACK`).
    "held_read_keep_trying": True,
    "chain_poll_seconds": 120,
    "news_poll_seconds": 60,
    # How many news feeds may be in flight at once, and the wall clock for the
    # whole news stage however many of them stall. Both measured, not chosen.
    #
    # Sixteen feeds were polled one after another inside a 15s ingest budget
    # that also has to buy the option chain, each allowed a 10s timeout with two
    # retries -- so ONE feed could legally spend ~33s, twice the budget. Over
    # 6,856 live cycles the chain was never the problem (median 5.0s, p99
    # 10.0s); the news stage was (median 6s, p90 16s, p99 37s, max 68s). Only
    # 0.94% of individual polls take 9s or more, but sixteen in series means
    # 14.3% of cycles catch one, and 118 cycles were skipped in a single day for
    # it, including cycles inside the opening-drive window.
    #
    # 5.0s is exactly what is left of the 15s ingest budget at the chain's
    # measured p99 of 10.0s, so even on the chain's worst cycle the news stage
    # cannot push ingest over budget. It is spent, not held in reserve: measured
    # live 2026-09-16, sixteen feeds polled together return in 0.63-0.66s when
    # nothing stalls and sit on the cap exactly when one feed does, so the cap
    # is the price of a slow feed. It cuts off little -- 1 of 119 live polls
    # exceeded 5.0s -- and cuts off nothing permanently, because a request that
    # misses the cap stays in flight and is harvested on the next cycle. It also
    # sits below the fetcher's own 10s per-request timeout on purpose: a feed
    # that has hung is abandoned before its first timeout fires. Read by
    # tbot.data.sources.NewsPoller, which app.py hands to the engine.
    "news_max_concurrency": 8,
    "news_stage_deadline_s": 5.0,
    # The floor on how often any ONE real-time spot source is asked. It was
    # the operator's bandwidth decision for Pyth, the one keyed source (a
    # 60-second loop would have asked it about 390 times across a 6.5-hour
    # session; at 120 seconds, about 195). That source was removed on 26 Nov
    # 2026 (P1): no source is polled now, so nothing is asked at this interval.
    # The key stays, with its value, because eight registered rules froze it
    # and the rule loop's FrozenConfig raises for a stored key that DEFAULTS
    # lacks; a source added later would use it again.
    #
    # It is honoured by *skipping* a source that is not yet due and trying the
    # next in rotation, never by sleeping. Read by tbot.data.spot.RotatingSpot,
    # whose MAX_READING_AGE_S is sized against this number so a gated source
    # keeps voting between its own turns rather than aging out of the vote.
    "spot_poll_min_interval_s": 120.0,
    # --- safety ---
    "dry_run": True,                    # never places an order until explicitly disabled
    # The standing sell: one venue-resident protective STOP_LOSS_LIMIT per open
    # position, so a position still closes when this machine does not.
    #
    # Off, and it ships off. Today **nothing** closes a position if the bot
    # stops: every exit in `risk/exits.py` is a rule this process evaluates in
    # memory once a cycle, so a crash, a deploy or a sleeping laptop leaves the
    # contract open against a universe that decays 9% to 94% a day -- half the
    # premium to time alone in 0.5 to 5.3 days -- towards an expiry that is
    # worthless, because every contract under the $150 cap is out of the money.
    #
    # It is off anyway, because the thing it would place has never been placed.
    # **No order of any type has ever gone through the Webull adapter.** That
    # options accept LIMIT / STOP_LOSS / STOP_LOSS_LIMIT, that MARKET and
    # TRAILING_STOP_LOSS are not supported on options, and that a sell on an
    # option can only be DAY, are all *documented and not measured*; whether
    # this account accepts any of it is unverified, and the installed SDK is no
    # oracle -- its typed order-type enum sits on the deprecated v1 path while
    # the v3 path this repo uses is a dict passthrough that validates nothing.
    # The switch is what lets the first live protective order be a decision
    # somebody makes, watched, rather than something that happens at the next
    # restart.
    #
    # Read by `broker.webull.protective_orders_armed`, which `app.build` hands
    # to the adapter. Every protective method is a no-op while it is off: no
    # request of any kind, not a cheaper one.
    "protective_orders_enabled": False,
    # webull-2#8 (G-VENUE-1): the standing sell's client_order_id digested no
    # session, so the next session's re-protect of the same lot recomputed the
    # identical 32 characters and asked the venue to accept an id it may
    # already hold, EXPIRED or CANCELLED, from the session before. The fix
    # (`WebullBroker(session_scoped_protective_coid=...)`, read by
    # `broker.webull.webull_session_scoped_protective_coid_enabled`) merged
    # behind a switch that had no key here and was passed by neither
    # construction, so it could never take effect (CP1-3).
    #
    # **True** because the design (DESIGN-S5-and-venue-2026-09-24.md G-VENUE-1)
    # states no default and this only repairs the id of an order path that is
    # disarmed today: `protective_orders_enabled` above is still False, so
    # `protect()` sends nothing at all until an operator arms it, and Webull's
    # resting stop stays OFF. Read by `app._live_broker` and
    # `broker.registry._webull_sandbox`; `WebullBroker`'s own constructor
    # default stays False, so every other construction is unchanged.
    "webull_session_scoped_protective_coid": True,
    # The live trailing stop (DESIGN-live-trail-2026-09-28.md), which is what
    # lets a winner keep running past the fixed +50% target while the price is
    # still rising and sells it when the price actually turns down, rather
    # than at a level fixed the moment the position opened. The operator's
    # own instruction: "as you're having real data you can control what price
    # you sell when it's coming down you can sell it right."
    #
    # True is the operator's explicit decision for this key -- the opposite
    # of the usual "off by default" posture, and safe only because
    # `ExitRules.trailing_enabled` (`risk/exits.py`), the field this actually
    # reaches, keeps its own default of `False`: an `ExitRules()` built
    # without reading this config (every existing test, the research replay,
    # the Strategy Lab) is completely unaffected, and Requirement Zero holds
    # for every one of them without their needing to know this key exists.
    # Only `app.build`'s own `ExitRules(...)` construction reads it, and only
    # the live desk is built that way.
    #
    # Disarming is one environment line (`TBOT_EXIT_TRAILING_ENABLED=false`)
    # plus a restart; it needs no code change. Read by `app.build` and passed
    # into the `ExitRules` the engine is built with; see
    # `test_exit_trailing_enabled_config.py`.
    "exit_trailing_enabled": True,
    # The CHART-READING exit (PROFIT-TURN, operator 13 Oct 2026, PAPER ONLY). About 13:20 ET he
    # wrote: "It has to look into the graphs it has to look into graphs and everything before it
    # makes trade that is what I'm trying to say and it doesn't have to be a hard 50% we will
    # never reach 50 percent so whenever you think it is going up and if you think that it's
    # going down you have to sell it". (One early message put the exit at the moment it might
    # go up, where every later message said down; it was read as down.)
    # `ExitReason.TREND` sells a lot that is IN PROFIT (net of its sale; never a loss, design D2)
    # when TSLA's closed 1-minute bars break their own 10-bar channel against the position (a
    # call: a new 10-bar low; a put: a new 10-bar high) and the break still holds on the newest
    # closed bar. "off" | "shadow" | "act". Until 13 Oct 2026 this was a switch with NO
    # PRODUCER: `ExitRules.trend_mode` was never set by production code and the engine never
    # built a verdict, so "act" would have been a silent no-op (the wiring audit's DEAD item 1).
    # It is wired now -- the engine reads the closed 1-minute bars the opening drive already
    # reads (the Webull bar book, mode `on`; no new provider, no new request), builds
    # `donchian_trend_verdict` for each held position every cycle and hands it to `should_exit`
    # -- and "act" on paper. "shadow" computes and SHOWS the verdict (the exit look) and sells
    # nothing. A bar that is not closed and 60 s old, a stale or missing bar book, and fewer than
    # eleven bars since the entry fire nothing and raise nothing. **Paper only and enforced:** a
    # prod profile runs "off" whatever a row or a line says (`PROD_PINNED`).
    #
    # **What this does NOT claim.** The repository's 2,014-session study found reversal exits
    # WORSE than a plain hold (-4.77 bp, t -1.68), the exit replay found no MACD or RSI exit
    # robust (the sign differed between sets in 4 of 7 contrasts), and the recorded real lots
    # are 11 to 26 against a floor of 30. Design D2 asked for 30 resolved SHADOW observations
    # before "act"; the operator decided otherwise for paper money. A hypothesis acted on by
    # decision and built to be measured, not a finding. Rollback needs no deploy: SET the row
    # (or `TBOT_EXIT_TREND_MODE=off`) and restart; `standing_rollback_rows` keeps that row from
    # a bare `config_sync --apply`.
    "exit_trend_mode": "act",
    # The exit-arms SHADOW (docs/audit/research/exits-replay.md sections 4.2 and
    # 5; build group EA-2). For every real lot, each cycle, four pre-registered
    # exit rules (HOLD60, HOLD30, GB30C, MOM3) are evaluated on the very snapshot
    # and quote `should_exit` used, and the first would-fire is recorded in the
    # `exit_shadow` table, paired with the real exit. It decides NOTHING: no
    # order is placed, cancelled, amended or previewed, and the live exits do not
    # change. Eleven real round trips cannot tell any rule from the ladder, so
    # the evidence has to accrue lot by lot.
    #
    # **False by default**: the plan arms it, after its own gates. With it off
    # the step is skipped before it touches anything and the bot decides byte for
    # byte as it did before (`test_the_exit_arms_switched_off_changed_nothing`).
    #
    # A NEW key on purpose. A settings-table row outranks a changed default (the
    # R17D-A lesson), and a key nobody has seen has no stale row. Rollback is
    # this set to false plus a restart; rows already written stay. Arms are code
    # constants (`tbot.risk.exit_arms.ARMS`), never settings: changing one later
    # is a new trial, not an edit. Read by `app.build` and handed to the Engine.
    "exit_arms_enabled": False,
    # EA-2-FOLLOW-1, the SHIP-ON policy: the exit-arms shadow ships ON, through
    # THIS key. `exit_arms_enabled` above keeps its definition for the audits and
    # the dashboard's readers, but the engine is no longer wired to it: the first
    # boot of EA-2 seeded `exit_arms_enabled=false` into the shared settings table
    # (`settings.seed`, ON CONFLICT DO NOTHING), and a row outranks a changed
    # default (the R17D-A lesson) -- so flipping that default would have changed
    # nothing, silently. A key nobody has seen has no stale row.
    #
    # Why it may ship on: it only RECORDS. The shadow evaluates five pre-set rules on
    # the very snapshot and quote `should_exit` used and writes what each would have
    # done; it places, cancels, amends and previews nothing, and its ledger work is
    # bounded (`tbot.engine.EXIT_ARMS_FLUSH_BUDGET_S`) so a locked or slow ledger
    # skips its writes instead of delaying a sell, the standing-sell upkeep or an
    # entry. Proven by `test_the_exit_arms_switched_on_changed_no_decision_golden`
    # (decisions identical to a recording made before EA-2) and
    # `test_a_locked_ledger_stretched_the_selling_cycle_with_the_exit_arms_on`.
    #
    # Rollback is one line plus a restart: `TBOT_EXIT_ARMS_SHADOW_ENABLED=false`.
    # Rows already written stay. `app.build` mirrors the effective value into
    # `exit_arms_enabled` so every reader of the old key says what is running.
    "exit_arms_shadow_enabled": True,
    # Learning mode risks no money and exists to find out which evidence paths
    # work. The chart path has no measured standalone edge -- 1 of 42 indicator
    # rules survived over 4,626 five-minute bars, which is chance -- so outside
    # learning mode it is capped below the action threshold and may only act as
    # a tiebreaker. Inside it, the cap is lifted so the path can accumulate the
    # thirty graded outcomes the readiness gate needs in order to rule on it.
    # Refusing to measure it would be as dishonest as trusting it.
    "learning_mode": True,
    # The action threshold while learning, deliberately below the operator's
    # 0.75. This is a data-collection setting and not a claim that 0.55 of
    # conviction is a tradeable edge.
    #
    # Measured on the live chain at open-quality data: the chart path only
    # reaches 0.75 at an RSI around 88 on five-minute bars, which is rare enough
    # that the bot would sit idle for days. That is the correct bar for real
    # money -- the chart has no measured standalone edge, 1 of 42 rules survived
    # over 4,626 bars -- and the wrong bar for a run whose entire purpose is to
    # exercise the machinery with no capital at risk.
    #
    # What two weeks can actually measure is engineering: realised against
    # modelled slippage, fill rate on resting limits, cost per round trip,
    # whether the book survives a restart, whether every stage of the loop ran.
    # Those need trades to happen. What two weeks *cannot* measure is edge --
    # distinguishing a 55% hit rate from a coin flip takes about 780 trades, and
    # at thirty observations there is an 86.5% chance of missing a real edge
    # entirely. So a lower bar here costs no statistical honesty: no conclusion
    # about profitability was available at either setting.
    #
    # Lowered from 0.55 to 0.44 on a measured inconsistency, not to force
    # trades. `Regime.direction` declares a direction from RSI 70, and under
    # live conditions on 2026-09-08 -- flow 0.950, data 0.841, no precedent --
    # the quality terms multiplied to 0.799, so:
    #
    #     RSI 70  direction up  conviction 0.560  confidence 0.447
    #     RSI 74  direction up  conviction 0.632  confidence 0.505
    #     RSI 78  direction up  conviction 0.704  confidence 0.562
    #
    # At 0.55 the system declared a clear direction across an eight-point RSI
    # band and then declined to act on it. That band is far more common than
    # RSI 78+, so the run was systematically missing the observations that would
    # let the readiness gate judge the chart path at all -- and judging it is the
    # entire purpose of learning mode.
    #
    # 0.44 is the point at which the chart's own minimum directional signal
    # becomes actionable given good data. It does not open the news path to
    # noise: today's best news cluster scores 0.275, which yields 0.220 against
    # the same quality terms and still does not clear.
    #
    # **0.40 since 2026-09-17**, at the operator's instruction: "even if it
    # doesn't hit that particular rate ... make it like for confidence of 50% or
    # 40% you can recalibrate the learning."
    #
    # 0.44 was derived above as the point where the chart's own minimum
    # directional signal becomes actionable on good data. That derivation still
    # holds -- what changed is the purpose it is being set for. At 0.44 the
    # desk produced a thesis ZERO times in 683 attempts and the drive was the
    # only strategy that ever traded, so the readiness gate had nine outcomes to
    # judge six strategies by. A bar that is never cleared teaches nothing.
    #
    # The 0.04 it gives up is bounded and is not a loosening of the risk
    # engine: all eighteen rules still run afterwards, R16 still caps the day at
    # twenty trades, and the five position slots and $950 ceiling are unchanged.
    # What it buys is graded observations, which is the only currency the
    # evidence gate accepts.
    #
    # The news path is still not opened to noise by it: today's best news
    # cluster scores 0.275, which yields 0.220 against the same quality terms
    # and does not clear 0.40 either.
    #
    # Ignored entirely once learning_mode is false, where the operator's 0.75
    # stands. **Prod does not change it.** Learning stays on permanently at the
    # operator's request and `PROD_CEILINGS` clamps only keys where lower is
    # safer, so a prod host acts at this 0.40 too -- the desk AND the opening
    # drive, which `app._opening_drive_intents` compares to the same threshold.
    # A prod floor of 0.75 was proposed (audit W4, 2026-09-23) and not built:
    # the drive's prior is `OPENING_DRIVE_CONFIDENCE` 0.55, which its graded
    # record can move only past the sample floor, so that floor would stop the
    # one strategy prod is designed around ("one contract, once a day") and
    # prod would trade nothing. Which bar real money acts at is the operator's
    # decision, and it is open.
    #
    # Confidence itself is no longer a constant per strategy either --
    # see `tbot.learning.earned`, which lets a path's own graded record move
    # what it acts on, upward only through a Wilson lower bound.
    #
    # **0.33 since 2026-11-02 (SENSITIVITY-1102)**, a further bounded step
    # down from 0.40 -- about 0.07, smaller than the 0.44 -> 0.40 (0.10) step
    # above. Deliberately NOT 0.30: 0.30 is `config_table.BOUNDS`'s own floor
    # for this key (see below) and also `lab_gates.EXPLORE.act_threshold`,
    # the Strategy Lab's own "lowest bar this project will let an operator
    # set" -- landing the live desk exactly on either is sitting ON a fence,
    # not clearing it, and `test_strategy_lab.py`'s
    # `EXPLORE.act_threshold < LIVE.act_threshold` invariant needs real
    # margin, not an equality. 0.33 is a real step down and clears both
    # fences with margin. Instructed as an operator-authorized step, citing
    # the opening drive making zero trades the morning of Mon 2 Nov 2026 with
    # its own computed score around 0.19 -- well under the 0.40 floor then in
    # force -- and an authorisation recorded in docs/BUILD-STATUS.md's
    # "In-session authorisations" table, row "Mon 2 Nov 10:1x ET"
    # (commit `9c3bb56` on `base_tsla`, 2026-11-02; the row existed only as
    # an uncommitted edit in the main checkout when this branch was first
    # built, so the branch's own history does not contain that commit --
    # reconciled at merge, not rewritten here).
    #
    # Same character as every step before it: a data-collection setting, not
    # a claim that 0.33 of conviction is a tradeable edge. It is the opposite
    # of what tightens calibration -- it makes strategies act on weaker
    # evidence, not stronger -- and no trade-frequency, win-rate or
    # expectancy claim is made for it. All eighteen rules still run
    # afterwards and every other cap in this file is unchanged by this step.
    #
    # Not paper-pinned, and this step does not change that: this key carries
    # no `PROD_CEILINGS` or `PROD_PINNED` entry, exactly as the 0.40 comment
    # above already notes, so an unpinned prod host would act at 0.33 too --
    # that exposure already existed at 0.40 and is inherited, not introduced,
    # here.
    #
    # `config_table.BOUNDS["learning_act_threshold"]` is `(0.30, 0.99)`
    # (`storage/config_table.py`), checked inclusively (`lo <= value <= hi`);
    # 0.33 clears that floor by 0.03, not zero. `lab_gates.LIVE.act_threshold`
    # is updated to 0.33 alongside this (see that file), which is how
    # `EXPLORE.act_threshold` (0.30) stays strictly below it with margin
    # rather than exactly at it.
    "learning_act_threshold": 0.33,
    # The chart path's ceiling once real money is at risk, and it is read
    # against `dry_run` rather than `learning_mode`. Those two were conflated:
    # the cap was lifted to 1.0 whenever learning_mode was on, learning stays on
    # permanently at the operator's request, so the ceiling that exists for real
    # money was off at exactly the moment real money could move.
    #
    # 0.35 is 0.80 x 0.44, which is the ratio the original pair already had:
    # CHART_CAP_WHEN_LIVE was 0.60 against the operator's 0.75 action threshold,
    # and 0.60 / 0.75 = 0.80. The relationship is what matters, not the number.
    # A cap at or above the acting threshold means a chart-only cycle can open a
    # position alone -- `combine_paths` returns a lone path's score unchanged --
    # which is precisely what CHART_CAP_WHEN_LIVE's own docstring said it must
    # never do, while the threshold sat at 0.44 and the cap at 0.60.
    #
    # 0.44 is the only workable threshold, measured rather than argued: the six
    # real trades in ~/.trading-bot/tbot.sqlite3 scored 0.5264-0.5500, and
    # /api/blockers reports a ceiling of 0.621 with perfect news, so 0.60 or
    # 0.75 makes trading arithmetically impossible.
    #
    # `tbot.compute.conviction.effective_chart_cap` takes the lower of this and
    # 0.80 of the threshold in force, so lowering the bar cannot leave this
    # standing above it and raising this by hand cannot lift it past the bar.
    "chart_cap": 0.35,
    # 50%. In PROD it is **equal to `drawdown_halt_fraction`** (both clamped to
    # 0.30 by `PROD_CEILINGS`), which is the whole reconciliation between the
    # two brakes. On PAPER it is not: since the 2026-09-15 paper/prod split the
    # paper halt is 0.80 so a learning run is not truncated on money it has
    # already decided it can lose, and this stays 0.50. So on paper the bleed
    # described below IS possible -- a day stopped by this switch leaves float
    # equity well above the 0.80 halt's level, and the next day resets it --
    # and what stops it
    # is the consecutive-losing-days halt below, whose 0.10 of the float sits
    # well under what trips this switch, so a stopped day normally qualifies.
    # `test_the_brake_ordering_guard_overrode_the_shipped_values_it_claimed_to_check`
    # holds that ordering on the shipped values of both profiles.
    #
    # Why equal is the design where the halt must not be outrun:
    #
    # They are different controls. This one is daily: it halts when the day's
    # realised loss plus friction reaches this fraction of *float equity*, and
    # it resets with the Eastern date. The other is cumulative: it measures
    # float equity against the float itself, and it persists across days and
    # restarts until an operator clears it.
    #
    # Set below the cumulative fraction, the daily brake stops the bleed short
    # of the halt and then lets it resume in the morning. At 0.32 against a
    # 0.50 halt that is exactly what happened: a day could lose $160 of a $500
    # float, stop, reset overnight, lose $109 more, stop again -- $269 gone, the
    # float down 54%, and the cumulative halt never reached because no single
    # day was allowed to reach it. Two brakes that between them let the account
    # bleed out is worse than either alone.
    #
    # At equal fractions (0.50 / 0.50 when this was written) the argument was
    # that the daily brake cannot stop short of the halt. A day's loss of 50%
    # of float equity leaves float equity halved, and float equity never exceeds
    # the float by more than an unrealised gain, so halving it lands at or below
    # `float x 0.50` -- the cumulative halt level -- and the halt latches on the
    # same cycle. The daily switch is then what it should be: the thing that
    # stops the *rest of today* in the cases the cumulative halt does not cover,
    # and never the thing that hides a drawdown from it.
    #
    # RECORDED CONTRADICTION, 2026-09-23, not yet settled: that arithmetic
    # divides the day's loss by the equity the day STARTED with, and
    # `Engine._kill_switch` divides it by float equity AFTER the loss
    # (`Portfolio.day_loss_fraction(day, equity=float_equity(marks))`), so a
    # fraction k fires at k/(1+k) of the starting equity. Measured on a fresh
    # $1,000 prod book: one round trip 3.00 -> 0.60 loses $240, reads 0.316
    # against the 0.30 switch and fires, while float equity $760 is still above
    # the $700 halt level and `breached` is False. Equal fractions narrow the
    # bleed; they do not close it.
    #
    # `config_table.BOUNDS` caps this key at 0.50, so it cannot be raised above
    # the halt from a settings row either.
    "kill_switch_daily_loss_fraction": 0.50,
    # --- the consecutive-losing-days halt ---
    #
    # The operator's ask was "if you lose $250 two consecutive days, wait for my
    # approval to start again". Taken literally it is unreachable: the float is
    # $500 and `drawdown_halt_fraction` above already halts at $250 of float
    # equity, so the *first* $250 day arms that halt and a second can never
    # happen. Put to them, and they chose the pattern instead of the amount.
    #
    # A ratio, never the example's dollars. At the $500 float below this is $50
    # a day; at any other float it is still a tenth of it, which is the property
    # a hard-coded $50 would lose silently and in the loosening direction.
    #
    # 0.10 sits between the two halts it has to fit between. It is well above
    # ordinary friction -- a full day of round trips runs $15-46, under 10% of
    # $500 -- so it cannot be tripped by cost alone; and two such days is 20% of
    # the float, well inside the 50% the cumulative halt waits for, which is the
    # gap this control exists to cover. Read by
    # `tbot.risk.losing_streak.losing_streak`; zero disables it, and
    # `config_table.BOUNDS` puts zero outside the range a settings row may set.
    "consecutive_loss_day_fraction": 0.10,
    # Two, because two is a pattern and one is a bad day. One would make this a
    # permanent version of the daily kill switch, which is a different control
    # with a different remedy; `BOUNDS` floors it at 2 so a row cannot do that.
    # It fires at n=2 by design -- see the module docstring on why the sample
    # floor does not apply to a risk control.
    "consecutive_loss_days": 2,
    # --- PAPER-LOSS-HALTS-OFF (18 Nov 2026), paper account only --- plan
    # docs/PLAN-2026-11-18-EVENING-BUILD.md section 6.5. Two switches, both False on paper: the
    # operator, about 10:33 and 12:00 ET on 18 Nov 2026, asked that paper trading not stop (his
    # words are copied in the CLAUDE.md entry the integrator writes).
    #
    # `paper_loss_halts_enabled` False: the three loss-triggered rules that stop trading
    # altogether -- the daily kill switch (`kill_switch_daily_loss_fraction`), the cumulative
    # drawdown halt (`drawdown_halt_fraction`) and the consecutive-losing-days halt -- compute their
    # readings and show them in the log, the API and the page, and halt nothing: no refusal row, no
    # latch armed or written, a latch file already armed is ignored (and obeyed again when the
    # switch is True). A settings row cannot do this: `config_table.BOUNDS` put zero outside the
    # allowed range for all four fractions, so it is code. R20, R21, R14, R16, the capability
    # ladder and the flatten window still stop trading on paper.
    #
    # `paper_friction_budget_enabled` False: R7 (the day's bid-ask budget) is not enforced for a
    # real-tier `long_term` BUY on a paper profile, and for nothing else -- a promoted
    # `opening_drive` or `macd_rsi`, the untagged news path, a shadow-tier candidate, the Strategy
    # Lab and the older exit replay keep R7 (`RuleContext.r7_enforced`, set by `Engine._rule_context`
    # and, since REPLAY-R7 of 24 Nov 2026, by the nightly rule loop's replay for a `long_term` rule
    # from the rule's own frozen config: `replay._r7_is_off_for`, a copy of the engine's predicate).
    #
    # **Paper only, and enforced**: `PAPER_LOSS_HALTS_PINNED` and `PAPER_FRICTION_BUDGET_PINNED`
    # hold a prod profile (or any real-money venue's credentials) at True, judged with `is not
    # True`; the readers `paper_loss_halts_off` / `paper_r7_off` are a second lock (off only when
    # the value `is False` AND the profile is paper). Rollback needs no deploy and is one row each
    # to SET, not clear: `paper_loss_halts_enabled` true, `paper_friction_budget_enabled` true
    # (`PAPER_LOSS_HALTS_ROLLBACK`, `PAPER_FRICTION_BUDGET_ROLLBACK`; `standing_rollback_rows`
    # keeps them), then a restart. Both keys are NEW: no stale row can outrank them. **Not claimed:
    # any edge; what this costs is stated in the plan section 6.5 and the CLAUDE.md entry.**
    "paper_loss_halts_enabled": False,
    "paper_friction_budget_enabled": False,
    # --- the opening drive (F23), a lab strategy ---
    # Every number here is a policy, not a measurement, and the module docstring
    # in shadow_learning/compute/opening_drive.py says what the measurements actually were: an
    # independent review of opening-range breakout on TSLA over 60 sessions gave
    # n=57, a 56.1% hit rate and t=1.58, with an unconditional long from the
    # same entry returning +0.231% -- so most of the apparent effect is drift.
    # It is built because it fires on a clock and therefore collects graded
    # observations on days when the news path (about 33% of cycles against a 75%
    # bar) collects none.
    "opening_drive_enabled": True,
    # TREND-STRENGTH (29 Oct 2026), record-only. ADX(14) off the same five-minute chart the
    # chart gate reads, attached to the drive's own reading and nothing else -- it gates no
    # fire and chooses no direction, exactly the discipline `shock.py`'s own detector uses.
    # Why it needs no prod pin of its own: `read_drive` already refuses outright on a prod
    # profile (line ~1316, "the opening drive ... does not run where the operator's own money
    # can move") before any code that reads this key is reached, so there is nothing for a pin
    # to protect that the drive's own prod refusal does not already cover. Research:
    # docs/audit/research/integration-design-volume-adx-2026-10-29.md.
    "trend_strength_enabled": True,
    # --- R17 for Tesla deliveries releases ---
    # True (the default, approved by the operator 30 Sep 2026): a deliveries
    # release refuses a new position only in an INTRADAY window from the
    # release minute (30 minutes, 09:01-09:31 for a 09:01 release), because the
    # bot is flat by 15:40 and cannot be holding when the number prints. False
    # is the rollback: the old window of two days before to one day after,
    # which blacked out Wed 30 Sep 09:01 to Sat 3 Oct 09:01. Earnings keep
    # their own day window whatever this says, and so do macro releases. Read
    # by `risk/rules.py` (R17) and `app.py`'s event-window readers.
    "deliveries_blackout_intraday": True,
    # --- R17-SAME-DAY (19 Oct 2026): R17's EARNINGS blackout, opened for same-day trades ---
    # "same_day" (the paper default): inside the earnings window (three days before the report
    # to one day after) R17 allows a new position EXCEPT on the report's own Eastern trading day
    # from 14:00 ET until the report time; and because the session-end flatten closes every lot
    # the same day (15:40; 15:30 on the two days before a release and on the day of an
    # after-the-close release), the "contract lives through
    # the report" half of R17 is lifted for those entries too. "full": today's R17 -- every new
    # position inside the window refused, and the spanning half applies. Deliveries and macro
    # windows are untouched by either. The operator, 19 Oct 2026: "Open R17 on paper, same-day
    # only". Paper only and enforced: a prod profile, or any real-money venue's credentials,
    # runs "full" whatever a row or a line says (`R17_PINNED`). Rollback needs no deploy: SET the
    # row `earnings_blackout_mode` "full" (or `TBOT_EARNINGS_BLACKOUT_MODE=full`) and restart;
    # `standing_rollback_rows` keeps that row from a bare `config_sync --apply`. The key is NEW,
    # so no old default can have seeded a stale row. Read by `tbot.data.events.
    # earnings_blackout_mode`, the one reader. NOT a measured edge: docs/r17-same-day.md.
    "earnings_blackout_mode": "same_day",
    # When the drive may first enter, in minutes after the OFFICIAL session
    # open, not a wall clock: 09:31 on a normal day (the first final one-minute
    # bar closes then), and unchanged on a 13:00 half day because the open does
    # not move -- which a hard-coded "09:31" would also get right today and
    # would stop getting right the moment an open ever shifts.
    #
    # **The rollback is 16.0 (09:46, the old start), set where it is obeyed --
    # and editing THIS default is not where.** ``ConfigTable.seed`` writes every
    # default as a settings row on the first boot with Postgres reachable, a row
    # outranks a default, so once seeded (as 1.0) an edit of this line alone
    # changes nothing on the running bot; the only trace is a WARNING that the
    # table overrules the built-in value. The two rollbacks that work, each
    # proved through ``apply_overlay`` by
    # ``test_editing_the_default_alone_did_not_roll_the_drive_back_once_the_row_was_seeded``:
    #   1. ``TBOT_OPENING_DRIVE_FIRST_ENTRY_MIN=16.0`` in the service
    #      environment (an environment value outranks a row), then restart; or
    #   2. set the settings row ``opening_drive_first_entry_min`` to 16.0, then
    #      restart. (Editing this default to 16.0 AND clearing the 1.0 row with
    #      ``python -m tbot.storage.config_sync --apply`` also works.)
    #
    # The operator asked for 09:31 five times between 28 Sep and 3 Oct 2026 and
    # said "Go" to it on paper (one contract, every risk and cost rule
    # unchanged). The evidence does NOT say it pays: on eight years of the
    # underlying the drive's rule shows no measurable difference between start
    # times (09:31 -6.6 bp, n=1,038; 09:46 +2.2 bp, n=1,628, neither
    # distinguishable from zero), and the round-trip spread is wider at the
    # open ($5.00 at 09:31 against $3.00 at 09:46, three mornings). It is built
    # because it was asked for, and it is recorded as an unproven choice.
    #
    # **A NEW key, deliberately.** It replaces ``opening_drive_start_min``
    # (16.0). The settings table holds a row ``opening_drive_start_min = 16.0``
    # and a row outranks a default (``storage/config_sync.py``), so changing the
    # old key's default would have changed nothing on the running bot. The old
    # key is retired -- not in DEFAULTS, so its row is refused with a complaint
    # and read by nothing, and ``ConfigTable.purge_excluded`` deletes it -- and
    # this one has no row, so its default arrives at the next start.
    #
    # What the old key's floor of 15 protected is not lost: the book the entry
    # is priced from must have been captured after the official open. That is
    # checked where the book is in hand (``opening_drive.book_refusal``, called
    # by ``select_contract``) from the book's own capture time for a source that
    # stamps it (Webull), and by the old arithmetic (``ASSUMED_DELAY_S``, 900 s)
    # for any source whose age is only assumed.
    "opening_drive_first_entry_min": 1.0,
    # 09:58 in prod -- twelve minutes, the strategy as designed and measured.
    # On paper it runs to 15:00, because a 12-minute window makes a second entry
    # arithmetically impossible however high the fire cap is set: the position
    # from the first closes at ~11:50 and the session has four hours left with
    # nothing able to trade. That was the real blocker, not the cap.
    #
    # 15:30 on paper -- ten minutes inside the 15:40 flatten. Operator,
    # 2026-09-17: "try max with paper trade all day ... when the market is open
    # do it."
    #
    # This was 13:30, chosen so the LAST entry could still complete a full
    # 2-hour hold before `close_before_end_min` flattens the book. That is the
    # right boundary for measuring the 2-hour strategy cleanly, and the wrong
    # one for an operator who wants the session used: it left 2h10m of every
    # session in which nothing could be opened at all.
    #
    # The trade is stated rather than hidden. An entry after 13:40 is cut short
    # by the flatten -- 15:30 gives a 10-minute hold, not 2 hours -- so those
    # are observations of a SHORTER hold, not of the strategy as designed. They
    # are still real, graded observations; they simply have to be separated by
    # realised hold length when the record is read, which is why the shadow
    # scorer records the hold each trade actually got rather than the hold it
    # was promised.
    "opening_drive_end_min": 360.0,
    # The move from the official open that arms the entry. TSLA's opening half
    # hour averages 35.8 bp per five-minute bar against 11.4 bp at 14:00, so
    # 30 bp is under one opening bar of movement: this selects the direction of
    # an ordinary opening, it does not identify an unusual one.
    #
    # DRIVE-TRIGGER (13 Oct 2026): 0.0015 (0.15%) on paper, 0.0030 on prod. The operator, on the
    # trigger: "That 0.3% is too much, right? That will make you a lot of money. You have to
    # understand where will that move. Before it moves, you have to buy." and "I don't want it to
    # move after it moved." What was measured (docs/drive-trigger.md): on 13 Oct the 0.30%
    # trigger was crossed by the first five-minute bar and the first order came at 12:59 because
    # the contract funnel found no contract, so an earlier trigger moves a fire by minutes at
    # most, and it may add noise entries. NO EDGE IS CLAIMED; this is the operator's decision on
    # paper money, built so it can be measured.
    #
    # **Paper only, and enforced**: `DRIVE_PROD_FLOORS` holds a prod profile (or any real-money
    # venue's credentials) at no lower than 0.0030 whatever a row or a line says. The way back
    # is ONE row to SET -- `opening_drive_move_threshold` 0.0030, or `TBOT_OPENING_DRIVE_MOVE_
    # THRESHOLD=0.003` -- then a restart; `DRIVE_TRIGGER_ROLLBACK` keeps that row from a bare
    # `config_sync --apply`. The key is OLD: every settings table seeded before this change holds
    # a row of 0.003, which outranks this default, so the boot names it and the command that
    # clears it by name (`tbot.app._report_drive_trigger`); a value cannot tell that seeded copy
    # from a deliberate rollback, and the boot line says so.
    #
    # Where else the number is read, and what moved with it (declared, not accidental): the
    # re-fire's move change is its own key below (`drive_refire_min_move_change`, 0.003) and does
    # NOT follow this one; the entry-arm shadow reads this key through the shipped defaults, so
    # its registry hash is a new registry; the pre-market predictor's `GAP_MIN` is a separate,
    # pre-registered constant and stays 0.0030.
    "opening_drive_move_threshold": 0.0015,
    # The drive's share of the desk's per-contract cap (R2's 25% of the float,
    # bounded by `max_cost_per_contract`): 1.0, i.e. up to R2's cap and never
    # more. It was half (`opening_drive_max_cost_fraction`, 0.50) until
    # 2026-10-01, and on a $764.44 float that was $95.55, a budget at which the
    # drive found no put all of a Wednesday. The operator approved the whole
    # cap. R2 still refuses any order above it, and the code caps this at 1.0.
    #
    # **A NEW key, deliberately.** The settings table holds a row
    # `opening_drive_max_cost_fraction = 0.5`, and a row outranks a default
    # ("a row seeded from an old default is never revisited",
    # `storage/config_sync.py`), so raising the old key's default would have
    # changed nothing on the running bot. The old key is retired -- not in
    # DEFAULTS, so its row is refused with a complaint and read by nothing --
    # and this one has no row, so its default arrives at the next start.
    "opening_drive_budget_share": 1.0,
    # How old the newest five-minute bar may be before the move reads as
    # unknown. Measured against the live vendor rather than argued from bar
    # lengths -- 600.0 was the argued number and it was wrong.
    #
    # Sampled every 20 seconds through 09:48-09:54 ET on 2026-09-08, the newest
    # bar's age at the moment of fetch ran from 2.95 to 7.61 minutes: the feed
    # publishes the bar still forming, and replaces it with the next stamp about
    # 2.9 minutes after that stamp. The loop's bar reader caches for a further
    # 180 seconds, so the worst age a cycle can actually see is 10.61 minutes.
    # A 10-minute bound sat underneath that and would have refused the drive on
    # a slice of ordinary cycles for a reason that had nothing to do with the
    # market.
    #
    # 780 seconds is 13 minutes: above the measured worst case with about two
    # minutes of margin, and below the 900-second STALE_BAR_LIMIT_S at which the
    # chart reads as absent anyway, so the drive can never be the one component
    # still trusting a series the rest of the system has given up on.
    "opening_drive_max_bar_age_s": 780.0,
    # How many times the drive may fire in one session. **One**, and the
    # attempt to raise it is recorded here because the evidence for doing so was
    # misread and the misreading is the interesting part.
    #
    # The ledger shows fourteen refusals reading "opening drive: already fired
    # today", and they were taken for fourteen lost entries. They are not. Their
    # timestamps are consecutive one-minute cycles after a SINGLE fire, running
    # out the 12-minute window:
    #
    #     2026-09-14  fired 09:47:29, then refused at 09:48, 09:49 ... 09:57
    #     2026-09-15  fired 09:53:49, then refused at 09:54 ... 09:57
    #
    # `read_drive` re-evaluates every cycle, and the move from the official open
    # still qualifies a minute later because it is the same move. So raising the
    # cap does not buy more signals -- it buys the SAME signal again at the next
    # cycle, a minute apart and a few cents different, until the position slots
    # fill. That is double-sizing one thesis, not collecting two observations,
    # and it concentrates risk on exactly the signal that has already been
    # taken.
    #
    # The window is twelve minutes wide and the strategy is "the opening drive".
    # There is one of those per session by construction. More trades have to
    # come from somewhere else -- a second strategy, or the news and chart path
    # that has produced no thesis in 683 refusals -- and not from firing this
    # one repeatedly at itself.
    #
    # The key stays because `OpeningDriveLog` now keeps a durable COUNT rather
    # than a boolean, which is strictly better bookkeeping and is what makes the
    # "already fired" message able to say how many times.
    # Three on paper, one in prod. The operator asked twice for more than one
    # trade a session, and this is the version that is defensible.
    #
    # What was reverted on 2026-09-15 was firing again SIXTY SECONDS later on
    # the same reading -- that is the first trade in double size, not a second
    # observation. What is permitted here is a re-entry that is a genuinely new
    # signal, and `OpeningDriveLog.blocked` enforces both halves: at least
    # `drive_refire_min_gap_min` since the last fire, so the previous position
    # has had its full hold and its outcome is a separate fact; AND the move
    # from the open must have changed by at least one threshold, which covers
    # continuation and reversal alike while excluding "the same move, later".
    #
    # Eight on paper. Three was what a 120-minute gap allowed across a
    # 09:46-13:30 window; at a 30-minute gap across 09:46-15:30 the clock would
    # allow twelve, and eight is set below that deliberately so the binding
    # constraint is the MOVE condition and the five position slots, not this
    # number. A cap that never binds is not a limit, but a cap that binds before
    # the real guards do would hide which guard is actually working.
    #
    # The day's hard ceiling is elsewhere and unchanged: `max_trades_per_day` is
    # 20 and R16 enforces it across every strategy, not just this one.
    #
    # 2026-10-13, operator: "Max trades per day make it 15" (the day's ceiling,
    # above) and the drive's own count is set to the same 15: 8 -> 15 on paper.
    # Prod is clamped to 1 by `PROD_CEILINGS` and that is unchanged. **What the
    # number is, measured and stated so it is not mistaken for a target:** the
    # 30-minute re-fire gap below allows at most 12 fires across the 09:46-15:30
    # window, so 15 is a cap that the clock never reaches -- the move-change
    # condition, the five position slots, R7's friction budget (about 5 to 6
    # round trips on a $17.24 day) and `max_trades_per_day` (15, R16) are the
    # limits that actually bind, which is the right way round. It equals the
    # day's trade ceiling so the drive is never the thing that stops a day the
    # other guards still allow. A stale row of 8 outranks it (see the key above).
    # FRIDAY-MODE (19 Oct 2026): 15 -> 1, with `max_trades_per_day`. A fire cap above the day's
    # trade cap is a number nothing can reach (`tests/test_the_operator_caps.py`), and "fires 0
    # of 1" keeps the page honest. Prod was already 1. REVERTED, the operator, 27 Oct 2026 (with
    # `max_trades_per_day`, the same coupling that moved them together on 19 Oct, now undone
    # together): 1 -> 15, back to the 13 Oct 2026 value. Prod is unaffected either way: it is
    # clamped to 1 by `PROD_CEILINGS` directly, not through this default.
    "opening_drive_max_fires_per_day": 15,
    # 30 minutes. It was 120 -- deliberately equal to `max_hold_hours` -- so the
    # previous position had closed and its outcome was a separate fact before
    # another could open. **Five concurrent slots removed that reason.** The
    # positions no longer have to queue, so the gap no longer has to cover a
    # hold; it only has to be long enough that the next reading is a genuinely
    # new one rather than the same bar re-read.
    #
    # The real guard against re-trading one signal was never the gap, it is the
    # move-change condition beside it: the move from the open must have shifted
    # by a full `opening_drive_move_threshold` (0.3%) since the fire that was
    # recorded. That is what makes a re-fire new information -- continuation or
    # reversal -- and it is unchanged. The gap is the cheap second check.
    #
    # 30 minutes over a 09:46-15:30 window admits up to twelve fires, so the
    # MOVE condition and the five position slots become the binding limits
    # rather than the clock -- which is the right way round.
    #
    # Not in PROD_CEILINGS, and it cannot be: a LONGER gap is the safer one, and
    # the clamp there is `min`, which would shorten it. Prod does not need it --
    # `opening_drive_max_fires_per_day` is clamped to 1 there, so there is never
    # a second fire for a gap to gate.
    #
    # DRIVE-TRIGGER (13 Oct 2026): 1.0 on paper, 30 on prod. The operator asked on 13 Oct that
    # the 30-minute gap between one fire and the next be removed (the transcript is speech to
    # text, and the word for gap came out as another word). **1.0, the floor of
    # `config_table.BOUNDS`, and never 0**: a
    # zero deletes the time half of the guard outright (`OpeningDriveLog.blocked` tests
    # `min_gap_min > 0` before it measures anything) and re-opens the 15 Sep 2026 defect, one-
    # minute cycles firing on one reading, the first trade in double size. One minute is one
    # fresh one-minute bar. The MOVE half stands exactly as it was: a re-entry needs the move
    # from the open to have changed by `drive_refire_min_move_change` (0.15% when the chart
    # agrees, `drive_refire_min_move_change_when_chart_agrees`) since the fire on record, in
    # the direction the fire was taken once `drive_refire_directional` is on.
    #
    # What the removed gap lets happen: a second, third and later lot may be bought on each new
    # 0.15% extension of the move, in the SAME direction as the first, in a steady rally -- a
    # pyramid into strength, the same shape as buying after the move that the operator asked the
    # trigger to avoid. The clock no longer bounds it. What does: five position slots (R15),
    # the per-position share (R2, 0.40 on paper), the total exposure cap, R7's daily friction
    # budget (about five round trips a day on a $304 float) and R16's 15 trades a day.
    #
    # **Paper only, and enforced**: `DRIVE_PROD_FLOORS` holds a prod profile at no less than 30
    # whatever a row or a line says (a LONGER gap is the safer one, so it is a floor, not a pin).
    # The chart-agrees gap below can only SHORTEN this one (`read_drive` takes the smaller), so
    # it is moot at 1.0. The signal desk used to read THIS key; it reads
    # `signal_desk_refire_min_gap_min` now, because the desk has no move half to lean on.
    # Rollback is ONE row to SET: `drive_refire_min_gap_min` 30.0 (`DRIVE_TRIGGER_ROLLBACK`).
    "drive_refire_min_gap_min": 1.0,
    # The signal desk's own re-fire gap (DRIVE-TRIGGER, 13 Oct 2026): how long after a fill a
    # same-direction re-entry on ONE tag's reading waits (`signal_desk._refire_held`). It read
    # `drive_refire_min_gap_min` until the operator asked for that gap to go; the desk has no
    # move-change half, so at one minute a tag whose reading stays up would be bought again on
    # every cycle, the 15 Sep defect on a path nobody asked to loosen. 30 is what it was.
    "signal_desk_refire_min_gap_min": 30.0,
    # --- CHART-GATE (13 Oct 2026): the drive reads the five-minute chart before it buys ---
    # The operator: "It has to look into the graphs ... before it makes trade", "whenever you
    # think it is going up and if you think that it's going down you have to sell it", "We can
    # increase number of trades, right?". The drive fired on ONE input, the move from the open
    # clearing +/-0.30%; it read no indicator. With this on, after the move clears and before a
    # contract is chosen it reads the five-minute chart from CLOSED bars only and buys only when
    # the chart agrees with the move: (a) the MACD(12,26,9) histogram has the move's sign and
    # has not shrunk against the previous closed bar, (b) the last closed close is on the move's
    # side of its `chart_gate_ema_period`-bar EMA, (c) RSI(14) is not exhausted (under
    # `chart_gate_rsi_ceiling` going up, over `chart_gate_rsi_floor` going down). A chart that
    # cannot be read refuses, with the reason named. A veto never creates a trade.
    #
    # **No chart indicator has been shown to have an edge on this bot's trades** (the
    # repository's own 60-session opening-range study had t=1.58; its 2,014-session study found
    # reversal exits worse than a plain hold). This is the operator's decision, built so that it
    # can be measured, and it claims nothing. Paper account only: `CHART_GATE_PINNED` holds a
    # prod profile (or any real-money venue's credentials) at OFF and the gap at 30 whatever a
    # row or a line says. Rollback needs no deploy: SET the row `chart_gate_enabled` false (a
    # row to keep, not to clear: `standing_rollback_rows`), then restart.
    "chart_gate_enabled": True,
    # WHAT THE GATE DOES WITH ITS VERDICT (14 Oct 2026; the paragraph above describes `veto`).
    # `off`: the chart is not read. `record`: it is read on every drive read, the verdict is
    # recorded on the reading, the order, the drive log and the page, and it NEVER turns a fire
    # into a refusal -- an unreadable chart included. `veto`: a vetoed or unreadable chart
    # refuses, as it did at 4453217. Paper ships `record`, on the operator's words ("If it is not
    # able to buy, then there's an issue with your thing, right?", "Before it moves, you have to
    # buy"): the measured replay said the veto proposed 36% to 51% fewer entries, refused 70% of
    # the readable ones and passed the entries that did worse. A decision, not a finding. The one
    # row back is `chart_gate_mode` veto. `chart_gate_enabled` stays the master switch: False is
    # `off` whatever this says (`tbot.shadow_learning.compute.opening_drive.chart_gate_mode` is the one reader).
    # A prod profile keeps `veto` here (`CHART_GATE_PINNED`) and is `off` through the switch.
    "chart_gate_mode": "record",
    # The pre-registered numbers, not fitted to anything (bounds: `CHART_GATE_RANGES`).
    "chart_gate_rsi_ceiling": 75.0,
    "chart_gate_rsi_floor": 25.0,
    # A number of five-minute bars, held as a float so that a typo such as `20.5` in a line or a
    # row is read (and rounded to a whole bar count) rather than raising at boot; the reader
    # rounds it.
    "chart_gate_ema_period": 20.0,
    # The ONE place this change adds trades: the re-entry gap after a fire, used only when the
    # gate is on and has just passed. 30 (`drive_refire_min_gap_min`) otherwise, and always on
    # prod. The daily cap and every other gate are untouched. The signal desk keeps reading
    # `drive_refire_min_gap_min`: it is not chart-gated and its hold is not shortened.
    "drive_refire_gap_chart_agrees_min": 10.0,
    # The SECOND condition on a re-fire, which is what actually stops one in the same direction:
    # the move from the open must have changed by this much since the fire on record ("the move
    # is +0.77% against +1.04% when it fired -- the same signal, not a new one"). A fraction of
    # the open, like `opening_drive_move_threshold`: 0.003 is 0.30%. It was READ by
    # `read_drive` and the entry-arm shadow since 15 Sep but never DECLARED here, so no
    # `TBOT_*` line and no settings row could reach it (a wiring audit, 13 Oct 2026); the reader
    # fell back to the move threshold, which is the same 0.003 on every shipped configuration.
    # Declared now, at 0.003, with bounds 0.05% to 0.60% (`CHART_GATE_RANGES`) and pinned at
    # 0.003 on a prod profile (`CHART_GATE_PINNED`). One consequence: a row that moves the
    # threshold alone no longer moves this with it.
    "drive_refire_min_move_change": 0.003,
    # PAPER ONLY, and used only when `chart_gate_enabled` is on and the chart has just agreed
    # with this move: the smaller change that makes a re-entry "a new signal". 0.0015 is 0.15%,
    # half of the above (bounds 0.05% to 0.30%). Never larger than `drive_refire_min_move_change`
    # (the reader takes the smaller of the two, so this can only shorten the wait), and 0.003
    # again on prod. It is the operator's request for more trades ("We can increase number of
    # trades, right?") and it adds none by itself: the daily cap, R7's friction budget, the cost
    # gate, the cool-off after a profitable sale and one position per contract all still apply.
    "drive_refire_min_move_change_when_chart_agrees": 0.0015,
    # Whether the re-fire's move condition is ONE-SIDED. The rule was symmetric by design
    # ("covers both continuation and reversal"): any change of 0.30% from the fire on record is
    # "a new signal". 13 Oct 2026: the first call fired at +1.04%, the move FADED to +0.64%,
    # |0.64 - 1.04| = 0.40% cleared the bar and a second call was bought while the first was
    # down $26 and the stock was sliding. A fade toward the open is momentum draining, not a new
    # bullish signal. True (paper): on the side the last fire was taken, a re-entry needs the
    # move to have EXTENDED by the change; a fade is refused and said so; a move across the
    # open is a reversal and stays a new signal. False is the symmetric rule exactly as it was
    # and is what a prod profile runs, whatever a row or a line says (`CHART_GATE_PINNED`):
    # the way back is one row, `drive_refire_directional` false. Independent of the chart gate.
    "drive_refire_directional": True,
    # --- MACD/RSI (18 Oct 2026): the operator's own reversal rule, run on PAPER money ---
    # The operator, 18 Oct 2026: "can you do a detailed research on just use macd rsi to buy a
    # sell the options you can make money out of it. beacuse when macd and rsi at lowest and
    # buy it will go up and sell max money and when macd and rsi in top it iwll come down you
    # can buy puts you can make money. detect when flat and ignore." and then "dont implement
    # all just implement this macd and rsi end to end to make money" and "make existing stable
    # and make sure macd adn rsi works for tmw". What is built (docs/macd-rsi.md): an isolated
    # proposer beside the opening drive that reads the newest CLOSED five-minute TSLA bar and
    # buys a CALL on RSI(14) at or under `macd_rsi_rsi_low` with the MACD histogram under zero
    # and just turned up, a PUT on the mirror at `macd_rsi_rsi_high`, and ignores the reading
    # (recorded `flat-ignored`) when ADX(14) is under `macd_rsi_adx_flat`. Every order still
    # goes through `risk.rules.evaluate` (every rule in `risk.rules.RULES`, R17 and R18 included).
    #
    # **NOT A MEASURED EDGE, and nothing here claims one.** The repository's own study
    # (`docs/audit/research/entry-timing.md`, 2,014 sessions of 1-minute TSLA bars, run 5 Oct
    # 2026, pre-registered) found +0.58 bp at 30 minutes (t +0.25) for a near cousin of this
    # entry and a "sell when RSI/MACD reverse" exit at -4.77 bp (t -1.68), worse than a plain
    # hold; nothing cleared |t| 2.4 or the 4.6 bp economic floor. The literal rule has NOT been
    # measured on a long history. It runs because the operator decided to run it on paper
    # money: a hypothesis acted on by decision, with its sample far below the 30-window floor.
    #
    # **Paper only, and enforced**: `MACD_RSI_PINNED` holds a prod profile (or any real-money
    # venue's credentials) at OFF for both switches, whatever a row or a line says. **All twelve
    # keys are NEW**, so no stale settings row seeded from an old default can outrank them and
    # there is nothing to clear at deployment. Rollback needs no deploy and is ONE row to
    # SET, not clear: `macd_rsi_enabled` false (a settings row or `TBOT_MACD_RSI_ENABLED=
    # false`), then a restart; `standing_rollback_rows` keeps that row (and the exit switch's)
    # from a bare `config_sync --apply`, because the shipped default IS the decision and
    # deleting the row would re-seed it.
    "macd_rsi_enabled": True,
    # The one new exit rung, `ExitReason.MACD_RSI`: a CALL lot IN PROFIT (a fresh printed bid
    # above the price paid) is sold when RSI has just crossed up through `macd_rsi_rsi_exit`
    # or the histogram has turned down on a bar that closed after the fill; a PUT lot the
    # mirror. It applies only to lots this strategy opened and never sells at or under the
    # price paid. ON on paper, pinned OFF on prod; the way back is this row set false.
    "macd_rsi_indicator_exit_enabled": True,
    # The rule's six dials (bounds: `MACD_RSI_RANGES`, read by both doors and by
    # `shadow_learning.compute.macd_rsi._PARAM_RANGES`, which a test holds equal). 30 / 70 are the textbook
    # RSI lines the operator's "lowest" / "top" were read as; 50 is the centre line the exit
    # watches for (a PUT lot uses 100 minus it); ADX under 20 is the textbook "no trend" line
    # the operator's "detect when flat and ignore" was read as. None was fitted to a trade.
    "macd_rsi_rsi_low": 30.0,
    "macd_rsi_rsi_high": 70.0,
    "macd_rsi_rsi_exit": 50.0,
    "macd_rsi_adx_flat": 20.0,
    # The signal window, in minutes after the official open, on the bar's CLOSE: 5 is 09:35, the
    # first closed five-minute bar of the session (the operator's decision, 18 Oct 2026: the
    # indicators' warm-up is carried over from the previous sessions' bars, so the first bar has
    # a history to be read against), and 330 is 15:00, never later than the session close (an
    # early-close day ends at 13:00).
    "macd_rsi_first_signal_min": 5.0,
    "macd_rsi_last_signal_min": 330.0,
    # Entries per Eastern day, an int, in `_CEILINGS` (a sign typo refuses rather than loosens).
    # There is no `ENV_RANGES` entry on purpose, as for `opening_drive_max_fires_per_day`. Ten on
    # paper (the operator's decision, 18 Oct 2026; the row-door bound is 1 to 15). The day's
    # other caps (R16's trades a day, concurrent exposure, buying power) still apply, and they
    # bind first: this is a ceiling the clock and those caps may never reach, not a target.
    # FRIDAY-MODE (19 Oct 2026): 10 -> 1, with `max_trades_per_day` (the same guard as the drive's
    # fire cap). The strategy is pinned off on prod. REVERTED, the operator, 27 Oct 2026 (with
    # `max_trades_per_day` and `opening_drive_max_fires_per_day`, the same three-way coupling,
    # undone together): 1 -> 10, back to the 18 Oct 2026 value. Not part of the 13 Oct
    # `CAP_KEYS`/`PREVIOUS_CAPS` mechanism (that one only ever named the drive's two and the
    # position fraction) and never part of FRIDAY-MODE's old-default stale-row story either: the
    # live bot never ran FRIDAY-MODE's code, so no settings row was ever seeded at 1 for this key.
    "macd_rsi_max_fires_per_day": 10,
    # Minutes before a contract this strategy has just sold may be bought again; zero is inside
    # the range and means no cool-off. Entry-side only.
    "macd_rsi_cooloff_min": 15.0,
    # The per-trade target the operator asked for ($30 to $40 a trade; bounds 20 to 40): a
    # MACD/RSI lot is sold when a fresh, printed, two-sided bid is at least the price paid plus
    # this many dollars a contract (a contract is 100 shares, so 30.0 is $0.30 a share). For
    # those lots it REPLACES the global $12 quick-profit tier; every other lot keeps the tier.
    # Paper only because the whole strategy is pinned off on a prod profile (`MACD_RSI_PINNED`),
    # so this dial needs no pin of its own and is moot there. Not a measured edge: $30 is the
    # operator's number, and the rule's own evidence is the paragraph above.
    "macd_rsi_take_profit_dollars": 30.0,
    # Calendar days to expiry: the strategy's contract selection skips an expiry with FEWER than
    # this many days (an int, 0 to 30; zero admits the same-day expiry). The operator wants
    # longer-dated contracts -- less decay, so a $1 to $2 move in the stock pays the $30 to $40
    # target. A plain bounded dial like the others and paper only for the reason they are: the
    # whole strategy is pinned off on a prod profile (`MACD_RSI_PINNED`), so it needs no pin of
    # its own and is moot there. Not a measured edge; longer-dated contracts cost more premium
    # for the same delta, so fewer clear the cost gate and the budget, which is the trade made.
    "macd_rsi_min_dte": 5,
    # --- signal_desk's own tunable thresholds (LLM-CONSOLE, 13 Nov 2026) ---
    # mean_reversion's RSI band and macd_cross's strength floor are signal_desk-only
    # numbers (lab_signals.py) -- nothing else reads them, unlike the shared Regime
    # object momentum/negative_gamma/conviction depend on. Defaults match the
    # hard-coded literals these two signals used before this config path existed, so
    # shipping this key changes no live behaviour until the operator moves it.
    "signal_desk_mean_reversion_rsi_low": 30.0,
    "signal_desk_mean_reversion_rsi_high": 70.0,
    "signal_desk_macd_cross_floor": 0.20,
    # --- the long-term strategy (LONG-TERM, 27 Oct 2026) --- docs/long-term.md.
    # The operator, 27 Oct 2026 (quoted in full in docs/long-term.md section 9): "looks like the
    # strategies which we're using is not working. Let's go for long-term strategy where you can
    # buy max, you can use per contract as $1,000 and we can have 2,000 dollars at place. So what
    # you can do is you can buy maximum of $1,000 try to minimize short term, go with the long
    # term, something like 1 month, from 2 weeks to 1 month, or more, whatever it is, and make
    # sure that once you make profit of 10 or 20% profit from there, you can sell it to make a
    # profit. Again, you can buy puts, calls, whatever it is. So can you try all the different
    # things?"
    #
    # What is built: an isolated proposer beside the drive and MACD/RSI, its own exit function
    # (never `should_exit`, which must stay unconditional about overnight flatten for every
    # other strategy), its own R20 daily cap (decoupled from R16's one-trade-a-day), its own
    # record and read-only panel.
    #
    # **NOT A MEASURED EDGE.** `docs/audit/research/long-term-strategy.md` Part A: on 21 real
    # sessions (below the 30-session floor, one trending month), every real (non-oracle) variant
    # of this rule lost money at both bid and mid pricing. Credence 5% (3-10%); INSUFFICIENT,
    # not a finding. Direction source: the opening drive's own short-horizon read, reused --
    # UNPROVEN at this (multi-week) horizon; a dedicated test (5-day momentum vs the next 10-20
    # days, n=100-167, `docs/audit/research/long-term-signal-audit.md`) found a clean null. No
    # backtest of this strategy's real multi-week economics is possible from data on this
    # machine (`docs/audit/research/long-term-data-availability.md`); it is measured going
    # forward from when it starts trading, never validated by replay. It runs because the
    # operator decided to run it on paper money, the same precedent as MACD/RSI and Friday-mode.
    #
    # **Paper only, and enforced**: `LONG_TERM_PINNED` holds a prod profile (or any real-money
    # venue's credentials) at OFF, whatever a row or a line says. All eleven `long_term_*` keys
    # are NEW, so no stale settings row seeded from an old default can outrank them. Rollback needs no deploy
    # and is four rows to SET, not clear: `long_term_enabled` false, `long_term_capital_dollars`
    # 0, `long_term_max_cost_per_contract` 10 and `long_term_max_fires_per_day` 1
    # (`LONG_TERM_ROLLBACK`); `standing_rollback_rows` keeps them from a bare
    # `config_sync --apply`, because the shipped defaults ARE the decision. **Of the four rows,
    # only `long_term_enabled` false is an off switch** (then a restart; `long_term_mode` not `act`,
    # the tier switch, also stops new entries, and is not one of the four): R21 reads a capital of 0
    # as NO envelope, so that row alone REMOVES the cap, it does not stop an entry (PAPER-6).
    "long_term_enabled": True,
    # The strategy's overall capital envelope, in dollars (the operator's "$2,000 dollars at
    # place"): a DECLARED sizing ceiling for the picker, not a reservation of money -- the
    # actual protection against spending the same float twice is R2/R15/R7, evaluated fresh
    # against the live book for every candidate (CLAUDE.md section 4). Bounds: `LONG_TERM_RANGES`.
    "long_term_capital_dollars": 2000.0,
    # The most one contract may cost, in dollars (the operator's "per contract as $1,000"):
    # checked before any ranking (CLAUDE.md: "rank only what you can buy").
    "long_term_max_cost_per_contract": 1000.0,
    # The contract selection's expiry band, in calendar days to expiry: a minimum (the operator's
    # "2 weeks"), the expiry the picker prefers among survivors (the middle of "2 weeks to a
    # month"), and a maximum (the Friday-mode chain band ceiling -- no history exists past 60 DTE
    # today, A1 of the research note, so this is a forward ceiling, not a tested one).
    "long_term_min_dte": 14,
    "long_term_target_dte": 28,
    "long_term_max_dte": 90,
    # The operator's own "10 or 20% profit", as a tunable fraction, default at the middle (15%).
    # Bounds 5% to 30%.
    "long_term_take_profit_fraction": 0.15,
    # The builder's OWN addition, not the operator's literal instruction (he named no stop for
    # this strategy). CLAUDE.md section 4's risk culture never ships a position with no stop.
    # The builder's first guess was 25% (the operator's own PROFIT-TURN words, 13 Oct 2026: "stop
    # loss for minus 20%... not 50%, but 20% or 25%"). A dedicated parameter sweep (27 Oct 2026,
    # docs/audit/research/long-term-parameter-sweep.md, 1,800 cells) tested this exact dial
    # against 25%/30%/15%/none and recommended 20% as part of the least-contaminated real cell
    # closest to the operator's own stated preferences -- not because it is shown to profit (it
    # is not), but because it rests on more evidence than the builder's first guess. Bounds
    # 10-50%.
    "long_term_stop_fraction": 0.20,
    # The builder's OWN addition: "2 weeks to a month, or more, whatever it is" is not infinite.
    # 45 calendar days gives genuine room past "a month" without an open-ended position the
    # account can never close of its own accord. Bounds 14-90.
    "long_term_max_hold_days": 45,
    # This strategy's OWN daily-fire cap (an int, 1-10 since LONG-TERM-FIRES-10, 5 Nov 2026;
    # 1-5 before that), decoupled from R16's `max_trades_per_day` (which Friday-mode set to 1
    # for the OTHER proposers): a long-term fill must not compete with the drive's or MACD/RSI's
    # one trade a day for the same slot, in either direction.
    "long_term_max_fires_per_day": 10,
    # How many calendar days before a known Tesla earnings or deliveries date this strategy
    # flattens, WITHOUT the same-day-close exemption R17-SAME-DAY gives other proposers: a
    # multi-week hold cannot promise to be flat the same day a risk is identified. Bounds 1-10.
    "long_term_event_flatten_lead_days": 3,
    # LONG-TERM-SAME-DAY (18 Nov 2026, paper account only; plan docs/PLAN-2026-11-18-EVENING-BUILD.md
    # section 6.4, brief docs/audit/research/long-term-same-day-and-rules-2026-11-18.md). True: a
    # `long_term` lot is sold the day it is bought -- `long_term_exits.decide`'s last rung
    # (`LongTermExitReason.SESSION_END`) sells it inside the session-end flatten window (20 minutes
    # before the close, 30 before a release, from the exchange calendar), and a lot that opened on
    # an EARLIER Eastern day is sold at the first fresh printed bid. The target and the -20% stop
    # keep their own labels (the rung is last). No new `long_term` entry is opened in the last 10
    # minutes before the flatten (`LONG_TERM_LAST_ENTRY_BUFFER_MIN`). False is the old rule: a lot
    # is carried overnight, to its target, its stop, the 45-day ceiling or the event flatten.
    # **Not a measured edge**: this is the operator's risk rule; the replay on 20 days has no stable
    # sign (brief section 2). **Paper only, and enforced**: `LONG_TERM_SAME_DAY_PINNED` holds a
    # prod profile (or any real-money venue's credentials) at True -- the safer value, because the
    # rule only adds a sale and removes overnight gap risk (moot while `long_term_enabled` is
    # pinned off there). Rollback is one row to SET, not clear: `long_term_same_day_only` false
    # (`LONG_TERM_SAME_DAY_ROLLBACK`; `standing_rollback_rows` keeps it), then a restart. The key
    # is NEW: no stale settings row can outrank it.
    "long_term_same_day_only": True,
    # --- LONG-TERM-ONE-SIDE (wave 3, plan row 18; R22) --- no opposite-side `long_term` lot while one is
    # held: `tbot.risk.rules.r22_long_term_one_side` refuses a `long_term` call while a `long_term` put lot
    # is open and the reverse (a second lot on the same side stays allowed). It only refuses, so it holds on
    # EVERY profile: `LONG_TERM_ONE_SIDE_PINNED` holds a prod profile (or any real-money venue's credentials)
    # at True (moot while `long_term_enabled` is pinned off there). Not paper-only. Rollback is one row to SET,
    # not clear: `long_term_one_side_only` false (`LONG_TERM_ONE_SIDE_ROLLBACK`; `standing_rollback_rows`
    # keeps it), then a restart (the configuration is read once at boot). The key is NEW: no stale settings
    # row can outrank it.
    "long_term_one_side_only": True,
    # --- LONG-TERM-GATE-FIRST-SHADOW (wave 3, plan row 17) --- the record of what a gate-first picker would
    # have picked (the first contract in the live picker's own rank order that passes every risk rule). One row
    # on each cycle with a priced `long_term` pick; the walk runs only where the live pick was refused (an
    # allowed pick is a row with `walk_end` skipped). RECORD ONLY: it places no order, changes no pick and
    # writes no learner's input; the live picker is unchanged. Ships ON for paper. **Paper only, and
    # enforced**: `LONG_TERM_GATE_FIRST_PINNED` holds a prod profile (or any real-money venue's credentials)
    # at False. Rollback is one row to SET, not clear: `long_term_gate_first_shadow_enabled` false
    # (`LONG_TERM_GATE_FIRST_ROLLBACK`; `standing_rollback_rows` keeps it), then a restart. The key is NEW.
    "long_term_gate_first_shadow_enabled": True,
    # --- LONG-TERM-ENTRY-RECORD (24 Nov 2026) --- one dict, `meta["long_term"]["entry_record"]`, on the order of a
    # `long_term` buy: the gap, the climb and the distance from the day's high and low, the move the target and the
    # stop need, how far TSLA usually moves before the same-day sale (the `reach` group, option B), the ATM IV and its rank among earlier sessions, the call and put IV of a fixed window, and a COPY of
    # what the drive's chart, MACD/RSI and the chart regime said. RECORD ONLY: no order, limit, size, rule or setting
    # reads it (`tests/test_the_entry_record_reached_a_decision.py`). Ships ON. Not locked to paper in code: it has no
    # pin of its own, and `long_term` is held off on a prod profile by `LONG_TERM_PINNED`. Rollback is one row to SET,
    # not clear: `long_term_entry_record_enabled` false (`LONG_TERM_ENTRY_RECORD_ROLLBACK`; `standing_rollback_rows`
    # keeps it), then a restart. The key is NEW: no stale settings row can outrank it. Orders already written keep
    # their record.
    "long_term_entry_record_enabled": True,
    # --- LONG-TERM-PROFIT-FLOOR (24 Nov 2026, paper account only; brief docs/audit/research/long-term-profit-floor-
    # 2026-11-24.md) --- a lot is ARMED once a fresh printed bid has been at or above +`long_term_profit_floor_arm` of the
    # price paid (default +10%); an armed lot is sold at the first later fresh printed bid at or below +`long_term_profit_
    # floor_level` of the price paid (built-in 0.0: the price paid itself; the settings row of 25 Nov 2026 holds 0.05, E2:
    # `OPERATOR_SET_ROWS`). It is NOT a give-back from the peak. One rung in
    # `long_term_exits.decide` (7a: after the same-day sale, before the final hold), so it only turns a HOLD into a sale; the
    # target, the stop, the event flatten, the max hold and the same-day sale keep their labels, prices and timing. Its reason
    # is `long_term_profit_floor`, not a must-fill reason and not a profit sale. The engine remembers each lot's highest fresh
    # printed bid; a restart forgets it and does NOT re-derive it (a lot is armed again by the next fresh printed bid at the
    # arm level). **Not a measured edge**: hindsight on 19 lots, 2 of them changed, one window. **Paper only, and enforced**:
    # `LONG_TERM_PROFIT_FLOOR_PINNED` holds a prod profile (or any real-money venue's credentials) at False. Rollback is one
    # row to SET, not clear: `long_term_profit_floor_enabled` false (`LONG_TERM_PROFIT_FLOOR_ROLLBACK`;
    # `standing_rollback_rows` keeps it), then a restart. All three keys are NEW: no stale settings row can outrank them.
    # The numbers are read once at boot like the stop: a row needs a restart. Bounds: `LONG_TERM_RANGES`, and the level must
    # stay below the arm (`config_table.RELATIONS`).
    "long_term_profit_floor_enabled": True,
    "long_term_profit_floor_arm": 0.10,
    "long_term_profit_floor_level": 0.0,
    # --- the floor's pause (fix round, 24 Nov 2026; review finding 1): after a floor sale NO new `long_term` entry (any contract,
    # any side) for this many TRADING minutes (the PROFIT-TURN re-buy hold's length), refused in the engine's candidate loop beside
    # the last-entry buffer of the same-day sale, said as a routine note, and remembered across a restart from the ledger's floor
    # sales of the day. Without it every floor sale was followed, in its own cycle, by an entry in the neighbouring strike (5
    # entries and 3 floor sales against 2 entries and none with the floor off, in a 24-minute oscillation of 15%). Active only while
    # `long_term_profit_floor_enabled` is True (and the profile is paper). 0 is off (`LONG_TERM_PROFIT_FLOOR_PAUSE_ROLLBACK`; kept by
    # `standing_rollback_rows`). Bounds 0 to 60 (`LONG_TERM_RANGES`). A prod profile runs 0 (`LONG_TERM_PROFIT_FLOOR_PAUSE_PINNED`:
    # moot, `long_term` is off there). The sold CONTRACT has its own re-buy hold, `reentry_after_profit_cooloff_minutes`, whatever this says.
    "long_term_profit_floor_pause_min": 15.0,
    # --- LONG-TERM-SESSION-END-STALE (24 Nov 2026, paper account only; brief docs/audit/research/long-term-session-end-stale-bid-
    # 2026-11-24.md) --- a `long_term` lot that is DUE for the same-day sale and has had no fresh printed bid is, in the last
    # `long_term_exits.STALE_SALE_LEAD_MIN` (10) minutes before the calendar's close (15:50 on a full day, 12:50 on a 13:00 close),
    # offered for sale off the LAST KNOWN printed bid of today's session instead of being carried overnight against the operator's
    # same-day rule. **A stated exception to "long_term sells only off a fresh printed bid":** a LIMIT is struck from an old print
    # (the venue fills at its own bid; the print never is the fill). Reason `long_term_session_end_stale`, a must-fill reason (the
    # first offer is twice `exit_first_concession_ticks` under the print). One rung inside the due branch of `long_term_exits.decide`,
    # reached only through a keyword that the live exit stage alone passes; no new order site. Since 26 Nov 2026 it also covers the
    # event-flatten and max-hold holds of a lot that is due for the same-day sale. **Paper only, and enforced**: `LONG_TERM_SESSION_END_STALE_PINNED` holds a prod profile (or any real-money
    # venue's credentials) at False. Rollback is one row to SET, not clear: `long_term_session_end_stale_ok` false
    # (`LONG_TERM_SESSION_END_STALE_ROLLBACK`; `standing_rollback_rows` keeps it), then a restart. The key is NEW: no stale settings
    # row can outrank it. The defaults of this entry are the coordinator's; the operator has said nothing about this rung.
    "long_term_session_end_stale_ok": True,
    # --- R17-SPAN-LIFT (plan item L1, 7 Dec 2026, paper account only; brief docs/audit/research/R17-BRIEF-2026-12-07.md) --- R17's SPANNING half refuses any
    # contract whose expiry is on or after the next Tesla earnings date; `long_term`'s normal 28-day pick spans the report from Tue 29 Dec 2026 to Fri 22 Jan
    # 2027. His words of Sun 6 Dec 2026: 19:32:13 ET "there should be no blocking override" and, to the bot's restatement, 19:33:01 ET "Yes, no blocking".
    # With this switch on, that half is lifted for a BUY-only, real-tier `long_term` intent that passed the F2 gate (it carries `meta["long_term"]["rule"]`),
    # on a paper profile, while `long_term_same_day_only` is on and `earnings_blackout_mode` is `same_day` (`tbot.data.events.r17_span_lift_on`; the flag
    # is set by `Engine._rule_context` alone). The 14:00 ET cut-off of the report day, the deliveries and FOMC windows and the blind-calendar refusal stay.
    # **Paper only, and enforced**: `LONG_TERM_R17_SPAN_LIFT_PINNED` holds a prod profile (or any real-money venue's credentials) at False. Rollback is one row
    # to SET, not clear: `long_term_r17_span_lift` false (`LONG_TERM_R17_SPAN_LIFT_ROLLBACK`; `standing_rollback_rows` keeps it), then a restart. The key is
    # NEW: no stale settings row can outrank it, and it moves the frozen configuration (run `scripts/registration_pin_step.py check` before any registration).
    "long_term_r17_span_lift": True,
    # --- LONG-TERM-STOP-COUNT (24 Nov 2026; brief docs/audit/research/long-term-stop-count-and-pause-2026-11-24.md) --- two numbers,
    # BOTH OFF (0) as shipped, on every profile: nothing changes until a settings row is set (needs the operator's word, one setting at
    # a time; he has written no word about either, and his 18 Nov words about paper trading point the other way). A "stop" is exactly
    # the exit reason `long_term_stop` (never a manual Sell, the same-day sale, the profit floor, the target, the max hold or the event
    # flatten), counted once per lot, only when the lot is flat after the sale, on the Eastern date of the sale.
    # `long_term_max_stops_per_day`: no new `long_term` entry once this many stops have closed lots on the Eastern day (0 off; 0 to 10,
    # R20's cap is 10). `long_term_pause_after_stop_min`: no new `long_term` entry (any contract, any side) for this many TRADING
    # minutes after the latest stop, same session only (0 off; 0 to 60). Both only REFUSE an entry: exits are never held back. The
    # engine's candidate loop refuses (beside the floor's pause), so a refused candidate leaves no `long_term_prediction` row; a routine
    # note says why. Read once at boot: a row needs a restart. Rollback: both rows back to 0 (or cleared), then a restart: the default
    # IS the rollback, so `standing_rollback_rows` needs no entry. Not locked to paper in code: `long_term` is pinned off on prod
    # (`LONG_TERM_PINNED`), so the gate is unreachable there. A float 0.0 default is a restraint that is not applied, not a cost.
    "long_term_max_stops_per_day": 0,
    "long_term_pause_after_stop_min": 0.0,
    # --- LONG-TERM-FIRST-ENTRY (27 Nov 2026, paper account only; brief docs/audit/research/long-term-first-buy-0950-2026-11-27.md) --- R23
    # (`tbot.risk.rules.r23_long_term_first_entry`, the last of `RULES`): no `long_term` BUY before the exchange calendar's open plus this many
    # minutes on the Eastern date (09:50 ET on every session, a 13:00 half day too). A risk refusal, so a refused candidate keeps its
    # `long_term_prediction` row (`risk_allowed` 0, `refusing_rule` R23) and a refusal row: the evening table's 09:31 arm reads the rows refused
    # ONLY by R23. The direction is still read from 09:31 (`DIRECTION_FIRST_ENTRY_MIN` is untouched). Decided by his dialog answer "Live from
    # Monday" of Fri 27 Nov 2026, 14:27:50 ET (the bot's recommended "Watch-only first" was not the option he chose); the 20 minutes was picked
    # after the data was seen (a forking path), so the key is NOT tunable and no review may step it. Bounds 1.0 to 60.0 (`LONG_TERM_RANGES`);
    # at 1.0 the rule refuses nothing (the direction window opens at the same minute). Not locked to paper in code: the rule only refuses and
    # `long_term` is pinned off on a prod profile (`LONG_TERM_PINNED`), so there is no pin. Rollback is one row to SET, not clear:
    # `long_term_first_entry_min` 1.0 (`LONG_TERM_FIRST_ENTRY_ROLLBACK`; `standing_rollback_rows` keeps it), then a restart (read once at boot).
    # The key is NEW: no stale settings row can outrank it.
    "long_term_first_entry_min": 20.0,
    # --- LONG-TERM-STOP-2READINGS (27 Nov 2026, paper account only; brief docs/audit/research/long-term-stop-2readings-2026-11-27.md) --- the
    # `long_term` stop sells at the SECOND fresh printed bid in a row at or under -`long_term_stop_fraction`, or at once at or under
    # -`long_term_stop_hard_fraction`. The engine keeps each lot's previous fresh printed bid (a stale cycle neither counts nor resets; a lot
    # opened before this process started gets the plain stop) and hands it to `long_term_exits.decide`. Decided by his dialog answer "Live from
    # Monday (Recommended)" of Fri 27 Nov 2026, 14:27:50 ET. **Not a measured edge**: a stop change is in the dead family
    # `exit_tuning_on_current_entries`; the replay's gain rests on 2 or 3 lots. **Paper only, and enforced**:
    # `LONG_TERM_STOP_SECOND_READING_PINNED` holds a prod profile (or any real-money venue's credentials) at False at every door. Rollback is one
    # row to SET, not clear: `long_term_stop_second_reading` false (`LONG_TERM_STOP_SECOND_READING_ROLLBACK`; `standing_rollback_rows` keeps it),
    # then a restart. The hard line must be ABOVE the stop: with the hard line at or under the stop (a later stop row of 0.15 or 0.20) the rule
    # reads itself OFF (the plain stop) and says so once at ERROR; it is deliberately not a `config_table.RELATIONS` entry, which would REFUSE his
    # stop row. Both keys are NEW: no stale settings row can outrank them; neither is tuned (no parameter version bump).
    "long_term_stop_second_reading": True,
    "long_term_stop_hard_fraction": 0.15,
    # --- LONG-TERM-ENTRY-READ (wave 3, plan row 16; L-C1 and L-C2) --- the price a `long_term` entry
    # is struck at. `off`: the chain row's ask, as before this feature. `shadow`: the contract is read
    # once before an entry and the fresh price is RECORDED (`meta.long_term.entry_read`), nothing is
    # decided on it. `read`: the entry limit is the ask of a fresh read of the contract and every risk
    # rule judges that price again. `read_resend` (the paper default): the same, and a CONFIRMED
    # zero-fill cancel is sent once more, at a new fresh price, when the cycle and the venue's
    # order-detail window leave room. Paper only, and enforced: `LONG_TERM_ENTRY_READ_PINNED` holds a
    # prod profile (or any real-money venue's credentials) at `off`. The way BACK is `off`
    # (`LONG_TERM_ENTRY_READ_ROLLBACK`; `read` switches the re-send off alone and is a step down, not the
    # way back); one row to SET, not clear, then a restart: the mode is read once at boot. A row at any
    # value but the default is kept by `standing_rollback_rows`, because deleting it re-seeds the
    # default. An unreadable value reads `off`, never the nearest mode. The key is NEW.
    "long_term_entry_read_mode": "read_resend",
    # --- LONG-TERM-F2-GATE (G-W, 6 Dec 2026) --- WHEN `long_term` may buy. `multi_tf` (the default): the operator's new rule F2 (R-D's
    # pre-registered rule; 1-, 5- and 15-minute bars all agree with the side of a 0.15% move from the open; not a calm day; one buy a
    # day) decides, inside `long_term`, before its picker; everything after (the picker, R2 to R23, the exits, the money limits) is
    # `long_term`'s own. `legacy_1m`: the old one-minute rule, which the operator STOPPED on 6 Dec 2026. It is NOT the way to stop
    # buying: set `long_term_mode` to `shadow` (from the next cycle, no restart) or `long_term_enabled` false (then a restart). A value
    # that is neither word, or no value at all, reads `multi_tf` (unknown restrains: the gate only refuses). No rollback row and no
    # prod pin on purpose (`long_term` is pinned off on prod). The key is NEW.
    "long_term_entry_gate": "multi_tf",
    # --- TIER-PROMOTION (5 Nov 2026) --- docs/audit/research/dashboard-and-shadow-learning-
    # redesign-2026-11-05.md section 6. The operator: "right now one thing is working good
    # [long_term], so you'll be having that in the ... paper money, apart from it, everything
    # will be in a strategy [shadow]." `opening_drive`'s real record (63 trades, -$758.20, a
    # 23.8% win rate) is what the demotion removes from real paper money the moment this ships.
    #
    # Each key is this strategy's own `act`/`shadow` branch: `act` lets the strategy's
    # candidates reach the engine's real-order submission; `shadow` lets it keep firing and keep
    # being graded in the shadow record exactly as today, but the engine never calls
    # `broker.submit` for it. An unreadable value is read as `shadow`, the reading that cannot
    # order -- never as `act`, which would place the order the line was meant to stop.
    # `tbot.engine.Engine.promoted_strategies` is the ONE place that reads these four keys and
    # turns `act`/`shadow` into the tier vocabulary (`paper`/`shadow`) the promotion gate
    # (`tbot.learning.tier_promotion`) and the dashboard use -- not a second, parallel table of
    # "which strategy is promoted": the settings row IS the record, read fresh every time (never
    # cached across a restart).
    #
    # `signal_desk`'s five sub-signals (conviction, momentum, mean_reversion, macd_cross,
    # negative_gamma) share this ONE key, not five -- they share one scoring loop with no
    # code-level separation between them (the architecture audit's finding #7), so there is no
    # key, here or anywhere, that could let one sub-signal place real orders while another stays
    # shadow; see tests/test_signal_desk_tier_is_one_indivisible_unit.py.
    #
    # `long_term_mode` is not something the operator asked for by name (he asked that long_term
    # STAY real) -- it is the builder's own addition, named plainly rather than built silently,
    # so `long_term` sits in the SAME mechanism as the other four instead of being a special case
    # nothing here can see. Its default, `act`, changes nothing: `long_term` keeps placing real
    # paper orders exactly as before this key existed.
    #
    # **Paper only in effect, not yet pinned by profile**: nothing in this redesign has armed a
    # real-money venue, so there is no `PROD_PINNED`-style clamp on these four keys yet. If a
    # prod profile is armed before a real per-strategy promotion process exists, this is the
    # gap to close first.
    "opening_drive_mode": "shadow",
    "macd_rsi_mode": "shadow",
    "signal_desk_mode": "shadow",
    "long_term_mode": "act",
    # --- the MACD/RSI pages and the watcher (19 Oct 2026) --- docs/macd-rsi-pages.md.
    # **TSLA only since N13 (20 Nov 2026).** The watcher no longer reads SPY or QQQ: its symbols
    # are `WATCHED_SYMBOLS` = ("TSLA",), it records no shadow trade for them and sends no bars
    # request for them in session, and the twelve `macd_rsi_spy_*` / `macd_rsi_qqq_*` dials
    # below are INERT (no live cycle reads them; they stay because removing them is a reviewed change
    # plus a by-name clear of any seeded settings row). The paragraph that follows is the record
    # of what was built on 19 Oct, when it read SPY and QQQ.
    # The operator, 19 Oct 2026: "for each Tesla uh, QQQ and that, just create a page with these
    # things. And what all trades they are doing, just like the Tesla doing"; "just have a basic
    # ... main logic and use it for all the different things ... tweak it for each stock"; "In a
    # market opens, start from the pre-market, do an analysis on MACD, RSI, and what need to be
    # buying"; "Things should be real-time data." What was built: a RECORD-ONLY watcher that read
    # SPY and QQQ one-minute bars through the Webull bars path (its own breaker and files, gated
    # on the shared request window), asked the core's rule about each closed five-minute bar,
    # recorded a SHADOW trade (no order exists) graded on the underlying in basis points, and
    # recorded every symbol's pre-market look from 08:00 ET. **NOT A MEASURED EDGE**: the 18 Oct
    # study found none on TSLA and the 19 Oct note found none on SPY or QQQ; it runs because the
    # operator decided to run it. Paper only and enforced (`MACD_RSI_WATCH_PINNED`); rollback is
    # ONE row to SET: `macd_rsi_watch_enabled` false, then a restart. All keys are NEW.
    "macd_rsi_watch_enabled": True,
    # The shadow trade's own dials, in basis points of the UNDERLYING (model choices, not fitted):
    # the move at which a shadow trade takes its profit or is stopped, and the minutes after a
    # sale before the next entry (the core's own cool-off is 15).
    "macd_rsi_watch_target_bp": 15.0,
    "macd_rsi_watch_stop_bp": 15.0,
    "macd_rsi_watch_cooloff_min": 15.0,
    # INERT since N13 (20 Nov 2026): the watcher is TSLA only and no live cycle reads these twelve.
    # Per-symbol dials for the six numbers a profile may differ in. 0.0 means "the same as TSLA's
    # `macd_rsi_<dial>`" -- the default, because the 19 Oct SPY/QQQ research note found no
    # per-symbol profile with evidence. A value other than 0.0 must lie inside the TSLA dial's own
    # range (`MACD_RSI_RANGES`) or it is ignored and said once.
    "macd_rsi_spy_rsi_low": 0.0,
    "macd_rsi_spy_rsi_high": 0.0,
    "macd_rsi_spy_rsi_exit": 0.0,
    "macd_rsi_spy_adx_flat": 0.0,
    "macd_rsi_spy_first_signal_min": 0.0,
    "macd_rsi_spy_last_signal_min": 0.0,
    "macd_rsi_qqq_rsi_low": 0.0,
    "macd_rsi_qqq_rsi_high": 0.0,
    "macd_rsi_qqq_rsi_exit": 0.0,
    "macd_rsi_qqq_adx_flat": 0.0,
    "macd_rsi_qqq_first_signal_min": 0.0,
    "macd_rsi_qqq_last_signal_min": 0.0,
    # --- the live signal desk (tbot.shadow_learning.compute.signal_desk) ---
    # `tbot.shadow_learning.research.lab_signals` has six direction generators -- conviction,
    # momentum, mean_reversion, macd_cross, negative_gamma, clock -- and until
    # this existed they had only ever run inside the offline Strategy Lab. The
    # opening drive is this bot's only live strategy, nine trades ever, and
    # the news/chart desk has refused 683 cycles in a row for "no thesis".
    # This desk runs five of the six live (see `signal_desk.LIVE_SIGNALS` for
    # why `clock` is the one exclusion), each against its own mirror, through
    # the SAME acting threshold, contract picker and risk rules as everything
    # else this bot proposes.
    #
    # On by default for the same reason `lab_enabled` is: it is paper-only by
    # construction -- see `tbot.compute.money_gate.real_money_refusal`, the
    # exact gate `read_drive` already runs, checked on every signal before an
    # intent is ever built -- so a switch that defaulted to off would cost a
    # fortnight of the observations this entire session's work exists to
    # collect, for no reduction in what real money is ever exposed to. Not
    # added to `PROD_CEILINGS`: that dict is a clamp on a *limit*, guarded by
    # `test_every_prod_ceiling_is_a_key_where_lower_is_safer`'s own "a ceiling
    # of zero is a disabled bot, not a limit", and this key is not a limit --
    # it is a kill switch the money gate already is. Two independent
    # mechanisms answering the same question in two different vocabularies
    # would be the second, different way of asking it this session was told
    # not to build.
    "signal_desk_enabled": True,
    # One switch per signal, matching the pattern the `source_*_enabled` keys
    # already set (PRD 4.2: "each independently switchable") rather than one
    # key holding a list -- `_coerce` already knows how to read a boolean
    # environment override and would have to be taught a new shape for a list
    # it does not otherwise need. Each defaults on: "RUN ALL SIX, EVERY CYCLE,
    # NOT A HAND-PICKED SUBSET... the point is to let the evidence gate find
    # out which ones (if any) work, not to decide in advance." A key exists
    # per signal only so that if one turns out to be pathological -- flooding
    # the candidate budget, say, or producing a stream of decisions nobody
    # can act on -- an operator can silence exactly that one without
    # softening the acting threshold or the risk rules every other signal
    # (and the news path, and the opening drive) still has to clear.
    "signal_desk_conviction_enabled": True,
    "signal_desk_momentum_enabled": True,
    "signal_desk_mean_reversion_enabled": True,
    "signal_desk_macd_cross_enabled": True,
    "signal_desk_negative_gamma_enabled": True,
    # The Strategy Lab. On by default because it is the run's main generator of
    # learning data: one configuration produces about thirty outcomes in a
    # fortnight, which is exactly the sample floor with nothing to compare
    # against, so the readiness gate could only ever say "not yet" and could not
    # say whether it was this configuration failing or any configuration.
    #
    # It costs no request -- the books score the view the proposer already built
    # -- and it can reach no venue, since its broker is the internal simulator
    # and its money is invented. Switchable because a component that cannot be
    # turned off is a component whose cost cannot be measured.
    "lab_enabled": True,
    # --- storage ---
    # Which interface the dashboard binds. Loopback by default, because the
    # page shows positions, cash and every decision, and it has no
    # authentication -- it is read-only and enforced so by test, which is not
    # the same as being safe to expose.
    #
    # A container must set 0.0.0.0, or `-p 8787:8787` publishes a port nothing
    # listens on: uvicorn binds the *container's* loopback, the healthcheck
    # passes because it runs inside the namespace, and only a human trying to
    # open the page finds out. Measured 2026-09-08: 000 from the host, 200 from
    # inside the same container.
    "bind_host": "127.0.0.1",
    "data_dir": os.path.join(os.path.expanduser("~"), ".trading-bot"),
    "sqlite_path": "",                  # derived from data_dir when empty
    "supabase_url": "",
    "parquet_dir": "",
    # CONSOLE-RELIABILITY (13 Nov 2026): empty means off -- `configure_logging` adds no
    # file-rotation handler, byte-for-byte today's existing behavior, exactly like
    # `sqlite_path`/`parquet_dir` above use "" as their own "not set" sentinel. The
    # operator sets this explicitly (e.g. to the repo's own `logs/` directory) to turn
    # on bounded, in-process rotation for `logs/tbot.err.log` -- never on by itself,
    # and never for a test that does not ask for it.
    "log_rotation_dir": "",
    # --- the Databento spend ceiling (tbot.data.databento) ---
    # The grant is $125 and the instruction was to stop before reaching it, so
    # the default keeps $25 in hand. It is a *ceiling*, not a target: nothing
    # spends automatically, because `TBOT_ALLOW_DATABENTO` is read from the
    # environment as it was before `.env` was merged, and no cycle calls this
    # module. Historical data runs 194 minutes behind the live chain (measured
    # 2026-09-17) and therefore cannot serve a trading decision at all; the
    # money buys backfill for the learning path and nothing else.
    "databento_budget_usd": 100.0,
    # --- grading every signal reading (tbot.storage.signal_reading) ---
    # On by default because it is free: no order, no money, no venue. It writes
    # down each signal's directional claim -- overwhelmingly the ones BELOW the
    # acting threshold -- and settles it against the underlying later.
    #
    # The arithmetic it exists for: the bot makes ~3 round trips a day, a path
    # needs 30 independent observations before it may adapt, and ~3,900 readings
    # a day are discarded. That is why nothing in this system has ever adapted.
    "signal_grading_enabled": True,
    # Five minutes, and the number is doing real work rather than being round.
    # It sets INDEPENDENCE: readings a horizon apart do not share their outcome
    # window, so a 6.5-hour session yields ~78 independent observations per tag
    # instead of the ~3 a 2-hour hold allows. Measured against what is knowable:
    # a directional run in TSLA lasts a median of 2 minutes and only 5.2% last
    # 5 minutes or more, so five minutes is already past the horizon at which
    # the current move tells you anything -- which makes it a fair test rather
    # than a flattering one.
    "signal_grading_horizon_min": 5.0,
    # --- the per-contract research record (tbot.storage.option_book) ---
    # On by default, because it is free. The chain is already fetched, already
    # parsed and already discarded: 2,983 snapshots of the live ledger came to
    # 7,746,876 contract quotes thrown away, against a per-contract price
    # record of zero rows. A switch exists because a component that cannot be
    # turned off is a component whose cost cannot be measured, and the cost
    # here is disk: 6.34 MB a session at the default band and the default
    # merge, modelled on the real book; and a 5 ms median of a 60-second cycle,
    # on a stage that runs after the decision and outside the ingest deadline.
    #
    # It writes nothing the trading loop reads. Turning it off costs research
    # and changes no decision.
    "option_book_enabled": True,
    # The recorded band, and it deliberately surrounds the traded one rather
    # than matching it: `single_leg_delta_min` 0.08 to `single_leg_delta_max`
    # 0.65 inside 0.02-0.70, and `max_dte` 45 inside 60. A record that stops
    # exactly where the rules stop can never answer whether the rules stop in
    # the right place. Measured on the 2026-09-03 book: 602 of 4,720 contracts.
    #
    # The delta floor is above zero on purpose. `nasdaq_chain._build` and
    # `yahoo_chain.build_quote` both write delta 0.0 when the implied-vol solve
    # fails, so a floor of zero would fill the record with rows whose delta
    # nobody computed.
    "option_book_min_abs_delta": 0.02,
    "option_book_max_abs_delta": 0.70,
    # FRIDAY-MODE (19 Oct 2026): 60 -> 105 so the recorder keeps the expiries the bot may now buy
    # (`max_dte` 90) AND surrounds them by the same 15 days the 45 / 60 pair always had. The brief
    # said 90; 90 would sit ON the traded window, which this repository's own guard refuses ("a record
    # that stops where the rules stop cannot question the rules":
    # `test_the_recorded_band_contains_the_band_the_engine_can_trade`, a strict `>`). The data
    # recorded for every expiry the bot may buy is identical either way. The cost is a few percent
    # of the 7 to 8 MB a day. It is a recording band, not a trading limit, but a prod profile keeps 60
    # (`PROD_CEILINGS`): prod's files are what they were.
    "option_book_max_dte": 105,
    # Part files merged into one. Half an hour at the 60-second cadence, and 1
    # means never merge. One file per cycle is 390 files a session and 97,500 a
    # year, and the contract identifiers are byte-identical across every
    # snapshot of a session, so merging pays twice. Modelled on the real book
    # over 390 cycles: 18.53 MB unmerged, 6.34 MB at 30, 5.40 MB merged once at
    # shutdown -- which is the smallest file and also the one that loses every
    # part if the process is killed before it gets there.
    "option_book_compact_every": 30,
    # --- the forward shadow loop (tbot.learning.shadow) ---
    # Records what the bot WOULD do every cycle -- top-ranked candidates and
    # what the risk rules refused -- and scores it once the exit ladder's hold
    # elapses, against the option book already recorded above. On by default
    # for the same reason as the option book: it is read-only research,
    # written after the cycle has already decided (see
    # `Application._record_shadow_loop`), and never feeds a decision back in.
    "shadow_loop_enabled": True,
    # How many of the cycle's ranked, priced candidates to record. A handful,
    # not the whole book: `select_contract` and the news proposer both narrow
    # to a short ranked list before this point, and this mirrors that -- wide
    # enough to see what the risk rules refused beside what they allowed.
    "shadow_loop_top_n": 5,
    # LEARN-RICH-SHADOW (14 Oct 2026): on a cycle where the opening drive FIRED and its
    # rich-expiry skip left it no contract, record the top `shadow_loop_top_n` contracts that
    # passed every OTHER stage, as shadow rows of the signal `opening_drive_rich_lifted`
    # (`refusing_rule` RICH_SKIP), so the loop is not silent on the days the bot refuses most
    # and the question "do contracts that read rich lose more on a one-hour scalp" can ever
    # be answered. RECORD-ONLY and ON (record-only features ship ON): it places no order,
    # builds no intent, adds no request to any venue, and moves no decision, price, size or
    # refusal. A NEW key on purpose (a settings row outranks a changed default). Rollback is
    # this set to false plus a restart; rows already written stay and are still graded.
    "shadow_rich_lifted_enabled": True,
    # A ceiling on NEW lifted rows per Eastern market date (a long refused day cannot flood
    # the table). Read from the table, so a restart does not reset it.
    "shadow_rich_lifted_max_rows_per_day": 600,
    # LEARN-RICH-SHADOW 2 (14 Oct 2026): the ARMS. On the first cycle the opening drive fires in
    # a session, per direction, record the contract three arms would have taken with the cost
    # gate, the spread rule and the rich skip LIFTED (N0 the nearest legal expiry, L1 the
    # nearest 5-9 DTE, L2 the nearest 10+ DTE), as shadow rows of the signals
    # `opening_drive_arm_N0` / `_L1` / `_L2`, graded by the same resolver at the same hold.
    # Evidence for the operator's own section-4 decision about the friction ceiling, which has
    # NOT been made: RECORD-ONLY (no intent, no order, no decision moves), ON (record-only
    # features ship ON), one row per arm per session per direction. A NEW key on purpose.
    # Rollback is this set to false plus a restart; rows already written stay and are graded.
    "shadow_arms_enabled": True,
    # A stated backstop on NEW arm rows per Eastern market date. The key (one row per arm per
    # session per direction) already caps a day at 3 arms x 2 directions = 6.
    "shadow_arms_max_rows_per_day": 6,
    # OPENING-DRIVE-SHADOW-GAP (9 Nov 2026): on a cycle where the opening drive's own earned
    # confidence did not clear its acting threshold, record the ONE contract it would have
    # bought as a shadow row of the signal `opening_drive_confidence_refused` (refusing_rule
    # CONFIDENCE), graded after the hold. RECORD-ONLY and ON (record-only features ship ON): no
    # intent, no order, no decision moves. `tbot.learning.shadow.record_confidence_refusal`
    # reads both keys; before 10 Nov 2026 they were not here, so its built-in fallbacks (True,
    # 100) ran and no settings row or TBOT_* line could reach it (a row was refused as an
    # unknown key, a line was ignored). These are those same values, so nothing moves.
    # Rollback is this set to false plus a restart; rows already written stay and are graded.
    "shadow_confidence_refusal_enabled": True,
    # A ceiling on NEW confidence-refusal rows per Eastern market date, read from the table so
    # a restart does not reset it. The gate refuses on a clock, up to once a cycle (390 a
    # session), so this keeps a sample of the day, well under one row a minute; the day's row
    # count is a LOWER bound on how often the gate refused, never the count itself.
    "shadow_confidence_refusal_max_rows_per_day": 100,
    # DESK-SHADOW-BAR (18 Nov 2026): the signal desk is a SHADOW strategy and, at the shared acting
    # bar (`learning_act_threshold`, 0.33), it can never act: on 18 Nov 0 of 164 desk rows reached a
    # contract (the reading is cut by the chart cap, then the contract score is about half of the
    # reading). So it produced no shadow trades. With this on, a desk view whose actable reading is
    # at or over `signal_desk_shadow_act_threshold` and under the shared bar is recorded as a
    # WHAT-IF row (signal `<tag>_below_bar`, refusing_rule BELOW_SHADOW_BAR) and graded after the
    # hold, so the operator can see in shadow which desk views would have won. RECORD-ONLY and ON
    # on paper (record-only features ship ON): no order, no decision moves (the desk prices the pick
    # with an in-memory intent it then DROPS), the shared
    # bar and the chart cap are untouched, and the rows are outside the desk's own record by name.
    # **Paper only, and enforced**: `SIGNAL_DESK_SHADOW_BAR_PINNED` holds a prod profile (or any
    # real-money venue's credentials) at false. Rollback is this set to false (a row to KEEP, see
    # `SIGNAL_DESK_SHADOW_BAR_ROLLBACK`), then a restart; rows already written stay and are graded.
    # All three keys are NEW, so no stale settings row can outrank them.
    "signal_desk_shadow_bar_enabled": True,
    # The bar is on the CONTRACT SCORE (conviction x flow x data quality x ...), not on the
    # reading: a reading of 0.26 becomes about 0.12 after flow (0.55 to 0.85) and data quality
    # (0.88), and on 18 Nov the best contract score of any desk view was 0.198 (median 0.122). 0.08
    # lets about 58 of 82 views reach a contract on that day's book. Range 0.05 to 0.33
    # (`SIGNAL_DESK_RANGES`); a value at or above the shared bar stages nothing. Not in
    # `TUNABLE_KEYS`: changing it must not reset signal_desk's parameter version or learning window.
    "signal_desk_shadow_act_threshold": 0.08,
    # A ceiling on NEW desk what-if rows per Eastern market date, one count across the ten
    # `<tag>_below_bar` signals, read from the table so a restart does not reset it. About one row
    # a cycle (390 a session).
    "shadow_signal_desk_max_rows_per_day": 400,
    # --- the trade post-mortem (tbot.storage.postmortem, PM-2) ---
    # Why each closed round trip won or lost, split into the move, volatility,
    # time decay, spread and fees, from the option book already on disk. On by
    # default because it is display only, bounded (at most two trips a cycle,
    # behind a gate that costs one indexed read on a quiet minute),
    # idempotent on a natural key and rebuildable from the persistent book, so
    # shipping it off would lose nothing but would delay the evidence.
    #
    # A NEW key on purpose. A settings-table row outranks a changed default
    # (the R17D-A lesson), and a key nobody has seen has no stale row. The
    # rollback is this set to false plus a restart: rows stay, nothing is
    # written. Nothing that trades reads the table it writes.
    "trade_postmortem_enabled": True,
    # --- the capability ladder's trace (tbot.storage.health_log, IS-2) ---
    # Writes one `capability_event` row each time the ladder's held level, its
    # target or its live reason changes (and one on the first cycle after a boot), and
    # lets `tbot --status` print them. The ladder sat at L3 for 73.5% of in-session
    # cycles on 28 Sep - 1 Oct and nobody could say why: the reason was thrown away
    # unless the level moved and the table had no writer.
    #
    # On by default under the SHIP-ON policy of 3 Oct 2026: it only RECORDS and
    # DISPLAYS. It runs after the tick, never raises, reads nothing the loop decides
    # from, and `test_the_loop_is_identical_with_the_level_record_on_and_off` pins
    # that levels and cycle summaries do not move. A NEW key on purpose (a settings
    # row outranks a changed default), so no stale row can hold it off. Rollback: set
    # it false (`TBOT_CAPABILITY_EVENTS_ENABLED=false`) and restart; rows stay.
    "capability_events_enabled": True,
    # --- the capital ledger (tbot.storage.capital, tbot.capital; CAPITAL-CORE) ---
    # Money the operator adds, takes out, or moves from the reserve back into the
    # float, recorded by `python -m tbot.capital` (outside a regular session only)
    # and followed by the whole system: the replay at boot applies the rows beside
    # the fills and the running bot picks a new row up on its next cycle, with no
    # restart. Design: docs/audit/research/capital-ledger.md.
    #
    # ON by default because, with zero rows in the table, every figure and every
    # decision is exactly what it was: a golden-file identity test
    # (`test_zero_capital_events_changed_a_figure_or_a_decision`) replays the 93
    # recorded fills with the code and demands the JSON the unchanged code produced.
    # Tonight the table is empty. It is not the SHIP-ON policy's "record-only" case
    # (it does change what the bot sizes), so this ships ON only because the
    # operator asked for it by name (3 Oct 2026, "where i change or add more money
    # it have to reflect").
    #
    # A NEW key on purpose. A settings-table row outranks a changed default (the
    # R17D-A lesson), and a key nobody has seen has no stale row.
    #
    # **Rollback is one line plus a restart: `TBOT_CAPITAL_EVENTS_ENABLED=false`.
    # It is NOT a free undo once a WITHDRAWAL is on record.** Off means replay and
    # the live pickup ignore the table, so the withdrawn money comes back into the
    # book and every cap is sized on it again. That is the loosening direction, so
    # the boot logs a WARNING naming the amount whenever the switch is off with a
    # withdrawal on record (the same holds for reverting the code). With only
    # deposits and releases on record, off returns the book to what it was without
    # them, which is the tighter direction. `python -m tbot.capital` refuses to
    # write while the switch is off.
    "capital_events_enabled": True,
    # --- manual close (OPERATOR-MANUAL-CLOSE, 9 Nov 2026, paper account only) ---
    # The operator asked for a dashboard "Sell" button; the dashboard stays read-only
    # (CLAUDE.md section 7, `tests/test_no_control_exists_anywhere_on_the_page.py`), so the
    # resolution is a one-step manual trigger, `python -m tbot.ops.manual_close`, the same
    # pattern `python -m tbot.capital` already uses for money moved by hand. A request it
    # writes (`manual_close_request`, status 'pending') is read by `Application` once a
    # cycle and handed to `Engine.manual_close_requested`, which short-circuits that one
    # lot's exit handling straight to `ExitReason.OPERATOR_MANUAL` and the SAME
    # order-building code every other exit reason already uses -- never a second, parallel
    # way to sell. With the switch off the table is never read and the CLI refuses to write
    # (mirroring `capital_events_enabled`'s own refusal).
    #
    # **Paper only, and enforced:** a prod profile, or any real-money venue's credentials,
    # runs this `False` whatever a row or a line says (`MANUAL_CLOSE_PINNED`), applied in
    # `enforce_profile` the same way `MACD_RSI_WATCH_PINNED` already is, and checked again,
    # defensively, where the CLI and the per-cycle pickup read it.
    #
    # Rollback is one row to **set**, not clear: `manual_close_enabled` False (or
    # `TBOT_MANUAL_CLOSE_ENABLED=false`), then a restart; the key is NEW, so no stale row
    # from an old default can outrank it.
    "manual_close_enabled": True,
    # --- the Sell button acts at once (N16, 20 Nov 2026, paper account only) ---
    # The operator, 19 Nov 2026 12:01:30 ET: "cell is taking around 1 minute to sell ... It has to
    # be instant". Three real sales that day waited 25, 34 and 47 s for the next cycle and then 12 to
    # 17 s inside it. With this switch on, while a lot is held the loop reads the request table once
    # a second inside its idle wait, and a pending request runs an exit-only pass
    # (`Engine.run_requested_exits`): NOT a cycle (no chain, no news, no entries), priced by ONE
    # forced held-contract read, sent through the SAME `_run_exits` and the SAME `broker.submit` as
    # every other exit. No fresh read means no order from the pass: the next cycle sells as before.
    # The switch also covers the engine's top-of-exit-stage refresh of the request set (T0) and the
    # in-cycle held read of a Sell lot of any strategy (`Engine._held_read_picks`).
    #
    # **Paper only, and enforced:** a prod profile, or any real-money venue's credentials, runs this
    # `False` whatever a row or a line says (`MANUAL_CLOSE_FAST_LANE_PINNED`), applied in
    # `enforce_profile` like `MANUAL_CLOSE_PINNED` beside it, and checked again where the engine and
    # the loop read it. It needs `manual_close_enabled` true and `held_read_mode` act as well.
    #
    # Rollback is one row to **set**, not clear: `manual_close_fast_lane` False (or
    # `TBOT_MANUAL_CLOSE_FAST_LANE=false`), then a restart; the key is NEW, so no stale row from an
    # old default can outrank it. A Sell then waits for the next cycle, exactly as it did.
    "manual_close_fast_lane": True,
    # --- the watch-only pre-market call (tbot.learning.premarket, PM-A; wired by PM-C) ---
    # Records one morning call (UP / DOWN / NO CALL) in the five minutes before the open
    # and grades it against the first 15 minutes, from inputs the loop already holds:
    # the stockanalysis quote it fetches every cycle inside the extended session (the call
    # window, 09:25-09:30 ET, is inside it; N1, 26 Nov 2026), the in-memory news clusters, the
    # feed registry, `gex_levels`, the event calendar and the Webull bar book. It adds no
    # request, no source, no credential and no schema change, and it never places, sizes
    # or blocks anything: the bot decides byte for byte as it did with this off
    # (`test_a_premarket_call_changed_a_trading_decision`).
    #
    # **False by default, and the reason is stated.** A capability that only records
    # ships ON (the SHIP-ON POLICY of 3 Oct 2026), but this recorder's Part 1 gap source
    # is the stockanalysis pre-market price, not live Webull data, and the operator's
    # 29 Sep rule is that this price "needs a live source or goes unused". It stays OFF
    # until Part 2 (the Webull extended-hours snapshot) is measured. Arming is one line,
    # `TBOT_PREMARKET_RECORDER_ENABLED=true` in `.env`, then a restart while flat and
    # before 09:15; rollback is the line removed plus a restart (rows stay).
    #
    # A NEW key on purpose. A settings-table row outranks a changed default (the R17D-A
    # lesson), and a key nobody has seen has no stale row. Read once, by `app.build`;
    # in a `read_only` build (`--status`, `--lab`) nothing is constructed whatever it says.
    "premarket_recorder_enabled": False,
    # --- persisting the news that was being thrown away (tbot.storage.news_store) ---
    # On by default because it is free and because the evidence is perishable.
    # The loop already fetches, parses and clusters ~486 items and ~299
    # clusters every 60 seconds and then discards all of it: `news_item`,
    # `news_cluster` and `news_cluster_member` have existed in the schema since
    # the first version with 0 rows and no writer anywhere in `src/`. A rolling
    # RSS feed does not remember last Tuesday, so every session this stayed off
    # destroyed evidence that cannot be re-fetched.
    #
    # Measured cost, on the real feeds rather than a fixture -- twelve cycles
    # at the live 60-second cadence, 2026-09-18: 486 items polled a cycle of
    # which 12.6 are new, an 11.2 ms median write (0.019% of the cadence, and
    # spent after the tick has returned, outside both the ingest and cycle
    # deadlines), and about 3.7 MB of disk a day. 86% of that growth is one
    # source whose guid is unstable; see the header of `tbot.storage.news_store`.
    #
    # It writes nothing any decision reads, and turning it off changes no
    # decision -- only what can be studied afterwards.
    "news_persistence_enabled": True,
    # --- which words a headline's direction is read from (tbot.compute.polarity) ---
    # On 4 Oct 2026 two readings were added: "topping expectation" (the -ping
    # inflection and the singular noun) and "beating / exceeding / surpassing" an
    # estimate, so the real Q3 deliveries headlines read UP instead of unclear. The
    # effect measured on the stored news was small -- 3 of 6,397 clusters, none near
    # the 0.40 floor -- but a future four-outlet headline of that kind clears the
    # floor and would carry the news path, the first news trade this bot has ever
    # made, on a reader whose accuracy has never been measured. The operator chose
    # to record it first (BUILD-STATUS A7), which is this switch.
    #
    # **False by default, and the reason is stated.** False: the OLD rules decide a
    # cluster's direction and score exactly as before 4 Oct, and the widened reading
    # is computed beside it and recorded -- an in-process record for every cluster
    # the words decide, and a log line for each one whose direction the widening
    # would change -- so it can be measured before it is trusted. True: the widened
    # reading decides, byte for byte as commit 1a937f8 did. It touches no price,
    # size, limit or contract. The third-party wire cap
    # (`THIRD_PARTY_WIRE_RELIABILITY`) is a different change in `data/news.py` and
    # stays live whichever way this is set.
    #
    # Arming is one line, `TBOT_NEWS_WIDENED_DIRECTION_ENABLED=true` in `.env`, then
    # a restart while flat; rollback is the line removed and a restart. Read ONCE
    # per process by `compute/polarity.py`, which calls `load_config()` itself --
    # `direction_for_cluster` is called from the engine, the dashboard and the
    # premarket recorder with no configuration in hand -- so it is a HOST-ONLY key
    # (`config_table.HOST_ONLY`): a settings-table row would be merged, logged as
    # winning, and change nothing, so it is refused. Put the line in `.env` so the
    # dashboard process reads the same value as the bot.
    #
    # A NEW key on purpose: a settings-table row outranks a changed default (the
    # R17D-A lesson), and a key nobody has seen has no stale row.
    "news_widened_direction_enabled": False,
    # --- whether the news-cluster path is even tried (SENSITIVITY-1102) ---
    # Mon 2 Nov 2026, operator-authorized (recorded in docs/BUILD-STATUS.md's
    # "In-session authorisations" table, same row group as the
    # `learning_act_threshold` step above). His words: "Can you remove that
    # news and just work on just the graphs? ... we can ignore news for now."
    #
    # `build_view` (`tbot.compute.marketview`) resolves direction through
    # three paths in order -- a corroborated story, then a structural thesis,
    # then the chart alone. This key decides WHICH is tried first, not the
    # fallback logic itself: `False` skips the news-scoring loop entirely, so
    # `best`/`best_cluster` start and stay `None` and execution falls
    # straight through to `structural_reading` and then
    # `chart_only_reading`, exactly as an empty cluster list already does.
    # The blackout and the capability ceiling still reach every path, not
    # just news, unchanged by this key.
    #
    # Deliberately leaves room for a possible future "sudden news" override
    # (a real-time news event that overrides a chart-only read) -- the
    # operator explicitly said not to build that yet, so nothing here does.
    #
    # **True by default, so this ships with no behaviour change.** The
    # operator's "ignore news" request is carried out by a settings row or a
    # `TBOT_*` line setting this `False`, not by moving the default.
    #
    # **Paper only, and enforced:** a prod profile, or any real-money venue's
    # credentials, runs this `True` whatever a row or a line says
    # (`PROD_PINNED`, same mechanism as `giveback_enabled` and the rest of
    # section 4's paper-only switches). Closed the same night this key
    # shipped, rather than left as the gap an earlier version of this comment
    # named.
    "news_cluster_enabled": True,
    # --- sources (each independently switchable; PRD 4.2) ---
    "source_alpaca_enabled": True,
    "source_x_syndication_enabled": True,
    "source_google_news_enabled": False,  # off by default: robots.txt disallows
    # --- models: RETIRED (D12, 25 Nov 2026) ---
    # The model layer (the in-bot agent panel, the sidecar, rule R19, the LLM Council tab) was removed
    # on 25 Nov 2026. These five keys stay, at their old values, and NOTHING reads them: all eight
    # registered rule files froze them (with `run_now_trigger_enabled` below) and `FrozenConfig`
    # raises for a stored key `DEFAULTS` no longer has, so deleting them would make every registered
    # rule unreadable and move the freeze hash behind the registration pins. The other twenty `llm_*`
    # keys (all in `NEVER_SHARED`, so never frozen) are gone. `tests/test_the_model_layer_is_gone.py`
    # pins that exactly these six keys are left and that no module reads one.
    "llm_enabled": True,
    "llm_daily_call_cap": 45,
    "llm_spend_ceiling_usd": 5.0,
    "llm_timeout_s": 10,
    "llm_cycle_budget_s": 15.0,
    # --- host sleep (OPS-D1) ---
    # How many seconds of wall clock the monotonic clock may fail to see inside
    # one cycle before the cycle is declared to have straddled a host sleep and
    # sends nothing. The process's own budgets all run on `time.monotonic()`,
    # which does not advance while the machine sleeps, so a cycle that slept 13
    # minutes (6 Oct 2026) kept its start clock, read "13 min to close" and
    # placed a flatten after the bell. 20 s sits between a healthy cycle's
    # sub-second clock disagreement and the shortest sleep that matters (a
    # 45 s DarkWake). Bounded 5 to 300 s: below, clock slew could trip it;
    # above, it is the watchdog's timeout and guards nothing. See
    # `tbot.ops.hostclock`.
    "host_sleep_gap_s": 20.0,
    # --- host cadence (CADENCE-GUARD) ---
    # The loop's own rhythm, judged on the in-session part of the gap between
    # cycle starts (`tbot.ops.cadence`). MEASURED (logs/tbot.err.log and the 16 Oct
    # cadence audit): on healthy sessions since 21 Sep, 5,425 gaps with p50 60 s, p99
    # 61 s, p99.9 63.6 s, MAX 72 s, none over 90 s. A gap over `cadence_late_factor`
    # periods (1.5: 90 s) is `late` (the ladder reads the pseudo-source degraded:
    # half size); at `cadence_act_factor` periods (2: 120 s) the ladder reads it dead
    # (critical: L2, no new entries that cycle); at `cadence_asleep_s` (180 s, three
    # periods, the OPS-D1 between-cycle wake line) the page says `asleep`.
    # Visibility and recording only: it adds no entry rule, no exit rule and no
    # price. Applies on every profile, prod included, because it places nothing.
    # Bounded 1.5 to 10 periods and 120 to 3600 s.
    "cadence_late_factor": 1.5,
    "cadence_act_factor": 2.0,
    "cadence_asleep_s": 180.0,
    # --- shadow auto-promotion (SHADOW-AUTO-PROMOTE, 9 Nov 2026) --- CLAUDE.md section 5.
    # The operator, asked whether shadow auto-promotion should wait for the originally-
    # designed 20-trade floor or react faster: "we can do the end of the day for shadow for
    # now. So whatever trade it has done, you can do it so that it can improve on it. Don't
    # wait on 20-30 trades for now." Offered a structured choice ("no floor at all" / "a low
    # floor like 5" / "keep the original 20"), he chose "Low floor, e.g. 5 trades." Scope
    # confirmed explicitly: shadow only (never `long_term`, which places real paper orders),
    # once a day at the end of the trading session, never real-time or per-trade; paper
    # trading's own promotion stays a human pop-up regardless of trade count, untouched here.
    #
    # The one switch: once a day, after the nightly tuning pass, a tested candidate
    # (`tbot.learning.parameter_candidates`'s own counterfactual test of a
    # `tbot.learning.parameter_tuner` proposal) that has cleared 5 independent trades with a
    # genuinely positive verdict (the SAME `eliminate` pipeline `tier_promotion.
    # demotion_verdict` and `parameter_candidates.candidate_verdict` already use, at this
    # lower floor) is written to this settings table automatically, for `opening_drive`/
    # `macd_rsi` only, logged loudly both ways. **NOT CLAIMED: any edge.**
    # 5 independent trades is far noisier than the 20 used to propose a nudge be tested at
    # all, or the 30 used everywhere else in this file to promote a result -- a dated,
    # explicit operator decision, not a validated finding.
    #
    # **Paper only, and enforced**: `SHADOW_AUTO_PROMOTION_PINNED` holds a prod profile (or
    # any real-money venue's credentials) at OFF, whatever a row or a line says. The key is
    # NEW, so no stale settings row seeded from an old default can outrank it. Rollback needs
    # no deploy and is one row to SET, not clear: `shadow_auto_promotion_enabled` false, then
    # a restart.
    "shadow_auto_promotion_enabled": True,
    # --- RETIRED (D12, 25 Nov 2026): the on-demand run-now trigger (RUN-NOW-TRIGGER, 15 Nov 2026) is gone. ---
    # The key stays, at its old value, and NOTHING reads it: all eight registered rule files froze it
    # (with the five retired `llm_*` keys above) and `FrozenConfig` raises for a stored key that
    # `DEFAULTS` no longer has. `tests/test_the_model_layer_is_gone.py` pins both halves.
    "run_now_trigger_enabled": True,
    # --- the learning archive (LEARNING-ARCHIVE, 22 Nov 2026) --- CLAUDE.md section 6. A folder inside the data folder with a
    # NEW locked version of `lessons.json` at every save and of the other state files every cycle (`tbot.ops.state_archive`).
    # It places no order and reads no setting; it runs on every profile (no pin). Rollback needs no deploy and is one row to
    # SET, not clear: `learning_archive_enabled` false, then a restart (the archive folder and its flags stay as they are).
    "learning_archive_enabled": True,
    # --- the market lane (F16, 24 Nov 2026), RETIRED on 25 Nov 2026 (S1) --- CLAUDE.md section 2 (the N13 entry, the F16 entry and the S1
    # entry). The lane asked SPY and QQQ one-minute bars, ONE batched `US_ETF` request a cycle in session. The operator removed it ("delete we
    # dont need any of those"): the module, the venue reader's lane methods, the loop's step, the prod pin and the rollback row are gone, and
    # NOTHING reads this key. It stays, at FALSE, retired, for one reason: a key that leaves `DEFAULTS` is DELETED from the shared settings
    # table by `ConfigTable.purge_excluded` at the first boot of the code that drops it (the blue-green check included), and the operator
    # did not say to delete his row `market_reading_enabled` (false since the evening of 25 Nov 2026). The default is false so that the row
    # equals the default: no drift warning, nothing for a bare `config_sync --apply` to clear, and the rule loop's freeze reads false whether
    # the row exists or not. It has no `TBOT_*` name (:data:`RETIRED_MARKET_KEYS`), no prod pin and no rollback row.
    "market_reading_enabled": False,
    # --- the nightly learning loop and the Apply gate (LEARNING-LOOP, 17 Nov 2026) ---
    # CLAUDE.md section 5 (LEARNING-LOOP) and section 7 (the dashboard's write controls). Two
    # switches, each with its own pin and rollback row below.
    #
    # `rule_loop_enabled`: the nightly loop (T3.4, `scripts/rule_loop.py nightly`) replays the
    # registered rules and controls on the day's recorded data after the close and writes only
    # its own files under the data directory. It places no order and
    # writes no setting. The operator chose "Accept all recommended" for the loop's plan on 17
    # Nov 2026 (about 00:24 ET: decisions P1-P3, P5-P12, P14-P15, P19-P23, among them P10, the
    # nightly runner). **Paper only, and enforced**: `RULE_LOOP_PINNED` holds a prod profile (or
    # any real-money venue's credentials) at OFF, whatever a row or a line says. The key is NEW,
    # so no stale settings row can outrank it. Rollback needs no deploy and is one row to SET,
    # not clear: `rule_loop_enabled` false, then the next evening's run does nothing.
    # **Not claimed: any edge.**
    "rule_loop_enabled": True,
    # `rule_promotion_gate_enabled`: RETIRED on 25 Nov 2026 (D12). It gated the dashboard's Apply of a
    # `long_term` proposal (T3.6, decision P5), and the Apply and Reject buttons were removed with the
    # model layer, so NOTHING reads it. The key stays, at its old value, because all eight registered rule
    # files froze it (`FrozenConfig` raises for a stored key `DEFAULTS` no longer has); its prod pin and
    # rollback row stay with it, inert. The history is in CLAUDE.md section 5 (LEARNING-LOOP) and section 7.
    "rule_promotion_gate_enabled": True,
    # --- opening_drive earn-back (DRIVE-EARN-BACK, 11 Nov 2026) --- CLAUDE.md section 5.
    # `opening_drive` has been locked out of real trading since 29 Oct 2026 (32% win rate).
    # `tbot.shadow_learning.learning.drive_earn_back` makes its readiness visible every night (reusing
    # `tier_promotion.compute_eligibility`'s own 30-trade/5-day/80%-win bar, never a new one)
    # but writes nothing that can change what the bot does -- not a settings row, not an
    # order. THIS key is the one and only thing that can ever let `_opening_drive_intents`
    # build a real order again below its own earned confidence: a single, explicit, human-
    # run flip (`python -m tbot.storage.config_sync --set opening_drive_earn_back_override
    # true`), never auto-applied by any nightly job. False by default, so nothing changes
    # until the operator has seen the readiness snapshot and decided for themselves.
    #
    # **Paper only, and enforced**: `OPENING_DRIVE_EARN_BACK_PINNED` holds a prod profile (or
    # any real-money venue's credentials) at OFF, whatever a row or a line says. The key is
    # NEW, so no stale settings row seeded from an old default can outrank it. Rollback needs
    # no deploy: set this back to false (it already is, by default) and restart; the
    # underlying confidence lockout this bypasses is untouched either way.
    "opening_drive_earn_back_override": False,
}

RETIRED_MODEL_KEYS: frozenset[str] = frozenset({
    "llm_enabled",
    "llm_daily_call_cap",
    "llm_spend_ceiling_usd",
    "llm_timeout_s",
    "llm_cycle_budget_s",
    "run_now_trigger_enabled",
})
"""The six settings of the removed model layer (D12, 25 Nov 2026) that stay in :data:`DEFAULTS`, read by nothing.

All eight registered rule files froze them, and ``FrozenConfig`` raises for a stored key that ``DEFAULTS`` no longer has, so the keys
cannot be deleted. They get no ``TBOT_*`` name (:data:`ENV_OVERRIDES` leaves them out): a host variable set for a layer that is gone
must not pin a settings row, write a WARNING at every settings read, or reach a rule's freeze. A settings row for one of them is
accepted and read by nothing. ``tests/test_the_model_layer_is_gone.py`` pins that nothing reads them and
``tests/test_retired_model_keys_ignore_the_environment.py`` pins the environment half."""

RETIRED_MARKET_KEYS: frozenset[str] = frozenset({
    "market_reading_enabled",
})
"""The one setting of the removed market lane (S1, 25 Nov 2026) that stays in :data:`DEFAULTS`, at false, read by nothing.

Path A of the research brief: deleting the key would delete the operator's shared settings row at the first boot of the new code
(``ConfigTable.purge_excluded`` removes every row whose key is not in ``DEFAULTS``), and would move the rule loop's freeze, so the key is
kept, retired. Like :data:`RETIRED_MODEL_KEYS` it gets no ``TBOT_*`` name (:data:`ENV_OVERRIDES` leaves it out): a host variable set for a lane
that is gone must not pin a settings row, write a WARNING at every settings read, or reach a rule's freeze. A settings row for it is accepted and
read by nothing. ``tests/test_spy_and_qqq_are_gone.py`` pins that nothing reads it and that no environment name reaches it."""

# Environment variable -> config key. Adding a row is the only step needed to
# expose a new key for override. A retired key (above) is left out on purpose.
ENV_OVERRIDES: dict[str, str] = {
    f"TBOT_{key.upper()}": key for key in DEFAULTS
    if key not in RETIRED_MODEL_KEYS and key not in RETIRED_MARKET_KEYS
}

PREVIOUS_CAPS: dict[str, Any] = {
    "max_trades_per_day": 20,
    "opening_drive_max_fires_per_day": 8,
    "max_position_fraction": 0.25,
}
"""The three caps as they stood before the operator's instruction of 13 Oct 2026.

"Max trades per day make it 15" and "you can increase the buying cap" moved three built-in
defaults (``DEFAULTS``: 15, 15 and 0.40). This is the way they were, declared once, for the three
things that need it: the prod ceiling on the position fraction (the override is PAPER money, so
prod keeps 0.25), the boot's report of a settings row or an environment line that still holds
one of these (``tbot.risk.cost_gate``: the row outranks the new default and, being seeded
``ON CONFLICT DO NOTHING``, almost certainly does), and the documented way back -- set the three
rows to these values, then restart. Not a rollback the sync tool protects: a row equal to one of
these cannot be told from a stale seeded one, so naming it for clearing is the right thing, and
the way back is to set them again after clearing.
"""

PRE_FRIDAY: dict[str, Any] = {
    "max_cost_per_contract": 250.0,
    "daily_trading_budget": 900.0,
    "max_dte": 45,
    "chain_warm_max_dte": 60,
    "option_book_max_dte": 60,
    "quick_profit_fraction": 0.0,
}
"""The six values as they stood before the operator's FRIDAY-MODE of 19 Oct 2026.

Declared ONCE, as literals (a pin must not move if a shipped default one day does), for the four
things that need it: the prod ceilings and the prod pin (the mode is PAPER money, so prod keeps
exactly these at every door: the environment, a settings row, a credential and the defaults), the
boot's report of a row that still holds one (:data:`tbot.risk.cost_gate.FRIDAY_KEYS`: a row outranks
the new default and, being seeded ``ON CONFLICT DO NOTHING``, almost certainly does), the documented
rollback (:data:`FRIDAY_ROLLBACK`: SET these rows, then restart) and the Switches page. **Not**
added to :data:`PREVIOUS_CAPS`, whose three keys feed the 13 Oct report and are pinned by a test:
this is a second, dated record, not an edit of the first.

**``max_trades_per_day``, ``opening_drive_max_fires_per_day`` and ``macd_rsi_max_fires_per_day``
were here until the operator's 27 Oct 2026 reversal of FRIDAY-MODE's one-trade-a-day cap** ("if
you make $10 trades per day, we'll make $120"; "try multiple different strategies at a time"):
``DEFAULTS`` moved those three straight back to 15, 15 and 10, so they are CURRENT again, not a
value to roll back to, and they leave this dict (and, since :data:`tbot.risk.cost_gate.FRIDAY_KEYS`
is ``tuple(PRE_FRIDAY)``, the FRIDAY-MODE stale-row reading). The first two rejoin
:data:`PREVIOUS_CAPS`'s own stale-row story (``CAP_KEYS``, unchanged by this revert: it already
named a row seeded at the OLDER default, 20 and 8, as the certain relic). The third,
``macd_rsi_max_fires_per_day``, was never part of :data:`PREVIOUS_CAPS` and has no stale-row
detection of its own after this revert; the live bot never ran FRIDAY-MODE's code, so no settings
row was ever seeded at its 1, and none needs to be assumed stale.
"""

FRIDAY_NEW_KEYS: frozenset[str] = frozenset({"quick_profit_fraction", "chain_warm_max_dte"})
"""The FRIDAY-MODE keys that did not exist before it. No earlier boot can have seeded a stale copy
of the rollback value, so a row at it is always the operator going back (the entry decay horizon's
rule); every other key in :data:`PRE_FRIDAY` is OLD and every table seeded before 19 Oct 2026
holds its old value (the DRIVE-TRIGGER ambiguity)."""

FRIDAY_ROLLBACK: dict[str, Any] = {k: v for k, v in PRE_FRIDAY.items()
                                   if k != "option_book_max_dte"}
"""The five rows that put the bot back as it was on 18 Oct 2026 (FRIDAY-MODE): SET them, restart.

**Rows to keep, not rows to clear:** the built-in defaults ARE the mode, so deleting a rollback row
re-seeds it and silently undoes the rollback. :func:`standing_rollback_rows` names them so
:mod:`tbot.storage.config_sync` leaves them through a bare ``--apply``. The recorder's band
(``option_book_max_dte``) is not here: it records and decides nothing, and a stale 60 should be
cleared. A prod profile runs :data:`PRE_FRIDAY` regardless (:data:`PROD_CEILINGS`, :data:`PROD_PINNED`).
"""

HELD_WATCH_MODES: tuple[str, ...] = ("off", "publish")
"""The values ``held_watch_mode`` may hold, from ANY source (HELD-WATCH-A).

``act`` is deliberately NOT here. It is the name part B will give the engine acting on a tick, it is
not built, and a mode that exists in a spelling but not in the code is how a setting "works" and does
nothing (the failure :data:`tbot.storage.config_table.NOT_YET_READ` exists for). So it is refused, by
name, at every door (a settings row, ``TBOT_HELD_WATCH_MODE``, a prod profile) with
:data:`HELD_WATCH_ACT_REFUSAL`, and is never read as ``publish``:
``test_held_watch_mode_act_was_accepted_before_it_was_built``.
"""

HELD_WATCH_ACT_REFUSAL = "act is not built yet"
"""The words every refusal of ``held_watch_mode: act`` carries."""

HELD_WATCH_RANGES: dict[str, tuple[float, float]] = {
    "held_watch_seconds": (2.0, 30.0),
    "held_watch_max_requests_per_60s": (6, 24),
}
"""The closed range each of the watch's numbers may take, from ANY source.

Declared once and read by both doors, as :data:`QUICK_PROFIT_RANGES` is: ``config_table.BOUNDS``
(a shared settings row) and :data:`ENV_RANGES` (a ``TBOT_*`` variable). Two seconds is the floor
because the venue's own quote moves no faster than this poll can read and a request a second is 60 of
the endpoint's 60; 30 s is where a "watch" is just a second cycle. Six to 24 a minute: below six the
watch reads a held lot less often than every ten seconds, which is a cadence no operator asked for;
above 24 it would spend half the 48-request window by itself (the reservation would refuse most of it
anyway). 5.0 and 12 are inside, so the way back is a legal value.
"""

HELD_WATCH_ROLLBACK: dict[str, str] = {"held_watch_mode": "off"}
"""The one row that puts the loop back exactly as it was (HELD-WATCH-A).

A row to **keep**, not to clear, for the reason :data:`QUICK_PROFIT_ROLLBACK`'s are: the built-in
default is ``publish``, so deleting the ``off`` row re-seeds it and silently undoes the rollback.
:func:`standing_rollback_rows` names it so :mod:`tbot.storage.config_sync` leaves it.
"""

HELD_READ_MODES: tuple[str, ...] = ("off", "shadow", "act")
"""The values ``held_read_mode`` may hold, from ANY source (HELD-WATCH-ACT, 17 Nov 2026).

Declared once and read by every door: ``config_table.FORMATS`` (a shared settings row), the
environment door (``TBOT_HELD_READ_MODE``), the prod pin and the engine. ``off`` reads nothing;
``shadow`` sends the in-cycle read and logs what it said, and decides nothing; ``act`` prices a
``long_term`` lot's exit off it. A word that is none of the three is NEVER read as the nearest one:
it reads ``off``, the reading that can only sell less
(``test_an_unreadable_held_read_mode_was_read_as_the_nearest_mode``).
"""

HELD_READ_PINNED: dict[str, Any] = {"held_read_mode": "off"}
"""Keys a PROD profile runs at exactly this value, whatever any source says (HELD-WATCH-ACT).

The read makes a held lot sellable on a price the chain scan did not produce, which is the paper
account's own decision (the operator's, 17 Nov 2026) and rests on no measured edge. A prod profile,
or any real-money venue's credentials, runs it OFF at every door (a ``TBOT_*`` line, a settings row
and the boot's own path). A separate dict from :data:`PROD_PINNED` on purpose, as
:data:`LONG_TERM_PINNED` is: that one is held to an exact equality by
``test_the_prod_pins_and_floors_come_from_the_documented_rollback``. :func:`enforce_profile` applies
it after the environment AND after the settings table, judged by exact string equality so a
``True``, a number or ``Act`` does not slip by.
"""

HELD_READ_ROLLBACK: dict[str, Any] = {"held_read_mode": "off"}
"""The one row that puts the exit stage back exactly as it was (HELD-WATCH-ACT).

A row to **keep**, not to clear: the built-in default is ``act``, so deleting the ``off`` row
re-seeds it and silently undoes the rollback. The key is NEW, so no old default can have seeded a
stale ``off`` and a row at this value is always the operator going back.
:func:`standing_rollback_rows` names it (and a ``shadow`` row) so :mod:`tbot.storage.config_sync`
leaves it through a bare ``--apply``. Then a restart.
"""

HELD_READ_KEEP_TRYING_PINNED: dict[str, Any] = {"held_read_keep_trying": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says (HELD-READ-EVERY-5S, 22 Nov 2026).

A held read that keeps trying sends a request to the venue's market-data host at every step through a slow host and
waits only a minute after a rate limit. It is the paper account's own decision (the operator's, 22 Nov 2026) and rests
on no measured edge, so a prod profile, or any real-money venue's credentials, runs it OFF at every door (a ``TBOT_*``
line, a settings row and the boot's own path), judged with ``is not`` so a ``1``, a string or ``None`` is replaced by
the real boolean. A separate dict from :data:`PROD_PINNED`, as :data:`HELD_READ_PINNED` is. :func:`enforce_profile`
applies it after the environment AND after the settings table."""

HELD_READ_KEEP_TRYING_ROLLBACK: dict[str, Any] = {"held_read_keep_trying": False}
"""The one row that puts the held read back exactly as row 19 left it (HELD-READ-EVERY-5S): the key false, then a restart.

A row to **keep**, not to clear: the built-in default is ``True``, so deleting the ``False`` row re-seeds it and
silently undoes the rollback. The key is NEW, so no old default can have seeded a stale ``False``.
:func:`standing_rollback_rows` names it so :mod:`tbot.storage.config_sync` leaves it through a bare ``--apply``."""


def held_keep_trying_on(config: Mapping[str, Any]) -> bool:
    """Whether the held read keeps trying for this configuration (HELD-READ-EVERY-5S).

    Fail-closed, and the one reader the boot wiring and its line share: ON only when ``held_read_keep_trying`` **is**
    ``True`` (a ``1``, a string or a missing key is not) AND the profile **is** ``paper`` (a missing, misspelt or
    ``prod`` profile reads as not paper). A second lock behind :data:`HELD_READ_KEEP_TRYING_PINNED`, as
    ``Engine._held_read_mode`` is behind ``HELD_READ_PINNED``."""
    return (config.get("held_read_keep_trying") is True
            and config.get("profile") == PAPER)


PROD_HELD_WATCH: dict[str, Any] = {
    "mode_ceiling": "publish",
    "seconds_floor": 5.0,
    "max_requests_ceiling": 12,
}
"""What a PROD profile may run of the held-position watch, whatever any source says.

Not in :data:`PROD_CEILINGS`, :data:`PROD_FLOORS` or :data:`PROD_PINNED` on purpose: those three are
pinned by exact-set tests, and the watch needs all three SHAPES at once -- a ceiling on the request
count (lower is safer), a floor on the cadence (higher is safer), and an ORDERED mode where prod may
choose ``off`` (a rollback must work on prod too, so a plain pin to ``publish`` would force the watch
ON) but may never exceed ``publish``. Applied by :func:`enforce_profile` after the environment AND
the settings table. Paper is bounded only by :data:`HELD_WATCH_RANGES`.
"""

RICH_BAND_KEY: str = "opening_drive_rich_premium_max"
"""The configuration key that sets how rich an expiry the opening drive may buy (DRIVE-NEXT-BEST)."""

RICH_BAND_RANGES: dict[str, tuple[float, float]] = {
    RICH_BAND_KEY: (0.05, 0.25),
}
"""The closed range the drive's rich-expiry band may take, from ANY source (DRIVE-NEXT-BEST).

Declared once and read by both doors exactly as :data:`QUICK_PROFIT_RANGES` is:
``config_table.BOUNDS`` (a shared settings row) and :data:`ENV_RANGES` (a ``TBOT_*`` variable).
The floor is the shared ``volatility.FAIR_BAND`` (0.05, the line the drive has always used), so
the paper default (0.09) and the way back (0.05, also prod's value) are inside and nothing below
the floor exists: an expiry is
RICH only above 0.05, so a lower band could not skip anything more. The ceiling is 25 points of
implied volatility over realised, past which the contract is not one a premium buyer should be
paying for under any reading of "fair". 0.09 and 0.13 -- the values the funnel replay
(``docs/audit/research/funnel-replay-2026-10-13.md``) named, 9 points clearing every 09:31 to 10:00
cycle of 13 Oct and 13 the whole day -- are inside.
"""

RICH_BAND_PROD: float = 0.05
"""The band a prod profile runs, and the paper rollback: the shared line, whatever any source says.

A literal on purpose (the pin must not move if the shipped default one day does); a test holds it
equal to ``volatility.FAIR_BAND`` and to the key's own floor. The paper default (0.09) is above it
by decision. It is the ceiling in
:data:`PROD_CEILINGS`: a LOWER band skips more expiries, which is the safer side, so the clamp is
a ``min`` exactly as for the drive's other limits.
"""

PROD_CEILINGS: dict[str, float] = {
    "drawdown_halt_fraction": 0.30,
    "kill_switch_daily_loss_fraction": 0.30,
    "max_concurrent_positions": 1,
    "max_total_exposure_fraction": 0.60,
    "opening_drive_max_fires_per_day": 1,
    "opening_drive_end_min": 28.0,
    # DRIVE-NEXT-BEST: paper may buy through an expiry 9 or 13 points over realised; a prod
    # profile keeps the shared 0.05 line (a LOWER band skips more, so the min is the safe side).
    RICH_BAND_KEY: RICH_BAND_PROD,
    # The operator's 13 Oct 2026 "buying cap" increase (0.25 -> 0.40) is paper money. The prod
    # ceiling is the value it had, taken from PREVIOUS_CAPS so the two cannot differ.
    "max_position_fraction": PREVIOUS_CAPS["max_position_fraction"],
    # FRIDAY-MODE (19 Oct 2026): the bigger contract, the bigger day, the longer expiries and the
    # wider chain fetch are PAPER money. Prod keeps the values it had, from the one constant
    # (`PRE_FRIDAY`). For all five a LOWER number is the safer one: a smaller contract, a smaller
    # day, a shorter window, a narrower fetch, a shorter record.
    "max_cost_per_contract": PRE_FRIDAY["max_cost_per_contract"],
    "daily_trading_budget": PRE_FRIDAY["daily_trading_budget"],
    "max_dte": PRE_FRIDAY["max_dte"],
    "chain_warm_max_dte": PRE_FRIDAY["chain_warm_max_dte"],
    "option_book_max_dte": PRE_FRIDAY["option_book_max_dte"],
}
"""The most a prod day or a prod drawdown may ever be allowed to lose.

A **ceiling, not a setting**: :func:`load_config` applies it with ``min`` after
the environment has been read, so a row here can only ever lower a number. That
asymmetry is the point. Prod's whole instruction is "we can't afford to lose
money", and a mechanism that merely *sets* a value can be widened again by an
explicit ``TBOT_DRAWDOWN_HALT_FRACTION=0.9`` in the same ``.env`` -- silently,
and looking exactly like an intended override. A clamp cannot be.

0.30 of a $1,000 float is the $300 the operator named. Paper keeps 0.80 and
0.50, which are not oversights: paper is buying observations with money it has
already decided it can lose.

Every key here must be one where **lower is safer**, because the clamp is
``min``. A key where lower means *looser* -- a minimum-confidence floor, a
minimum premium -- would be silently inverted, tightening nothing and loosening
the gate it was meant to enforce. ``test_every_prod_ceiling_is_a_key_where_lower_is_safer``
fails the build rather than asking anyone to remember that.

The two counts are here for the same reason as the two fractions. Concurrency is
the multiplier on a bad day: prod holds one position, stage holds the two the
exposure ceiling permits. And the drive fires once a day in prod, which is the
strategy as designed and measured -- one contract, once a day, in the direction
of the move -- against fifteen on stage since 13 Oct 2026 (eight before), which is
not a target but the absence of one.

``max_position_fraction`` is here since 13 Oct 2026 for a different reason: it is a
PAPER-money increase (0.25 -> 0.40, the operator's "you can increase the buying
cap"), so the real desk's per-position share is held at the 0.25 it always had.
The ceiling is :data:`PREVIOUS_CAPS`'s value, never a second copy of it.
"""

QUICK_PROFIT_ROLLBACK: dict[str, Any] = {
    "quick_profit_enabled": False,
    "target_friction_multiple": 10.0,
    "max_hold_hours": 2.0,
}
"""The three values that put the cost gate and the exit ladder back as they were on 4 Oct 2026.

The operator's paper-money override of 5 Oct 2026 (CLAUDE.md section 4: multiple 4, a $12
quick-profit tier, a one-hour hold) is undone by SETTING these three keys -- as settings
rows or ``TBOT_*`` variables -- and restarting. They are **rows to keep, not rows to clear**:
the built-in defaults are the override, so a row equal to one of these is a deliberate
rollback and :mod:`tbot.storage.config_sync` must not tell the operator to delete it (a delete
re-seeds the override's defaults and silently undoes the rollback; test
``test_the_rollback_rows_were_deleted_by_the_remedy_the_sync_tool_prints``). It is also what a
PROD profile runs: the override is paper-only (:data:`PROD_FLOORS`, :data:`PROD_PINNED`).
"""

QUICK_PROFIT_RANGES: dict[str, tuple[float, float]] = {
    "target_friction_multiple": (3.0, 30.0),
    "quick_profit_dollars": (5.0, 40.0),
    "max_hold_hours": (0.5, 4.0),
    "reentry_after_profit_cooloff_minutes": (5.0, 120.0),
}
"""The closed range each of the override's numbers may take, from ANY source.

Declared once, here, and read by both doors: ``config_table.BOUNDS`` (a shared settings
row) and :data:`ENV_RANGES` (a ``TBOT_*`` variable). The environment path had no bounds at
all, so ``TBOT_QUICK_PROFIT_DOLLARS=0.5`` -- a take-profit that nets under the round-trip fee
-- and ``TBOT_MAX_HOLD_HOURS=99`` loaded without a word while the same values in a row were
refused (``test_an_environment_value_outside_the_bounds_was_accepted``). The reasons for each
end are written where the row's bound is, in ``config_table``.
"""

FRIDAY_RANGES: dict[str, tuple[float, float]] = {
    "quick_profit_fraction": (0.0, 0.10),
    "chain_warm_max_dte": (45, 120),
}
"""The closed range each of FRIDAY-MODE's two new numbers may take, from ANY source.

Declared once and read by both doors, as :data:`QUICK_PROFIT_RANGES` is: ``config_table.BOUNDS`` (a
shared settings row) and :data:`ENV_RANGES` (a ``TBOT_*`` variable). ``quick_profit_fraction`` 0
to 0.10: zero is the pre-Friday tier (the rollback and what prod runs) and must be inside; above
a tenth of the premium the take-profit is a slow target on every contract (the +50% ladder rung
is the ceiling), and 0.04 is inside. ``chain_warm_max_dte`` 45 to 120: the floor is the hot band (a
warm band under it would be a subset of the hot one and fetch nothing new), the ceiling is where
the warm sweep list (6 requests a cycle) would take longer than the quotes live; 60 (the rollback,
and prod) and 90 are inside.
"""

DYN_LITE_RANGES: dict[str, tuple[float, float]] = {
    "stop_fraction": (0.10, 0.50),
    "loser_cut_minutes": (3.0, 60.0),
    "loser_cut_reach_dollars": (1.0, 20.0),
}
"""The closed range each of the stop dial and the loser cut's numbers may take, from ANY source.

Declared once, here, and read by both doors exactly as :data:`QUICK_PROFIT_RANGES` is:
``config_table.BOUNDS`` (a shared settings row) and :data:`ENV_RANGES` (a ``TBOT_*`` variable).
``stop_fraction``'s upper end is 0.50 -- the ladder's own stop, which must stay inside so that
the way back is a legal value -- and nothing above it is a tighter stop; its lower end is 0.10,
under which ordinary variance on a $100 contract stops it out. ``loser_cut_minutes`` 3 to 60:
under three minutes the cut sells a lot on the spread it was bought across; over an hour the
ladder's own clock has already sold it. ``loser_cut_reach_dollars`` 1 to 20: under $1 nothing
protects a lot from the cut, over $20 it is the $12 tier's job, not this rule's.
"""

GIVEBACK_RANGES: dict[str, tuple[float, float]] = {
    "giveback_gate_dollars": (3.0, 12.0),
    "giveback_fraction": (0.10, 0.50),
}
"""The closed range the give-back rung's gate may take, from ANY source (PROFIT-TURN).

Declared once and read by both doors exactly as :data:`QUICK_PROFIT_RANGES` is:
``config_table.BOUNDS`` (a shared settings row) and :data:`ENV_RANGES` (a ``TBOT_*`` variable).
Under $3 a contract's own spread noise arms the rung and it sells on every tick of a lot that is
up a few cents (the measured round trip is $2.57 of spread plus $0.12 of fees); above $12 it is
the quick-profit tier's job, which sells at +$12 first. $5 -- the D7P5 arm's frozen value and the
loser cut's reach -- is inside.

``giveback_fraction`` 0.10 to 0.50: under a tenth of the peak gain the threshold is the two-tick
floor again (the one-cent flicker the fraction exists to ignore); over a half it is a stop, not a
profit lock. 0.25 is inside.
"""

PROFIT_TURN_ROLLBACK: dict[str, Any] = {
    "giveback_enabled": False,
    "stop_fraction": 0.50,
    "loser_cut_enabled": False,
}
"""The three values that put the exit ladder back as it was on 12 Oct 2026 (PROFIT-TURN).

The operator's paper-money decision of 13 Oct 2026 (give-back on, stop 0.25; the loser cut is
OFF, as at 9e5245d) is undone by SETTING these keys -- as settings rows or ``TBOT_*`` variables --
and restarting. **Rows to keep, not rows to clear:** the built-in defaults ARE the decision, so a
row equal to one of these is a deliberate rollback and :mod:`tbot.storage.config_sync` must not
tell the operator to delete it (a delete re-seeds the new defaults and silently undoes the
rollback). It is also what a PROD profile runs (:data:`PROD_PINNED`).

``loser_cut_enabled`` False is in the set although it is the default again (13 Oct, the lead's
decision after the replay of the live code: the 10-minute cut cost -$22 / -$18 against the old
ladder): the key, its bounds, its boot line and its prod pin stay, so a row of false is the one
place the cut is held OFF if a future default turns it on, and a stale ``true`` has a documented
way back.

The master is ``giveback_enabled``: these rows are the rollback only while it is False (the
rollback is a set, and a lone ``stop_fraction`` 0.5 under a live give-back is far more likely the
first boot of STACK-1's seeded copy of the old default, which must be named for clearing). See
:func:`standing_rollback_rows`.
"""

TREND_MODES: tuple[str, ...] = ("off", "shadow", "act")
"""What ``exit_trend_mode`` may hold, from ANY source. Declared once: the settings table's format
check and the environment's meaningless-value check both read it (PROFIT-TURN)."""

TREND_ROLLBACK: dict[str, str] = {"exit_trend_mode": "off"}
"""The one row that switches the chart-reading exit off again (PROFIT-TURN).

A row to **keep**, not to clear, for the reason :data:`ENTRY_DECAY_ROLLBACK` is: the built-in
default ("act") IS the paper decision, so deleting the "off" row re-seeds it and silently undoes
the rollback. The key is NEW, so no old default can have seeded a stale "off": a row at this
value is always the operator going back. :func:`standing_rollback_rows` names it.
"""

RICH_BAND_ROLLBACK: dict[str, float] = {RICH_BAND_KEY: RICH_BAND_PROD}
"""The one row that puts the drive's rich-expiry skip back at the shared +5 line (DRIVE-NEXT-BEST).

A row to **keep**, not to clear, for the reason :data:`QUICK_PROFIT_ROLLBACK`'s are: the built-in
paper default (0.09) IS the decision, so deleting the 0.05 row re-seeds 0.09 and silently undoes
the rollback. :func:`standing_rollback_rows` names it so :mod:`tbot.storage.config_sync` leaves it.
The key is NEW, so no old default can have seeded a stale 0.05 and a row at it is always the
operator going back (and the boot line says that this host is running the rollback).
"""

ENTRY_DECAY_RANGES: dict[str, tuple[float, float]] = {
    "entry_decay_horizon_hours": (0.5, 4.0),
}
"""The closed range the entry decay horizon may take, from ANY source (DECAY-HORIZON).

Declared once, here, and read by both doors exactly as :data:`QUICK_PROFIT_RANGES` is:
``config_table.BOUNDS`` (a shared settings row) and :data:`ENV_RANGES` (a ``TBOT_*`` variable).
The ceiling is ``theta_budget x 6.5 / horizon``, so the ends are the ceilings they make:
0.5 hours is 260% of premium a day (above that nothing is refused for time alone and the
filter is a decoration), 4.0 hours is 32.5% (below that nearly every affordable contract is
refused, which is a halt and not a rule). 2.0 -- the horizon the filters were derived and
measured on, and what prod runs -- is inside, so that the way back is a legal value.
"""

ENTRY_DECAY_PROD_HOURS: float = QUICK_PROFIT_ROLLBACK["max_hold_hours"]
"""The entry decay horizon a prod profile runs: the two-hour hold the filters were derived on.

Taken from the documented rollback's ``max_hold_hours`` (never a second literal), because that
two hours IS the horizon: :data:`tbot.risk.exits.ENTRY_DECAY_HORIZON_HOURS` is the same number
read from the ladder's own declaration, and ``test_the_entry_decay_horizon_has_one_value_in_
three_places`` fails if the three ever differ.
"""

ENTRY_DECAY_ROLLBACK: dict[str, float] = {"entry_decay_horizon_hours": ENTRY_DECAY_PROD_HOURS}
"""The one row that puts the entry decay filters back at the 65% a day ceiling (DECAY-HORIZON).

A row to **keep**, not to clear, for the reason :data:`QUICK_PROFIT_ROLLBACK`'s are: the
built-in default (1.0) IS the paper decision, so deleting the 2.0 row re-seeds it and silently
undoes the rollback. :func:`standing_rollback_rows` names it so :mod:`tbot.storage.config_sync`
leaves it. Not part of :data:`QUICK_PROFIT_ROLLBACK`, whose three keys are pinned as a set.
"""

CHART_GATE_RANGES: dict[str, tuple[float, float]] = {
    "chart_gate_rsi_ceiling": (60.0, 90.0),
    "chart_gate_rsi_floor": (10.0, 40.0),
    "chart_gate_ema_period": (5.0, 60.0),
    "drive_refire_gap_chart_agrees_min": (5.0, 60.0),
    "drive_refire_min_move_change": (0.0005, 0.006),
    "drive_refire_min_move_change_when_chart_agrees": (0.0005, 0.003),
}
"""The closed range each chart-gate number may take, from ANY source (CHART-GATE).

Declared once, here, and read by both doors exactly as :data:`QUICK_PROFIT_RANGES` is:
``config_table.BOUNDS`` (a shared settings row) and :data:`ENV_RANGES` (a ``TBOT_*`` variable).
The RSI ceiling's top (90) and floor's bottom (10) are not "off" switches: a ceiling of 100 or a
floor of 0 would silently end term (c), and ``chart_gate_enabled`` is the switch. The two ranges
cannot cross (a floor of at most 40 against a ceiling of at least 60). The EMA period is five to
sixty bars (25 minutes to 5 hours). The re-entry gap is five to sixty minutes: under five the
same bar is re-read, over sixty the faster gap is no faster than a one-hour hold; thirty, what
prod runs and the way back, is inside. The two move-change keys are fractions of the open (the
unit ``opening_drive_move_threshold`` is in): 0.05% to 0.60% for the standing one, 0.05% to 0.30%
for the chart-agrees one -- under 0.05% a re-entry is the same print read again (TSLA's
five-minute bar moves 11 to 36 basis points), and 0.30% is the standing value, so the way back
is inside both.
"""

DRIVE_REFIRE_MOVE_CHANGE_PROD: float = 0.003
"""The move change a re-entry needs on a prod profile: 0.30% of the open, what the reader fell
back to before the key was declared. A literal on purpose: the pin must not move if the shipped
default one day does."""

CHART_GATE_MODES: tuple[str, ...] = ("off", "record", "veto")
"""What ``chart_gate_mode`` may hold, from ANY source (CHART-GATE, 14 Oct 2026). Declared once:
the settings table's format check, the environment's meaningless-value check and the reader
(``tbot.shadow_learning.compute.opening_drive.chart_gate_mode``) all read it. ``off`` reads no chart; ``record``
reads it and records the verdict and refuses nothing; ``veto`` refuses on a vetoed or unreadable
chart. Ordered by strictness: a prod profile holds the key at the strictest."""

DRIVE_REFIRE_GAP_PROD: float = 30.0
"""The re-entry gap a prod profile runs, in minutes: the thirty it always had.

A literal on purpose, and it is why :data:`CHART_GATE_PINNED` no longer reads
``DEFAULTS["drive_refire_min_gap_min"]``: that line was a copy of the shipped default made at
import time, correct only while the default was thirty. The operator's 13 Oct 2026 request moved
the shipped default to one minute, and a pin that follows its default is a pin that moves with
it (``test_the_prod_chart_agrees_gap_followed_the_shipped_base_gap``).
"""

DRIVE_TRIGGER_PROD: float = 0.0030
"""The opening drive's trigger a prod profile may not go below: 0.30% of the open (DRIVE-TRIGGER).

A literal, for the same reason as :data:`DRIVE_REFIRE_GAP_PROD`: the shipped paper default is 0.0015
and a floor that read it would be no floor."""

CHART_GATE_PINNED: dict[str, Any] = {
    "chart_gate_enabled": False,
    # The mode is held at the STRICT end on prod so that no door can make it `record` or `off`
    # there; the gate itself stays off through the switch above exactly as at 4453217 (and the
    # drive does not run on prod at all). The effective prod mode is therefore `off`, unchanged.
    "chart_gate_mode": "veto",
    "drive_refire_gap_chart_agrees_min": DRIVE_REFIRE_GAP_PROD,
    "drive_refire_min_move_change": DRIVE_REFIRE_MOVE_CHANGE_PROD,
    "drive_refire_min_move_change_when_chart_agrees": DRIVE_REFIRE_MOVE_CHANGE_PROD,
    "drive_refire_directional": False,
}
"""Keys a PROD profile runs at exactly this value, whatever any source says (CHART-GATE).

The chart gate is the paper account's own decision (the operator's, 13 Oct 2026) and the faster
re-entry it permits is paper-only: prod keeps the thirty minutes it had, and the gate itself is
OFF there. A separate dict from :data:`PROD_PINNED` on purpose: that one is held to an exact
equality by ``test_the_prod_pins_and_floors_come_from_the_documented_rollback``, and these are
not part of the quick-profit rollback. :func:`enforce_profile` applies both after the
environment AND after the settings table.
"""

CHART_GATE_ROLLBACK: dict[str, Any] = {"chart_gate_enabled": False,
                                       "drive_refire_directional": False}
"""The two rows that put the drive back as it was (CHART-GATE): the chart gate off and the
re-fire's move condition symmetric again.

Rows to **keep**, not to clear, for the reason :data:`QUICK_PROFIT_ROLLBACK`'s are: the built-in
defaults (ON, one-sided) ARE the paper decision, so deleting a False row re-seeds the default
and silently undoes the rollback. :func:`standing_rollback_rows` names them so
:mod:`tbot.storage.config_sync` leaves them. A ``chart_gate_mode`` row at any legal mode is kept
the same way (the key is new: no old default can have seeded a stale one), so the one row to the
veto -- ``chart_gate_mode`` ``veto`` -- survives a bare ``--apply``.
"""

MACD_RSI_RANGES: dict[str, tuple[float, float]] = {
    "macd_rsi_rsi_low": (10.0, 45.0),
    "macd_rsi_rsi_high": (55.0, 90.0),
    "macd_rsi_rsi_exit": (40.0, 60.0),
    "macd_rsi_adx_flat": (5.0, 40.0),
    "macd_rsi_first_signal_min": (5.0, 90.0),
    "macd_rsi_last_signal_min": (60.0, 385.0),
    "macd_rsi_cooloff_min": (0.0, 120.0),
    "macd_rsi_take_profit_dollars": (20.0, 40.0),
    "macd_rsi_min_dte": (0.0, 30.0),
}

SIGNAL_DESK_RANGES: dict[str, tuple[float, float]] = {
    "signal_desk_mean_reversion_rsi_low": (10.0, 45.0),
    "signal_desk_mean_reversion_rsi_high": (55.0, 90.0),
    "signal_desk_macd_cross_floor": (0.0, 0.70),
    "signal_desk_shadow_act_threshold": (0.05, 0.33),
}
"""CONSOLE-RELIABILITY (13 Nov 2026): signal_desk's first 2 real tunable signals
(`mean_reversion`, `macd_cross`) -- deliberately NOT `momentum`/`negative_gamma`/
`conviction`, which either share code with other live strategies (a tunable override
there would be a side-channel into their own behavior) or have no independent numeric
lever at all. Same declare-once-read-by-both-doors pattern as :data:`MACD_RSI_RANGES`
right above: `config_table.BOUNDS` (a shared settings row) and :data:`ENV_RANGES`
(a `TBOT_*` line)."""
"""The closed range each MACD/RSI number may take, from ANY source (MACD-RSI, 18 Oct 2026).

Declared once, here, and read by both doors exactly as :data:`CHART_GATE_RANGES` is:
``config_table.BOUNDS`` (a shared settings row) and :data:`ENV_RANGES` (a ``TBOT_*`` line). The
six dials (everything but the cool-off) are the SAME numbers as
``tbot.shadow_learning.compute.macd_rsi._PARAM_RANGES``, the reader's own lock, and a test holds the two equal
(the take-profit target joins them once that module reads it).
The RSI lines cannot cross (a low of at most 45 against a high of at least 55) and neither end
is an "off" switch: a low of 0 or a high of 100 would make the signal unreachable, and
``macd_rsi_enabled`` is the switch. The exit line is 40 to 60 (a PUT lot reads 100 minus it).
ADX 5 to 40: under 5 the flat filter ignores nothing, over 40 it ignores nearly every reading.
The window is 5 to 90 minutes for its first close (09:35 to 11:00 ET) and 60 to 385 for its
last, so 09:35 and 15:00 (5 and 330) are inside and the last close cannot be set past the 16:00
session close.
The cool-off is 0 (none) to 120 minutes. The take-profit target is $20 to $40 a contract, around
the operator's $30 to $40 (the global quick-profit tier is $12, which it replaces for these lots).
The minimum days to expiry is 0 (the same-day expiry is admitted) to 30 calendar days.
``macd_rsi_max_fires_per_day`` is deliberately NOT here:
like ``opening_drive_max_fires_per_day`` it has no ``ENV_RANGES`` entry (a ``_CEILINGS`` count,
where a sign typo refuses rather than loosens) and its settings-row bound lives in
``config_table.BOUNDS``.
"""

MACD_RSI_PINNED: dict[str, Any] = {
    "macd_rsi_enabled": False,
    "macd_rsi_indicator_exit_enabled": False,
}
"""Keys a PROD profile runs at exactly this value, whatever any source says (MACD-RSI).

The strategy is the paper account's own decision (the operator's, 18 Oct 2026) and has shown no
edge in this repository's own evidence, so a prod profile -- or any real-money venue's
credentials, which force it -- runs it OFF: no entry and no indicator exit, at every door (a
``TBOT_*`` line, a settings row and the boot's own path). A separate dict from
:data:`PROD_PINNED` on purpose, as :data:`CHART_GATE_PINNED` is: that one is held to an exact
equality by ``test_the_prod_pins_and_floors_come_from_the_documented_rollback`` and these are
not part of the quick-profit rollback. Disjoint from it, by test. :func:`enforce_profile`
applies it after the environment AND after the settings table, and a value that is not the
literal ``False`` (a ``0``, a string) is replaced.
"""

MACD_RSI_ROLLBACK: dict[str, Any] = {"macd_rsi_enabled": False,
                                     "macd_rsi_indicator_exit_enabled": False}
"""The rows that put the bot back as it was (MACD-RSI): the entry off, and the indicator exit off.

Rows to **keep**, not to clear, for the reason :data:`QUICK_PROFIT_ROLLBACK`'s are: the built-in
defaults (ON) ARE the paper decision, so deleting a False row re-seeds the default and silently
undoes the rollback. Both keys are NEW, so no old default can have seeded a stale False and a
row at this value is always the operator going back. :func:`standing_rollback_rows` names them
(a bool, judged with ``is``) so :mod:`tbot.storage.config_sync` leaves them. The one row that
stops a new entry is ``macd_rsi_enabled`` false, then a restart.
"""

_MACD_RSI_WATCH_DIALS = ("rsi_low", "rsi_high", "rsi_exit", "adx_flat", "first_signal_min",
                         "last_signal_min")

MACD_RSI_WATCH_RANGES: dict[str, tuple[float, float]] = {
    "macd_rsi_watch_target_bp": (5.0, 100.0),
    "macd_rsi_watch_stop_bp": (5.0, 100.0),
    "macd_rsi_watch_cooloff_min": (0.0, 120.0),
    **{f"macd_rsi_{sym}_{dial}": (0.0, MACD_RSI_RANGES[f"macd_rsi_{dial}"][1])
       for sym in ("spy", "qqq") for dial in _MACD_RSI_WATCH_DIALS},
}
"""The closed range each watcher number may take, from ANY source (MACD-RSI pages, 19 Oct 2026).

Read by both doors, exactly as :data:`MACD_RSI_RANGES` is: ``config_table.BOUNDS`` and
:data:`ENV_RANGES`. The shadow target and stop are 5 to 100 basis points of the underlying; the
cool-off is 0 (none) to 120 minutes. A per-symbol dial runs from 0.0, which MEANS "use TSLA's
dial" and is the default, up to the top of the TSLA dial's own range. A value between 0 and the
bottom of that range is legal to store and is ignored by the reader (said once), because the
settings-row door has one closed interval per key and 0 is the "inherit" sentinel.
"""

MACD_RSI_WATCH_PINNED: dict[str, Any] = {"macd_rsi_watch_enabled": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says (MACD-RSI pages).

The watcher only records, but it sends requests on the data key of an account that may hold real
money, and the rule has shown no edge, so a prod profile (or any real-money venue's credentials)
runs it OFF at every door. A separate dict from :data:`MACD_RSI_PINNED` on purpose: that one is
held by the strategy's own tests. :func:`enforce_profile` applies it after the environment AND the
settings table, judged with ``is not`` so a ``0`` or a string is replaced.
"""

MACD_RSI_WATCH_ROLLBACK: dict[str, Any] = {"macd_rsi_watch_enabled": False}
"""The row that stops the watcher: a row to **keep**, not to clear, because the shipped default
(ON) is the decision and deleting a False row would re-seed it
(:func:`standing_rollback_rows`). The key is NEW, so a row at this value is always the operator
going back. Then restart."""

MANUAL_CLOSE_PINNED: dict[str, Any] = {"manual_close_enabled": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says (OPERATOR-MANUAL-CLOSE).

A manual close causes a real order, and this mechanism is the operator's own paper-account
convenience -- a one-step CLI standing in for the dashboard button CLAUDE.md section 7 refuses
to let exist. A prod profile (or any real-money venue's credentials) runs it OFF at every door:
``python -m tbot.ops.manual_close`` refuses to write, and even a row or a stray ``TBOT_*`` line
that slipped past that refusal is read back to ``False`` here, after the environment and the
settings table have both had their say, judged with ``is not`` so a ``0`` or a string is
replaced exactly as :data:`MACD_RSI_WATCH_PINNED` already is."""

MANUAL_CLOSE_ROLLBACK: dict[str, Any] = {"manual_close_enabled": False}
"""The row that stops manual close: a row to **keep**, not to clear, because the shipped default
(ON, paper only) is the decision and deleting a ``False`` row would re-seed it
(:func:`standing_rollback_rows`). The key is NEW, so a row at this value is always the operator
going back. Then restart."""

MANUAL_CLOSE_FAST_LANE_PINNED: dict[str, Any] = {"manual_close_fast_lane": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says (N16, 20 Nov 2026).

The fast lane sends a real order within seconds of a click, from a pass that is not a cycle. It is
the paper account's own convenience and rests on no measurement, so a prod profile (or any
real-money venue's credentials) runs it OFF at every door: the environment, the settings table and
:func:`enforce_profile` called again. Judged with ``is not``, so a ``1``, a string or ``None`` is
replaced by the real boolean, exactly as :data:`MANUAL_CLOSE_PINNED` is."""

MANUAL_CLOSE_FAST_LANE_ROLLBACK: dict[str, Any] = {"manual_close_fast_lane": False}
"""The row that stops the fast lane: a row to **keep**, not to clear, because the shipped default
(ON, paper only) is the decision and deleting a ``False`` row would re-seed it
(:func:`standing_rollback_rows`). The key is NEW, so a row at this value is always the operator
going back. Then restart."""

LONG_TERM_RANGES: dict[str, tuple[float, float]] = {
    "long_term_capital_dollars": (0.0, 5000.0),
    "long_term_max_cost_per_contract": (10.0, 5000.0),
    "long_term_min_dte": (1.0, 120.0),
    "long_term_target_dte": (14.0, 90.0),
    "long_term_max_dte": (14.0, 120.0),
    "long_term_take_profit_fraction": (0.05, 0.30),
    "long_term_stop_fraction": (0.10, 0.50),
    "long_term_max_hold_days": (14.0, 90.0),
    "long_term_event_flatten_lead_days": (1.0, 10.0),
    "long_term_profit_floor_arm": (0.03, 0.30),
    "long_term_profit_floor_level": (0.0, 0.10),
    "long_term_profit_floor_pause_min": (0.0, 60.0),
    "long_term_max_stops_per_day": (0.0, 10.0),
    "long_term_pause_after_stop_min": (0.0, 60.0),
    "long_term_first_entry_min": (1.0, 60.0),
    "long_term_stop_hard_fraction": (0.10, 0.50),
}
"""The closed range each long-term dial may take, from ANY source (LONG-TERM, 27 Oct 2026).

Declared once, here, and read by both doors exactly as :data:`MACD_RSI_RANGES` is:
``config_table.BOUNDS`` (a shared settings row) and :data:`ENV_RANGES` (a ``TBOT_*`` line); also
``paper_trading.compute.long_term._RANGES``, the reader's own lock, which a test holds equal to this.
``long_term_max_fires_per_day`` is deliberately NOT here: like ``macd_rsi_max_fires_per_day`` and
``opening_drive_max_fires_per_day`` it has no :data:`ENV_RANGES` entry (a ``_CEILINGS`` count,
where a sign typo refuses rather than loosens) and its settings-row bound lives in
``config_table.BOUNDS`` directly.
"""

LONG_TERM_PINNED: dict[str, Any] = {"long_term_enabled": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says (LONG-TERM).

The strategy is the paper account's own decision (the operator's, 27 Oct 2026) and has shown no
edge in this repository's own evidence (Part A of ``docs/audit/research/long-term-strategy.md``:
every real variant lost money on 21 sessions), so a prod profile -- or any real-money venue's
credentials, which force it -- runs it OFF at every door (a ``TBOT_*`` line, a settings row and
the boot's own path). A separate dict from :data:`PROD_PINNED` on purpose, as
:data:`CHART_GATE_PINNED` is: that one is held to an exact equality by
``test_the_prod_pins_and_floors_come_from_the_documented_rollback``. :func:`enforce_profile`
applies it after the environment AND after the settings table, judged with ``is not`` so a ``0``
or a string does not slip by.
"""

LONG_TERM_ROLLBACK: dict[str, Any] = {
    "long_term_enabled": False,
    "long_term_capital_dollars": 0.0,
    "long_term_max_cost_per_contract": 10.0,
    "long_term_max_fires_per_day": 1,
}
"""The rows that put the bot back as it was (LONG-TERM): the entry off, its capital row at 0, its
per-contract cap at the floor (moot once disabled) and its daily cap at the floor.

**Of the four rows, only ``long_term_enabled`` false is an off switch** (then a restart); it is
the one of them that stops a new entry. (``long_term_mode`` not ``act``, the tier switch, also
stops new entries, and is not one of the four rows.) The capital row is NOT a stop: R21
(:func:`tbot.risk.rules.r21_long_term_capital_envelope`) reads a zero or a missing
``long_term_capital_dollars`` as no envelope, so that row set to 0 on its own REMOVES the
$2,000 cap instead of ending the strategy (PAPER-6, gap hunt of 20 Nov 2026). The per-contract
cap at 10 refuses almost every contract by cost and the daily cap at 1 allows one entry a day;
neither is the off switch either, and the four rows go together.

Rows to **keep**, not to clear, for the reason :data:`MACD_RSI_ROLLBACK`'s are: the built-in
defaults (ON, $2,000, $1,000, 10) ARE the paper decision, so deleting a row re-seeds it and
silently undoes the rollback. All four keys are NEW, so no old default can have seeded a stale
copy and a row at this value is always the operator going back. :func:`standing_rollback_rows`
names them so :mod:`tbot.storage.config_sync` leaves them.
"""

LONG_TERM_SAME_DAY_PINNED: dict[str, Any] = {"long_term_same_day_only": True}
"""Keys a PROD profile runs at exactly this value, whatever any source says
(LONG-TERM-SAME-DAY, 18 Nov 2026).

Unlike :data:`LONG_TERM_PINNED`, which holds a switch OFF, this one holds the rule ON: the
same-day sale only adds a sale and removes overnight gap risk, so ``True`` is the safer value for
any real money. It is moot today (``long_term_enabled`` is already pinned OFF on prod); it is
defence in depth, so that enabling the strategy on a real-money venue later cannot carry a lot
overnight through a settings row or a ``TBOT_*`` line. A separate dict from :data:`PROD_PINNED` for
the reason :data:`LONG_TERM_PINNED` is. :func:`enforce_profile` applies it after the environment
AND after the settings table, judged with ``is not`` so a ``0``, a string or ``None`` is replaced
by the real boolean.
"""

LONG_TERM_SAME_DAY_ROLLBACK: dict[str, Any] = {"long_term_same_day_only": False}
"""The one row that puts ``long_term`` back to carrying a lot overnight (LONG-TERM-SAME-DAY).

A row to **keep**, not to clear: the built-in default (``True``) IS the paper decision, so
deleting the ``False`` row re-seeds ``True`` and silently undoes the rollback. The key is NEW, so
no old default can have seeded a stale ``False`` and a row at this value is always the operator
going back. :func:`standing_rollback_rows` names it so :mod:`tbot.storage.config_sync` leaves it.
Only a paper profile can hold it (see :data:`LONG_TERM_SAME_DAY_PINNED`). Then a restart.
"""

LONG_TERM_ONE_SIDE_PINNED: dict[str, Any] = {"long_term_one_side_only": True}
"""Keys a PROD profile runs at exactly this value, whatever any source says (LONG-TERM-ONE-SIDE, wave 3).

Like :data:`LONG_TERM_SAME_DAY_PINNED`, this holds the rule ON: R22 (``tbot.risk.rules.r22_long_term_one_side``)
only refuses an entry, never adds one, so ``True`` is the safe value for any real money, and R22 is NOT a paper-only
rule. It is moot today (``long_term_enabled`` is already pinned OFF on prod); it is defence in depth, so that enabling
the strategy on a real-money venue later cannot buy both sides through a settings row or a ``TBOT_*`` line. A separate
dict from :data:`PROD_PINNED` for the reason :data:`LONG_TERM_PINNED` is. :func:`enforce_profile` applies it after the
environment AND after the settings table, judged with ``is not`` so a ``0``, a string or ``None`` is replaced by the
real boolean.
"""

LONG_TERM_ONE_SIDE_ROLLBACK: dict[str, Any] = {"long_term_one_side_only": False}
"""The one row that lets ``long_term`` hold both sides again (LONG-TERM-ONE-SIDE).

A row to **keep**, not to clear: the built-in default (``True``) IS the paper decision, so deleting the ``False`` row
re-seeds ``True`` and silently undoes the rollback. The key is NEW, so no old default can have seeded a stale ``False``.
:func:`standing_rollback_rows` names it so :mod:`tbot.storage.config_sync` leaves it. Only a paper profile can hold it
(see :data:`LONG_TERM_ONE_SIDE_PINNED`). Then a restart: the configuration is read once at boot.
"""

LONG_TERM_GATE_FIRST_PINNED: dict[str, Any] = {"long_term_gate_first_shadow_enabled": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says (LONG-TERM-GATE-FIRST-SHADOW, wave 3).

The record evaluates every risk rule on up to 40 more contracts a cycle and writes a local table. It is the paper
account's measurement, and ``long_term`` is off on prod anyway, so a prod profile (or any real-money venue's
credentials) holds it OFF at every door. Judged with ``is not`` so a ``1``, a string or ``None`` is replaced by the
real boolean. A separate dict from :data:`PROD_PINNED`.
"""

LONG_TERM_GATE_FIRST_ROLLBACK: dict[str, Any] = {"long_term_gate_first_shadow_enabled": False}
"""The one row that stops the gate-first record (LONG-TERM-GATE-FIRST-SHADOW). Rows already written stay.

A row to **keep**, not to clear: the built-in default (``True``) is the paper decision, so deleting the ``False`` row
re-seeds ``True``. The key is NEW. :func:`standing_rollback_rows` names it. Then a restart.
"""

LONG_TERM_ENTRY_RECORD_ROLLBACK: dict[str, Any] = {"long_term_entry_record_enabled": False}
"""The one row that stops the entry record of a ``long_term`` buy (LONG-TERM-ENTRY-RECORD, 24 Nov 2026). Orders already
written keep their record, and every reader reads named keys only.

A row to **keep**, not to clear: the built-in default (``True``) is the decision, so deleting the ``False`` row
re-seeds ``True`` and silently undoes the rollback. The key is NEW, so no old default can have seeded a stale ``False``.
:func:`standing_rollback_rows` names it so :mod:`tbot.storage.config_sync` leaves it. There is no pin: the record only
describes, and ``long_term`` is off on a prod profile (``LONG_TERM_PINNED``). Then a restart: the configuration is read
once at boot.
"""

LONG_TERM_PROFIT_FLOOR_PINNED: dict[str, Any] = {"long_term_profit_floor_enabled": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says (LONG-TERM-PROFIT-FLOOR, 24 Nov 2026).

The profit floor sells a ``long_term`` lot that was up and fell back to its floor level (a share of its price paid: 0.0, the price
paid itself, as built in; the settings row of 25 Nov 2026 holds 0.05). It is the paper account's own
decision and rests on no measured edge (the replay is hindsight on 19 lots, one window), and ``long_term`` is off on prod
anyway, so a prod profile (or any real-money venue's credentials) holds it OFF at every door: the environment, the
settings table and ``enforce_profile`` called again after it. Judged with ``is not`` so a ``1``, a string or ``None`` is
replaced by the real boolean. A separate dict from :data:`PROD_PINNED` (held to an exact equality by its own test).
"""

LONG_TERM_PROFIT_FLOOR_ROLLBACK: dict[str, Any] = {"long_term_profit_floor_enabled": False}
"""The one row that stops the profit floor (LONG-TERM-PROFIT-FLOOR). Then a restart: the configuration is read once at boot.

A row to **keep**, not to clear: the built-in default (``True``) is the paper decision, so deleting the ``False`` row would
re-seed ``True`` under the rollback. The key is NEW, so no old default can have seeded a stale ``False``.
:func:`standing_rollback_rows` names it. The code stays inert (the rung reads the switch). Only a paper profile can hold it.
"""

LONG_TERM_PROFIT_FLOOR_PAUSE_PINNED: dict[str, Any] = {"long_term_profit_floor_pause_min": 0.0}
"""The pause a PROD profile runs at (fix round, 24 Nov 2026): 0, whatever any source says. Moot today (``long_term`` and the floor are
off on prod), and the pattern of every ``long_term`` switch: a real-money venue's credentials must not inherit a paper dial. Judged by
exact value and type (a ``1``, a string, a bool or ``None`` is replaced by the real number), at the environment, the settings table and
``enforce_profile`` called again after it."""

LONG_TERM_PROFIT_FLOOR_PAUSE_ROLLBACK: dict[str, Any] = {"long_term_profit_floor_pause_min": 0.0}
"""The one row that switches the floor's pause off and nothing else (the floor, and its sold-contract re-buy hold, stay). Then a restart.

A row to **keep**, not to clear: the built-in default (15) is the decision, so deleting the 0 row would re-seed it under the rollback
(:func:`standing_rollback_rows`). The key is NEW, so no old default can have seeded a stale 0. Only a paper profile can hold it."""

LONG_TERM_SESSION_END_STALE_PINNED: dict[str, Any] = {"long_term_session_end_stale_ok": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says (LONG-TERM-SESSION-END-STALE, 24 Nov 2026).

The close sale off an old print prices an order from a bid that is NOT fresh. That is the paper account's own decision, taken so that
a lot is not carried overnight against the operator's same-day rule; on real money the conservative reading is OFF. Moot today
(``long_term`` is off on prod: ``LONG_TERM_PINNED``), held anyway at every door: the environment, the settings table and
``enforce_profile`` called again after it. Judged with ``is not`` so a ``1``, a string or ``None`` is replaced by the real boolean. A
separate dict from :data:`PROD_PINNED` (held to an exact equality by its own test).
"""

LONG_TERM_SESSION_END_STALE_ROLLBACK: dict[str, Any] = {"long_term_session_end_stale_ok": False}
"""The one row that stops the close sale off an old print (LONG-TERM-SESSION-END-STALE). Then a restart: the configuration is read
once at boot.

A row to **keep**, not to clear: the built-in default (``True``) is the paper decision, so deleting the ``False`` row would re-seed
``True`` under the rollback. The key is NEW, so no old default can have seeded a stale ``False``. A lot due for the same-day sale
with no fresh printed bid is then held and asked again every cycle, as before.
"""

LONG_TERM_R17_SPAN_LIFT_PINNED: dict[str, Any] = {"long_term_r17_span_lift": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says (R17-SPAN-LIFT, plan item L1, 7 Dec 2026).

The lift removes a refusal (R17's spanning half) for the paper account's own rule. On real money the conservative reading is the full rule: OFF. Moot today
(``long_term`` is off on prod: ``LONG_TERM_PINNED``, and ``R17_PINNED`` holds the earnings mode at ``full``, which the reader and R17 itself also check), held
anyway at every door: the environment, the settings table and ``enforce_profile`` called again after it. Judged with ``is not`` so a ``1``, a string or ``None``
is replaced by the real boolean. A separate dict from :data:`PROD_PINNED` (held to an exact equality by its own test).
"""

LONG_TERM_R17_SPAN_LIFT_ROLLBACK: dict[str, Any] = {"long_term_r17_span_lift": False}
"""The one row that puts R17's spanning half back for ``long_term`` (R17-SPAN-LIFT). Then a restart: the configuration is read once at boot.

A row to **keep**, not to clear: the built-in default (``True``) is the paper decision, so deleting the ``False`` row would re-seed ``True`` under the rollback
(:func:`standing_rollback_rows`). The key is NEW, so no old default can have seeded a stale ``False``. Only the spanning half comes back: the wider row
``earnings_blackout_mode`` ``full`` also puts back the whole report window for every strategy.
"""

LONG_TERM_FIRST_ENTRY_ROLLBACK: dict[str, Any] = {"long_term_first_entry_min": 1.0}
"""The one row that puts the first buy back at 09:31 (LONG-TERM-FIRST-ENTRY, 27 Nov 2026): at 1.0 R23 refuses nothing, because the direction window
opens at the same minute (`DIRECTION_FIRST_ENTRY_MIN`). Then a restart: the configuration is read once at boot.

A row to **keep**, not to clear: the built-in default (20.0) is the decision, so deleting the 1.0 row would re-seed 20.0 under the rollback
(:func:`standing_rollback_rows`; an exact real number, never a bool: `True == 1.0`). The key is NEW, so no old default can have seeded a stale
1.0. There is NO pin for this key (R23 only refuses, and ``long_term`` is off on a prod profile by ``LONG_TERM_PINNED``): not locked to paper in code.
"""

LONG_TERM_STOP_SECOND_READING_PINNED: dict[str, Any] = {"long_term_stop_second_reading": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says (LONG-TERM-STOP-2READINGS, 27 Nov 2026).

Selling a falling lot one reading later is the paper account's own decision (his dialog answer of 27 Nov 2026, 14:27:50 ET) and rests on no measured
edge (the replay's gain sits on 2 or 3 lots): on real money the conservative reading is the plain stop, the first fresh reading. Moot today
(``long_term`` is off on prod: ``LONG_TERM_PINNED``), held anyway at every door: the environment, the settings table and ``enforce_profile`` called
again after it. Judged with ``is not`` so a ``1``, a string or ``None`` is replaced by the real boolean. A separate dict from :data:`PROD_PINNED`.
"""

LONG_TERM_STOP_SECOND_READING_ROLLBACK: dict[str, Any] = {"long_term_stop_second_reading": False}
"""The one row that puts the plain stop back (LONG-TERM-STOP-2READINGS): sold at the first fresh printed bid at or under the line. Then a restart.

A row to **keep**, not to clear: the built-in default (``True``) is the paper decision, so deleting the ``False`` row would re-seed ``True`` under
the rollback (:func:`standing_rollback_rows`). The key is NEW, so no old default can have seeded a stale ``False``. Only a paper profile can hold it.
"""

LONG_TERM_ENTRY_READ_MODES: tuple[str, ...] = ("off", "shadow", "read", "read_resend")
"""The values ``long_term_entry_read_mode`` may hold, from ANY source (LONG-TERM-ENTRY-READ, wave 3, plan row 16).

Declared once and read by every door: ``config_table.FORMATS`` (a settings row), the environment door
(``TBOT_LONG_TERM_ENTRY_READ_MODE``), the prod pin, the engine and the Switches page (``web.api._mode_legal``).
``off`` first, always (the page's own test uses the first value as its "wrong spelling" probe). A word that is
none of the four is NEVER read as the nearest one: it reads ``off``, the reading that changes nothing.
"""

LONG_TERM_ENTRY_GATES: tuple[str, ...] = ("multi_tf", "legacy_1m")
"""The values ``long_term_entry_gate`` may hold, from ANY source (LONG-TERM-F2-GATE, G-W, 6 Dec 2026). Declared once and read by every door
(``config_table.FORMATS``, the environment door ``TBOT_LONG_TERM_ENTRY_GATE``, the Switches page). ``multi_tf`` (the default) first.
Equal to ``tbot.paper_trading.compute.long_term_entry_gate.ENTRY_GATE_VALUES`` (a test holds the two equal: the gate module imports no
configuration module). A word that is neither is NEVER read as ``legacy_1m``: it reads ``multi_tf``, the reading that only refuses.
There is NO rollback dict for this key: ``legacy_1m`` is the rule the operator stopped."""

LONG_TERM_ENTRY_READ_PINNED: dict[str, Any] = {"long_term_entry_read_mode": "off"}
"""Keys a PROD profile runs at exactly this value, whatever any source says (LONG-TERM-ENTRY-READ, wave 3).

Pricing an entry off a fresh read, and sending it once more after a cancel, is the paper account's own
decision and rests on no measured edge. A prod profile (or any real-money venue's credentials) runs it OFF at
every door (a ``TBOT_*`` line, a settings row and the boot's own path), judged by exact string equality so a
``True``, a number or ``Read_Resend`` does not slip by. A separate dict from :data:`PROD_PINNED`, as
:data:`HELD_READ_PINNED` is. :func:`enforce_profile` applies it after the environment AND after the settings
table.
"""

LONG_TERM_ENTRY_READ_ROLLBACK: dict[str, Any] = {"long_term_entry_read_mode": "off"}
"""The one row that puts the entry back exactly as it was (LONG-TERM-ENTRY-READ): ``off``, then a restart.

A row to **keep**, not to clear: the built-in default is ``read_resend``, so deleting the ``off`` row re-seeds
it and silently undoes the rollback. The key is NEW, so no old default can have seeded a stale ``off``. ``read``
(the re-send off alone) and ``shadow`` (record only) are step-downs, not the way back, and are kept the same way
by :func:`standing_rollback_rows`.
"""

PAPER_LOSS_HALTS_PINNED: dict[str, Any] = {"paper_loss_halts_enabled": True}
"""Keys a PROD profile runs at exactly this value, whatever any source says
(PAPER-LOSS-HALTS-OFF, 18 Nov 2026).

The kill switch, the cumulative drawdown halt and the consecutive-losing-days halt are the three
controls that stop trading altogether after a loss. The operator took them off on the PAPER
account only; a prod profile, or any real-money venue's credentials, keeps them ON at every door
(a ``TBOT_*`` line, a settings row and the boot's own path), judged with ``is not`` so a ``0``, a
string or ``None`` is replaced by the real boolean. A separate dict from :data:`PROD_PINNED` for
the reason :data:`LONG_TERM_PINNED` is. The engine, the API and the boot line read the switch
through :func:`paper_loss_halts_off`, which is a second lock behind this one.
"""

PAPER_FRICTION_BUDGET_PINNED: dict[str, Any] = {"paper_friction_budget_enabled": True}
"""The same pin for R7, the day's bid-ask budget, kept apart so R7 can come back on its own
(PAPER-LOSS-HALTS-OFF, 18 Nov 2026). Judged with ``is not``; read through :func:`paper_r7_off`."""

PAPER_LOSS_HALTS_ROLLBACK: dict[str, Any] = {"paper_loss_halts_enabled": True}
"""The one row that brings the three halts back on paper: the switch true, then a restart.

A row to **keep**, not to clear: the key is NEW, so no old default can have seeded a stale
``True``, and a row at this value is always the operator going back; a bare ``config_sync
--apply`` would delete it and re-seed the paper default (False) under the rollback.
:func:`standing_rollback_rows` names it so :mod:`tbot.storage.config_sync` leaves it. The halt
settings themselves are untouched, so the switch restores them as they were."""

PAPER_FRICTION_BUDGET_ROLLBACK: dict[str, Any] = {"paper_friction_budget_enabled": True}
"""The one row that brings R7 back for ``long_term`` on paper: the switch true, then a restart.
Kept through a bare ``config_sync --apply`` for the reason :data:`PAPER_LOSS_HALTS_ROLLBACK`'s is."""


def paper_loss_halts_off(config: Mapping[str, Any]) -> bool:
    """Whether the three loss-triggered halts are OFF for this configuration.

    Fail-closed, and the one reader the engine, ``api.py`` and the boot line share: off only when
    ``paper_loss_halts_enabled`` **is** ``False`` (a ``0``, an empty string, ``None`` or a missing
    key is not) AND the profile **is** ``paper`` (a missing, misspelt or ``prod`` profile reads as
    not paper). Anything else reads as ON, which is the state every real-money venue keeps. A
    second lock behind :data:`PAPER_LOSS_HALTS_PINNED`, as ``Engine._held_read_mode`` is behind
    ``HELD_READ_PINNED``."""
    return (config.get("paper_loss_halts_enabled") is False
            and config.get("profile") == PAPER)


def paper_r7_off(config: Mapping[str, Any]) -> bool:
    """Whether R7 (the day's friction budget) is OFF for real-tier ``long_term`` buys: the same
    fail-closed reading as :func:`paper_loss_halts_off`, for ``paper_friction_budget_enabled``."""
    return (config.get("paper_friction_budget_enabled") is False
            and config.get("profile") == PAPER)


PROPOSER_TIER_MODES: tuple[str, ...] = ("act", "shadow")
"""What ``opening_drive_mode``, ``macd_rsi_mode``, ``signal_desk_mode`` and ``long_term_mode``
may hold, from ANY source (TIER-PROMOTION, 5 Nov 2026). ``act`` lets the strategy's candidates
reach the engine's real-order submission; ``shadow`` lets it keep firing and keep being graded,
never ordered. A reader that finds anything else runs ``shadow``."""

EARNINGS_BLACKOUT_MODES: tuple[str, ...] = ("full", "same_day")
"""What ``earnings_blackout_mode`` may hold, from ANY source (R17-SAME-DAY, 19 Oct 2026). Declared
once: the settings table's format check, the environment's meaningless-value check and the one
reader (``tbot.data.events.earnings_blackout_mode``) all read it. ``full`` is R17 as it was;
``same_day`` is the paper decision. The values are exact lower-case words: ``Full`` and
``same-day`` are not modes, and a reader that finds anything else runs ``full``."""

R17_PINNED: dict[str, Any] = {"earnings_blackout_mode": "full"}
"""Keys a PROD profile runs at exactly this value, whatever any source says (R17-SAME-DAY).

Opening R17's earnings blackout to same-day trades is the paper account's own decision (the
operator's, 19 Oct 2026) and rests on no measurement, so a prod profile -- or any real-money
venue's credentials, which force it -- runs the full blackout at every door (a ``TBOT_*`` line, a
settings row and the boot's own path). A separate dict from :data:`PROD_PINNED` on purpose, as
:data:`MACD_RSI_PINNED` is: that one is held to an exact equality by
``test_the_prod_pins_and_floors_come_from_the_documented_rollback``. :func:`enforce_profile`
applies it after the environment AND after the settings table, and a value that is not the exact
string ``full`` (of any type) is replaced.
"""

R17_ROLLBACK: dict[str, Any] = {"earnings_blackout_mode": "full"}
"""The one row that puts R17 back as it was (R17-SAME-DAY): ``earnings_blackout_mode`` ``full``.

A row to **keep**, not to clear, for the reason :data:`MACD_RSI_ROLLBACK`'s are: the built-in
default (``same_day``) IS the paper decision, so deleting the ``full`` row re-seeds it and
silently undoes the rollback. The key is NEW, so no old default can have seeded a stale ``full``
and a row at this value is always the operator going back. :func:`standing_rollback_rows` names it
so :mod:`tbot.storage.config_sync` leaves it. Then restart.
"""

EXIT_FILL_RANGES: dict[str, tuple[int, int]] = {
    "exit_first_concession_ticks": (0, 10),
    "exit_retry_max_in_cycle": (0, 2),
}
"""The closed range each of the exit-fill dials may take, from ANY source (EXIT-FILL).

Declared once and read by both doors exactly as :data:`QUICK_PROFIT_RANGES` is:
``config_table.BOUNDS`` (a shared settings row) and :data:`ENV_RANGES` (a ``TBOT_*`` variable).
Zero is INSIDE both ranges and is the rollback: the limit at the printed bid, no retry. Ten
ticks is the ceiling: $0.10, which is 15% of a $0.67 contract -- where
``tbot.risk.exits.EXIT_CONCESSION_FLOOR_FRACTION`` starts to bind -- and a must-fill rung doubles
it, so beyond ten the dial is only the floor. Two retries is the ceiling because each one spends
up to 8 s of a 30 s cycle deadline, and a third would be a second cycle."""

EXIT_FILL_PINNED: dict[str, int] = {
    "exit_first_concession_ticks": 0,
    "exit_retry_max_in_cycle": 0,
}
"""Keys a PROD profile runs at exactly this value, whatever any source says (EXIT-FILL).

The concession and the in-cycle retry are the paper account's own decision on 13 Oct 2026 and
change what the venue is asked on every exit: on a real-money venue a limit under the bid is a
looser floor under the proceeds and a second order in a cycle is a second chance to be wrong
about the first. Prod keeps the one offer at the printed bid it was run and measured with.
A separate dict from :data:`PROD_PINNED` on purpose: that one is held to an exact equality by
``test_the_prod_pins_and_floors_come_from_the_documented_rollback``.
:func:`enforce_profile` applies it after the environment AND after the settings table.
"""

EXIT_FILL_ROLLBACK: dict[str, int] = {
    "exit_first_concession_ticks": 0,
    "exit_retry_max_in_cycle": 0,
}
"""The rows that put the exit back as it was: the limit at the printed bid and one offer a cycle.

Rows to **keep**, not to clear, for the reason :data:`QUICK_PROFIT_ROLLBACK`'s are: the built-in
defaults (3 and 1) ARE the paper decision, so deleting a 0 row re-seeds them and silently undoes
the rollback. Both keys are NEW, so no old default can have seeded a stale 0 and a row at this
value is always the operator going back. :func:`standing_rollback_rows` names them so
:mod:`tbot.storage.config_sync` leaves them.
"""

DRIVE_TRIGGER_RANGES: dict[str, tuple[float, float]] = {
    "opening_drive_move_threshold": (0.0005, 0.05),
    "drive_refire_min_gap_min": (1.0, 375.0),
    "signal_desk_refire_min_gap_min": (1.0, 375.0),
}
"""The closed range the drive's trigger and the two re-entry gaps may take, from ANY source.

Declared once and read by both doors, as :data:`CHART_GATE_RANGES` is: ``config_table.BOUNDS`` (a
shared settings row) and :data:`ENV_RANGES` (a ``TBOT_*`` line). The environment had none for
these three, so ``TBOT_DRIVE_REFIRE_MIN_GAP_MIN=0`` loaded as written and deleted the time half
of the re-fire guard (``OpeningDriveLog.blocked`` tests ``min_gap_min > 0``), the 15 Sep 2026
defect (``test_the_refire_gap_was_set_to_zero_and_deleted_the_double_size_guard``).

The trigger's 0.05% to 5%: 0.0005 is about $0.18 on a $360 underlying, below the tick-level noise
it exists to reject, and 0.0015 and 0.0030 (the way back) are both inside. The gaps' floor is one
minute, one fresh one-minute bar, and **zero is outside on purpose**: it is not "no gap", it is no
guard. 375 is the widest window the bounds once permitted, and 1.0 and 30.0 are inside.
"""

DRIVE_PROD_FLOORS: dict[str, float] = {
    "opening_drive_move_threshold": DRIVE_TRIGGER_PROD,
    "drive_refire_min_gap_min": DRIVE_REFIRE_GAP_PROD,
    "signal_desk_refire_min_gap_min": DRIVE_REFIRE_GAP_PROD,
}
"""The least a PROD profile may run the trigger and the re-entry gaps at (DRIVE-TRIGGER).

A floor, because for all three HIGHER is the safer direction: a later trigger fires less, a longer
gap re-enters less. A separate dict from :data:`PROD_FLOORS` for the reason :data:`CHART_GATE_PINNED`
is separate from :data:`PROD_PINNED`: that one is held to an exact equality by
``test_the_prod_pins_and_floors_come_from_the_documented_rollback`` and its warning names the cost
gate. :func:`enforce_profile` applies this after the environment AND after the settings table, with
``max``, and a non-finite number reads as the floor.
"""

DRIVE_TRIGGER_ROLLBACK: dict[str, float] = {
    "opening_drive_move_threshold": DRIVE_TRIGGER_PROD,
    "drive_refire_min_gap_min": DRIVE_REFIRE_GAP_PROD,
}
"""The two rows that put the drive's trigger and re-entry gap back as they were (DRIVE-TRIGGER).

One row per key, to **set**: the built-in defaults (0.0015 and 1.0) ARE the paper decision, so
deleting a row re-seeds them. :func:`standing_rollback_rows` keeps both through a bare
``config_sync --apply``, as it does the other documented rollbacks.

**These two are not like the others, and the difference is stated, not hidden.** The entry decay
horizon's and the chart gate's rollback keys are NEW, so no old default can have seeded a stale
copy and a row at the rollback value is always the operator going back. These two keys are OLD:
every settings table seeded before this change holds ``opening_drive_move_threshold`` 0.003 and
``drive_refire_min_gap_min`` 30.0, which outrank the new defaults, and a value cannot say whether
such a row was seeded or chosen. (``PREVIOUS_CAPS`` is the same situation and was resolved the
other way: not kept, named for clearing.) So a row at one of these values is KEPT by a bare
``--apply`` (a bulk clear must never undo a rollback) and is NEVER described as "kept on purpose,
nothing to clear": the boot names it every start with the command that clears it by name, and
:func:`tbot.storage.config_sync.describe` says the same. Naming it on the command line clears it.
"""

OLD_KEY_ROLLBACKS: dict[str, Any] = {
    **DRIVE_TRIGGER_ROLLBACK,
    **{k: v for k, v in FRIDAY_ROLLBACK.items() if k not in FRIDAY_NEW_KEYS},
}
"""Every rollback row whose KEY is old, so a row at the rollback value is also what an earlier
seeding wrote and a value cannot say which (the DRIVE-TRIGGER ambiguity): the drive's two and
FRIDAY-MODE's six old keys. :mod:`tbot.storage.config_sync` keeps them through a bare ``--apply``
and never calls them "kept on purpose, nothing to clear"; the boot names them with the command that
clears them by name."""

OLD_KEY_SINCE: dict[str, str] = {
    **dict.fromkeys(DRIVE_TRIGGER_ROLLBACK, "13 Oct 2026"),
    **dict.fromkeys((k for k in FRIDAY_ROLLBACK if k not in FRIDAY_NEW_KEYS), "19 Oct 2026"),
}
"""The date each key in :data:`OLD_KEY_ROLLBACKS` last changed, for the sentence that says the row
holds "the value from before" it."""

PROD_FLOORS: dict[str, float] = {
    "target_friction_multiple": QUICK_PROFIT_ROLLBACK["target_friction_multiple"],
}
"""The least a PROD profile may run a limit at: a **floor**, so a stricter value is kept.

The mirror of :data:`PROD_CEILINGS` for a key where HIGHER is safer. The cost gate's multiple
is the only one: a prod account refuses a trade whose friction exceeds a tenth of its target,
and the operator's paper override (multiple 4) is for paper money only. ``enforce_profile``
applies it with ``max`` after the environment AND after the settings table, so neither a
``TBOT_`` line nor a shared row can lower it.
"""

SHADOW_AUTO_PROMOTION_PINNED: dict[str, Any] = {"shadow_auto_promotion_enabled": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says
(SHADOW-AUTO-PROMOTE, 9 Nov 2026).

Shadow auto-promotion is the paper account's own decision (the operator's, 9 Nov 2026) and is
the ONE mechanism in this codebase that may write a live settings row with no human approval
step -- at a 5-trade floor far noisier than this file's usual bars. A prod profile, or any
real-money venue's credentials, runs it OFF at every door (a ``TBOT_*`` line, a settings row
and the boot's own path), and OFF means :func:`tbot.shadow_learning.learning.shadow_auto_promotion.
maybe_run_nightly` returns ``None`` without touching the database at all. A separate dict
from :data:`PROD_PINNED` on purpose, as :data:`MACD_RSI_PINNED` is: that one is held to an
exact equality by ``test_the_prod_pins_and_floors_come_from_the_documented_rollback``.
:func:`enforce_profile` applies it after the environment AND after the settings table, judged
with ``is not`` so a ``0`` or a string does not slip by.
"""

OPENING_DRIVE_EARN_BACK_PINNED: dict[str, Any] = {"opening_drive_earn_back_override": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says
(DRIVE-EARN-BACK, 11 Nov 2026).

This is the one flip that can let `opening_drive` build a real order again below its own
earned confidence -- a real behaviour change to live order flow, the paper account's own
decision. A prod profile, or any real-money venue's credentials, runs it OFF at every door,
the same pattern :data:`SHADOW_AUTO_PROMOTION_PINNED` already uses. A separate dict from
:data:`PROD_PINNED` for the same reason that one is: held to an exact equality by
``test_the_prod_pins_and_floors_come_from_the_documented_rollback``. :func:`enforce_profile`
applies it after the environment AND after the settings table, judged with ``is not`` so a
``0`` or a string does not slip by.
"""

LEARNING_ARCHIVE_ROLLBACK: dict[str, Any] = {"learning_archive_enabled": False}
"""The one row that turns the learning archive off (LEARNING-ARCHIVE, 22 Nov 2026): the switch false.

A row to **keep**, not to clear, for the reason :data:`SHADOW_AUTO_PROMOTION_ROLLBACK`'s is: the built-in default (``True``) IS the
decision, so deleting the ``False`` row re-seeds ``True`` and silently undoes the rollback. The key is NEW, so no old default can
have seeded a stale ``False``. :func:`standing_rollback_rows` names it so :mod:`tbot.storage.config_sync` leaves it. The switch
stops FUTURE captures and restores only: the archive folder, its versions and their flags stay as they are (clear the flags
with ``python -m tbot.ops.state_archive unlock --apply`` before deleting them). There is no pin: the archive has no profile
logic and runs on every profile.
"""

RULE_LOOP_PINNED: dict[str, Any] = {"rule_loop_enabled": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says
(LEARNING-LOOP T3.4, 17 Nov 2026).

The nightly learning loop replays custom rules on recorded paper data. It is the paper
account's own research tool: a prod profile, or any real-money venue's credentials, runs it OFF
at every door, the same pattern :data:`SHADOW_AUTO_PROMOTION_PINNED` already uses. A separate
dict from :data:`PROD_PINNED` for the same reason that one is. :func:`enforce_profile` applies it
after the environment AND after the settings table, judged with ``is not`` so a ``0`` or a string
does not slip by.
"""

RULE_LOOP_ROLLBACK: dict[str, Any] = {"rule_loop_enabled": False}
"""The one row that turns the nightly loop back off (LEARNING-LOOP T3.4): the switch false.

A row to **keep**, not to clear, for the reason :data:`SHADOW_AUTO_PROMOTION_ROLLBACK`'s is: the
built-in default (``True``) IS the paper decision, so deleting the ``False`` row re-seeds
``True`` and silently undoes the rollback. The key is NEW, so no old default can have seeded a
stale ``False``. :func:`standing_rollback_rows` names it so :mod:`tbot.storage.config_sync`
leaves it. The switch stops FUTURE nightly runs only: the loop's database and report stay on
disk as they are.
"""

RULE_PROMOTION_GATE_PINNED: dict[str, Any] = {"rule_promotion_gate_enabled": True}
"""Keys a PROD profile runs at exactly this value, whatever any source says
(LEARNING-LOOP T3.6, 17 Nov 2026).

RETIRED on 25 Nov 2026 (D12): the Apply gate and the dashboard's Apply and Reject buttons were
removed with the model layer, so nothing reads this switch. The pin stays, inert, so a prod host
holds the same value the eight registered rules froze. What follows is the record of what it was.

The Apply gate was a restriction: it makes ``long_term``'s Apply refuse without an approved loop
promotion. It is ON for every profile. Paper may lift it (off only removes a restriction); a prod
profile, or any real-money venue's credentials, is held ON at every door. Unlike the paper-only
pins above it, this one holds a switch ON and not OFF, because the safe state here is the
restricted one. Prod refuses Apply anyway (``tbot.web.api._resolve_long_term_proposal`` re-checks
the profile), so the pin is defence in depth, not the only door. :func:`enforce_profile` applies
it after the environment AND after the settings table, judged with ``is not`` so a ``1``, a string
or ``None`` is replaced by the real boolean.
"""

RULE_PROMOTION_GATE_ROLLBACK: dict[str, Any] = {"rule_promotion_gate_enabled": False}
"""The one row that lifted the Apply gate (LEARNING-LOOP T3.6): the switch false, which put
Apply back to what it was before 17 Nov 2026 (a human click alone). RETIRED on 25 Nov 2026
(D12): the gate and the Apply button are gone and nothing reads the switch; the row, if one
exists, changes nothing, and a bare ``config_sync --apply`` still leaves it.

A row to **keep**, not to clear: the built-in default (``True``) is the restricted state, so
deleting the ``False`` row re-seeds ``True`` and silently undoes the rollback. The key is NEW,
so no old default can have seeded a stale ``False``. :func:`standing_rollback_rows` names it so
:mod:`tbot.storage.config_sync` leaves it. Only a paper profile can hold it (see
:data:`RULE_PROMOTION_GATE_PINNED`).
"""

RULE_LOOP_SWITCHES: tuple[str, ...] = ("rule_loop_enabled", "rule_promotion_gate_enabled")
"""Both learning-loop switches, in the order the boot line shows them
(``tbot.learning.rule_loop_boot.report_rule_loop_switches``). One list, kept here so the boot
line and the tests name the keys without spelling them a second time."""

SIGNAL_DESK_SHADOW_BAR_PINNED: dict[str, Any] = {"signal_desk_shadow_bar_enabled": False}
"""Keys a PROD profile runs at exactly this value, whatever any source says (DESK-SHADOW-BAR,
18 Nov 2026).

The desk's what-if rows are the paper account's own research record. A prod profile, or any
real-money venue's credentials, runs the switch OFF at every door, the same pattern
:data:`RULE_LOOP_PINNED` uses. A separate dict from :data:`PROD_PINNED` for the same reason that
one is. :func:`enforce_profile` applies it after the environment AND after the settings table,
judged with ``is not`` so a ``1`` or a string does not slip by. ``tbot.learning.shadow.
desk_shadow_bar`` and ``record_desk_shadow`` read a second lock of their own: anything that is not
provably the paper profile reads as off.
"""

SIGNAL_DESK_SHADOW_BAR_ROLLBACK: dict[str, Any] = {"signal_desk_shadow_bar_enabled": False}
"""The one row that turns the desk what-if rows off (DESK-SHADOW-BAR): the switch false.

A row to **keep**, not to clear, for the reason :data:`RULE_LOOP_ROLLBACK`'s is: the built-in
default (``True``) IS the paper decision, so deleting the ``False`` row re-seeds ``True`` and
silently undoes the rollback. The key is NEW, so no old default can have seeded a stale
``False``. :func:`standing_rollback_rows` names it so :mod:`tbot.storage.config_sync` leaves it.
Rows already written stay on disk and are graded.
"""

SHADOW_ARMS_ROLLBACK: dict[str, Any] = {"shadow_arms_enabled": False}
"""The one row that turns the opening drive's arms (N0, L1, L2) off (LEARN-RICH-SHADOW 2, and
ARMS-WHILE-REFUSED, 24 Nov 2026): the switch false, which stops them both while the drive
acts and while the confidence gate refuses it.

A row to **keep**, not to clear, for the reason :data:`SIGNAL_DESK_SHADOW_BAR_ROLLBACK`'s is: the
built-in default (``True``) IS the paper decision, so deleting the ``False`` row re-seeds ``True``
and silently undoes the rollback. :func:`standing_rollback_rows` names it so
:mod:`tbot.storage.config_sync` leaves it. Rows already written stay on disk and are graded.
"""

SHADOW_AUTO_PROMOTION_ROLLBACK: dict[str, Any] = {"shadow_auto_promotion_enabled": False}
"""The one row that puts shadow auto-promotion back off (SHADOW-AUTO-PROMOTE): the switch
false.

A row to **keep**, not to clear, for the reason :data:`MACD_RSI_ROLLBACK`'s are: the built-in
default (``True``) IS the paper decision, so deleting the ``False`` row re-seeds ``True`` and
silently undoes the rollback. The key is NEW, so no old default can have seeded a stale
``False`` and a row at this value is always the operator going back.
:func:`standing_rollback_rows` names it so :mod:`tbot.storage.config_sync` leaves it. Turning
the switch off stops FUTURE automatic writes only -- it is not itself an undo of a settings
row this mechanism already wrote; a value it already applied stands until a human changes it
again, the same "the switch is the off switch, not a time machine" property every other
override in this file already has.
"""

PROD_PINNED: dict[str, Any] = {
    "quick_profit_enabled": QUICK_PROFIT_ROLLBACK["quick_profit_enabled"],
    "max_hold_hours": QUICK_PROFIT_ROLLBACK["max_hold_hours"],
    # STACK-1 / DYN-LITE: an unproven early exit is paper-only, like the tier. It is OFF
    # everywhere by default; this keeps a shared settings row or a TBOT_ line from putting it on
    # real money, which is the QUICK-PROFIT-2 F7 mistake in a new place. The stop dial has no
    # pin: a tighter stop only sells sooner, and its range ends at the ladder's own 0.50.
    "loser_cut_enabled": False,
    # PROFIT-TURN (13 Oct 2026): the give-back rung and the 25% stop are the paper account's own
    # decision (his words are quoted whole in the block above and in docs/profit-turn.md
    # section 1). Prod runs the ladder it was measured on: no give-back, the ladder's own 0.50 stop,
    # whatever a row or a line says. The stop is pinned rather than clamped to a ceiling (as
    # `max_position_fraction` is) because the instruction for prod is TODAY'S behaviour, and a
    # tighter prod stop would be a change to real-money exits nobody asked for.
    "giveback_enabled": PROFIT_TURN_ROLLBACK["giveback_enabled"],
    "stop_fraction": PROFIT_TURN_ROLLBACK["stop_fraction"],
    # The chart-reading exit is the same decision (his 13:20 message, quoted whole at the
    # `exit_trend_mode` default above), paper only: prod's rung stays "off", as it always was.
    "exit_trend_mode": TREND_ROLLBACK["exit_trend_mode"],
    # DECAY-HORIZON (13 Oct 2026): the shorter entry decay horizon is the paper account's own
    # decision (a one-hour horizon doubles the ceiling from 65% to 130% of premium a day, which
    # admits the contracts the drive was measured to lose on). Prod keeps the two hours the
    # filters were derived for, whatever a row or a line says.
    "entry_decay_horizon_hours": ENTRY_DECAY_PROD_HOURS,
    # FRIDAY-MODE (19 Oct 2026): a take-profit that scales with the price paid is the paper
    # account's own decision ("Prod unchanged"). Prod keeps the flat tier (and the tier is off
    # there anyway): zero, whatever a row or a line says. The size and window dials are CEILINGS
    # (`PROD_CEILINGS`), because for those a lower number is the safe direction.
    "quick_profit_fraction": PRE_FRIDAY["quick_profit_fraction"],
    # SENSITIVITY-1102-NEWS (2 Nov 2026): running on the chart alone, with the news path
    # skipped, is the paper account's own experiment ("we can ignore news for now"). Unlike
    # every pin above, this one holds `True` rather than a conservative `False`/old value --
    # the pre-override behaviour (every path tried, news first) IS the `True` state, so pinning
    # prod to `True` is pinning it to what it already ran, not to a new restriction. A settings
    # row or a `TBOT_NEWS_CLUSTER_ENABLED=false` line reaching a prod profile, or any real-money
    # venue's credentials, is refused the same way the give-back rung and the loser cut are.
    "news_cluster_enabled": True,
}
"""Keys a PROD profile runs at exactly the pre-override value, whatever any source says.

The quick-profit tier is switched OFF and the hold stays at two hours: a boolean has no
"stricter", and the hold's horizon is what the entry filters and the evidence were measured
on. CLAUDE.md section 4 says the override is paper-only; until this existed nothing tied it to
the profile (``load_config(env={"TBOT_PROFILE": "prod"})`` returned multiple 4, tier on, hold 1),
so a real-money venue's credentials landing in ``.env`` ran the paper override
(``test_a_prod_host_ran_the_papers_cost_gate_override``).

``loser_cut_enabled`` joined on 13 Oct 2026 (STACK-1): the early cut of a lot that never got
into profit is an unproven exit built to collect evidence, off by default everywhere, and held
off on prod whatever a row or a line says (``test_a_prod_host_ran_the_loser_cut``).

``entry_decay_horizon_hours`` joined on 13 Oct 2026 (DECAY-HORIZON): paper runs the ladder's
one-hour horizon through the entry decay filters (a 130% a day ceiling), prod keeps the two
hours (65% a day) whatever a row or a line says, through ``load_config``, the settings-row
path and the environment alike (``test_a_prod_host_ran_the_papers_decay_horizon``).

``giveback_enabled`` and ``stop_fraction`` joined on 13 Oct 2026 (PROFIT-TURN): paper runs the
give-back rung and a 25% stop (the loser cut stays off, as it was), prod keeps the ladder it was
measured on -- no give-back and the ladder's own 0.50 stop, and the cut off above -- whatever a
row or a line says, at every door (``test_a_prod_host_ran_the_papers_ladder_through_the_environment``,
``..._through_a_settings_row`` and ``test_a_prod_host_booted_with_the_papers_ladder``).

``news_cluster_enabled`` joined on 2 Nov 2026 (SENSITIVITY-1102-NEWS): running on the chart
alone, with the news path skipped, is the paper account's own experiment ("we can ignore news
for now"). Prod keeps every path tried, news first -- the pre-override behaviour, which is why
this is the one pin held to ``True`` rather than a conservative ``False`` or an old literal --
whatever a row or a line says (``test_a_prod_host_kept_the_news_path_on``).
"""

_PROD_BRAKES = frozenset({"drawdown_halt_fraction",
                          "kill_switch_daily_loss_fraction"})
"""The prod ceilings where a *negative* number means no limit rather than a tight one.

``drawdown.float_state`` puts the halt level at minus infinity unless
``fraction > 0``, and ``Engine._kill_switch`` fires only on
``lost >= fraction > 0``. A sign typo -- ``-0.3`` for ``0.3`` -- switches either
off exactly as a NaN does, and the plain clamp (``asked > ceiling``) does not
catch it: a negative is arithmetically less than the ceiling, so it read as
tighter. This set says the opposite is true for these two keys, and the clamp
treats a negative as looser than any ceiling.

Zero is deliberately **not** included. It is the host's documented way to
switch either brake off, on paper and on prod alike (survivor 36,
2026-09-22): an operator who sets it explicitly said so, and it is not the
silent typo this clamp exists to catch. Only what is *less* than zero is
caught here; :func:`_refuse_meaningless` is what keeps an explicit zero
elsewhere in the file from being confused with one that arrived by typo.
"""

_PROD_ZERO_IS_NO_LIMIT = frozenset({"max_cost_per_contract", "daily_trading_budget"})
"""The prod ceilings where ZERO means no limit rather than a tight one (FRIDAY-MODE, 19 Oct 2026).

R16 reads ``if max_contract`` and ``if budget``, so ``0`` on either is *no* limit (see
:data:`_POSITIVE_ONLY`'s docstring), and an environment line may hold it (a settings row cannot: its
bound floors at 10). The plain clamp (``asked > ceiling``) keeps a zero, because zero is arithmetically
less than the ceiling -- so a prod host with ``TBOT_MAX_COST_PER_CONTRACT=0`` would have run with NO
per-contract limit under a ceiling that exists to hold it at $250. Zero is loose here, as a negative
is on the two brakes (:data:`_PROD_BRAKES`). A negative stays tight: it refuses every trade.
"""

_BOOL_TRUE = frozenset({"true", "1", "yes", "on"})
_BOOL_FALSE = frozenset({"false", "0", "no", "off"})


ENV_RANGES: dict[str, tuple[float, float]] = {
    "drawdown_halt_fraction": (0.0, 1.0),
    **QUICK_PROFIT_RANGES,
    **FRIDAY_RANGES,
    **DYN_LITE_RANGES,
    **GIVEBACK_RANGES,
    **ENTRY_DECAY_RANGES,
    **RICH_BAND_RANGES,
    **HELD_WATCH_RANGES,
    # A limit that `0` or `1e9` would silently switch off is not a limit: the
    # sleep guard's own range, the same one the settings table enforces.
    "host_sleep_gap_s": (5.0, 300.0),
    # The host-cadence guard's two thresholds (`ops/cadence.py`): the same ranges
    # the settings table enforces, for the same reason -- a limit a typo can
    # switch off is not a limit.
    "cadence_late_factor": (1.5, 10.0),
    "cadence_act_factor": (1.5, 10.0),
    "cadence_asleep_s": (120.0, 3_600.0),
}
"""The values an environment override may take at all, closed at both ends.

Not :data:`tbot.storage.config_table.BOUNDS`, which is what a *shared settings
row* may ask for and deliberately excludes zero. This host's own ``.env`` is
trusted to switch the drawdown halt off with ``0`` -- documented, and tested --
so zero is inside. What is outside is a typo that reaches the same off state
with no word said: ``float_state`` put the halt level at ``-inf`` for any
fraction that was not above zero, so ``-0.5`` disabled it, and ``8`` meant for
``0.8`` put the level at -$3,500 where no book can reach it. One is "the whole
float, then stop", which is a real limit and is kept.

The three QUICK-PROFIT numbers (:data:`QUICK_PROFIT_RANGES`) are here too, and they are the
very same ranges a settings row is held to (``config_table.BOUNDS`` reads them from there):
an environment line was the other way in and had none.
"""


ENV_RANGES.update(CHART_GATE_RANGES)
"""CHART-GATE's four numbers bound a ``TBOT_*`` line exactly as they bound a settings row."""

ENV_RANGES.update(EXIT_FILL_RANGES)
"""EXIT-FILL's two counts bound a ``TBOT_*`` line exactly as they bound a settings row."""

ENV_RANGES.update(DRIVE_TRIGGER_RANGES)
"""DRIVE-TRIGGER's three bound a ``TBOT_*`` line exactly as they bound a settings row."""

ENV_RANGES.update(MACD_RSI_RANGES)
"""MACD-RSI's eight numbers bound a ``TBOT_*`` line exactly as they bound a settings row."""

ENV_RANGES.update(MACD_RSI_WATCH_RANGES)
ENV_RANGES.update(LONG_TERM_RANGES)
"""LONG-TERM's nine dials bound a ``TBOT_*`` line exactly as they bound a settings row."""
"""The MACD/RSI watcher's numbers bound a ``TBOT_*`` line exactly as they bound a settings row."""

ENV_RANGES.update(SIGNAL_DESK_RANGES)
"""signal_desk's two tunable signals bound a ``TBOT_*`` line exactly as they bound a settings row."""


def _in_range(env_name: str, key: str, value: Any) -> Any:
    """``value``, or the shipped default -- said at ERROR -- if it is outside
    :data:`ENV_RANGES`.

    Falls back rather than raising, and the difference is the boot path. This
    runs inside ``build`` on every start, and ``-0.5`` loaded without complaint
    until today: a raise here would turn a host that booted yesterday into a
    launchd restart loop, with open positions and no exit rule running, over a
    limit whose safe value is known. The default is that value, and prod's
    clamp in :func:`enforce_profile` still applies after it.
    """
    bounds = ENV_RANGES.get(key)
    if bounds is None or not isinstance(value, (int, float)):
        return value
    low, high = bounds
    if low <= value <= high:                 # False for NaN, which is the point
        return value
    fallback = DEFAULTS[key]
    log.error("%s=%r is outside %s to %s, the range this setting may take, where "
              "it would silently disable or gut the control it sets; REFUSED, and "
              "the default %s is used instead. Fix the value in the environment",
              env_name, value, low, high, fallback)
    return fallback


NAN_REFUSED_DOWNSTREAM: frozenset[str] = frozenset({"commission_per_contract"})
"""Float keys whose NaN is passed through for the consumer to refuse.

Every other float key falls back to its default on NaN (see :func:`_coerce`),
and for those the default is a real, conservative value. Not here: the
commission's default is ``0.0``, so a fallback would read an operator's
unreadable commission as "this account trades for free" -- an optimistic
assumption, made silently as far as every simulated fill is concerned, and
worth $1.30 a round trip on a $0.65 account. ``broker.fees._cost`` refuses a
non-finite cost with ``ValueError`` where a fee is priced, which is the
decision survivor 31 made and this keeps. Test-guarded: any float key whose
default is zero must be listed here.
"""

ZERO_MEANS_TSLA_DIAL: frozenset[str] = frozenset(
    f"macd_rsi_{sym}_{dial}" for sym in ("spy", "qqq") for dial in _MACD_RSI_WATCH_DIALS)
"""Float keys whose default 0.0 is a sentinel, not a cost (MACD-RSI pages, 19 Oct 2026).

The twelve SPY/QQQ per-symbol dials: 0.0 means "use TSLA's ``macd_rsi_<dial>``"
(:func:`tbot.shadow_learning.compute.macd_rsi_watch.profile_for` skips a zero or non-finite value).
So the NaN fallback to the default here gives TSLA's dial, never a value assumed
free, and these keys are not in :data:`NAN_REFUSED_DOWNSTREAM`. The zero-cost guard
accepts a zero default only from that set or this one, and a test proves this
meaning for every key here.
"""


def _coerce(env_name: str, raw: str, reference: Any, key: str = "") -> Any:
    """Coerce ``raw`` to the type of ``reference``, raising loudly on failure.

    One exception, and it is not a parse failure: ``float("nan")`` succeeds.
    A NaN limit is a limit nothing ever exceeds -- every comparison against it
    is False, so ``equity <= nan`` never halts and ``nan > ceiling`` slipped
    under prod's clamp -- and no setting here has a use for one. It falls back
    to the default at ERROR rather than raising, for the boot-path reason given
    in :func:`_in_range`: ``nan`` loaded until today. A ``key`` in
    :data:`NAN_REFUSED_DOWNSTREAM` keeps its NaN, said at ERROR, because there
    the default would be an assumed cost of zero.
    """
    if isinstance(reference, bool):
        low = raw.strip().lower()
        if low in _BOOL_TRUE:
            return True
        if low in _BOOL_FALSE:
            return False
        raise ConfigError(
            f"{env_name}={raw!r} is not a boolean. "
            f"Use one of {sorted(_BOOL_TRUE | _BOOL_FALSE)}."
        )
    if isinstance(reference, int):
        try:
            return int(raw)
        except ValueError as exc:
            raise ConfigError(f"{env_name}={raw!r} is not an integer.") from exc
    if isinstance(reference, float):
        try:
            value = float(raw)
        except ValueError as exc:
            raise ConfigError(f"{env_name}={raw!r} is not a number.") from exc
        if math.isnan(value) and key in NAN_REFUSED_DOWNSTREAM:
            log.error("%s=%r is not a number; it is NOT replaced by the default "
                      "%s, which would assume the cost is zero. Every fee "
                      "priced from it is refused until the value in the "
                      "environment is fixed", env_name, raw, reference)
            return value
        if math.isnan(value):
            log.error("%s=%r is not a number the bot can compare against; "
                      "using the default %s instead. Fix the value in the "
                      "environment", env_name, raw, reference)
            return reference
        return value
    return raw


_ACCOUNT_TYPES = frozenset({"margin", "cash"})
_CLOCK = re.compile(r"^\s*([01]?\d|2[0-3]):([0-5]\d)\s*$")
_POSITIVE_ONLY = frozenset({"cycle_seconds", "max_hold_hours", "quick_profit_dollars"})
"""Keys where zero has no reading at all. ``cycle_seconds=0`` is a spin loop.

``max_hold_hours=0`` is a TIME rung that fires on every position's first cycle, and
``quick_profit_dollars=0`` is a profit tier that sells at any gain, including one smaller
than the round trip cost; neither is a setting anyone meant, so both take the default.

Deliberately short. Zero has a reading for most keys --
``drawdown_halt_fraction`` and ``kill_switch_daily_loss_fraction`` 0 switch a
brake off on paper, ``max_concurrent_positions`` 0 refuses every entry -- and
refusing it would put the shipped default, sometimes a LOOSER number, in place
of what the operator wrote. (Not every zero is tight: R16 asks ``if budget``,
``if max_trades`` and ``if max_contract``, so 0 on ``daily_trading_budget``,
``max_trades_per_day`` or ``max_cost_per_contract`` is *no* limit. That was so
before this check existed and is not this check's to change.)
"""

_CEILINGS = frozenset({
    "capital",
    "max_position_fraction",
    "max_cost_per_contract",
    "daily_trading_budget",
    "max_trades_per_day",
    "max_concurrent_positions",
    "max_total_exposure_fraction",
    "max_spread_fraction",
    "daily_friction_budget_fraction",
    "spread_width_max",
    "max_underlying_staleness_s",
    "max_chain_staleness_s",
    "opening_drive_budget_share",
    "opening_drive_max_fires_per_day",
    "macd_rsi_max_fires_per_day",
    "opening_drive_end_min",
    "opening_drive_max_bar_age_s",
    "max_dte",
    "single_leg_delta_max",
    "option_book_max_dte",
    "llm_spend_ceiling_usd",
    "llm_daily_call_cap",
    "databento_budget_usd",
})
"""Limits where a larger number is looser, and a negative one refuses everything.

A sign typo here is kept **as written**, at ERROR, never replaced by the shipped
default. The default is a PAPER number and usually far looser than whatever the
operator meant: ``TBOT_MAX_POSITION_FRACTION=-0.1`` meant to tighten the cap to
10%, and substituting 0.25 made a prod host trade real money at 25%, a $900
budget and twenty trades a day off one ERROR line. As written, each of these
refuses every trade it governs, which the operator sees at once. Each reader
was traced, not assumed: R2 ``net_debit > equity * frac``; R16 ``if
max_contract`` / ``if budget`` / ``if max_trades`` (a negative is truthy, and
every cost or count exceeds it); R15 ``open >= max_open`` and ``deployed +
debit > equity * max_total``; R3 ``spread_fraction > max_spread``; R5 against
``spread_width_max``; R7 ``basis * frac`` with ``basis = min(equity,
capital)``; R9 ``quote_age_s > max_c``; the opening drive's budget
``capital * max_position_fraction * budget_share``, its window end
``open + end_min``, its bar age, and its fire count ``max(1, limit)``.

Six more, added 2026-09-24 (audit W4, survivor B1: these were still taking the
looser default on a negative, the exact failure this dict exists to stop --
measured, ``TBOT_MAX_DTE=-7`` loaded as 45 and ``TBOT_DATABENTO_BUDGET_USD=-10``
as $100). Each reader traced the same way: ``compute.contracts.week_table`` and
the candidate scan at ``app.py`` read ``0 <= dte <= max_dte``, always False for
a negative ceiling; R4 reads ``single_leg_delta_max`` as the top of
``lo <= abs(delta) <= hi``, and every delta is ``>= 0``; ``storage.option_book``
reads ``option_book_max_dte`` the same way as ``max_dte``; the model layer's router
once refused a paid model at ``spend_today >= spend_ceiling_usd`` and its panel
allowed a call at ``calls_today < max_calls_per_day`` (that layer was removed on
25 Nov 2026, D12; the two keys stay in this list, inert);
``data.databento`` refuses a request at ``already + reserved > budget_usd``,
true for any request once the budget itself is negative.

Zero is NOT offered as the stand-in: R16's truthiness tests read 0 as no limit
at all, so "the tightest reading" of a negative budget is the negative itself.
Minus infinity is the one negative not kept -- ``equity * -inf`` is NaN at zero
equity and NaN passes every comparison -- and reads as -1, which refuses the
same things and stays finite.

Keys outside this set take the default on a negative, because there a negative
is the LOOSE reading: a negative floor (``min_premium``, ``min_open_interest``)
or threshold (``learning_act_threshold``) admits everything, a negative brake
is off, and a negative cadence or timeout is a spin loop or a ``ValueError``
inside ``sleep``/``settimeout``.
"""


def _refuse_meaningless(env_name: str, key: str, value: Any) -> Any:
    """Return ``value``, or what stands in for it when it parses and means nothing.

    ``config_table.BOUNDS`` is **not** applied here. It is the range a shared
    settings row may ask for, and the host is allowed more than a row: a $50
    float, a one-second cadence and a zero brake all have a reading, and
    clamping them to a row's floor would loosen some of them. Refused here is
    only what no reading can be given:

    * a non-finite number -- every comparison against NaN is False, which is how
      ``nan`` switched the drawdown halt off (``fraction > 0``);
    * a negative number -- no numeric key in :data:`DEFAULTS` has a meaning
      below zero. On a limit in :data:`_CEILINGS` it is logged and **kept**,
      because there it refuses everything and the default would loosen it;
      elsewhere the default stands, because there the negative is the loose
      reading;
    * zero for a key in :data:`_POSITIVE_ONLY`;
    * an account type that is neither ``margin`` nor ``cash``. R1 asks
      ``account_type == "cash"``, so ``csh`` was a margin account that proposed
      spreads a cash venue refuses. It is read as ``cash``: the reading that can
      only refuse a spread, never propose one the account cannot hold;
    * an ``expiry_no_open_after`` that is not ``HH:MM`` -- R11 ints both halves
      at trade time, so ``3pm`` loaded and failed inside the risk engine.

    A key in :data:`NAN_REFUSED_DOWNSTREAM` is exempt from the NaN rule above:
    ``_coerce`` has already left its NaN alone, deliberately and at ERROR,
    because that key's default is an assumed cost of zero and its consumer
    refuses a NaN itself where the cost is priced. Re-defaulting it here would
    reopen exactly the regression ``test_a_nan_commission_fell_back_to_free_trading``
    guards: an unreadable commission read as "this account trades for free".

    Never raises, and logs at ERROR, because the ``.env`` is what to repair.
    """
    default = DEFAULTS[key]
    replacement: Any = default
    if isinstance(default, bool):
        return value
    if isinstance(default, (int, float)):
        if (key in NAN_REFUSED_DOWNSTREAM and isinstance(value, float)
                and math.isnan(value)):
            return value
        if key in _CEILINGS and value < 0:
            # Kept, not defaulted: see _CEILINGS. Only -inf is swapped, for a
            # finite negative that refuses the same trades.
            replacement = value if math.isfinite(value) else type(default)(-1)
            why = ("is negative, which for this limit refuses every trade it "
                   "governs. Kept that way rather than replaced by the shipped "
                   f"default {default!r}, which may be looser than what was "
                   "meant")
        elif not math.isfinite(value):
            why = "is not a finite number"
        elif value < 0:
            why = "is negative, and no setting here has a meaning below zero"
        elif value == 0 and key in _POSITIVE_ONLY:
            why = "is zero, which for this key is a loop with no wait in it"
        else:
            return value
    elif key == "account_type":
        normal = str(value).strip().lower()
        if normal in _ACCOUNT_TYPES:
            return normal
        why = f"is not one of {sorted(_ACCOUNT_TYPES)}"
        replacement = "cash"
    elif key == "expiry_no_open_after":
        if _CLOCK.match(str(value)):
            return value
        why = "is not a 24-hour HH:MM clock time"
    elif key == "exit_trend_mode":
        normal = str(value).strip().lower()
        if normal in TREND_MODES:
            return normal
        why = f"is not one of {list(TREND_MODES)}"
        # The reading that can only SELL less: an unreadable mode is the rung switched off.
        replacement = "off"
    elif key == "earnings_blackout_mode":
        # R17-SAME-DAY: an unreadable mode is NEVER read as the nearest real one. It is refused at
        # ERROR and the FULL blackout stands -- the reading that can only refuse more, never
        # open a window the operator did not mean (`Same-Day` and `sameday` are not `same_day`).
        normal = str(value).strip().lower()
        if normal in EARNINGS_BLACKOUT_MODES:
            return normal
        why = f"is not one of {list(EARNINGS_BLACKOUT_MODES)}"
        replacement = R17_PINNED["earnings_blackout_mode"]
    elif key in ("opening_drive_mode", "macd_rsi_mode", "signal_desk_mode", "long_term_mode"):
        # TIER-PROMOTION: an unreadable mode is NEVER read as the nearest real one. It is refused
        # at ERROR and read as `shadow`, the reading that tracks and grades but cannot order --
        # not as `act`, which would place the order the line was meant to stop.
        normal = str(value).strip().lower()
        if normal in PROPOSER_TIER_MODES:
            return normal
        why = f"is not one of {list(PROPOSER_TIER_MODES)}"
        replacement = "shadow"
    elif key == "chart_gate_mode":
        # An unreadable mode is NEVER read as the nearest real one (CHART-GATE): it is refused at
        # ERROR and the shipped default stands. (A prod profile pins `veto` after this.)
        normal = str(value).strip().lower()
        if normal in CHART_GATE_MODES:
            return normal
        why = f"is not one of {list(CHART_GATE_MODES)}"
        replacement = DEFAULTS["chart_gate_mode"]
    elif key == "held_read_mode":
        # HELD-WATCH-ACT: an unreadable mode is NEVER read as the nearest real one. It is refused
        # at ERROR and the read is OFF -- the exit stage as it was, the reading that can only sell
        # less -- not `act` (the shipped default) and not `shadow`.
        normal = str(value).strip().lower()
        if normal in HELD_READ_MODES:
            return normal
        why = f"is not one of {list(HELD_READ_MODES)}"
        replacement = "off"
    elif key == "long_term_entry_read_mode":
        # LONG-TERM-ENTRY-READ: an unreadable mode is NEVER read as the nearest real one. It is refused
        # at ERROR and the entry is priced as it was before the feature (`off`), not `read_resend` (the
        # shipped default) and not `read`.
        normal = str(value).strip().lower()
        if normal in LONG_TERM_ENTRY_READ_MODES:
            return normal
        why = f"is not one of {list(LONG_TERM_ENTRY_READ_MODES)}"
        replacement = "off"
    elif key == "long_term_entry_gate":
        # LONG-TERM-F2-GATE (G-W, 6 Dec 2026): an unreadable value is NEVER read as the old rule `legacy_1m` (which the operator stopped):
        # it is refused at ERROR and the gate runs (`multi_tf`), the reading that only refuses a buy.
        normal = str(value).strip().lower()
        if normal in LONG_TERM_ENTRY_GATES:
            return normal
        why = f"is not one of {list(LONG_TERM_ENTRY_GATES)}"
        replacement = "multi_tf"
    elif key == "held_watch_mode":
        # Two spellings are real and `act` is not one of them (HELD-WATCH-A). An unreadable mode
        # is read as OFF -- the loop as it was -- never as `publish`: a value the operator typed
        # that this build cannot honour must not quietly become the nearest thing it can.
        normal = str(value).strip().lower()
        if normal in HELD_WATCH_MODES:
            return normal
        replacement = "off"
        why = (f"is not one of {list(HELD_WATCH_MODES)}"
               if normal != "act" else
               f"is `act`, and {HELD_WATCH_ACT_REFUSAL}: it is reserved for the engine acting on "
               f"a tick (part B), so it is refused and the watch is OFF, never read as `publish`")
    else:
        return value
    log.error("%s=%r %s; using %r. Repair the environment -- this value was "
              "not obeyed as written", env_name, value, why, replacement)
    return replacement


_DECIDED_18_NOV_1419 = (
    "set by hand on 18 Nov 2026 at 14:19 ET, the operator's words of 14:18 ET: \"try making the "
    "rules more lenient so that it trades ... It should trade all day, with whatever data\" "
    "(CLAUDE.md DESK-SHADOW-BAR and SHADOW-DAILY-TUNING); acknowledged only while the "
    "strategy's mode is shadow")

_DECIDED_21_NOV_1900 = (
    "moved from 45 to 44.3 by the operator's words of 21 Nov 2026 at 19:00:26 ET: \"Okay, I approve 1. For "
    "the second question, I didn't understand it. and 12. Okay, you can do it.\" (his line 12 of the "
    "night's list: `macd_rsi_rsi_low` 45 to 44.3; the 45 was the 18 Nov 14:19 ET row of "
    "`_DECIDED_18_NOV_1419`); the row is set with `config_sync --set macd_rsi_rsi_low 44.3` at the wave-2 "
    "go-live; acknowledged only while the strategy's mode is shadow")

ACKNOWLEDGED_SHADOW_ROWS: dict[str, tuple[Any, str]] = {
    "macd_rsi_rsi_low": (44.3, _DECIDED_21_NOV_1900),
    "macd_rsi_rsi_high": (55.0, _DECIDED_18_NOV_1419),
    "macd_rsi_adx_flat": (5.0, _DECIDED_18_NOV_1419),
    "macd_rsi_cooloff_min": (0.0, _DECIDED_18_NOV_1419),
    "macd_rsi_last_signal_min": (385.0, _DECIDED_18_NOV_1419),
    "macd_rsi_max_fires_per_day": (15, _DECIDED_18_NOV_1419),
    "signal_desk_mean_reversion_rsi_low": (45.0, _DECIDED_18_NOV_1419),
    "signal_desk_mean_reversion_rsi_high": (55.0, _DECIDED_18_NOV_1419),
    "shadow_confidence_refusal_max_rows_per_day": (
        400, "item 19 H2, 18 Nov 2026: the opening drive's what-if record runs all day; the way "
             "back is the same command with 100 (CLAUDE.md DESK-SHADOW-BAR)"),
    "news_cluster_enabled": (
        False, "2 Nov 2026, the operator: \"we can ignore news for now\" "
               "(SENSITIVITY-1102-NEWS); paper only, a prod profile pins it True"),
}
"""Settings rows that differ from the built-in default ON PURPOSE, each at exactly the value the
operator chose, with the reason (S-C11, gap hunt of 20 Nov 2026; GA-B2 of 19 Nov).

Before this list the boot-time overlay and the per-cycle refresh warned about every one of these
ten rows as stale ("Clear it with ...") on every cycle: about 305 WARNING lines a day each, 53% of
all WARNING lines, so a real warning was lost in them, and an agent or a person who followed the
advice would have cleared a deliberate row. A row is acknowledged only while it holds THIS value:
the same key at another value is a new decision nobody has acknowledged, and is warned about as
before. :func:`standing_rollback_rows` includes them, so :mod:`tbot.storage.config_sync` says each is
kept on purpose (INFO, nothing to clear) and a bare ``--apply`` leaves it.

Not a rollback and not a pin: it changes no value and no default, and it gates nothing. **Every
``--set`` of one of these keys needs this list edited in the same change** (the operator reverts the
row, or a shadow tuning step moves it): nothing enforces that, so an entry that no longer matches
is named once at INFO (:func:`acknowledgement_notes`, logged by ``config_sync.apply_overlay``) and
its row is warned about as stale again. Every key must be a real setting whose default differs
(``tests/test_ten_shadow_rows_were_named_every_boot.py``).

**Two conditions beyond the value.** (1) A dial of ``macd_rsi`` or ``signal_desk`` is acknowledged
only while that strategy's mode is ``shadow`` (``_ACKNOWLEDGED_WHILE_SHADOW``), in the row, the
environment and the built-in default alike: set to ``act`` the lenient dials drive real paper
orders, and the row must come back into view, so it is no longer called deliberate. (2) The
acknowledgement is **profile-blind**, like every other kept row (:func:`standing_rollback_rows`): on
a prod profile the same ten rows are said to be deliberate and a bare ``--apply`` leaves them, so a
prod-host command cannot delete the paper host's rows from the shared table. It changes no value:
``news_cluster_enabled`` is still forced to True by ``PROD_PINNED``; ``macd_rsi_enabled`` is pinned
off and the desk refuses prod, so the dials are inert there; ``macd_rsi_max_fires_per_day`` 15 is
above prod's default of 10 and not in ``PROD_CEILINGS``, inert only because the strategy is off."""

_ACKNOWLEDGED_WHILE_SHADOW: dict[str, str] = {
    "macd_rsi_rsi_low": "macd_rsi_mode",
    "macd_rsi_rsi_high": "macd_rsi_mode",
    "macd_rsi_adx_flat": "macd_rsi_mode",
    "macd_rsi_cooloff_min": "macd_rsi_mode",
    "macd_rsi_last_signal_min": "macd_rsi_mode",
    "macd_rsi_max_fires_per_day": "macd_rsi_mode",
    "signal_desk_mean_reversion_rsi_low": "signal_desk_mode",
    "signal_desk_mean_reversion_rsi_high": "signal_desk_mode",
}
"""Acknowledged key to the mode key whose value must be ``shadow`` for the acknowledgement to
stand (L5 of the G4 review, 20 Nov 2026). The two others (the what-if record cap and the news
switch) place no order whatever any mode is, and have no entry."""


def _strategy_is_shadow(mode_key: str, config: Mapping[str, Any] | None,
                        rows: Mapping[str, Any]) -> bool:
    """``True`` only when every source that speaks to ``mode_key`` says exactly ``shadow``: the
    configuration (built-in default and environment), and a settings row if there is one. Any
    other word, in any source, withdraws the acknowledgement (the environment and a row can each
    win, and this does not need to know which)."""
    seen = [(config or {}).get(mode_key, DEFAULTS.get(mode_key))]
    if mode_key in rows:
        seen.append(rows[mode_key])
    return all(type(v) is str and v == "shadow" for v in seen)


def acknowledged_shadow_rows(rows: Mapping[str, Any],
                             config: Mapping[str, Any] | None = None) -> dict[str, str]:
    """``{key: reason}`` of the rows in ``rows`` that hold exactly the acknowledged value
    (:data:`ACKNOWLEDGED_SHADOW_ROWS`) and, for a dial of a strategy, while that strategy is in
    ``shadow`` mode. Same type and equal: a ``1`` is not an acknowledged ``True`` and a ``45`` is
    not an acknowledged ``45.0``. ``config`` is the built-in configuration with the environment
    applied (what :func:`standing_rollback_rows` is given); ``None`` means the shipped defaults."""
    out: dict[str, str] = {}
    for key, (value, reason) in ACKNOWLEDGED_SHADOW_ROWS.items():
        if key not in rows or type(rows[key]) is not type(value) or rows[key] != value:
            continue
        mode_key = _ACKNOWLEDGED_WHILE_SHADOW.get(key)
        if mode_key is not None and not _strategy_is_shadow(mode_key, config, rows):
            continue
        out[key] = reason
    return out


def acknowledgement_notes(rows: Mapping[str, Any],
                          config: Mapping[str, Any] | None = None) -> dict[str, str]:
    """``{key: sentence}`` for every acknowledged key that has a row and is NOT acknowledged:
    the row no longer holds the acknowledged value, or its strategy is no longer in shadow mode.
    For one INFO line per boot, so a list that went stale is visible and the operator is not told
    to clear a tuned row without a word (L4 of the G4 review, 20 Nov 2026)."""
    standing = acknowledged_shadow_rows(rows, config)
    notes: dict[str, str] = {}
    for key, (value, _reason) in ACKNOWLEDGED_SHADOW_ROWS.items():
        if key not in rows or key in standing:
            continue
        mode_key = _ACKNOWLEDGED_WHILE_SHADOW.get(key)
        if type(rows[key]) is type(value) and rows[key] == value and mode_key is not None:
            notes[key] = (f"acknowledged row {key} = {value!r} is no longer acknowledged: "
                          f"{mode_key} is not `shadow`, so it is warned about as stale again "
                          f"(ACKNOWLEDGED_SHADOW_ROWS in tbot.config)")
        else:
            notes[key] = (f"acknowledged row {key} is now {rows[key]!r}, not the acknowledged "
                          f"{value!r}: update ACKNOWLEDGED_SHADOW_ROWS in tbot.config in the same "
                          f"change that set it, or clear the row")
    return notes


_DECIDED_26_NOV_2040 = (
    "set by the operator's answer of Thu 26 Nov 2026, 20:40:38 ET: \"10%\" (to the bot's question of 20:37:11 ET whether to move the stop "
    "to 10% now or keep 15% until the close of Fri 27 Nov 2026), and by his last explicit choice, the option Go to 10% at 23:56:17 ET, "
    "made after a dialog had shown him the replay figures (the same money as 15%, a smaller worst lot and worst day, more losing lots) "
    "and had said that it goes live before 09:30 ET on Fri 27 Nov only if every check passes, else 15% stays (a reading, not his "
    "sentence about the key: his answers name no key); his rule of 23:57:17 ET (watch from -10%, sell at -15%) is research only and is "
    "not built; the row has no end date, and the stop changes only by his yes, not before 30 new trades; CLAUDE.md LONG-TERM-STOP-10, "
    "the amendment of 26 Nov 2026 inside the LONG-TERM entry; written with config_sync --set right before the restart that loads this "
    "list; the way back is config_sync --set long_term_stop_fraction=0.15 (the trial of 24 Nov) or long_term_stop_fraction=0.2 (the "
    "shipped default), with this entry changed in the same change")

_DECIDED_25_NOV_1419 = (
    "set by the operator's yes of Wed 25 Nov 2026, 14:19:41 ET, on his words: \"Okay, can you add to the evening build? And can you "
    "start working on it? So just like before you start, you have to do research, make sure you're 100% sure.\" (read as his yes "
    "to this one row, a reading and not his sentence about the key: the bot's reply of 14:13:05 ET said that the +5% level changes "
    "paper trading and needs his yes; his message came after a second reply, 14:14:33 ET, about a dip right after a buy, and it "
    "also asks to add that dip research to the evening build; the bot said at 14:21:45 ET that it read his Okay as the yes for this "
    "row, and that one no from him drops it before the merge; CLAUDE.md LONG-TERM-PROFIT-FLOOR, the amendment of 25 Nov 2026); "
    "the profit floor then sells an armed lot at a fresh printed bid at or below its price paid plus 5%, where the built-in level 0.0 "
    "is the price paid itself (evidence: hindsight on 29 real lots of 19 to 25 Nov, +$120 on 3 lots, far below the 30-window "
    "floor: section 3 of the research brief of 25 Nov 2026); he can set it back to 0.0 at any time")

_DECIDED_6_DEC_2026 = (
    "set by the operator's choice of Sun 6 Dec 2026, 20:26:33 ET, in a dialog: \"Cap at $700 a contract (Recommended)\" (to the bot's "
    "question of 20:24:18 ET: the Webull paper account shows $776.06 of buying power, R15 refuses a buy over 95% of it, about $737, and "
    "the picker's picks of about $950 were refused about 300 times a day on 1 to 3 Dec 2026; the option text, the bot's words, said that "
    "the picker then picks only a contract the account can pay for, a shorter expiry or one a little further from the money; a reading, "
    "not his sentence about the key: his choice names no key); the row is written by the coordinator with config_sync --set at the "
    "go-live of the F2 entry gate, before the restart that loads this list (CLAUDE.md LONG-TERM-F2-GATE); the cap follows the buying "
    "power: if he adds paper money in the Webull app, or after the review on Fri 11 Dec 2026 (the first week of the gate), the way back "
    "is config_sync --set long_term_max_cost_per_contract=1000 (the built-in cap), then clear the row by name, with this entry removed in "
    "the same change; his rule is unchanged by the cap, which only limits which contract the picker may take")

OPERATOR_SET_ROWS: dict[str, tuple[Any, str]] = {
    "long_term_stop_fraction": (0.10, _DECIDED_26_NOV_2040),
    "long_term_profit_floor_level": (0.05, _DECIDED_25_NOV_1419),
    # G-W (6 Dec 2026): the per-contract cap at $700. The key is ALSO a row of LONG_TERM_ROLLBACK (10.0, the floor): the two lists judge the
    # row by its exact value, so 700.0 is only this list's and 10.0 only the rollback's (`tests/test_operator_set_rows.py`, one named exception).
    "long_term_max_cost_per_contract": (700.0, _DECIDED_6_DEC_2026),
}
"""Settings rows the operator set by hand ON PURPOSE, each at exactly the value he set, with the dated reason
(OPERATOR-SET-ROWS, 24 Nov 2026; the research brief of that night, box G2 of the night plan).

The first entry is the stop of 10% (his answer of 26 Nov 2026, 20:40:38 ET: LONG-TERM-STOP-10; it replaced the 15% trial of 24 Nov 2026,
LONG-TERM-STOP-15); the second (E2, 25 Nov 2026) is the profit floor's sell level 0.05 (the
built-in level is 0.0, the price paid). Before this list a bare ``config_sync --apply`` deleted the row
(``deleted ['long_term_stop_fraction']``, exit 0), and the settings read wrote "Clear it with: ... --apply
long_term_stop_fraction" at WARNING 267 times on 24 Nov 2026, so a reader who followed the log undid the trial. It is
the same class of defect as SHADOW-AUTO-PROMOTE-STALE (10 Nov 2026) and S-C11 (20 Nov 2026).

A row is listed only while it holds THIS value, of this type: the same key at another value is a new decision nobody
has listed, and is warned about as before. :func:`standing_rollback_rows` includes the listed rows, so
:mod:`tbot.storage.config_sync` says each is kept on purpose (INFO, once per boot, nothing to clear, the way back is
``--set``) and a bare ``--apply`` leaves it. Naming the key on the command line still clears it: that is the operator
going back on purpose.

Not a rollback, not a pin and not a default: it changes no value, adds no ``DEFAULTS`` key and gates nothing, so no
frozen rule hash moves (the freeze reads ``DEFAULTS``, the settings rows and the profile pins, never this list).
**Every ``--set`` of one of these keys needs this list edited in the same change**, and so does every new trial row he
sets: nothing enforces that, so an entry that no longer matches is named once at INFO (:func:`operator_set_notes`,
logged by ``config_sync.apply_overlay``) and its row is warned about as stale again. Every key must be a real setting
whose default differs (``tests/test_operator_set_rows.py``), and each entry's words are checked against the transcript at the
time its own reason gives. The list expires with the trial, not by date: when he decides, either the value moves into
``DEFAULTS`` and the entry goes, or the row is set back and the entry goes.

**Profile-blind, like the ten shadow rows** (:data:`ACKNOWLEDGED_SHADOW_ROWS`): on a prod profile the same row is said
to be deliberate and a bare ``--apply`` leaves it, so a prod-host command cannot delete the paper host's row from the
shared table. It changes no value: a key that a prod pin, floor or ceiling names must say so in its reason (a build-time
guard, ``tests/test_operator_set_rows.py``); ``long_term_stop_fraction`` is in no pin and ``long_term`` is pinned off on
prod (:data:`LONG_TERM_PINNED`)."""


def operator_set_rows(rows: Mapping[str, Any]) -> dict[str, str]:
    """``{key: reason}`` of the rows in ``rows`` that hold exactly the listed value (:data:`OPERATOR_SET_ROWS`).
    Same type and equal: a ``15`` is not a listed ``0.15``, nor is ``"0.15"``, ``True`` or ``0.1500001``. No profile
    and no mode condition."""
    out: dict[str, str] = {}
    for key, (value, reason) in OPERATOR_SET_ROWS.items():
        if key in rows and type(rows[key]) is type(value) and rows[key] == value:
            out[key] = reason
    return out


def operator_set_notes(rows: Mapping[str, Any]) -> dict[str, str]:
    """``{key: sentence}`` for every listed key that has a row at ANOTHER value, for one INFO line per boot: the list
    went stale (he moved the row and nobody edited the list), so the row is warned about as stale again and the
    operator is not left to guess why."""
    standing = operator_set_rows(rows)
    return {key: (f"operator-set row {key} is now {rows[key]!r}, not the listed {value!r}: update OPERATOR_SET_ROWS in "
                  f"tbot.config in the same change that set it, or clear the row")
            for key, (value, _reason) in OPERATOR_SET_ROWS.items()
            if key in rows and key not in standing}


def standing_rollback_rows(config: Mapping[str, Any],
                           rows: Mapping[str, Any]) -> frozenset[str]:
    """The settings rows that ARE the documented rollback, and are kept on purpose.

    ``config`` is the built-in configuration with the environment applied (what the rows
    compete with); ``rows`` the settings table. The rollback of the 5 Oct 2026 paper override
    is three rows (:data:`QUICK_PROFIT_ROLLBACK`) and it is in force while the quick-profit
    switch is OFF -- by its own row, or by the environment. In that state every row that
    equals its rollback value is deliberate, and :mod:`tbot.storage.config_sync` must neither
    describe it as drift to be cleared nor delete it on a bare ``--apply``: deleting a
    rollback row re-seeds the override's defaults and silently undoes the rollback
    (``test_the_rollback_rows_were_deleted_by_the_remedy_the_sync_tool_prints``).

    With the switch ON the same rows are a different thing -- a stale multiple of 10 under a
    $12 tier refuses most entries (:data:`tbot.risk.cost_gate.BOOT_ERROR_CEILING_DOLLARS`) --
    so nothing is deliberate and the ordinary remedy applies.

    The entry decay horizon's own row (:data:`ENTRY_DECAY_ROLLBACK`, 2.0) is deliberate in
    either state of the switch: it is a different, newer key with no stale seeded copy.

    The PROFIT-TURN rollback (:data:`PROFIT_TURN_ROLLBACK`: ``giveback_enabled`` false,
    ``stop_fraction`` 0.5, ``loser_cut_enabled`` false) follows the same rule as the 5 Oct
    override's three: its rows are the documented rollback only while its master switch
    (``giveback_enabled``) is OFF, by its own row or by the environment. With the give-back ON, a
    row of ``stop_fraction`` 0.5 or ``loser_cut_enabled`` false is far more likely the STACK-1
    first boot's seeded copy of the OLD default, which outranks the new one and must be named for
    clearing -- so nothing is deliberate and the ordinary remedy applies.
    """
    # HELD-WATCH-A: the watch's way back is one row too (`held_watch_mode` off), deliberate in
    # either state of the tier for the same reason -- a NEW key, no stale seeded copy -- and a bare
    # `--apply` would delete it and re-seed `publish` under the operator's rollback.
    watch = frozenset(k for k, v in HELD_WATCH_ROLLBACK.items() if k in rows and rows[k] == v)
    # The entry decay horizon's way back is one row, and it is deliberate whatever the tier's
    # state is: the key is NEW (no old default can have seeded a stale 2.0), so a row at the
    # prod value is the operator going back, and a bare `--apply` would re-seed 1.0 under it
    # (``test_the_horizon_rollback_row_was_deleted_by_the_remedy_the_sync_tool_prints``).
    kept = frozenset(k for k, v in {**ENTRY_DECAY_ROLLBACK, **TREND_ROLLBACK,
                                    **RICH_BAND_ROLLBACK}.items()
                     if k in rows and rows[k] == v)
    # The chart gate's way back is one row too (CHART-GATE), deliberate in either state of the
    # quick-profit switch for the same reason: a new key, no stale seeded copy to confuse it with.
    kept |= frozenset(k for k, v in CHART_GATE_ROLLBACK.items()
                      if k in rows and rows[k] is v)
    # ...and so is a mode row at any legal mode: `veto` is the one row back to the refusing gate.
    if rows.get("chart_gate_mode") in CHART_GATE_MODES:
        kept |= frozenset({"chart_gate_mode"})
    # MACD-RSI (18 Oct 2026): the way back is one row (`macd_rsi_enabled` false; the exit switch's
    # is the same), deliberate in either state of every switch above for the chart gate's reason:
    # both keys are NEW, no old default can have seeded a stale False, and a bare `--apply` would
    # delete the row and re-seed ON under the operator's rollback. A bool only, judged with `is`.
    kept |= frozenset(k for k, v in MACD_RSI_ROLLBACK.items()
                      if k in rows and rows[k] is v)
    # The MACD/RSI pages' watcher (19 Oct 2026): the same reasoning, one row, a NEW key.
    kept |= frozenset(k for k, v in MACD_RSI_WATCH_ROLLBACK.items()
                      if k in rows and rows[k] is v)
    # Manual close (OPERATOR-MANUAL-CLOSE, 9 Nov 2026): the same reasoning, one row, a NEW key.
    kept |= frozenset(k for k, v in MANUAL_CLOSE_ROLLBACK.items()
                      if k in rows and rows[k] is v)
    # The Sell button acts at once (N16, 20 Nov 2026): the same reasoning, one row, a NEW key.
    kept |= frozenset(k for k, v in MANUAL_CLOSE_FAST_LANE_ROLLBACK.items()
                      if k in rows and rows[k] is v)
    # LONG-TERM (27 Oct 2026): the way back is four rows (`long_term_enabled` false; its
    # capital, per-contract cap and daily cap at their floors), deliberate in either state of
    # every switch above for the chart gate's reason: all four keys are NEW, no old default can
    # have seeded a stale copy, and a bare `--apply` would delete them and re-seed the
    # operator's decision.
    kept |= frozenset(k for k, v in LONG_TERM_ROLLBACK.items()
                      if k in rows and rows[k] == v)
    # LONG-TERM-SAME-DAY (18 Nov 2026): the way back is one row (`long_term_same_day_only` false),
    # a NEW key with no stale seeded copy; a bare `--apply` would delete it and re-seed True under
    # the operator's rollback. A bool only, judged with `is`, so a `0` is not the operator going
    # back.
    kept |= frozenset(k for k, v in LONG_TERM_SAME_DAY_ROLLBACK.items()
                      if k in rows and rows[k] is v)
    # LONG-TERM-ONE-SIDE and LONG-TERM-GATE-FIRST-SHADOW (wave 3): the way back is one row each (each set to
    # False), both NEW keys with no stale seeded copy; a bare `--apply` would delete either and re-seed True
    # under the rollback. A bool only, judged with `is`.
    for rollback in (LONG_TERM_ONE_SIDE_ROLLBACK, LONG_TERM_GATE_FIRST_ROLLBACK, LONG_TERM_ENTRY_RECORD_ROLLBACK,
                     LONG_TERM_R17_SPAN_LIFT_ROLLBACK):      # R17-SPAN-LIFT (7 Dec 2026): a NEW bool key, the row is the operator going back
        kept |= frozenset(k for k, v in rollback.items() if k in rows and rows[k] is v)
    # LONG-TERM-PROFIT-FLOOR (24 Nov 2026): the way back is one row (`long_term_profit_floor_enabled` false), a NEW key with no
    # stale seeded copy; a bare `--apply` would delete it and re-seed True under the rollback. A bool only, judged with `is`.
    kept |= frozenset(k for k, v in LONG_TERM_PROFIT_FLOOR_ROLLBACK.items() if k in rows and rows[k] is v)
    # ...and the pause's (fix round): a NUMBER row, so equality on a real number (never a bool: `False == 0`).
    kept |= frozenset(k for k, v in LONG_TERM_PROFIT_FLOOR_PAUSE_ROLLBACK.items()
                      if k in rows and type(rows[k]) in (int, float) and rows[k] == v)
    # LONG-TERM-SESSION-END-STALE (24 Nov 2026): the way back is one row (`long_term_session_end_stale_ok` false), a NEW key with no
    # stale seeded copy; a bare `--apply` would delete it and re-seed True under the rollback. A bool only, judged with `is`.
    kept |= frozenset(k for k, v in LONG_TERM_SESSION_END_STALE_ROLLBACK.items() if k in rows and rows[k] is v)
    # LONG-TERM-STOP-2READINGS (27 Nov 2026): the way back is one row (`long_term_stop_second_reading` false), a NEW key with no stale seeded
    # copy; a bare `--apply` would delete it and re-seed True under the rollback. A bool only, judged with `is`.
    kept |= frozenset(k for k, v in LONG_TERM_STOP_SECOND_READING_ROLLBACK.items() if k in rows and rows[k] is v)
    # LONG-TERM-FIRST-ENTRY (27 Nov 2026): the way back is one NUMBER row (`long_term_first_entry_min` 1.0), a NEW key with no stale seeded copy:
    # an exact real number (never a bool: `True == 1.0`), or a bare `--apply` would delete it and re-seed 20.0.
    kept |= frozenset(k for k, v in LONG_TERM_FIRST_ENTRY_ROLLBACK.items()
                      if k in rows and type(rows[k]) in (int, float) and rows[k] == v)
    # PAPER-LOSS-HALTS-OFF (18 Nov 2026): the way back is one row per switch (each set to True), both
    # NEW keys with no stale seeded copy; a bare `--apply` would delete either and re-seed the paper
    # default (False) under the rollback. A bool only, judged with `is`, so a `1` is not the
    # operator going back.
    for rollback in (PAPER_LOSS_HALTS_ROLLBACK, PAPER_FRICTION_BUDGET_ROLLBACK):
        kept |= frozenset(k for k, v in rollback.items() if k in rows and rows[k] is v)
    # R17-SAME-DAY (19 Oct 2026): the way back is one row (`earnings_blackout_mode` full), a NEW
    # key with no stale seeded copy; a bare `--apply` would delete it and re-seed `same_day`.
    kept |= frozenset(k for k, v in R17_ROLLBACK.items()
                      if k in rows and type(rows[k]) is str and rows[k] == v)
    # DRIVE-TRIGGER (13 Oct 2026): the trigger's and the re-entry gap's way back is one row each.
    # Kept through a bare `--apply` like the others, but these two keys are OLD, so a row at the
    # value is also what an earlier seeding wrote: see :data:`DRIVE_TRIGGER_ROLLBACK`. It is kept,
    # and `config_sync.describe` and the boot line never call it "kept on purpose".
    kept |= frozenset(k for k, v in DRIVE_TRIGGER_ROLLBACK.items()
                      if k in rows and rows[k] == v)
    # FRIDAY-MODE (19 Oct 2026): the way back is five rows, deliberate in either state of every
    # switch above (the three trade/fire counts left this set on 27 Oct 2026, reverted to current
    # defaults instead of rolled back). The two NEW keys' rollback values cannot have been seeded
    # by an old default; the three OLD keys' can (`OLD_KEY_ROLLBACKS`), and are kept all the same:
    # a bare `--apply` must never undo a rollback, and the boot and `config_sync.describe` say
    # they may be stale.
    kept |= frozenset(k for k, v in FRIDAY_ROLLBACK.items()
                      if k in rows and type(rows[k]) is type(v) and rows[k] == v)
    master = next(k for k, v in QUICK_PROFIT_ROLLBACK.items() if isinstance(v, bool))
    switch = rows.get(master, config.get(master))
    if switch is QUICK_PROFIT_ROLLBACK[master]:
        kept |= frozenset(k for k, v in QUICK_PROFIT_ROLLBACK.items()
                          if k in rows and rows[k] == v)
    # PROFIT-TURN (13 Oct 2026): the ladder's three, judged by their own master.
    master = next(k for k, v in PROFIT_TURN_ROLLBACK.items() if isinstance(v, bool))
    switch = rows.get(master, config.get(master))
    if switch is PROFIT_TURN_ROLLBACK[master]:
        kept |= frozenset(k for k, v in PROFIT_TURN_ROLLBACK.items()
                          if k in rows and rows[k] == v)
    # EXIT-FILL (13 Oct 2026): the way back is two rows at 0, deliberate in either state of every
    # switch above for the reason the watch's is: both keys are NEW, no old default can have
    # seeded a stale 0, and a bare `--apply` would delete the row and re-seed 3 and 1 under the
    # operator's rollback. An int only: `False == 0` is not the operator going back.
    exit_fill = frozenset(k for k, v in EXIT_FILL_ROLLBACK.items()
                          if k in rows and type(rows[k]) is int and rows[k] == v)
    # SHADOW-AUTO-PROMOTE (9 Nov 2026): the way back is one row (the switch false), a NEW key
    # with no stale seeded copy; a bare `--apply` would delete it and re-seed the paper
    # default (True) under the operator's rollback. A bool only, judged with `is`.
    kept |= frozenset(k for k, v in SHADOW_AUTO_PROMOTION_ROLLBACK.items()
                      if k in rows and rows[k] is v)
    # LEARNING-LOOP (17 Nov 2026): the way back is one row per switch (the nightly loop off; the
    # Apply gate lifted, a gate retired on 25 Nov 2026), both NEW keys with no stale seeded copy. A bare `--apply` would delete
    # either and re-seed the paper default (True) under the rollback. A bool only, judged with `is`.
    for rollback in (RULE_LOOP_ROLLBACK, RULE_PROMOTION_GATE_ROLLBACK, LEARNING_ARCHIVE_ROLLBACK):
        kept |= frozenset(k for k, v in rollback.items() if k in rows and rows[k] is v)
    # DESK-SHADOW-BAR (18 Nov 2026): the way back is one row (the what-if switch false), a NEW key
    # with no stale seeded copy; a bare `--apply` would delete it and re-seed the paper default
    # (True) under the rollback. A bool only, judged with `is`.
    kept |= frozenset(k for k, v in SIGNAL_DESK_SHADOW_BAR_ROLLBACK.items()
                      if k in rows and rows[k] is v)
    # ARMS-WHILE-REFUSED (24 Nov 2026): the way back is one row (`shadow_arms_enabled` false); a bare
    # `--apply` would delete it and re-seed the paper default (True) under the rollback. A bool only,
    # judged with `is`, so a `0` is not the operator going back.
    kept |= frozenset(k for k, v in SHADOW_ARMS_ROLLBACK.items()
                      if k in rows and rows[k] is v)
    # HELD-WATCH-ACT (17 Nov 2026): the way back is one row (`held_read_mode` off), a NEW key with
    # no stale seeded copy, deliberate in either state of every switch above; a bare `--apply`
    # would delete it and re-seed `act` under the operator's rollback. `shadow` is a deliberate
    # row too (the read is sent and decides nothing). A string only, judged by exact equality, so
    # `Off` or a number is not the operator going back.
    kept |= frozenset(k for k, v in HELD_READ_ROLLBACK.items()
                      if k in rows and type(rows[k]) is str and rows[k] == v)
    if type(rows.get("held_read_mode")) is str and rows["held_read_mode"] == "shadow":
        kept |= frozenset({"held_read_mode"})
    # HELD-READ-EVERY-5S (22 Nov 2026): the way back is one row (`held_read_keep_trying` false), a NEW key with no
    # stale seeded copy; a bare `--apply` would delete it and re-seed True under the operator's rollback. A bool
    # only, judged with `is`, so a `0` is not the operator going back.
    kept |= frozenset(k for k, v in HELD_READ_KEEP_TRYING_ROLLBACK.items()
                      if k in rows and rows[k] is v)
    # LONG-TERM-ENTRY-READ (wave 3, plan row 16): the way back is one row (`off`), a NEW key with no stale
    # seeded copy. The built-in default is `read_resend`, so a bare `--apply` would delete an `off`, `shadow`
    # or `read` row and re-seed the default under the operator's choice: all three are kept. A string only,
    # judged by exact equality, so `Off` or a number is not the operator going back.
    if (type(rows.get("long_term_entry_read_mode")) is str
            and rows["long_term_entry_read_mode"] in LONG_TERM_ENTRY_READ_MODES
            and rows["long_term_entry_read_mode"] != DEFAULTS["long_term_entry_read_mode"]):
        kept |= frozenset({"long_term_entry_read_mode"})
    # S-C11 (20 Nov 2026): the deliberate shadow rows, each at the value the operator chose. Not a
    # rollback; kept for the same two reasons: said as deliberate, never advised for clearing, and
    # left alone by a bare `--apply`.
    kept |= frozenset(acknowledged_shadow_rows(rows, config))
    # OPERATOR-SET-ROWS (24 Nov 2026): a row the operator set by hand at exactly the listed value (the stop and the floor level). Not a
    # rollback and not a shadow row; kept for the same two reasons, and left alone by a bare `--apply`.
    kept |= frozenset(operator_set_rows(rows))
    return kept | watch | exit_fill


@dataclass(frozen=True, slots=True)
class AutoPromotedRow:
    """One tuned key's MOST RECENT row in ``strategy_parameter_auto_promotion``: the value
    shadow auto-promotion (CLAUDE.md section 5, SHADOW-AUTO-PROMOTE, 9 Nov 2026) itself wrote
    to the settings table, as that audit table recorded it.

    Read from the local database by :func:`tbot.storage.config_sync.read_auto_promotions`;
    matched against the settings rows by :func:`auto_promoted_rows`. Never written here.
    """

    strategy: str
    key: str
    new_value: float
    independent_n: int
    applied_at: str
    """The record's own ``applied_at``: ISO-8601, UTC, the engine clock the write fired on."""


def auto_promoted_rows(rows: Mapping[str, Any],
                       latest: Mapping[str, AutoPromotedRow]) -> dict[str, AutoPromotedRow]:
    """The settings rows that hold exactly the value shadow auto-promotion last wrote for
    their key: deliberate, not stale. ``{key: its most recent record}``.

    SHADOW-AUTO-PROMOTE-STALE (10 Nov 2026), named after the mistake: a tuned key's row
    differs from its built-in default BECAUSE shadow auto-promotion wrote it, so the stale-row
    report called it drift and told the operator to clear it by name with
    ``config_sync --apply <key>``, and a bare ``--apply`` deleted it. Deleting it puts the old
    value back with no version bump, and shadow auto-promotion never re-applies a value it
    already applied (its ``_already_applied`` check), so the change is lost with no word.

    ``latest`` holds ONE record per key, its most recent. A row matches only that record's
    ``new_value`` -- an older auto-promoted value that a later one replaced is not deliberate
    any more, and is judged as ordinary drift. Matched numerically, with the tolerance shadow
    auto-promotion's own comparisons use; a bool, a string or a non-finite row never matches.
    Pure: it reads only its arguments.
    """
    out: dict[str, AutoPromotedRow] = {}
    for key, record in latest.items():
        if key not in rows:
            continue
        value = rows[key]
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            continue
        number = float(value)
        if not math.isfinite(number) or not math.isfinite(record.new_value):
            continue
        if math.isclose(number, record.new_value, rel_tol=1e-9, abs_tol=1e-9):
            out[key] = record
    return out


def local_database_path(config: Mapping[str, Any]) -> str:
    """The local SQLite ledger's path for ``config``, resolved the way :func:`load_config`
    resolves it: ``sqlite_path`` when set, else ``tbot.sqlite3`` in ``data_dir``.

    For a caller that must not name the key itself (:mod:`tbot.storage.config_sync`, whose
    own test refuses every config key in its source except ``data_dir``).
    """
    path = config.get("sqlite_path") or ""
    if not path:
        path = os.path.join(config.get("data_dir") or DEFAULTS["data_dir"], "tbot.sqlite3")
    return str(path)


def env_set_keys(env: dict[str, str] | None = None) -> frozenset[str]:
    """The config keys an operator has explicitly set in the environment.

    "Explicitly" means present and not empty, which is the same rule
    :func:`load_config` applies below and is stated once here so the two cannot
    drift: an unset variable in a ``.env`` file arrives as ``""`` and must not
    count as an instruction.

    It exists because the settings table is merged *over* this configuration.
    A row in a shared table cannot know that ``TBOT_CAPITAL`` was set in this
    host's launchd plist, so without this the table silently outranked the one
    place the operator had deliberately spoken about this machine. What to do
    about that is ``tbot.storage.config_sync``'s decision, not this module's;
    this only answers the question.
    """
    source = os.environ if env is None else env
    return frozenset(
        key for env_name, key in ENV_OVERRIDES.items()
        if source.get(env_name, "") != ""
    )


def real_money_venues(env: Mapping[str, str] | None = None) -> list[str]:
    """Which real-money venues have credentials in this environment.

    Presence and non-emptiness only -- never the value, which is a secret and is
    not read, logged or returned here. An empty string is absence, because that
    is how an unset variable arrives from a ``.env`` file.
    """
    source = os.environ if env is None else env
    present = {
        venue
        for venue, prefixes in REAL_MONEY_VENUES.items()
        for name, value in source.items()
        if value and name.startswith(prefixes)
    }
    return sorted(present)


def active_profile(env: Mapping[str, str] | None = None) -> str:
    """``paper`` or ``prod``, deciding which objective function is in force.

    Three rules, in this order, and the order is the safety property:

    1. **A configured real-money venue means prod, whatever else is set.** The
       failure worth engineering against is not "prod by accident" -- that is
       merely tighter -- it is Robinhood or IBKR credentials landing in ``.env``
       beside a ``TBOT_PROFILE=paper`` nobody thought to change, so real money
       trades under a drawdown halt that permits losing 80% of the float. The
       venue wins, and the override is logged at WARNING so it is never silent.
    2. An unrecognised value means **prod**, not paper. ``TBOT_PROFILE=production``
       is a typo somebody makes exactly once, and the two readings of it are not
       symmetric: guessing prod costs a few refused trades, guessing paper runs
       real money loose. Logged at ERROR, because the ``.env`` is what to repair.
    3. Absent or empty means paper. That is this bot's normal state and the
       state it ships in.
    """
    source = os.environ if env is None else env
    venues = real_money_venues(source)
    raw = (source.get("TBOT_PROFILE") or "").strip().lower()

    if venues:
        if raw and raw != PROD:
            log.warning(
                "TBOT_PROFILE=%s is overridden to %s: credentials for %s are "
                "present, and a venue that can lose real money is never run "
                "under paper limits", raw, PROD, ", ".join(venues))
        return PROD
    if not raw:
        return PAPER
    if raw in (PAPER, PROD):
        return raw
    log.error("TBOT_PROFILE=%r is not %r or %r; reading it as %r, which is the "
              "direction that cannot lose money by being wrong",
              raw, PAPER, PROD, PROD)
    return PROD


def load_config(env: dict[str, str] | None = None) -> dict[str, Any]:
    """Return defaults overlaid with environment values, then clamped by profile.

    ``env`` defaults to ``os.environ``. Empty strings are ignored so an unset
    variable in a ``.env`` file cannot clobber a default.

    The profile clamp runs **last**, after every environment override, because
    :data:`PROD_CEILINGS` is a ceiling on what any source may ask for rather
    than another value in the precedence chain.
    """
    source = os.environ if env is None else env
    cfg = dict(DEFAULTS)

    for env_name, key in ENV_OVERRIDES.items():
        if env_name not in source:
            continue
        raw = source[env_name]
        if raw == "":
            continue
        # Three layers, composed inner to outer: `_coerce` parses and, for a
        # float, replaces NaN with the default at ERROR (except a key in
        # NAN_REFUSED_DOWNSTREAM, which keeps its NaN for the consumer to
        # refuse). `_refuse_meaningless` then catches what still parses and
        # means nothing -- a negative, a zero cadence, an unreadable enum or
        # clock -- keeping a negative AS WRITTEN on a `_CEILINGS` limit rather
        # than loosening it to the default. `_in_range` is the one bound
        # narrower than "has a meaning at all": today just
        # `drawdown_halt_fraction`, closed at both ends, so `8` typed for `0.8`
        # is caught even though it is positive and finite.
        cfg[key] = _in_range(env_name, key,
                             _refuse_meaningless(
                                 env_name, key,
                                 _coerce(env_name, raw, DEFAULTS[key], key)))

    if not cfg["sqlite_path"]:
        cfg["sqlite_path"] = os.path.join(cfg["data_dir"], "tbot.sqlite3")
    if not cfg["parquet_dir"]:
        cfg["parquet_dir"] = os.path.join(cfg["data_dir"], "parquet")

    return enforce_profile(cfg, source)


def _hold_the_watch_on_prod(cfg: dict[str, Any]) -> None:
    """Apply :data:`PROD_HELD_WATCH` to a prod configuration, in place. Never raises.

    The mode is ORDERED (``off`` < ``publish``): ``off`` stands on prod (a rollback must work
    there), ``publish`` stands, and anything else -- ``act`` included, which is not built -- is
    ``off``, said at WARNING. The cadence is a floor and the request count a ceiling, and a
    non-finite number reads as the shipped, tighter value.
    """
    mode = cfg.get("held_watch_mode")
    if "held_watch_mode" in cfg and mode not in HELD_WATCH_MODES:
        log.warning("prod: held_watch_mode=%r is not one of %s (%s); using 'off'. Prod never runs "
                    "beyond 'publish'", mode, list(HELD_WATCH_MODES), HELD_WATCH_ACT_REFUSAL)
        cfg["held_watch_mode"] = "off"
    seconds = cfg.get("held_watch_seconds")
    floor = PROD_HELD_WATCH["seconds_floor"]
    if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and not (
            math.isfinite(seconds) and seconds >= floor):
        log.warning("prod: held_watch_seconds=%s is faster than the prod floor %s; using %s. A "
                    "real-money host does not poll the venue faster than the paper default",
                    seconds, floor, floor)
        cfg["held_watch_seconds"] = floor
    asked = cfg.get("held_watch_max_requests_per_60s")
    ceiling = PROD_HELD_WATCH["max_requests_ceiling"]
    if isinstance(asked, (int, float)) and not isinstance(asked, bool) and not (
            math.isfinite(asked) and asked <= ceiling):
        log.warning("prod: held_watch_max_requests_per_60s=%s is above the prod ceiling %s; using "
                    "%s", asked, ceiling, ceiling)
        cfg["held_watch_max_requests_per_60s"] = ceiling


def enforce_profile(cfg: dict[str, Any],
                    env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """Decide the profile from the environment and clamp prod's ceilings.

    Called by :func:`load_config`, and again by
    ``tbot.storage.config_sync.apply_overlay`` after the settings table has had
    its say. Twice, deliberately: the profile answers *whose money is this*, and
    a shared durable Postgres row is the one input that must not be able to
    answer it. Both of these were accepted by ``validate_overlay`` without
    complaint before this ran last::

        {"profile": "paper"}              with HOOD_ credentials in .env
        {"drawdown_halt_fraction": 0.9}   on a prod host

    The first runs real money under a halt permitting the loss of 80% of the
    float; the second widens the very limit prod exists to impose. Neither looks
    like an error, because a settings row looks like policy.

    The profile is read from ``env`` rather than from ``cfg`` because a
    real-money venue has to be able to overrule an explicit
    ``TBOT_PROFILE=paper``, and by this point that value is already in ``cfg``.

    Mutates and returns ``cfg``. Never raises: this runs inside ``build``, and a
    malformed environment must degrade to the configuration already in hand
    rather than stop the bot from starting.
    """
    try:
        cfg["profile"] = profile = active_profile(env)
        if profile != PROD:
            return cfg
        # HELD-WATCH-A: the watch's three limits (an ordered mode, a cadence floor, a request
        # ceiling); see :data:`PROD_HELD_WATCH`. Applied here, after the environment and the
        # settings table have both had their say, like every clamp below.
        _hold_the_watch_on_prod(cfg)
        for key, ceiling in PROD_CEILINGS.items():
            asked = cfg.get(key)
            if not isinstance(asked, (int, float)):
                continue
            # `asked > ceiling` alone is False for NaN and for every negative
            # number, and on the two brakes a *negative* also means NO limit:
            # the halt level becomes minus infinity and the kill switch asks
            # `lost >= fraction > 0`. So nan and -0.3 on a prod host switched
            # them off without a word while inf was clamped. Zero is excluded
            # from `_PROD_BRAKES`'s check on purpose -- see its docstring --
            # and stays a real value for the counts, where it is the tightest
            # setting there is.
            # (In practice `load_config` no longer hands this a raw NaN or a
            # negative brake -- `_refuse_meaningless` already defaulted it --
            # but `enforce_profile` is also called directly, on a settings
            # overlay that never passed through that layer, so the checks stay
            # here too.)
            loose = (not math.isfinite(asked) or asked > ceiling
                     or (key in _PROD_BRAKES and asked < 0)
                     or (key in _PROD_ZERO_IS_NO_LIMIT and asked == 0))
            if loose:
                log.warning(
                    "prod: %s=%s is looser than the %s ceiling; using %s. Prod "
                    "limits may be tightened, never widened", key, asked,
                    ceiling, ceiling)
                cfg[key] = ceiling
        # The paper-only override's keys (CLAUDE.md section 4). A floor where higher is
        # safer, a pin where the value is a switch or a horizon. Both run AFTER the
        # environment and the settings table, so neither can put the override back.
        for key, floor in PROD_FLOORS.items():
            asked = cfg.get(key)
            if isinstance(asked, bool) or not isinstance(asked, (int, float)):
                continue
            if not math.isfinite(asked) or asked < floor:
                log.warning(
                    "prod: %s=%s is below the prod floor %s; using %s. The cost "
                    "gate's paper override is paper-only", key, asked, floor, floor)
                cfg[key] = floor
        for key, pinned in PROD_PINNED.items():
            if key in cfg and cfg[key] != pinned:
                log.warning(
                    "prod: %s=%r is the paper override; using %r. The quick-profit "
                    "tier, the one-hour hold, the loser cut, the give-back rung, the "
                    "25%% stop, the one-hour entry decay horizon and running on the "
                    "chart alone with news skipped are paper-only",
                    key, cfg[key], pinned)
                cfg[key] = pinned
        # CHART-GATE (13 Oct 2026): the gate is the paper account's own decision and the
        # faster re-entry is paper-only. Pinned here, after the environment and the table.
        for key, pinned in CHART_GATE_PINNED.items():
            if key in cfg and cfg[key] != pinned:
                log.warning(
                    "prod: %s=%r is the paper account's chart gate; using %r. The chart "
                    "gate and its ten-minute re-entry are paper-only", key, cfg[key], pinned)
                cfg[key] = pinned
        # MACD-RSI (18 Oct 2026): the operator's rule is the paper account's own decision and has
        # shown no edge, so a prod profile runs it OFF whatever a line or a row says. Judged with
        # `is not`, so a `0`, a string or a NaN does not slip by `!=` (`0 == False`).
        for key, pinned in MACD_RSI_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r is the paper account's MACD/RSI strategy; using %r. The "
                    "operator's MACD/RSI rule runs on paper only", key, cfg[key], pinned)
                cfg[key] = pinned
        # The MACD/RSI pages' watcher (19 Oct 2026): record only, but it sends requests on the data
        # key, and the rule has shown no edge. OFF on prod at every door, judged with `is not`.
        for key, pinned in MACD_RSI_WATCH_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r is the paper account's MACD/RSI watcher; using %r. The "
                    "watcher runs on paper only", key, cfg[key], pinned)
                cfg[key] = pinned
        # OPERATOR-MANUAL-CLOSE (9 Nov 2026): a manual close causes a real order and is the
        # paper account's own convenience CLI. OFF on prod at every door, judged with `is not`.
        for key, pinned in MANUAL_CLOSE_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r is the paper account's manual-close CLI; using %r. Manual "
                    "close runs on paper only", key, cfg[key], pinned)
                cfg[key] = pinned
        # N16 (20 Nov 2026): the fast lane sends a real order within seconds of a click, from a
        # pass that is not a cycle. OFF on prod at every door, judged with `is not`.
        for key, pinned in MANUAL_CLOSE_FAST_LANE_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r is the paper account's instant Sell; using %r. The fast lane "
                    "runs on paper only", key, cfg[key], pinned)
                cfg[key] = pinned
        # LONG-TERM (27 Oct 2026): the operator's long-term strategy is the paper account's own
        # decision and has shown no edge (every real variant lost money on 21 sessions, Part A
        # of docs/audit/research/long-term-strategy.md). A prod profile (or any real-money
        # venue's credentials) runs it OFF at every door. Judged with `is not`, so a `0` or a
        # string does not slip by.
        for key, pinned in LONG_TERM_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r is the paper account's long-term strategy; using %r. The "
                    "operator's long-term rule runs on paper only", key, cfg[key], pinned)
                cfg[key] = pinned
        # LONG-TERM-SAME-DAY (18 Nov 2026): the same-day sale only adds a sale and removes
        # overnight gap risk, so a prod profile (or any real-money venue's credentials) holds it
        # ON at every door. Judged with `is not`: a `0`, a string or `None` is replaced by the
        # real boolean.
        for key, pinned in LONG_TERM_SAME_DAY_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r would carry a long-term lot overnight; using %r. Only a paper "
                    "profile may carry a long-term lot overnight", key, cfg[key], pinned)
                cfg[key] = pinned
        # LONG-TERM-ONE-SIDE (wave 3): R22 only refuses an entry, so a prod profile (or any real-money
        # venue's credentials) holds it ON at every door, judged with `is not`.
        for key, pinned in LONG_TERM_ONE_SIDE_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r would let long_term hold both sides; using %r. The one-side rule "
                    "holds on every profile", key, cfg[key], pinned)
                cfg[key] = pinned
        # LONG-TERM-GATE-FIRST-SHADOW (wave 3): the gate-first record is the paper account's own
        # measurement. A prod profile (or any real-money venue's credentials) holds it OFF at every door.
        for key, pinned in LONG_TERM_GATE_FIRST_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r is the paper account's gate-first record; using %r. The record runs "
                    "on paper only", key, cfg[key], pinned)
                cfg[key] = pinned
        # LONG-TERM-PROFIT-FLOOR (24 Nov 2026): the floor is the paper account's own decision. A prod profile (or any
        # real-money venue's credentials) holds it OFF at every door, judged with `is not`.
        for key, pinned in LONG_TERM_PROFIT_FLOOR_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r is the paper account's long-term profit floor; using %r. The floor runs on paper "
                    "only", key, cfg[key], pinned)
                cfg[key] = pinned
        # R17-SPAN-LIFT (plan item L1, 7 Dec 2026): the lift removes a refusal for the paper account's own rule. A prod profile (or any real-money
        # venue's credentials) holds it OFF at every door, judged with `is not`.
        for key, pinned in LONG_TERM_R17_SPAN_LIFT_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r would lift the earnings rule's spanning half for long_term; using %r. The lift runs on paper only", key, cfg[key], pinned)
                cfg[key] = pinned
        # LONG-TERM-SESSION-END-STALE (24 Nov 2026): the close sale prices an order off an OLD print: the paper account's own
        # decision. A prod profile (or any real-money venue's credentials) holds it OFF at every door, judged with `is not`.
        for key, pinned in LONG_TERM_SESSION_END_STALE_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r would sell a long_term lot off an old print; using %r. The close sale off the last known "
                    "bid runs on paper only", key, cfg[key], pinned)
                cfg[key] = pinned
        # LONG-TERM-STOP-2READINGS (27 Nov 2026): selling a falling lot one reading later is the paper account's own decision. A prod profile (or any
        # real-money venue's credentials) holds it OFF (the plain stop) at every door, judged with `is not`.
        for key, pinned in LONG_TERM_STOP_SECOND_READING_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r would sell a long_term lot one reading later than the plain stop; using %r. The second-reading stop "
                    "runs on paper only", key, cfg[key], pinned)
                cfg[key] = pinned
        # The floor's pause (fix round): moot on prod, and held at 0 like the switch beside it. Exact number, exact type.
        for key, pinned in LONG_TERM_PROFIT_FLOOR_PAUSE_PINNED.items():
            if key in cfg and not (type(cfg[key]) is float and cfg[key] == pinned):
                log.warning(
                    "prod: %s=%r would pause long_term after a profit-floor sale; using %r. The floor and its pause run on "
                    "paper only", key, cfg[key], pinned)
                cfg[key] = pinned
        # PAPER-LOSS-HALTS-OFF (18 Nov 2026): the three loss halts and R7 are off on the PAPER
        # account only. A prod profile (or any real-money venue's credentials) holds both
        # switches ON at every door, judged with `is not` so a `0`, a string or None is replaced
        # by the real boolean.
        for pins in (PAPER_LOSS_HALTS_PINNED, PAPER_FRICTION_BUDGET_PINNED):
            for key, pinned in pins.items():
                if key in cfg and cfg[key] is not pinned:
                    log.warning(
                        "prod: %s=%r would switch off a loss control; using %r. The loss halts "
                        "and the daily friction budget are off on the paper account only",
                        key, cfg[key], pinned)
                    cfg[key] = pinned
        # HELD-WATCH-ACT (17 Nov 2026): the in-cycle held-contract read makes a held lot sellable
        # on a price the chain scan did not produce. It is the paper account's own decision and
        # rests on no measured edge, so a prod profile (or any real-money venue's credentials)
        # runs it OFF at every door. Judged by exact string equality, so a `True`, a number or
        # `Act` does not slip by.
        for key, pinned in HELD_READ_PINNED.items():
            if key in cfg and not (type(cfg[key]) is str and cfg[key] == pinned):
                log.warning(
                    "prod: %s=%r is the paper account's held-contract read; using %r. Selling "
                    "a held lot off a read the chain scan did not produce is paper-only",
                    key, cfg[key], pinned)
                cfg[key] = pinned
        # HELD-READ-EVERY-5S (22 Nov 2026): a held read that keeps trying is the paper account's own decision and
        # rests on no measured edge. A prod profile (or any real-money venue's credentials) runs it OFF at every
        # door, judged with `is not` so a `1`, a string or `None` is replaced by the real boolean.
        for key, pinned in HELD_READ_KEEP_TRYING_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r is the paper account's keep-trying held read; using %r. A held read that "
                    "keeps trying through a pause is paper-only", key, cfg[key], pinned)
                cfg[key] = pinned
        # LONG-TERM-ENTRY-READ (wave 3, plan row 16): pricing a `long_term` entry off a fresh read and
        # sending it once more after a cancel is the paper account's own decision. A prod profile (or any
        # real-money venue's credentials) runs it OFF at every door, judged by exact string equality.
        for key, pinned in LONG_TERM_ENTRY_READ_PINNED.items():
            if key in cfg and not (type(cfg[key]) is str and cfg[key] == pinned):
                log.warning(
                    "prod: %s=%r is the paper account's entry read; using %r. Pricing an entry off a "
                    "fresh read, and sending it once more, is paper-only", key, cfg[key], pinned)
                cfg[key] = pinned
        # R17-SAME-DAY (19 Oct 2026): opening R17's earnings blackout to same-day trades is the
        # paper account's own decision and rests on no measurement. A prod profile (or any
        # real-money venue's credentials) runs the FULL blackout at every door. Judged by exact
        # equality with the pinned string, so a `True`, a number or `Full` does not slip by.
        for key, pinned in R17_PINNED.items():
            if key in cfg and not (type(cfg[key]) is str and cfg[key] == pinned):
                log.warning(
                    "prod: %s=%r is the paper account's R17 same-day mode; using %r. Opening "
                    "the earnings blackout to same-day trades is paper-only", key, cfg[key],
                    pinned)
                cfg[key] = pinned
        # EXIT-FILL (13 Oct 2026): the exit's tick concession and its in-cycle retry are the
        # paper account's own decision. A prod profile offers every exit once, at the printed
        # bid, whatever a line or a row says -- a value that is not the pin, of any type, is
        # replaced (so a NaN, a string or a True does not slip by `!=`).
        for key, pinned in EXIT_FILL_PINNED.items():
            if key in cfg and (cfg[key] != pinned or isinstance(cfg[key], bool)
                               or not isinstance(cfg[key], int)):
                log.warning(
                    "prod: %s=%r is the paper account's exit-fill dial; using %r. The exit's "
                    "tick concession and its in-cycle retry are paper-only", key, cfg[key],
                    pinned)
                cfg[key] = pinned
        # SHADOW-AUTO-PROMOTE (9 Nov 2026): automatically writing a settings row with no human
        # approval step is the paper account's own decision and rests on a 5-trade floor far
        # noisier than this file's usual bars. A prod profile (or any real-money venue's
        # credentials) runs it OFF at every door. Judged with `is not`, so a `0` or a string
        # does not slip by.
        for key, pinned in SHADOW_AUTO_PROMOTION_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r is the paper account's shadow auto-promotion; using %r. "
                    "Automatic, unapproved settings writes run on paper only", key, cfg[key],
                    pinned)
                cfg[key] = pinned
        # DRIVE-EARN-BACK (11 Nov 2026): the one flip that can let `opening_drive` build a
        # real order again below its own earned confidence is the paper account's own
        # decision. A prod profile (or any real-money venue's credentials) runs it OFF at
        # every door.
        for key, pinned in OPENING_DRIVE_EARN_BACK_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r would let opening_drive trade below its own earned "
                    "confidence; using %r. Paper only", key, cfg[key], pinned)
                cfg[key] = pinned
        # LEARNING-LOOP (17 Nov 2026): the nightly loop is the paper account's own research tool.
        # A prod profile (or any real-money venue's credentials) runs it OFF at every door.
        for key, pinned in RULE_LOOP_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r is the paper account's nightly rule loop; using %r. The "
                    "loop runs on paper only", key, cfg[key], pinned)
                cfg[key] = pinned
        # LEARNING-LOOP (17 Nov 2026): the Apply gate was a restriction, so prod held it ON. The gate and the Apply
        # button were removed on 25 Nov 2026 (D12) and nothing reads the switch; the pin stays so a prod host holds the same
        # value the eight registered rules froze. Judged with `is not`: a `1`, a string or None is replaced by the real boolean.
        for key, pinned in RULE_PROMOTION_GATE_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r is the retired Apply-gate switch (nothing reads it since 25 Nov 2026); using "
                    "%r, the value the registered rules froze", key, cfg[key], pinned)
                cfg[key] = pinned
        # DESK-SHADOW-BAR (18 Nov 2026): the desk's what-if rows are the paper account's own
        # research record. A prod profile (or any real-money venue's credentials) runs the switch
        # OFF at every door. Judged with `is not`: a `1` or a string is replaced.
        for key, pinned in SIGNAL_DESK_SHADOW_BAR_PINNED.items():
            if key in cfg and cfg[key] is not pinned:
                log.warning(
                    "prod: %s=%r is the paper account's desk what-if record; using %r. The "
                    "desk records what-if rows on paper only", key, cfg[key], pinned)
                cfg[key] = pinned
        # DRIVE-TRIGGER (13 Oct 2026): the earlier trigger and the one-minute re-entry gap are the
        # paper account's own decision. A FLOOR, because for both a higher number is the safer
        # one; applied here, after the environment and after the table, with a non-finite number
        # read as the floor (every comparison with NaN is False, which is how a NaN would pass).
        for key, floor in DRIVE_PROD_FLOORS.items():
            asked = cfg.get(key)
            if isinstance(asked, bool) or not isinstance(asked, (int, float)):
                continue
            if not math.isfinite(asked) or asked < floor:
                log.warning(
                    "prod: %s=%s is below the prod floor %s; using %s. The earlier trigger "
                    "and the one-minute re-entry gap are paper-only", key, asked, floor, floor)
                cfg[key] = floor
    except Exception as exc:                        # pragma: no cover - guard
        log.error("could not enforce the profile (%s); the configuration in "
                  "hand stands", type(exc).__name__)
    return cfg
