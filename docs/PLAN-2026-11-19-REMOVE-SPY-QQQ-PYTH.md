# Plan: stop the SPY/QQQ requests and the dead pyth source, then a safe restart (19 Nov 2026)

**Version 7, written 19 Nov 2026, 13:06 ET. READY: review round 6 found nothing blocking.** Its 3 should-fix items and 4 notes are
applied and covered by stand-in tests (21 of 21 pass); they were not reviewed by a further round. Versions: 1 at 11:27, 2 at 11:40,
3 at 12:03, 4 at 12:20, 5 at 12:37, 6 at 12:53. Eight blocking problems were found in rounds 1-5, all in the checks, the plan
text or the script, none in the bot.

**Your words, from the transcript (19 Nov 2026, ET):**
- 11:07:28: "Can you do spy and qqq from this? I don't want that to trade for spy and qqq, right? Add to a plan, remove it. Research and add to a plan."
- 11:18:29: "Can you check if you're doing unwanted hits apart from tsla? Or we are just using tsla, or spy qqq, are we using that as well? If you're using that, can you plan to remove them?"
- 11:24:23: "Can you do a detail the plan on removing these things? Once a plan, and make sure you're 100% sure it's ready to until you're 100% sure. Once done, let me know. We can start removing and do a safe restart."

**Readings, said plainly:** "do spy and qqq" is read as "remove SPY and QQQ". "These things" is read as SPY/QQQ **and**
the dead pyth source (the wasted requests found at 11:19); you did not name pyth. Switching off TSLA's pre-market look
and the record-only `learned_15m` profile until tonight is a side effect of the one-row switch, not your words: you
decide it with your "go".

**Said plainly:** no plan is 100% sure. Ready means: a review round finds nothing blocking (section 8), and every
check has run on the live system or against stand-ins. Phase 1 runs only on your "go", at a verified flat moment.
**Why today and not only tonight:** you asked for a safe restart today. Tonight's restart would carry both changes
anyway; phase 1 stops the requests about 4 hours sooner.

Commands (zsh). A shell variable such as `$S` is not split into words in zsh, and a function does not last between
separate shell calls, so every call starts with `source ~/tbot-wt/s.zsh`, which defines
`s() { ".../.venv/bin/python" "$HOME/tbot-wt/phase1_spy_pyth.py" "$@"; }`; then `s precheck`, `s bgready`, `s bgcheck`, `s dry-row`,
`s go`, `s verify`, `s rollback-row`. Run `s go`, the blue-green check (S3) and the browser check (S6) in the foreground with a
timeout of at least 8 minutes (the longest tool limit is 10). `s precheck` warns from the row marker if a run left the row false.

## 0. Summary

| | SPY/QQQ (N13) | pyth (N14) |
|---|---|---|
| What it is | The record-only MACD/RSI watcher asks Webull for SPY and QQQ 1-minute bars (about 280 + 280 a day) for pretend trades. No order exists for them | A TSLA price source refused (HTTP 403) on every request since 28 Sep 2026: about 200-240 a day |
| Phase 1 (today, no code) | Settings row `macd_rsi_watch_enabled` = false, written by `go` at the flat moment, then a restart | One line `TBOT_STANDBY_PYTH=0` in the repo's `.env` (**your edit**), applied at the same restart |
| Also off until phase 2 merges | TSLA's pre-market look and the record-only `learned_15m` profile (same watcher). Record and display only; their page blocks stop updating, unlabelled (a CLAUDE.md section 7 gap until phase 2) | Nothing |
| Phase 2 (tonight) | Code (evening plan N13, group G-spy) | No code; the `.env` line stays |
| Trading changed? | No: nothing that trades reads the watcher (four rounds checked) | No: pyth gave no reading since 28 Sep |
| Rate limits? | None: 0 HTTP 429 on 17, 18 and 19 Nov | — |

## 1. Facts (confirmed by rounds 1-4)

| # | Fact | Evidence |
|---|---|---|
| F1 | With the row not exactly true, no watcher is built: no SPY/QQQ request | `macd_rsi_watcher.py:103-120`; `app.py:9540-9558` |
| F2 | Read once at boot (the watcher copies the config); a restart is needed | `macd_rsi_watcher.py:136` |
| F3 | No environment pin: `/api/switches` shows the row from "settings table" and `standby_pyth` from "default"; the dry run (12:20) shows `true (settings row) -> false`, no pin note | live |
| F4 | A false row is a standing rollback row: it stays through `config_sync --apply`, the 06:00 restart and tonight's restart, until set to true | `config.py:3111`, `standing_rollback_rows` |
| F5 | `TBOT_STANDBY_PYTH=0`: pyth is never constructed (only construction `app.py:10477`); the boot WARNING says so | `app.py:9186-9198, 10472-10486` |
| F6 | `load_dotenv` runs at boot from the repo; the process environment wins over `.env`; in `.env` the first line of a key wins; `export` or an inline comment breaks the value | `storage/postgres.py:555-573` |
| F7 | The blue-green candidate: the caller's environment, port 8799, its own data copy and lock, `TBOT_DRY_RUN=true` (no entry, no exit), and it stops before any restart. It shares the Webull key, the rate ledger (by design) and Postgres. The copy refuses to run without `--check-only` | `bluegreen_restart.py:73-104`; the copy |
| F8 | The copy `~/tbot-wt/bluegreen_check_keep_log.py` differs in five places: the tracker path, deleting an old kept log at start, refusing without `--check-only`, keeping the candidate log on a pass, two more endpoints | `diff` |
| F9 | The new boot differs from the 06:18 boot by: the pyth WARNING, the watcher line ON → OFF, the drift line, and the first cycle's pyth request lines gone. `verify` prints any other difference as REVIEW for me to read; REVIEW never fails | rounds 3-4 |
| F10 | `kickstart -k` asks for a graceful stop (the current cycle finishes; the old process exits before the new one starts). A stop that takes longer than launchd's exit timeout (default 20 s; the plist is not read) is killed: with a flat book nothing is lost but the cycle's record-only writes, which are idempotent. I start `go` right after a cycle line | log; round 4 |
| F11 | The LLM sidecar reads neither key: no sidecar restart | grep `src/tbot/llm` |
| F12 | No store shows an order still resting at Webull (the ledger records orders when they finish). The cover: `go` records the ledger's order-event and fill counts and the venue's own order count (from a reconcile line no older than 90 s) at the baseline and refuses to restart if any changed or is unknown; the stop is graceful; the boot reconciles with the venue first | rounds 3-4 |

## 2. Phase 1 steps

| # | Who | Step | Pass |
|---|---|---|---|
| S0 | Me, after your "go" | Record the in-session authorisation in `docs/BUILD-STATUS.md`: your words above and your "go" with its time; the scope: this plan, its script and review rounds done in session, **one blue-green candidate process in session (S3)**, one settings row, one `.env` line, one restart while flat, the browser check (S6), the rollback; how each gate is met with no code change (P7 code unchanged since the boot; the 0514e49d join's full suite of this morning; the review rounds; S3; the boot replay line) | the row exists |
| S1 | **You** | **Plug in the charger.** `cd "/Users/tejaraognadra/Documents/GitHub/https:/github.com/tejarao1156/Trading-Bot.git"`, then `cp -p .env .env.bak.20261119-pyth`. Open `.env`, search `TBOT_STANDBY_PYTH`: if a line exists set it to exactly `0`, else add one line exactly `TBOT_STANDBY_PYTH=0` (no `export`, no comment, no second copy). Save; tell me "done" | S3 reads this `.env` |
| S2 | Me | `s dry-row` | `true (settings row) -> false`; no pin (passed at 12:20) |
| S3 | Me, **right before S4** (the candidate log must be under 30 minutes old and newer than `.env`) | `s bgready` (flat book P1a-P1e, window, no test load, code unchanged, no Run Council Now request today), then `TBOT_MACD_RSI_WATCH_ENABLED=false python3 ~/tbot-wt/bluegreen_check_keep_log.py --check-only` (only the watcher switch in the environment, so pyth comes from your `.env`), then `s bgcheck`. Board: start and end time | "BLUE-GREEN PASSED (check only)"; BGCHECK PASS |
| S4 | Me, at the flat moment, right after a cycle line | Board: the restart time. `s go`: precheck P1a-P8 → blue-green log current (B0) → exactly one bot process → baseline (log line, ledger counts, venue count) → row marker, row false → book recheck, counts and venue count unchanged → `launchctl kickstart -k gui/501/ai.wybe.tbot`. Any failure, exception or signal before the kickstart sets the row back to true (three tries); exit **3** means "ROW STILL FALSE: run rollback-row". A kickstart that does not return in 60 s is not undone (the restart may be under way): run `verify`. If the permission check refuses `launchctl`, **you run `s go`** | "GO: restart requested" |
| S5 | Me, 3-10 minutes after | `s verify` (only the new process's lines; needs the kickstart mark from `go`) | VERIFY PASS (V0-V14); the ERROR and REVIEW lines read by me |
| S6 | Me | `python3 ~/tbot-wt/check_v_rows.py v19_browser_run` (it sets the browser guard and the output folder; give it at least 8 minutes) | no RED row, and the "every tab renders" row green (it includes the TSLA MACD/RSI panels); an ORANGE row for "no lot open" or "nothing stale" is normal |
| S7 | Me | Report to you; update this plan, the evening plan and the board | |

**Preconditions in `precheck`:** P1a no open position; P1b `stranded` empty, `committed` 0; P1c no unfinished order
today (Eastern midnight); P1d no "EXIT NOT" or "remainder left working" in 20 minutes; P1e a venue reconcile line no
older than 90 s; P2 inside 09:50-12:55 or 13:05-14:30 ET (12:55-13:05 is the 13:00 browser check); P3 no pytest, load
under 6; P4 mains power; P5 no "HTTP 429" in 20 minutes; P6 cadence ok; P7 HEAD = boot commit 0514e49d, nothing
uncommitted under `src/` or `rules/`; P8 no "webull is not answering" in 10 minutes. `precheck` also warns when a
row marker shows the row set false and neither restored nor followed by a restart.

**Cut-off 14:30.** After it, phase 1 does not run today and the row is not written today. Your `.env` line applies at
tonight's restart, which is intended. Tonight's row rule is in the evening plan (N13).

## 3. Rollback

The restart command is `launchctl kickstart -k gui/501/ai.wybe.tbot` (me; you paste it if the permission check refuses it).

| `verify` result | Meaning | Action |
|---|---|---|
| V0 fails (no new process, or two) | The restart did not happen, or a second bot runs | `pgrep -fl "tbot --serve"`; if the old process still runs, nothing changed: `s rollback-row`, done. If two run, stop and tell you |
| V1 or V12 fails (no status, or under 2 cycles) | The bot is not trading | You run `sed -i '' '/^TBOT_STANDBY_PYTH=0$/d' .env`; I run `s rollback-row`; restart at once (allowed even if not flat: the bot is down). launchd restarts by itself only after a non-zero exit |
| V2 fails (no new-process lines) | The log was not read right | Read the log by hand; no action on the bot until clear |
| V7 fails (a Traceback) or V8 (a boot line missing or doubled) or V9 (ledger replay) | A real fault | `sed` line and `rollback-row`; restart at the next flat moment (or after 16:05 if past the cut-off) |
| V3, V10, V13 or V14 fails | Pyth is still on, or a mark was refused | Fix the `.env` line (or remove it with the `sed` line); applies at the next restart. On V13, also check whether marks are being refused now (`grep -a "the live spot is uncorroborated"` on the new lines) and tell you |
| V4, V5, V6 or V11 fails | The watcher is still on | Harmless (the status quo). Check the row with `s dry-row`; applies at the next restart |
| A lot opens right after the restart and a check fails | — | The same actions, but a restart waits for the next flat moment or 16:05, unless the bot is down |
| No flat moment before 14:30 | — | Nothing to undo (the row is written only in `go`); the `.env` line applies tonight |

The `.env.bak` copy is a last resort: copying it back would undo any other `.env` edit made since.

## 4. Phase 2 (tonight)

Evening plan N13 (group G-spy owns the watcher files and `web/api.py`; G-loop the `app.py` wording; G-page the
`index.html` prose; `config.py` dials stay tonight). **Order at tonight's go-live:** if N13 is merged, run the
blue-green candidate with `TBOT_MACD_RSI_WATCH_ENABLED=true` and prove the TSLA-only watcher sends no SPY/QQQ request,
**then** set the row true, restart, and check `macd_rsi watcher: ON, record only` and no SPY/QQQ file or
`shadow_bars.json` write after the restart. If N13 is not merged, set the row false before the restart and carry N13
into the 20 Nov plan (TSLA's pre-market look then stays off: you are told). On the rollback branch, set the row false
before the fast-forward. **Tomorrow 06:00:** check the morning restart's watcher line.

## 5. Risks

| # | Risk | Answer |
|---|---|---|
| R1 | An `.env` pin outranks the row | None (F3) |
| R2 | An earlier `TBOT_STANDBY_PYTH` line or an inline comment keeps pyth ON | S1 wording; S3 reads your real `.env`; S5 needs the exact WARNING |
| R3 | The candidate is a second process on the Webull key (about 82 s) and mirrors its dry-run rows to Postgres | Accepted on 18 Nov 14:20 and today 06:16; `bgready` needs a flat book, the window and no pending Run Council Now click; `go` rechecks the counts after it |
| R4 | The candidate tests the environment path, the live restart the row path | Both make `watcher_allowed` false; `verify` checks the row path (V4, V6); a miss leaves the watcher on (status quo) |
| R5 | The restart costs about 2 minutes of cycles and disturbs today's measurements | Only at a flat moment inside the windows; times on the board |
| R6 | long_term opens a lot during the recheck-to-stop gap (seen at 12:18:44) | The recheck refuses on any change; the stop is graceful; the boot reconciles |
| R7 | TSLA's pre-market look and learned profile stay off if phase 2 slips | You are told at the "go"; N13 carries into the 20 Nov plan; the 06:00 boot line is checked |
| R8 | Board times from `tlog.py` print one hour late | Times come from `TZ=America/New_York date` |

## 6. Tested (live read-only, and with stand-ins)

| Run (ET) | What | Result |
|---|---|---|
| 12:20 | `dry-row` | `macd_rsi_watch_enabled: true (settings row) -> false`; nothing written; no pin |
| 13:06 | `test_phase1_go.py`, final script | **21 of 21 PASS**: adds round 6's paths: a SIGTERM while `launchctl` runs is NOT undone ("restart may be under way", the kickstart mark written); `launchctl` refused (OSError) restores the row; a kickstart mark that cannot be written after a 0 return says so. Earlier runs: 17, then 19 |
| 12:33:16 | `precheck` | all PASS except **P4: battery** |
| 12:36:51 | `bgready` | PASS: flat book, window, no load, code unchanged, no click |
| 12:33 | `bgcheck` with no candidate log | correctly FAIL closed |
| — | `verify` | runs only after `go`; reviewed in rounds 3-4 |

## 7. Status

| Step | Status | Time (ET) |
|---|---|---|
| v1-v4, rounds 1-4 | 7 blocking found and fixed (all in checks or the script, none in the bot); about 60 should-fix | 11:27-12:37 |
| v5, round 5 | 1 blocking (zsh command text), 4 should-fix | 12:37-12:50 |
| v6 | written; script: the restart flag is set before `launchctl` (a non-timeout error restores the row loudly; the kickstart mark is written first); V11 also watches the SPY/QQQ bar files; 19 tests pass | 12:53 |
| Round 6 | **0 blocking**, 3 should-fix, 4 notes; all applied and tested | 12:53-13:06 |
| v7 | **READY** | 13:06 |
| Ready | **yes, 13:06 ET**: waits for a flat moment, mains power, your `.env` line and your go | |

## 8. Review rounds

Ready when a round of fresh reviewers finds nothing blocking.
