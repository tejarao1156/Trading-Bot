# Runbook — Webull, the only option-chain source

**Superseded by the operator's 2026-09-27 decision.** Earlier revisions of
this file described `TBOT_WEBULL_CHAIN` as an *optional* switch that added
Webull as a second chain source alongside Cboe, ranked every cycle by
measured quality. That is no longer the design. As of build group WO-C
(`docs/audit/DESIGN-webull-only-2026-09-27.md`, §0), **Cboe's delayed chain,
the Nasdaq chain and the Yahoo chain are removed entirely.** Webull is the
only option-chain source there is, whether or not `TBOT_WEBULL_CHAIN` is set.

This knowingly overrides CLAUDE.md §6, "no single point of failure," **for
option prices only**, on the operator's recorded instruction. The rule is not
waived, its degraded mode is redefined: see §2 below for exactly what happens
on a no-book cycle, and design §§3-4 for the full reasoning. The quotes
overlay (`TBOT_WEBULL_QUOTES`) is unaffected by any of this -- it still fills
gaps in whichever book the router returns, twenty symbols a request.

---

## 0. The credential rename (§11.1) -- read this even if you never touch a switch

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

Read ONLY by `tbot.data.webull_quotes` (the overlay AND the chain builder
share this one reader instance, design §5 of the prior revision, unchanged).
It can never reach the trading venue: `WebullQuotes` builds only a
`DataClient`, never imports `TradeClient`/`webull.trade`, defines no order
methods and holds no account id (`tests/test_webull_quotes.py`, AST-checked).
This is a structural guarantee CLAUDE.md requires separately from this
design: "Nothing built from Webull DATA keys may be able to trade."

**One rule that costs real money if broken, unchanged:** put data keys in
`WEBULL_DATA_APP_KEY`, never in `WEBULL_APP_KEY_PAPER`. On production the
quotes host and the real-money order host are the *same* endpoint,
`api.webull.com` -- the separation is enforced in code, not by hostname.

---

## 1. Every `.env` variable this build reads

| variable | required for | default | notes |
|---|---|---|---|
| `TBOT_ALLOW_WEBULL` | trading | off | read from the HOST environment before `load_dotenv`, never from `.env` alone |
| `TBOT_ALLOW_WEBULL_PAPER` | **nothing reads this** | — | not the arm switch, whatever its name suggests -- see the note just below the table |
| `WEBULL_APP_KEY_PAPER` / `WEBULL_APP_SECRET_PAPER` / `WEBULL_ACCOUNT_ID_PAPER` | trading | — | §0; the ONLY trading credential names read |
| `WEBULL_ENDPOINT_PAPER` | trading (optional) | `api.sandbox.webull.com` | any other host is refused, structurally |
| `WEBULL_REGION_PAPER` | trading (optional) | `us` | |
| `TBOT_WEBULL_QUOTES` | quote overlay | off | fills gaps in the chain; unaffected by this design |
| `TBOT_WEBULL_CHAIN` | **arms a REAL chain reader (§2)** | off | with it off, `webull_chain` is still the only registered chain source, and every cycle is a no-book cycle (§2) |
| `WEBULL_DATA_APP_KEY` / `WEBULL_DATA_APP_SECRET` | quotes AND chain | — | shared by both; read only by `tbot.data.webull_quotes` |
| `WEBULL_DATA_ENDPOINT` | quotes AND chain (optional) | `api.sandbox.webull.com` | **no inline `#` comment** -- see §3 below |
| `TBOT_STANDBY_PYTH` | **nothing. Read nowhere.** | — | The Pyth spot source was removed on 26 Nov 2026 (P1). If set, one boot WARNING says it is IGNORED and nothing else happens |
| `TBOT_STANDBY_STOCKANALYSIS` | spot standby | ON | `0` removes only the spot-consensus vote; the 5-minute/daily bar chart is unaffected |
| `TBOT_ALLOW_YAHOO` | Yahoo BAR fallback + 2 Yahoo news feeds only | off | no longer gates any option chain -- Yahoo's chain client is deleted (design §0/§2.2) |
| `TBOT_STANDBY_CBOE` | **nothing. Read nowhere.** | — | Cboe's chain is removed entirely (design §0). If set, one boot WARNING says so and nothing else happens |
| `TBOT_ALLOW_NASDAQ` | **nothing. Read nowhere** (once WO-B lands) | — | the Nasdaq chain is removed entirely (design §0). If set, one boot WARNING says so |
| `TBOT_ALLOW_MARKETDATA` | named but not wired | — | no marketdata.app client exists in `src`; this build reads nowhere and gates nothing |

**`TBOT_ALLOW_WEBULL_PAPER` does nothing (F2.4).** It reads as though it
should arm the paper venue, and an operator's `.env` has historically carried
it -- but the arm switch is `TBOT_ALLOW_WEBULL`, set in the plist, and it is
the ONLY name `src/` or `scripts/` reads for that decision. Setting it, alone,
changes nothing; do not treat its presence or absence as evidence of whether
the paper venue is armed.

**`TBOT_STANDBY_CBOE` and `TBOT_ALLOW_NASDAQ` are leftover names, not live
switches.** A host that still carries either one from before 2026-09-27 is
not misconfigured -- `build` logs exactly one WARNING per leftover switch it
finds set, naming it, and changes nothing else. There is no way to bring
Cboe or Nasdaq's option chain back short of a reviewed code change: they are
deleted, not merely defaulted off.

---

## 2. What happens with Webull as the only source (design §§2-4)

### 2.1 The switch's remaining job

`TBOT_WEBULL_CHAIN` used to choose between "Webull is a candidate" and
"Webull does not exist." Now `webull_chain` is **always** the router's only
fetcher and is **always** registered, critical, in the capability ladder
(`_register_sources`, unconditional). What the switch still controls is
whether a REAL reader gets built:

* **Unset, or set with no usable `WEBULL_DATA_*` credentials:**
  `webull_chain_builder` stays `None`. Every cycle, `_webull_chain` returns
  `None` (never `SourceNotDue`), so `get_chain` records a real FAILURE with
  the detail `"not armed: TBOT_WEBULL_CHAIN unset or the data reader could
  not be built"`. With no prior success, the FIRST such cycle makes the
  source DEAD (`health.py:448`) and pins the ladder at **L2_DEFENSIVE** --
  not "all observed sources healthy". This is
  deliberate (design §3.1): before this design an unbuilt-but-unregistered
  source stayed at health UNKNOWN forever, which read as no impairment at
  all. With no other chain source left, "chose not to call it" and "have no
  option book" are the same fact, and the second one must show as degraded.
* **Set, with usable credentials:** the real `WebullChainBuilder` is
  constructed and asked every cycle. A refused cycle (coverage below the
  0.90 floor, parity refused, etc.) records the BUILDER's own reason (e.g.
  `"hot coverage 31% (200/640)"`) as the health detail, not a generic
  constant.

Restarting after either change:

    launchctl kickstart -k gui/501/ai.wybe.tbot

### 2.2 The no-book minute, consumer by consumer (design §3.3, §4)

The book is never mixed and never invented. On a refused or not-asked cycle,
`latest["chain"]` simply keeps whatever it last held, and its age keeps
growing -- there is no ceiling on how old that gets.

| consumer | what happens |
|---|---|
| **Entries** | None. "no chain snapshot this cycle: nothing to open against" is recorded as a refusal, whatever the capability level. |
| **Marks** | Held contracts are priced from the frozen history (bounded at the last 4 books received) with their real age reported (`Mark.effective_age_s`, visible on `/api/freshness`). |
| **Exits and stops** | **Keep running**, off the frozen history, priced at any age -- design decision D1. Refusing to act on a stale mark cost -$54,470 over 139,000 replayed positions; a ceiling here would also strand the session-end flatten. Once the exit's own quote passes 300s old, a `"HELD ON A STALE BOOK"` finding fires every cycle (engine.py, WO-G) -- visibility, never a delay or a withheld order. |
| **The capability ladder** | `webull_chain` is critical and alone in its group (a one-member group behaves exactly like an ungrouped source). DEAD pins **L2**; DEGRADED pins **L3** (which, in learning mode, still opens positions at half size -- only L2 and below stop entries). |
| **The dashboard** | The header level, `/api/health`, `/api/blockers`, and every held contract's `effective_age_s` on `/api/freshness` all move with the outage. A retained book's age on the page is the true elapsed time since it arrived, not its ingest-time age frozen in place (WO-D). |

### 2.3 The clamp on how old a book may be for a NEW entry (D3)

`max_chain_staleness_s` -- historically 1200s, tuned for a 15-minute-delayed
feed -- is now clamped in `build()`, after the settings-table overlay, to
**at most 300 seconds** (`min(configured, 300.0)`), whatever a settings row
or the shipped default says. One boot WARNING names the clamp when it
actually lowers a value. This lines the entry gate up with the point at which
the capability ladder itself calls a Webull-only book DEAD (5x its expected
60-second cadence), so an entry can never be licensed against a book the rest
of the system has already stopped trusting.

### 2.4 The ladder cadence is provisional

`webull_chain` is judged against `WEBULL_CHAIN_EXPECTED_GAP_S` = **60.0
seconds** (`src/tbot/app.py`), not the old 900s sandbox-delayed figure. This
is a stand-in for the measured p90 of in-session `webull_chain.staleness_s`
over at least 30 in-session cycles (design gate M2) and must be replaced by
that measurement once it exists, never re-derived from memory.

---

## 3. `.env` values are literal. No trailing comments.

Still the single most measured failure mode here. The loader strips
whitespace and quotes and **deliberately does not strip a `#`** -- a secret
may legitimately contain one, and silently truncating a credential is a worse
failure than the one it would fix. So:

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

## 4. The remaining standby switches -- spot only, chain has none left

Webull is the primary spot source. The one OTHER source of the same spot data
still has its own switch, default ON, read at `build()` time:

    TBOT_STANDBY_STOCKANALYSIS=0   # remove only the spot-consensus contribution

Removing a standby is a stronger statement than "Webull usually wins it" --
the source is never asked. With `TBOT_STANDBY_STOCKANALYSIS=0` the spot rotation
has no independent vote and no mark is ever corrected.

*26 Nov 2026 (P1): the Pyth spot source was removed.* There was a second switch,
`TBOT_STANDBY_PYTH=0`, which removed Pyth's independent vote. Pyth answered HTTP 403
to every price request from 28 Sep 2026, so the source was deleted with its client,
parser and key reader, and the variable is read nowhere. A host that still sets it
gets one boot WARNING that says it is IGNORED; the line can be deleted. A `PYTH` or
`PYTH_API_KEY` line in `.env` is read by nothing either.

There is no `TBOT_STANDBY_CBOE` equivalent for the option chain any more: it
would need an alternative to fall back to, and there isn't one (design §0).
See §2 above for what actually happens instead.

`TBOT_ALLOW_MARKETDATA` is named in the prior design as an existing fourth
spot standby switch. As of this build it gates nothing: no marketdata.app
client exists anywhere in `src`.

---

## 5. If it turns out the sandbox never honours the entitlement

A real possibility, stated before any money is spent measuring it: the
sandbox may report `delay_minutes: 15` whatever entitlement production
holds. Two free questions to Webull support settle it -- does OpenAPI market
data honour the consumer OPRA subscription, and does that apply to
`api.sandbox.webull.com` or production only. Since there is no fallback chain
source any more, an unentitled key means every cycle is priced off a
15-minute-delayed book that the D3 clamp (§2.3) will refuse for entries past
300 seconds -- effectively no entries at all, not a quiet downgrade. Confirm
entitlement before arming in production.

---

## 6. Superseded / resolved: the prior "known gap" section

Earlier revisions of this file (written for design
`docs/audit/DESIGN-webull-primary-chain.md`, build group G4/WB-4) disclosed a
known gap: `app.py`'s Nasdaq/Yahoo chain wiring had not yet been removed.
That gap is resolved by this build (WO-C): `app.py` no longer imports
`NasdaqChainClient`, `YahooChainClient`, `CHAIN_SOURCES` or `fetch_chain`,
and the router's only fetcher is `webull_chain`. The matching deletions in
`sources.py`, `nasdaq_chain.py` and `yahoo_chain.py` themselves (the network
client classes and `SourceSpec` rows) are build group **WO-B**, which runs
after this one merges -- until then, those modules exist on disk but nothing
in `app.py` calls them.
