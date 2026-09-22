---
id: SPEC-supervision
companions: [failure-modes.md]
sources: []
---

> **Canonical contract.** This SPEC and the files in `companions:` are the complete, preservation-validated contract for what to build, test, and validate.

# Supervision: the bot is automatic, watching it is not

## Why

A pain, and it has been paid for twice in two days.

The bot trades by itself correctly. On 2026-09-22 it proved it: given a truthful
book, it sold six orphaned calls through Webull in twenty-four minutes and
recovered **$504** that the previous book claimed it did not own.

What is not automatic is **noticing when the bot is broken**. Not one loss this
week was a bad trade. Every one was the bot broken while looking fine:

| when | what | cost | who was told |
|---|---|---|---|
| 2026-09-21 | exit path deadlocked, `_deferred_exit_cycles` reached **244** consecutive blocked cycles | 4 hours, −$53, six buys and zero sells | nobody |
| 2026-09-21 19:17 → 2026-09-22 09:32 | a launchd edit dropped `TBOT_ALLOW_WEBULL`; the in-process simulator ran against six Webull lots, then fake-closed three | book diverged from the venue; six contracts orphaned | nobody |

In both, the machinery that should have spoken was **present and silent**. The
counter counted to 244 and escalated on none of them. The capability ladder read
**L4 — healthy — for all fourteen hours** of the venue swap. There is no
notification path anywhere in `src/`: no webhook, smtp, slack, telegram, or push.
Errors land in `logs/tbot.err.log`, currently **61 MB with 347 unread `ERROR`
lines**; an earlier day produced 56,669 unread warnings.

That is the shape of the problem: **the bot's failures are silent by
construction, and the operator is the monitoring system.**

## Capabilities

- **CAP-1** — boot guard ✅ *merged `5e44374`, 2026-09-22*
  - **intent:** A process that cannot reach the venue its book is on refuses to trade rather than silently substituting a simulator.
  - **success:** With the book holding lots opened at a venue and credentials removed, the process comes up, states why it will not trade, and submits nothing — and never exits, because a clean exit is also a failure.

- **CAP-2** — a stuck condition escalates instead of being counted
  - **intent:** A condition that has not resolved on its own for long enough to be certainly not transient reaches a person, rather than incrementing a counter nobody reads.
  - **success:** Replaying 2026-09-21's blocked-exit run raises inside the first ten minutes instead of at cycle 244 — and a condition that clears on its own inside the threshold raises nothing.

- **CAP-3** — one severity ladder decides what is worth interrupting a person for
  - **intent:** Every condition the bot can be in carries a declared severity, and only the level that means *a person must act now* is allowed to interrupt.
  - **success:** Replaying a day that produced 347 `ERROR` lines and 56,669 warnings yields a countable handful of interruptions, and both 2026-09-21 incidents are among them.

- **CAP-4** — the bot can reach the operator on the two chosen channels
  - **intent:** When the ladder says a person must act, the bot raises a macOS notification on this machine and a prominent state on the dashboard the operator already opens.
  - **success:** Both incidents, replayed, produce a banner naming the condition and a notification within one cycle — and neither channel exposes any way to act on the bot.

- **CAP-5** — supervision proves it is alive
  - **intent:** The operator can tell at a glance whether the watching itself is still working, so a notifier that quietly dies does not reproduce the original failure one level up.
  - **success:** With the notifier disarmed or broken, the dashboard says so on its face; it never shows a calm green while unable to warn.

- **CAP-6** — the venue's own answer can clear an alarm it raised
  - **intent:** An order the venue has no knowledge of stops being reported as unsettled, and stops blocking a fresh order for that decision.
  - **success:** The ghost `ccb1f0c8…` clears rather than repeating forever, and an order the venue *does* still hold is never declared dead — verified against a venue that is briefly unreachable.

- **CAP-7** — configuration that disables a data path fails loudly at boot
  - **intent:** A malformed or placeholder credential is refused at startup with the correction named, rather than silently turning a measured path off.
  - **success:** `WEBULL_DATA_ENDPOINT`'s trailing-`#` defect and the two placeholder data keys each produce one actionable boot line naming the file, the key and the fix — which is already true for the endpoint and not yet for the keys.

- **CAP-8** — the standing-sell stage carries the same venue check as entry and exit
  - **intent:** A protective order is never placed at a venue that does not hold the lot it protects.
  - **success:** With a simulator standing where the venue should be, `protect()` refuses for the same recorded reason the exit path gives — verified by a test that can actually reach the protective stage, which the one that found this could not.

- **CAP-9** — a guard that nothing calls fails the build
  - **intent:** A supervision component with no caller reddens CI rather than passing quietly.
  - **success:** Deleting the single call site of any guard in this spec turns the build red. `scripts/validate_requirements.py --dead` runs in CI, or the xfail that stands for it is strict.

## Constraints

- **Requirement zero — nothing may degrade the app.** Off by default; one switch that reaches the component that acts, proven by a test; a named before/after measurement from the live store; rollback is a config change, never a code change; a read path before a write path.
- **The dashboard is read-only and enforced by test.** *"An interface that can act on the bot is a second path to trading that bypasses the risk engine."* Both chosen channels are output-only, so this holds — but it must keep holding, by test, not by intention.
- **Severity that cries wolf is the defect being fixed.** 347 unread `ERROR` lines is the evidence. A design that adds volume has failed even if it ships.
- **A cycle never raises.** A failing supervision stage is recorded and the loop continues; supervision must not become a new way to stop trading.
- **Every regression test is named after the mistake and mutation-proven** — reinstate the defect, watch that named test fail. Five decorative guards have already been found in this repo.
- **A component built, tested and never called is not a feature.** Trace the call path from the entry point; five such defects were found here in one day.
- **Unknown is not zero.** A venue that cannot be reached has not answered "no".
- **The bot is live on Webull paper while this is built.** Workflow `wf_561d2796-d43` landed 2026-09-22 14:10 ET; `engine.py` and `app.py` are free. Any change to them still ships through a blue-green boot on a copy of the ledger before the service restarts.

## Non-goals

- **No phone or email delivery.** The operator chose the Mac and the dashboard and declined ntfy.sh and SMTP. Adding a channel is a new decision, not an extension of this one.
- **No acting from the dashboard.** No flatten button, no arm/disarm, no approve-a-trade. That is a separate architectural decision against an invariant this spec deliberately does not touch.
- **No change to any trading rule, threshold, strategy or sizing.** This spec adds watching, not deciding.
- **No log aggregation service, no metrics backend, no alerting SaaS.** Zero-cost is a project constraint.
- **Not a fix for the unauthenticated tunnel.** Real, tracked, and out of scope here.
- **Not a second implementation of the venue guard.** Group B's independent 530-line version is not merged; the 319-line one at `980a37e` stands. CAP-8 is a targeted addition to it, not a replacement.

## Success signal

Replay both 2026-09-21 incidents against the built system: the blocked-exit run
raises to a person inside ten minutes instead of running four hours, and the
venue substitution is refused at boot instead of trading for fourteen hours. On
an ordinary day the same system interrupts the operator a countable number of
times, not 347.

The world-change moment: **the operator finds out because the bot told them, not
because they went looking.**

## Assumptions

- The overnight gap is accepted, not overlooked. Neither chosen channel reaches the operator away from this Mac, and the fourteen-hour venue substitution ran overnight. Recorded so it stays revisitable.
- CAP-1's contract is taken from Group A's built-and-reviewed shape; if verification changes that shape, this capability is re-derived rather than the code bent to match.
- `_deferred_exit_cycles` is assumed to remain the right signal for CAP-2. It is currently the only per-position record of a refusal repeating.
- CAP-1 is **no longer an assumption** — Group A merged at `5e44374` on 2026-09-22, independently verified with 30 self-designed mutations and zero decorative guards. The seam it exposes is `StrandedBookBroker`, which carries `health()` so the halt is visible on `/api/webull`.

## Open Questions

- What exact cycle count means "certainly not transient" for CAP-2? The observed deadlock ran 244 cycles at ~60s. Ten minutes of blocked exits is the proposed bar; it wants one measurement against the recorded history before it is fixed in code.
- Should CAP-3's ladder also govern the existing `log.error` calls, or only new supervision conditions? Re-grading 347 existing sites is a larger change than this spec funds.
- Does CAP-10 — halting the substituted simulator in `venue_halt_reason` — still need building now that CAP-1 refuses at boot? Group C's attempt is unmerged and its contract was unimplementable against the real config. The honest question is whether a second gate earns its cost once the first one cannot be bypassed.
- `WEBULL_DATA_ENDPOINT`'s value may be wrong as well as malformed — `api.webull.com` is the production *trading* host, while quotes are served by `data-api.webull.com`. Needs the operator's answer before the syntax is corrected, because fixing the comment alone would arm a possibly-wrong host.
