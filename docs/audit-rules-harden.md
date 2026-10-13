# AUDIT-RULES-HARDEN -- three latent holes in `risk/rules.py`

Source: the read-only audit of 13 Oct 2026 (AUDIT-RISK-REFUTE; findings C1, C4, C5).
Base: `base_tsla` 527ef28. Files touched: `src/tbot/risk/rules.py` and tests only.
No decision that reaches a trade changed: see "Equivalence" below, which is measured, not argued.

| item | what | status |
|---|---|---|
| C5 | `evaluate()` raised `IndexError` on a leg-less intent at R4 | **built**: R4 refuses, code `R4`, reason stated |
| C4 | R9 passed a NaN age (and an underlying age of `-inf`) | **built, rules side only**: R9 refuses a non-finite age |
| C1 | R9's relative half cannot fire on any intent a producer builds | **not built: needs `research/lab.py`**, which this group may not touch (reasons and the exact follow-up below) |

## C5 -- a leg-less intent raised out of the risk gate

`r4_single_leg_delta` tested `intent.is_spread` (`len(legs) > 1`) and then read
`intent.legs[0]`. An empty `legs` is "not a spread", so it raised. Probed rule by
rule on `replace(single_leg(), legs=[])` at base: R4 raised, R10 refused (`no legs
to evaluate`), every other rule passed, and `evaluate()` raised, which took R10's
own refusal with it. CLAUDE.md section 6: a cycle never raises.

Fix: R4 returns `Verdict.fail("R4", "no legs: the delta band cannot be read from an order
that names no contract")`. No new code: `R4` is a code the refusals panel already
groups (`/api/refusals` reads `rejection.rule_code`, and the plain name comes from the
rule function's own name in `RULES`), and the verdict text is not parsed anywhere
(grepped `src/tbot`: only `record_rejection(rule_code=v.rule, detail=v.detail)` reads
it). Reachable today: no (every producer builds one `Leg(quote, Side.BUY)`).

Test: `tests/test_a_legless_intent_raised_out_of_the_risk_gate.py` (also a structural
parametrised test that no rule in `RULES` raises on a leg-less intent, so a rule added
later inherits the guarantee or fails by name).

## C4 -- R9 passed a NaN age

Every ordered comparison against NaN is False, so `quote_age_s=nan` or
`underlying_age_s=nan` walked through both halves and `R9` passed. `underlying_age_s =
-inf` made the lag `-inf` and passed the same way. CLAUDE.md section 2: unknown is not
zero.

Fix: after the two existing tests, a non-finite `quote_age_s` or `underlying_age_s` is
refused with the number in the reason. The new test runs AFTER the two old ones on
purpose, so an intent they already refused (`+inf` among them) keeps the exact reason it
had, byte for byte.

**The upstream half remains, and it is another group's file.** `ChainSnapshot.data_age_s`
(`src/tbot/data/chain.py`, about line 743, DATA-AGE-BAND) is `max(0.0, age)`, which
returns 0.0 when `age` is NaN (`max` keeps its first argument when `nan > 0.0` is False),
and `webull_chain.py` (about line 1546-1548) takes `statistics.median(declared) * 60.0`
over `delay_minutes` from `_f`, which has no `isfinite`. So a NaN declared delay becomes
a fresh-looking 0.0 BEFORE it reaches R9, and this guard never sees it. What this closes
is the producer that hands the rule a NaN directly and any future one. Needs both a
NaN delay AND no quotable hot row carrying a `quote_time`; neither has been seen.

Test: `tests/test_r9_passed_a_nan_age.py`.

## C1 -- not built, and why

### The semantics, derived

* **Docstring.** The relative half is "the underlying's, against
  `max_underlying_staleness_s` ... the mixed-sources check -- a spot from one instant
  pricing a book from another", and its failure message is "the spot is Ns older than the
  book it prices". The case it exists for (Nasdaq priced off a five-minute bar close up to
  eight minutes OLDER than its quotes) is directional: spot older than book. The title
  sentence ("inputs that disagree about when they are from") is symmetric in words.
* **Callers.** Every producer of a live intent supplies the book's own declared age as the
  spot's age and the per-contract worse-of as the row's:

  | site | `quote_age_s` | `underlying_age_s` |
  |---|---|---|
  | `app.py:4463-4464` (opening drive) | `snapshot.quote_age_for(quote)` | `underlying_age_s(...)` = `snapshot.data_age_s` (`app.py:3907`) |
  | `app.py:5715-5716` (news path) | same | same |
  | `compute/signal_desk.py:438,444` | same | `snapshot.data_age_s` |
  | `research/lab.py:2925` (lab entries) | `view.snapshot.quote_age_for(quote)` | **not passed: the dataclass default 0.0** |
  | `research/intraday_exit_replay.py:1158-1159` | 0.0 | 0.0 (the recording's own minute) |

  `quote_age_for` never returns less than `data_age_s`, so `lag = underlying - quote <= 0`
  for every live intent: the half cannot fire (pinned on purpose by
  `test_the_measured_age_cannot_loosen_r9s_relative_lag_half`).
* **The note.** `abs(lag)` "would have refused ~nothing since 7 Oct"; the hole matters only
  if the vendor again stamps liquid rows minutes behind the book (8-12% of liquid
  traded-band rows 28 Sep - 5 Oct, 0 on 7, 8, 9 Oct, 1 of 51,038 on 13 Oct; the 72 live
  entries matchable to a snapshot carried rows at most 13.3 s old).

So "mean what the docstring says" has two defensible readings, and the one-signed one is
what the code, its message and its authors' tests say. The symmetric one is a **policy
change**: it lowers how old a row may be beside a fresh spot from `max_chain_staleness_s`
(300 s live) to `max_underlying_staleness_s` (120 s live).

### Why it cannot be done inside `rules.py`

The brief's conditions: a negative lag never passes what the absolute half refuses (true
today, the absolute half is evaluated and refuses regardless of the lag's sign, and the
differential pins it), and the change never refuses what passes today at the live values.
A symmetric half does refuse intents that pass today -- that is the whole of the change --
and, more importantly, it refuses ones a producer never meant it to:

* **The lab.** `research/lab.py:2916-2925` builds its entry intents with
  `quote_age_s=quote_age_for(quote)` and leaves `underlying_age_s` at the dataclass's
  0.0, which is not a measurement (CLAUDE.md section 2, in the other direction: an unknown
  spot age read as "zero seconds old"). Its lag is `-quote_age`. A symmetric half would
  refuse every lab entry on a row older than 120 s, whatever the spot's age was.
* **By execution**, in an instrumented COPY of the tree (the worktree was not touched):
  `tests/test_strategy_lab.py::test_the_repricer_is_never_handed_the_books_own_spot`
  reaches R9 nine times through `lab.py` on `_stale_book` (a `nasdaq_chain` book struck
  900 s before ingest, i.e. `data_age_s` 900) with `quote_age_s=900.0`,
  `underlying_age_s=0.0` (the unset default), limits 120 / 1200: lag -900 each time. All
  nine pass today and all nine would be refused (the follow-up's lab one-liner below is
  what keeps them passing). The lab runs on the live snapshot in the live
  process and on recorded books in replay, and its premise is that "the difference
  between a book and the bot has to be the strategy, not the plumbing".
* **The candidate, run on the copy.** With the symmetric half applied and `lab.py`
  UNCHANGED, over the 32 test files that touch the lab, the signal desk, the rule engine
  or R9 (638 tests): `test_the_repricer_is_never_handed_the_books_own_spot` FAILS on its
  first assertion ("the fixture cannot show a refusal if it never buys anything": the lab
  book that bought on the 900 s book no longer does), the differential's 1,000-triple test
  fails as designed (101 triples), and one test unrelated to R9 failed only because the
  fresh copy had no `__pycache__` (it asserts an import does no I/O and the child
  interpreter wrote a .pyc). With the lab one-liner added, 8 of those files (301 tests:
  the rule tests, the staleness tests, both lab files, both signal-desk files and the new
  ones) pass except the same differential test. Not run with the one-liner: the other
  lab files.
* There is no `rules.py`-only discriminator: `underlying_age_s == 0.0` is also what a
  genuinely fresh book carries (and is the audit's own probe, "row 299 / spot 0"), and
  keying on `intent.meta` would be a hidden coupling worse than the hole.

The instruction was to stop if one of the three needs a file outside `rules.py`. This is
that case: **`src/tbot/research/lab.py`** (one argument), and, for the durable fix,
**`src/tbot/risk/order.py`** (`underlying_age_s: float | None = None`, so that "not
supplied" and "zero" are different facts).

### The follow-up, ready to apply

1. `research/lab.py`: pass `underlying_age_s=view.snapshot.data_age_s` at the entry
   `OrderIntent` (the same value `signal_desk` passes).
2. `risk/rules.py` R9, after the finiteness test (so NaN is refused first):

   ```python
   if -lag > max_lag:       # the row older than the spot by more than the limit
       return Verdict.fail(
           "R9", f"the quote is {-lag:.0f}s older than the spot it is priced "
                 f"against, limit {max_lag}s")
   ```
3. Tests: `test_the_measured_age_cannot_loosen_r9s_relative_lag_half` must be rewritten
   (its premise, "a lag that is never positive cannot exceed a positive limit", stops being
   the whole story: assert instead that only an UNSTAMPED or old-stamped row can move);
   `tests/test_the_r9_hardening_changed_a_decision_on_a_finite_age.py` becomes the guard
   that the negative band is the ONLY region that moved (its triple and recorded
   assertions then relax exactly there); the comment at `app.py:4453-4463` (another
   group's file) is rewritten.
4. Decide first whether the 300 s to 120 s tightening for a stamped row beside a fresh spot
   is wanted. The measured effect today is nil; the protection is against the vendor
   mis-stamping liquid rows again.

What the candidate does, measured on the repo's own recorded entry series (2,991
observations of the 14 explained entries): **0** observations would move. On 1,000 seeded
random triples: of 235 with a negative lag the absolute half passes, 101 would be newly
refused (by construction, the region the change is about).

## Equivalence (what "no decision changed" rests on)

* **Recorded intents.** Every observation of
  `tests/fixtures/entry_arms_fourteen_entries.json.gz` (2,991, a real Webull book 28 Sep -
  1 Oct 2026) was turned into an `OrderIntent` and run through the FULL `evaluate()` of the
  base module (`git show 527ef28:src/tbot/risk/rules.py`) and of the worktree: **0 of 2,991
  verdict lists differ** (every rule's `(rule, passed, detail)`).
  Refusals present in that set, so the equality is not over passes only: R6 633, R4 354,
  R3 105, R9 11, R13 11, R2 1, R16 1.
* **1,000 seeded random** `(row age, spot age, max_underlying_staleness_s,
  max_chain_staleness_s)` triples through R9: **0 differ** in `(passed, detail)`.
  Regions: lag >= 0: 536; lag < 0 with the absolute half already refusing: 229; lag < 0
  with the absolute half passing: 235. Committed as
  `test_the_r9_hardening_changed_a_decision_on_a_finite_age` against a frozen copy of the
  base rule's arithmetic (so a later edit is compared with the past, not with itself).
* **R4**: every delta in -1.000..1.000 step 0.001 reads as the old band test did.

## Mutation proof

Each defect reinstated in `rules.py`, the three new test files (43 tests) run, file
restored byte-identical (sha256 checked after every run). 13 of 13 killed:

| mutant | red |
|---|---|
| C4-a finiteness test deleted | 7 |
| C4-b only the quote's age tested | 4 |
| C4-c only the spot's age tested | 3 |
| C4-d `isnan` instead of `isfinite` (`-inf` passes) | 1 |
| C4-e finiteness test moved BEFORE the two old halves (their texts change) | 6 |
| C5-a R4 leg-less guard deleted | 5 |
| C5-b R4 passes a leg-less intent | 2 |
| C5-c R4 refuses under another rule's code | 2 |
| C5-d R4 refuses with an empty reason | 1 |
| D-a relative half `>=` instead of `>` | 1 |
| D-b relative half made symmetric (`abs(lag)`) -- the C1 candidate | 5 |
| D-c absolute half loosened to 1.1x | 5 |
| D-d absolute half skipped when the spot is fresher (the hole as the brief states it) | 7 |

D-b is the one that matters for the follow-up: the differential refuses to let the
negative band move without a deliberate edit to it.

## Not verified

* Live behaviour: nothing was run against the live bot, a port or `~/.trading-bot`.
* The upstream NaN-to-0.0 mapping in `chain.py`/`webull_chain.py` (another group's).
* The full suite (not run, by instruction). The walk-the-tree and rules-importing tests
  were run in one job; counts are in the hand-off report.
