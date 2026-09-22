# Pre-mortem raw findings — Wed 2026-09-23 open

85 agents, 0 errors. 27 distinct findings. Severity is the AUTHOR's claim; see the curated report for what survived my own checks.

## [MONEY] Four contracts of uncovered standing SELL are resting at Webull right now and will still be there at 09:30 tomorrow

**Confidence:** likely

**What happens tomorrow:** Three STOP_LOSS_LIMIT SELL orders rest at Webull against contracts the account is flat in: 2ed13b15…=TSLA260925C00402500 x1 stop 0.43 limit 0.38; ec2fb9bc…=TSLA260925C00400000 x2 stop 0.52 limit 0.46; 8eba7630…=TSLA260925C00397500 x1 stop 0.56 limit 0.49. Four contracts. The bot sold every underlying long at Webull today 13:28–13:52 ET and did not release any of the three. Tomorrow's theta almost certainly takes the marks through those stops — today these same three contracts lost 63% / 59% / 67% of premium in 10.1 / 9.4 / 8.4 trading hours, and their last real Webull sells were 0.60, 0.78/0.76, 0.99/0.98/0.93. When a stop triggers with no long behind it the account opens a short call at the venue, expiring 2026-09-25, with the book flat and nothing watching it. The code's own release interlock (engine.py:3077) is inert because `_protective_venue()` (engine.py:2479) returns None while `protective_orders_enabled` is False — turning the switch off disarms the RELEASE as well as the placement, and the orders were placed on 2026-09-21 when it was on. The design's assumption that this is self-limiting is empirically false on this venue: the placement log says "DAY so it dies at the close", and these were sent 2026-09-21 11:40:15–11:40:16 ET and are still working after a full session close.

**Evidence:** logs/tbot.err.log 2026-09-22 15:56:16 ET (latest cycle): three "webull reports a resting STOP_LOSS_LIMIT under <coid> with a stop of 0.43/0.52/0.56" lines. Placement: same log 2026-09-21 11:40:15–11:40:16 ET "webull: a standing sell was sent for 2ed13b15… -- 1 contracts, stop 0.43, limit 0.38, DAY so it dies at the close" (and …ec2fb9bc 2 contracts, …8eba7630 1 contract). Longs gone: read-only join on a copy of ~/.trading-bot/tbot.sqlite3 (`mode=ro`) — fill x option_contract nets +1/-1, +1+1/-1-1, +1+1+1/-1-1-1 for the three symbols, all sells venue='webull', 2026-09-22T17:28–17:52Z. `curl 127.0.0.1:8787/api/webull` → "positions":[],"stranded":[]; /api/account → open_positions 0. Sold out from under them, in the log, same minute: 13:28:15 three "resting STOP_LOSS_LIMIT" lines, 13:28:16–13:28:20 "exit: TSLA260925C00402500/400000/397500 theta … [closed] @webull", 13:29:15 all three still resting. Code: engine.py:2479 `if not bool(self.config.get(PROTECTIVE_ORDERS_KEY, False)): return None`; engine.py:3077 `broker = self._protective_venue()` then `if broker is None: return None`; ~/.trading-bot/config_cache.json `protective_orders_enabled = False`.

**Who would notice:** Nobody, until someone opens the Webull app. /api/protection reports rows:[] and unheld:[] (see the next finding), /api/webull reports stranded:[] because the book is flat, and there is no notification path in src/. It has already run unseen for 2h28m since the longs were sold, and would run all of tomorrow's session.

---

## [MONEY] If one of those stops fills, the fill can never enter the book — and it re-alarms every 60s for the rest of the session

**Confidence:** likely

**What happens tomorrow:** Reconcile discovers the filled SELL, `Engine._book_discovered` calls `_unbookable`, and engine.py:1567–1574 refuses it: "reports a SELL of N … and this book holds 0. It is NOT booked and it is NOT dropped". Because nothing is booked, `_unbooked_deltas` never collides, so the same refusal fires on every subsequent cycle — a cycle error and a rejection row once a minute for the rest of the session. That is the exact shape of the alarm today's ghost fix removed (webull.py `_settle_unsettled`), arriving through a different door. Meanwhile the short option exists at the venue and in no book: `_check_venue_interlock` iterates `portfolio.open_positions`, which does not contain it; `stranded_book` reads open lots, which does not contain it; every risk cap sizes off a book that is short 1–4 contracts it does not know about. TSLA is $379.88; the strikes are 397.5–402.5 expiring Friday 2026-09-25, so a 4.6% rally in three sessions turns an unnoticed short into assignment.

**Evidence:** src/tbot/engine.py:1567-1574 (`_unbookable`, the `held <= 0` branch) and engine.py:1440-1456 (`_book_discovered` → `_unbooked_deltas` → `refusals` → `continue`, nothing booked so nothing collides next cycle). `_check_venue_interlock` at src/tbot/engine.py:1815 iterates `self.portfolio.open_positions`. Spot from logs/tbot.err.log 2026-09-22 15:50:07 ET "spot: pyth $379.88 … stockanalysis $380.01".

**Who would notice:** The cycle summary line's error count and /api/blockers would show it every minute; nothing pushes it anywhere. On this repo's own measured precedent (56,669 unread warnings, 347 unread ERROR lines) a once-a-minute line is not a notification. It would run until an operator opened the dashboard or the Webull app.

---

## [MONEY] The exit limit is priced off a 15-minute-old bid, so exits rest above the market and do not fill — 22 consecutive cycles today, and the position sold 5c lower than the one beside it

**Confidence:** certain

**What happens tomorrow:** Every exit the drive takes tomorrow is offered at exit_limit(quote) = min(round_to_tick(printed bid,'down'), round_to_tick(sellable_mark,'down')) (src/tbot/risk/exits.py:745-841, called at src/tbot/engine.py:2097). Both inputs come from the cboe_delayed book, whose measured data_age_s was 923.6s on the 19:49Z snapshot, and the only correction applied is delta x spot-move — it does not correct the option's own bid drift or the (mid - bid) term, which is itself 15 minutes old. When the contract's live bid has fallen inside that window the limit sits above it, the order rests, _cancel_remainder kills it, and the same thing happens sixty seconds later. Today that ran for 22 consecutive cycles on TSLA260925C00397500: at 13:29:09 ET one lot filled at 0.98, at 13:30:09 the sibling lot was offered at 1.03, then 1.04, 1.04, 1.14, 1.08, 1.07, 1.07, 1.11, 1.08, 1.09, 1.09, 1.00, 1.02, 0.99, 0.99, 0.98, 0.98, 0.99, 0.99, 0.97, 0.97, 0.95 — all cancelled unfilled — and it finally filled at 0.93 at 13:52:14. $5.00 a contract, 5.1% of premium, on a position the rules had already decided to be out of at 'decay has taken 70% of the premium'. The direction is not symmetric: the limit is too high exactly when the contract is falling, which is exactly when a stop fires. Tomorrow the drive can open up to 8 lots; every one of them exits through this path.

**Evidence:** sqlite order_events, 2026-09-22T17:30:09Z..17:52:14Z: 22 rows event_type='cancelled' then one 'filled' at limit_price 0.93, all meta.reason='theta', venue='webull'. logs/tbot.err.log 13:32:23-13:51:26 ET: 'EXIT NOT FILLING: TSLA260925C00397500 has had an exit order placed and cancelled unfilled on 22 consecutive cycles ... it is still open and still at risk' (20 lines). Corroboration in the same log on earlier sessions: six consecutive unfilled STOP exits on TSLA260916C00372500 at 10:51:29-10:58:35 ET while the loss deepened from -55% to -63% ('[did not fill; cancelled] @webull'), and an unfilled SESSION_END flatten on TSLA260921P00352500 at 15:40:44 ET — that last one is the mechanism by which lots get carried overnight, which is how 2026-09-21's six calls became today's $61 write-off. Mechanism confirmed at src/tbot/risk/exits.py:832-841 and the stale-book age at ~/.trading-bot/parquet/option_book/date=2026-09-22/ snapshot cboe_delayed@2026-09-22T19:49:43+00:00, data_age_s=923.57.

**Who would notice:** Nobody until someone reads the log or /api/blockers. The WARNING exists ('EXIT NOT FILLING', engine.py exit_findings()) but there is no notification path anywhere in src/ — grep for notify/webhook/smtp/slack/telegram over src/ returns only incidental word matches in engine.py and opening_drive.py. Today's 22-minute episode ran unattended and unremarked; a stop that cannot fill on a falling contract could run the whole session the same way.

---

## [MONEY] A SIGTERM exits the service with status 0, and the plist's KeepAlive will not restart it — with no standing sell at the venue, anything open is then unmanaged until 07:00 ET the next day

**Confidence:** likely

**What happens tomorrow:** `_serve` runs uvicorn in the foreground; uvicorn 0.53.0 installs its own SIGINT/SIGTERM handlers (the engine's are installed only on the main thread, and in `--serve` the loop is a worker — app.py:936-938 guard), shuts down gracefully, and `uvicorn.run` returns normally because `server.started` is true (.venv/…/uvicorn/main.py: the trailing `sys.exit(STARTUP_FAILURE)` is skipped). `_serve` returns, app.py:4885 `return 0`, process exits 0. The plist has `KeepAlive{SuccessfulExit=false}`, which by launchd.plist(5) restarts the job only on a NON-zero exit — so launchd does nothing. The next thing that starts the bot is the 06:00-local (07:00 ET) `ai.wybe.tbot.morning-restart` kickstart. If this lands at 09:31 ET tomorrow with a position open, that position sits at Webull for ~21 hours with nothing watching it: `/api/protection` reports `armed: false`, and `Engine._protective_venue` returns None at engine.py:2479 while `protective_orders_enabled` is off, so no STOP_LOSS_LIMIT is ever resting to close it. Exits are in-memory rules evaluated once a cycle by a process that is no longer running.

**Evidence:** src/tbot/app.py:4883-4885 (`_serve(...)` then `return 0`); src/tbot/app.py:5010 (`uvicorn.run(...)` is the last statement of `_serve`); ~/Library/LaunchAgents/ai.wybe.tbot.plist `<key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>`; `launchctl list | grep tbot` → `15486	0	ai.wybe.tbot` (last exit status 0); src/tbot/engine.py:2479 `if not bool(self.config.get(PROTECTIVE_ORDERS_KEY, False)): return None`; curl 127.0.0.1:8787/api/protection → `"armed": false`, headline "The standing sell is SWITCHED OFF … if this process stops, nothing closes a position"; src/tbot/app.py:936-938 (signal handlers installed only on the main thread)

**Who would notice:** Nobody, by any automatic route — `grep -rniI` over src/ for smtp/sendmail/slack/webhook/pushover/twilio/ntfy/telegram/osascript/terminal-notifier returns 0 real hits; there is no outbound alerting code in the repository. The dashboard simply stops answering (connection refused), which looks identical to a closed laptop lid, and the only remote view is an unsupervised quick tunnel (see separate finding). Worst case runs from the moment of the signal to 07:00 ET the next morning — up to ~23 hours, spanning a whole session. This week's yardstick for an unattended venue/book divergence was six contracts and $504.

---

## [OPERATIONAL] The panel written to catch exactly this is dark, and /api/protection currently states something false

**Confidence:** certain

**What happens tomorrow:** /api/protection's `unheld` list exists for precisely the case above — its own comment reads "a position closed by the in-process exit rules while its standing sell is still resting leaves exactly this -- and if it fills, the account is short an option it does not own". It is computed from `state.protection`, which the engine only publishes when `_protective_venue()` is non-None, i.e. when the same switch that was turned off is on. So switching the feature off blinded the detector while the already-placed orders went on working. The endpoint currently asserts, in the operator's own headline, "No protective order has been placed at any venue" — four contracts of standing sell are working at the venue as that sentence is served.

**Evidence:** `curl -s 127.0.0.1:8787/api/protection` → {"armed":false, "rows":[], "unheld":[], "alarms":0, "headline":"The standing sell is SWITCHED OFF (protective_orders_enabled is false). No protective order has been placed at any venue…", "note":"…no order of any type has ever been placed through this adapter."} — against logs/tbot.err.log 2026-09-22 15:56:16 ET showing three resting STOP_LOSS_LIMIT orders. Reader: src/tbot/web/api.py:2806-2816 (`held`/`unheld` loop over `readings`), fed by `state.protection`; writer gate: src/tbot/engine.py:2479.

**Who would notice:** An operator reading the protection panel would be actively misled — it says zero, confidently, with an alarm count of 0. Indefinitely, since the statement is stable and nothing contradicts it on any other surface.

---

## [OPERATIONAL] The new boot guard turns any single transient at boot into a desk that is shut for the whole session and cannot reopen

**Confidence:** certain

**What happens tomorrow:** Merged today and never yet run at a real 09:30. I ran `_desk_broker` against a read-only copy of the live ledger: with a FLAT book it still installs `StrandedBookBroker(venue='webull')` with connected=False, purely because `ledger_venues` says this store's money has been at Webull. Its reason string begins "THIS DESK IS SHUT AND WILL NOT REOPEN BY ITSELF" and that is literally true — there is no adapter in the process to retake the check, so it stays shut until someone restarts it. Any one of the three `_live_broker` None paths at boot (arming absent, a credential missing, adapter construction raising) now costs the entire session rather than degrading. Before today the same conditions produced a SimulatedBroker, which is what made 2026-09-21 so expensive, so this is the deliberate and safer trade — but the failure is now silent-no-trading instead of silent-wrong-trading, and with no notification path the operator sees a dashboard they are not looking at. Mitigating and verified: TBOT_ALLOW_WEBULL=1 is in the launchd plist environment (not just .env) and WEBULL_APP_KEY/_SECRET/_ACCOUNT_ID are all present and non-placeholder, so the 2026-09-21 trigger is closed and the probability tomorrow is low.

**Evidence:** Ran on a `mode=ro` copy: `_desk_broker(pf, allowed=False, traded_at=ledger_venues(conn))` → `BROKER TYPE: StrandedBookBroker venue: webull`, `connected: False`, while `stranded_book(pf)` returned None (flat book) and `rebuild_portfolio` returned 0 open. Code: src/tbot/app.py:455 `_NEVER_RECOVERS`, app.py:790-800 (`_desk_broker`'s three answers), app.py:4608-4612 (the `broker or _live_broker(...) or _desk_broker(...)` chain). `launchctl print gui/501/ai.wybe.tbot` shows TBOT_ALLOW_WEBULL => 1 in the service environment; `ps eww 15486` confirms it on the running process. .env inspection (no secrets printed): WEBULL_APP_KEY len=35, WEBULL_APP_SECRET len=32, WEBULL_ACCOUNT_ID len=26.

**Who would notice:** The venue panel would show the halt and the cycle line would carry VENUE HALTED, but nothing pushes it. Book flat, so no position is at risk — the cost is a whole session of not trading, discovered whenever someone next looks.

---

## [OPERATIONAL] Today is loss-day 1 of 2: one more $100 day tomorrow latches the consecutive-loss halt, which needs a CLI command to lift and tells nobody it fired

**Confidence:** certain

**What happens tomorrow:** losing_streak() reads Portfolio.realised_by_day and counts back from the most recent traded day (src/tbot/risk/losing_streak.py:327-360). 2026-09-22 already qualifies: realised -145.00, fees 0.86, lost 145.86 = 14.59% of the $1,000 float against a 10% threshold, with required=2. If tomorrow's realised loss plus fees reaches $100 the streak breaches, ConsecutiveLossHalt.arm fires, and engine.py:1151-1156 returns before the entry loop on every subsequent cycle — for the rest of the week, since nothing lifts it but `python -m tbot.risk.losing_streak --clear`. Exits keep running (the gate sits after step 5), so this is not a stranded-position risk; it is a silent stop. The bar is reachable: today's four real opening-drive round trips realised -$63.00 in 4 fires, the drive is allowed 8 (opening_drive_max_fires_per_day, config.py:715) across a 09:46-15:30 window, and it fired 6 times on 2026-09-21. Seven fires at today's -$15.75 average is -$110. Worth saying plainly: at least $61.00 of the $145.86 that armed day 1 is the write-off of six cross-venue lots closed at 09:32:41 ET by a simulator, not trading — so the halt would arm on evidence that is 42% bookkeeping.

**Evidence:** GET /api/drawdown -> consecutive_losses: {day_threshold_dollars: 100.0, days: [{day: '2026-09-22', realised: -145.0, friction: 14.5, fees: 0.86, lost: 145.86, fraction: 0.1459}], required: 2, breached: false, latched: false, path: ~/.trading-bot/losing_streak_halt.json}. Composition from GET /api/trades: four venue='webull' round trips closed today for -63.00 gross, six venue='webull->simulator' trips all closed 2026-09-22T09:32:41 for -61.00. Gate ordering: src/tbot/engine.py:1151 (recomputed after exits) and 1154-1156 (early return before entries).

**Who would notice:** No one, until the operator notices there are no trades. The halt is rendered on /api/drawdown and in the cycle errors, and there is no push of any kind. It would run unseen for as long as nobody opens the dashboard — this week that same silence has already cost 4 hours and then 14 hours.

---

## [OPERATIONAL] Nothing at the venue closes a position if the process stops, and the in-memory exits are the ones that do not fill

**Confidence:** certain

**What happens tomorrow:** protective_orders_enabled is false: /api/protection reports armed:false with the headline 'No protective order has been placed at any venue, so if this process stops, nothing closes a position: every exit is a rule this bot evaluates in memory once a cycle.' The launchd plist carries no TBOT_PROTECTIVE_ORDERS_ENABLED and `launchctl getenv` returns empty for it, so the 06:00 CDT (07:00 ET) morning-restart job inherits the same. So tomorrow every lot the drive opens is covered by nothing but a once-a-minute in-memory rule — and finding 1 says that rule's order is the one that rests unfilled. The 15:40 flatten is on the same path, and the log already has it failing to fill once. This is the exact pair that produced 2026-09-21's six carried lots. KeepAlive restarts a crash within 30s, so the realistic exposure is a wedged cycle or a boot loop, not a clean crash.

**Evidence:** GET /api/protection -> {"armed": false, "armed_key": "protective_orders_enabled", "rows": []}. ~/Library/LaunchAgents/ai.wybe.tbot.plist EnvironmentVariables contains only PATH, TBOT_ALLOW_WEBULL, TBOT_DATA_DIR, TBOT_DRY_RUN. `launchctl getenv TBOT_PROTECTIVE_ORDERS_ENABLED` is empty; `ps eww 15486` shows the same three TBOT_ vars. logs/tbot.err.log 15:40:44 ET (earlier session): 'exit: TSLA260921P00352500 session_end: 20 min to close [did not fill; cancelled] @webull'.

**Who would notice:** The dashboard says it in plain language on /api/protection, and nothing else does. A position left open overnight surfaces the next morning as a reconcile finding, which is how today started.

---

## [OPERATIONAL] The consecutive-losing-days halt is one qualifying day from latching permanently, and only a human typing a CLI command lifts it

**Confidence:** certain

**What happens tomorrow:** `/api/drawdown` already shows 2026-09-22 as a qualifying loss day: realised -$145.00, lost $145.86, fraction 0.1459 against a `fraction` threshold of 0.10 and `day_threshold_dollars` 100.0, with `required: 2`. I reproduced the -$145.00 independently by FIFO-walking the `fill` table read-only and skipping the three cross-venue fills exactly as `rebuild_portfolio` does — it matches to the cent, so the number is honest (it is NOT inflated by the phantom simulator sells). If tomorrow also closes out ≥$100 of realised loss, `losing_streak()` returns `breached` and `ConsecutiveLossHalt.arm` writes ~/.trading-bot/losing_streak_halt.json. From that cycle on, `Engine.tick` returns at engine.py:1154 before any entry. It is re-evaluated after the exits (engine.py:1151), so it can arm mid-session. Nothing in a later cycle lifts it — `clear()` is reachable only from `python -m tbot.risk.losing_streak --clear`. Exits keep running, which is correct.

**Evidence:** curl 127.0.0.1:8787/api/drawdown → consecutive_losses `{day_threshold_dollars: 100.0, days: [{day: "2026-09-22", realised: -145.0, lost: 145.86, fraction: 0.1459}], required: 2, breached: false, armed: false}`; src/tbot/risk/losing_streak.py:340-350 (`if candidate.fraction < fraction: break`) and `ConsecutiveLossHalt.arm`/`clear`; src/tbot/engine.py:1151-1156 (halt returns the cycle before entries); independent FIFO recomputation over `fill` joined to `option_contract` (mode=ro) gives 2026-09-22 = -145.00, open lots {} — identical to the live reading; ~/.trading-bot/losing_streak_halt.json does not yet exist

**Who would notice:** Only someone who opens /api/drawdown or reads the cycle line, which would gain the token `LOSING STREAK HALT`. There is no notifier. Historic base rate here is 1 qualifying day in 5 traded days (09-14 -$65, 09-15 -$39, 09-17 -$73, 09-18 +$282, 09-22 -$145), so this is a real but not certain trigger. Once armed it runs indefinitely — Thursday, Friday and every day after — and the operator's experience is a bot that appears healthy at L4, cycles every 60s, and never opens anything.

---

## [OPERATIONAL] Engine._record is the only cycle stage that swallows a failure with no reader — an order placed at Webull whose ledger write fails leaves no trace on any surface, and the log line says "trading unaffected"

**Confidence:** possible

**What happens tomorrow:** Every other stage in `tick` appends to `result.errors` on failure (discovery engine.py:1005, interlock 1826, exits 1060, protection 1097, halts 3292/3352), which is what reaches the rejection table, /api/blockers and /api/refusals. `_record` does not: engine.py:2355-2362 is `try: self.on_order(order) / except Exception: log.exception("order not recorded; trading unaffected")`. On the entry path the order is already submitted to Webull and already applied to the in-memory book (engine.py:1322 submit → 1332 apply_order → 1333 _record), so the position exists at the venue and in memory but not in the ledger. Everything ledger-derived then runs on an incomplete book for the life of the process: /api/pnl, /api/learning, the roundtrip join, the reflection grading, and — the expensive one — `losing_streak()` and the drawdown latch, both of which decide whether the desk may open. `app._on_order` also writes the opening-drive day first, so a failure in that half silently cancels the ledger write behind it.

**Evidence:** src/tbot/engine.py:2355-2362; src/tbot/app.py:4529-4534 (`_on_order` = `_note_opening_drive(...)` then `record_order(conn, order, ...)`); src/tbot/engine.py:1322-1333 (submit → apply_order → _record ordering); contrast src/tbot/engine.py:1005 `result.errors.append(f"discovery: …")` for the stage immediately above it

**Who would notice:** Nobody. It produces exactly one stack trace inside a 60 MB logs/tbot.err.log that already carries 482,180 lines, no cycle-line token, no rejection row, no dashboard change, and an in-memory book that still looks right. It self-heals only at the next restart, when reconcile rediscovers the order as foreign — i.e. up to a full session of risk latches and learning computed off a book missing a trade. Trigger probability is low (the sqlite layer takes a module `_WRITE_LOCK` and sets busy_timeout=5000, and `OpeningDriveLog.save` catches OSError), which is why this is OPERATIONAL rather than MONEY.

---

## [OPERATIONAL] The bot logs three "it is a standing sell, not a foreign order" reassurances every cycle while the venue's open-order book is empty — the line that exists to say a position was not naked overnight cannot tell a working stop from a dead one

**Confidence:** certain

**What happens tomorrow:** `reconcile` merges `list_order_open` and `list_order_history` into one undifferentiated `rows` list (webull.py:2492-2521), and `_order_shape` (webull.py:851-886) reads only the order type and stop price — it never looks at the row's status. So any historical, expired or cancelled STOP_LOSS_LIMIT is logged by `_describe_foreign` (webull.py:2850-2857) as "webull reports a resting STOP_LOSS_LIMIT under <coid> … it is a standing sell, not a foreign order", whose own docstring says it is said out loud "because after a restart this is the line that tells an operator the position was not naked overnight." Tomorrow it will print three of these on every one of ~390 session cycles, and again at the 07:00 boot, for three DAY orders that expired at the 2026-09-21 close against a book that is flat. The same undifferentiated merge is why "webull reconcile: the venue reports 97 order(s)" is a monotonically growing history count (56→97 over the week) rather than a statement about anything working.

**Evidence:** logs/tbot.err.log 2026-09-22 15:58:13 ET — three lines "webull reports a resting STOP_LOSS_LIMIT under 2ed13b15…/ec2fb9bc…/8eba7630… it is a standing sell, not a foreign order"; 55 seconds later, a read-only `WebullBroker._read_open_rows()` against the same account returned `ok=True rows=0`; src/tbot/broker/webull.py:851-886 (`_order_shape` — no status field read); src/tbot/broker/webull.py:2850-2857; 1,077 occurrences of that line since it first appeared at 2026-09-22 09:48:59; `SELECT … FROM order_events WHERE payload_json LIKE '%<coid>%'` returns 0 rows for all three (they are foreign, from 2026-09-21)

**Who would notice:** Nobody, and worse than nobody: an operator scanning the log sees a standing reassurance that is false. It has already run unnoticed for a full session. The failure it masks is the real one — when a genuine standing sell IS placed and then expires or is cancelled, the operator sees the identical line and concludes the lot is covered.

---

## [OPERATIONAL] The cycle log line's "errors N" token is lit on every single open-market cycle, so a real fault adds a digit to a counter that is never zero

**Confidence:** certain

**What happens tomorrow:** `CycleResult.summary()` appends `errors {len(self.errors)}` (engine.py:434-435) off the raw list. The API knows better — `/api/cycles` splits that same list into `errors` and `notes` via `NORMAL_CYCLE_NOTES` (api.py:115-119, 5242-5243) so the panel does not paint a healthy afternoon red — but the log line, which is what an operator actually greps, does not. Over the last 60 cycles: 60 of 60 carried an `errors N` token, of which 16 had zero real errors (only the flatten-window or signal-desk routine note) and 44 had at least one genuine entry. Tomorrow that means the one-glance health token in logs/tbot.err.log is saturated from 09:30 to 16:00: 371 of today's 945 cycle lines carry it, and essentially all of the open-market ones do.

**Evidence:** curl "127.0.0.1:8787/api/cycles?limit=60" then classifying: 60 cycles, 16 where `summary` says `errors N` but `errors: []`, 44 with real errors, 0 clean; e.g. `"15:54:07 L4  news 514/325  chain 4612  cand 0  errors 1"` with `errors: []` and `notes: ["inside the session-end flatten window; no new positions"]`; src/tbot/engine.py:434-435; src/tbot/web/api.py:115-119 and 5242-5243

**Who would notice:** An operator tailing the log cannot use "errors" as a signal at all — it is present on every line. The API distinguishes them correctly, so this is a log-surface defect, not a dashboard one; but the log is the surface a human actually watches when the tunnel is the only other option. It has been in this state all week.

---

## [OPERATIONAL] The boot-time "replay skipped 3 cross-venue fill(s) … Reconcile by hand" ERROR is permanent, so a genuinely new cross-venue fill tomorrow would appear as the same sentence with a different digit

**Confidence:** certain

**What happens tomorrow:** The three 2026-09-22 09:32:41 ET simulator sells are rows in the `fill` table and a ledger only ever gains rows, so `rebuild_portfolio` will record-and-skip them again at the 07:00 ET restart, and at every restart after that, logging one ERROR naming all three and instructing "Reconcile by hand". Nothing in the system can ever satisfy that instruction from here. The record-and-skip itself is correct and load-bearing (without it `apply_fill`'s raise escapes replay and the process cannot boot under KeepAlive), but its alarm is now permanently lit. If tomorrow produces a fourth cross-venue fill, the boot line reads "replay skipped 4 cross-venue fill(s)" — one character different from a line the operator has learned to scroll past.

**Evidence:** logs/tbot.err.log:480525 (2026-09-22 14:49:55 ET) "replay skipped 3 cross-venue fill(s); … refused a fill of -1 TSLA260925C00402500 reported by simulator against a position of 1 held at webull … Reconcile by hand."; `SELECT filled_at,qty,venue,occ_symbol FROM fill …` (mode=ro) shows exactly those three rows at 2026-09-22T13:32:41.542475+00:00 with venue='simulator'; the same ERROR is present at the 2026-09-22 07:00 boot

**Who would notice:** Nobody — it is one ERROR line among ~5 MB of log written per day, at 07:00 ET when nobody is looking, and it says the same thing every morning. A changed digit is the only signal a new incident would produce.

---

## [OPERATIONAL] The only remote view of the bot is an unsupervised Cloudflare quick tunnel whose hostname changes if it ever restarts

**Confidence:** certain

**What happens tomorrow:** cloudflared is running as `cloudflared tunnel --url http://127.0.0.1:8787` — the ephemeral trycloudflare form, which mints a random hostname per run. It was started by hand at 10:55 today, its parent is now launchd only because it was orphaned (PPID 1), and it appears in no LaunchAgent plist and in no `launchctl list` entry. Nothing supervises it, nothing restarts it, and nothing records its URL. If it drops overnight or mid-session tomorrow, every remote surface named in the other findings — /api/status, /api/drawdown, /api/webull, /api/protection — is unreachable, and the replacement tunnel would have a different address the operator does not have.

**Evidence:** `ps -p 98435 -o pid,ppid,lstart,command` → `98435 1 Tue Sep 22 10:55:09 2026 cloudflared tunnel --url http://127.0.0.1:8787`; `launchctl list | grep -i cloud` shows no cloudflared job; `ls ~/Library/LaunchAgents/` contains no cloudflared plist (only Grass, ai.wybe.tbot*, com.wybe.caffeinate, com.wybe.odoo*, etc.)

**Who would notice:** The operator, when a bookmark stops loading — and only then, with no way to tell a dead tunnel from a dead bot from a closed laptop, because all three present identically as a page that will not load. Could run from whenever it drops until the operator is physically at the machine.

---

## [OPERATIONAL] The morning restart fires on machine-local time and has already drifted an hour this week with nothing recording it

**Confidence:** certain

**What happens tomorrow:** `ai.wybe.tbot.morning-restart` is `StartCalendarInterval {Hour: 6}` — launchd interprets that in the machine's local zone, which is currently CDT. The plist has not been edited since 2026-09-17 10:19, yet the restart landed at 06:00 ET on 09-19, 09-20 and 09-21 and at 07:00 ET on 09-22: the machine moved from Eastern to Central and the pre-open restart moved with it, unlogged. Tomorrow it fires at 07:00 ET, which is still safely 2.5 hours before the open, so this does not bite on 09-23. The exposure is that the one restart that guarantees the bot is up for the open is anchored to a value nothing in this repository asserts, monitors or reports, and two more hours of drift would put a `kickstart -k` — a SIGTERM mid-cycle, losing in-process `_protected_since` and `_unsettled` and forcing a fresh reconcile — inside the session.

**Evidence:** ~/Library/LaunchAgents/ai.wybe.tbot.morning-restart.plist `<key>Hour</key><integer>6</integer>` (mtime Sep 17 10:19); logs/tbot.err.log:393027 `2026-09-21 06:00:16 ET INFO replayed 26 fills…` vs :464170 `2026-09-22 07:00:14 ET INFO replayed 32 fills…`; `date` → CDT, `TZ=America/New_York date` → EDT, one hour apart; logs/morning-restart.log is 0 bytes

**Who would notice:** Nobody. `launchctl kickstart` prints nothing on success, and morning-restart.log — the only place a failed kickstart would be written — is a 0-byte file nobody reads. The drift itself left no record anywhere; I found it only by comparing two boot lines four days apart.

---

## [OPERATIONAL] While the protective switch is off, the exit's "is anything else resting on this lot" guard never runs at all — the guard and the feature share one off-switch

**Confidence:** certain

**What happens tomorrow:** `_release_before_exit` opens with `broker = self._protective_venue()` and returns None immediately when that is None (engine.py:3079-3081), and `_protective_venue` returns None whenever `protective_orders_enabled` is false (engine.py:2479). That disables not only the release-then-submit sequence but also `_nothing_else_rests` (engine.py:3125-3155), whose entire purpose is the case the identity-keyed reading cannot see: a sell resting under an id this position no longer has, because `Portfolio.apply_fill` resets `opened_at` when a flat contract is re-bought, or because a restart lost `_protected_since`. So tomorrow, if any sell were resting at Webull on a contract the bot buys, the exit would go on beside it with no check. The mitigating measurement is that the venue's open-order book is empty right now, so there is nothing to collide with as of 15:59 ET today — and the good news is that the 2026-09-21 four-hour exit deadlock (244 consecutive held-back cycles, -$53) cannot recur in that form tomorrow for the same reason.

**Evidence:** src/tbot/engine.py:3077-3081 (`broker = self._protective_venue()` / `if broker is None: return None`); src/tbot/engine.py:2478-2480; src/tbot/engine.py:3125-3155 (`_nothing_else_rests`); read-only `WebullBroker._read_open_rows()` → 0 rows; logs/tbot.err.log:435595 `EXIT NOT SENT: TSLA260925C00402500 … held back on 244 consecutive cycles` (2026-09-21 15:59:55 ET)

**Who would notice:** Nobody, and note two corrections to the standing brief while I am here: `_deferred_exit_cycles` IS read — engine.py:2274 inside `exit_findings()`, drained into `result.errors` at engine.py:1067 — and it did report, 592 times on 2026-09-21; nobody read it, which is a different failure from not being wired. And the three STOP_LOSS_LIMIT orders in the log are not resting: the venue's open book is empty.

---

## [OPERATIONAL] The consecutive-losing-days halt is at 1 of 2, and the day that qualified it is half phantom

**Confidence:** certain

**What happens tomorrow:** The streak halt needs two consecutive qualifying losing days. It already has one: 2026-09-22. The moment tomorrow's realised-plus-fees crosses $100, `losing_streak()` returns two days, `breached` is true, `ConsecutiveLossHalt.arm()` writes ~/.trading-bot/losing_streak_halt.json, and every entry is refused from that cycle onward — for the rest of Wednesday and every session after — until a human types `python -m tbot.risk.losing_streak --clear`. Exits keep running (the gate returns at engine.py:1151-1156, after `_run_exits`), so this is not a stranded position; it is a desk that silently stops opening. The evidence that got it to 1 of 2 is not clean: /api/drawdown reports 2026-09-22 realised -145.00, fees 0.86, lost 145.86 = 14.59% of the $1000 float against a 10% threshold. Of that -145.00, exactly -61.00 is the simulator's three phantom closes at 2026-09-22T13:32:41Z (C00397500 3@1.01 vs avg 0.98 = +9, C00400000 2@0.80 vs avg 1.03 = -46, C00402500 1@0.62 vs avg 0.86 = -24). /api/pnl reports that same -61.00 as a separate tier and says of it "entered at one venue and exited at another ... an artifact of a mis-armed process, not a price any market paid", and the learning record was fixed today to withhold it. The halt was not. Without it the day loses ~$84 = 8.4%, below the threshold, and the streak would be 0. `realised_by_day` is written in `Portfolio.apply_fill` (risk/portfolio.py:677-678) with no venue filter at all, so it cannot tell a phantom close from a real one.

**Evidence:** curl 127.0.0.1:8787/api/drawdown -> consecutive_losses.days=[{"day":"2026-09-22","realised":-145.0,"fees":0.86,"lost":145.86,"fraction":0.1459}], required:2, day_threshold_dollars:100.0, latched:false. curl /api/pnl -> tier "mixed" venues ["webull->simulator"] gross -61.0, why_held_apart "...not a price any market paid". src/tbot/risk/portfolio.py:677 (realised_by_day, venue-blind); src/tbot/risk/losing_streak.py:231 `return self.enabled and len(self.days) >= self.required`; src/tbot/engine.py:873-875 and 1151-1156. Ledger: sqlite3 'file:...tbot.sqlite3?mode=ro' join fill/option_contract shows the three simulator closes at 2026-09-22T13:32:41.542475+00:00.

**Who would notice:** Nobody is told. There is no notification path in src/. The halt surfaces only as a cycle error in the rejection table and as `latched:true` on /api/drawdown. The bot keeps cycling, keeps reporting L4 and 'live', and keeps a heartbeat — it just never opens anything. On this week's evidence (a similar silence ran 4 hours and then 14 hours unseen) this could run for days.

---

## [OPERATIONAL] Three orphan stop-loss sells from Monday are still reported at the venue against a flat book, and nothing in this configuration can see or cancel them

**Confidence:** likely

**What happens tomorrow:** Three STOP_LOSS_LIMIT sell-to-close orders were sent on 2026-09-21 11:40 ET as DAY orders — 8eba7630… TSLA260925C00397500 stop 0.56, ec2fb9bc… TSLA260925C00400000 stop 0.52, 2ed13b15… TSLA260925C00402500 stop 0.43. All three underlying positions were closed today (the last at 2026-09-22T17:52:21Z) and the book is flat. The adapter has nevertheless reported all three on every reconcile today, 1,068 log lines, 09:48 through 15:50 ET — i.e. they survived the 09-21 close, which is what a DAY order should not do. Tomorrow at ~09:31 the first reconcile of the day will report them again. If any is genuinely still working, a drop in those calls (they were worth 0.60/0.78/0.99 at 13:28-13:52 ET today, with expiry Friday, so two more days of decay puts all three near their stops) fires a sell against a position that does not exist: the paper account goes short and the book never learns, because `_unbookable` (engine.py:1551-1574) refuses to book a SELL when the book holds 0 and reports it as a finding instead — every cycle, forever. Nothing here can cancel them: `release_protection` is only reachable through `_protective_venue()` (engine.py:2453), which returns None while `protective_orders_enabled` is false — and it is false (config_cache.json, /api/protection armed:false). The one panel built for exactly this case, /api/protection's `unheld` list (web/api.py:2807-2815), is fed from `state.protection`, which the engine only populates through that same `_protective_venue()`, so it is structurally empty while the switch is off. I could not establish working-vs-terminal without a read of list_order_open, which this brief forbids; that single call would settle it.

**Evidence:** logs/tbot.err.log:408308-408310 `webull: a standing sell was sent for <coid> -- N contracts, stop 0.NN, limit 0.NN, DAY so it dies at the close. The venue reports it unknown.` (2026-09-21 11:40 ET). `grep -c 'it is a standing sell, not a foreign order' logs/tbot.err.log` -> 1068, all on 2026-09-22 09:xx-15:xx, 3 per cycle. curl /api/webull -> positions:[]; curl /api/protection -> {"armed":false,"rows":[],"unheld":[]}. src/tbot/engine.py:2453 `_protective_venue`; src/tbot/engine.py:3077-3078 `broker = self._protective_venue(); if broker is None: return None`; src/tbot/web/api.py:2807. `grep -c 'NOT booked' logs/tbot.err.log` -> 0 (none has filled yet).

**Who would notice:** No dashboard surface shows them. The only trace is three INFO lines a minute in a 61 MB log. If one fills, the only new signal is a cycle-error finding repeating forever — the same shape as Monday's divergence, which took a human reading the ledger to spot.

---

## [OPERATIONAL] Tomorrow's 07:00 ET restart will leave no trace on any panel: the restart counter the dashboard serves is in-process and resets to zero

**Confidence:** certain

**What happens tomorrow:** launchd job ai.wybe.tbot.morning-restart runs `launchctl kickstart -k gui/501/ai.wybe.tbot`, killing pid 15486 and starting a fresh process. `Application.save_checkpoint` (app.py:905-912) writes `"restarts": len(self.restarts)` — which counts *watchdog restarts of the loop inside this process*, not process restarts — so the new process writes `restarts: 0` again, and `cycles` and `beats` restart from zero. checkpoint.json right now reads {"cycles":54,...,"restarts":0} after four process restarts today (09:47:56, 13:27:08, 14:49:55 plus 07:00:14). The checkpoint's memory of the previous run has exactly one reader, `app.resume()` at app.py:4973, and its whole consequence is one INFO log line. /api/resilience reports `"restarts":0,"recent":[]`. So on Wednesday morning every surface will show a bot that has never restarted, with no record that the process it is reporting on is not the one that ran on Tuesday. That is the missing surface behind this week's two silent windows.

**Evidence:** cat ~/.trading-bot/checkpoint.json -> {"cycles":54,"cash":957.75,"open_positions":0,"level":"L4","beats":54,"restarts":0}. curl /api/resilience -> "restarts":0,"recent":[]. src/tbot/app.py:905-912 (save), 916 (`resume`), 4973 (the sole caller, feeding a log line). `grep -rn '\.resume()' src/tbot/` -> one hit. Boot markers in logs/tbot.err.log: `replayed N fills from the ledger` at 2026-09-22 07:00:14, 09:47:56, 13:27:08, 14:49:55 ET. ~/Library/LaunchAgents/ai.wybe.tbot.morning-restart.plist.

**Who would notice:** Nobody, from the dashboard. Only someone diffing boot markers in a 61 MB log. This is the exact surface that would have shown a simulator had been substituted for the venue on Monday, and it has never once said so.

---

## [OPERATIONAL] The boot guard will not fire tomorrow, but on this store it is permanently armed, and if it ever fires it shuts exits too and cannot reopen by itself

**Confidence:** certain

**What happens tomorrow:** Nothing — and that is the measured answer to the lens's main question. I ran the real chain against the live store read-only: `_live_broker(os.environ, armed=True, protective=False)` under the launchd plist environment plus the repo .env returns a WebullBroker, so `_desk_broker` is never reached and the guard cannot fire spuriously on the flat book. `stranded_book(portfolio)` on the replayed book returns None (0 open lots), so the open-lot half is dormant too. But the *other* half is not: `ledger_venues(conn)` returns ('webull',), so if `_live_broker` ever returns None on this data directory, `_desk_broker` builds a StrandedBookBroker on a completely flat book — I reproduced it: "DESK HALTED AT BOOT: THIS DESK IS SHUT AND WILL NOT REOPEN BY ITSELF". That reading is `connected=False`, which `venue_halt_reason` turns into a halt of entries *and* exits ("this desk halts entirely while the venue is unreachable — entries and exits alike", /api/webull halt_note), and `StrandedBookBroker.reconcile()` raises, so the first cycle returns before anything. Three paths reach it: not armed in the host environment, credentials absent, adapter construction raised. The first is live — `_WEBULL_ARMED_AT_START` is read from the *host* env at import, so a hand restart with `tbot --serve` from a shell that does not export TBOT_ALLOW_WEBULL produces a desk that is shut for the whole session. The operator hand-restarted three times today.

**Evidence:** Ran read-only: `./.venv/bin/python` with TBOT_ALLOW_WEBULL=1 -> `_live_broker -> WebullBroker`, endpoint 'api.sandbox.webull.com'. Ran read-only against file:~/.trading-bot/tbot.sqlite3?mode=ro: rebuild_portfolio -> 49 fills, cash 957.7500342, 0 open, 3 cross-venue fills recorded-and-skipped (no raise); stranded_book(pf) -> None; ledger_venues(conn) -> ('webull',); _desk_broker(pf, allowed=False, traded_at=('webull',)) -> StrandedBookBroker, health connected=False. src/tbot/app.py:235 `_live_broker`, 724-800 `_desk_broker`, 531 `stranded_book`, 579 `ledger_venues`, 4608-4612 the `or` chain. ~/Library/LaunchAgents/ai.wybe.tbot.plist EnvironmentVariables TBOT_ALLOW_WEBULL=1.

**Who would notice:** /api/webull would show halted with the reason, and the reason's first 174 characters carry the remedy. But nothing pushes it anywhere, and the halt_note appended after it still says "The bot recovers by itself: the check is retaken every cycle", which is false for this halt. A session lost this way looks exactly like a quiet tape.

---

## [OPERATIONAL] Half of today's ghost-order fix is inert: the switch that lets an absent order be declared dead is set nowhere

**Confidence:** certain

**What happens tomorrow:** The `_unsettled` register is per-process memory, so tomorrow's 07:00 restart starts it empty and the 60-second ERROR about a dead order genuinely will not appear at the open. But if a submit loses an order during Wednesday's session — place, poll and cancel all failing — the recovery path only goes halfway. When the venue's open book *and* history both stop mentioning the id for 3 conclusive reads, `_settle_unsettled_inner` takes the branch at webull.py:2702-2707 and keeps it, logging "…which is enough to call it dead — but TBOT_WEBULL_CLEAR_ABSENT_UNSETTLED is not set, so it is kept". TBOT_WEBULL_CLEAR_ABSENT_UNSETTLED appears in neither .env, nor the launchd plist, nor `launchctl getenv`, nor the running process's environment. So the id stays in the register for the life of the process and `submit` refuses that exact decision outright (webull.py:1376-1384). The half that *was* fixed — settling an id the venue does still name — needs no switch and works. Worth stating plainly because the day's report reads as though the ghost path is closed; it is closed on one of its two exits.

**Evidence:** `grep -n 'CLEAR_ABSENT_UNSETTLED_ENV = ' src/tbot/broker/webull.py` -> 375: "TBOT_WEBULL_CLEAR_ABSENT_UNSETTLED"; webull.py:411-421 `clear_absent_unsettled_armed`; webull.py:2659 `armed = clear_absent_unsettled_armed(os.environ)`; webull.py:2702-2707 the `if not armed` branch. `launchctl getenv TBOT_WEBULL_CLEAR_ABSENT_UNSETTLED` -> empty; not present in .env (14 keys, listed) nor in ~/Library/LaunchAgents/ai.wybe.tbot.plist nor in `ps eww 15486`.

**Who would notice:** Only as a repeating `_still_unsettled` line in the log, at its throttled cadence. The decision it blocks is one the engine simply never gets to place again — invisible as an absence.

---

## [COSMETIC] REFUTED: the WEBULL_DATA_ENDPOINT defect does not move the mark, the entry limit, the target or the stop by one cent

**Confidence:** certain

**What happens tomorrow:** The lens asked me to quantify the damage. There is none. `.env` line 43 is literally `WEBULL_DATA_ENDPOINT=api.webull.com      # only if y`, and endpoint_problem() refuses it by name so WebullQuotes.from_env returns None (src/tbot/data/webull_quotes.py:499-514). The supplement is therefore ABSENT, not WRONG — app.build treats None as 'this source does not exist' and cboe_delayed is the sole book, exactly as on a host that never armed the venue. Nothing about the defect corrupts a price: the overlay only ever supplied quote sizes, open interest and a measured stamp, never a bid, ask or mid. The repo's own measurement of what the working supplement is worth, on a live 2,293-contract book: data quality 0.641 -> 0.642, greek coverage 0.732 -> 0.736, trade score x1.002, R3-liquid contracts 482 -> 491. And it was never going to make the chain fresher — the free tier reports delay_minutes: 15, the same 900s the bot already assumes. The real staleness cost tomorrow is the one in finding 1, which is the delayed chain itself and would be there with or without this typo. Fixing the '#' also fixes nothing on its own: WEBULL_DATA_APP_KEY/_SECRET are the literal strings `<production data key>` / `<production data secret>`, so the repair turns 'cannot resolve' into 401.

**Evidence:** src/tbot/data/webull_quotes.py:116-135 (the measured 31-character value and the URL it becomes), :98-103 (the measured worth of the overlay), :19-22 (delay_minutes 15, not real-time), :484-514 (from_env returns None on both the credential and the endpoint path). `od -c` of .env confirms the trailing `      # only if y` and the two placeholder credential lines verbatim. GET /api/blockers this cycle: data factor 0.694, 'using cboe_delayed at 69% quality', chain_attempts lists cboe_delayed only.

**Who would notice:** It is already visible: the log emits the full ERROR naming the fix on every boot, and /api/blockers names cboe_delayed as the sole book. Nothing is silently wrong.

---

## [COSMETIC] Reconcile announces three 'resting' standing sells every cycle that the venue does not have — the line that is supposed to prove a position was not naked overnight is printed about cancelled orders

**Confidence:** certain

**What happens tomorrow:** Three times a cycle, 1,077 times so far, the log says 'webull reports a resting STOP_LOSS_LIMIT under <coid> with a stop of 0.43/0.52/0.56; it is a standing sell, not a foreign order'. A read-only list_order_open against the sandbox at 14:53 CDT returned {"data": []} — there are no working orders at all. The claim comes from _describe_foreign (src/tbot/broker/webull.py:2843-2857), which decides 'resting' from _order_shape (:851-885); _order_shape reads the order TYPE and the stop price and never the STATUS, and reconcile feeds it list_order_open and list_order_history rows indiscriminately (:2490-2512, 97 rows this cycle). Its own docstring says this line exists because 'after a restart this is the line that tells an operator the position was not naked overnight' — tomorrow morning, after the 06:00 CDT kickstart, it will say exactly that about three orders that were cancelled two days ago. The embedded good news is worth recording: the venue is genuinely clean going into tomorrow — no working orders, no stranded protection, book flat.

**Evidence:** Read-only `TradeClient(client).order_v3.list_order_open(account)` -> HTTP 200, {"data": []} (no order placed, cancelled, amended or previewed). logs/tbot.err.log 2026-09-22 15:48:12 ET, three 'resting STOP_LOSS_LIMIT' lines in the same cycle; `grep -c` = 1077 occurrences. Their client order ids trace to 2026-09-21 09:49-15:59 ET protective attempts on TSLA260925C00402500/C00400000/C00397500 (same log). sqlite order_events has zero rows for any of the three ids.

**Who would notice:** An operator reading the venue panel or the log after a restart, who would conclude the book was protected when it was not. It has been wrong on every cycle for two days.

---

## [COSMETIC] R6 — the cost gate CLAUDE.md puts before every other consideration — is a tautology on the only path that has ever placed a real order

**Confidence:** certain

**What happens tomorrow:** r6_profit_target passes when intent.profit_target >= (friction / quantity) * target_friction_multiple (src/tbot/risk/rules.py:318-333). The opening drive sets profit_target = friction * config['target_friction_multiple'] (src/tbot/app.py:2692; the signal desk does the same at :3529) and quantity is hardcoded to 1, so the comparison is an equality on every drive intent and R6 can never refuse one. The number the position is actually managed to is ExitRules.target_fraction = 50% of premium, which R6 never sees. Honest arithmetic on how much this costs: round_trip_friction is one full spread x 100 (verified — /api/potential reports friction 2.00 for a contract with spread_fraction 0.0118 at premium 1.69), so the honest target 50*m is below the required 1000*s*m only when the spread fraction s exceeds 5.0% — and r3_liquidity_gate already caps max_spread_fraction at 0.05. On the contracts that survive the drive's own filter for tomorrow, the spreads are 0.8%-1.7%. So the gate cannot refuse, and at this size an honest gate would not have refused either. It is a control that is built, tested and structurally incapable of firing on the live path — the shape CLAUDE.md names — not a money leak tomorrow.

**Evidence:** src/tbot/risk/rules.py:318-333 against src/tbot/app.py:2692. Spreads on the survivors measured by replaying the drive's own filters over the live book (~/.trading-bot/parquet/option_book/date=2026-09-22/, snapshot cboe_delayed@2026-09-22T19:49:43Z) with asof=2026-09-23 and the live config: 7 calls and 7 puts survive, best call TSLA260925C00397500 ask 1.19 spread 1.69%, best put TSLA260925P00365000 ask 1.24 spread 0.81%.

**Who would notice:** Nobody, and that is the point — it passes, it is logged as passing, and the rejection table will never carry an R6 row from this path.

---

## [COSMETIC] The durable refusal log is 91% one routine note filed as NO_CANDIDATE, so a new halt arrives as a small row beneath 8,632 rows of a non-failure

**Confidence:** certain

**What happens tomorrow:** `/api/refusals` is the durable record an operator would consult to answer "why did the bot not trade". It currently holds 9,473 rows, of which 8,632 are `NO_CANDIDATE` whose `detail` is "inside the session-end flatten window; no new positions" — the exact string `NORMAL_CYCLE_NOTES` was written to classify as not-a-failure everywhere else. The endpoint sorts by count, so tomorrow a freshly armed `LOSING_STREAK_HALT` or `VENUE_HALT` enters with tens of rows and sorts below NO_CANDIDATE (8,632), INGEST_SLOW (669), R16 (100) and DISCOVERY_SKIPPED (49) — several of which last fired days ago and are already resolved.

**Evidence:** curl "127.0.0.1:8787/api/refusals?limit=5" → `total: 9473`, `{rule_code: "NO_CANDIDATE", count: 8632, detail: "inside the session-end flatten window; no new positions"}`, `INGEST_SLOW` last_seen 2026-09-21, `R16` last_seen 2026-09-18, `DISCOVERY_SKIPPED` last_seen 2026-09-18; contrast src/tbot/web/api.py:115-119 where that same sentence is explicitly classified as not an error; `/api/rejections` (in-process, last 50 ticks) currently returns `{}`

**Who would notice:** Nobody is told in the first place; this is about what a person finds when they finally go looking. The ranking puts a live halt below stale noise, and the freshness signal (`last_seen`) is present but not what the list is ordered by.

---

## [COSMETIC] The one line an operator reads at the open to confirm the book was not naked overnight is printed without ever consulting the order's status

**Confidence:** certain

**What happens tomorrow:** At ~09:31 the first reconcile of the day prints three INFO lines: "webull reports a resting STOP_LOSS_LIMIT under <coid> with a stop of 0.43; it is a standing sell, not a foreign order". The code comment directly above it states its purpose: "Said out loud, at INFO, because after a restart this is the line that tells an operator the position was not naked overnight." It cannot tell anyone that. `_describe_foreign` computes `shape = _order_shape(row)` and branches on `shape["protective"]` alone; `_order_shape` (webull.py:851-886) returns only venue_order_type, venue_stop_price and protective — it never reads the order's status, and the row may equally be an EXPIRED, CANCELLED, REJECTED or FILLED stop out of `list_order_history`. Tomorrow the word "resting" will be applied to three DAY orders sent on Monday against three positions closed today. The one line written to be believed at the open is the one that cannot distinguish a live protection from a dead one.

**Evidence:** src/tbot/broker/webull.py:2850-2858 — `shape = _order_shape(row)` then `if shape["protective"]: log.info("webull reports a resting %s …")`, with no status read between them; `_status_of_row` is never called on this path. src/tbot/broker/webull.py:851-886 `_order_shape` returns three keys, none of them a status. src/tbot/broker/webull.py:2474-2547 `reconcile` extends `rows` with list_order_open *and* list_order_history before this loop.

**Who would notice:** An operator checking the log after the morning restart — precisely the moment the line was written for — would read it as reassurance. Nothing contradicts it anywhere.

---

## [COSMETIC] The restart that guarantees a fresh process before the open is scheduled on the machine's clock, which is Central, not the market's

**Confidence:** certain

**What happens tomorrow:** ai.wybe.tbot.morning-restart is a StartCalendarInterval of Hour 6, Minute 0 — in machine-local time. /etc/localtime is a symlink to America/Chicago and `date` returns 14:49 CDT while the market clock reads 15:49 ET. So the restart fires at 07:00 ET, not 06:00. That is measured, not inferred: the boot markers are 2026-09-20 06:00:20 ET and 2026-09-21 06:00:16 ET, then 2026-09-22 07:00:14 ET — an hour later, after the machine rebooted on 2026-09-21 17:47. Tomorrow it lands at 07:00 ET, still 2.5 hours before the open, so it is harmless on Wednesday. It is a latent defect rather than a live one: the whole system computes in Eastern by rule (CLAUDE.md §1, `tbot.compute.timeto.market_date`), and the one job whose job is to be earlier than 09:30 is the one scheduled in a zone the rule forbids. One more hour west and it fires at 08:00 ET; at Pacific it fires after the open, restarting the process mid-session with the book potentially not flat.

**Evidence:** `readlink /etc/localtime` -> /var/db/timezone/zoneinfo/America/Chicago. `date` -> Tue Sep 22 14:49:35 CDT 2026 against /api/status session close 2026-09-22T16:00:00-04:00. ~/Library/LaunchAgents/ai.wybe.tbot.morning-restart.plist StartCalendarInterval Hour=6. logs/tbot.err.log `replayed N fills from the ledger` at 2026-09-20 06:00:20, 2026-09-21 06:00:16, 2026-09-22 07:00:14 ET; `last reboot` -> Mon Sep 21 17:47.

**Who would notice:** Nobody tomorrow — it is early enough. It becomes visible only on the day the restart lands after 09:30, and then it looks like a crash rather than a schedule.

---

