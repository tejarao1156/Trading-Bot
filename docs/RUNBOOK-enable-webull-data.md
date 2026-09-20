# Runbook — turning Webull market data on (and off)

One switch. Off today, off by default for ever, and it falls straight back to
the existing sources when off. **You can do this without me.**

---

## To turn it ON

Three variables on the host — in `.env`, or `launchctl setenv`, or the plist:

    TBOT_WEBULL_QUOTES=1
    WEBULL_DATA_APP_KEY=<your production data key>
    WEBULL_DATA_APP_SECRET=<your production data secret>

Optional, and only when you actually want production rather than sandbox:

    WEBULL_DATA_ENDPOINT=api.webull.com

### `.env` values are literal. No trailing comments.

The loader strips whitespace and quotes and **deliberately does not strip a
`#`** — a secret may legitimately contain one, and silently truncating a
credential is a far worse failure than the one it would fix. So this:

    WEBULL_DATA_ENDPOINT=api.webull.com      # only if y

sets the endpoint to the whole 31-character string `api.webull.com      # only
if y`, which is not a hostname. That is what `.env` line 43 says today, and it
is why every request became `Failed to resolve
'api.webull.com%20%20%20%20%20%20'`. **The one-line correction** — put the note
above the value, not beside it:

    # only if you want production rather than sandbox
    WEBULL_DATA_ENDPOINT=api.webull.com

Since 2026-09-19 the reader **refuses** such a value rather than dialling it.
The log names the variable and the character, and the supplement stays off for
the run. It does **not** quietly fall back to the sandbox: a book from a venue
you did not configure would be labelled `webull_quotes` exactly like one you
did.

### And fixing that does not make the source work

Both `api.webull.com` and `api.sandbox.webull.com` answered
`{"error_code":"UNAUTHORIZED","http_status":401}` to the `WEBULL_DATA_*` pair —
measured 2026-09-19 by the session that filed
`docs/PRD-databento-realtime-and-today.md`, and **not re-run since**, because
re-running it means asking a venue. `WEBULL_DATA_APP_KEY` is 21 characters and
`WEBULL_DATA_APP_SECRET` 24, against the working **trading** pair's 35 and 32,
which is consistent with the data pair not being a complete credential. Fixing
the endpoint turns "cannot resolve" into "401". That is a better error, not a
working source: expect `ON -> and it says so in the log`, not quotes.

Then restart:

    launchctl kickstart -k gui/501/ai.wybe.tbot

## To turn it OFF

Remove **`TBOT_WEBULL_QUOTES`** and restart. Nothing else needs touching — the
credentials can stay where they are. The bot falls back to the existing chain
sources immediately, with no code change and no config edit.

---

## ⚠️ The one rule that costs real money if broken

**Put the data keys in `WEBULL_DATA_APP_KEY`. Never in `WEBULL_APP_KEY`.**

`WEBULL_APP_KEY` feeds the **order** path. On production, the quotes host and
the real-money order host are **the same endpoint** — `api.webull.com`. There is
no separate quotes host: `data-api.webull.com` does not respond and
`quotes-api.webull.com` does not resolve, both measured 2026-09-18.

So the separation is done in code, not by hostname, and it is enforced:

* `WebullQuotes` builds only `DataClient`; it never imports `TradeClient`
* it defines no `submit`, `place`, `cancel` or `preview`
* it holds **no account id** — there is nowhere for an order to go
* it **refuses to run** rather than borrow `WEBULL_APP_KEY`
* a test asserts the trading adapter still points at `api.sandbox.webull.com`

All five fail the build if broken.

---

## Verified behaviour, every combination

    nothing set (shipped default)              OFF -> existing sources
    credentials present but NOT armed          OFF -> existing sources
    armed but no data credentials              OFF -> and it says so in the log
    armed + data credentials                   ON  -> api.sandbox.webull.com
    armed + credentials + production endpoint  ON  -> api.webull.com
    armed with only the TRADING credentials    OFF -> refuses to borrow them

The default endpoint is the **sandbox**, deliberately, even though the sandbox
is delayed. Pointing at production is an explicit act, never a default this code
chose for you.

---

## How to tell whether the entitlement actually arrived

**During market hours** — this test is meaningless outside them, because
`quote_time` is then the closing print and a 15-minute delay cannot be told from
real time:

    ./.venv/bin/python scripts/compare_webull_chain.py

Read the `ENTITLEMENT` block:

    delay_minutes reported : [0.0]   -> REAL TIME, it reached this account
    delay_minutes reported : [15.0]  -> still delayed, not entitled here

There is **no other way to check**. `/app/subscriptions/list` returns 404 —
verified twice, the second time with the SDK's own correctly-built request — so
no endpoint can be asked what this account is entitled to.

The same script also prints Webull's book beside the one the bot trades on, so
one run answers both "did it arrive" and "is it better".

---

## ⚠️ The one check to run BEFORE arming it, now that it is wired in

Since 2026-09-19 the switch does more than fetch: the contracts under
consideration get the vendor's greeks, its open interest, its sizes and its
`quote_time`, and **`quote_time` feeds `assess_data`'s freshness term**, which
is 35% of a data score that multiplies every contract's confidence.

`assess_data` takes the **worse** of the assumed 900 seconds and the measured
stamp — a sample of twenty rows may show the book is older than assumed, and can
never show that the other 2,273 are fresher — so a stamp past the 1,200-second
staleness ceiling zeroes the whole freshness term.

"Worse of" holds for **every row the vendor answered about**, whether or not
that row had a gap to fill. An earlier draft attached the stamp only alongside a
fill, which meant a known-worse measurement was kept only when the vendor also
happened to supply a greek, an open interest or a size — and on a source that
publishes everything, such as Cboe, nothing was ever stamped at any age and the
feature was permanently inert. Completeness is a fact about the chosen source;
age is a fact about time. `test_a_measurement_is_not_discarded_because_the_row_had_no_gap`
fails the build if the two are coupled again.

**Why that is a live risk and not a hypothetical.** In the one row ever captured
from the venue, `quote_time` and `last_trade_time` were *byte-identical*:
`1789761599000`, 15:59:59 Eastern, the last second of the 2026-09-18 session. So
it is **not established** that `quote_time` dates a quote rather than a trade,
and on an illiquid contract those are days apart. This repository has made the
same mistake once already, reading Cboe's file-header stamp as a price stamp and
understating every age by 900 seconds.

Run against a real live Nasdaq book of 2,293 contracts on 2026-09-19, with the
vendor answering all twenty candidates perfectly. **Read the columns
differently** — the first two are measured, the third is arithmetic applied to
past data:

| what the stamp turns out to mean | data score (measured) | trade multiplier (measured) | R9 refusals among the 20 asked (measured) | of the 88 recorded scores, above the 0.40 bar (*projected*) |
|---|---|---|---|---|
| a quote stamp, 900s (declared)   | 0.641 → 0.642 | ×1.002 | 0 → 0  | 18 → 18 |
| a trade stamp, 1,800s            | 0.641 → 0.554 | ×0.864 | 0 → 20 | 18 → **6** |

*The data score and the multiplier are measured on that book. The R9 column is
the rule itself evaluated on real intents built from it.* **The last column is
a projection, not a measurement of what the bot did.** Those 88 `best_confidence`
values are genuinely recorded in `lab_events.jsonl`, but the ×0.864 applied to
them is computed from *today's* book, whose greek coverage and two-sided share
are not the ones that produced them. What is sound is the form — `score_contract`
closes the product as `conviction × flow × precedent × regime × gamma × data`
(`compute/decision.py`), so the data term is a straight multiplier and the
`min(1.0, …)` clamp does not bind at these levels. What is assumed is that the
ratio transfers. Treat "18 → 6" as an estimate of scale, not a count.

Both books agree on the shape: the captured Cboe response of 4,720 contracts
gives 0.591 → 0.535 (×0.905) past the ceiling, and the same 0 → 20 R9 column.

So, **during market hours**, before arming:

    ./.venv/bin/python scripts/compare_webull_chain.py

and read `quote_time` against `last_trade_time` on a liquid contract and on an
illiquid one. If they differ in-session, `quote_time` is a quote stamp and the
top row applies. If they are still identical, it is a trade stamp: the freshness
half of this feature will make the score *worse* and you should decide that
deliberately rather than discover it.

    ./.venv/bin/python scripts/measure_quote_overlay_effect.py --live

re-runs the whole before/after table against today's book at any time.

---

## What is still true after you turn it on

* **The 20-symbol cap stays.** It is a server limit (HTTP 417 at 21), not a
  subscription tier. Webull enriches the contracts under consideration; the full
  2,212-contract chain still comes from the existing sources. Replacing that
  would be 111 requests a cycle.
* **No existing source is removed, and Webull is not one.** It is *not* in the
  router's source list and cannot be: the router chooses between whole books and
  twenty symbols a request is not a book. It supplements whichever book won, and
  only where that book published nothing — it never overwrites a figure the
  chosen source did answer with. *"No single point of failure. Every component
  has a defined degraded mode."*
* **Filling an unpublished open interest can admit contracts R3 was refusing.**
  On the 2026-09-19 book, 482 → 491 R3-liquid contracts — but read that as
  **best case, and as a consequence of the model's own choice.** The measurement
  script answers `open_interest = 500` wherever the book published none, against
  a `min_open_interest` of 200, so every row whose only failure was the
  unpublished figure is admitted *by construction*. It is not an upper bound on
  a plausible vendor answer: a vendor replying 150 would admit none of the nine.
  The honest reading is "nine rows in this book are refused on a zero that is
  ours rather than the vendor's", and how many a real vendor would rescue is
  unmeasured until the venue is armed. The direction is certain — filling an
  unknown can only admit, never refuse — and it is the intended loosening.
* **If Webull stops answering mid-session**, `snapshot` returns `{}` and the
  cycle continues on the existing chain. The degraded mode is "no sizes this
  cycle", never "no chain".
* **The greek-set fill branch has no live traffic, and that is reported rather
  than hidden.** It fires on `iv <= 0`, and on 2026-09-19 it fired **zero**
  times on both real books: 391 Nasdaq rows and 450 Cboe rows carry `iv <= 0`
  and not one clears `max_dte`, `min_premium`, the affordable cap and
  `max_spread_fraction`, so none can enter the twenty asked about. All of the
  measured greek-coverage gain (0.732 → 0.736) and all nine extra R3-liquid
  contracts came from open interest. The branch is a guard against a partial
  greek set, not a source of benefit; `measure_quote_overlay_effect.py` prints
  its reach on every run so the claim stays checked.
* **A per-contract stamp now reaches R9**, the hard freshness gate, via
  `ChainSnapshot.quote_age_for`. It is worse-of and per contract, so an
  unstamped row is unchanged and a stamped one can only tighten — see the R9
  column in the table above, and note that the gate's other half (`spot older
  than book`) cannot move, because the spot's age *is* the book's declared age
  and the difference can only go negative.

---

## If it turns out the sandbox never honours the entitlement

A real possibility, stated before any money was spent: the sandbox is simulated
and may report `delay_minutes: 15` whatever you buy. Two free questions to
Webull support settle it:

1. Does **OpenAPI** market data honour the consumer OPRA subscription, or does
   API access carry its own entitlement?
2. Does it apply to `api.sandbox.webull.com`, or production only?

If either answer is "no", leave the switch off. **The free tier is still worth
having** — a measured `quote_time`, quote sizes, full greeks and 1-minute option
bars, none of which any current source provides.
