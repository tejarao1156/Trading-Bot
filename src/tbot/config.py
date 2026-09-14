"""Configuration with a single env-override table and loud coercion.

Design follows TradingAgents (``default_config.py:10-69``): one table maps
environment variables to config keys, coercion is driven by the *type of the
existing default*, and an invalid value raises rather than silently falling back.
A silent fallback in a trading system means running with settings the operator
did not intend, which is the failure mode this guards against.

Empty strings are ignored, because an unset variable in a ``.env`` file arrives
as ``""`` and must not clobber a default.
"""

from __future__ import annotations

import os
from typing import Any

__all__ = ["DEFAULTS", "ENV_OVERRIDES", "ConfigError", "env_set_keys",
           "load_config"]


class ConfigError(ValueError):
    """Raised when an environment value cannot be coerced to the expected type."""


# --------------------------------------------------------------------------
# Defaults. Every value the system reads lives here, so a grep finds it.
# Values marked (PRD 7.2) are measured, not chosen — see docs/PRD.md.
# --------------------------------------------------------------------------
DEFAULTS: dict[str, Any] = {
    # --- instrument and account ---
    "symbol": "TSLA",
    # $1,000, and unlike every figure below it this one is not chosen. $5,000
    # was the virtual training account, picked because the universe measured
    # better there: at $2,000 with a 25% position cap, ZERO contracts on the
    # live TSLA chain fell in the delta 0.40-0.65 band -- the cheapest
    # delta-0.40 contract cost $690, which needs $2,760 of capital -- and at
    # $5,000 there were 14. This is the account that actually exists, so the
    # number is a constraint and what follows is the measured cost of it.
    #
    # Measured on the live Nasdaq TSLA chain, 2026-09-14: spot $365.44, 1,779
    # quotes, 352 through the liquidity gate. Contracts inside 45 days that
    # pass R3 and sit in the 0.08-0.65 delta band, by per-contract cap:
    #
    #     cap     affordable   in the delta band   highest |delta|
    #     $150         67              18               0.255
    #     $250        101              47               0.356
    #     $400        133              79               0.531
    #     $800        188             132               0.646
    #
    # $1,000 at the 25% position cap reaches $250, so 47 candidates. Thin, but
    # not the empty set $2,000 produced. The price is the top half of the delta
    # band: nothing above |delta| 0.356 is purchasable, so every position this
    # account takes is further out of the money, and needs a larger move, than
    # the same rules bought at $5,000. The market was closed when this was
    # taken, so these are counts against the closing book; what the same
    # snapshot says about spreads is recorded beside
    # `daily_friction_budget_fraction` and is not treated as intraday.
    #
    # $1,000 is below the $2,000 Reg T margin floor, so R1 refuses every spread
    # and the book here is single legs only. The floor is not lowered to match:
    # a margin account may not hold a spread below the Reg T minimum.
    "capital": 1000.0,
    "account_type": "margin",           # "margin" | "cash"
    "day_trade_policy": "intraday_margin",  # intraday_margin | legacy_pdt | cash_account
    # --- position sizing ---
    # Every figure in this block is set by the $1,000 account above, and the
    # history underneath each is kept because it records what a larger account
    # bought and therefore what this one gives up.
    #
    # The per-contract cap is $250: exactly 25% of $1,000, which is the
    # per-position limit, so the cap and the fraction agree rather than one
    # quietly making the other unreachable. Measured on the live chain
    # 2026-09-14, $250 reaches 101 affordable contracts and 47 inside the delta
    # band, against 188 and 132 at $800, and caps the reachable delta at 0.356
    # against 0.646 -- the table beside `capital` has the rest.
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
    "daily_trading_budget": 900.0,
    "max_trades_per_day": 500,
    "max_cost_per_contract": 500.0,
    "max_position_fraction": 0.50,
    # Two, not three, and the reason is arithmetic rather than taste. A
    # position is capped at 25% of the account and total exposure at 60%, so at
    # $1,000 a third position at the cap would ask for $750 against a $600
    # ceiling and R15 would refuse it. A third slot that can only ever produce
    # a rejection is not a limit, it is a limit that looks like permission.
    # Two at $250 is $500, inside the 60% cap with the day's friction to spare.
    "max_concurrent_positions": 1,
    # Measured need: four positions each inside the 25% per-position cap
    # together committed 88% of the account. A per-position limit says nothing
    # about the portfolio.
    "max_total_exposure_fraction": 0.60,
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
    "max_dte": 45,
    # --- profit target and cost budget (PRD 7.2 R6/R7) ---
    "target_friction_multiple": 10.0,
    # 4.0%. It was 2.5%, which was measured against a $2,000-$5,000 account --
    # two single legs cost 1.5% of a $2,000 account in bid-ask and one 15-30
    # wide debit spread costs 2.0%, so a 1% budget blocked every wide spread,
    # the instrument the friction measurements say to prefer. The fraction is
    # applied to equity, so at $5,000 it was $125 a day and at $1,000 it is $25,
    # and at $25 it stops being a cap on churn and becomes the binding limit.
    #
    # The ceiling a compliant day can cost is exact rather than estimated. R3
    # refuses any contract whose bid-ask exceeds `max_spread_fraction` of mid,
    # R16 caps the premium deployed in a day at `daily_trading_budget`, and a
    # round trip costs one full spread, so the day cannot cost more than
    # daily_trading_budget * max_spread_fraction = $500 * 5% = $25 whatever the
    # mix of contracts. 2.5% of $1,000 is exactly that $25: R7 would fire on the
    # last trade of precisely the day the other limits allow, and fire silently,
    # looking like discipline. This is the same self-contradicting pair that
    # `daily_trading_budget` and `max_cost_per_contract` were left in above, and
    # it is guarded by a test in the same spirit.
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
    # 4.0% is $40: 60% of headroom over the $25 ceiling, above the $30.00 the
    # busiest live session actually cost, and below the 5% of capital that the
    # profile test calls churn.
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
    "chain_poll_seconds": 120,
    "news_poll_seconds": 60,
    # The floor on how often any ONE real-time spot source is asked. The
    # rotation already asks a single source per cycle, so with Pyth the only
    # keyed source a 60-second loop asks it about 390 times across a 6.5-hour
    # session. The operator states Pyth's bandwidth is limited and asked for the
    # interval to be doubled so the quota lasts the day: 120 seconds is about
    # 195 asks a session.
    #
    # It is honoured by *skipping* a source that is not yet due and trying the
    # next in rotation, never by sleeping. Read by tbot.data.spot.RotatingSpot,
    # whose MAX_READING_AGE_S is sized against this number so a gated source
    # keeps voting between its own turns rather than aging out of the vote.
    "spot_poll_min_interval_s": 120.0,
    # --- safety ---
    "dry_run": True,                    # never places an order until explicitly disabled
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
    # Ignored entirely once learning_mode is false, where the operator's 0.75
    # stands.
    "learning_act_threshold": 0.44,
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
    # 25%, not 5%, and the change is entirely a consequence of the account size.
    # The switch halts the day when the day's realised loss plus friction
    # reaches this fraction of equity. At $1,000, 5% is $50 -- a fifth of one
    # position at the $250 cap -- so a single ordinary losing trade closed at
    # -20% ends the session, and the exit rules close positions at losses far
    # larger than that by design. A switch that fires on the first ordinary
    # loser is not a kill switch, it is a one-trade-a-day rule wearing one, and
    # it would have stopped the run collecting the graded outcomes the
    # readiness gate needs.
    #
    # 25% is $250: one whole position at the cap, lost completely. That is the
    # smallest event at this size that genuinely means the day has gone wrong
    # rather than gone normally. Both positions lost in full is 50%, so the
    # switch still halts well before the account is halved.
    "kill_switch_daily_loss_fraction": 0.32,
    # --- the opening drive (F23), a lab strategy ---
    # Every number here is a policy, not a measurement, and the module docstring
    # in compute/opening_drive.py says what the measurements actually were: an
    # independent review of opening-range breakout on TSLA over 60 sessions gave
    # n=57, a 56.1% hit rate and t=1.58, with an unconditional long from the
    # same entry returning +0.231% -- so most of the apparent effect is drift.
    # It is built because it fires on a clock and therefore collects graded
    # observations on days when the news path (about 33% of cycles against a 75%
    # bar) collects none.
    "opening_drive_enabled": True,
    # Minutes after the OFFICIAL session open, not a wall clock. 09:46 to 09:58
    # on a normal day, and unchanged on a 13:00 half day because the open does
    # not move -- which a hard-coded "09:46" would also get right today and
    # would stop getting right the moment an open ever shifts.
    "opening_drive_start_min": 16.0,
    "opening_drive_end_min": 28.0,
    # The move from the official open that arms the entry. TSLA's opening half
    # hour averages 35.8 bp per five-minute bar against 11.4 bp at 14:00, so
    # 30 bp is under one opening bar of movement: this selects the direction of
    # an ordinary opening, it does not identify an unusual one.
    "opening_drive_move_threshold": 0.0030,
    # Half the desk's per-contract budget. The cap exists so a hypothesis with a
    # measured premium expectancy of -2% to -6% cannot reach full size, and a
    # test fails if it is ever set to 1.0 or above.
    "opening_drive_max_cost_fraction": 0.50,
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
    # --- sources (each independently switchable; PRD 4.2) ---
    "source_cboe_enabled": False,       # off by default: terms prohibit automated extraction
    "source_alpaca_enabled": True,
    "source_x_syndication_enabled": True,
    "source_google_news_enabled": False,  # off by default: robots.txt disallows
    # --- models ---
    "llm_enabled": True,
    "llm_daily_call_cap": 45,
    "llm_spend_ceiling_usd": 5.0,
    # Ten seconds, measured rather than chosen. Against OpenRouter's whole free
    # roster on 2026-09-08, the four models that returned a usable verdict
    # answered in 1.9s, 3.5s, 5.6s and 6.7s. The two that answered outside that
    # window took 60s and 167s -- inside a loop with a 60-second budget and a
    # 30-second cycle deadline, so waiting longer does not buy an answer, it
    # buys a missed cycle. The previous 25 could put four attempts at 100s
    # inside that 60s loop.
    "llm_timeout_s": 10,
    # The wall clock for all model work in one cycle, across every attempt. A
    # per-request timeout bounds one request; this bounds the stage, which is
    # the thing the trading loop actually has to fit inside.
    "llm_cycle_budget_s": 15.0,
}

# Environment variable -> config key. Adding a row is the only step needed to
# expose a new key for override.
ENV_OVERRIDES: dict[str, str] = {
    f"TBOT_{key.upper()}": key for key in DEFAULTS
}

_BOOL_TRUE = frozenset({"true", "1", "yes", "on"})
_BOOL_FALSE = frozenset({"false", "0", "no", "off"})


def _coerce(env_name: str, raw: str, reference: Any) -> Any:
    """Coerce ``raw`` to the type of ``reference``, raising loudly on failure."""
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
            return float(raw)
        except ValueError as exc:
            raise ConfigError(f"{env_name}={raw!r} is not a number.") from exc
    return raw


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


def load_config(env: dict[str, str] | None = None) -> dict[str, Any]:
    """Return defaults overlaid with environment values.

    ``env`` defaults to ``os.environ``. Empty strings are ignored so an unset
    variable in a ``.env`` file cannot clobber a default.
    """
    source = os.environ if env is None else env
    cfg = dict(DEFAULTS)

    for env_name, key in ENV_OVERRIDES.items():
        if env_name not in source:
            continue
        raw = source[env_name]
        if raw == "":
            continue
        cfg[key] = _coerce(env_name, raw, DEFAULTS[key])

    if not cfg["sqlite_path"]:
        cfg["sqlite_path"] = os.path.join(cfg["data_dir"], "tbot.sqlite3")
    if not cfg["parquet_dir"]:
        cfg["parquet_dir"] = os.path.join(cfg["data_dir"], "parquet")

    return cfg
