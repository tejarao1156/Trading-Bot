# Status — 6-9 Nov 2026

🟢 Done · 🟠 In progress · 🔴 Needs your decision

**Updated 2026-11-09 16:45 ET.** Only what's still open lives here now —
everything finished (what it was, every commit, every bug found along the
way) has been moved into
[`docs/SESSION-STATUS-2026-11-06-DETAIL.md`](SESSION-STATUS-2026-11-06-DETAIL.md),
append-only, never pruned. This file is safe to leave open.

## Remaining right now

| Item | Status |
|---|---|
| Full regression suite (post `bing_news` + daily-review-discussion merge) | 🟠 Running in the background — merges B2/B3/B4 wait for it, then each other, one at a time with its own full suite in between. |
| B2 — merge the `opening_drive`/`long_term` shadow-recording fix (commit `77fe2689`) | 🟠 Already built and independently verified — just waiting its turn in the queue above. |
| B3 — manual-close (your "sell button" request, built as a CLI script + the bot's own real exit path, never a dashboard control) | 🟠 Building in the background. Flagged for extra scrutiny before merge — it causes real order submissions. |
| B4 — raw Greeks (incl. gamma) per trade, review trigger moved to close+15min, paid-model fallback when free models answer nothing | 🟠 Building in the background. |
| **Show the actual LLM conversation** (your new ask) — the real prompt text sent and the real reply text back, not just a verdict, wherever a council/review/advisory call happens | 🔴 Not started. Checked live: the open-discussion board already keeps each model's reply text internally, but nothing in the dashboard renders it; the prompt text itself is never saved anywhere today (built fresh for each call, then discarded). Needs both halves: save the prompt, and show both on a page. Queued, not yet built. |
| `webull_chain` rate-limit revert (60→48)? | 🔴 Your decision. Today's full log: the 90%-floor warning fired 3,189 times, continuously from the 09:30 open through at least 15:38 ET — not just an opening-bell spike. One-line rollback ready in `src/tbot/data/webull_chain.py`; asked twice, no answer yet. |
| Delete the 21 of 146 confirmed-safe research-brief files (~564 KB)? | 🔴 Your decision. List in `docs/audit/research/cleanup-triage-2026-11-08.md`. |
| Delete the ~84k existing duplicate `bing_news` rows on disk? | 🔴 Your decision. Tonight's fix is forward-only; the old duplicates are untouched. |
| Jev's own board keeps only 1 day / 48 entries by design | 🔴 Your decision — does "track improvement over time" need to cover Jev's advisory too, not just the daily review? |
| Phase 4 — paper-trading promotion pop-up for `long_term` | 🔴 Designed, not started — waits on real `long_term` sandbox results. |
| `market_detail_log` (GEX/flow/chain) has no reader | 🔴 Honest write-only state, not a bug — needs a consumer whenever that's wanted. |
| `globe_newswire` dead (403, circuit open) | 🔴 Looks like a host-side block, not transient — non-critical. |
| Bigger, deferred research gaps (not started, ranked in the research files): no stored per-strategy daily/weekly rollup; no event-linkage on trade rows; no independent NBBO cross-check on fills; `signal_desk`/`long_term` still have no raw-feature (RSI/MACD/etc.) capture, only `long_term`'s Greeks were fixed tonight | 🔴 Not started — see `docs/audit/research/data-storage-completeness-2026-11-09.md` and `llm-council-feedback-loop-2026-11-09.md` for the full ranked lists. |
| **Overnight gap-risk research** (your new ask, 9 Nov) — `long_term` holds positions overnight with no resting protective order; its -20%/+15% exit only acts once the bot reads a fresh quote during market hours, so a real overnight gap could realize a loss worse than -20% before it can react (hard ceiling is still the premium paid — $1,635 on today's two lots — calls can't go negative). Confirmed live tonight: zero data sources in this codebase cover futures, extended hours, or any other market's index (checked for Nikkei/KOSPI/FTSE/Nifty — zero hits anywhere in `src/`). Research only, not a build: whether TSLA/index futures or overnight moves in Japan/Korea/Vietnam/India/UK (semiconductor-supply-chain-linked to US tech) give a usable leading read before the 9:30 open, and whether any such feed is actually available/affordable to this bot. | 🔴 Not started — queued as research for a slower window, per your own instruction. |
| `long_term` positions show "giveback: armed..." in their dashboard exit detail, but `long_term`'s own exit code (`tbot/risk/long_term_exits.py`) has no give-back rule at all — just the +15%/-20% target/stop. Confirmed by reading the code directly while answering your question about today's two open lots. Display-only text, doesn't affect the real decision, but it's misleading. | 🔴 Not started — minor dashboard clarity fix, flagged while reviewing today's trades. |

## Deferred — paused by your own decision, not queued

- 🔴 Paper → real/production Webull account promotion — explicitly next week's conversation.
- 🔴 Full codebase restructure/modularization — never actually requested.
- 🔴 Whether TSLA-only is worth revisiting — needs your own decision, not code.

Everything else from 6-9 Nov — all builds, all research, every fix — is done
and written up in full in
[`docs/SESSION-STATUS-2026-11-06-DETAIL.md`](SESSION-STATUS-2026-11-06-DETAIL.md).
