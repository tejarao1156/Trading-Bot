# Runbook — making the cached option quotes usable, for 2.5 cents

**One host action. Three commands. $0.025 of the $98.04 remaining.**

---

## The problem this solves

We own three full sessions of real OPRA option quotes — 5.7 million rows over
4,982 contracts, already paid for. But every row identifies its contract only by
an integer `instrument_id`:

    ts_recv,ts_event,rtype,publisher_id,instrument_id,side,price,size,flags,
    bid_px_00,ask_px_00,bid_sz_00,ask_sz_00,bid_pb_00,ask_pb_00

There is no strike, no expiry, no right, no symbol — the original pulls did not
ask for them. So the replay can read every quote but cannot say **which contract
it is reading**, and a backtest that guesses which option it just bought is
worse than no backtest.

The code **refuses rather than guesses**. This is the one step that lifts the
refusal.

## The fix

Databento's `definition` schema carries the full contract spec — raw symbol,
strike, expiry, right — keyed by the same `instrument_id`. It is already
supported by the existing CLI. **No code change is needed.**

Priced through the free cost endpoint, per day:

    estimate      $0.0084
    reserved as   $0.0104   (estimate x the guard's 1.25 safety margin)
    affordable

## Run this

Requires `TBOT_ALLOW_DATABENTO=1`, which is deliberately a host action — the
build agents do not have it and cannot spend.

    cd <repo>
    for d in 2026-09-11 2026-09-15 2026-09-16; do
      TBOT_ALLOW_DATABENTO=1 ./.venv/bin/python -m tbot.data.databento_cli fetch \
        --dataset OPRA.PILLAR --symbols TSLA.OPT --stype-in parent \
        --schema definition --start ${d}T13:30 --end ${d}T20:00 \
        --out ~/.trading-bot/databento_cache/definitions-${d}.csv
    done

Then confirm what it cost — this reads the ledger, it does not spend:

    ./.venv/bin/python -m tbot.data.databento_cli status

Expect roughly `$1.98 of $100.00 spent` afterwards, up from `$1.9564`.

## What protects you

* **Priced before it is bought.** `fetch` calls the free cost endpoint first,
  reserves against the ceiling, and only then opens the socket. A query that
  would breach $100 is refused *before* the request, not discovered after.
* **The ceiling is real.** It has already refused a year of option quotes.
* **Already-fetched queries are free.** The cache is keyed by a fingerprint of
  the request and is checked *before* the estimate, so re-running these three
  commands costs $0.00 rather than $0.025 again.
* **Estimates have been exact.** Six settled requests, `estimates ran 1.00x`.

## One thing to know before spending more than this

The three sessions we own are the **quietest quartile** of the last two years —
6th, 14th and 24th percentile by intraday range, all three flat open-to-close.
They are enough to prove the loader, the replay and the fee model work. They are
**not** enough to say whether the exit edge is real, because a ratcheting stop
and a profit target live on moves that did not happen on those days.

If the pipeline proves out, the next pull should be **stratified across
volatility regimes** — roughly 60 sessions split 25/50/25 quiet/normal/volatile,
about **$17.19** — rather than simply "the last three months", which risks
repeating the same bias if those months were also calm.
