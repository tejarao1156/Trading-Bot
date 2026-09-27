# WB-1 (design G1, the reader): independent verification

Verifier: independent agent. I did not write this code. Date: 2026-09-24.
Commit verified: `acf2ef0` (detached, in an isolated worktree). The fork point is `3da8cfe`. It sits on top of `538f8bd`.
Design: `docs/audit/DESIGN-webull-primary-chain.md`, sections 1, 5, 6/G1 and 9 (plus 10, the published limits).

Where this file is: the harness refused writes to the shared checkout from this isolated agent, so this file is in the
verifier's worktree at `.claude/worktrees/wf_e7bed07f-3e0-10/docs/audit/fix-WB-1-verify.md`. It is untracked and not committed.
Copy it to the main `docs/audit/` if you want it there.

**Verdict: safe_to_merge = true.** Nothing is blocking. Two gaps are non-blocking and must be carried into G2/G4 (see section 7).

---

## 0. What the build changes

Three files, 680 lines added and 16 removed:

- `src/tbot/data/webull_quotes.py`:
  - `armed_for(env)` and `TBOT_WEBULL_CHAIN`
  - `StockPrint`
  - `RATE_LIMIT_HTTP_STATUS = 429`: a 429 opens the breaker at once
  - `breaker_reason()`
  - `list_contracts(underlying, pagination_key)`, which reads one page and never loops
  - `stock_snapshot(symbol)`
  - `ApiClient(..., auto_retry=False)`, pinned
  - one shared `DataClient` built through `_build_data_client`
  - `from_env` now builds the reader when either switch is set
- `tests/test_webull_reader_primary_chain_support.py`: new, 10 tests.
- `tests/test_a_configured_endpoint_is_not_a_dialled_endpoint.py`: the fake `ApiClient` now accepts `auto_retry`. That is 9 lines. This file is outside G1's listed ownership. The change is the minimum needed and no other group lists this file, so there is no disjointness conflict.

`tests/test_webull_quotes.py`, which holds the AST safety tests and the one-reader test, is **unchanged**. It is green.

## 1. Lint and the full suite (run by me)

- `ruff check src tests scripts`: **All checks passed** (rc 0).
- Full suite, `pytest -q -p no:randomly --junitxml`, counted from the XML root rather than the summary line:
  - **tests=5238, failures=0, errors=0, skipped=12**, in 279 s
  - 5238 `<testcase>` elements, 10 of them from the new file
- Import path check: under pytest (`pythonpath = ["src", "."]`) and with `PYTHONPATH=src`, `tbot` resolves to **the worktree's** `src`, not the main checkout's editable install. Checked explicitly, because a bare `python -c "import tbot"` resolves to the main checkout.
- `git merge-tree --write-tree base_tsla acf2ef0` (read only) merges with **no conflicts**. Since the fork point, `base_tsla` changed `app.py` only among the files this group touches or depends on. It still calls `WebullQuotes.from_env(env)` and `.overlays()` and nothing else on the reader. No test added on `base_tsla` defines a fake `ApiClient` that would reject the new `auto_retry` keyword.

## 2. Mutation proof: every test the group added

Method: a script rewrote `webull_quotes.py` to reinstate each defect, ran the named test alone, then restored the file. I checked byte for byte that the file was restored. Baseline and post-restore runs of the file: 10 passed.

| # | defect reinstated | named test | result |
|---|---|---|---|
| 1 | 429 waits for `BREAKER_THRESHOLD` (old rule) | `test_a_rate_limited_venue_was_asked_again_in_the_same_cycle` | FAILS: genuine |
| 2 | any failure opens the breaker at once | `test_an_ordinary_failure_still_waits_for_the_threshold` | FAILS: genuine |
| 3 | `auto_retry` pin removed (SDK default) | `test_the_sdk_retry_policy_would_sleep_inside_the_cycle` | FAILS: genuine |
| 4 | `auto_retry=True` | same | FAILS: genuine |
| 5 | pagination key dropped from the body | `test_the_listing_page_key_was_dropped_so_near_expiries_were_never_listed` | FAILS: genuine |
| 6 | key not threaded back into the request | same | FAILS: genuine |
| 7 | listing failure collapses to `([], None)` ("last page") | `test_a_listing_request_that_raises_returns_none_not_an_empty_page` | FAILS: genuine |
| 8 | breaker guard removed from `list_contracts` | `test_the_listing_breaker_skips_the_request_entirely_once_open` | FAILS: genuine |
| 9 | stock `quote_time` parsed naive | `test_the_stock_print_was_stamped_naive_or_read_as_zero` | FAILS: genuine |
| 10 | absent stock `quote_time` read as a zero epoch | same | FAILS: genuine |
| 11 | missing stock price read as 0.0 | `test_a_stock_snapshot_with_no_readable_price_is_refused_not_zeroed` | FAILS: genuine |
| 12 | `stock_snapshot` re-raises a vendor error | `test_a_stock_snapshot_failure_returns_none_and_never_raises` | FAILS: genuine |
| 13 | the chain switch also adds "quotes" in `armed_for` | `test_arming_the_chain_armed_the_overlay_too` | FAILS: genuine |
| 14 | `from_env` reads `ARM_KEY` only (the pre-change rule) | same | FAILS: genuine |

**All 10 added tests are mutation-proven (10 genuine, 0 decorative).** The fix commit `acf2ef0` rewrote the listing-breaker test to spy on the call. That test now fails with the guard removed (#8), so the decoration its author found is fixed.

Probes for defects that have no dedicated test:

- **Breaker guard removed from `stock_snapshot`: UNGUARDED.** All 10 tests still pass. The protocol says "once the breaker has opened, each [method] returns empty at once without asking", and nothing proves this for `stock_snapshot`. The code is correct today, since I read the guard. Non-blocking.
- `breaker_reason()` returning `None` always: caught (test #1 asserts it).
- By reading: removing `"data"` from `_LISTING_ROW_KEYS` would pass every test, because the listing test wraps rows in `"instruments"`. The **real** sandbox body uses `{"data": [...], "pagination_key": ...}`. The code handles `"data"` (see section 3), but the design said this test would "use the captured page 1 (F7)", and it uses synthetic rows under a different wrapper key. Non-blocking.

## 3. Checked against the real captured sandbox bodies (offline, no network)

Design G1 acceptance asks for "a sandbox probe through the new methods". **I did not dial Webull.** Instead I took the raw bodies from the architect's 2026-09-24 17:03Z sandbox probe (`webull-probe-trading-sandbox-20260924T170330Z.json`, from this session's workflow directory). I served them to `list_contracts` and `stock_snapshot` through fakes.

- `stock_snapshot("TSLA")` gave `StockPrint(price=382.49, bid=382.51, ask=382.58, quote_time=2026-09-24 17:03:26.933+00:00)`. The quote time is aware UTC and equals F5's stamp.
- `list_contracts("TSLA", None)` gave 1000 of 1000 rows and a non-empty `pagination_key`, passed through unchanged. The expiries are `2026-12-18 … 2028-01-21`: exactly F7's five far expiries, with the near ones on later pages. `status`, `strike_price`, `root_symbol=TSLA`, `def_type=STANDARD` and `multiplier` are all present, as §1's filters need.
- SDK signatures in the installed `webull` package match the calls:
  - `Instrument.list_option_contracts(category, …, underlying_symbols, status, …, pagination_key)`
  - `MarketData.get_snapshot(symbols, category, …)`, where a list is joined with commas
  - `DataClient.instrument` and `.market_data`
  - `ServerException.http_status` is set from the integer HTTP status (`core/client.py:357-359`), so the 429 check `getattr(exc, "http_status") == 429` matches what the SDK raises.

**Not verified:** paging live past page 1, and a real 429 from the venue. Both still need the G1 live acceptance probe on the real keys.

## 4. Design conformance, and "switch off means no change"

- Reader protocol (§6): `snapshot`, `list_contracts -> (rows, key|None) | None`, `stock_snapshot -> StockPrint | None`, `breaker_reason -> "<host>: breaker open (Ns)" | None`. All four match. All three readers return at once with no request while the breaker is open. The listing guard is test-proven; the stock guard was checked by reading only (section 2).
- F8: `auto_retry=False` is pinned on the constructor (test-proven).
- §5: `armed_for(env) -> frozenset({"quotes","chain"})` exists in `webull_quotes.py`. `from_env` builds one reader when either switch is set, so both uses share one per-host breaker. Missing DATA credentials are still refused, and the trading pair is never borrowed.
- §10: a 429 opens the breaker at once with no sleep, honoured by not asking. The per-endpoint 60-second rate budget belongs to the builder (G2) and is not in G1's scope.
- **Switch OFF means identical behaviour:**
  - `armed_for({}) == frozenset()` and `from_env({}) is None` (test-asserted, and mutation #14 proves the from_env path).
  - `app.py` is unchanged and still does `measured_quotes = WebullQuotes.from_env(env)`. With both switches unset that is `None`, exactly as before.
  - Neither `.env` nor `~/Library/LaunchAgents/ai.wybe.tbot.plist` contains `TBOT_WEBULL_CHAIN` (I counted with grep and printed no values).
  - Nothing in `src` or `scripts` calls `armed_for`, `list_contracts`, `stock_snapshot` or `breaker_reason` yet. With the switch off, the new code is unreachable from the entry point.

## 5. Call path from `tbot.app:main`, and "DATA keys can never trade"

`main` → `build(env)` → `WebullQuotes.from_env(env)` (the only constructor in `src`, at `app.py:4636`) → `measured_quotes`. Its only use is `measured_quotes.overlays(symbols)` inside `_measure_quotes` (`app.py:4682`). It is never passed to the broker, the router or any order path.

- In `src`, only `app.py` imports `webull_quotes`. Only `broker/webull.py` and `data/webull_quotes.py` import the `webull` SDK.
- `webull_quotes.py` imports only `webull.core.client.ApiClient` and `webull.data.data_client.DataClient`, lazily inside `_build_data_client`. There is no `TradeClient`, no order-method names and no `account_id`. The unchanged AST tests in `tests/test_webull_quotes.py` pass.
- `WEBULL_DATA_APP_KEY` and `WEBULL_DATA_APP_SECRET` are read only in `webull_quotes.py`. The only other place they are named is `app.py:2276`, the prompt-scrub list, which redacts them.
- The two new methods call `DataClient.instrument.list_option_contracts` and `DataClient.market_data.get_snapshot`. Both are read-only market-data operations.

**No path runs from the Webull DATA credentials to any order call.**

## 6. Ledger replay on a one-time copy of the live ledger

- Copied `~/.trading-bot/tbot.sqlite3` **once**. The source was opened as `file:…?mode=ro` (URI form) and written through `sqlite3.backup()` into `<worktree>/.wb1-replay/`. The copy was 148,459,520 bytes. Credential and `TBOT_*` variables were cleared from the process. The worktree has no `.env`, and `build()`'s `load_dotenv()` reads a `.env` relative to the working directory, so no live-venue calls were possible.
- `tbot.app.build(env={"TBOT_SQLITE_PATH": copy, "TBOT_DATA_DIR": copy_dir})`: **OK**. It returned an `Application`, and `close()` ran cleanly.
  - It logged `replayed 48 fills from the ledger: cash $769.64, 1 open`.
  - It logged the same 3 known 2026-09-22 cross-venue refusals that earlier verifiers recorded ("recorded and skipped").
  - It logged `DESK HALTED AT BOOT` (no venue adapter armed against a book holding webull lots). That guard works as designed on an unarmed boot. It is not a crash.
- `storage.trades.rebuild_portfolio(conn, 1000.0)`: **OK**, `cash=769.64`.
  - My first attempt used a bare `sqlite3.connect`, which lacks the project's `Row` factory, and raised `TypeError` in `load_fills`. That was a defect in my test harness, not in WB-1. Rerun through `tbot.storage.db.connect` on the same copy, without a second copy of the ledger, it succeeded.
- Against the running bot, read-only `GET /api/account` returned `cash 769.6350342`. **The replayed book matches the live book to the cent.**
- **Result: ok.** The copy and its siblings (`mirror_queue.db`, `lessons.json`, `trials.json`) were deleted.

## 7. Findings (none blocking)

1. **MEDIUM, carry to G4: arming the chain switch alone also arms the overlay while `app.py` is unchanged.**
   - `from_env` now returns a reader for `{TBOT_WEBULL_CHAIN: …}` alone, which the test asserts. `app.py:4635-4636` uses whatever `from_env` returns as the overlay, without asking `armed_for(env)` for `"quotes"`.
   - So until G4 lands, a host that sets only `TBOT_WEBULL_CHAIN` gets the quotes overlay, which it never asked for. §5 says `TBOT_WEBULL_QUOTES` "arms the overlay only".
   - This is inert today: the switch is unset on this host, and the runbook says to arm only after §7 and G4.
   - **G4 must gate `_measure_quotes` on `"quotes" in armed_for(env)` and add a mutation-proven test for it.**
   - The test named `test_arming_the_chain_armed_the_overlay_too` checks `armed_for` separation, and as a side assertion it checks that a chain-only env builds the shared reader. It does not guard the app-level mistake its name describes.
2. **LOW, test gap:** the `stock_snapshot` breaker guard has no test (the mutant survives). Add a spy test, following the pattern of `test_the_listing_breaker_skips_the_request_entirely_once_open`.
3. **LOW, test fidelity:** the listing test uses an `"instruments"` wrapper, but the real sandbox body uses `"data"`. The code handles both, as I verified against the captured body, but no test pins the real shape. Use the captured page-1 shape, as §6 says.
4. **LOW, cosmetic:** `_record_failure` logs "snapshot failed for N symbol(s)" for listing and stock-print failures too, so the log names the wrong operation.
5. **Pre-existing, not introduced here:** `_when` treats the int `0` as absent but not the string `"0"`, which would become a 1970 stamp. The real stock and option bodies carry `quote_time` as an int, so this does not bite today. `stock_snapshot` now reuses `_when`.
6. **Unverified:** the live G1 acceptance probe (every listing page and a stamped stock print, through the new methods, on the real endpoint). I did not dial Webull. The captured-body replay in section 3 is the evidence offered in its place.

## 8. Hygiene

- The worktree is at `acf2ef0`. Apart from this notes file, `git status --porcelain --ignored` is **empty**: the pytest, ruff and `__pycache__` directories I created were removed, and so were the ledger copy and my scratch scripts.
- No `.env`, plist or launchd change. No branch was moved, merged or pushed. The live bot was touched only by read-only `GET /api/status` and `GET /api/account`.

**safe_to_merge = true.** Suite: 5238 tests, 0 failures, 0 errors, ruff clean. Mutation-proven: 10 of 10 genuine, 0 decorative. Boot and replay on the ledger copy: ok, matching live to the cent. Blocking findings open: 0. Finding 1 is a hard precondition for G4.
