# Release-gate validation — run 2026-09-27 evening ET, session date 2026-09-25

Read-only. `release_gate.py --mode daily --date 2026-09-25 --json <scratch>` run against
the live bot (currently running process, boot **2026-09-27T07:28:34-04:00** per
`lsof -ti tcp:8787` + `ps -o lstart=`). `--date` only feeds gate 6 (the option-book
coverage check for that calendar date's parquet partition); gates 1,3,4,7,8,9,10,11
evaluate the **live process's current state since its last boot**, not "as of Friday."
Exit code 1 (NOT READY, daily mode: only FAIL blocks the exit code).

Full raw script stdout + JSON: `/private/tmp/claude-501/.../scratchpad/release_gate_0925.json`
(scratchpad, not repo — the task said the only repo file I may write is this one).

## Gate-by-gate

| # | name | status | blocks Monday? |
|---|---|---|---|
| 1 | findings closed | **FAIL** | No (see below) |
| 2 | merges proven | PASS | — |
| 3 | book = venue | NOT_CHECKED | No |
| 4 | no crashes | **FAIL** | No — degraded-mode noise, not a crash or money path |
| 5 | real-time data | NOT_CHECKED | N/A (market closed; re-checkable in session) |
| 6 | recording complete (9/25) | **FAIL** | No — retrospective on a closed session, doesn't affect Monday's own recording |
| 7 | version known | **FAIL** | No — cosmetic/observability gap, not a trading-path defect |
| 8 | dashboard truthful | PASS | — |
| 9 | exits protected | NOT_CHECKED (protection switched off) | **Yes, in the sense that no protective stop will be resting Monday** — this is a real risk-posture fact, not a false NOT_CHECKED |
| 10 | no regression vs old | NOT_CHECKED | No — research-adequacy gate (INSUFFICIENT sample, n<30), not a live safety gate |
| 11 | paper only | PASS | — |

**None of the 11 gates has any code-level enforcement over the actual boot.** Confirmed by
`grep -rn "release_gate" src/tbot` → 0 hits. The only thing that boots the bot Monday is
`launchd` job `ai.wybe.tbot.morning-restart` (`launchctl kickstart -k`, `StartCalendarInterval
Hour=6 Minute=0` in *this machine's local zone*, which the plist and TRACKER.md agree is
07:00 ET), and it fires unconditionally — it does not read this script's output. The
"boot-side check" that `docs/audit/PID-end-to-end.md` describes (refuse to arm unless a
PASS evidence file exists for the running SHA) is explicitly listed there as **not yet
built** (row P25/S0), and the source grep confirms it. So the STRICT gate is currently an
**advisory report for a human-triggered restart decision**, not a control that can block
Monday's automatic boot. I'm stating this plainly because the task asks "does it block
trading Monday" per gate, and the honest answer for most of them is "no, nothing here can
block anything automatically" — the real Monday-morning gate that matters is whether a
person holds/reverts the boot, which is outside what this script or I control.

---

## Gate 7 — version known — asked to check specifically

**Still FAILS, same root cause as Friday's 06:21 run.**

Friday (`docs/audit/VERIFY-BY-0930.md` row A8, written from the 06:21 ET run): *"FAIL: ...
#7 no SHA logged (G-S5 pending)."*

Today: `/api/status` and `/api/webull` carry no version/commit/sha field (checked live);
no boot-time log line records one (grepped `logs/tbot.err.log` around every boot marker,
9/22 through 9/27 — none carry a SHA). This matches `docs/audit/BEFORE-AFTER-REPLAY.md`'s
own finding: *"the app never logs its own commit at startup."*

Root cause is unchanged because the fix is unchanged: **G-S5** (`docs/audit/TRACKER.md`
row 43 / `TRACKER-plan.json` id 43: *"SHA in boot lines, heartbeat with venue/level/sha
every cycle, capability_event on change"*) is still status `SCHEDULED` — designed
(`docs/audit/DESIGN-S5-and-venue-2026-09-24.md` exists) but not built. `git log` shows no
commit implementing boot-SHA logging or a heartbeat writer since Friday. This will keep
failing every day until G-S5 actually merges; it is not something that self-resolves with
a restart.

Severity: this is an observability/audit gap (I cannot independently confirm from the
running process alone which commit it is executing), not a trading defect. It does not
move cash or a position.

## Gate 4 — no crashes — asked to check specifically

**Still FAILS, but for a different set of errors than Friday's.**

Friday (VERIFY-BY-0930.md A8/B2): *"#4 2 ERROR lines, the two sandbox read timeouts
(20:54, 02:04), both recovered"* — i.e. exactly 2 unallowlisted lines since that morning's
boot, both `webull is not answering` / sandbox connectivity blips, both self-recovered on
the next cycle. B2 also notes this class runs "about 3 a day since 9/22 (watch item)."

Today, since the current boot (07:28:34 ET 9/27): **39 unexplained ERROR lines** (1
allowlisted "replay skipped 3 cross-venue fill(s)" boot-time line, which fires once per
boot by construction and is separately reconciled — see `BEFORE-AFTER-REPLAY.md`). Of the
39:
- **3 are the same Webull-sandbox-timeout class as Friday** (`ClientException:
  SDK.HttpError ... Max retries exceeded ... /trading/orders/open-orders/list`, at 09:29:34,
  16:28:33, 16:36:42, 17:37:56 ET today — 4 actually, all self-recovered next cycle; same
  known, tracked pattern, not new).
- **36 are new since Friday: a Postgres-mirror connectivity burst**, all logged
  `mirror schema statement failed: ...`, clustered at 2026-09-27 12:32:43–12:32:57 ET (one
  `statement exceeded 10s; connection cut`, then ~34 rapid `sending query failed: could not
  receive data from server: Can't assign requested address` as the mirror module retried
  each pending DDL statement in that drain cycle). `grep` across the whole log shows this
  exact message first appears **2026-09-26 14:03:53 ET** (2 occurrences that day, then the
  9/27 burst) — it did not exist at Friday's 06:21 run, so it is not the same incident and
  not something Friday's report could have anticipated.
- Source: `src/tbot/storage/postgres.py:1019` (`log.error("mirror schema statement
  failed: %s", exc)`), inside `_apply_schema`'s per-statement retry loop.
- This is very plausibly the exact failure mode a related, **already-merged** fix
  anticipated: `docs/audit/TRACKER.md` finding `storage-config-mirror#0` (MONEY severity,
  `LIVE ceab1e327`) is titled *"An established Supabase connection goes silent partway
  through a statement: laptop sleep, Wi-Fi roam, NAT or port exhaustion"* and its fix added
  the client-side `statement_timeout_s` deadline (`postgres.py:592,891-911`) that produces
  the exact `"statement exceeded 10s; connection cut"` wording seen today. So the mirror
  losing its connection and the code detecting and cutting it off (rather than hanging) is
  the fix working as designed, not a new bug — but the underlying network interruption
  itself is new since Friday and unallowlisted, so gate 4 correctly fails on it.
- **This is not a money-path issue.** CLAUDE.md §6: *"Local disk is the primary store.
  Postgres is a mirror. The bot runs indefinitely without it."* No fill, order or ledger
  write depends on Postgres; SQLite (`~/.trading-bot/tbot.sqlite3`) is authoritative. I
  found no trace of a decision, order or cash movement touched by this cluster —
  severity is OPERATIONAL/COSMETIC (reporting-adjacent), not MONEY, per the task's own
  bar ("severity MONEY needs a traced decision that moves cash or position the wrong way").

So: **gate 4's FAIL is real both days, but the specific defect changed** — Friday's was 2
routine, already-watched sandbox timeouts; today's is dominated by a new (since 9/26),
one-off-looking Postgres-mirror network interruption plus the same recurring sandbox-timeout
background rate. Neither is on the allowlist (by design — the allowlist only widens on
purpose, never silently), so gate 4 fails both times for a legitimate, non-fabricated
reason.

---

## Important out-of-scope discovery, reported because it bears directly on "blocks Monday"

The task's own hard-rule preamble states `.env` line 43 (`WEBULL_DATA_ENDPOINT`) "currently
has a trailing space" and is "deliberately unarmed." **I read (never edited) `.env` line 43
and it does not have a trailing space right now**: value length 14 chars, ends `...com`, no
trailing whitespace (checked via Python, without printing the value — CLAUDE.md forbids
treating this as a credential, but I stayed conservative and didn't print it either).
Corroborating, independent log evidence:
- The error `WEBULL_DATA_ENDPOINT is not a hostname -- it contains '#'` last appears in
  `logs/tbot.err.log` at **2026-09-25 07:00:14 ET** (Friday's kickstart boot) and not once
  since, across the 9/26 and 9/27 boots.
- `/api/health` right now carries a live `webull_chain` entry (`status: degraded, critical:
  true`), and the log shows `webull_chain:` cycle lines (hot/warm/tradeable coverage,
  rate-limit, source-health transitions) running continuously since at least
  **2026-09-26 23:31:42 ET** — i.e. over the weekend, well before tonight.
- `TBOT_WEBULL_CHAIN=1` is set in `.env` right now.
- `docs/audit/TRACKER.md` (regenerated by this very run, since gate 1/2 call
  `tracker.py`/`merge_ledger.py`) shows fresh log entries from **tonight, 18:08–18:16 ET**
  — a blue-green check-only dry-run boot of `ee914a5` with the fixed `.env` (PASSED,
  Webull armed), and a plan-status flip of step 48 to RUNNING with the note *".env fixed
  Sun 18:08 ET (bot's own check OK) ... Monday 07:00 ET kickstart arms it"*.

I did not act on any of this (no restart, no `.env` edit, no arming) — it is clearly
someone/something else's work in progress this same evening, visible only because
`release_gate.py` and I both read live, shared state. I'm flagging it because the task's
premise ("Webull DATA reader is deliberately unarmed") does not match what I measured
right now, and because it means Monday's 07:00 kickstart may boot with the Webull
real-time chain armed rather than the delayed Cboe book Friday traded on — which would
change the shape of gate 5 (real-time data) and the delayed-book-exit risk
(`docs/audit/LIVE-OBSERVATION-2026-09-25-delayed-book-exits.md`) discussed for Friday.
This is **UNVERIFIED as a plan**, only the current file/log state is verified; I have not
confirmed anyone will actually keep it armed through Monday's open, and TRACKER.md's own
narrative log is itself something I can't independently attribute to a specific author.

## Other notable, directly-verified facts

- Gate 1's 51 open findings: **0 are MONEY severity** (31 OPERATIONAL, 20 COSMETIC) —
  computed straight from the JSON export's `open_items`, not just read off the printed
  sample of 15.
- Gate 3's "credentials resolve" line is correct, not stale: I re-ran the exact check gate
  3 runs (`webull_credentials(os.environ)` after `load_dotenv()`) directly and got `YES`
  with keys `account_id, app_key, app_secret, endpoint, region`. `webull.py`'s own
  docstring (lines 914-935) confirms it reads **only** the `_PAPER`-suffixed names by
  design (WB-4, merged `bea9100` per `TRACKER-plan.json`). Gate 3 is NOT_CHECKED only
  because it deliberately never drives a live Webull SDK call without a dry-run flag —
  not because credentials fail.
- Gate 9 NOT_CHECKED reason (`protective_orders_enabled` is false) is a real, current
  config fact, not a tooling gap: exits v2's protective stop is still mid-build and "all
  switches OFF until the paper acceptance run" (`TRACKER.md` row 30). Concretely: any
  position opened Monday will have **no resting protective stop at the venue** until that
  switch is turned on. Worth the operator's attention even though it's not this script's
  job to block on it.
- Gate 10's NOT_CHECKED/INSUFFICIENT is genuine, not evasive: `BEFORE-AFTER-REPLAY.md`'s
  own replay tool reports n=23 against a floor of 30, explicit `VERDICT: INSUFFICIENT`.

## Notes on rigor / what I did not verify

- I did not attempt to independently reproduce gates 2 (merge ledger, 180/0 flagged) or 8
  (dashboard truthful, keyword scan) beyond re-running/reading the same tools the script
  ran; both looked internally consistent and I had no specific reason to doubt them, but I
  did not build an independent second check for either — UNVERIFIED beyond what the tool
  itself reports.
- I could not find a saved JSON/report from the actual Friday-morning `release_gate.py`
  run (only the narrative summary in `VERIFY-BY-0930.md` row A8), so the Friday-vs-today
  gate 4/7 comparison above rests on that narrative, which I'm treating as reliable
  primary evidence (it gives specific timestamps and figures) but is not the raw tool
  output.
