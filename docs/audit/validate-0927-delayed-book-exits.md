# Validation 2026-09-27: delayed-book exits (plan step 53)

Read-only code audit. No repo file other than this one was written. Every
claim below is traced to `file:line`; live API calls are quoted verbatim.
It is Sunday evening ET, market closed since Friday 2026-09-25 16:00 ET, so
no new trading was observed today -- this is a code trace against the
2026-09-25 incident already recorded in
`docs/audit/LIVE-OBSERVATION-2026-09-25-delayed-book-exits.md`.

## 0. The observation being traced

From `docs/audit/LIVE-OBSERVATION-2026-09-25-delayed-book-exits.md`:
BUY 1 TSLA260930P00350000 filled $0.52 against a $0.77 limit (09:56); five
SELL attempts ($0.95..$0.68) cancelled unfilled 09:58-10:15; one SELL
filled $1.02 against an $0.80 limit at 10:15. `/api/freshness` showed
`book_age_s` 922, `book_age_is_measured: false` at 10:14. Net effect on
this one trade: **+$50 gross, no money lost** -- the venue's own matching
protected execution price both times a limit was marketable. The doc's own
conclusion, unchanged by this trace: "On a stop, the same mismatch would
fire on a price that has already recovered, or fail to fire on one that
has already fallen." This audit confirms that claim from the code and adds
the missing piece: there is no bound on either error, by design.

## 1. Exactly which prices `should_exit` compares

`src/tbot/risk/exits.py:1245-1261` (signature) and the call site
`src/tbot/engine.py:2314-2369`.

- **`entry_price = pos.avg_cost`** (`engine.py:2330`) -- the real venue fill
  price, not the bot's limit. `avg_cost` is set/updated only in
  `Portfolio.apply_fill` (`src/tbot/risk/portfolio.py:680-747`) from the
  fill's own `price` field, weighted-averaged against the prior position
  (`portfolio.py:710-711`). Nothing upstream of `should_exit` ever
  substitutes the bot's own limit for this. In the observed trade this is
  $0.52, confirmed by the ledger figures in the observation doc.
- **`mark = marks.get(pos.occ_symbol)`** (`engine.py:2315`). `marks` is
  built once per cycle at `engine.py:962` (`self._safe_marks(result)` ->
  `self.marks()`), immediately after step 1 of `tick()` chooses this
  cycle's chain source (`engine.py:905-921`: `self.fetch_chain(now)` via the
  router, or `self.last_snapshot` when the market is shut / not due). So
  `mark` is the freshmark-corrected mid off **whichever single source won
  this cycle's router selection** -- Webull if armed and it answered,
  Cboe delayed (900s assumed) otherwise. It is never a live tick pulled
  independently of that per-cycle winner.
- **`sellable = sellable_mark(mark, quote)`** (`engine.py:2327`,
  `exits.py:1785-1852`) = `mark - (quote.mid - quote.bid)`, floored at one
  tick. `quote = by_symbol.get(pos.occ_symbol)` (`engine.py:2314`) comes
  from `self._held_quote_map(snapshot, now, remembered=from_memory)`
  (`engine.py:2255`), where `snapshot` is the *same* per-cycle winning
  snapshot passed into `_run_exits` (`engine.py:2226-2227`, called at
  `engine.py:1250`). So the trigger (`mark`), the stop's own basis
  (`sellable`), and the sell order's limit (`exit_limit`, same `quote`,
  `engine.py:2398-2401`) are deliberately one book, one clock
  (`exits.py:1696-1707`, `exits.py:2318-2326`'s own comment on why this
  used to be two clocks and was fixed).
- **TARGET**: `change = (mark - entry_price) / entry_price >= target_fraction`
  (0.50) -- `exits.py:1429-1432`. Measured on `mark`, deliberately not
  `sellable`, because a late target simply keeps running under the other
  guards (`exits.py:1406-1428`).
- **STOP**: `stop_change = (sellable - entry_price) / entry_price`, falling
  back to `change` (the mark) only when `sellable` is unreadable
  (`exits.py:1433-1439`); fires at `<= -stop_fraction` (-0.50)
  (`exits.py:1440-1448`). This is the "bid, not mid" fix documented at
  `exits.py:258-274`.
- **TRAIL / TREND**: both off by default (`ExitRules.trailing_enabled =
  False`, `trend_mode = "off"`; `exits.py:483-488`, `631-639`) and reuse
  the same sellable-first/mark-fallback `fire_price`
  (`exits.py:1450-1578`).

## 2. How `exit_limit` prices the sell

`exits.py:1666-1782`. `printed = round_to_tick(max(quote.bid, MIN_TICK),
"down")`; `base = min(printed, round_to_tick(sellable, "down"))` when
`sellable` is readable, else `base = printed` (`exits.py:1767-1775`) --
the **worse** (lower) of the printed bid and the freshmark-corrected bid,
never the better, on the same book `should_exit` just fired on. If the
venue has declined this exact exit for `unfilled` consecutive cycles
(`self._unfilled_exit_cycles`, `engine.py:2398-2401`), the limit is
lowered by `EXIT_CONCESSION_PER_UNFILLED` (5%) per cycle, capped at
`EXIT_CONCESSION_CAP` (50%), never below one tick (`exits.py:1635-1663`,
`1776-1782`). Reaching the full 50% concession takes 10 consecutive
unfilled cycles (10 minutes at the 60s cadence) -- consistent with the
observed run of 5 cancellations over ~17 minutes before one filled.
`exit_limit` has no freshness check either.

**Live-venue nuance, confirmed by the running bot's own freshness endpoint**
(queried read-only just now, market closed):
```
$ curl -s http://127.0.0.1:8787/api/freshness
... "fill_basis":"webull prices the fill and the simulator is not in the
path, so its worse-of-the-two-marks pessimism does not run: a fill here is
the venue's own price, and nothing in this process makes it more
conservative than the venue does" ...
```
So on the live path, `exit_limit`'s pessimistic pricing only decides
*whether* an order is marketable, not what it fills at if it is: Webull's
own book decides the fill price (which is why both real fills in the
observation landed better than their limits, and why the five sells
between them simply did not fill rather than fill badly).

## 3. What STOP does on a 15-minute-old book, and its bound

**There is no freshness gate anywhere in the firing logic**, and this is a
documented, measured design decision, not an oversight:

- `exits.py:39-84` (module header, "Hardening the exit against a wrong
  mark") records that two candidate defences were built, measured against
  139,000 replayed positions, and **rejected**:
  - Requiring a breach to persist N cycles: every N in 2..4 lost money
    (-$6,598 at N=2 to -$10,390 at N=4) versus firing immediately.
  - Refusing to act on a mark that fails a freshness check: holding instead
    of stopping cost **-$54,470** across the 5,161 positions that would
    have stopped, and the tail got worse, not better (p01 -$202 -> -$210).
  - The conclusion recorded in code: "freshness may add an exit... and
    never take one away."
- `should_exit`'s signature (`exits.py:1245-1261`) takes no age/freshness
  argument at all -- `mark`, `sellable`, `theta`, `trend` only. It cannot
  read `book_age_s` or `age_is_measured` even if it wanted to.
- `exits.py:1477-1486` states the same rule explicitly for TRAIL: "no
  freshness check of any kind... freshness may only ever add an exit,
  never take one away."
- `_run_exits`'s own docstring: **"Close what should be closed. Never
  gated by the entry rules."** (`engine.py:2229`).

Given that, on a 15-minute-old book:

- **A stop CAN fire on a price that has already recovered.** The stale
  mark reads a breach the real price no longer has. This already happened
  once: "on 2026-09-09 a stop fired at a true -33%" against the -50% rule
  (`exits.py:44-45`) -- i.e. the position was cut on a stale reading of a
  loss deeper than the true, already-partly-recovered price.
- **A stop CAN fail to fire promptly on a price that has already fallen
  further.** The stale mark understates the loss until the book catches
  up or a fresher source wins a later cycle; nothing accelerates
  recognition. The companion incident -- "on 2026-09-10 a position sat six
  minutes at a true +32% while the bot showed -2.4%" (`exits.py:45-46`) --
  is the same mechanism on the profit side and shows the size of error
  the same book produces in either direction.
- **Bound: none enforced live.** No code computes "given book_age_s = X,
  the true price could be off by at most Y" and refuses, delays, or
  widens anything on that basis. The only quantification anywhere is the
  offline replay's *aggregate* cost of the two rejected alternatives
  (median $0.25-$2.29 per position, `exits.py:56-63`) and the two named
  historical incidents above -- neither is a per-cycle, per-position bound
  computed from the currently measured staleness. `/api/freshness`
  computes and serves `book_age_s` / `book_age_is_measured` for the
  dashboard (`src/tbot/web/api.py:4550-4560`), but that computation is
  never passed to, or read by, `should_exit`, `exit_limit`, or
  `_run_exits` (checked: no `data_age_s`/`age_is_measured`/`book_age`
  token appears anywhere in `engine.py:2226-2637`, the whole exit stage).

## 4. Is there any guard today on a stale book for exits?

**No**, and this was checked directly, not inferred:

- **R9** (`src/tbot/risk/rules.py:536-585`) is the only quote-freshness
  gate in the tree. It takes an `OrderIntent` and is invoked only from
  `evaluate(intent, ctx)` at `engine.py:1459`, which is inside `tick()`'s
  entry/proposal path (the method spans `engine.py:884-1580`; the entry
  call site at 1459 is well before `_run_exits` is even reached at
  `engine.py:1250`, and `_run_exits` itself, `engine.py:2226-2637`, never
  imports or calls `evaluate`, `r9_quote_freshness`, or `RuleContext`).
  Grepped directly: `evaluate(` appears exactly twice in `engine.py`
  (1459 inside `tick`, and once more inside the same entry-proposal
  region); neither call is inside `_run_exits`.
- **`age_is_measured`** is a real, computed `ChainSnapshot` property
  (`src/tbot/data/chain.py:764-807`) that the exit stage's own `snapshot`
  parameter carries (`engine.py:2226-2227`), but it is read nowhere inside
  that function or inside `should_exit`/`exit_limit`/`sellable_mark`
  (checked by grep over `exits.py` and the `_run_exits` body: zero hits
  for `age_is_measured` or `data_age_s`).
- The one place staleness *is* read for exits is indirect and coarse:
  `_held_quote_map` (`engine.py:4083`) can hand back a quote remembered
  from an older snapshot when the winning source drops a held contract,
  and when it does, `theta` is deliberately withheld (`from_memory` set,
  `engine.py:2366-2367`, tightening the THETA decay guard) -- but this is
  a memory-fallback guard for a *missing quote*, not a freshness guard on
  a *present but stale* one, and it does not touch TARGET/STOP/TRAIL at
  all.

So the answer is unambiguous: today, nothing refuses, delays, or even
labels a TARGET/STOP/TRAIL decision made on a 15-minute-old book. The
absence is deliberate for the *firing* half (Section 3's F11 citation);
it is not deliberate for *labelling* -- nothing in this file argues against
recording provenance, it only argues against gating on it.

## 5. Would arming the Webull chain close this completely?

**No -- it closes the common case, not the fallback case.**

- `docs/audit/DESIGN-webull-primary-chain.md` (architect design, cited
  facts F1-F13) and the observation doc's own remedy note both point at
  the same fix: `TBOT_WEBULL_CHAIN=1`, measured this morning (per the
  observation doc) at a hot-row age p90 of 0.81s. On any cycle Webull
  answers, `_run_exits` receives a snapshot roughly three orders of
  magnitude fresher than the 900s Cboe fallback, which -- given Section 3
  above -- makes the *unbounded* staleness error on that cycle small by
  construction (there being no code bound, a smaller true age is the only
  lever that exists).
- But the design doc is explicit that Webull is **not** guaranteed every
  cycle: "Below 0.90, the builder returns `None` and logs a reason...
  **The router records the failure and asks Cboe.**" (DESIGN doc, "Partial
  failure" section). The same section lists several independent ways a
  cycle can fail this way: hot coverage under 90%, the 6.0s per-cycle
  budget exceeded, an open per-host breaker, or a listing failure with no
  cached listing to fall back to.
- `should_exit`/`exit_limit` do not know, and do not ask, which source won
  a given cycle. Confirmed live just now (market closed, so this reads
  Friday's last book, but the mechanism is visible): `/api/blockers`'s
  `chain_attempts` line shows `webull_chain` itself answering cleanly
  ("383 contracts, 100% two-sided, 34 tradeable... 50.3h old -- past the
  freshness ceiling, not priced from" -- rejected only because the market
  has been shut since Friday, not because Webull failed) alongside
  `cboe_delayed` ("4890 contracts, 97% two-sided... age assumed"). Both
  sources are visibly live options in the router's per-cycle choice; on a
  session day, whichever one is `chain_router`'s pick for that specific
  cycle is what `_run_exits` gets, with no cycle-by-cycle memory of which
  one it was passed on to the exit decision or its log line.
- Conclusion: arming Webull chain (the operator's one `.env` line) removes
  the exposure on the fraction of cycles it answers cleanly -- which per
  this morning's own measurement is the large majority -- but the
  per-cycle Cboe fallback reintroduces **exactly** the 900-second-stale,
  ungated exit decision described in Sections 1-4 on any cycle Webull does
  not answer. That residual is not measured in production today (no
  counter tracks "cycles where the exit stage's snapshot was the Cboe
  fallback while Webull was armed"), so its frequency is UNVERIFIED rather
  than zero.

## 6. Recommendation: the smallest guard, if one is needed

**Do not add a firing gate.** Both obvious guards -- persistence-across-
cycles and refuse-on-staleness -- were already built, measured against
139,000 replayed positions, and rejected in this exact module
(`exits.py:39-84`) at a cost of $6,598-$54,470 depending on variant.
Re-adding either would reopen a decision this repository already paid to
settle, and CLAUDE.md section 5's "nothing adapts below its sample floor" /
"lessons are point-in-time gated" argue for treating that 139,000-position
study as standing evidence, not something a single 2026-09-25 trade (net
+$50, one observation, far below the 30-observation floor per the
observation doc's own caveat) should overturn.

**The smallest guard that helps without touching any firing logic is a
provenance label, not a gate.** `_run_exits` already has `snapshot` in
scope (`engine.py:2226-2227`), and `snapshot.age_is_measured` /
`snapshot.data_age_s` (`chain.py:709-807`) are already computed --
`/api/freshness` serves the identical values today
(`src/tbot/web/api.py:4550-4560`). Attaching that flag (and/or the age in
seconds) to the `ExitDecision.detail` string, or at minimum to the
`_log_exit` line (`engine.py:2819-2844`), for TARGET/STOP/TRAIL fires:

- Never refuses, delays, or resizes anything -- zero behavioural change,
  so none of the $54,470/$6,598-$10,390 measured costs can recur.
- Follows a pattern this exact function already uses: the STOP branch
  already appends provenance to its own detail string when the bid and
  the mark disagree (`exits.py:1443-1447`, "the mark shows {change}").
  Doing the same for book age is the same idea applied to a second,
  currently-invisible axis of provenance.
- Directly serves CLAUDE.md section 5 ("Data provenance travels with
  every result... tiers are never blended", "Periods when the system was
  degraded are excluded"): today a STOP fired off a sub-second Webull book
  and a STOP fired off a 900-second Cboe fallback are byte-for-byte
  indistinguishable in `self.last_exit_look`, the exit log, and (by
  extension) anything the learning/reflection loop reads later. A
  provenance-blind exit log cannot exclude the degraded cycles CLAUDE.md
  says must be excluded, because it cannot tell which cycles were
  degraded.
- Costs one field threaded through an existing call, not new
  computation: the value is already computed for `/api/freshness` every
  cycle regardless.

This is deliberately scoped smaller than "build the Webull-primary
design" (already built, per the observation doc, awaiting only the
operator's `.env` fix) and smaller than any change to `should_exit`'s
comparison logic. It is the one gap this trace found that arming Webull
does not close and that no existing code or design doc currently
addresses: making a stale-book exit decision visible as such, after the
fact, without ever making it slower or more hesitant in the moment.

## Evidence index

- `docs/audit/LIVE-OBSERVATION-2026-09-25-delayed-book-exits.md` -- the
  incident.
- `docs/audit/DESIGN-webull-primary-chain.md` -- Webull-primary design,
  "Partial failure" section (per-cycle fallback to Cboe on low coverage /
  budget / breaker).
- `src/tbot/risk/exits.py:1-85` (module header, F11's rejected defences),
  `:1245-1261` (`should_exit` signature), `:1379-1448` (UNPRICEABLE/
  TARGET/STOP), `:1450-1578` (TRAIL/TREND), `:1666-1782` (`exit_limit`),
  `:1785-1852` (`sellable_mark`).
- `src/tbot/engine.py:884-921` (per-cycle source selection), `:962`
  (`marks`), `:1250` (`_run_exits` call site), `:1459` (`evaluate`/R9,
  entry-only), `:2226-2637` (`_run_exits` body), `:2314-2369` (the
  `should_exit` call), `:2388-2401` (`exit_limit` call and concession
  ladder), `:2819-2844` (`_log_exit`).
- `src/tbot/risk/rules.py:536-585` (`r9_quote_freshness`, entry-only).
- `src/tbot/risk/portfolio.py:680-747` (`avg_cost` from the venue fill).
- `src/tbot/data/chain.py:709-807` (`data_age_s`, `age_is_measured`).
- `src/tbot/web/api.py:4550-4560` (`/api/freshness`'s use of the same
  properties).
- Live read-only queries, 2026-09-27 evening ET (market closed since
  Friday close, values reflect the frozen last session):
  `GET http://127.0.0.1:8787/api/freshness`,
  `GET http://127.0.0.1:8787/api/blockers`,
  `GET http://127.0.0.1:8787/api/health`.

## What this audit did not check (UNVERIFIED)

- The live frequency of Webull-armed cycles falling back to Cboe in
  production (no counter exists for it today; Section 5's gap is
  reasoned from the design doc's stated failure conditions, not measured
  in the field).
- Whether `TBOT_WEBULL_CHAIN` is currently set to `1` in the running
  process's environment -- not checked, per the hard rule against reading
  `.env` outside the bot's own loader; the harness's own statement that
  the Webull DATA reader is unarmed pending the operator's fix was taken
  as given and not independently re-verified.
- Any change to code or tests -- none was made; this is analysis only.
