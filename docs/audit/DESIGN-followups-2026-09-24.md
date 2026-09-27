# DESIGN: follow-ups from the WB-2 and WB-4 verifiers and the side findings (2026-09-24, 20:45 ET)

These are small, file-disjoint groups built with the usual stages: tests first, named after the mistake, then two
adversarial reviews, an independent verifier who re-breaks every fix, the full suite, a live-ledger replay, and
one merge at a time. Each file listed below belongs to exactly one group. Nothing here touches a file another
running build owns (REST pass 2 group 1, REST pass 3's 26 groups, exits v2 wave 1, replay harness wave 1).

---

## F1. The test suite can reach paid and live services (side finding `SIDE-tests-load-real-credentials`)

**Measured.** `tests/conftest.py` blanks `TBOT_ALLOW_WEBULL` and some Webull switches, `OPENROUTER_API_KEY` and
the `SUPABASE_*` names. The operator's `.env` also defines `DATABENTO`, `PYTH`, `MARKETDATA_API_TOKEN`,
`TBOT_ALLOW_MARKETDATA`, `TBOT_ALLOW_WEBULL_PAPER`, `TBOT_WEBULL_QUOTES`, `WEBULL_APP_KEY_PAPER`,
`WEBULL_APP_SECRET_PAPER`, `WEBULL_ACCOUNT_ID_PAPER`, `WEBULL_ENDPOINT_PAPER`, `WEBULL_DATA_APP_KEY`,
`WEBULL_DATA_APP_SECRET` and `WEBULL_DATA_ENDPOINT`. Grep finds no blanking of most of these. `build()` calls
`load_dotenv()`, which fills every name that is absent, so a test that builds the app can pick up a real key. That
could spend the Databento budget, call Pyth, or hand real paper keys to code under test.

**Rule.** The suite runs with no real credential, no real endpoint and no arm switch, whatever the host's `.env`
holds. Unknown is not zero: a name is set to the empty string rather than deleted, because `load_dotenv` fills
only absent names (the reason conftest already gives at line 68).

**Build.**
- One autouse fixture blanks every credential, endpoint and arm-switch name the code reads. That covers every
  name above, plus any env name `src/tbot` reads that matches `*_KEY`, `*_SECRET`, `*_TOKEN`, `*_URL`,
  `*_ENDPOINT`, `*_ACCOUNT_ID*` or `TBOT_ALLOW_*`. Derive the list from the source with a scan, not a hand list,
  so a new credential cannot be added without being blanked.
- Keep every existing blanking, and keep its reason.

**Tests, each mutation-proven:**
- `test_a_test_could_spend_the_databento_budget`
- `test_a_test_could_read_the_real_paper_trading_keys`
- `test_a_new_credential_name_was_not_blanked_in_tests`: it fails when `src/tbot` reads a credential-shaped
  env name that the fixture does not blank.
- `test_the_suite_could_write_to_the_production_mirror`, if not already covered by an existing test. Grep first,
  and do not duplicate one.

**Files:** `tests/conftest.py` (plus new test files).

---

## F2. WB-4 and WB-2 verifier follow-ups on the Webull chain path

Sources: `docs/audit/fix-WB-4-verify.md` §6 (N3, N4, N8, N9) and `docs/audit/fix-WB-2-verify.md` §5 (P1, P2).
N1 (off spellings arm the chain) is in exits v2 group EX-E. N2 (dashboard shows the standby switches) and N6
(builder gets the config's band) need `web/`, `app.py` and `config.py`, which REST pass 3 holds, so they come
later.

### F2.1 Warm rows and cached deltas are aged by arrival, and the served age stays the vendor's (WB-2 P1, P2)

**Measured by the WB-2 verifier.** `WARM_MAX_AGE_S = 900` and `DELTA_CACHE_MAX_AGE_S = 600` are measured
against the vendor stamp. On a delayed feed every row arrives 901-915 s old. Result:
- The warm cache is pruned on the cycle it was fetched, so the book is hot rows only.
- GEX is 43% off and the flip is $7.38 off.
- 11 of 350 trade-band contracts are never asked about.
- Hot rows the same age are kept. That asymmetry contradicts the design's own intent (§1: warm rows may be "up
  to 5 minutes older than hot rows").

**Decision (architect, 2026-09-24).**
- **Retention is by arrival.** A warm row stays in the cache while the time since *we fetched it* is at most
  `WARM_MAX_AGE_S`. A cached vendor delta stays while the time since *we fetched it* is at most
  `DELTA_CACHE_MAX_AGE_S`. The constants keep their values.
- **Honesty is by the vendor stamp.** Every served row still carries its true age: the vendor stamp age plus the
  time since arrival. A row is never shown younger than it is, and book-level age accounting is unchanged.
- **Real-time behaviour is unchanged.** On a real-time feed, arrival age and vendor age differ by about the
  fetch latency, so nothing moves. Prove it with a test.
- **Coverage is judged against the tradeable band, not only the selected band.** Add answered ÷ tradeable to
  the coverage figure the builder reports (CLAUDE.md, "rank only what you can buy").

**Tests:**
- `test_a_delayed_feed_pruned_the_warm_sweep_on_the_cycle_it_arrived`
- `test_a_delayed_feed_left_trade_band_contracts_never_asked`
- `test_a_warm_row_was_served_younger_than_its_vendor_stamp`
- `test_a_real_time_feed_changed_behaviour_under_arrival_ageing`
- `test_hot_coverage_counted_selected_not_tradeable`

### F2.2 The scripts still name the old trading variables (WB-4 N3)

- `scripts/webull_preview.py` says "WEBULL_APP_KEY, WEBULL_APP_SECRET and WEBULL_ACCOUNT_ID must all be set".
  It must name the `_PAPER` variables.
- `scripts/compare_webull_chain.py --use-trading-credentials` reads the legacy plain names directly. It must go
  through `webull_credentials()`, the one reader.
- Test: `test_a_script_read_the_legacy_trading_names`, a source scan over `scripts/`.

### F2.3 The unarmed-router test proves its claim vacuously (WB-4 N8)

`test_an_unarmed_host_built_a_router_that_differs_from_today` claims zero `WebullChainBuilder` construction, but
it hands `build` no reader, so nothing could construct one either way. Add a spy with a reader present:
`test_an_unarmed_host_constructed_a_chain_builder_it_never_used`. Mutant A1c must now fail.

### F2.4 An .env name nothing reads (WB-4 N4)

`TBOT_ALLOW_WEBULL_PAPER` is in the operator's `.env` and nothing reads it. The arm switch is `TBOT_ALLOW_WEBULL`,
set in the plist. Say so in `docs/RUNBOOK-enable-webull-data.md`, in the variable table, so the operator does
not believe it matters. Documentation only; do not add a reader.

**Files:** `src/tbot/data/webull_chain.py`, `scripts/webull_preview.py`, `scripts/compare_webull_chain.py`,
`tests/test_webull_chain_wiring.py`, `docs/RUNBOOK-enable-webull-data.md` (plus new test files). **Money path:**
the chain builder prices the trading book, so the verdict is Opus.
