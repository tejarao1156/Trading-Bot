# Runbook — arming Webull as the primary option chain (and turning it off)

Supersedes the quotes-overlay-only version of this file. That overlay
(`TBOT_WEBULL_QUOTES`) still exists and still does exactly what it always did
-- fill gaps in whichever book won, twenty symbols a request. This runbook is
about the NEW switch, `TBOT_WEBULL_CHAIN` (design
`docs/audit/DESIGN-webull-primary-chain.md`, build group WB-4/G4), which lets
Webull's own book be the chain the bot trades from, ranked every cycle against
Cboe by measured quality -- never chosen because it is first in a list.

**Off today. Off by default forever. With it off, the bot behaves exactly as
it did before this build** (`test_an_unarmed_host_built_a_router_that_differs_
from_today`, `test_the_paper_host_the_live_bot_uses_still_builds`).

---

## 0. The credential rename (§11.1) -- read this even if you are not arming
   the chain today

The operator renamed the TRADING credentials in `.env` from the plain names to
`_PAPER` names. **This adapter now reads ONLY the `_PAPER` names.** The plain
names are never consulted for trading, however they are set -- a stale or
misdirected plain-name credential must not silently arm a venue.

    WEBULL_APP_KEY_PAPER=<paper account app key>
    WEBULL_APP_SECRET_PAPER=<paper account app secret>
    WEBULL_ACCOUNT_ID_PAPER=<paper account id>
    WEBULL_ENDPOINT_PAPER=api.sandbox.webull.com     # optional; this is the default
    WEBULL_REGION_PAPER=us                            # optional; this is the default

If `WEBULL_APP_KEY`, `WEBULL_APP_SECRET`, `WEBULL_ACCOUNT_ID` or
`WEBULL_ENDPOINT` (the legacy plain names) are still set in `.env`, the bot
logs a WARNING once at boot naming them and saying they are ignored for
trading. That is not an error -- it is what design §11.1 asks for -- but a
name that used to matter and now does nothing deserves saying out loud rather
than being discovered later from an adapter that never arms.

**Structural invariant, unconditional, and it was already true before this
rename:** `WebullBroker` refuses to construct against any endpoint but
`api.sandbox.webull.com` (`PAPER_ENDPOINTS` in `src/tbot/broker/webull.py`).
No value of `WEBULL_ENDPOINT_PAPER` -- typo, copy-paste of the production
host, anything -- can point this adapter at real money. The refusal is logged
at ERROR and the desk stays off; it never raises past `app._live_broker` or
`registry._webull_sandbox`, both of which already catch it. Pointing this
adapter at a funded venue is a reviewed code change to `PAPER_ENDPOINTS`, never
a line in a file (`tests/test_a_file_could_point_the_paper_adapter_at_a_real_
market.py`, `tests/test_paper_trading_reads_only_paper_names.py`).

The market-DATA pair is unaffected by this rename and unchanged from before:

    WEBULL_DATA_APP_KEY=<production data key>
    WEBULL_DATA_APP_SECRET=<production data secret>
    WEBULL_DATA_ENDPOINT=api.webull.com               # optional; sandbox is the default

Read ONLY by `tbot.data.webull_quotes` (the overlay AND the new chain builder
share this one reader instance, design §5). It can never reach the trading
venue: `WebullQuotes` builds only a `DataClient`, never imports
`TradeClient`/`webull.trade`, defines no order methods and holds no account
id (`tests/test_webull_quotes.py`, AST-checked).

**One rule that costs real money if broken, unchanged:** put data keys in
`WEBULL_DATA_APP_KEY`, never in `WEBULL_APP_KEY_PAPER`. On production the
quotes host and the real-money order host are the *same* endpoint,
`api.webull.com` -- the separation is enforced in code, not by hostname.

---

## 1. Every `.env` variable this design reads (the arming checklist, §7)

None of these are `TBOT_*` config-table keys -- design §5: "There are no new
config keys." Every one is a host environment variable, read the same way
`TBOT_ALLOW_WEBULL` and `TBOT_ALLOW_YAHOO` already are: from the process
environment, a host decision, never from a settings row a deploy could carry
to a machine that never agreed to it.

| variable | required for | default | notes |
|---|---|---|---|
| `TBOT_ALLOW_WEBULL` | trading | off | read from the HOST environment before `load_dotenv`, never from `.env` alone |
| `TBOT_ALLOW_WEBULL_PAPER` | **nothing reads this** | — | not the arm switch, whatever its name suggests -- see the note just below the table |
| `WEBULL_APP_KEY_PAPER` / `WEBULL_APP_SECRET_PAPER` / `WEBULL_ACCOUNT_ID_PAPER` | trading | — | §11.1; the ONLY trading credential names read |
| `WEBULL_ENDPOINT_PAPER` | trading (optional) | `api.sandbox.webull.com` | any other host is refused, structurally |
| `WEBULL_REGION_PAPER` | trading (optional) | `us` | |
| `TBOT_WEBULL_QUOTES` | quote overlay | off | fills gaps in whichever book won; unaffected by this design |
| `TBOT_WEBULL_CHAIN` | **primary chain (this design)** | off | see §2 below |
| `WEBULL_DATA_APP_KEY` / `WEBULL_DATA_APP_SECRET` | quotes AND chain | — | shared by both; read only by `tbot.data.webull_quotes` |
| `WEBULL_DATA_ENDPOINT` | quotes AND chain (optional) | `api.sandbox.webull.com` | **no inline `#` comment** -- see §3 below |
| `TBOT_STANDBY_CBOE` | standby (§11.3) | ON | `0`/`false`/`no`/`off` removes Cboe's option chain entirely |
| `TBOT_STANDBY_PYTH` | standby (§11.3) | ON | `0` removes Pyth's independent spot vote entirely |
| `TBOT_STANDBY_STOCKANALYSIS` | standby (§11.3) | ON | `0` removes only the spot-consensus vote; the 5-minute/daily bar chart is unaffected |
| `TBOT_ALLOW_MARKETDATA` | standby (§11.3, named but not wired) | — | **no marketdata.app client exists in `src`** (checked 2026-09-24: zero references outside `docs/`); this build reads nowhere and gates nothing. Documented in the design as an existing switch; it is not one yet. See `unresolved` in the WB-4 build record. |

**`TBOT_ALLOW_WEBULL_PAPER` does nothing (F2.4, WB-4 verifier N4).** It reads
as though it should arm the paper venue, and an operator's `.env` has
historically carried it -- but the arm switch is `TBOT_ALLOW_WEBULL`, set in
the plist, and it is the ONLY name `src/` or `scripts/` reads for that
decision (grepped 2026-09-24: zero hits for `TBOT_ALLOW_WEBULL_PAPER` outside
this file). It is not one of the legacy trading-credential names either
(`WEBULL_APP_KEY` etc., §11.1), so the boot-time legacy-name WARNING never
fires for it. Setting it, alone, changes nothing; do not believe it matters,
and do not treat its presence or absence as evidence of whether the paper
venue is armed.

---

## 2. To turn the PRIMARY CHAIN on

    TBOT_WEBULL_CHAIN=1
    WEBULL_DATA_APP_KEY=<production data key>
    WEBULL_DATA_APP_SECRET=<production data secret>

then restart:

    launchctl kickstart -k gui/501/ai.wybe.tbot

**What changes.** `_register_sources` additionally registers `webull_chain`,
critical, `group="option_chain"` -- the same group `cboe_delayed` is in. The
router's fetchers gain a `webull_chain` entry. Neither source is preferred by
list position: the router ranks BOTH every cycle by measured quality (design
§9-D2, the operator's decision, which overrides the design body's
first-past-the-bar reading -- "choose between alternatives by measured
quality every cycle, never by position in a list," CLAUDE.md §2).

**What the group does to the ladder (design §2/§9-D1).** With Cboe dead and
Webull healthy, the ladder no longer pins at L2_DEFENSIVE -- and the
symmetric case holds too: Webull dead, Cboe healthy, also does not pin. A
critical grouped source counts DEAD only when no member of its group is alive.
This is the fix for the live measured fact this design started from: Cboe has
been dead (frozen content, `staleness_s` 135,949) while answering HTTP 200,
which is not health.

**Do not arm this blind.** Run, read-only, outside the bot, for **at least 30
in-session cycles** (the sample floor, CLAUDE.md §5):

    ./.venv/bin/python scripts/measure_webull_chain.py

against every gate in design §7 (M1-M9): per-row age p90, the `quote_time`
vs `last_trade_time` question on illiquid rows, hot coverage ≥0.99 and how a
no-bid contract is represented, requests/latency against the sandbox's 30
requests/60s/endpoint limit, the stock print's age and its $ gap to Pyth, and
the listing's page coverage. Every gate is a **measurement**, not an opinion;
none of them are satisfied by this runbook, only by that script's output on
the day you arm it.

**`.env` line 43.** If `WEBULL_DATA_ENDPOINT` still carries an inline `#`
comment, fix that FIRST (§3) -- the reader refuses such a value rather than
mangling it into a bad hostname, and a refused reader means `TBOT_WEBULL_CHAIN`
does nothing however it is set.

## To turn either switch OFF

Remove the variable and restart. `TBOT_WEBULL_CHAIN` off removes `webull_chain`
from the source registry and the router's fetchers entirely -- not
deprioritised, absent, exactly as if this design had never merged
(`test_an_unarmed_host_built_a_router_that_differs_from_today`). Credentials
can stay where they are.

---

## 3. `.env` values are literal. No trailing comments.

Unchanged from the quotes-only version of this runbook and still the single
most measured failure mode here. The loader strips whitespace and quotes and
**deliberately does not strip a `#`** -- a secret may legitimately contain
one, and silently truncating a credential is a worse failure than the one it
would fix. So:

    WEBULL_DATA_ENDPOINT=api.webull.com      # only if y

sets the endpoint to the whole 31-character string, which is not a hostname,
and produces `Failed to resolve 'api.webull.com%20%20%20%20%20%20'` on every
request. Put the note above the value, never beside it:

    # only if you want production rather than sandbox
    WEBULL_DATA_ENDPOINT=api.webull.com

The reader refuses such a value (`endpoint_problem`) rather than dialling it;
the log names the variable and the character, and the source stays off for
the run rather than quietly falling back.

---

## 4. Standby switches (§11.3) -- every OTHER price source, explicitly

Webull is the primary price source once armed: chain and spot. Every other
source of the same price data has its own switch, default ON, read at
`build()` time:

    TBOT_STANDBY_CBOE=0            # remove Cboe's option chain entirely
    TBOT_STANDBY_PYTH=0            # remove Pyth's independent spot vote entirely
    TBOT_STANDBY_STOCKANALYSIS=0   # remove only the spot-consensus contribution

Removing a standby is a stronger statement than "Webull usually wins it" --
the source is never constructed and never asked. This is for proving
Webull-only behaviour deliberately, or shedding a paid feed, not for everyday
use: with `TBOT_STANDBY_CBOE=0` and Webull also down for a cycle, there is no
chain source at all that cycle, and with `TBOT_STANDBY_PYTH=0` the spot
rotation has no independent vote and no mark is ever corrected (design §3).
The default (unset, ON) is what "no single point of failure" (CLAUDE.md §6)
means in practice: every standby stays in the rotation and is used exactly
when it measures better than Webull that cycle.

`TBOT_ALLOW_MARKETDATA` is named in the design as an existing fourth standby
switch. As of this build it gates nothing: no marketdata.app client exists
anywhere in `src`. If one is added later, wiring its switch through this same
pattern (`_standby_on`, `src/tbot/app.py`) is the natural next step, not a
redesign.

---

## 5. What is still true after you turn the chain on

* **The 20-symbol cap stays** on every batched request; it is a server limit
  (HTTP 417 at 21), not a subscription tier.
* **No source is ever mixed into one snapshot.** A failed hot batch leaves its
  contracts absent, never filled from Cboe or an older book. Hot coverage
  below 0.90 and the whole cycle's book returns `None` -- the router then asks
  Cboe (or whichever standby is still on).
* **If Webull stops answering mid-session**, the chain builder raises
  `SourceNotDue` or returns `None` and the cycle continues on whatever
  standby is armed. The degraded mode is "ask the next source," never "no
  chain."
* **The quote overlay (`TBOT_WEBULL_QUOTES`) skips a book the chain already
  produced.** When the router's winning book is already `webull_chain`, the
  overlay returns it untouched rather than asking the same shared reader
  again for the same contracts (`test_the_overlay_asked_webull_about_its_own_
  book`) -- there is no gap left to fill, and asking again would spend against
  the one rolling per-host rate budget for nothing.
* **A live stock print can no longer read a frozen option feed as healthy.**
  For a source whose book is individually stamped per row (`age_measured`),
  the health record's content clock is that measurement directly, never the
  underlying stock's own print time (`test_a_live_stock_print_kept_a_frozen_
  option_feed_healthy`). Cboe's existing behaviour, which relies on the stock
  print because its own book carries only a flat assumed delay, is unchanged.

---

## 6. If it turns out the sandbox never honours the entitlement

A real possibility, stated before any money is spent measuring it: the
sandbox may report `delay_minutes: 15` whatever entitlement production holds.
Two free questions to Webull support settle it -- does OpenAPI market data
honour the consumer OPRA subscription, and does that apply to
`api.sandbox.webull.com` or production only. If either answer is "no," leave
`TBOT_WEBULL_CHAIN` off. The measured delayed case (design §7, M1: sandbox
p90 901-915s) still scores at roughly 0.71 -- right at the router's 0.70 bar
-- so Cboe (or whichever standby is armed) keeps winning most cycles even
armed, and that is the expected, safe outcome of an unentitled key, not a
bug.

---

## 7. Known gap, disclosed for whoever runs G5 (design §4/§6)

**`app.py`'s Nasdaq/Yahoo chain wiring was NOT removed by this build (G4/WB-4),
even though design §4's action table assigns that specific deletion (imports
at `app.py:95,113`; the `yahoo`/`nasdaq` client construction; the `_yahoo`/
`_nasdaq` fetcher closures; their two router entries) to G4.** It is a
deliberate, disclosed deviation, not an oversight the reviewer had to dig for:

* The matching deletions in `sources.py` (the `yahoo_chain`/`nasdaq_chain`
  `SourceSpec` rows), `nasdaq_chain.py` and `yahoo_chain.py` (the network
  client classes) belong to **G5** per the same table (design §4/§6), and
  none of those three files are in WB-4's file set.
* Cutting only the `app.py` side now, ahead of G5, would orphan those specs
  (still registered, no fetcher asking them) and would touch the ~40 test
  files that exercise `YahooChainClient`/`NasdaqChainClient`/`"yahoo_chain"`/
  `"nasdaq_chain"` directly against `sources.py`/`chain.py` rather than
  through `app.build()` -- the design's own table assigns "delete the client
  and spec assertions" in those tests to G5, not G4.
* **Zero live behaviour difference today, either way.** `yahoo_chain` and
  `nasdaq_chain` are both OFF by default (`_yahoo_allowed()`/
  `_nasdaq_allowed()` in `sources.py` read `TBOT_ALLOW_YAHOO`/
  `TBOT_ALLOW_NASDAQ`, both unset on this host, per the terms-of-service
  rule), and `_register_sources` already computes
  `critical=spec.critical and spec.enabled`, so a disabled source never pins
  the capability ladder regardless of whether its `app.py` wiring is deleted
  now or by G5. `_yahoo`/`_nasdaq` already raise `SourceNotDue` every cycle.

**For G5: this is the row you still owe against `app.py`.** Delete
`app.py:95,113` (the `YahooChainClient`/`NasdaqChainClient` imports), the
`yahoo`/`nasdaq` construction near `_register_sources`, the `_yahoo`/
`_nasdaq` fetcher closures, and their two entries in the `fetchers` list
inside `build()`, together with the matching `sources.py`/`nasdaq_chain.py`/
`yahoo_chain.py` removals and the test updates design §4's table lists for
those files.

