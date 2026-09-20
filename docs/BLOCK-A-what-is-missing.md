# Block A (news sources) — what is missing, and what only you can supply

**2026-09-21.** Everything below is either a decision I am not entitled to make,
a fact no source I can reach will state, or a measurement that needs the bot to
run longer than I ran it. Nothing here is blocking the merge; all four blocking
review findings are fixed, the suite is green and `ruff` is clean.

Each item says **what is missing**, **why it matters**, and **exactly what you
would have to add**.

---

## 0. Read this one first — it changes what Block A is worth

The PRD calls §4.1 *"the only lever on whether the bot ever trades."* For two of
the three sources I wired, that is **not true**, and the code says so:

> *"against `HALF_LIFE_S[RECALL]` of six hours, a recall received today is 9.5
> hours old at 09:30 Eastern, so `D = 0.33` and `R × C × D = 0.32` against a
> 0.40 bar. **NHTSA cannot clear the acting bar during a session** — not because
> the bot is cautious but because the API publishes days and the scorer measures
> hours."*

So the three NHTSA feeds are **corroboration and a record, not a trigger**. The
same applies to `sec_edgar` outside the minutes around a filing. The only
tier-one source that can fire *inside* a session by construction is
`nasdaq_halts` — and a TSLA halt is rare.

**Nothing you can add changes this.** It would take a recall source that
publishes a *time*, and NHTSA does not. Worth knowing before you judge Block A
by whether trades appear.

---

## 1. 🔴 `nasdaq_halts` — the terms of service are UNREAD

| | |
|---|---|
| **Missing** | Anything that permits or forbids automated access to `nasdaqtrader.com` |
| **What I found** | No `robots.txt` is served — a request for it 302s to a "Page Not Available" page that answers 200 with HTML. The site's terms are a PDF this repo could not extract text from. |
| **Why it matters** | CLAUDE.md: *"Terms of service are respected. Sources that prohibit automated access are disabled by default."* This source is **enabled** on an absence of evidence, not on permission. That is the one place in the source list where the rule is bent, and it is bent deliberately and recorded in the spec's own `note`. |
| **What you can add** | Open <https://www.nasdaqtrader.com> → Terms of Service PDF and read the automated-access clause. Then tell me: keep it enabled, or set `enabled=False`. |
| **Cost of deciding wrong** | Enabled and forbidden: a blocked IP and the loss of the only intra-session tier-one route. Disabled and permitted: that route is simply absent. |

---

## 2. 🟠 The halt timestamp's TIMEZONE is an assumption

| | |
|---|---|
| **Missing** | Nasdaq naming a zone for `ndaq:HaltDate` / `ndaq:HaltTime` |
| **What is proved** | The *date* is Eastern. Every item's RSS `pubDate` is exactly midnight Eastern on its `HaltDate`, and it tracks daylight saving both ways (`04:00:00 GMT` in September, `05:00:00 GMT` in December). The times cluster where Eastern sessions end — 9 of 13 items at 19:50:00. |
| **What is NOT proved** | That the *time* field is Eastern. Neither the feed page nor the reason-code page names a zone. |
| **Safety net already in place** | If Eastern is wrong and the field is really UTC, a fresh halt lands up to five hours in the **future**, which is impossible — so `parse_nasdaq_halts` refuses a future-dated halt and logs it. That refusal is the experiment. It costs one skipped item and settles the question on the first live TSLA halt instead of on a trade. |
| **What you can add** | A Nasdaq support answer, a vendor's field spec, or simply the first live TSLA halt. If you see `refusing a future-dated halt` in the log, the assumption was wrong and I will invert it. |

---

## 3. 🟠 `EMPTY_BODY_TOLERANCE = 3` is set from COST, not from a measured rate

| | |
|---|---|
| **Missing** | How often an enabled feed actually answers 200 with nothing in it, over a real session |
| **What I measured** | 2026-09-21, all 20 enabled feeds, real fetcher, conditional requests, per-host floors honoured, 8 rounds 70s apart: **76 fresh 200 bodies, 0 empty**. `bing_news` 8 of 8 carried items. |
| **Why that is not enough** | 0 of 76 is a **95% Wilson upper bound of 4.81%**. At the top of that interval it is ~374 single-empty events a session across 20 feeds; even at 0.1% it is ~8. The sample proves none appeared in nine minutes. It does not prove they are rare. CLAUDE.md's floor is 30 observations — I have 76 polls but **zero events**, so there is a bound and no rate. |
| **Why it still matters** | Before the threshold, ONE empty body from ONE of twenty feeds took the ladder from L4 to L3 for two cycles: **position size ×0.5, confidence ceiling 1.00 → 0.75**. Measured with the real ladder. |
| **What you can add** | Let the bot run one full session with this branch merged, then I will count empty bodies per feed from `source_health_event` and set the threshold from evidence instead of from the cost of a false positive. **Nothing to type — just the session.** |

---

## 4. 🟡 The SEC archive is keyed on a dead feed's URN, on purpose

| | |
|---|---|
| **Missing** | A schema migration slot |
| **The situation** | 40 `sec_edgar` rows on disk are keyed `sec_edgar:urn:tag:sec.gov,2008:accession-number=...` — the Atom feed's own `<id>`. The port to `data.sec.gov` would have written `sec_edgar:{accession}` and **duplicated all 40 on the first cycle**, silently. I kept the old spelling so the rows update in place. |
| **Why not clean it up** | A re-key rewrites a PRIMARY KEY that 40 `news_cluster_member` foreign keys point at. That belongs in `storage/db.py::migrate` — and **another block in this round already holds `SCHEMA_VERSION = 7`**. Two writers on one migration chain is a worse bug than a verbose key. |
| **What you can add** | A decision, after the merge: schedule a `_migrate_v8` that rewrites the 40 keys to `sec_edgar:{accession}` (about an hour, and it must move the membership rows in the same transaction), or leave the spelling as it is for ever. **The accession number is the natural key either way** — this is only cosmetics. |

---

## 5. 🟡 The three NHTSA vehicle queries WILL drift, and nothing watches

| | |
|---|---|
| **Missing** | A re-measurement schedule |
| **The situation** | `model y/2026` + `cybertruck/2024` + `model 3/2023` covered **10 of 10** campaigns Tesla received in the 365 days to 2026-09-20. A fourth query added nothing. Measured, not reasoned. |
| **Why it drifts** | A combination that has never had a recall answers **400** — 15 of the 28 combinations probed did. Combinations that *have* one only gain more, so these three cannot stop answering; but **a 2028 vehicle will need adding**, and nothing will tell you. |
| **What you can add** | Put a reminder in your calendar for ~6 months, or tell me to write a monthly `scripts/` job that re-probes the make/model/year grid and fails loudly when a campaign lands outside the three. I did not write it because an unrequested cron job is a component nobody asked for. |

---

## 6. 🔴 MERGE ORDER — Block A and Block C both edit `src/tbot/data/fetch.py`

**This one needs a human before the merge, not after.**

The review said `fetch.py` was *"unclaimed by any other block."* **That is not
true.** Block C (`.claude/worktrees/wf_4ff69491-50c-3`) also edits it, ~5 lines
away from mine, and the two changes are **two different answers to the same
question**:

| | Block A (mine) | Block C |
|---|---|---|
| **Where** | adds `Fetcher.record_unusable` | changes `Fetcher.record_content` |
| **How it treats an empty body** | a failure, but only on the 3rd consecutive one | `record_success(..., usable=False)` — a success flagged unusable |
| **Needs** | nothing outside `sources.py` | a new `usable=` parameter on `SourceHealth.record_success` in `ops/health.py` |

They will conflict textually, and more importantly they may **double-count** an
empty body if both land. Block C's shape is arguably nicer, but it did not
measure the ladder consequence and mine did.

**What you can add:** a decision on which survives. My recommendation — merge
Block C's `usable=` flag, then rewire my `EMPTY_BODY_TOLERANCE` counter to call
*it* instead of `record_failure`. That keeps the measurement and the nicer
shape, and it is about 20 minutes of work once both are on one branch. **Do not
let both merge unreconciled.**

---

## 7. 🟢 Sources disabled for robots.txt — a standing decision, not a gap

Listed so you know the choice is yours and is currently "no":

| source | why disabled | to enable |
|---|---|---|
| `yahoo_topstories`, `yahoo_chain` | `robots.txt` is a blanket `User-agent: * / Disallow: /`, verified 2026-09-04 | `TBOT_ALLOW_YAHOO=true` |
| `google_news` | `robots.txt` disallows crawling | opt-in only |
| `nasdaq_tsla` (RSS) | read timeout on every attempt, 4 probes | nothing to enable — it is broken, not forbidden |

`cboe_delayed` is the precedent for overriding one of these deliberately: you
enabled it on 2026-09-04 after a live comparison, and the reason is in the code.

---

## What I did NOT need from you

For completeness, because "missing" should not read longer than it is. All four
blocking findings were fixed with evidence I could get myself: the live store
(read-only), `data.sec.gov`, `api.nhtsa.gov`, the real `CapabilityLadder`, and a
90-stage run of the real news stage against a faked wall clock. Every regression
test was proved by reinstating its defect and watching the named test fail.
