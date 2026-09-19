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

## What is still true after you turn it on

* **The 20-symbol cap stays.** It is a server limit (HTTP 417 at 21), not a
  subscription tier. Webull enriches the contracts under consideration; the full
  2,212-contract chain still comes from the existing sources. Replacing that
  would be 111 requests a cycle.
* **No existing source is removed.** Webull becomes a fourth input the router may
  prefer on measured quality. *"No single point of failure. Every component has
  a defined degraded mode."*
* **If Webull stops answering mid-session**, `snapshot` returns `{}` and the
  cycle continues on the existing chain. The degraded mode is "no sizes this
  cycle", never "no chain".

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
