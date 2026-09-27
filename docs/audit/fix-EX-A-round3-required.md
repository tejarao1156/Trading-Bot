# EX-A, round 3: what must be cleared (orchestrator)

Start from commit `e6f0e50`. Read the round-2 verifier's notes in full: `docs/audit/fix-EX-A-verify.md`, the top
section. The round-1 notes are in its appendix. All seven round-2 items are done and proven; keep every one of those
tests green.

**A correction from the orchestrator, first.** The round-2 instruction for B2 said to "record the Donchian level at the
**first** adverse edge since entry". That wording was wrong: it made TR-DON blind after its first wobble (N2). The
intended semantics, per design §3.2/§3.3:

- An adverse edge is a closed bar whose close breaks below its own N-bar window.
- The **most recent** such edge since entry sets the level.
- The verdict fires while the newest closed bar's close stays beyond that level.
- It withdraws when the close recovers, and it arms again on any later edge.

Clear all of the following.

1. **N2.** Implement the semantics above. Tests:
   - `test_an_early_wobble_blinded_the_trend_exit_for_the_rest_of_the_position`, the verifier's measured case: an
     edge at 399 that recovers to 401, a rally to 475, then a 470→445 breakdown. It must fire.
   - Keep `test_the_trend_exit_withdrew_while_the_close_was_still_below_the_level` green.
2. **N1 (requirement zero).** Remove the config read from the dataclass default. Make `trend_exit_fees_assumed`
   `float | None = None`, and resolve the fee lazily, only inside the TREND branch (`trend_mode == "act"` with
   `exit_fees` None). If resolution raises, the fee is unknown and TREND is withheld. `import tbot.app` must latch
   nothing. Tests:
   - `test_importing_the_exit_rules_latched_the_commission_before_dotenv`
   - `test_a_nan_commission_stopped_the_bot_from_importing`

   Re-run the verifier's whole-process switch-off probe (a scratch cwd whose `.env` sets
   `TBOT_COMMISSION_PER_CONTRACT=0.65`) and report base against head.
3. **n1.** With `sellable` None, TREND is **withheld**, never priced at the mid. Unknown is not zero. Test:
   `test_the_trend_exit_priced_the_sale_at_a_mid_nobody_bid`.
4. **n2.** The trade date comes from the caller, as the Eastern `market_date`, never `dt.date.today()`. Test:
   `test_the_trend_fee_used_the_host_date_not_the_market_date`.
5. **n3.** `TrendVerdict` refuses a naive `bar_ts` at construction, with a documented `ValueError` that G-C guards.
   Test: `test_a_naive_trend_bar_stamp_raised_inside_should_exit`.
6. **n4.** `update_high_water_mark` does not move on a current reading older than the previous one. Test:
   `test_an_out_of_order_reading_raised_the_high_water_mark`.

Then:
- ruff;
- the full suite, counted from junit;
- the 60,000-input `should_exit` equivalence, 0 mismatches with every switch off;
- the whole-process switch-off probe;
- every mutation re-proven.
