# An unstamped option row is aged over its own band, on an entry only (13 Oct 2026, DATA-AGE-BAND)

**The ruling, first.** The band reading below is the ENTRY reading. An unstamped row that feeds
a SELL (the trail's `quote_age_s`, the quick-profit bid gate, the stop and target marks, the
replay that mirrors the live ladder) keeps the WHOLE book's oldest stamp, which is what F1
shipped: CLAUDE.md section 4 has the quick-profit tier selling only off a fresh, printed bid,
and section 2 has an unknown take the conservative reading; the band reading of a held row is
an age inferred from its neighbours. `quote_age_for(..., unstamped_scope="band"|"whole_book")`
is keyword-only, default `"band"`; `engine.py` (`Engine._run_exits`) and `research/lab.py`
(`StrategyLab._run_exits`) pass `"whole_book"`, and the caller table with the decision each
feeds is in the handoff report. `tests/test_an_exit_was_aged_over_the_neighbours_of_an_unstamped_row.py`
scans `src/`, `scripts/` and `research/` and fails the build on an unclassified caller, an
exit-side read of the band, an alias, or a deleted site. A value that is neither scope reads
the whole book and never raises.

**What was wrong.** DATA-AGE F1 aged an option row the vendor answered without a `quote_time`
at the oldest stamp over the WHOLE book, warm wings included (kept up to `WARM_MAX_AGE_S`
900 s, against R9's 300 s entry limit on the Webull path). The DATA-AGE verifier measured it
(`docs/audit/fix-DATA-AGE-verify.md` 3.1 and decision 4.1): such a row would be refused on
**92.0%** of 2,688 recorded in-session snapshots against **0.15%** if aged at the oldest HOT
stamp, and the 30 s trail gate would freeze an unstamped held row on 99.5% against 12.8%. It
is unreachable on the record (0 unstamped rows in 1,615,988), conservative, and was accepted
as built and filed as a follow-up. It is the mistake `assess_data` already fixed for the
data score (G3): a warm wing nobody can buy aged the book.

**What it is now, on an entry (the default scope).** `ChainSnapshot.quote_age_for` ages an
unstamped row on a self-stamping book (`age_basis` set; Webull only) at the oldest stamp among
the STAMPED rows inside ITS OWN tradeable band, never fresher than that stamp, still worse-of
with the book's age, finite.
The band is `tbot.compute.confidence.TradeableBand`, the object `assess_data` scores over and
the funnel, the drive and R4 read the same config keys for (`single_leg_delta_min`/`max`,
`TENOR_FLOOR_DTE` 1, `max_dte`), applied on `market_date(snapshot_ts)` (Eastern). A row with
no usable delta or tenor (NaN, the zero a failed solve writes, outside the windows), a market
date that cannot be established, or a band holding no stamped row, reads the WHOLE book's
oldest stamp, which is what F1 read: an unknown is never fresher than the oldest known. A book
with no unstamped row never reaches the branch (`tests/test_an_unstamped_row_was_aged_at_a_wing_it_does_not_trade_beside.py`
pins that on 40 seeded books and on the recorded 4,720-row chain). The change can only move
an unstamped row, and only DOWN from the F1 reading, never below the book's own age.

**Open, named so they are not rediscovered.**

* The four ENTRY callers (`app.py` twice, `signal_desk.py`, `research/lab.py` `_run_entries`)
  pass no band, so the shipped configuration (`confidence.DEFAULT_BAND`, read at call time) is
  used, not an operator's tuned `single_leg_delta_min`/`max`/`max_dte`. The keyword `band=`
  exists and is tested. Against a tuned band that is NARROWER than the default the reading
  stays conservative (the default band's oldest stamp is at least the tuned band's). Against
  one that is WIDER, a row outside the default reads the whole book (conservative) but a row
  inside both reads the default band's oldest stamp, which omits rows only the wider band
  holds, so it can read fresher than its own band's; how much was not measured. Threading
  `TradeableBand.from_config(config)` through those four sites is a one-line change each, in
  files this group did not own. The exit callers are unaffected: they read the whole book.
* Two docstrings still say "the book's oldest stamp" for an unstamped row: `risk/rules.py`
  `r9_quote_freshness` ("where `quote_age_s` comes from") and `data/webull_chain.py`
  `_usable_stamp`. Comment-only; left alone to keep this group file-disjoint.
* The 92.0% / 0.15% figures are the verifier's, with "hot" approximated as |delta| 0.06-0.70,
  `dte <= 45`; they were not re-measured on this exact band, and the equivalence check of the
  change on recorded sessions of the real option book was NOT run by the builder (the
  permission system denied the read; see the handoff report for the script).
