"""Webull option quotes -- read-only, and structurally incapable of trading.

**Why this file exists.** No free chain this bot reads publishes quote sizes or
a real quote timestamp. Webull publishes both, on the free tier, before any
subscription.

**Two corrections to the case originally made for this file**, kept because the
first version of this docstring made both mistakes:

*It is NOT why every round trip is a one-lot.* `quantity = 1` is hardcoded in
the live decision path (`compute/decision.py:722`) and deliberately so -- "Size
comes from the threshold being cleared, not from how far above it the score
sits". Quote sizes replace the simulator's `assumed_size_when_unknown` in FILL
modelling, so they make a modelled fill honest; they will not produce a two-lot
until that line changes.

*It does NOT make the chain fresher.* The free tier reports
`delay_minutes: 15` -- 900 seconds, the same delay `nasdaq_chain` already
assumes, and OPRA licenses real-time, so nothing here is real-time and nothing
here may be described that way. What it adds is that the number is MEASURED
rather than asserted: queried read-only 2026-09-19T19:35Z, `age_is_measured` is
0 on all 6,159 rows of the live `chain_summary` and Nasdaq's `data_age_s` is
exactly 900 on all 5,417 of its own. R9's freshness gate has never fired: 0 of
the 5,025 rejections in that store carry `R9`, across 2,202 distinct cycle
stamps. It could not, because it was comparing one constant against another.

That is the gain -- a real stamp, not a newer price -- **and it now reaches the
gate**, which it did not in the first draft of this feature. Every `OrderIntent`
in the tree sets `quote_age_s` from `ChainSnapshot.quote_age_for(quote)`, the
worse of the book's declared age and any venue stamp on *that contract*, rather
than from `snapshot.data_age_s`. Measured on 2026-09-19 with a modelled perfect
vendor: of the 20 contracts asked about, R9 refuses 0 at a stamp of 900s or
1,200s and all 20 at 1,800s and beyond, on both the live Nasdaq book and the
captured Cboe one.

It changes nothing today. The venue ships disarmed, so nothing carries a stamp
-- all 174 files in the option-book store are 39 columns and not one has a
`quoted_at` -- and `quote_age_for` returns `data_age_s` unchanged for an
unstamped row. The wiring is what makes the gate able to bite once a stamp
exists, not a change in what it currently refuses.

Measured against ``api.sandbox.webull.com`` on 2026-09-18 with the operator's
existing credentials -- one contract, HTTP 200::

    bid 1.40 / ask 1.42     bid_size 1 / ask_size 2
    delta 0.2627  gamma 0.037  theta -0.5023  vega 0.1079  imp_vol 0.2663
    open_interest 3270      quote_time 1789761599000     delay_minutes 15

Against the bot's own chain for the same contract at the same moment: premium
1.41 vs 1.41, open interest 3270 vs 3270, delta 0.2685 vs 0.2627. It agrees, so
it is a credible source rather than a second opinion that needs settling -- and
it carries the two fields the others cannot.

---

**THE SAFETY CONSTRAINT, and it is the whole design.**

The operator's intent is real market data with paper execution. That is sound,
and it is dangerous for one reason that was measured here rather than assumed:

    api.webull.com          HTTP 401 with sandbox keys, and it is the
                            REAL-MONEY TRADING host
    data-api.webull.com     does not respond
    quotes-api.webull.com   does not resolve

An earlier plan recorded ``data-api.webull.com`` as a quotes-only host, so that
production credentials could be confined to somewhere harmless. **That host does
not work.** Production quotes and production orders come from the same endpoint,
so the confinement cannot be done by hostname and must be done in code.

Hence: this class builds ``DataClient`` and nothing else. It imports no
``TradeClient``, defines no ``submit``, ``place``, ``cancel`` or ``preview``, and
holds no account id -- there is no account for an order to be placed against.
``test_webull_quotes.py`` asserts each of those by parsing this module's AST, so
the guarantee fails the build rather than relying on anyone remembering it.

**Credentials are separate on purpose.** This reads ``WEBULL_DATA_APP_KEY`` and
``WEBULL_DATA_APP_SECRET``, never the ``WEBULL_APP_KEY`` the broker trades with.
Production data keys are therefore never in the same variable as the sandbox
trading keys, and the trading adapter cannot pick them up by accident.

**It ships disarmed.** ``from_env`` returns ``None`` unless
``TBOT_WEBULL_QUOTES`` is set on the host, matching ``TBOT_ALLOW_WEBULL`` and
``TBOT_PROTECTIVE_ORDERS_ENABLED``: arming is a host action, never a shipped
default, so a container or a CI run cannot reach a venue nobody asked it to.

**What calls this, since 2026-09-19.** ``app.build`` constructs it once from
the host environment -- ``None`` unless armed -- and ``get_chain`` asks it for
:meth:`WebullQuotes.overlays` on the contracts under consideration, at most
twenty, once a cycle. The answer goes to :func:`tbot.data.quote_overlay.apply_overlay`,
which decides what may be taken from it; the trading loop holds no type from
this module beyond the reader itself, and never sees a Webull row.

It is **not** in the router's source list and must not be. The router chooses
between books, and twenty symbols a request cannot produce one.

**What the wiring is measured to be worth**, on a real live Nasdaq book of
2,293 contracts, 2026-09-19, with the vendor answering all twenty perfectly::

    greek coverage  0.732 -> 0.736     data 0.641 -> 0.642    trade score x1.002
    open interest filled on 9 rows, sizes on 20, stamps on 20
    R3-liquid contracts in the book   482 -> 491

and, if ``quote_time`` turns out to date a TRADE rather than a quote, so that
the stamp comes back past the 1,200-second staleness ceiling::

    data 0.641 -> 0.554                               trade score x0.864

That second row is why the freshness half of this is not a free win and why
the source ships disarmed. See ``docs/RUNBOOK-enable-webull-data.md`` for the
one in-session check to run before arming it.

---

**A configured endpoint is not a dialled endpoint.** ``.env`` line 43 carries
an inline comment, and ``.env`` values are literal, so ``WEBULL_DATA_ENDPOINT``
arrives here as ``'api.webull.com      # only if y'`` -- 31 characters, not a
host. :func:`endpoint_problem` refuses it by name and ``from_env`` returns
``None`` rather than quietly dialling the sandbox default instead, because a
book read from a venue the operator did not configure is a provenance lie.

**This does not make the source usable**, and nothing here should be read as
claiming it does. Two independent blockers were measured; this removes the
second. The first is the credential: ``api.webull.com`` and
``api.sandbox.webull.com`` both answered
``{"error_code":"UNAUTHORIZED","http_status":401}`` to the ``WEBULL_DATA_*``
pair -- measured 2026-09-19 by the session that filed
``docs/PRD-databento-realtime-and-today.md``, and NOT re-run since, because
re-running it means asking a venue. What was re-measured here is the shape of
the pair: ``WEBULL_DATA_APP_KEY`` is 21 characters and
``WEBULL_DATA_APP_SECRET`` 24, against the working TRADING pair's 35 and 32.
Fixing the typo turns "cannot resolve" into "401". That is a better error, not
a working source.

---

**Two more read-only methods, added for the primary-chain design
(`docs/audit/DESIGN-webull-primary-chain.md` G1), and nothing else.** The
chain builder (`webull_chain.py`, a separate module, G2) needs the option
listing and the equity print; this file is the only one with a route to
either, so :meth:`WebullQuotes.list_contracts` and
:meth:`WebullQuotes.stock_snapshot` live beside :meth:`snapshot` rather than
in a second client that would duplicate the credential handling, the breaker
and the safety constraint above. Nothing about the safety argument changes:
both are read operations on ``DataClient``, no ``TradeClient`` is imported,
and the AST tests that guard this file cover the whole module, not one
method.

**``TBOT_WEBULL_CHAIN`` is a second, separate arm switch.** Design §5: one
reader instance is built when *either* ``TBOT_WEBULL_QUOTES`` or
``TBOT_WEBULL_CHAIN`` is set on the host, so the overlay and the chain share
one instance and therefore one per-host breaker -- a rate limit tripped by
the chain's listing calls must also stop the overlay's snapshot calls, and
the reverse. :func:`armed_for` is the one function that answers "which of the
two was asked for", read by both this class and, per the design, by
``app.py``; keeping that answer in one place is what stops the question ever
having two answers.
"""

from __future__ import annotations

import datetime as dt
import functools
import logging
import math
import os
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from tbot.compute.timeto import market_date
from tbot.data.bars import Bar, BarSeries, _finite_or_nan
from tbot.data.chain import OptionQuote, parse_occ_symbol
from tbot.data.held_read import (
    HELD_AUTH_RETRY_S,
    HELD_RATE_LIMIT_LADDER_S,
    HELD_RATE_LIMIT_WAIT_WORDS,
    held_refusal_words,
)
from tbot.data.quote_overlay import Overlay
from tbot.market_calendar import ET, session_for

__all__ = [
    "ARM_KEY",
    "BREAKER_COOLDOWN_S",
    "BREAKER_THRESHOLD",
    "DEFAULT_DATA_ENDPOINT",
    "HELD_AUTH_RETRY_S",
    "HELD_EPISODE_ERROR_AFTER_S",
    "HELD_EPISODE_ERROR_EVERY_S",
    "HELD_EPISODE_GAP_S",
    "HELD_EPISODE_SUMMARY_S",
    "HELD_RATE_LIMIT_FORGET_S",
    "HELD_RATE_LIMIT_LADDER_S",
    "HELD_READ_THROUGH_TIMEOUT_PAUSE",
    "MAX_SYMBOLS_PER_REQUEST",
    "OPEN_READING_MAX_AGE_S",
    "RATE_LIMIT_HTTP_STATUS",
    "STRADDLE_HOLD_S",
    "TBOT_WEBULL_BARS",
    "TBOT_WEBULL_CHAIN",
    "TIMEOUT_COOLDOWN_BASE_S",
    "WATCH_BACKOFF_S",
    "BarFetch",
    "HeldSnapshotOutcome",
    "OpenBasis",
    "StockPrint",
    "VendorOpen",
    "WebullQuotes",
    "armed_for",
    "breaker_cooldown_s",
    "breaker_deadline",
    "classify_failure",
    "cutoff_after_failure",
    "endpoint_problem",
    "held_read_pause_words",
    "open_basis",
    "open_basis_from_reader",
    "overlay_from_snapshot",
    "quote_from_snapshot",
    "straddled",
    "vendor_open_reading",
]

log = logging.getLogger(__name__)

ARM_KEY = "TBOT_WEBULL_QUOTES"
"""Host switch. Absent or empty means this source does not exist.

Read from the environment rather than from configuration, and read the same way
`TBOT_ALLOW_WEBULL` is: a value in a settings table is a value a deploy can
carry to a machine that never agreed to it. Arming a venue is a host action.
"""

TBOT_WEBULL_CHAIN = "TBOT_WEBULL_CHAIN"
"""The chain builder's own switch (design §5), read the same way as `ARM_KEY`.

Kept as a second name rather than reusing `ARM_KEY`, because `armed_for`
below has to be able to say which of "the overlay" and "the chain" a host
actually asked for even though, once either is set, `from_env` builds the one
reader both features share.
"""

TBOT_WEBULL_BARS = "TBOT_WEBULL_BARS"
"""The 1-minute stock-bars feed's own switch (WEBULL-BARS design section 8, WB-A).

A third name, for the reason `TBOT_WEBULL_CHAIN` is a second one: `armed_for`
must be able to say which feature a host asked for, even though `from_env`
builds the one shared reader (one credentialed client, one per-host breaker)
once any of them is set. ``shadow`` and ``1`` arm it; the design's rollout
(shadow, then on) is decided by whoever reads it, not here. **Unset on every
host today, and nothing under ``src/`` reads the answer yet (WB-D wires it)**,
so arming it changes nothing until then. **For WB-D:** `from_env` builds the
shared reader on this switch alone, and `app.build` treats any built reader as
"measured quotes armed" (it logs that and passes the reader to the overlay, which
today returns a Webull-chain snapshot unchanged). Gate anything that must mean
"the overlay was asked for" on ``"quotes" in armed_for(env)``, not on the reader
existing. It reads exactly like its siblings:
``0``, ``false``, ``off`` and ``no`` disarm
(`test_an_explicit_off_spelling_armed_the_bars_switch`).
"""


_OFF_SPELLINGS = frozenset({"0", "false", "off", "no"})
"""Explicit ways a host writes a switch OFF, checked before "non-empty arms".

**The mistake this exists to stop, found in WB-4 review (N1).** `armed_for`
used to read *any* non-empty string as armed -- so an operator who wrote
``TBOT_WEBULL_CHAIN=0`` (or ``false``, ``off``, ``no``) to keep the chain
builder disarmed instead **armed** it, because the string ``"0"`` is
non-empty. That is exactly the shape of mistake `broker/registry.py`'s
`_switched_on` already guards for `TBOT_ALLOW_WEBULL`: "an operator who wrote
``TBOT_ALLOW_WEBULL=false`` to disarm the venue armed it." A switch that
guards a venue must fail closed on the spellings an operator actually writes
to mean "off", not just on absence and whitespace.
`test_an_explicit_off_spelling_armed_the_chain_switch` and
`test_an_explicit_off_spelling_armed_the_quotes_switch` are named after this.

Case-insensitive and trimmed, matching how the rest of this switch is read.
This is deliberately a *blocklist*, not the allowlist `_switched_on` uses --
`armed_for`'s own docstring already promised "a non-empty string arms,
anything else does not", and CLAUDE.md's working practice is to build exactly
what a section specifies, no more. Widening this to an allowlist (only
``1``/``true``/``yes`` arm) is a bigger behaviour change than the reported
mistake calls for and is left to whoever owns that decision.
"""


def _switch_value(raw: object) -> str:
    return str(raw if raw is not None else "").strip().lower()


def armed_for(env: dict | None = None) -> frozenset[str]:
    """Which of ``{"quotes", "chain", "bars"}`` this host's environment arms.

    All three switches are read the same way: a non-empty string that is not one
    of :data:`_OFF_SPELLINGS` arms, anything else -- absent, ``""``,
    whitespace, or an explicit off spelling -- does not. This is the one
    place that decision is made; `WebullQuotes.from_env` and (per design §5)
    `app.py` both read it rather than each re-deriving it, so "is this host
    armed for the chain" cannot have two different answers.

    The two names stay in the *returned set* even though `from_env` collapses
    them into one built reader -- "arming the chain switch also arms the
    overlay" is a true and deliberate consequence of sharing one instance and
    one per-host breaker (design §5), but a caller that only asked for the
    chain should still be able to tell that quotes were never explicitly
    requested.
    """
    e = os.environ if env is None else env
    armed: set[str] = set()
    if _switch_value(e.get(ARM_KEY)) not in ({"", *_OFF_SPELLINGS}):
        armed.add("quotes")
    if _switch_value(e.get(TBOT_WEBULL_CHAIN)) not in ({"", *_OFF_SPELLINGS}):
        armed.add("chain")
    if _switch_value(e.get(TBOT_WEBULL_BARS)) not in ({"", *_OFF_SPELLINGS}):
        armed.add("bars")
    return frozenset(armed)


DEFAULT_DATA_ENDPOINT = "api.sandbox.webull.com"
"""Where quotes are read from unless the host says otherwise.

The SANDBOX by default, deliberately, even though the sandbox declares
`delay_minutes: 15`. The production endpoint is `api.webull.com`, which is also
where real-money orders go, so pointing at it is a decision an operator makes
explicitly through `WEBULL_DATA_ENDPOINT` -- never a default this file chose for
them.
"""


def endpoint_problem(endpoint: str) -> str | None:
    """Why ``endpoint`` cannot be a hostname, or ``None`` when nothing says so.

    **The trap this exists for is live in the operator's own file.** ``.env``
    line 43 reads::

        WEBULL_DATA_ENDPOINT=api.webull.com      # only if y

    ``load_dotenv`` (``storage/postgres.py``) strips whitespace and quotes and
    *deliberately* does not strip an inline comment: a secret may legitimately
    contain ``#``, and silently truncating a credential is a worse failure --
    silent, and security-relevant -- than the one it would fix. So the value
    this module receives is the literal 31-character string
    ``'api.webull.com      # only if y'`` (MEASURED 2026-09-19 by re-running
    ``load_dotenv``'s own parse over the file; the PRD says 35, which is wrong).

    **What that string becomes** (MEASURED here, offline, by handing the URL the
    SDK would build to ``requests``' own ``PreparedRequest.prepare_url``)::

        https://api.webull.com%20%20%20%20%20%20/#%20only%20if%20y/api/...

    -- the spaces are percent-encoded into the *host* and everything from the
    ``#`` becomes a fragment, which is why the live failure on 2026-09-18 read
    ``Failed to resolve 'api.webull.com%20%20%20%20%20%20'``. Once a cycle,
    caught and logged as "snapshot failed", with nothing naming the cause.

    **Deliberately narrow.** This rejects what certainly is *not* a hostname
    rather than trying to decide what is one, because a false rejection would
    silently delete a source that works. Whitespace, ``#`` and control
    characters cannot appear in a host name under any reading. A scheme can:
    ``webull/core/http/response.py`` prefixes ``https://`` only when the host
    does not already start with one, so ``https://api.webull.com`` is a
    configuration the SDK accepts verbatim and this must not refuse it. A port
    is untested -- the SDK appends its own -- and is left to fail at the vendor,
    where the answer is real rather than guessed here.

    The reason is returned rather than a bare ``False`` because "invalid" does
    not tell an operator which of the three things they typed is the problem.
    """
    if not endpoint:
        return "it is empty"
    # '#' is tested before whitespace deliberately. The live value fails both,
    # and "it contains whitespace" sends the operator hunting for a stray space
    # while the actual cause -- a comment that became part of the value -- goes
    # unnamed. The reason an operator reads first should be the one that tells
    # them what to do.
    if "#" in endpoint:
        return ("it contains '#' (an .env value is literal, so a trailing "
                "comment is part of it)")
    if any(ch.isspace() for ch in endpoint):
        return "it contains whitespace"
    if any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in endpoint):
        return "it contains a control character"
    return None


_CATEGORY = "US_OPTION"

MAX_SYMBOLS_PER_REQUEST = 20
"""The venue's hard cap, enforced server-side. Measured 2026-09-18:

    n=1    HTTP 200    140 ms
    n=10   HTTP 200    152 ms
    n=20   HTTP 200    231 ms
    n=25   HTTP 417    ILLEGAL_PARAMETER: "symbols size must be between 1 and 20"

The SDK's own docstring agrees -- "For each request, up to 20 symbols can be
subscribed" -- and the server returns 417 rather than truncating.

**This is the number that decides Webull cannot replace the chain.** The live
chain snapshot holds 2,212 contracts, which is 111 requests per cycle at 25.6
seconds of a 60-second budget, sustained all session, to replace a source that
answers in one request today. This repository has already measured what one slow
source does to the cycle: 8 of 22 cycles took 601 seconds against a 60-second
budget and the dashboard reported the bot as not running.

So this source supplements the contracts under consideration -- one request,
231 ms -- and the full chain stays where it is. `snapshot` chunks rather than
trusting its caller to remember, because a 417 mid-session is a source that
silently stops answering.
"""

CONNECT_TIMEOUT_S = 2.0
READ_TIMEOUT_S = 3.0
"""Every network call has a timeout, and this one sits inside a cycle budget.

They were 5.0 and 15.0, which was right while nothing in the loop called this
module: a standalone script can afford to wait twenty seconds. The loop cannot.
``engine.ingest_deadline_s`` is 15 seconds and the live log already carries
``ingest over budget: the chain took 15.4s against a 15s ingest budget``, so a
*supplement* that could add twenty more would make itself the reason a cycle
overran -- the exact failure the crawl-delay rule was written for.

Measured against the venue on 2026-09-18: n=1 140 ms, n=10 152 ms, n=20 231 ms.
Five seconds of total patience is 22x the worst of those, so a normal answer is
nowhere near the limit and only a hanging host reaches it. A caller that wants
to wait longer -- ``scripts/compare_webull_chain.py`` -- passes its own.
"""


BREAKER_THRESHOLD = 3
"""Consecutive failed requests after which this reader stops dialling.

"Every network call has a timeout and a per-host breaker." This one had the
timeout and not the breaker. On 2026-09-19 the armed reader failed 16 times in
a row, fast, against a malformed production endpoint -- the host that also takes
real-money orders -- and asked again on every chain fetch until it was disarmed
by hand. The app's own overlay cooldown never fired, because it only trips on
an answer that takes longer than ``QUOTE_OVERLAY_BUDGET_S``, and a DNS failure
is quick.

Three rather than one so that a single timeout on a working venue costs one
cycle's supplement and nothing more. The chain the bot trusts is untouched
either way: an open breaker means "no sizes this cycle", never "no chain".
"""

RATE_LIMIT_HTTP_STATUS = 429
"""A 429 opens the breaker on the first one, never waiting for
:data:`BREAKER_THRESHOLD` consecutive failures.

**Named after what asking again looks like.** The SDK builds a fresh
`requests.Session` per call, `auto_retry` pinned `False` (F8), so nothing
below this file already waits or backs off -- three failed requests against a
host that is actively rate limiting means three requests sent while it was
already saying no, not three attempts to find out. `test_a_rate_limited_
venue_was_asked_again_in_the_same_cycle` reinstates the old threshold-only
rule and watches a 20-symbol-per-request cycle (which chunks into several
calls, `MAX_SYMBOLS_PER_REQUEST`) keep dialling a host that has already
answered 429 once.
"""

BREAKER_COOLDOWN_S = 900.0
"""How long an open breaker leaves the host alone before one probe.

Fifteen minutes. A probe that fails re-opens it at once rather than granting
another ``BREAKER_THRESHOLD`` attempts, and a probe that succeeds closes it
fully. The state is in memory only, so a restart closes it: the first cycle
after boot asks once, which is the same one request a fresh arming would make.

Since group O-B this is the cooldown for a 429 and for every failure that is not
purely a timeout, and the ceiling of the escalating timeout cooldown
(:data:`TIMEOUT_COOLDOWN_BASE_S`): a 429 means STOP and keeps the full fifteen
minutes exactly as before. Since group BRK-CONN "purely a timeout" reads "purely
timeouts and connection errors": a 5xx, a 401 and anything unclassified, alone or
inside a run of the transient kinds, still take the full fifteen minutes.
"""

TIMEOUT_COOLDOWN_BASE_S = 30.0
"""The first cooldown after a run made ONLY of timeouts and connection errors
(group O-B; connection errors added by group BRK-CONN).

**Named after what it cost.** On 2026-10-01 at 09:30:09, :11 and :13 ET three
read timeouts (``read timeout=2.0``) in one cycle opened the breaker for the full
900 s: hot coverage fell to 44 % and the chain returned nothing until 09:46:07,
so the recorded book has no 1 Oct open. It happened on 1 of the 4 recorded
Webull mornings. The 900 s exists because a 429 means STOP; a slow answer is
not a refusal.

So a run of timeouts, and ONLY timeouts (and, since BRK-CONN, connection errors;
see below), waits :data:`TIMEOUT_COOLDOWN_BASE_S`,
then twice that on each further consecutive opening (30, 60, 120, 240, 480 s),
capped at :data:`BREAKER_COOLDOWN_S`: a persistent outage converges on the old
behaviour instead of probing a struggling host forever. The cycle is 60 s, so
30 s means the very next cycle asks again.

**Connection errors are included (group BRK-CONN).** ``classify_failure`` returns
``FAILURE_CONNECTION`` for an ``SDK.HttpError`` whose text does not say "timed
out": a DNS failure ("Failed to resolve"), a refused or reset connection. On 1 Oct
09:30:09-:13 the chain was dark until 09:46:07 behind three of them; a DNS burst
is the same class of transient as a slow read, and the rehearsal found that three
DNS errors at 09:30 still took the full 900 s because the ladder knew only
timeouts (``docs/audit/research/monday-rehearsal.md`` section 6, row BRK-CONN;
WB-D follow-up Q7). So a run made only of timeouts and connection errors, in any
mix, takes this ladder on both breakers. Nothing else moves: a 429 keeps exactly
900 s, and a 5xx, a 401 and anything unclassified keep 900 s too, alone or inside
a run of the transient kinds (unknown stays conservative). The cut-off below is
untouched, and the ladder only ever shortens, so "never later than the old rule"
still holds for requests made while the machine is awake;
``tests/test_the_breaker_survives_sleep_and_dns.py`` re-sweeps it for DNS. Across
a SLEEP that claim was proved only with the network up at the wake, and was wrong
without it: see :data:`QUIET_RUN_GAP_S` for what bounds the wake.

**The budget, measured (``tests/test_the_open_time_breaker_darkness.py``).**
After the opening burst the breaker lets a request through only when a cooldown
ends (it stays half open: the failure count is not reset when the cooldown ends,
so a failed probe re-opens at once). In the chain's real call order a recovery
attempt is 1 stock print plus up to 3 option batches, and each endpoint climbs its
own ladder. Over a persistent two-hour outage with 60 s cycles: a whole host
timing out sends 15 requests (the old rule 10), at most 3 in any 60 s; the option
endpoint alone sends 48 (old 32), at most 4 in any 60 s; the bars send 14 (old 10),
at most 1 in any 60 s. All far inside the 60 per 60 s that the builder's limiter
enforces (``webull_chain.SNAPSHOT_REQUESTS_PER_60S``; at the time of this note the vendor
limit was 60 and the cap was the same number, operator decision 27/28 Oct 2026, and on
17 Nov 2026 the cap became 240 -- see that constant's own docstring).

**The partly answering endpoint, measured through the REAL builder (round 3, the
second review's concern C2).** The stock print answers, the first option batch of
each cycle answers and every later batch times out, for one hour of 60 s cycles.
The builder hands the reader ONE 20-symbol batch per ``snapshot`` call
(``webull_chain.py``, ``_ask``), so each answered batch is a complete answer to
its call and the endpoint's climb is forgotten every cycle: **240 option requests
an hour (301 requests in all), at most 4 option and 6 requests in any 60 s**,
against the old rule's 16 an hour. That is 15 times the old rule and still far
inside the 60 per 60 s cap, so it is bounded and not a ban risk, but it is the
true figure; round 2 wrote "32 an hour", which production never reached (the
``forget`` argument below only takes effect for a caller that passes several
batches in ONE ``snapshot`` call, which is ``overlays()`` and nothing in the
Webull-only chain). ``test_a_partly_answering_endpoint_through_the_real_builder_
stayed_inside_the_stated_bound`` pins the figures through the builder.

Every other failure, and any 429 at any moment, keeps :data:`BREAKER_COOLDOWN_S`.

**The cut-off is the OLD rule's own deadline (rounds 2 and 3,
:func:`breaker_deadline`).** The ladder sums to 930 s, and each endpoint starts its
own climb, so on its own it can keep a breaker shut LONGER than the flat rule: a 13
minute outage kept the chain dark five minutes past the old 09:46. Round 2 cut a
run of timeouts at its first opening + 900 s, but followed what the NEW reader saw,
and three other shapes (a flap, a request that straddled the cut-off, a 5xx on a
ladder probe) were still dark longer, up to 900 s. Round 3 follows what the OLD
rule saw, which is nothing between its opening and its deadline: the first opening
of a run sets the cut-off at that opening + 900 s; no opening except a 429 keeps the
breaker shut past it; only a request SENT at or after it moves it (a failure: to
that failure + 900 s) or ends the run (an answer); a request sent before it changes
nothing, however it ends and whenever it is recorded. Per breaker. A 429 at any
moment holds exactly 900 s. Guarded against an embedded reference model of the old
rule over random event sequences by ``test_the_new_breaker_was_never_later_than_the_
old_one_for_any_event_shape``.

**What is not exactly the old rule's schedule.** A request sent before the cut-off
and recorded after it (a slow one) leaves the old rule's follow-up requests of the
same cycle behind the cut-off for no reason but that it was slow; the breaker is
held :data:`STRADDLE_HOLD_S` (15 s) after it, whether or not it opened the breaker,
so the next cycle's probe is the old rule's own. And a 429 drawn by a ladder probe that the
old rule would never have sent holds the full 900 s from that moment (the operator's
rule, "a 429 means STOP"), which can be later than the old rule's own probe.

**The escalation is kept per endpoint, not per breaker.** The breaker is shared
by ``snapshot``, ``list_contracts`` and ``stock_snapshot``, and the chain builder
calls ``stock_snapshot`` first every cycle, so after a cooldown that call is the
probe. A success on one endpoint closes the breaker but forgets only THAT
endpoint's escalation: an option snapshot that keeps timing out while the stock
snapshot answers still climbs 30, 60, 120 ... 900 s and converges on the old
rule, instead of sending three timed-out requests every cycle. And a call that
passes several batches forgets its climb only when it has FULLY answered (a
partial answer closes the breaker but keeps the climb); the chain builder passes
one batch per call, so for it every answered batch is complete (see the measured
figures above).
"""

STRADDLE_HOLD_S = 15.0
"""How long a breaker is held after a request that was SENT before the old rule's
deadline and RECORDED at or after it (the straddle, group O-B round 3).

The old rule never sent that request, and the requests that follow it in the same
cycle are drifting past the deadline only because it was slow, so they are not ones
the old rule would have sent either. The hold must cover the rest of that cycle's
chain stage and end before the next cycle asks: the chain builder spends at most
``webull_chain.BUDGET_S`` = 9 s checking BEFORE each request, plus the request in
flight (at most ``READ_TIMEOUT_S`` = 3 s), inside a 60 s cycle.
15 s clears 9 + 3 and ends well inside the cycle. Round 3 first used the 30 s base
step; a straddle at the end of a long chain stage then held the breaker into the
next cycle's probe (found by the harsher sweep:
``test_the_straddle_hold_was_longer_than_the_rest_of_the_cycle``)."""

QUIET_RUN_GAP_S = BREAKER_COOLDOWN_S + 120.0
"""How long a breaker may go without a recorded failure before its run is over
(group BRK-AWAKE, round 2): a full cooldown plus two 60 s cycles, 1020 s.

**Named after what it cost.** The sleep-counting clock (:func:`_breaker_clock`)
lets a breaker run out while the Mac sleeps, so every DarkWake cycle sends the one
probe a half-open breaker sends. With the network still down it fails, and a
failure climbs the per-endpoint ladder (30, 60, 120, 240, 480 s); only an ANSWER
ever put the ladder back. Reproduced on f5a2e10 with a fake sleeping Mac, hourly
DarkWakes and the network down for the first 5 s of the real wake: the chain and
the bars were dark 120 s after one DarkWake probe and 900 s after four, where the
base code (which never probed asleep) was dark 900 and 780. A failure at DarkWake
cannot be evidence that the venue is struggling NOW; it only shows the radio was
asleep.

So a failure that arrives more than this long after the previous recorded failure
of the same breaker starts a new run: the ladder position and the endpoints'
failure kinds are forgotten. Two things are NOT: the failure count (a breaker that
has run out is still half open, one probe, and a failed probe re-opens it at once)
and the CUT-OFF. The cut-off is the old flat rule's own deadline (see
:func:`breaker_deadline`), not evidence about the network, so a silence does not
end it: the first failure SENT at or after it re-arms it to that failure + 900 s,
as the flat rule re-opens at once. An earlier version cleared it, and a 5xx, a 401
or an unclassified error after a silence was then held from its THIRD failure, two
cycles longer than the flat rule and than the code before this group (Opus review
of 9a15cc4, B1). Per breaker, never shared between the chain's and the bars'.

**Why this much and no less.** In a persistent outage the longest silence between
two recorded failures is one flat cooldown plus the wait for the next 60 s cycle
(the ladder's last rung is cut to the old rule's own deadline, 900 s, and a probe
sent at it re-arms 900 s), so 960 s plus the slip of a slow chain stage, about
975 s. A gap that long inside one run is a probe interval and must not look like a
sleep, or an awake outage would restart its ladder at 30 s every quarter hour.
The margin is two cycles, not the measured one, because a cycle that overruns
its budget starts the next one late.

**What it does not cover.** DarkWakes spaced closer than this (the 2 Oct log
shows 1 h to 4 h 44 min) still climb the ladder between themselves; and a probe
the base code would have waited for that fails with a 5xx, a 401 or a 429 holds a
full 900 s from the wake, which is later than the base code's remaining seconds if
the venue heals inside them. The remedy for both is to send nothing in a DarkWake
cycle (``app.py``, not this module)."""

FAILURE_TIMEOUT = "timeout"
FAILURE_RATE_LIMIT = "rate_limit"
FAILURE_CONNECTION = "connection"
FAILURE_SERVER = "server"
FAILURE_UNCLASSIFIED = "unclassified"

_TRANSIENT_KINDS = (FAILURE_TIMEOUT, FAILURE_CONNECTION)
"""The failure kinds a run may be made of and still take the short ladder
(:data:`TIMEOUT_COOLDOWN_BASE_S`), on both breakers (group BRK-CONN).

A slow read and a DNS or connection failure are the same class of transient: the
venue or the network is momentarily away, not telling us to stop. Everything
else is deliberately NOT here: a 429 means STOP, a 5xx and a 401 say the venue
answered and refused or broke, and an unclassified error is unknown, which is the
conservative case. One of those anywhere in a run, on any endpoint, takes the
full :data:`BREAKER_COOLDOWN_S`. The names ``only_timeouts``,
``_non_timeout_sources`` and ``_bar_run_timeouts_only`` below keep their original
spelling and now mean "only these kinds"."""

HELD_READ_THROUGH_TIMEOUT_PAUSE = True
"""Whether the engine's in-cycle held read may go while the SHARED breaker is open, when that pause
was opened by a run of TIMEOUTS alone (row 19 of the plan, N23 part P2, 21 Nov 2026).

**Named after what it cost.** On 19 and 20 Nov 2026 the held read (HELD-WATCH-ACT) was wanted 49
times in session and sent 6 times: all 43 skips had an open shared pause as the reason, each opened
by "N consecutive timeouts", with 5 to 29 s of the 30 s left. At 12:02:34 ET on 19 Nov a skip was
followed two seconds later by a manual Sell priced off a quote 119 s old.

**The rule.** :meth:`WebullQuotes.held_hold_reason` lets the read go while the shared deadline was
set by an opening whose log head reads "N consecutive timeouts": no connection error (DNS, refused,
reset: plan line 60), no 5xx, no 401, nothing unclassified, no 429, anywhere in the run that opened
it (the kind of EVERY failure of the run counts, not only the last: a stale connection mark on
another endpoint keeps the read shut). Everything else keeps today's rule and holds the read.

**What the held request does to the breakers (S2 and S4 of the review of 22 Nov 2026).** A held
answer never touches the shared failure count, deadline, cut-off, ladder or marks, so R4's
send-order counting is what it was. A held TIMEOUT or connection error counts on the held path's own
ladder (the watch breaker: 3 in a row, then 30 s, 60, 120 ... 900 s), and a hold it sets through a
pause ends no later than that pause (:meth:`WebullQuotes._record_watch_failure`), so after the host
is back the held read is shut no more cycles than it was before row 19 (the review's probe: a
40-minute outage then a healthy host left it shut 14 cycles against 10 with the constant False,
because the held path's own pause had climbed to 900 s and outlived the shared one; modelled for
outages of 20 to 120 minutes, with the host answering at once or with one slow answer first, and
for flapping hosts: never more cycles shut than with the constant False; see the paragraph on the
held path's climb below, which the clip alone did not cover). In a
persistent outage the held read sends about one request for each shared pause (8 in the first 20
minutes, 10 in the first hour, 14 in two hours), and the scan sends exactly what it sends without it.
A held SERVER ERROR (5xx) through a pause is the held path's alone: it holds the held read for
:data:`WATCH_BACKOFF_S` and does not extend the shared pause or mark the run. A held 429 is STOP, as
for any request: it opens the shared pause for 900 s, for the scan, the watch and the held read. A
held 401 or an unclassified error is also counted by the shared reader, as for any request: it makes
the run a full-cooldown run (about 900 s, not 30 s) and every later failure of that run a full
cooldown until the scan gets a full answer. **The held path's climb is forgotten when the host is
back (fix round 2, verifier note 1).** The failure count and rung that held requests climbed through
the pauses of an outage are reset when the option endpoint answers the scan
(:meth:`WebullQuotes._record_success`, only if a held request went through a pause), or when a held
or watch request is answered. Without it ONE timeout of the first request after an outage of 20
minutes or more re-opened the held path's pause at the rung the outage reached (900 s) with the
shared reader healthy, and a wanted held read was shut 13 to 15 of the next 20 cycles where the code
before row 19 shut it 0 or 1; now it is shut no more cycles than with the constant False. Only the
held path's own state moves: R4's counting, the deadline, the cut-off, the ladder and the marks do
not. The held path's pause that is already open ends with the reset (a stock-only recovery cycle
could otherwise leave a 900 s pause set by one slow held request after the climb). **Residual:** the
climb survives an answer on the stock-print endpoint alone until the option endpoint answers (the
option endpoint is the one the held request asks), and a ladder the watch climbed on its own, with no
held request through a pause, is left as it was.

**It sends MORE requests during a pause, not fewer:** one held request for each held read. A held
request into a slow host blocks the exit stage for up to the reader's socket timeouts (2 s connect,
3 s read) and for longer in theory, because those bound each socket operation and not the request
(the N4 correction in CLAUDE.md section 2). Not locked to paper in code: a module constant, no
settings row. It cannot act on a prod profile because :meth:`held_hold_reason` has ONE caller,
``HeldReader``, which is not built there (``HELD_READ_PINNED``). ``False`` is today's gate exactly;
it is also the rollback, with a restart (:func:`held_read_pause_words` says which rule is in force).
"""

WATCH_BACKOFF_S = 60.0
"""How long the held-position watch stays quiet after a request the VENUE refused (a 429, a 5xx,
a 401 or anything unclassified), on top of whatever the shared breaker decides (HELD-WATCH-A).

One cycle. A 429 puts the shared breaker at :data:`BREAKER_COOLDOWN_S` and the watch checks that
breaker first, so the figure only matters for a refusal that did NOT open it (the first 5xx of a
run): without it the watch, ticking every five seconds, would draw the shared failure count to its
threshold of three in fifteen seconds and open the scan's breaker for 900 s over a blip the scan,
asking once a minute, would have outlived. The scan's own next request is the probe."""


HELD_RATE_LIMIT_FORGET_S = 1800.0
"""A rate-limit streak is forgotten when the previous wait ended more than this long ago (twice the top rung): a
429 at 10:00 with no held read for hours must not make a 429 at 14:00 wait 120 s."""

HELD_EPISODE_SUMMARY_S = 60.0
HELD_EPISODE_ERROR_AFTER_S = 300.0
HELD_EPISODE_ERROR_EVERY_S = 900.0
HELD_EPISODE_GAP_S = 300.0
"""The held read's log is one line per EPISODE of failures, not one per request: a WARNING when it starts, an INFO
summary every :data:`HELD_EPISODE_SUMMARY_S`, ONE ERROR once it has gone :data:`HELD_EPISODE_ERROR_AFTER_S` with no answer
(and one every :data:`HELD_EPISODE_ERROR_EVERY_S` after), an INFO when it ends. At 12 reads a minute a per-request line
would be 700 lines an hour (CLAUDE.md, the 56,669-warnings rule). No line starts with ``held read:`` (the board counts
those) and none holds a phrase the monitor, the digest or ``why_no_order.sh`` reads.

**An episode also ends after a quiet gap** (fix round 1, S3): when no held read failed for :data:`HELD_EPISODE_GAP_S` (the book
went flat, the session ended, nothing was held). A failure after the gap starts a NEW episode (a WARNING, not the old episode's
ERROR "no answer for 180m"), and the page words (:meth:`WebullQuotes.held_status_words`) clear. The gap is measured from the
LAST failure, so reads that fail every minute for an hour are one episode. 300 s is the ERROR threshold: a gap that long is a
different episode by any reading."""


@dataclass(slots=True)
class HeldSnapshotOutcome:
    """What one held read did, for the in-cycle retry (HELD-READ-EVERY-5S). ``answers`` is what :meth:`WebullQuotes.
    held_snapshot` returns; ``sent`` the requests sent; ``failed`` whether a request RAISED (a venue that ANSWERED with
    no row is not a failure); ``kind`` its :func:`classify_failure` word. With ``held_read_keep_trying`` OFF it is
    ``answers`` alone (``sent`` 0, ``failed`` False: not measured)."""

    answers: dict = field(default_factory=dict)
    sent: int = 0
    failed: bool = False
    kind: str | None = None


def held_read_pause_words(keep_trying: bool | None = None) -> str:
    """The clause the held-read boot line and the log say about which open pause stops the in-cycle
    held read, read from :data:`HELD_READ_THROUGH_TIMEOUT_PAUSE` so it stays true after the rollback
    (S3 of the review of 22 Nov 2026; completed in fix round 2). It names the held read's own pause
    (it opens on timeouts of held OR watch requests, 3 in a row, then 30 s and longer, and a refused
    held or watch request holds it 60 s) and every kind of failure that keeps the shared pause shut:
    a 401 and an unclassified error as well as a 429, a server error and a connection error, and
    the 15 s hold after a slow request. Never raises.

    **The state argument (fix round 1, S1).** ``False``: that rule alone (``held_read_keep_trying`` OFF, the rollback).
    ``True``: the other rule alone (a rate-limit wait or a refused-access hold is open; the shared pause and the held read's
    own pause no longer hold it). ``None`` (the default: the state is not known, as in the reader's own boot line, which
    is written before the key is applied): row 19's rule AND the sentence that with the key ON only a rate-limit wait or a
    refused-access hold skips the read, so the sentence is true in both states. The ``None`` text has no "401", so the
    pins of row 19 (``("401" in words) is through``) hold."""
    if keep_trying is True:
        return ("a rate-limit wait (HTTP 429) or a refused-access hold (HTTP 401 or 403) is open; with "
                "held_read_keep_trying on the shared pause and the held read's own pause no longer hold it")
    own = ("the held read's own pause is open (timeouts of held or watch requests, 3 in a row, then "
           "30 s and longer")
    if HELD_READ_THROUGH_TIMEOUT_PAUSE is True:
        off = (own + ", except that a hold set through a shared pause ends with that pause; a "
               "refused held or watch request holds it 60 s), or the shared pause is open and "
               "timeouts alone did not open it (a rate limit (HTTP 429), a server error, a 401, a "
               "connection error or an unclassified error in the run that opened it, or the 15 s "
               "hold after a slow request, keeps the read shut)")
    else:
        off = (own + "; a refused held or watch request holds it 60 s), or the shared pause is open, "
               "whatever opened it")
    if keep_trying is False:
        return off
    return (off + " (with held_read_keep_trying on, the paper default, only a rate-limit wait or a "
            "refused-access hold skips the read)")


_TIMEOUT_TYPE_NAMES = frozenset({
    "Timeout", "ReadTimeout", "ConnectTimeout", "ReadTimeoutError",
    "ConnectTimeoutError", "TimeoutError"})
_SDK_TRANSPORT_ERROR_CODE = "SDK.HttpError"


def classify_failure(exc: BaseException) -> str:
    """What kind of failure this was: ``timeout``, ``rate_limit``,
    ``connection``, ``server`` or ``unclassified``. Never raises.

    **Shapes read, measured against the SDK 3.0.0 source and the 1 Oct log.**
    ``webull.core.client`` turns every transport ``IOError`` into
    ``ClientException(code="SDK.HttpError", msg=str(error))`` - the
    ``requests`` exception arrives as TEXT (``... Read timed out. (read
    timeout=2.0)``) - and turns every non-2xx answer into ``ServerException``
    carrying ``http_status``. So: an ``http_status`` of 429 is a rate limit
    (exactly the test the breaker always used), 5xx is a server error, any other
    status is unclassified; a timeout type, or an ``SDK.HttpError`` whose text
    says "timed out", is a timeout; any other ``SDK.HttpError`` is a connection
    failure (DNS, refused, reset).

    **Unknown is the conservative case.** Anything else, including a plain
    ``RuntimeError("read timed out")`` that is not shaped like a transport
    failure, is ``unclassified`` and takes the long cooldown: the classifier
    never guesses its way to a shorter wait.
    """
    try:
        status = getattr(exc, "http_status", None)
        if status == RATE_LIMIT_HTTP_STATUS:
            return FAILURE_RATE_LIMIT
        if isinstance(status, int) and not isinstance(status, bool):
            return FAILURE_SERVER if 500 <= status <= 599 else FAILURE_UNCLASSIFIED
        if isinstance(exc, TimeoutError) or any(
                c.__name__ in _TIMEOUT_TYPE_NAMES for c in type(exc).__mro__):
            return FAILURE_TIMEOUT
        if getattr(exc, "error_code", None) == _SDK_TRANSPORT_ERROR_CODE:
            text = str(getattr(exc, "error_msg", "") or "").lower()
            return FAILURE_TIMEOUT if "timed out" in text else FAILURE_CONNECTION
    except Exception:       # a classifier that raises would raise inside a cycle
        pass
    return FAILURE_UNCLASSIFIED


def breaker_cooldown_s(only_timeouts: bool, openings: int) -> float:
    """Seconds the breaker stays shut. ``openings`` is how many times it has
    already opened since the last success. A run that was not made only of
    timeouts and connection errors (:data:`_TRANSIENT_KINDS`; a 429 included)
    gets :data:`BREAKER_COOLDOWN_S`, as it always did. ``only_timeouts`` keeps its
    name: it is True for a run of the transient kinds."""
    if not only_timeouts:
        return BREAKER_COOLDOWN_S
    return min(TIMEOUT_COOLDOWN_BASE_S * (2.0 ** min(max(openings, 0), 16)),
               BREAKER_COOLDOWN_S)


def straddled(now: float, sent: float, cutoff: float | None) -> bool:
    """True when a request was sent BEFORE the cut-off and recorded at or after it.

    The old rule could not have sent it (its breaker was shut until the cut-off),
    and the requests that follow it in the same cycle are drifting past the cut-off
    for the same reason: they are later only because this one was slow, so the old
    rule would not have sent those either. See :func:`breaker_deadline`."""
    return cutoff is not None and sent < cutoff <= now


def run_went_quiet(now: float, last_failure: float | None) -> bool:
    """True when a failure recorded at ``now`` arrives MORE than
    :data:`QUIET_RUN_GAP_S` after the breaker's previous recorded failure, so the
    earlier run is over and this failure starts a new one (the sleep gap, group
    BRK-AWAKE round 2). ``None`` (no failure recorded yet) is not a quiet run.

    Strictly greater: a silence of exactly the gap is still one probe interval of
    one run. Pure: the caller keeps the state, forgets the run and passes the
    clock in."""
    return last_failure is not None and now - last_failure > QUIET_RUN_GAP_S


def cutoff_after_failure(now: float, sent: float,
                         cutoff: float | None) -> float | None:
    """The cut-off after ANY failure, whether or not it opened the breaker.

    A pending cut-off is moved by a request SENT at or after it, to that failure +
    :data:`BREAKER_COOLDOWN_S`: the old rule's own re-arm, which needs no
    threshold (its failure count is still above it). A request sent before it
    changes nothing. Applied to every failure, not only to the one that opens the
    breaker: a new reader whose count an earlier answer reset takes three failures
    to open, but the old rule re-armed on the first (second review of 9600089,
    found by the property test: an answer at 908 s, then a failure at 964 s, left
    the cut-off 6 s later than the old rule's and the chain dark one cycle longer).
    With no cut-off pending there is nothing to move (the first OPENING sets it)."""
    if cutoff is not None and sent >= cutoff:
        return now + BREAKER_COOLDOWN_S
    return cutoff


def breaker_deadline(now: float, sent: float, rate_limited: bool,
                     only_timeouts: bool, openings: int,
                     cutoff: float | None) -> tuple[float, float | None]:
    """When a breaker that is opening NOW may be asked again, and the (possibly
    new) cut-off: ``(open_until, cutoff)``. ``sent`` is when the FAILED request was
    sent; ``now`` is when its failure was recorded.

    **The cut-off is the old rule's own deadline.** It follows what the pre-O-B
    flat rule would have seen, which is nothing between its opening and its
    deadline, so that no event shape can keep a breaker shut longer than that rule
    did (second review of 9600089, finding B1; the property test is
    ``test_the_new_breaker_was_never_later_than_the_old_one_for_any_event_shape``).
    Per breaker (the shared quotes breaker, and the bars breaker separately; never
    per endpoint):

    * The FIRST opening of a run, whatever caused it, sets ``cutoff`` = that
      opening + :data:`BREAKER_COOLDOWN_S`: the instant the old rule would have
      let its probe through.
    * No opening except a 429 keeps the breaker shut past ``cutoff``: the
      escalating cooldown (30, 60, 120, 240, 480 s; the ladder alone sums to 930)
      and the full cooldown of a 5xx or an unclassifiable error on a ladder probe
      are all cut to end there. (A connection error is on the ladder since
      BRK-CONN, so it is cut the same way.)
    * Only a request SENT at or after ``cutoff`` moves it, to that failure +
      :data:`BREAKER_COOLDOWN_S`, exactly the old rule's re-arm. A request sent
      BEFORE it changes nothing, however it ends and whenever it is recorded: the
      old rule never sent it. (A request sent at 09:45:07 that times out at
      09:45:10, after a cut-off of 09:45:09, is therefore not a re-arm.)
    * A 429 at any moment holds exactly ``now`` + :data:`BREAKER_COOLDOWN_S` and
      is never shortened. It also ENDS the run (the cut-off is cleared): for 900 s
      nothing is sent, and what follows is judged afresh, exactly as the old rule
      judged it, so a stream with no timeouts in it behaves exactly as before. A
      429 drawn by a probe the old rule would not have sent holds the full time
      anyway: the operator's rule, "a 429 means STOP".

    When the cap is already in the past (the straddle, a request sent before the
    cut-off and recorded after it) the breaker is held :data:`STRADDLE_HOLD_S`: the
    follow-up requests of that cycle are not ones the old rule would have sent.

    Pure: the caller keeps the state and passes the clock in."""
    if rate_limited:
        return now + BREAKER_COOLDOWN_S, None
    cutoff = cutoff_after_failure(now, sent, cutoff)
    if cutoff is None:
        cutoff = now + BREAKER_COOLDOWN_S
    until = min(now + breaker_cooldown_s(only_timeouts, openings), cutoff)
    if until <= now:
        # The straddle: the request was sent before the cut-off and failed after
        # it, so the cap is already past. It is not a re-arm (the old rule could
        # not have sent it), and the follow-up requests of the same cycle are not
        # ones the old rule would have sent either; the hold keeps them out and
        # leaves the next cycle's probe, the old rule's own, to ask.
        until = now + STRADDLE_HOLD_S
    return until, cutoff


def _opening_cause(rate_limited: bool, only_timeouts: bool, failures: int,
                   connection_errors: bool = False) -> str:
    """The head of the words the log and ``bar_breaker_reason`` use for why it
    opened. ``only_timeouts`` is True for a run of the transient kinds
    (:data:`_TRANSIENT_KINDS`); ``connection_errors`` says it held at least one
    connection error.

    **The head keeps the two shapes the nightly digest script reads.** Its
    pattern (``_WEBULL_BREAKER_OPEN`` in the digest runner under ``scripts/``;
    that file is not named here because a guard test treats any mention of its
    name in ``src/`` as a caller) knows ``N consecutive failures`` and
    ``N consecutive timeouts`` immediately before ``against <host>``; any other
    wording there is silently not counted as a breaker opening, which is how the
    digest once stopped counting the openings that blinded the 1 Oct open. So a
    run that held a connection error is headed ``N consecutive failures`` and
    :func:`_opening_note` names its kinds after the cooldown, where the pattern
    does not look. A pure run of timeouts keeps ``N consecutive timeouts``."""
    if rate_limited:
        return "rate limited (HTTP 429)"
    if only_timeouts and not connection_errors:
        return f"{failures} consecutive timeouts"
    return f"{failures} consecutive failures"


def _opening_note(rate_limited: bool, only_timeouts: bool,
                  connection_errors: bool) -> str:
    """What the head cannot say: a run of ``consecutive failures`` that was made
    only of timeouts and connection errors (so it took the short ladder, not the
    full cooldown), named for what it was. Empty for every other run."""
    if only_timeouts and connection_errors and not rate_limited:
        return " (timeouts and connection errors only)"
    return ""


def _sleep_counting_clock_id(platform: str, clock_monotonic: int | None) -> int | None:
    """The ``time.clock_gettime`` clock id that keeps counting while the machine
    sleeps, or ``None`` when this platform has no such clock to offer here.

    macOS only. There ``time.monotonic`` is ``mach_absolute_time``, which STOPS
    while the Mac sleeps, but ``CLOCK_MONOTONIC`` does not
    (``time.get_clock_info('monotonic')`` says mach_absolute_time; measured on
    this host, ``CLOCK_MONOTONIC`` read 1,055,574 s against ``CLOCK_UPTIME_RAW``
    779,985 s: the sleeping clock is 276,000 s behind).

    **What ``CLOCK_MONOTONIC`` is on macOS, measured (Opus review of 9a15cc4,
    C1).** It is NOT ``mach_continuous_time``: it equals the wall clock minus
    ``kern.boottime`` (within 5 microseconds in the review, 1 microsecond when
    re-read on 4 Oct), so it counts the sleep, never went backwards in the
    review's 300,000 reads, and follows NTP slewing (23.5 s away from
    ``CLOCK_MONOTONIC_RAW``, which IS ``mach_continuous_time``, after 12.8 days of
    uptime). The slew is negligible
    against a 900 s cooldown (at most about 0.45 s at the 500 ppm ceiling). That
    it ignores a STEP of the wall clock depends on the kernel moving
    ``kern.boottime`` when the clock is stepped; that was not tested here (it needs
    root, and the live bot shares this machine). Switching to
    ``CLOCK_MONOTONIC_RAW``, which is unaffected by any adjustment, is a later
    follow-up; this function does not change which clock is used. On Linux
    ``CLOCK_MONOTONIC`` is the same clock as ``time.monotonic`` and also stops in
    suspend (``CLOCK_BOOTTIME`` would not); this bot runs on the Mac, so nothing
    is built for that case and ``time.monotonic`` is used."""
    return clock_monotonic if platform == "darwin" else None


_SLEEP_COUNTING_CLOCK_ID = _sleep_counting_clock_id(
    sys.platform,
    getattr(time, "CLOCK_MONOTONIC", None) if hasattr(time, "clock_gettime") else None)
"""Chosen once, when the module is imported, and never per call: a clock that
fell back to a different base in the middle of a run would compare a deadline
from one clock with a reading of another."""


def _breaker_clock() -> float:
    """The clock both breakers age on (group BRK-AWAKE): monotonic, and counting
    the time the machine spends asleep.

    **Named after the 2 Oct trace.** The breakers aged on ``time.monotonic``, which
    on macOS stops while the Mac sleeps. A DarkWake cycle with the network still
    down (three DNS errors) opened them, the Mac went back to sleep for 2 h 40 min,
    and on the real wake they were still shut for 895 AWAKE seconds: a cooldown
    measured in seconds the machine did not live through. On this clock a cooldown
    is wall-time-since-it-opened as far as sleep goes, so a breaker opened before
    a long sleep is simply over when the machine wakes, and one opened before a
    short sleep has lost exactly that much of its cooldown.

    **The price, and what pays it.** A breaker that runs out while the Mac sleeps
    lets the next DarkWake cycle send one probe; with the network still down it
    fails, and a failure climbs the per-endpoint ladder. The ladder is therefore
    forgotten across any silence longer than :data:`QUIET_RUN_GAP_S`
    (:func:`run_went_quiet`), so those probes never accumulate into the 900 s rung
    the first probe of the real wake would then take (found by review of f5a2e10:
    four DarkWakes and a first wake probe that failed left the chain and the bars
    dark 900 s, where the base code was dark 780).

    It is **never the wall clock**: a step of ``time.time`` (NTP, the operator
    changing the time) must neither open nor close a breaker. Every use of the
    reader's clock is a difference of two readings of this same clock, so the base
    does not matter; the failure counts are untouched, and a breaker that has run
    out stays half open (one probe, then re-open at once on a failure)."""
    if _SLEEP_COUNTING_CLOCK_ID is not None:
        return time.clock_gettime(_SLEEP_COUNTING_CLOCK_ID)
    return time.monotonic()


TOKEN_CHECK_DURATION_S = 1
TOKEN_CHECK_INTERVAL_S = 1
"""How long ``DataClient`` may poll the venue for a pending token. Seconds.

The SDK defaults are **300** and 5 (``webull/core/client.py``), and the poll is
a ``time.sleep`` loop inside ``DataClient.__init__`` that runs whenever the
venue reports ``token_check_enabled`` and the data app's token is PENDING --
2FA not yet approved. This reader is built on the cycle thread from
``get_chain``, so the default would stand the whole loop still, exits
included, for five minutes: the crawl-delay-by-sleeping failure, come back
through a supplement. One second, the smallest the SDK accepts (it requires a
positive integer), turns "wait for a human to approve" into "fail now and let
the breaker decide when to ask again", which is the only answer a loop that
must not wait can give.
"""


def _silence_sdk_logging(client: Any) -> None:
    """Stop the SDK writing the data App Key to stdout and to the repository.

    The same four lines as ``WebullBroker._silence_sdk_logging``, and for the
    same measured reason, repeated here rather than imported so that this module
    keeps its promise of importing nothing from the order path.
    ``DataClient._init_logger`` attaches a stdout handler and a
    ``./webull_data_sdk.log`` file handler to any client that has not set these
    two flags, and ``webull.core.client`` then logs the whole request, headers
    included, on every HTTP error. On 2026-09-19 that put 136 ``x-app-key``
    lines into ``logs/tbot.out.log`` and a signed request into the repository
    root -- and because a failed build was never cached, every retry attached
    one more stdout handler, so the Nth failure wrote N copies.

    The ``webull`` logger is silenced and detached from the root as well, so the
    same ERROR line cannot reach the bot's own log by propagation. What the
    operator loses is replaced by :meth:`WebullQuotes.snapshot`'s own warning,
    which names the cause with the credentials cut out.
    """
    client._stream_logger_set = True
    client._file_logger_set = True
    sdk = logging.getLogger("webull")
    sdk.setLevel(logging.CRITICAL)
    sdk.propagate = False


def _f(row: dict, key: str) -> float | None:
    """A number, or ``None`` when the vendor did not say.

    Never zero. Reading an absent bid size as zero is what made every order
    unfillable the last time this rule was broken, and an absent greek read as
    0.0 is a confident statement that the contract has no exposure.
    """
    raw = row.get(key)
    if raw is None or raw == "":
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _published(value: float | None) -> bool:
    """Whether the vendor published a usable number: present, and neither NaN nor infinite."""
    return value is not None and math.isfinite(value)


def _when(row: dict, key: str) -> dt.datetime | None:
    """A vendor epoch-millis stamp as an aware UTC datetime, or ``None``.

    Timezone-aware or absent; a naive datetime is an error rather than a
    default-to-UTC, because guessing a zone is how sessions end up an hour wrong.
    """
    raw = row.get(key)
    if raw in (None, "", 0):
        return None
    try:
        return dt.datetime.fromtimestamp(float(raw) / 1000.0, dt.UTC)
    except (TypeError, ValueError, OSError, OverflowError):
        return None


@dataclass(frozen=True, slots=True)
class Snapshot:
    """One contract's quote, with the provenance that travels with it."""

    quote: OptionQuote
    quote_time: dt.datetime | None
    """When the VENUE says this price was true. The thing no free chain gives."""
    delay_minutes: float | None
    """What the venue declares about its own staleness. 15 on the free tier;
    0 is what an OPRA entitlement looks like when it has actually arrived."""

    @property
    def age_s(self) -> float | None:
        """Measured staleness, or ``None`` when the venue did not stamp it.

        `None` rather than an assumed delay: "a 200 response is not health", and
        a freshness gate reading an invented age is worse than one reading a
        dash.
        """
        if self.quote_time is None:
            return None
        return (dt.datetime.now(dt.UTC) - self.quote_time).total_seconds()


@dataclass(frozen=True, slots=True)
class StockPrint:
    """One equity snapshot -- the reference spot the chain builder corrects
    marks toward (design §3), and nothing else's job.

    The same refusals as :class:`Snapshot`, for the same reasons: `bid` and
    `ask` are `None` rather than an assumed 0.0 when the vendor did not say,
    and `quote_time` is aware UTC or `None`, never naive (CLAUDE.md §1) and
    never a zero epoch standing in for "the venue did not stamp this" --
    `test_the_stock_print_was_stamped_naive_or_read_as_zero` guards both.
    """

    price: float
    bid: float | None
    ask: float | None
    quote_time: dt.datetime | None
    open: float | None = None
    """The snapshot's ``open`` field exactly as the venue sent it, or ``None``.

    **Not necessarily today's.** Before the session's first regular print the
    venue still sends the PREVIOUS session's open here (360.08 at 04:06 on
    5 Oct was 2 Oct's). It is only today's when :attr:`regular_trade_at` is dated
    today and at or after 09:30:00 ET, and that judgement is
    :func:`vendor_open_reading`'s, made at the decision's own clock. Carried
    raw, never zero when absent (``_f``), and read by nothing that decides.
    """
    regular_trade_at: dt.datetime | None = None
    """When the venue's last REGULAR-session trade happened (the snapshot's
    ``last_trade_time``), aware UTC or ``None``. Not ``quote_time`` and not the
    extended-hours trade stamp: it is the field that dates :attr:`open`."""


OPEN_READING_MAX_AGE_S = 300.0
"""How old the last stock snapshot may be and still be read for its open.

The same five minutes the chain builder allows a previous book's spot to steer
selection (``webull_chain._PRIOR_SPOT_MAX_AGE_S``, design section 1). A reader
whose stock endpoint has been failing keeps the last print it read; past this it
is reported as unreadable with its age rather than passed off as this cycle's.
"""

VENDOR_OPEN_SOURCE = "webull stock snapshot"
"""Where a vendor open comes from, as it is written on the record."""

DRIVE_REFERENCE = "bar_open"
"""What the opening drive measures its move from today. Written on every record
so a reader of one line cannot mistake which of the two opens decides."""


@dataclass(frozen=True, slots=True)
class VendorOpen:
    """The vendor's open for the market date, or why it cannot be read.

    ONE of two things, never both and never a blend. ``price`` is a number (with
    ``basis``, the sentence that makes it today's) or ``None`` (with ``reason``).
    An open that cannot be shown to be today's is unreadable, not zero and not
    yesterday's: CLAUDE.md section 2, "unknown is not zero".
    """

    price: float | None
    basis: str | None
    reason: str | None
    observed_at: dt.datetime | None
    """When this process read the snapshot (aware UTC), or ``None``."""
    regular_trade_at: dt.datetime | None
    """The snapshot's last regular-session trade stamp, when it carried one."""
    source: str = VENDOR_OPEN_SOURCE

    @property
    def readable(self) -> bool:
        return self.price is not None


def _unreadable(reason: str, *, observed_at: dt.datetime | None = None,
                regular_trade_at: dt.datetime | None = None) -> VendorOpen:
    return VendorOpen(price=None, basis=None, reason=reason,
                      observed_at=observed_at, regular_trade_at=regular_trade_at)


def _aware(value: object) -> dt.datetime | None:
    return value if isinstance(value, dt.datetime) and value.tzinfo is not None else None


def _vendor_open_reading(stock_print: StockPrint | None, *, at: dt.datetime,
                         observed_at: dt.datetime | None) -> VendorOpen:
    if _aware(at) is None:
        return _unreadable("the decision clock carried no timezone, so the "
                           "market's date cannot be named")
    seen = _aware(observed_at)
    if stock_print is None:
        return _unreadable("no stock snapshot has been read", observed_at=seen)
    trade_at = _aware(getattr(stock_print, "regular_trade_at", None))
    if seen is not None:
        gap_s = (at - seen).total_seconds()
        if abs(gap_s) > OPEN_READING_MAX_AGE_S:
            how = (f"{gap_s:.0f}s old" if gap_s > 0
                   else f"stamped {-gap_s:.0f}s after the decision clock")
            return _unreadable(
                f"the last stock snapshot is {how} (limit "
                f"{OPEN_READING_MAX_AGE_S:.0f}s), so it is not this cycle's",
                observed_at=seen, regular_trade_at=trade_at)
    raw_open = getattr(stock_print, "open", None)
    if raw_open is None:
        return _unreadable("the snapshot carried no open", observed_at=seen,
                           regular_trade_at=trade_at)
    try:
        price = float(raw_open)
    except (TypeError, ValueError):
        price = math.nan
    if not math.isfinite(price) or price <= 0:
        return _unreadable(f"the snapshot's open ({raw_open!r}) is not a price",
                           observed_at=seen, regular_trade_at=trade_at)
    if trade_at is None:
        return _unreadable(
            "the snapshot carried no time for its last regular-session trade, "
            "so its open cannot be shown to be today's",
            observed_at=seen)
    today = market_date(at)
    session = session_for(today)
    if session is None:
        return _unreadable(f"the market is closed on {today}, so there is no "
                           f"open of the day", observed_at=seen,
                           regular_trade_at=trade_at)
    trade_day = market_date(trade_at)
    if trade_day != today:
        return _unreadable(
            f"the last regular-session trade is dated {trade_day} and today is "
            f"{today}: before the session's first print the snapshot's open is "
            f"the previous session's", observed_at=seen, regular_trade_at=trade_at)
    if trade_at < session.open:
        return _unreadable(
            f"the last regular-session trade is at "
            f"{trade_at.astimezone(ET):%H:%M:%S} ET, before the "
            f"{session.open.astimezone(ET):%H:%M} open",
            observed_at=seen, regular_trade_at=trade_at)
    return VendorOpen(
        price=price,
        basis=(f"snapshot open; last regular-session trade "
               f"{trade_at.astimezone(ET):%H:%M:%S} ET on {today}"),
        reason=None, observed_at=seen, regular_trade_at=trade_at)


def vendor_open_reading(stock_print: StockPrint | None, *, at: dt.datetime,
                        observed_at: dt.datetime | None = None) -> VendorOpen:
    """The vendor's open for the market date of ``at``, or why it is unreadable.

    **The stale-open trap.** Before the session's first regular print the
    snapshot's ``open`` is the PREVIOUS session's (360.08 at 04:06 on 5 Oct was
    2 Oct's, $8.58 from that day's open). The field is today's only when the
    last REGULAR-session trade it came with is dated today -- on the market's
    date, never the UTC one (CLAUDE.md section 1) -- and stamped at or after
    that session's 09:30:00 ET open. Anything else is unreadable and says why.

    ``at`` is the decision's own clock, not the instant the snapshot was read:
    a print read yesterday evening cannot pass as today's however recent this
    process thinks it is. ``observed_at`` (aware, optional) dates the read
    itself; one older (or later) than :data:`OPEN_READING_MAX_AGE_S` is refused.

    Never raises: a failing stage is recorded and the loop continues.
    """
    try:
        return _vendor_open_reading(stock_print, at=at, observed_at=observed_at)
    except Exception as exc:
        log.warning("webull quotes: the vendor open could not be read (%s)",
                    type(exc).__name__, exc_info=True)
        return _unreadable(f"the open could not be read ({type(exc).__name__})")


def _px(value: float | None) -> str:
    return "unknown" if value is None else f"{value:.4f}"


def _hms(value: dt.datetime | None) -> str:
    return "unknown" if value is None else f"{value.astimezone(ET):%H:%M:%S}"


def _hm(value: dt.datetime | None) -> str:
    return "unknown" if value is None else f"{value.astimezone(ET):%H:%M}"


@dataclass(frozen=True, slots=True)
class OpenBasis:
    """Both opens at one drive read, the gap between them and how much of the
    trigger it is. **A record, never an input**: nothing that decides reads it.

    ``bar_open`` is the open of the 09:30 bar -- the FIRST PRINT of that bar's
    interval, which is what the drive measures from today
    (:data:`DRIVE_REFERENCE`). ``vendor`` is the vendor's published daily open or
    the reason it cannot be read. The two differed by $0.11 to $0.69 on the four
    sessions where both are known, against a trigger of about $1.10
    (``docs/open-basis.md``); this record is how the later switch to the vendor
    open gets decided from sessions, not from four.

    The difference is ``bar_open - vendor_open`` (so a bar open above the vendor
    open is positive) and ``share_of_trigger`` carries its sign: ``abs`` is the
    share the research note tabulates.
    """

    at: dt.datetime
    bar_open: float | None
    bar_open_at: dt.datetime | None
    bar_source: str
    vendor: VendorOpen
    threshold: float

    @property
    def vendor_open(self) -> float | None:
        return self.vendor.price

    @property
    def difference(self) -> float | None:
        if self.bar_open is None or self.vendor.price is None:
            return None
        return self.bar_open - self.vendor.price

    @property
    def trigger(self) -> float | None:
        """The move in dollars that fires the drive, measured from the bar open
        exactly as ``read_drive`` measures it: threshold x bar open."""
        if self.bar_open is None:
            return None
        try:
            value = float(self.threshold) * self.bar_open
        except (TypeError, ValueError):
            return None
        return value if math.isfinite(value) and value > 0 else None

    @property
    def share_of_trigger(self) -> float | None:
        diff, trigger = self.difference, self.trigger
        if diff is None or trigger is None:
            return None
        return diff / trigger

    @property
    def bar_label(self) -> str:
        return f"{self.bar_source} (first print of its minute)"

    def as_dict(self) -> dict:
        v = self.vendor
        return {
            "at": self.at.isoformat(),
            "bar_open": self.bar_open,
            "bar_open_at": (self.bar_open_at.isoformat()
                            if self.bar_open_at is not None else None),
            "bar_source": self.bar_label,
            "vendor_open": v.price,
            "vendor_basis": v.basis,
            "vendor_unreadable": v.reason,
            "vendor_source": v.source,
            "vendor_observed_at": (v.observed_at.isoformat()
                                   if v.observed_at is not None else None),
            "vendor_regular_trade_at": (v.regular_trade_at.isoformat()
                                        if v.regular_trade_at is not None else None),
            "difference": self.difference,
            "trigger": self.trigger,
            "share_of_trigger": self.share_of_trigger,
            "threshold": self.threshold,
            "drive_reference": DRIVE_REFERENCE,
        }

    def line(self) -> str:
        """One greppable line: ``key=value`` pairs, unknown spelled ``unknown``."""
        v = self.vendor
        parts = [f"at={_hms(self.at)}", f"bar_open={_px(self.bar_open)}",
                 f"bar_ts={_hm(self.bar_open_at)}",
                 f'bar_src="{self.bar_label}"']
        if v.readable:
            age = (max(0.0, (self.at - v.observed_at).total_seconds())
                   if v.observed_at is not None else None)
            parts += [f"vendor_open={_px(v.price)}", f'vendor_src="{v.source}"',
                      f"vendor_seen={_hms(v.observed_at)}",
                      f"vendor_last_regular_trade={_hms(v.regular_trade_at)}",
                      f"vendor_age_s={'unknown' if age is None else f'{age:.0f}'}"]
        else:
            parts += ["vendor_open=unreadable", f'vendor_src="{v.source}"',
                      f"vendor_seen={_hms(v.observed_at)}",
                      f'vendor_why="{v.reason}"']
        diff, share = self.difference, self.share_of_trigger
        parts += [f"diff={'unknown' if diff is None else f'{diff:+.4f}'}",
                  f"trigger={_px(self.trigger)}",
                  f"share={'unknown' if share is None else f'{share:+.1%}'}",
                  f"drive_reference={DRIVE_REFERENCE}"]
        return " ".join(parts)


def open_basis(*, at: dt.datetime, bar_open: float | None, bar_source: str,
               vendor: VendorOpen, threshold: float,
               bar_open_at: dt.datetime | None = None) -> OpenBasis:
    """One drive read's record of the two opens. Never raises.

    ``bar_open`` is what the drive read (``DriveReading.session_open``): a
    non-finite or non-positive one is ``None`` here, never carried as a price.
    ``bar_open_at`` defaults to the session's open on the market date of ``at``
    (the bar the drive reads is the one stamped exactly then), or ``None`` on a
    day with no session.
    """
    try:
        px = float(bar_open) if bar_open is not None else None
    except (TypeError, ValueError):
        px = None
    if px is not None and (not math.isfinite(px) or px <= 0):
        px = None
    stamp = bar_open_at
    if stamp is None and px is not None:
        try:
            session = session_for(market_date(at))
            stamp = session.open if session is not None else None
        except Exception:
            stamp = None
    return OpenBasis(at=at, bar_open=px, bar_open_at=stamp, bar_source=bar_source,
                     vendor=vendor, threshold=threshold)


def open_basis_from_reader(reader: object, symbol: str, *, at: dt.datetime,
                           bar_open: float | None, bar_source: str,
                           threshold: float) -> OpenBasis:
    """The record for one drive read, asking the shared ``reader`` what vendor
    open it holds for ``symbol``. Never raises, never asks the venue.

    A reader with no ``vendor_open`` (a fake, an older reader) or one that
    answers something else is ``unreadable`` with that reason: absent is not
    zero, and a guess is not an open.

    The call is a plain attribute call on purpose. It used to be
    ``getattr(reader, "vendor_open", None)``, and the dead-symbol guard
    (``test_the_real_tree_has_no_dead_symbols_outside_the_shipped_baseline``)
    cannot see a method looked up by a string: ``vendor_open`` and
    ``vendor_open_reading`` read as unreachable, which is also what a record
    nobody calls looks like.
    """
    vendor: VendorOpen | None = None
    try:
        if hasattr(reader, "vendor_open"):
            answer = reader.vendor_open(symbol, at=at)  # type: ignore[attr-defined]
            vendor = answer if isinstance(answer, VendorOpen) else None
    except Exception as exc:
        log.warning("webull quotes: asking the reader for the vendor open "
                    "failed (%s)", type(exc).__name__, exc_info=True)
        vendor = _unreadable(f"the reader could not report its open "
                             f"({type(exc).__name__})")
    if vendor is None:
        vendor = _unreadable("the reader holds no vendor open to report")
    return open_basis(at=at, bar_open=bar_open, bar_source=bar_source,
                      vendor=vendor, threshold=threshold)


def quote_from_snapshot(row: dict) -> Snapshot | None:
    """One snapshot row as an `OptionQuote`, or ``None`` if it cannot be read.

    Returns ``None`` rather than a partially invented quote: a row without a
    symbol, a bid or an ask is not a quote, and filling the gaps would make a
    vendor outage indistinguishable from a wide market.
    """
    symbol = str(row.get("symbol") or "").strip()
    if not symbol:
        return None
    try:
        root, expiry, right, strike = parse_occ_symbol(symbol)
    except Exception:
        log.warning("webull quotes: unreadable OCC symbol %r", symbol)
        return None

    bid, ask = _f(row, "bid"), _f(row, "ask")
    if bid is None or ask is None:
        return None

    volume = _f(row, "volume")
    oi = _f(row, "open_interest")
    vega = _f(row, "vega")
    iv = _f(row, "imp_vol")
    # DATA-8: the three greeks that had no flag. Presence, exactly as `vega` and `iv` above: a key the
    # vendor omitted (or sent with no value) is absent, and a published zero is a measurement.
    delta, gamma, theta = _f(row, "delta"), _f(row, "gamma"), _f(row, "theta")
    # ... and a published NaN or infinity is not a published greek (`_f` returns float("nan") for the
    # text "nan"); the float itself is unchanged.
    price = _f(row, "price")
    # `*_known` is how this book distinguishes "the vendor said zero" from "the
    # vendor did not say". Both render as 0.0 in the float; only the flag can
    # tell a downstream reader which it is looking at.
    return Snapshot(
        quote=OptionQuote(
            occ_symbol=symbol, root=root, expiry=expiry, right=right,
            strike=strike, bid=bid, ask=ask,
            # The two fields this whole module exists for.
            bid_size=_f(row, "bid_size"), ask_size=_f(row, "ask_size"),
            last=price or _f(row, "close") or 0.0,
            volume=volume or 0.0,
            open_interest=oi or 0.0,
            iv=iv or 0.0,
            delta=delta or 0.0,
            gamma=gamma or 0.0,
            theta=theta or 0.0,
            vega=vega or 0.0,
            volume_known=volume is not None,
            open_interest_known=oi is not None,
            iv_known=iv is not None,
            vega_known=vega is not None,
            # The vendor's price stamp: `last_trade_time` moves with the quote on this venue
            # (DATA-8), so it is stored as it came, under its old name.
            last_trade_at=_when(row, "last_trade_time"),
            delta_known=_published(delta),
            gamma_known=_published(gamma),
            theta_known=_published(theta),
            # DATA-8 review S5: `last` above is `price or close or 0.0`, so with no usable trade price
            # it is yesterday's close (or the stand-in 0.0), which is not a last trade. The float is
            # left alone for every reader of a quote; the option book stores NULL when this is False.
            last_known=price is not None and math.isfinite(price) and price > 0,
        ),
        quote_time=_when(row, "quote_time"),
        delay_minutes=_f(row, "delay_minutes"),
    )


SOURCE_NAME = "webull_quotes"
"""The name that travels onto every field this source fills.

It is written onto :attr:`tbot.data.chain.OptionQuote.field_sources`, into the
per-contract Parquet record and into the dashboard's notes, so it is a stored
identifier rather than a label: changing it orphans every row already written.
"""


def overlay_from_snapshot(snap: Snapshot) -> Overlay:
    """One vendor snapshot as a source-agnostic :class:`Overlay`.

    The translation is deliberately lossy in one direction. ``bid`` and ``ask``
    are carried across but are never written onto a quote: the overlay uses
    them only to answer "is this vendor looking at the same market", because a
    size that is not attached to a price level is depth at a price nobody
    showed.

    ``quote_time`` becomes :attr:`Overlay.quoted_at`. **It is not read as a
    freshness claim about anything but the fields it travels with.** In the one
    row captured live from the venue, ``quote_time`` and ``last_trade_time``
    were byte-identical -- ``1789761599000``, 15:59:59 Eastern, the final second
    of the 2026-09-18 session -- so it is not established that this field dates
    a quote rather than a trade. On an illiquid contract those are days apart.
    :func:`tbot.compute.confidence.assess_data` therefore lets the measurement
    make the book look older and never younger, which is the right reading
    under either meaning.
    """
    q = snap.quote
    return Overlay(
        source=SOURCE_NAME,
        quoted_at=snap.quote_time,
        bid=q.bid, ask=q.ask,
        bid_size=q.bid_size, ask_size=q.ask_size,
        # `None` where the vendor said nothing, never the conservative zero the
        # quote carries: `_f` already returned None and `quote_from_snapshot`
        # substituted a zero with a `*_known` flag beside it. The overlay wants
        # the distinction back, because filling a gap with a zero is the gap.
        #
        # These guards are all that stands between an omitted greek and a
        # vendor-attributed 0.0 in the book, and for a while nothing in the
        # suite called this function, so dropping one stayed green.
        # `test_an_omitted_greek_or_open_interest_reached_the_overlay_as_a_
        # vendor_zero` now fails instead. A vendor-published 0 for iv, delta,
        # gamma or theta is ALSO withheld by `or None` -- deliberately: an
        # implied volatility of zero is not a market value, it is what an
        # unsolved one looks like, and a set completed from it would be a
        # measurement nobody made. Withholding costs only the fill; the book
        # keeps the figure it already had.
        iv=q.iv or None,
        delta=q.delta or None,
        gamma=q.gamma or None,
        theta=q.theta or None,
        vega=q.vega if q.vega_known else None,
        open_interest=q.open_interest if q.open_interest_known else None,
    )


_STOCK_CATEGORY = "US_STOCK"

_LISTING_ROW_KEYS = ("instruments", "data", "items", "option_contracts", "contracts")
_SNAPSHOT_ROW_KEYS = ("data", "items", "quotes")

_BAR_TIMESPAN_1M = "M1"
"""``webull.data.common.timespan.Timespan.M1.name`` -- the plain string the
SDK's own `EasyEnum.__str__` produces, kept as a bare constant rather than an
SDK import for the same reason `_CATEGORY`/`_STOCK_CATEGORY` are: the SDK is
an optional extra and this module must be importable without it.
"""

_BATCH_BAR_GROUP_KEYS = ("data", "items", "results", "result")
"""Candidate keys for the *per-symbol* groups in a batch bars response body.

**Measured**, not guessed, as of round 3: `developer.webull.com/apis/docs/
reference/historical-bars.md` documents `POST /market-data/stocks/bars/list`
returning ``{"result": [{"symbol": ..., "result": [...]}]}``, and a read-only
production probe on 2026-09-24 (`tests/fixtures/webull_stock_bars_1m_recorded_
2026-09-24.json`) recorded exactly that shape. ``result`` is the real key; the
other three are kept as defensive fallbacks in case a different account tier
or endpoint version answers differently -- the same defensively-plural
reasoning `_rows_from_body` already applies to the listing and snapshot
bodies, and that every other endpoint on this SDK has needed
(`WebullBroker._order_rows`, `broker/webull.py:1665-1682`, four shapes for one
v3 endpoint alone). ``test_the_published_batch_bar_shape_was_read_as_no_bars``
mutation-proves this key is read.
"""

_BAR_LIST_KEYS = ("data", "items", "bars", "klines", "candles", "result")
"""Candidate keys for the list of individual bars inside one symbol's group.
``result`` is the measured key (see :data:`_BATCH_BAR_GROUP_KEYS`); the rest
are defensive fallbacks for the same reason.
"""

_BAR_TS_KEYS = ("timestamp", "trade_time", "time", "t")
"""Candidate keys for one bar row's own stamp, tried in order via
:func:`_bar_ts_from_value`.

**Measured**: the real field is ``time``, and it carries an ISO-8601 string
(``"2026-09-24T19:59:00.000+0000"``), not epoch-millis -- confirmed by both
the published docs and the recorded fixture above. The other three keys are
kept as defensive fallbacks. Deliberately NOT defaulting to the reader's own
wall clock when none of these parse: a bar whose timestamp cannot be read is
dropped by :func:`_bar_from_row` rather than reported at "now". A vendor that
stops advancing but keeps answering 200 must read as stale downstream
(`BarSeries.missed_bars`), never as fresh -- stamping it with the current time
would make a quiet feed indistinguishable from a live one, and the trend exit
(design §3) would keep voting on data that stopped moving.
``test_the_bar_feed_went_quiet_and_the_trend_kept_voting`` guards this.
"""


def _bar_rows_for_symbol(body: Any, symbol: str) -> list[dict]:
    """Every individual bar row for ``symbol``: :func:`_bar_group_for_symbol`'s
    rows, kept as its own name for the callers and tests that read only rows."""
    return _bar_group_for_symbol(body, symbol)[1]


def _bar_group_for_symbol(body: Any, symbol: str) -> tuple[dict | None, list[dict]]:
    """The matched group and every individual bar row for ``symbol`` in a
    batch-bars response body, as ``(group, rows)``.

    **The group and its rows can never come from different groups** (WB-A,
    design section 2.4): the same match yields both, so a ``delay_minutes``
    read off the group is the delay of exactly the rows returned. A flat
    (group-less) body, or no match, has no group (``None``).

    **Measured, round 3**: the real shape is a list of per-symbol groups, each
    holding its own nested bar list under ``result`` -- both the published
    docs and a recorded production probe agree
    (:data:`_BATCH_BAR_GROUP_KEYS`). The flat-list reading (a batch of one
    answered directly, each row a bar) is kept as a defensive fallback for a
    shape that has not been observed, the same defensively-plural reasoning
    `_rows_from_body` already uses for the listing and snapshot bodies.

    A top-level row is read as a *group* when it carries a list under one of
    :data:`_BAR_LIST_KEYS` and no ``close`` of its own; otherwise every
    top-level row is read as a bar directly. Rows are never mixed across the
    two readings (CLAUDE.md §2: "never mix sources inside one snapshot").

    **A lone group is read as this symbol's only when its own ``symbol`` is
    absent or blank (round 4, N1).** `top[0]` used to be taken whenever
    exactly one group came back, even when that group named a *different*
    symbol -- a batch of one asks the venue for one symbol, but nothing
    guarantees the venue echoes an empty or matching key on every shape, and
    a group that plainly says ``"AAPL"`` must never be read as TSLA's bars.
    `test_another_symbols_bars_were_read_as_this_symbols` guards this.
    """
    top = [r for r in _rows_from_body(body, _BATCH_BAR_GROUP_KEYS)
           if isinstance(r, dict)]
    if not top:
        return None, []
    wanted = symbol.strip().upper()

    def is_group(row: dict) -> bool:
        return (_f(row, "close") is None
                and any(isinstance(row.get(k), list) for k in _BAR_LIST_KEYS))

    if all(is_group(r) for r in top):
        group = next(
            (g for g in top
             if str(g.get("symbol") or "").strip().upper() == wanted),
            None)
        if group is None and len(top) == 1:
            lone = top[0]
            lone_symbol = str(lone.get("symbol") or "").strip()
            if not lone_symbol:
                # A lone un-keyed group is read as this symbol's, since
                # nothing else was asked for on a batch of one. A lone group
                # that names another symbol is never mixed in (CLAUDE.md §2).
                group = lone
        if group is None:
            return None, []
        return group, [r for r in _rows_from_body(group, _BAR_LIST_KEYS)
                       if isinstance(r, dict)]
    # Flat shape: the top-level rows are the bars themselves. A `symbol`
    # field per row, if present, is honoured rather than assumed, so a vendor
    # that ignored the batch filter cannot have another symbol's bars folded
    # silently into this one's series.
    return None, [r for r in top
                  if str(r.get("symbol") or wanted).strip().upper() == wanted]


def _bar_ts_from_value(raw: Any) -> dt.datetime | None:
    """One bar row's raw timestamp value as an aware UTC datetime, or ``None``.

    Tries the measured shape first -- an ISO-8601 string with milliseconds and
    a numeric UTC offset, e.g. ``"2026-09-24T19:59:00.000+0000"`` (recorded
    live, round 3) -- then falls back to `_when`'s epoch-millis reading, kept
    as a defensive fallback for the same reason the key tuples above are
    plural. Never guesses: an unparseable value is ``None``, dropped by
    :func:`_bar_from_row` rather than stamped with the current time.

    **Never raises (round 4, N2a).** An ISO stamp at the datetime bounds --
    e.g. ``"0001-01-01T00:00:00.000+1400"`` -- parses under `strptime`, but
    converting it to UTC subtracts 14 hours from `datetime.min` and
    `astimezone` raises `OverflowError`. The epoch-millis fallback already
    caught that; the ISO path did not, and it escaped `stock_bars` uncaught
    -- "a cycle never raises" (CLAUDE.md §6). Caught here the same way, and
    read as an unreadable stamp rather than a crash.
    `test_an_overflowing_timestamp_escaped_the_bar_reader` guards this.
    """
    if isinstance(raw, str):
        try:
            parsed = dt.datetime.strptime(raw, "%Y-%m-%dT%H:%M:%S.%f%z")
            return parsed.astimezone(dt.UTC)
        except ValueError:
            pass
        except OverflowError:
            return None
    # Epoch-millis fallback, the same reading `_when` gives every other
    # vendor stamp on this class.
    if raw in (None, "", 0):
        return None
    try:
        return dt.datetime.fromtimestamp(float(raw) / 1000.0, dt.UTC)
    except (TypeError, ValueError, OSError, OverflowError):
        return None


def _bar_from_row(row: dict) -> Bar | None:
    """One bar row as a :class:`~tbot.data.bars.Bar`, or ``None`` unreadable.

    A bar needs both a timestamp and a close to mean anything -- the same
    refusal `quote_from_snapshot` makes for a one-sided quote and `parse_chart`
    makes for a null close, extended here to the timestamp as well, because an
    invented timestamp is worse than a dropped bar: it is invented data
    (CLAUDE.md §2 -- "missing data must never become invented data").

    A row with no volume keeps its price and gets ``nan`` for volume, matching
    the sibling parser `bars.parse_sa_candles`: unknown is not zero, and
    ``_f(row, "volume") or 0.0`` used to read a vendor's silence as a confident
    "zero shares traded" (`test_a_missing_bar_volume_was_read_as_zero_shares_
    traded` guards this -- ``None or 0.0`` is ``0.0``, indistinguishable from a
    vendor that actually reported no trades).

    A missing open, high or low is `nan` for the same reason, not the close:
    ``_f(row, "open") or close`` used to read an absent field as the close
    price (invented data) and would also have misread a genuine ``0.0`` as
    missing, since ``0.0 or close`` evaluates to ``close``
    (`test_a_missing_high_was_invented_from_the_close`,
    `test_a_real_zero_open_was_not_read_as_missing`).

    **A non-finite price drops the whole bar (round 4, N3).** ``_f`` does
    ``float(raw)``, so a vendor ``"NaN"`` or ``"Infinity"`` close parses
    cleanly into a `nan`/`inf` float rather than failing -- and a `nan`
    close would still pass the ``close is None`` check above and become a
    bar that ``BarSeries.missed_bars`` reads as fresh. This is deliberately
    distinct from a *missing* field (`_f` returning ``None``, read as `nan`
    two paragraphs above): a present-but-non-finite value is a bad
    measurement, not an absent one, and CLAUDE.md §2 asks for it to be
    dropped rather than silently believed. `test_a_nan_close_became_a_fresh_
    bar` guards this.
    """
    ts = None
    for key in _BAR_TS_KEYS:
        ts = _bar_ts_from_value(row.get(key))
        if ts is not None:
            break
    close = _f(row, "close")
    if ts is None or close is None:
        return None
    if not math.isfinite(close):
        return None
    volume = _f(row, "volume")
    open_ = _f(row, "open")
    high = _f(row, "high")
    low = _f(row, "low")
    if any(v is not None and not math.isfinite(v) for v in (open_, high, low)):
        return None
    return Bar(
        ts=ts,
        open=open_ if open_ is not None else math.nan,
        high=high if high is not None else math.nan,
        low=low if low is not None else math.nan,
        close=close,
        # A present-but-non-finite volume is unknown, not a huge number
        # (EXV-3 V2): the same shared rule the `bars.py` parsers use.
        # `test_an_infinite_volume_was_kept_as_a_number` guards this.
        volume=(_finite_or_nan(volume) if volume is not None else math.nan),
    )


def _in_regular_session_by_calendar(ts: dt.datetime) -> bool:
    """Whether ``ts`` falls inside its own trading day's session -- the
    **exchange calendar**, not the Eastern clock alone (round 4, N4).

    Used only for the untagged-bar fallback in :meth:`WebullQuotes.stock_bars`
    (Webull tags every recorded row ``trading_session``, so this is inert
    against the measured shape). `Bar.is_regular_session` checks only whether
    the clock time falls inside 09:30-16:00 ET, which reads a bar timestamped
    10:00 ET on a full NYSE closure (July 3 2026), or 14:00 ET after a 13:00
    early close, as regular-session -- CLAUDE.md §1 is explicit that holidays
    and early closes "come from the exchange calendar" rather than a
    hard-coded list or a bare clock check.

    `session_for` is imported lazily here, matching `BarSeries.missed_bars`'s
    own use of it (`tbot/data/bars.py`) -- `tbot.data.bars` is already an
    unconditional import of this module, so `ET` costs nothing extra at
    module load; only the calendar schedule lookup itself is deferred to the
    one fallback path that needs it.
    """
    from tbot.market_calendar import session_for

    session = session_for(ts.astimezone(ET).date())
    return session is not None and session.contains(ts)


def _regular_session_bar(row: dict, bar: Bar) -> bool:
    """Whether this parsed bar belongs to the regular session. Never raises.

    The row's own ``trading_session`` tag decides when it has one (Webull tags
    every recorded row); an untagged row falls back to the **exchange
    calendar** (:func:`_in_regular_session_by_calendar`), never the clock alone.

    **A stamp the calendar cannot place is not regular session (EXV-3 V1).**
    ``docs/audit/fix-EX-E-verify.md`` section 6 fuzzed two of these: an
    untagged ISO stamp in year 1500 (``ValueError``, a nonexistent DST time,
    from ``pandas_market_calendars``) and an untagged epoch of
    -62135596800000 (``OverflowError`` from ``astimezone``). Either escaped
    the reader, which is documented "never raises" (CLAUDE.md section 6).
    A bar that cannot be placed cannot be judged in-session, so it is dropped
    like every other unreadable row -- guarded here in its own right, not left
    to the plausibility window upstream of it to make the case unreachable.
    `test_an_implausible_bar_stamp_escaped_the_reader` and
    `test_the_session_check_raised_on_a_stamp_the_calendar_cannot_place`
    guard this.
    """
    try:
        session = row.get("trading_session")
        if session is not None:
            return str(session).strip().upper() == "RTH"
        return _in_regular_session_by_calendar(bar.ts)
    except (OverflowError, ValueError, OSError):
        return False


PLAUSIBLE_SESSIONS_BACK = 10
"""A bar stamped earlier than this many SESSIONS before ``now`` is dropped
(EXV-3 V1). A 1200-count request of 1-minute bars reaches about three sessions
back, so ten is generous; it exists to refuse a corrupt stamp, not to trim."""


def _earliest_plausible_stamp(now: dt.datetime) -> dt.datetime:
    """The open of the session :data:`PLAUSIBLE_SESSIONS_BACK` sessions before
    the latest session at or before ``now``. Counted on the exchange calendar
    (CLAUDE.md section 1), so weekends and holidays are not sessions.

    Raises ``ValueError`` only if the calendar has no such session within
    sixty days, and ``OverflowError`` for a ``now`` at the datetime bounds;
    the caller reads either as an unreadable answer.
    """
    from tbot.market_calendar import session_for

    today = now.astimezone(ET).date()
    seen_latest = False
    back = 0
    for offset in range(60):
        session = session_for(today - dt.timedelta(days=offset))
        if session is None:
            continue
        if not seen_latest:
            seen_latest = True
            continue
        back += 1
        if back == PLAUSIBLE_SESSIONS_BACK:
            return session.open
    raise ValueError("no session found "
                     f"{PLAUSIBLE_SESSIONS_BACK} sessions back within 60 days")


def _delay_minutes_from_group(group: dict | None) -> float | None:
    """The matched symbol group's declared ``delay_minutes``, or ``None``.

    **Never defaulted to 0** (CLAUDE.md section 2, unknown is not zero): a
    feed that declares nothing is not a real-time feed, it is a feed that has
    not said. Absent, ``None``, a bool, a non-numeric string, a non-finite
    number or a negative one are all ``None``. Numeric strings read as numbers
    because Webull sends most of its numbers as strings. WB-B refuses to trade
    on anything but a declared ``0``.
    """
    if not isinstance(group, dict):
        return None
    raw = group.get("delay_minutes")
    if raw is None or isinstance(raw, bool):
        return None
    try:
        if isinstance(raw, (int, float)):
            value = float(raw)
        elif isinstance(raw, str):
            value = float(raw.strip())
        else:
            return None
    except (ValueError, OverflowError):
        return None
    return value if math.isfinite(value) and value >= 0 else None


def _series_from_rows(symbol: str, rows: list[dict],
                      now: dt.datetime) -> BarSeries | None:
    """``rows`` as an oldest-first, closed-only, regular-session 1-minute
    series, or ``None`` when nothing survives. May raise ``ValueError`` or
    ``OverflowError`` only from :func:`_earliest_plausible_stamp` (a ``now``
    the calendar cannot place); the caller treats that as an unreadable answer.

    Each row is dropped, never raised, when it is unparseable
    (:func:`_bar_from_row`), earlier than :data:`PLAUSIBLE_SESSIONS_BACK`
    sessions back (EXV-3 V1) or not regular session
    (:func:`_regular_session_bar`). The floor is applied BEFORE the session
    check so an absurd past stamp never reaches the calendar. Bars are stamped
    at their OPEN (bars.py); ``closed_only`` then removes the minute still
    forming and every bar stamped after ``now``. That is STRICTER than EXV-3
    V1's "no later than now plus one minute" (a bar stamped in the future has
    not closed), so the ceiling is not coded a second time: a separate check
    could never change an answer, and a test of it would pass with the check
    deleted. `test_a_bar_stamped_in_the_future_was_served` guards the
    behaviour through ``closed_only``, including that the caller's own
    ``now`` is the clock it is given. `BarSeries.closed_only` is itself
    guarded against an overflowing stamp (EXV-3, 820b8a9) and is called here
    without re-implementing that.
    """
    floor = _earliest_plausible_stamp(now)
    bars = []
    for row in rows:
        bar = _bar_from_row(row)
        if bar is None:
            continue
        if bar.ts < floor:
            continue
        if not _regular_session_bar(row, bar):
            continue
        bars.append(bar)
    bars.sort(key=lambda b: b.ts)
    try:
        closed = BarSeries(symbol, "1m", bars).closed_only(now)
    except (OverflowError, ValueError):
        return None
    return closed if closed.bars else None


def _series_with_pre_from_rows(symbol: str, rows: list[dict],
                               now: dt.datetime) -> BarSeries | None:
    """``rows`` as an oldest-first, closed-only series of the minutes the venue tags ``PRE`` or
    ``RTH``, or ``None`` when nothing survives. For the pre-market analysis only.

    A row survives when its ``trading_session`` tag is ``PRE`` and its stamp lies BEFORE that
    day's open on a trading day, or ``RTH`` (or untagged, then by the exchange calendar) and
    inside the session. Any other tag (after hours, overnight) and any ``PRE`` row stamped at or
    after the bell is dropped: a tag the clock contradicts is a bad row, not a bar. Same floor
    and same closed-only rule as :func:`_series_from_rows`. May raise ``ValueError`` or
    ``OverflowError`` only from the floor, which the caller reads as an unreadable answer.
    """
    floor = _earliest_plausible_stamp(now)
    bars = []
    for row in rows:
        bar = _bar_from_row(row)
        if bar is None or bar.ts < floor:
            continue
        tag = str(row.get("trading_session") or "").strip().upper()
        try:
            if tag == "PRE":
                session = session_for(bar.ts.astimezone(ET).date())
                if session is None or bar.ts >= session.open:
                    continue
            elif tag == "RTH" or tag == "":
                if not _regular_session_bar(row, bar):
                    continue
            else:
                continue
        except (OverflowError, ValueError, OSError):
            continue
        bars.append(bar)
    bars.sort(key=lambda b: b.ts)
    try:
        closed = BarSeries(symbol, "1m", bars).closed_only(now)
    except (OverflowError, ValueError):
        return None
    return closed if closed.bars else None


def _rows_from_body(body: Any, keys: tuple[str, ...]) -> list[dict]:
    """Every record in an SDK response body, whatever it is wrapped in.

    Mirrors `WebullBroker._order_rows` (`broker/webull.py:1665-1682`), which
    documents four different shapes this same SDK has been observed answering
    with for one v3 endpoint alone: a bare list, `{"data": [...]}`,
    `{"orders": [...]}`, `{"items": [...]}`. Nothing in the unread OpenAPI
    docs (F9) pins the listing or the stock-snapshot shape down, so both are
    read the same defensively-plural way -- trying each candidate key in turn
    -- rather than betting the whole feature on one guessed field name.
    """
    if isinstance(body, list):
        return [r for r in body if isinstance(r, dict)]
    if not isinstance(body, dict):
        return []
    for key in keys:
        value = body.get(key)
        if isinstance(value, list):
            return [r for r in value if isinstance(r, dict)]
        if isinstance(value, dict):
            return [value]
    return []


BAR_COUNT_MAX = 1200
"""The most 1-minute bars one request asks for. The SDK docstring says "maximum
is 1200"; Webull's raw reference says 1200 "(M1 supports up to 1650)". The two
sources disagree (design F4), so the LOWER one is used until a read-only probe
settles it (CLAUDE.md section 8)."""

SHADOW_BARS_CATEGORIES = ("US_STOCK",)
"""The venue categories the record-only bars lane may ask for. ``US_STOCK`` is TSLA, the one
symbol the MACD/RSI watcher still asks about (its pre-market look). ``US_ETF``, which was SPY and
QQQ (`docs/audit/webull-premarket-probe-2026-10-05.json`), was removed on 20 Nov 2026 (N13): the
operator does not want the watcher on SPY or QQQ, and a category that is not listed is not asked,
whoever calls. Anything else is not asked.

*24 Nov 2026 (F16):* the market lane asks ``US_ETF`` through :meth:`WebullQuotes.market_bars_fetch`,
a method of its own with its own list and its own breaker (the operator approved it at 03:04 ET);
this door, ``shadow_bars_fetch``, stays closed to the ETF category."""

SHADOW_BARS_SYMBOLS = ("TSLA",)
"""The symbols the record-only bars lane may ask for: TSLA, the one symbol the MACD/RSI watcher
still watches (N13, 20 Nov 2026). The lane had a list of categories and no list of symbols, so
``shadow_bars_fetch("SPY", category="US_STOCK")`` would still have reached the SDK, and the
operator does not want SPY or QQQ requests. Matched exactly, with no case folding or trimming: a
symbol that is not on the list is refused, never corrected. To watch another symbol, add it here in
a reviewed change; ``tbot.data.watch_bars.SYMBOL_CATEGORY`` is the watcher's own map and must agree
(``tests/test_the_watcher_lane_asked_for_a_symbol_other_than_tsla.py``)."""

SHADOW_BARS_SESSIONS = ("RTH", "PRE,RTH")
"""``RTH`` sends exactly the request the TSLA bars book sends (no session field). ``PRE,RTH``
adds the venue's ``trading_sessions`` parameter (the 5 Oct probe sent it and the venue tagged
the extended-hours rows ``PRE``), for the pre-market analysis alone."""

SHADOW_BARS_FAILURES = 3
SHADOW_BARS_FAILURE_HOLD_S = 300.0
SHADOW_BARS_RATE_LIMIT_HOLD_S = 900.0
"""The record-only lane's OWN breaker: three failures in a row shut it for five minutes, and a
single HTTP 429 for fifteen. It is not the TSLA bars breaker (``_bar_*``) and not the shared pair
(``_failures``): see :meth:`WebullQuotes.shadow_bars_fetch`."""

MARKET_BARS_SYMBOLS = ("SPY", "QQQ")
"""The two symbols of the market lane (F16, 24 Nov 2026): a record-only reading of the market, SPY and
QQQ one-minute bars, asked in ONE batched request. Matched exactly as an ordered pair, with no case
folding, no trimming, no subset and no extra symbol: a list that is not exactly this pair is refused
before any request, never corrected. The operator removed SPY and QQQ from the MACD/RSI WATCHER on 19
Nov 2026 (N13) and approved this separate, record-only lane on 24 Nov 2026 at 03:04 ET; the watcher's
own door (:data:`SHADOW_BARS_SYMBOLS`) stays TSLA-only. ``tbot.data.market_lane.MARKET_SYMBOLS`` is the
lane's own copy and a test holds the two equal."""

MARKET_BARS_CATEGORY = "US_ETF"
"""The venue category of the market lane. Not an argument of :meth:`WebullQuotes.market_bars_fetch`: a
caller cannot ask this lane for another category."""

MARKET_BARS_FAILURES = 3
MARKET_BARS_FAILURE_HOLD_S = 300.0
MARKET_BARS_RATE_LIMIT_HOLD_S = 900.0
"""The market lane's OWN breaker, copied from the watcher lane's: three failures in a row shut it for
five minutes, one HTTP 429 for fifteen. It is not the shared pair (``_failures``: the chain, the
listing, the stock print, the held read and the entry read), not the TSLA bars breaker (``_bar_*``: the
bars the exits and the MACD/RSI rule read) and not the watcher lane's (``_shadow_bars_*``). The vendor
counts per endpoint and per key, so a local breaker cannot lower the vendor's count; it decides only how
the bot reacts after a 429."""

DEFAULT_BAR_COUNT = 200
"""The SDK's own default, used when a caller's count is not a usable number."""


@dataclass(frozen=True, slots=True)
class BarFetch:
    """One answered 1-minute bars request (design section 2.4).

    The bar book (WB-B) reads these five fields **by name** through its own
    structural Protocol and never imports this class, so the names are the
    contract.
    """

    series: BarSeries | None
    """RTH 1-minute bars, oldest first, ``closed_only(now)`` applied. ``None``
    when no row survived: the venue answered and had nothing usable."""

    delay_minutes: float | None
    """The matched symbol group's declared delay. ``None`` when absent,
    non-numeric, non-finite or negative -- **never defaulted to 0**."""

    endpoint: str
    """The data host that was asked (``self._endpoint``)."""

    requested_at: dt.datetime
    """Aware UTC wall clock read immediately BEFORE the POST. The vendor's
    snapshot is taken after the request is sent, so stamping before errs toward
    "not yet final"; stamping after the response would err the other way."""

    count: int
    """The count actually sent, clamped to ``1..BAR_COUNT_MAX``."""


def _require_aware(value: dt.datetime, name: str) -> None:
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        raise ValueError(f"{name} must be a timezone-aware datetime")


def _clamp_bar_count(count: Any) -> int:
    """``count`` as an int in ``1..BAR_COUNT_MAX``; the SDK default if it is
    not a finite number. What was actually sent is reported on
    :class:`BarFetch`, so a substituted default is visible, not silent."""
    try:
        n = int(count)
    except (TypeError, ValueError, OverflowError):
        return DEFAULT_BAR_COUNT
    return max(1, min(BAR_COUNT_MAX, n))


def _under_the_breaker_lock(method):
    """Run a breaker method with ``self._breaker_lock`` held.

    R4 (17 Nov 2026): the chain builder keeps several option-snapshot requests in flight,
    so the counters below can be reached from more than one thread. The lock is re-entrant
    and is held for the whole method, so a count, the escalation sets and the deadline
    always change together. The dispatcher still counts outcomes from ONE thread, in
    dispatch order (:meth:`WebullQuotes.settle_snapshot_attempt`); this lock is what keeps
    the other callers (the listing, the stock print, the watch) from interleaving with it.
    """
    @functools.wraps(method)
    def locked(self, *args, **kwargs):
        with self._breaker_lock:
            return method(self, *args, **kwargs)
    return locked


@dataclass(frozen=True, slots=True)
class SnapshotAttempt:
    """ONE option-snapshot request, sent and read, and NOT yet counted toward the breaker.

    Made by :meth:`WebullQuotes.snapshot_attempt` on a worker thread, counted by
    :meth:`WebullQuotes.settle_snapshot_attempt` on the dispatcher thread, in the order the
    requests were SENT. Why the two are apart is in the docstring of the second.

    ``n`` is how many symbols were asked. ``sent_at`` is the breaker clock at the moment the
    request left, or ``None`` when it never left (the breaker was open): an attempt that was
    never sent is never counted. ``answers`` holds the rows the venue answered, keyed by
    symbol, empty when the request failed or answered nothing readable. ``error`` is the
    request's own failure and ``kind`` its class (``timeout``, ``rate_limit``,
    ``connection``, ``server`` or ``unclassified``), both ``None`` when the venue answered.
    """

    n: int
    sent_at: float | None
    answers: dict[str, Snapshot]
    error: BaseException | None = None
    kind: str | None = None

    @property
    def timed_out(self) -> bool:
        """True when the request failed by timing out: the only failure worth asking again."""
        return self.kind == FAILURE_TIMEOUT


class WebullQuotes:
    """Option quotes from Webull. Reads; cannot trade.

    There is no ``submit``, no ``cancel``, no ``preview`` and no account id on
    this class, and it never imports ``TradeClient``. That is not a convention --
    `tests/test_webull_quotes.py` parses this module and fails the build if any
    of it changes, because the production quotes host and the production
    real-money order host are the same endpoint.
    """

    def __init__(self, *, app_key: str, app_secret: str,
                 endpoint: str = DEFAULT_DATA_ENDPOINT, region: str = "us",
                 connect_timeout_s: float = CONNECT_TIMEOUT_S,
                 read_timeout_s: float = READ_TIMEOUT_S) -> None:
        if not (app_key and app_secret):
            raise ValueError("webull quotes: credentials are incomplete")
        # Refused here as well as in `from_env`, because a script builds this
        # class directly from its own environment read
        # (`scripts/compare_webull_chain.py`) and would otherwise learn about a
        # malformed host from a DNS error. `from_env` checks first and returns
        # `None`, so the cycle's path never reaches this raise.
        problem = endpoint_problem(endpoint)
        if problem is not None:
            raise ValueError(
                f"webull quotes: {endpoint[:120]!r} is not a hostname "
                f"({problem})")
        self._app_key = app_key
        self._app_secret = app_secret
        self._endpoint = endpoint
        self._region = region
        self._connect_timeout_s = float(connect_timeout_s)
        self._read_timeout_s = float(read_timeout_s)
        # R4: the SDK clients are built once, under this lock, however many threads ask first.
        self._build_lock = threading.RLock()
        # R4: held for the whole of `_record_failure` and `_record_success`.
        self._breaker_lock = threading.RLock()
        self._api: Any = None
        # `_instrument_api` (listing) and `_market_api` (equity snapshot) are
        # the two new operations G1 adds. Each is cached separately, exactly
        # like `_api`, so a test may override one without building a real SDK
        # client for the others -- and so a real caller pays the ApiClient
        # build cost once no matter how many of the three it ends up using
        # (`_build_data_client` below).
        self._instrument_api: Any = None
        self._market_api: Any = None
        self._sdk_data: Any = None
        # The per-host breaker. One instance reads one endpoint, so per
        # instance is per host. `_clock` is monotonic: a wall-clock step must
        # not open or close it. It also counts the time the machine sleeps
        # (`_breaker_clock`, group BRK-AWAKE): on macOS `time.monotonic` stops
        # asleep, so a breaker opened by a DarkWake cycle outlived a 2 h 40 min
        # sleep by 895 awake seconds. It is shared by every method on this
        # class -- `snapshot`, `list_contracts` and `stock_snapshot` alike --
        # which is the point of building one reader per host rather than one per
        # feature (design §5). A breaker that runs out asleep lets a DarkWake
        # cycle probe; a failed probe must not climb the ladder (`_last_failure_at`).
        self._clock: Callable[[], float] = _breaker_clock
        self._failures = 0
        self._open_until: float | None = None
        # Group O-B: was every failure since the last success a timeout, and
        # how many times has the breaker opened since. In memory only: a
        # restart starts closed, with a clean slate. KEYED PER ENDPOINT
        # (``snapshot``, ``list_contracts``, ``stock_snapshot``): the breaker
        # itself is shared, but the escalation is not, because the chain
        # builder asks ``stock_snapshot`` first every cycle and that call is
        # the probe after a cooldown. A healthy stock answer must close the
        # shared breaker, yet it must not make a still-timing-out option
        # snapshot forget its escalation, or the option endpoint is hit with
        # three timeouts every cycle for as long as the stock endpoint answers
        # (measured: 180 requests in 60 one-minute cycles against about 12
        # under the old rule). ``test_a_healthy_stock_endpoint_made_the_
        # timing_out_option_endpoint_forget_its_escalation`` guards this.
        # ``_non_timeout_sources`` holds the endpoints whose failures since
        # their last success included something other than a timeout or a
        # connection error (:data:`_TRANSIENT_KINDS`, group BRK-CONN: the name is
        # the original spelling); while it is non-empty the run is not "only
        # timeouts" for any endpoint.
        self._non_timeout_sources: set[str] = set()
        # ``_connection_sources``: the endpoints whose failures since their last
        # success included a connection error. It changes no cooldown; it only
        # lets the opening line say the run was not purely timeouts.
        self._connection_sources: set[str] = set()
        self._openings: dict[str, int] = {}
        # The OLD rule's own deadline (see :func:`breaker_deadline`): the first
        # opening of a run + 900 s, moved only by a request sent at or after it.
        # No opening except a 429 keeps the breaker shut past it. One per
        # breaker, not per endpoint; ``None`` while no run is outstanding.
        self._cutoff: float | None = None
        # Row 19: True only while `_open_until` was set by an OPENING whose head reads "N consecutive
        # timeouts" (no connection error, no 5xx/401/unclassified, no 429). Set in `_record_failure`
        # beside the deadline it describes, cleared at every other opening and every success; a straddle
        # hold that is not an opening leaves it as it was (False: a success cleared it); a straddle hold
        # that is an opening is marked by that opening, from its own cause. A deadline set by hand reads
        # False. `held_hold_reason` reads the two together under
        # `_breaker_lock`. In memory only: a restart starts False.
        self._open_transient = False
        # When this breaker last recorded a failure (``_clock`` reading), so that
        # a silence longer than :data:`QUIET_RUN_GAP_S` (a sleep) ends the run
        # instead of letting DarkWake probes climb the ladder (BRK-AWAKE round 2).
        self._last_failure_at: float | None = None
        # `stock_bars` (design §3, G-E) gets its OWN breaker state, kept
        # entirely separate from the pair above. Design §5's "one reader, one
        # per-host breaker" is about credentials and connection, not about
        # every endpoint sharing one failure count: a single HTTP 429 on the
        # bars endpoint must not silence the option-chain snapshot and
        # listing calls this same reader serves for up to 900s (round 4, N5).
        # `test_a_bar_rate_limit_silenced_the_option_chain` guards this.
        self._bar_failures = 0
        self._bar_open_until: float | None = None
        self._bar_open_reason: str | None = None
        # True while every bars failure since the last answer was a timeout or a
        # connection error (BRK-CONN; the original spelling), and whether one of
        # them was a connection error (wording only).
        self._bar_run_timeouts_only = True
        self._bar_run_connection_errors = False
        self._bar_openings = 0
        self._bar_cutoff: float | None = None
        self._bar_last_failure_at: float | None = None      # as ``_last_failure_at``
        # HELD-WATCH-A: the watch's OWN transient breaker (see `watch_snapshot`). Its failure
        # count, its cooldown and its escalation are kept apart from the shared pair above, so
        # a watch that times out cannot move the scan's `_failures`. The failure COUNT is kept
        # PER ENDPOINT (`snapshot`, `stock_snapshot`): a stock print that answers must not make
        # three option timeouts forget themselves. In memory only: a restart starts closed, with
        # a clean slate, as every breaker here does.
        self._watch_failures: dict[str, int] = {}
        self._watch_open_until: float | None = None
        self._watch_openings = 0
        # Row 19, fix round 2: True once a held request has been sent through a shared pause, until the
        # option endpoint answers the scan or a held or watch request is answered. It says that the
        # held path's failure count and rung were climbed by requests sent through a pause, which the
        # scan's next option answer (the host is back) forgets (`_record_success`). In memory only.
        self._held_through_pause = False
        # HELD-READ-EVERY-5S: one held request in flight at a time (try-acquire, never waited for).
        self._held_inflight = threading.Lock()
        # The wall clock, read for exactly two purposes: `BarFetch.requested_at`
        # (and the reopen time `bar_breaker_reason` prints), and the instant a
        # stock snapshot was read (`_stock_prints`, the open record). Never used
        # to decide whether the breaker is open -- that is `_clock`, monotonic.
        self._wall_clock: Callable[[], dt.datetime] = (
            lambda: dt.datetime.now(dt.UTC))
        # The last stock print this process read per symbol, with the instant
        # it was read: what `vendor_open` reduces. In memory only -- the value
        # lives at the vendor and is re-read by the first chain build after a
        # restart. Written by `stock_snapshot`, read by `vendor_open`.
        self._stock_prints: dict[str, tuple[StockPrint, dt.datetime]] = {}
        # The record-only bars lane (the MACD-RSI watcher's TSLA pre-market look) gets its
        # OWN breaker, apart from `_bar_*` (the TSLA bars book) and `_failures` (the chain). A 429
        # sent for a record-only look must never silence the bars the TSLA exits and the
        # MACD/RSI rule read: `test_a_watcher_429_opened_the_tsla_breaker` guards this.
        self._shadow_bars_failures = 0
        self._shadow_bars_open_until: float | None = None
        self._shadow_bars_open_reason: str | None = None
        # The market lane (F16, 24 Nov 2026: SPY and QQQ, one batched `US_ETF` request a cycle, record
        # only) gets its OWN breaker too, apart from `_failures` (the shared pair), `_bar_*` (the TSLA
        # bars breaker) and `_shadow_bars_*` (the watcher's lane). Its request runs on a daemon thread
        # behind a wall (`tbot.data.market_lane`), so its state is changed from that thread and read from
        # the loop's: one small lock. In memory only: a restart starts closed.
        self._market_bars_lock = threading.Lock()
        self._market_bars_failures = 0
        self._market_bars_open_until: float | None = None
        self._market_bars_open_reason: str | None = None
        # The symbols whose group the last answer did not name: a missing group is said ONCE for the episode
        # (a WARNING), and its return once (an INFO), never once a cycle (F16 fix round, review F4).
        self._market_bars_missing: set[str] = set()

    # ------------------------------------------------------------------ arming
    @classmethod
    def from_env(cls, env: dict | None = None) -> WebullQuotes | None:
        """Build from the host's environment, or ``None`` if it is not armed.

        ``None`` is the shipped answer. A source that constructs itself because
        a key happened to be present is a source nobody chose.

        ``None`` is also the answer to a *misconfigured* endpoint, and that is
        the conservative assumption stated out loud: the supplement is off for
        this run and the log says why and how to fix it. It is not an error a
        caller has to handle -- ``app.build`` already treats ``None`` as "this
        source does not exist", so the chain the bot already trusts is what
        decides, exactly as it does on a host that never armed the venue.
        """
        e = os.environ if env is None else env
        wants = armed_for(e)
        if not wants:
            return None
        key = str(e.get("WEBULL_DATA_APP_KEY", "")).strip()
        secret = str(e.get("WEBULL_DATA_APP_SECRET", "")).strip()
        if not (key and secret):
            # Named rather than silently falling back to the TRADING credentials.
            # Those point at the sandbox and belong to the order path; borrowing
            # them here is how a quotes change reaches a venue that takes orders.
            # `wants` rather than `ARM_KEY` alone in the message, because
            # `TBOT_WEBULL_CHAIN` can be the switch that armed this and only
            # this -- `ARM_KEY` would misname the cause on that host.
            log.warning(
                "armed for %s but WEBULL_DATA_APP_KEY/WEBULL_DATA_APP_SECRET "
                "are not set; refusing to borrow the trading credentials",
                sorted(wants))
            return None
        # Absent means "use the documented default". Present-but-unusable does
        # NOT: an operator who typed a production host and silently got the
        # sandbox would be reading a different venue from the one they
        # configured, under a provenance string that names neither. Unknown is
        # not zero, and a misconfigured venue is not the default venue.
        endpoint = (str(e.get("WEBULL_DATA_ENDPOINT", "")).strip()
                    or DEFAULT_DATA_ENDPOINT)
        problem = endpoint_problem(endpoint)
        if problem is not None:
            log.error(
                "WEBULL_DATA_ENDPOINT is not a hostname -- %s. Read as %r. "
                "load_dotenv must not learn to strip '#' globally: a secret "
                "may legitimately contain one and truncating a credential "
                "silently is the worse failure, so the correction belongs in "
                "the file -- put the bare hostname alone on the line and move "
                "the note to its own line above it. Measured quotes are OFF "
                "for this run; the chain and every existing source are "
                "unaffected.",
                problem, endpoint[:120])
            return None
        # Row 19: say once at boot which pause rule the held read runs under (S3 of the review of
        # 22 Nov 2026). Read from the constant, so the line is true after its rollback.
        log.info("webull quotes: the in-cycle held read is skipped when %s", held_read_pause_words())
        return cls(
            app_key=key, app_secret=secret,
            endpoint=endpoint,
            region=(str(e.get("WEBULL_DATA_REGION", "")).strip() or "us"),
        )

    # ------------------------------------------------------------------ client
    def _client(self) -> Any:
        """The SDK's option market-data operations (``snapshot``'s client).

        ``DataClient`` only. The trading client is not imported in this module
        and must not be: on production both are reached through the same
        endpoint, so the only thing separating a quote from a real-money order
        is which class is constructed.
        """
        # Built once, under a lock (R4): two worker threads asking at the same moment must
        # not each build a client (two token checks, one client thrown away mid-request).
        if self._api is None:
            with self._build_lock:
                if self._api is None:
                    self._api = self._build_data_client().option_market_data
        return self._api

    def _instrument_client(self) -> Any:
        """The SDK's listing operations (``list_contracts``'s client).

        Same ``DataClient``, same underlying ``ApiClient`` and therefore the
        same per-host breaker as :meth:`_client` -- built once and shared, per
        :meth:`_build_data_client`, never a second credentialed client for a
        second feature.
        """
        if self._instrument_api is None:
            with self._build_lock:
                if self._instrument_api is None:
                    self._instrument_api = self._build_data_client().instrument
        return self._instrument_api

    def _market_client(self) -> Any:
        """The SDK's equity market-data operations (``stock_snapshot``'s
        client). Same client as :meth:`_client` and :meth:`_instrument_client`.
        """
        if self._market_api is None:
            with self._build_lock:
                if self._market_api is None:
                    self._market_api = self._build_data_client().market_data
        return self._market_api

    def _build_data_client(self) -> Any:
        """The SDK's ``DataClient``, built once and shared by every operation.

        One ``ApiClient`` -- one per-host breaker, one silenced logger, one
        pinned retry policy -- no matter how many of :meth:`_client`,
        :meth:`_instrument_client` and :meth:`_market_client` a caller ends up
        using in a cycle, and no matter how many threads ask at once (R4: the
        build runs under :attr:`_build_lock`, and a thread that waited for it
        finds the client already built).
        """
        if self._sdk_data is not None:
            return self._sdk_data
        with self._build_lock:
            if self._sdk_data is not None:
                return self._sdk_data
            return self._make_data_client()

    def _make_data_client(self) -> Any:
        """The body of :meth:`_build_data_client`. Call it only with the lock held."""
        try:
            from webull.core.client import ApiClient
            from webull.data.data_client import DataClient
        except ImportError as exc:                     # pragma: no cover - env
            raise RuntimeError(
                "webull quotes: the SDK is not installed. It is an optional "
                "extra so a host that has not asked for the venue cannot reach "
                "it. `pip install '.[webull]'` to add it."
            ) from exc
        client = ApiClient(self._app_key, self._app_secret, self._region,
                           connect_timeout=self._connect_timeout_s,
                           timeout=self._read_timeout_s,
                           # F8: the SDK default is already `False`, and a
                           # default is not a guarantee -- an SDK upgrade that
                           # changes it would make `_handle_retry_and_timeout`
                           # (`webull/core/client.py:315-316`) call
                           # `time.sleep` inside this cycle, on the thread that
                           # owns the cycle budget. Pinned explicitly so that
                           # stays a decision this file made, not an SDK
                           # default this file merely inherited.
                           # `test_the_sdk_retry_policy_would_sleep_inside_
                           # the_cycle` reads the constructor call, not the
                           # SDK's own default.
                           auto_retry=False)
        client.add_endpoint(self._region, self._endpoint)
        # Set on the built client rather than passed to `ApiClient(...)`: the
        # SDK's `TokenManager.check_token` reads them back through
        # `get_token_check_*_seconds()`, which returns exactly these two
        # attributes, and a constructor keyword would break every stand-in
        # client the suite builds to watch which host is dialled. If the SDK
        # ever renames them, `test_a_pending_data_token_held_the_cycle_for_
        # three_hundred_seconds` runs the SDK's real loop and fails.
        client._token_check_duration_seconds = TOKEN_CHECK_DURATION_S
        client._token_check_interval_seconds = TOKEN_CHECK_INTERVAL_S
        # Before `DataClient(...)`: its constructor is what attaches the
        # handlers, and it makes a network call on the next line, so silencing
        # afterwards would already be one request too late.
        _silence_sdk_logging(client)
        self._sdk_data = DataClient(client)
        return self._sdk_data

    # ----------------------------------------------------------------- breaker
    def _redacted(self, exc: BaseException) -> str:
        """The exception's own words, without either credential, truncated.

        The cause is what the 2026-09-19 log line was missing: it said
        ``ClientException`` sixteen times and never ``Failed to resolve``.
        The credentials are cut out in case a vendor ever echoes them.
        """
        text = " ".join(str(exc).split())
        for secret in (self._app_key, self._app_secret):
            # A string under eight characters is not a credential -- the data
            # pair measured 21 and 24 -- and replacing every occurrence of one
            # would erase the very cause this line exists to name.
            if secret and len(secret) >= 8:
                text = text.replace(secret, "<redacted>")
        return text[:200]

    def _breaker_open(self) -> bool:
        # One read of the deadline, then the clock. Two reads of `_open_until` let a close on
        # another thread land between them and compare the clock with `None` (R4).
        until = self._open_until
        return until is not None and self._clock() < until

    def breaker_reason(self) -> str | None:
        """``"<host>: breaker open (Ns)"``, or ``None`` while it is closed.

        Follows the `_cboe` precedent (`app.py:4487-4498`, design §1): a
        caller that gets `None`/`{}` back from an open breaker cannot tell a
        quiet cycle from a tripped one without asking separately, and the
        chain builder logs one line a cycle that needs to say which.
        """
        until = self._open_until
        if until is None or not self._clock() < until:
            return None
        remaining = max(0.0, until - self._clock())
        return f"{self._endpoint}: breaker open ({remaining:.0f}s)"

    @_under_the_breaker_lock
    def _record_failure(self, exc: BaseException, n: int,
                        source: str = "snapshot", *,
                        sent: float | None = None) -> None:
        """A request to ``source`` failed. ``sent`` is when it was SENT (the
        cut-off is judged on that, never on when the failure was recorded)."""
        now = self._clock()
        if run_went_quiet(now, self._last_failure_at):
            # More than a full cooldown and two cycles since this breaker last
            # failed: the machine slept (or the loop stood still), and the run
            # before that is not evidence about now. A DarkWake probe that failed
            # with the network down must not have climbed the ladder the first
            # probe of the real wake is then judged on. The failure COUNT stays:
            # the breaker is still half open (one probe, re-open at once).
            # The CUT-OFF stays too (``self._cutoff`` is deliberately NOT
            # cleared): it is the old flat rule's own deadline, not evidence
            # about the network. Clearing it meant a 5xx, a 401 or an
            # unclassified error after a silence was held from its THIRD
            # failure instead of re-arming the cut-off from its first, as the
            # flat rule does (Opus review of 9a15cc4, B1;
            # ``test_503s_after_a_silence_were_held_from_their_third_failure_
            # not_rearmed_from_their_first``).
            self._openings.clear()
            self._non_timeout_sources.clear()
            self._connection_sources.clear()
        self._last_failure_at = now
        self._failures += 1
        kind = classify_failure(exc)
        if kind not in _TRANSIENT_KINDS:
            # One failure of another kind (a 5xx, a 401, something nobody can
            # classify), or a 429, ends the "only timeouts and connection
            # errors" run of THIS endpoint until its next success: the
            # transient kinds are never mixed with anything else.
            self._non_timeout_sources.add(source)
        if kind == FAILURE_CONNECTION:
            self._connection_sources.add(source)
        # Failures are counted across endpoints, so the "only timeouts" test is
        # too: a 5xx on the listing followed by two option timeouts is a mixed
        # run and takes the full cooldown. (A connection error on the listing
        # followed by two option timeouts is not: both are transient kinds, group
        # BRK-CONN.) Unknown is the conservative case.
        only_timeouts = not self._non_timeout_sources
        connection_errors = bool(self._connection_sources)
        openings = self._openings.get(source, 0)
        log.warning("webull quotes: snapshot failed for %d symbol(s) "
                    "(%s: %s)", n, type(exc).__name__, self._redacted(exc))
        # A 429 means the venue is actively telling us to stop, right now --
        # waiting for `BREAKER_THRESHOLD` more failures would mean asking
        # again inside the very cycle the venue just refused.
        rate_limited = kind == FAILURE_RATE_LIMIT
        # Row 19. ONE expression feeds the flag and the head (`_opening_cause`), so a pause the log calls
        # "N consecutive timeouts" is the only one the held read may enter. `only_timeouts` alone would
        # be wrong: it means "only the transient kinds" and includes connection errors (BRK-CONN).
        transient_open = only_timeouts and not connection_errors and not rate_limited
        straddle = straddled(now, now if sent is None else sent, self._cutoff)
        self._cutoff = cutoff_after_failure(
            now, now if sent is None else sent, self._cutoff)
        if straddle:
            # A slow request sent before the cut-off and recorded after it: the
            # follow-up requests of this cycle are not ones the old rule would
            # have sent, and a failure of one would re-arm the cut-off a cycle
            # late. The hold keeps them out; the next cycle's probe is the old
            # rule's own. When this failure also opens the breaker, the opening
            # below sets its own (capped) deadline over this one. The flag is not touched here: a
            # straddle hold that is not an opening only exists while the count is under the
            # threshold, and a success (which cleared the flag) put it there; a straddle hold that IS
            # an opening is marked by the opening below, from its own cause (N1 of the review).
            self._open_until = now + STRADDLE_HOLD_S
        if rate_limited or self._failures >= BREAKER_THRESHOLD:
            if not transient_open:
                self._open_transient = False         # first, so no reader sees the new deadline marked
            self._open_until, self._cutoff = breaker_deadline(
                now, now if sent is None else sent, rate_limited,
                only_timeouts, openings, self._cutoff)
            self._open_transient = transient_open
            cooldown = self._open_until - now
            self._openings[source] = openings + 1
            log.warning(
                "webull quotes: %s against %s; not asking again for %.0fs%s. "
                "The chain builder skips its snapshot cycles while this is "
                "open, and the contracts under consideration carry no "
                "measured quote meanwhile.",
                _opening_cause(rate_limited, only_timeouts, self._failures,
                               connection_errors),
                self._endpoint, cooldown,
                _opening_note(rate_limited, only_timeouts, connection_errors))
        if rate_limited and self._held_keep_trying:
            # HELD-READ-EVERY-5S: ANY 429 (the scan's, the listing's, a stock print's, the entry read's or a
            # held request's) also sets the held read's own short wait; the shared 900 s above is unchanged.
            self._note_held_rate_limit(now)

    @_under_the_breaker_lock
    def _record_success(self, source: str = "snapshot", *,
                        forget: bool = True,
                        sent: float | None = None) -> None:
        """The host answered ``source``. Closes the shared breaker.

        ``sent`` is when the answered request was SENT. Only an answer to a
        request sent at or after the cut-off ends the run (the old rule would
        have received that answer); an answer to one sent before it closes the
        breaker, which is the gain, but the cut-off survives it, so a later
        timeout cannot keep the breaker shut past the old rule's own deadline.

        ``forget`` is True when the ENDPOINT has fully answered, and then (only
        then) it forgets its own escalation; a partial answer (the first option
        batch came back, the rest timed out) closes the breaker but leaves the
        endpoint's climb where it was, or it would restart at 30 s every cycle
        (review of 3fb52df, concern C2)."""
        if self._open_until is not None:
            log.info("webull quotes: %s answered again; breaker closed",
                     self._endpoint)
        if self._held_keep_trying and source == "snapshot":
            self._held_429_streak = 0            # an answered option request ends a run of 429s
        self._failures = 0
        self._open_transient = False
        self._open_until = None
        if source == "snapshot" and self._held_through_pause:
            # Row 19, fix round 2 (verifier note 1). Held requests went through a pause of this run and
            # climbed the held path's failure count and rung; the option endpoint has now answered the
            # scan, so the host is back and that climb is forgotten. Left in place, ONE timeout of the
            # first request after the outage re-opened the pause at the rung the outage reached
            # (900 s) with the shared reader healthy, and a wanted held read was shut 13 to 15 of the
            # next 20 cycles where the code before row 19 shut it 0 or 1. Only the HELD path's own
            # state moves: R4's counting, the deadline, the cut-off, the ladder and the marks are not
            # touched, and a ladder the watch climbed on its own (no held request through a pause)
            # is left alone.
            self._watch_failures.pop("snapshot", None)
            self._watch_openings = 0
            # And the held path's pause that is ALREADY open ends with its climb (re-verification of
            # fix round 2): a stock-only recovery cycle (the stock print answered, the scan sent one or
            # two slow option requests, no pause opened) let the held read go, not through a pause; its
            # timeout opened the held pause at the climbed rung (900 s), and the option answers of the
            # next cycles reset the count but not that pause: a wanted held read was shut 15 of 20
            # cycles where the code before row 19 shut it 0 or 1.
            self._watch_open_until = None
            self._held_through_pause = False
        if forget:
            # Only the endpoint that answered forgets its escalation; another
            # endpoint that is still timing out keeps climbing toward the cap.
            self._non_timeout_sources.discard(source)
            self._connection_sources.discard(source)
            self._openings.pop(source, None)
        if self._cutoff is not None and (
                sent is None or sent >= self._cutoff):
            self._cutoff = None

    # -------------------------------------------------------- the bars breaker
    # A second, independent breaker for `stock_bars` alone (round 4, N5). Same
    # shape as the pair above -- same threshold, same 429 fast-path, same
    # cooldown -- but its own state, so tripping it can never silence
    # `snapshot`/`list_contracts`/`stock_snapshot`, and the reverse.
    def _bar_breaker_open(self) -> bool:
        return (self._bar_open_until is not None
                and self._clock() < self._bar_open_until)

    def _record_bar_failure(self, exc: BaseException, *,
                            sent: float | None = None) -> None:
        now = self._clock()
        if run_went_quiet(now, self._bar_last_failure_at):
            # The bars twin of the quiet-run rule in ``_record_failure``,
            # including why ``self._bar_cutoff`` is deliberately NOT cleared:
            # it is the old flat rule's deadline, and a non-transient failure
            # after the silence must re-arm it from its first failure.
            self._bar_openings = 0
            self._bar_run_timeouts_only = True
            self._bar_run_connection_errors = False
        self._bar_last_failure_at = now
        self._bar_failures += 1
        kind = classify_failure(exc)
        if kind not in _TRANSIENT_KINDS:
            self._bar_run_timeouts_only = False
        if kind == FAILURE_CONNECTION:
            self._bar_run_connection_errors = True
        log.warning("webull quotes: bars fetch failed (%s: %s)",
                    type(exc).__name__, self._redacted(exc))
        rate_limited = kind == FAILURE_RATE_LIMIT
        straddle = straddled(now, now if sent is None else sent, self._bar_cutoff)
        self._bar_cutoff = cutoff_after_failure(
            now, now if sent is None else sent, self._bar_cutoff)
        if straddle:
            self._bar_open_until = now + STRADDLE_HOLD_S
        if rate_limited or self._bar_failures >= BREAKER_THRESHOLD:
            self._bar_open_until, self._bar_cutoff = breaker_deadline(
                now, now if sent is None else sent, rate_limited,
                self._bar_run_timeouts_only, self._bar_openings,
                self._bar_cutoff)
            cooldown = self._bar_open_until - now
            self._bar_openings += 1
            cause = _opening_cause(rate_limited, self._bar_run_timeouts_only,
                                   self._bar_failures,
                                   self._bar_run_connection_errors)
            note = _opening_note(rate_limited, self._bar_run_timeouts_only,
                                 self._bar_run_connection_errors)
            self._bar_open_reason = cause + note
            log.warning(
                "webull quotes: bars %s against %s; not asking again for "
                "%.0fs%s. The option-chain snapshot and listing calls on this "
                "reader are unaffected -- they have their own breaker.",
                cause, self._endpoint, cooldown, note)

    def _record_bar_success(self, *, sent: float | None = None) -> None:
        if self._bar_open_until is not None:
            log.info("webull quotes: bars %s answered again; bars breaker "
                     "closed", self._endpoint)
        self._bar_failures = 0
        self._bar_open_until = None
        self._bar_open_reason = None
        self._bar_run_timeouts_only = True
        self._bar_run_connection_errors = False
        self._bar_openings = 0
        if self._bar_cutoff is not None and (
                sent is None or sent >= self._bar_cutoff):
            self._bar_cutoff = None

    def bar_breaker_reason(self) -> str | None:
        """Why the bars breaker is open and until when, or ``None`` if closed.

        A public, read-only view of the existing private state (design 2.4),
        for the dashboard's "unavailable since ..." line. For example
        ``"rate limited (HTTP 429); not asking again until 14:32:05 ET"``.
        The reopen time is the monotonic deadline's remaining seconds added
        to the wall clock, shown in Eastern time; reading it changes nothing.
        """
        if not self._bar_breaker_open() or self._bar_open_until is None:
            return None
        remaining = max(0.0, self._bar_open_until - self._clock())
        reopen = (self._wall_clock().astimezone(dt.UTC)
                  + dt.timedelta(seconds=remaining)).astimezone(ET)
        cause = self._bar_open_reason or "breaker open"
        return (f"{cause}; not asking again until "
                f"{reopen.strftime('%H:%M:%S')} ET")

    # ------------------------------------------------------------------- reads
    def snapshot(self, symbols: list[str]) -> dict[str, Snapshot]:
        """Quotes for these OCC symbols, keyed by symbol.

        Never raises: a source that can fail the cycle is a new way to stop
        trading. An unreachable vendor returns ``{}`` and says so in the log,
        which is what a degraded mode looks like.

        Symbols the vendor did not answer for are simply absent from the result
        rather than present and empty, so a caller cannot mistake silence for a
        market with no bid.

        After ``BREAKER_THRESHOLD`` consecutive failed requests the host is not
        asked at all for ``BREAKER_COOLDOWN_S`` (a run made only of timeouts and
        connection errors: ``TIMEOUT_COOLDOWN_BASE_S`` doubling up to it; a 429
        always the full time), and this returns ``{}`` at once. The log says so when it opens and names each failure's cause.
        """
        if not symbols:
            return {}
        wanted = list(symbols)
        out: dict[str, Snapshot] = {}
        # True until a batch fails (or is skipped by an open breaker): only a
        # snapshot whose EVERY batch answered clears the endpoint's escalation.
        every_batch_answered = True
        # Chunked here rather than in the caller. The cap is the venue's and it
        # is enforced with a 417, so a caller that forgets does not get a short
        # answer -- it gets a source that stopped working, mid-session, with a
        # message about a parameter.
        for i in range(0, len(wanted), MAX_SYMBOLS_PER_REQUEST):
            batch = wanted[i:i + MAX_SYMBOLS_PER_REQUEST]
            # Honour the breaker by not asking, never by waiting. Checked per
            # request, so a breaker that opens mid-call spares the rest of it.
            if self._breaker_open():
                break
            sent_at = self._clock()
            try:
                resp = self._client().get_option_snapshot(batch, _CATEGORY)
            except Exception as exc:
                self._record_failure(exc, len(batch), "snapshot", sent=sent_at)
                every_batch_answered = False
                continue
            # The venue answered. What it answered is judged below, row by
            # row; a request that completes is a host that is reachable. A
            # PARTIAL answer (the first batch came back, a later one timed out)
            # closes the breaker but does not clear the endpoint's escalation:
            # only the last batch of a snapshot whose every batch answered does.
            self._record_success(
                "snapshot", forget=every_batch_answered
                and i + MAX_SYMBOLS_PER_REQUEST >= len(wanted), sent=sent_at)
            out.update(self._snapshot_rows(resp))
        return out

    @staticmethod
    def _snapshot_rows(resp: Any) -> dict[str, Snapshot]:
        """The rows of one answered snapshot request, keyed by symbol. Empty, with a warning,
        when the body is not readable JSON or not a list. Reads only its argument."""
        out: dict[str, Snapshot] = {}
        try:
            body = resp.json() if hasattr(resp, "json") else resp
        except Exception:
            log.warning("webull quotes: snapshot body was not readable JSON")
            return out
        if not isinstance(body, list):
            log.warning("webull quotes: snapshot returned %s, not a list",
                        type(body).__name__)
            return out
        for row in body:
            if not isinstance(row, dict):
                continue
            snap = quote_from_snapshot(row)
            if snap is not None:
                out[snap.quote.occ_symbol] = snap
        return out

    def snapshot_attempt(self, symbols: list[str]) -> SnapshotAttempt:
        """ONE option-snapshot request, with no breaker bookkeeping. Safe from several threads.

        This is the worker half of R4's parallel batches. It sends one request of at most
        :data:`MAX_SYMBOLS_PER_REQUEST` symbols and reads the answer. It never changes a
        failure count, an opening or a deadline: counting is :meth:`settle_snapshot_attempt`,
        done by ONE thread in the order the requests were sent. What it touches, all safe from
        several threads: :meth:`_breaker_open` (one read of one attribute and the clock),
        :meth:`_client` (built once, under :attr:`_build_lock`), the SDK's per-request path
        (each call builds its own request, headers and ``requests`` session; read from the
        installed SDK 3.0.0, never run from several threads against the venue before R4) and
        :func:`classify_failure` (pure).

        Never raises for a venue state: a failed request comes back as an attempt with
        ``error`` set. A caller bug, more symbols than one request may carry, raises
        ``ValueError`` (the venue answers 417 past the cap).
        """
        wanted = list(symbols)
        if len(wanted) > MAX_SYMBOLS_PER_REQUEST:
            raise ValueError(
                f"webull quotes: one snapshot attempt is one request of at most "
                f"{MAX_SYMBOLS_PER_REQUEST} symbols, not {len(wanted)}")
        if not wanted or self._breaker_open():
            # Honour the breaker by not asking, never by waiting. Never sent, so never counted.
            return SnapshotAttempt(len(wanted), None, {})
        sent_at = self._clock()
        try:
            resp = self._client().get_option_snapshot(wanted, _CATEGORY)
        except Exception as exc:
            return SnapshotAttempt(len(wanted), sent_at, {}, exc, classify_failure(exc))
        return SnapshotAttempt(len(wanted), sent_at, self._snapshot_rows(resp))

    def settle_snapshot_attempt(self, attempt: SnapshotAttempt) -> None:
        """Count one attempt toward the breaker. Call it from ONE thread, in SEND order.

        **The rule for the breaker under parallel batches.** Counting in the order the answers
        happen to ARRIVE let parallelism open the breaker where one request at a time would
        not: a slow timeout finishes after the fast answers that were sent behind it, so
        ``timeout, ok, timeout, timeout`` (a failure count of 1, 0, 1, 2 in send order, never
        open) arrived as ``ok, timeout, timeout, timeout`` (0, 1, 2, 3, open for 30 s).
        Counted in send order the breaker is told exactly the sequence it was told before R4,
        for the same sequence of answers, so it opens on the same third failure in a row and
        no sooner. The caller stops counting once the breaker opens (a request that was
        already in flight behind the opening request answers later; the old loop would never
        have sent it, and a stray answer must not close a 429's 900 seconds).

        An attempt that was never sent is not counted. The counting is the same as one
        :meth:`snapshot` call of one request: a failure is recorded with the instant it was
        SENT, an answer closes the breaker and clears the endpoint's escalation.
        """
        if attempt.sent_at is None:
            return
        if attempt.error is not None:
            self._record_failure(attempt.error, attempt.n, "snapshot", sent=attempt.sent_at)
        else:
            self._record_success("snapshot", forget=True, sent=attempt.sent_at)

    def list_contracts(self, underlying: str, pagination_key: str | None = None
                        ) -> tuple[list[dict], str | None] | None:
        """One page of ``underlying``'s option listing, or ``None`` unreadable.

        Never raises, for the same reason :meth:`snapshot` does not, and
        returns at once with no request when the breaker is open -- "honour a
        crawl delay, or a rate limit, by not asking, never by waiting."

        The listing is what F7 measured: page 1 alone held 1,000 rows and
        only 5 far expiries, so a caller (`webull_chain.py`, G2) has to keep
        turning pages -- passing this call's returned key back in as the next
        one's ``pagination_key`` -- until this returns ``None`` as the key,
        which means the venue said there is no next page. **This method reads
        one page; it does not loop.** Looping, the cold-start budget and the
        4-hour reuse window are the builder's job (design §1), which needs to
        interleave paging with everything else in its own cycle budget.

        The key comes back from ``body["pagination_key"]``, the same field
        name and the same read the trading adapter already relies on for
        `list_order_open`/`list_order_history`
        (`broker/webull.py`, `docs/audit/triage/webull-2.json:54`) -- "not
        returned on the last page" is the SDK's own documented contract for
        that parameter, so its absence is read as "last page", never as
        "unreadable, so stop"; the two must not be confused, because the
        second would make a slow page look like the end of the listing.
        `test_the_listing_page_key_was_dropped_so_near_expiries_were_never_
        listed` reinstates that confusion -- returning `None` regardless of
        what the body carried -- and confirms page 2's near expiries then
        become permanently unreachable.
        """
        if self._breaker_open():
            return None
        sent_at = self._clock()
        try:
            resp = self._instrument_client().list_option_contracts(
                category=_CATEGORY, underlying_symbols=underlying,
                status="LISTING", pagination_key=pagination_key)
        except Exception as exc:
            self._record_failure(exc, 1, "list_contracts", sent=sent_at)
            return None
        self._record_success("list_contracts", sent=sent_at)
        try:
            body = resp.json() if hasattr(resp, "json") else resp
        except Exception:
            log.warning("webull quotes: listing body for %r was not readable "
                        "JSON", underlying)
            return None
        rows = _rows_from_body(body, _LISTING_ROW_KEYS)
        next_key = body.get("pagination_key") if isinstance(body, dict) else None
        # `str(...)` rather than passing the raw value through: an empty
        # string is falsy and becomes `None` here rather than a page key that
        # would ask the venue for "page after ''" forever.
        return rows, (str(next_key) if next_key else None)

    def stock_snapshot(self, symbol: str) -> StockPrint | None:
        """The equity print for ``symbol``, or ``None`` if it cannot be read.

        Never raises, and returns at once with no request when the breaker is
        open, for the same reasons as :meth:`snapshot` and
        :meth:`list_contracts`.

        This is the reference spot the chain builder corrects marks toward
        (design §3) -- **not** a duplicate of Pyth, which stays the
        independent veto. `quote_time` is read exactly as
        :func:`quote_from_snapshot` reads an option row's: aware UTC or
        `None`, never naive and never a zero epoch standing in for "absent".
        `test_the_stock_print_was_stamped_naive_or_read_as_zero` guards both
        halves of that.

        A row with no readable price is refused rather than built with a
        `None` or `0.0` price: `StockPrint.price` is `float`, not
        `float | None`, so a caller that receives one back may treat it as a
        number without checking -- the check belongs here, once, not at every
        call site.
        """
        if self._breaker_open():
            return None
        sent_at = self._clock()
        try:
            resp = self._market_client().get_snapshot([symbol], _STOCK_CATEGORY)
        except Exception as exc:
            self._record_failure(exc, 1, "stock_snapshot", sent=sent_at)
            return None
        self._record_success("stock_snapshot", sent=sent_at)
        stock_print = self._stock_print_from(resp, symbol)
        if stock_print is not None:
            # OPEN-BASIS-RECORD: keep the print and the instant it was read for
            # `vendor_open`. ONLY the scan's own read records it (the watch's
            # `watch_stock_snapshot` reads through the same `_stock_print_from`
            # and does not), and `_stock_print_from` stays a pure reader.
            try:
                self._stock_prints[str(symbol).strip().upper()] = (
                    stock_print, self._wall_clock().astimezone(dt.UTC))
            except Exception:
                # A record kept for a reader. It must never cost the cycle the
                # print it was asked for.
                log.warning("webull quotes: the stock print for %r was not kept "
                            "for the open record", symbol, exc_info=True)
        return stock_print

    @staticmethod
    def _stock_print_from(resp: Any, symbol: str) -> StockPrint | None:
        """One stock-snapshot answer as a :class:`StockPrint`, or ``None``.

        The reading half of :meth:`stock_snapshot`, extracted unchanged so that the held-position
        watch (:meth:`watch_stock_snapshot`) reads the print by the one rule and cannot drift from
        the scan's. Never raises on a body it cannot read.
        """
        try:
            body = resp.json() if hasattr(resp, "json") else resp
        except Exception:
            log.warning("webull quotes: stock snapshot body for %r was not "
                        "readable JSON", symbol)
            return None
        rows = _rows_from_body(body, _SNAPSHOT_ROW_KEYS)
        if not rows:
            return None
        row = rows[0]
        # Same fallback `quote_from_snapshot` uses for an option row's `last`:
        # a live trade price if the venue sent one, the close otherwise.
        # Never a silent 0.0 -- `_f` already returns `None` for "not sent".
        price = _f(row, "price") or _f(row, "close")
        if price is None:
            log.warning("webull quotes: stock snapshot for %r carried no "
                        "readable price", symbol)
            return None
        # `open` and `last_trade_time` used to be dropped here, so the only
        # second opinion on the 09:30 bar's open was read and thrown away every
        # cycle. Kept RAW: whether the open is today's is `vendor_open_reading`'s
        # call, made at the decision's own clock, never this method's.
        stock_print = StockPrint(
            price=price, bid=_f(row, "bid"), ask=_f(row, "ask"),
            quote_time=_when(row, "quote_time"),
            open=_f(row, "open"),
            regular_trade_at=_when(row, "last_trade_time"))
        return stock_print

    def vendor_open(self, symbol: str, *, at: dt.datetime) -> VendorOpen:
        """The vendor's open for ``symbol`` on the market date of ``at``, or why
        it cannot be read. Never raises, never asks the venue.

        Reads the print the chain build's :meth:`stock_snapshot` kept (one per
        symbol, with the instant it was read). Nothing is persisted: the value
        lives at the vendor, so a restart re-reads it with the first chain build
        and the history of what it said lives in the ``open_basis:`` log line.
        See :func:`vendor_open_reading` for what makes it today's.
        """
        try:
            key = str(symbol or "").strip().upper()
            held = self._stock_prints.get(key) if key else None
            if held is None:
                return vendor_open_reading(None, at=at)
            stock_print, seen = held
            return vendor_open_reading(stock_print, at=at, observed_at=seen)
        except Exception as exc:
            log.warning("webull quotes: the vendor open for %r could not be "
                        "read", symbol, exc_info=True)
            return _unreadable(f"the open could not be read ({type(exc).__name__})")

    # ----------------------------------------------------- the held-position watch
    # HELD-WATCH-A (docs/held-watch.md). Two reads that exist for the idle gap between
    # cycles: one batched option request for the held contracts and one stock print, each
    # with its own TRANSIENT breaker, so that a watch that is timing out can never put the
    # chain scan's reader into a cooldown. A 429, a 5xx, a 401 and anything unclassified are
    # NOT the watch's to judge: they go through :meth:`_record_failure`, the scan's own
    # machinery, exactly as if the scan had sent the request -- "a 429 means STOP", and the
    # shared breaker's 900 s is unchanged. And the watch never sends while the shared
    # breaker is open or counting failures: it reads between healthy cycles, it does not
    # probe a struggling host.
    def _watch_breaker_open(self) -> bool:
        return (self._watch_open_until is not None
                and self._clock() < self._watch_open_until)

    def watch_hold_reason(self) -> str | None:
        """Why the watch must not ask the venue right now, or ``None`` when it may.

        Three reasons, in order: the shared breaker is open (a 429 or a run of failures: the
        scan's own cooldown, which the watch does not shorten); the shared reader is counting
        failures or half open (the scan's next request is the probe, and the watch is not
        one); the watch's own transient breaker is open. Never raises -- an unreadable state
        is a reason to wait.
        """
        try:
            if self._breaker_open():
                return self.breaker_reason() or "the reader's breaker is open"
            if self._failures > 0:
                return (f"{self._endpoint}: {self._failures} consecutive failure(s) on the "
                        f"shared reader; the cycle's own request is the probe")
            if self._watch_breaker_open():
                remaining = max(0.0, (self._watch_open_until or 0.0) - self._clock())
                return f"{self._endpoint}: watch breaker open ({remaining:.0f}s)"
        except Exception:                       # a hold reason that raises would raise in a tick
            return "the reader's breaker state could not be read"
        return None

    def watch_loop_hold_reason(self) -> str | None:
        """Why the idle-gap watch's OPTION request must not go right now, or ``None`` (HELD-READ-EVERY-5S).

        With ``held_read_keep_trying`` OFF it is :meth:`watch_hold_reason`, exactly (any open shared breaker, any
        counting failure and the watch pause hold it). With it ON it is the held read's own gate
        (:meth:`held_hold_reason`: a rate-limit wait or a refused-access hold, nothing else). The watch's stock
        print and the entry read keep :meth:`watch_hold_reason` and :meth:`entry_hold_reason`. Never raises."""
        if self._held_keep_trying:
            return self.held_hold_reason()
        return self.watch_hold_reason()

    def held_hold_reason(self) -> str | None:
        """Why the engine's in-cycle held read must not ask the venue right now, or ``None``.

        HELD-WATCH-ACT (17 Nov 2026). The sibling of :meth:`watch_hold_reason` with ONE reason
        fewer, and the missing one is the point. The watch holds whenever the shared reader is
        counting failures ("the cycle's own request is the probe"); the held read IS a cycle
        request, sent right before the exit stage, and the cycles that need it are exactly the
        ones whose scan has just timed out (75 scan timeouts in the 68 minutes the research
        measured, 25 of 68 idle gaps with no watch tick at all). So it holds for the two reasons
        that mean the host is saying no: the shared breaker is open, or the watch's own transient
        breaker is open. Never raises -- an unreadable state is a reason to wait.

        **Row 19 (21 Nov 2026): a pause that timeouts alone opened does not hold it.** A shared
        breaker opened by "N consecutive timeouts" (:attr:`_open_transient`; no connection error, no
        5xx, no 401, nothing unclassified, no 429) is a slow host, not a host that said no, and the
        exit stage runs inside it (43 of 49 reads on 19 and 20 Nov). The read goes, while
        :data:`HELD_READ_THROUGH_TIMEOUT_PAUSE` is True; the watch breaker still applies, and the
        request's outcome is counted on the watch breaker only (:meth:`_record_watch_failure`), so the
        shared count, deadline and cut-off are not touched. The deadline and the flag are read
        together under :attr:`_breaker_lock`: a failure being recorded on another thread (the
        background chain read of F-N4 will do that) cannot leave a 429's 900 s marked as a timeout
        pause. A 429, a 5xx, a connection error and an unknown cause keep the read shut.

        **HELD-READ-EVERY-5S (22 Nov 2026, ``held_read_keep_trying`` ON).** The gate is only: the held read's own
        wait after a rate limit, its 60 s hold after a refusal of access, and "state unreadable"
        (:meth:`_keep_trying_hold_reason`). The shared pause and the held path's own ladder do not hold it.
        """
        if self._held_keep_trying:
            return self._keep_trying_hold_reason()
        try:
            with self._breaker_lock:
                if self._breaker_open() and not (
                        HELD_READ_THROUGH_TIMEOUT_PAUSE and self._open_transient):
                    return self.breaker_reason() or "the reader's breaker is open"
            if self._watch_breaker_open():
                remaining = max(0.0, (self._watch_open_until or 0.0) - self._clock())
                return f"{self._endpoint}: watch breaker open ({remaining:.0f}s)"
        except Exception:
            return "the reader's breaker state could not be read"
        return None

    def _record_watch_success(self, source: str = "snapshot") -> None:
        """The host answered a watch request to ``source``. Closes the WATCH breaker only: an
        answer to a request the scan did not send is not evidence the shared reader's run is
        over. Only THAT endpoint forgets its failure count; the other keeps its own, so a
        half-open watch breaker re-opens at once on a second failed probe."""
        if self._watch_open_until is not None:
            log.info("webull quotes: %s answered the watch again; watch breaker closed",
                     self._endpoint)
        self._watch_failures.pop(source, None)
        self._watch_open_until = None
        self._watch_openings = 0
        if source == "snapshot":
            self._held_through_pause = False

    def _record_watch_failure(self, exc: BaseException, n: int, source: str, *,
                              sent: float | None = None,
                              through_pause: bool = False) -> None:
        """A watch request failed.

        A timeout or a connection error is transient and is the watch's alone: it counts toward
        the watch breaker (the same threshold and ladder as the shared one, but never the
        shared breaker's failure count). Anything else is the venue answering and refusing, so
        the shared machinery decides -- and the watch itself then stays quiet for
        :data:`WATCH_BACKOFF_S`, so it cannot be the request that re-probes a refusing host.

        ``through_pause`` is True for a held request that was sent while the shared breaker was
        open (row 19: only a pause that timeouts alone opened lets one go). Two things differ then.
        (1) A hold the failure sets on the watch ladder ends no later than the shared pause the
        request was sent through (S2: a long outage drove the held path to 900 s, and it outlasted
        the shared pause after the host was back). (2) A server error (5xx) is counted
        on the held path only: it holds the held read for :data:`WATCH_BACKOFF_S` and does not
        touch the shared count, the run's marks or the shared deadline (S4: one held 503 had added
        about 870 s to a 30 s pause and made every later failure of the run a full cooldown). A 429,
        a 401 and an unclassified error still go to the shared machinery, as for any request: a
        429 means STOP, and an answer nobody can classify is the conservative case.
        """
        now = self._clock()
        kind = classify_failure(exc)
        if through_pause and kind == FAILURE_SERVER:
            log.warning("webull quotes: watch request for %d symbol(s) failed (%s: %s)",
                        n, type(exc).__name__, self._redacted(exc))
            self._watch_open_until = max(self._watch_open_until or 0.0, now + WATCH_BACKOFF_S)
            return
        if kind in _TRANSIENT_KINDS:
            failures = self._watch_failures.get(source, 0) + 1
            self._watch_failures[source] = failures
            if failures == 1 or failures >= BREAKER_THRESHOLD:
                log.warning("webull quotes: watch request for %d symbol(s) failed (%s: %s)",
                            n, type(exc).__name__, self._redacted(exc))
            if failures >= BREAKER_THRESHOLD:
                cooldown = breaker_cooldown_s(True, self._watch_openings)
                until = now + cooldown
                if through_pause:
                    # Never past the end of the shared pause the request was sent through (S2).
                    # The ladder itself is not changed.
                    shared_until = self._open_until
                    until = min(until, max(now, shared_until if shared_until is not None else now))
                    cooldown = until - now
                self._watch_open_until = until
                self._watch_openings += 1
                log.warning("webull quotes: %d consecutive watch timeouts or connection errors "
                            "against %s (%s); the watch is not asking again for %.0fs. The chain "
                            "scan's breaker is unaffected.", failures,
                            self._endpoint, source, cooldown)
            return
        self._record_failure(exc, n, source, sent=sent)
        self._watch_open_until = max(self._watch_open_until or 0.0, now + WATCH_BACKOFF_S)

    def watch_snapshot(self, symbols: list[str]) -> dict[str, Snapshot]:
        """Quotes for these held OCC symbols, keyed by symbol, for the watch. Never raises.

        The same request :meth:`snapshot` sends (one batch of at most
        :data:`MAX_SYMBOLS_PER_REQUEST`, the same SDK call and the same row reader) behind the
        watch's own gate, :meth:`watch_hold_reason`. A symbol the venue did not answer, or
        answered one-sidedly, is simply absent (:func:`quote_from_snapshot` returns ``None``
        for a row with no bid or no ask): unknown is not a price. ONE failed request ends the
        call, so a struggling host is asked once per tick and never in a burst.
        """
        return self._held_batches(symbols, self.watch_loop_hold_reason)

    def held_snapshot(self, symbols: list[str]) -> dict[str, Snapshot]:
        """Quotes for these held OCC symbols, for the engine's in-cycle read. Never raises.

        HELD-WATCH-ACT (17 Nov 2026). :meth:`watch_snapshot`'s request, byte for byte (the same
        SDK call, the same row reader, the same watch-breaker bookkeeping: a timeout is this
        path's alone, anything else goes through :meth:`_record_failure`, so a 429 still opens
        the shared breaker for its full cooldown), behind :meth:`held_hold_reason` instead of
        :meth:`watch_hold_reason`. That is the whole reason this method exists: the watch's gate
        refuses while the shared reader is counting failures, which is the state of every cycle
        whose scan has just timed out -- the cycles that need a price for a held lot. A symbol
        the venue did not answer, or answered one-sidedly, is absent: unknown is not a price.
        """
        return self._held_batches(symbols, self.held_hold_reason)

    def _held_batches(self, symbols: list[str],
                      hold_reason: Callable[[], str | None], *,
                      outcome: HeldSnapshotOutcome | None = None) -> dict[str, Snapshot]:
        """The one request loop behind :meth:`watch_snapshot` and :meth:`held_snapshot`: one batch
        of at most :data:`MAX_SYMBOLS_PER_REQUEST` at a time, each checked against ``hold_reason``
        first, ONE failed request ending the call. Two gates, one loop, so the two paths cannot
        drift in what they send or how a failure is booked.

        With ``held_read_keep_trying`` ON the loop is :meth:`_held_batches_keep_trying` (one gate, the
        held one, and a failure that is booked by kind); OFF it is the row-19 loop below, unchanged."""
        if not symbols:
            return {}
        if self._held_keep_trying:
            return self._held_batches_keep_trying(symbols, outcome)
        wanted = list(symbols)
        out: dict[str, Snapshot] = {}
        for i in range(0, len(wanted), MAX_SYMBOLS_PER_REQUEST):
            if hold_reason() is not None:
                break
            batch = wanted[i:i + MAX_SYMBOLS_PER_REQUEST]
            through_pause = self._note_sent_through_a_pause(len(batch))
            if through_pause:
                with self._breaker_lock:
                    self._held_through_pause = True
            sent_at = self._clock()
            try:
                resp = self._held_request(batch)
            except Exception as exc:
                # The scan's own source key, deliberately: a refusal recorded here must be
                # forgotten by the scan's next answer, not stranded under a watch-only name.
                self._record_watch_failure(exc, len(batch), "snapshot", sent=sent_at,
                                           through_pause=through_pause)
                break
            self._record_watch_success("snapshot")
            self._held_rows_into(resp, out)
        return out

    def _held_request(self, batch: list[str]) -> Any:
        """The ONE option-snapshot request site of the held path (the watch's read and the engine's
        read, with ``held_read_keep_trying`` ON or OFF): raises what the SDK raises."""
        return self._client().get_option_snapshot(batch, _CATEGORY)

    @staticmethod
    def _held_rows_into(resp: Any, out: dict[str, Snapshot]) -> None:
        """Read one answered held request's rows into ``out``. A body that is not readable JSON or not
        a list is logged and adds nothing (the request answered: it is not a failure)."""
        try:
            body = resp.json() if hasattr(resp, "json") else resp
        except Exception:
            log.warning("webull quotes: watch snapshot body was not readable JSON")
            return
        if not isinstance(body, list):
            log.warning("webull quotes: watch snapshot returned %s, not a list",
                        type(body).__name__)
            return
        for row in body:
            if not isinstance(row, dict):
                continue
            snap = quote_from_snapshot(row)
            if snap is not None:
                out[snap.quote.occ_symbol] = snap

    def held_snapshot_checked(self, symbols: list[str]) -> HeldSnapshotOutcome:
        """:meth:`held_snapshot`, and whether a request FAILED (HELD-READ-EVERY-5S). The engine's in-cycle
        read (``HeldReader``) uses it to ask once more after a timeout, a connection error or a server error,
        and never after a venue that ANSWERED with no row. Never raises. With the flag OFF it is the plain
        answers and nothing is known about failure (``sent`` 0, ``failed`` False)."""
        out = HeldSnapshotOutcome()
        out.answers = self._held_batches(symbols, self.held_hold_reason, outcome=out)
        return out

    def _held_batches_keep_trying(self, symbols: list[str],
                                  outcome: HeldSnapshotOutcome | None) -> dict[str, Snapshot]:
        """The held loop with ``held_read_keep_trying`` ON: the gate is :meth:`held_hold_reason` (the held
        read's own wait after a rate limit and its hold after a refusal of access, nothing else), one request
        in flight at a time, and a failure is booked by kind (:meth:`_record_held_failure`): a timeout, a
        connection error or a server error is the held path's alone and holds nothing; the next read is the
        next step. The SDK call is :meth:`_held_request`, the same single site the old loop uses."""
        wanted = list(symbols)
        out: dict[str, Snapshot] = {}
        for i in range(0, len(wanted), MAX_SYMBOLS_PER_REQUEST):
            if self.held_hold_reason() is not None:
                break
            batch = wanted[i:i + MAX_SYMBOLS_PER_REQUEST]
            if not self._held_inflight.acquire(blocking=False):
                break                               # one held request in flight: never a second, never waited for
            try:
                sent_at = self._clock()
                if outcome is not None:
                    outcome.sent += 1
                try:
                    resp = self._held_request(batch)
                except Exception as exc:
                    kind = self._record_held_failure(exc, len(batch), sent_at)
                    if outcome is not None:
                        outcome.failed, outcome.kind = True, kind
                    break
                self._record_held_success()
            finally:
                self._held_inflight.release()
            self._held_rows_into(resp, out)
        return out

    def _note_sent_through_a_pause(self, n: int) -> bool:
        """True when a held request is about to go while the shared breaker is open: only possible
        through the row-19 exemption (the watch's gate holds on any open breaker). Writes one INFO
        line then. The words are chosen so no parser of the log reads them: no "consecutive", no
        "not asking again", no "breaker", no 429 phrase
        (``tests/test_held_read_through_timeout_pause.py`` holds the list). The sentence says only
        what is true for every kind of answer: a timeout, a connection error or a server error is
        counted on the held path alone; a rate limit, an authorisation refusal or an unclassified
        error is counted by the shared reader as for any request. Never raises; False on a fault."""
        try:
            until = self._open_until
            if until is None or not self._clock() < until:
                return False
            log.info("webull quotes: held request for %d symbol(s) sent through a timeout-only pause "
                     "(%.0fs of it left); a timeout, a connection error or a server error is counted "
                     "on the held path only",
                     n, max(0.0, until - self._clock()))
            return True
        except Exception:
            return False

    def watch_stock_snapshot(self, symbol: str) -> StockPrint | None:
        """The equity print for the watch, or ``None``. Never raises.

        The stock endpoint is a separate endpoint with its own 60-per-60-s limit, and this is
        :meth:`stock_snapshot` behind the watch's gate and the watch's breaker.
        """
        if self.watch_hold_reason() is not None:
            return None
        sent_at = self._clock()
        try:
            resp = self._market_client().get_snapshot([symbol], _STOCK_CATEGORY)
        except Exception as exc:
            self._record_watch_failure(exc, 1, "stock_snapshot", sent=sent_at)
            return None
        self._record_watch_success("stock_snapshot")
        return self._stock_print_from(resp, symbol)

    # --- HELD-READ-EVERY-5S (22 Nov 2026; ``held_read_keep_trying``) -----------------------------------------------
    # The held read that keeps trying. Class defaults, so a reader nobody switched on (every test, every prod
    # profile, a rollback) runs the row-19 code: ``_held_keep_trying`` is False and every changed function takes
    # its old branch. Only :meth:`set_held_keep_trying` (``tbot.ops.held_keep_trying``, paper only) turns it on.
    # All state is in memory and changes under ``_breaker_lock``; a restart forgets it (the vendor's window is
    # not forgotten: the shared rate ledger carries it).
    _held_keep_trying: bool = False
    _held_rate_limit_until: float | None = None
    _held_429_streak: int = 0
    _held_refused_until: float | None = None
    _held_refused_words: str = ""
    _held_ep_start: float | None = None
    _held_ep_attempts: int = 0
    _held_ep_last: str = ""
    _held_ep_summary_at: float | None = None
    _held_ep_error_at: float | None = None
    _held_ep_last_at: float | None = None
    # F11 (24 Nov 2026): the wall-clock instant (aware UTC) of the last ANSWER to a held request in this process, or None.
    # The held path only: a scan answer says nothing about a held request. Memory only; a restart forgets it, and so does
    # switching the mode off. It exists for one reason: the words of a refusal of access say when the held path last got an
    # answer, so the reader sees at once that the key was working (:func:`tbot.data.held_read.held_refusal_words`).
    _held_last_answer_at: dt.datetime | None = None

    @property
    def held_keep_trying(self) -> bool:
        """Whether the held read keeps trying (a real ``True`` only)."""
        return self._held_keep_trying is True

    def set_held_keep_trying(self, on: object) -> None:
        """Switch the held read's keep-trying mode. Only a real ``True`` turns it on (a ``1`` or a string does
        not); turning it off forgets the held state. Called once at boot by ``tbot.ops.held_keep_trying``, which
        is where the paper-only locks are; this method has none of its own."""
        with self._breaker_lock:
            self._held_keep_trying = on is True
            if on is not True:
                self._held_rate_limit_until = None
                self._held_429_streak = 0
                self._held_refused_until = None
                self._held_ep_start = None
                self._held_ep_attempts = 0
                self._held_ep_last_at = None
                self._held_last_answer_at = None

    @staticmethod
    def _fmt_span(seconds: float) -> str:
        """``18s`` or ``3m10s``: a span for a log line or a reading."""
        whole = max(0, int(seconds))
        return f"{whole}s" if whole < 60 else f"{whole // 60}m{whole % 60:02d}s"

    def _resume_clock(self, remaining_s: float) -> str:
        """The wall-clock time a wait of ``remaining_s`` seconds ends, in Eastern time: ``10:02:10 ET``."""
        at = self._wall_clock().astimezone(dt.UTC) + dt.timedelta(seconds=max(0.0, remaining_s))
        return f"{at.astimezone(ET).strftime('%H:%M:%S')} ET"

    def _note_held_rate_limit(self, now: float) -> None:
        """A 429 was recorded at ``now`` (any request: :meth:`_record_failure` calls this, under the lock): the
        held read waits :data:`HELD_RATE_LIMIT_LADDER_S`, counted from NOW (the instant it was recorded, never the
        send). A 429 recorded inside a wait that is already running is the same event (a request that was in flight
        when the venue said stop): it does not climb the ladder, and keeps the wait at least one rung of the current
        rung from now. A streak whose last wait ended more than :data:`HELD_RATE_LIMIT_FORGET_S` ago is forgotten."""
        ladder = HELD_RATE_LIMIT_LADDER_S
        until = self._held_rate_limit_until
        if until is not None and now < until:
            rung = ladder[min(max(self._held_429_streak - 1, 0), len(ladder) - 1)]
            self._held_rate_limit_until = max(until, now + rung)
            return
        if until is not None and now - until > HELD_RATE_LIMIT_FORGET_S:
            self._held_429_streak = 0
        streak = self._held_429_streak
        rung = ladder[min(streak, len(ladder) - 1)]
        self._held_429_streak = streak + 1
        self._held_rate_limit_until = now + rung
        level = logging.ERROR if self._held_429_streak > len(ladder) - 1 else logging.WARNING
        log.log(level, "webull quotes: held keep-trying: Webull rate limit (HTTP 429) answered a request "
                       "(%d in a row with no answer between); the held read waits %.0fs, counted from the "
                       "answer, and then reads again. The chain scan, the listing, the stock print and the "
                       "entry read keep their own pause.", self._held_429_streak, rung)

    def _keep_trying_hold_reason(self) -> str | None:
        """The held gate with ``held_read_keep_trying`` ON: the rate-limit wait, the refused-access hold, and
        an unreadable state. Nothing else holds the held read. Never raises."""
        try:
            with self._breaker_lock:
                now = self._clock()
                until = self._held_rate_limit_until
                if until is not None and now < until:
                    left = until - now
                    return (f"{self._endpoint}: {HELD_RATE_LIMIT_WAIT_WORDS}, {left:.0f}s more, and then the held "
                            f"read goes back to every read (resumes at {self._resume_clock(left)}; "
                            f"{self._held_429_streak} rate limit(s) in a row)")
                until = self._held_refused_until
                if until is not None and now < until:
                    left = until - now
                    return (f"{self._endpoint}: {self._held_refused_words}; trying again in {left:.0f}s "
                            f"(at {self._resume_clock(left)})")
        except Exception:
            return "the reader's breaker state could not be read"
        return None

    @_under_the_breaker_lock
    def _record_held_failure(self, exc: BaseException, n: int, sent: float | None) -> str:
        """A held request failed, with ``held_read_keep_trying`` ON. Returns its :func:`classify_failure` word.

        * A timeout, a connection error or a server error is the held path's ALONE: nothing is held, the shared
          reader's count, deadline, cut-off, ladder and marks do not move, and the held path's old pause is not
          set (the next read is the next step). It counts in the failure EPISODE (:meth:`_held_note_failure`).
        * A 429 reaches the shared reader as for any request (it opens or extends the 900 s every other reader
          keeps), and :meth:`_record_failure` sets the held wait.
        * A refusal of access (HTTP 401 or 403) reaches the shared reader as today, holds the held read
          :data:`HELD_AUTH_RETRY_S` and is an ERROR.
        * Anything else (another status, an exception of our own) reaches the shared reader as today
          (unknown is the conservative case) and holds the held read :data:`WATCH_BACKOFF_S`.
        """
        now = self._clock()
        kind = classify_failure(exc)
        status = getattr(exc, "http_status", None)
        auth = isinstance(status, int) and not isinstance(status, bool) and status in (401, 403)
        if kind == FAILURE_RATE_LIMIT:
            self._record_failure(exc, n, "snapshot", sent=sent)
        elif auth:
            self._record_failure(exc, n, "snapshot", sent=sent)
            self._held_refused_until = now + HELD_AUTH_RETRY_S
            # F11 (24 Nov 2026): the words state facts and claim no cause. A 401 used to say "the credentials ... until the
            # API key is fixed", which the code cannot know and which was false on 23 Nov (the key had answered 43 s
            # before and answered again six minutes after). One function builds them (tbot.data.held_read).
            try:
                wall_now = self._wall_clock()
            except Exception:
                wall_now = None
            self._held_refused_words = held_refusal_words(status, getattr(exc, "error_code", None), n,
                                                          self._held_last_answer_at, wall_now,
                                                          message=getattr(exc, "error_msg", None))
            log.error("webull quotes: held keep-trying: %s. It tries again in %.0fs and every %.0fs after.",
                      self._held_refused_words, HELD_AUTH_RETRY_S, HELD_AUTH_RETRY_S)
        elif kind == FAILURE_UNCLASSIFIED:
            self._record_failure(exc, n, "snapshot", sent=sent)
            self._held_refused_until = now + WATCH_BACKOFF_S
            self._held_refused_words = (f"the held read failed in a way nobody classified "
                                        f"({type(exc).__name__})")
            log.warning("webull quotes: held keep-trying: the held read failed in a way nobody classified (%s); "
                        "it tries again in %.0fs", type(exc).__name__, WATCH_BACKOFF_S)
        else:
            self._held_note_failure(now, kind, status)
        return kind

    @_under_the_breaker_lock
    def _record_held_success(self) -> None:
        """A held request was answered (ONE answer, whatever it held), with ``held_read_keep_trying`` ON. It ends
        the run of rate limits and the refused-access hold, and the failure episode. It closes nothing on
        the shared reader and extends nothing there: a held answer is no evidence the scan's pause is over."""
        self._held_429_streak = 0
        self._held_refused_until = None
        try:
            self._held_last_answer_at = self._wall_clock()
        except Exception:                       # a clock that fails must not fail the held read
            self._held_last_answer_at = None
        if self._held_ep_start is not None:
            log.info("webull quotes: held keep-trying: answered again after %s and %d failed attempt(s)",
                     self._fmt_span(self._clock() - self._held_ep_start), self._held_ep_attempts)
            self._held_ep_start = None
            self._held_ep_attempts = 0
            self._held_ep_error_at = None
            self._held_ep_last_at = None

    def _held_note_failure(self, now: float, kind: str, status: object) -> None:
        """One failed attempt in the held read's failure episode: a WARNING when it starts, an INFO summary
        every :data:`HELD_EPISODE_SUMMARY_S`, an ERROR after :data:`HELD_EPISODE_ERROR_AFTER_S` (and every
        :data:`HELD_EPISODE_ERROR_EVERY_S` after). Never one line per request."""
        label = {FAILURE_TIMEOUT: "read timeout", FAILURE_CONNECTION: "connection error",
                 FAILURE_SERVER: f"server error (HTTP {status})"}.get(kind, kind)
        last_at = self._held_ep_last_at
        if (self._held_ep_start is not None and last_at is not None
                and now - last_at > HELD_EPISODE_GAP_S):
            # S3: no held read failed for a quiet gap (a flat book, the close): that episode is over, with no answer.
            # A failure now is a NEW episode, not the old one's "no answer for 180m".
            log.info("webull quotes: held keep-trying: the failure episode ended with no answer: no held read failed for "
                     "%s (it lasted %s, %d attempt(s))", self._fmt_span(now - last_at),
                     self._fmt_span(last_at - self._held_ep_start), self._held_ep_attempts)
            self._held_ep_start = None
            self._held_ep_attempts = 0
            self._held_ep_error_at = None
        self._held_ep_attempts += 1
        self._held_ep_last = label
        self._held_ep_last_at = now
        start = self._held_ep_start
        if start is None:
            self._held_ep_start = now
            self._held_ep_summary_at = now
            self._held_ep_error_at = None
            log.warning("webull quotes: held keep-trying: no answer from %s for the held read (%s); it tries "
                        "again at every read while a lot is held. One summary a minute follows.",
                        self._endpoint, label)
            return
        elapsed = now - start
        if self._held_ep_summary_at is None or now - self._held_ep_summary_at >= HELD_EPISODE_SUMMARY_S:
            self._held_ep_summary_at = now
            log.info("webull quotes: held keep-trying: still no answer after %s and %d attempt(s); last: %s",
                     self._fmt_span(elapsed), self._held_ep_attempts, label)
        if elapsed >= HELD_EPISODE_ERROR_AFTER_S and (
                self._held_ep_error_at is None or now - self._held_ep_error_at >= HELD_EPISODE_ERROR_EVERY_S):
            self._held_ep_error_at = now
            log.error("webull quotes: held keep-trying: no answer for the held read for %s with a lot held "
                      "(%d attempts); last: %s", self._fmt_span(elapsed), self._held_ep_attempts, label)

    def held_status_words(self) -> str | None:
        """The held read's failure episode in words (``no answer for 18s, 4 attempt(s); last: read timeout``), or
        ``None`` when it is not failing or the mode is OFF. The idle-gap read puts it on its reading so the page can
        say how long and why the held price is old. Never raises."""
        try:
            if not self._held_keep_trying:
                return None
            with self._breaker_lock:
                start, last_at = self._held_ep_start, self._held_ep_last_at
                if start is None:
                    return None
                if last_at is not None and self._clock() - last_at > HELD_EPISODE_GAP_S:
                    return None               # S3: no held read failed for a quiet gap, so the words are not true now
                return (f"no answer for {self._fmt_span(self._clock() - start)}, {self._held_ep_attempts} "
                        f"attempt(s); last: {self._held_ep_last}")
        except Exception:
            return None

    # --- LONG-TERM-ENTRY-READ (wave 3, plan row 16; fix round of 22 Nov 2026, review S2) ---------------------
    # The ENTRY read's own path on the shared reader. Class defaults, so no ``__init__`` line is needed.
    _entry_failures: int = 0
    _entry_open_until: float | None = None

    def entry_hold_reason(self) -> str | None:
        """Why the engine's read before a ``long_term`` ENTRY must not ask the venue right now, or ``None``.

        **It yields to the exit read.** Held while the shared breaker is open, whatever opened it (the row-19
        exemption that lets the HELD read go through a pause that timeouts alone opened does not apply here: an
        entry read adds load to a slow host and gains a price, the held read protects a lot), while the held
        path's own breaker is open, and for :data:`WATCH_BACKOFF_S` after three entry reads in a row failed.
        Never raises -- an unreadable state is a reason to wait.
        """
        try:
            if self._breaker_open():
                return self.breaker_reason() or "the reader's breaker is open"
            if self._watch_breaker_open():
                remaining = max(0.0, (self._watch_open_until or 0.0) - self._clock())
                return f"{self._endpoint}: watch breaker open ({remaining:.0f}s)"
            until = self._entry_open_until
            if until is not None and self._clock() < until:
                return f"{self._endpoint}: entry read paused ({max(0.0, until - self._clock()):.0f}s)"
        except Exception:
            return "the reader's breaker state could not be read"
        return None

    def entry_snapshot(self, symbols: list[str]) -> dict[str, Snapshot]:
        """Quotes for the contract the engine is about to BUY, one request, keyed by symbol. Never raises.

        The request :meth:`snapshot_attempt` sends (R4's one-request call, which counts nothing: the same SDK
        call site, the same row reader, so no new request site; a row with no bid or no ask is absent, a
        published zero is a measurement), with the failure bookkeeping of the entry path
        (:meth:`_record_entry_failure`): a failure here never touches the held path's ladder, its back-off or
        the shared failure count, so a failed entry read cannot hold the next cycle's stop and target read.
        An answer is not counted on the shared breaker either (the scan's own answers close it; an entry read
        is not evidence the scan's run is over). The caller (``HeldReader``) asks :meth:`entry_hold_reason`
        first. A symbol the venue did not answer is absent: unknown is not a price.
        """
        if not symbols:
            return {}
        try:
            attempt = self.snapshot_attempt(list(symbols)[:MAX_SYMBOLS_PER_REQUEST])
            if attempt.sent_at is None:                       # the breaker opened since the gate was asked
                return {}
            if attempt.error is not None:
                self._record_entry_failure(attempt.error, attempt.n, sent=attempt.sent_at)
                return {}
            self._entry_failures = 0
            return attempt.answers
        except Exception:
            log.exception("webull quotes: the entry snapshot raised; no price")
            return {}

    def _record_entry_failure(self, exc: BaseException, n: int, *, sent: float | None = None) -> None:
        """An entry read failed. Two kinds reach the shared machinery, as for any request, because they say
        something about the host or the account that every reader needs to hear: a rate limit (HTTP 429: the vendor
        said stop) and an authorisation refusal (HTTP 401 or 403: our credentials are refused, for the scan and the
        held read as much as for this read). Everything else is the entry path's alone: a timeout, a connection
        error, a server error, a refusal of THIS request (any other HTTP status: a bad contract, a caller bug) and an
        exception with no HTTP status at all (a fault in our own code or in reading the answer). The CLAUDE.md R4
        rule is that a code fault "says nothing about whether the host answers" and is not counted against it.
        These count on the entry path's own failure count, and three in a row pause the ENTRY read for
        :data:`WATCH_BACKOFF_S`. Neither the held path's ladder or back-off nor the shared count, deadline and
        cut-off is touched (review S2: one 503 on an entry read used to hold the next cycle's exit read; fix round 2,
        N1: with row 19, one unclassified error turned a timeouts-only pause into a full one)."""
        status = getattr(exc, "http_status", None)
        auth = isinstance(status, int) and not isinstance(status, bool) and status in (401, 403)
        if classify_failure(exc) == FAILURE_RATE_LIMIT or auth:
            self._record_failure(exc, n, "snapshot", sent=sent)
            return
        self._entry_failures += 1
        log.warning("webull quotes: entry read for %d symbol(s) failed (%s: %s)",
                    n, type(exc).__name__, self._redacted(exc))
        if self._entry_failures >= BREAKER_THRESHOLD:
            self._entry_open_until = self._clock() + WATCH_BACKOFF_S
            self._entry_failures = 0
            log.warning("webull quotes: %d entry reads in a row failed against %s; the entry read is not asking "
                        "again for %.0fs. The exit read and the chain scan are unaffected.",
                        BREAKER_THRESHOLD, self._endpoint, WATCH_BACKOFF_S)

    def stock_bars_fetch(self, symbol: str, count: int = 200, *,
                         now: dt.datetime,
                         end_time: dt.datetime | None = None,
                         ) -> BarFetch | None:
        """One 1-minute bars request, answered as a :class:`BarFetch`.

        **The WEBULL-BARS reader contract (design section 2.4, WB-A).** This
        is :meth:`stock_bars` with everything the bar book needs kept instead
        of thrown away: the matched group's declared ``delay_minutes``, the
        wall-clock instant the request was made, the endpoint and the count
        actually sent. ``stock_bars`` is now this method's ``.series``.

        **``None`` only when no answer was read**: an empty symbol, an open
        bars breaker, a request exception, an unreadable body, or a body the
        reader crashed on (logged). A readable answer with no surviving row is
        ``BarFetch(series=None, ...)``, so "asked and got nothing" is
        distinguishable from "could not ask"
        (`test_an_empty_bar_answer_was_reported_as_an_unreachable_venue`).
        ``now`` is required and must be aware, and so must ``end_time``; a
        naive value raises ``ValueError`` -- the one place this may raise, a
        caller's programming error rather than a vendor answer. ``end_time``
        (aware) is sent as epoch milliseconds and only when given, so a
        request without one is unchanged
        (`test_a_paged_bar_request_dropped_its_end_time`).

        **EXV-3 is folded in here, not built twice** (its ``bars.py`` half
        merged at 820b8a9 and is reused): the implausible-stamp window, the
        guarded session check and the non-finite volume live in
        :func:`_series_from_rows`, :func:`_regular_session_bar` and
        :func:`_bar_from_row`.

        The rest of this docstring is the original :meth:`stock_bars` one,
        unchanged, because everything in it still holds.

        Added for the trend exit (design DESIGN-exits-v2 §3, group G-E). The
        engine has no bar input today; this is the one new read this module
        adds for it, kept here rather than in a second client for the same
        reason :meth:`list_contracts` and :meth:`stock_snapshot` are: one
        credentialed client, shared across every read.

        **Its own breaker (round 4, N5).** Unlike the other three reads on
        this class, this method does NOT share :meth:`_breaker_open` /
        :meth:`_record_failure` / :meth:`_record_success` with
        `snapshot`/`list_contracts`/`stock_snapshot`. A single HTTP 429 on
        the bars endpoint opens the shared breaker for
        :data:`BREAKER_COOLDOWN_S` (900s) -- which would also silence the
        option-chain snapshot and listing calls this same reader serves,
        for a failure on an endpoint neither of them asked. The credentialed
        client and the connection are still shared (design §5); only the
        failure count and cooldown are per-endpoint.
        `test_a_bar_rate_limit_silenced_the_option_chain` guards this.

        **``now`` must be timezone-aware (round 4, N2b).** Passed straight
        through to `BarSeries.closed_only`, which raises `ValueError` on a
        naive value -- CLAUDE.md §1: "a naive datetime is an error, not a
        default-to-UTC." This is the one place `stock_bars` is allowed to
        raise: it is a caller's programming error, not a vendor answer.

        **Always the multi-symbol path, never the single-symbol one (F12).**
        Sandbox 1-minute stock bars work through `get_batch_history_bar`
        (``/market-data/stocks/bars/list``); the single-symbol
        `get_history_bar` (``/market-data/stocks/bars/get``) returns 404 in
        sandbox. This method never calls `get_history_bar` at all, so that
        404 can never be misread as "no bars for this symbol" -- the mistake
        would be treating an endpoint that does not work here as an answer
        about the symbol, and the fix is to never ask that endpoint.
        `test_the_single_symbol_bar_path_404_was_read_as_no_bars` guards this.

        A batch of one symbol, exactly like every other read on this class:
        one request, the shared breaker, never a sleep. Never raises -- a bar
        fetch that can fail the cycle is a new way to stop trading, and the
        engine's degraded mode for "no bars" is simply no trend verdict
        (design §3.1), unaffected by every other exit.

        **A forming bar is never served as closed.** The newest row the
        vendor sends may still be accumulating trades. `BarSeries.closed_only`
        is applied here, at the source, rather than left to every future
        caller to remember -- a bar stamped ``T`` has closed only once ``now``
        has reached ``T`` plus the bar's own interval (bars.py:183-206).
        `test_a_forming_minute_bar_was_served_as_closed` guards this.
        `now` defaults to the wall clock; passed explicitly by callers (and by
        the test) that need a fixed instant rather than a race with real time.

        **Regular session only.** A bar is kept only when its own
        ``trading_session`` field reads ``RTH``; a bar with no such field is
        kept only when its stamp falls inside that day's session on the
        **exchange calendar** (`tbot.market_calendar.session_for`), not the
        Eastern clock alone. Webull's published shape (see
        :data:`_BATCH_BAR_GROUP_KEYS`) does send ``trading_session`` on every
        row, so the calendar fallback exists only for a shape that omits it.
        `test_a_pre_market_bar_voted_in_the_trend` guards this -- a pre-market
        or after-hours bar must never reach the trend rules (design §3.2).
        **A clock-only check is not enough (round 4, N4, CLAUDE.md §1:
        "holidays and early closes come from the exchange calendar, never a
        hard-coded list").** A bar timestamped 10:00 ET on July 3 2026 (a
        full NYSE closure) or 14:00 ET on a 13:00 early close reads as
        "inside 09:30-16:00" under the clock alone, but the market was not
        open then, and a bar the venue could not have printed must not vote
        in the trend. `test_an_untagged_bar_on_a_holiday_was_kept_as_regular_
        session` guards this.

        **Body order is not trusted.** Webull's own recorded response is
        newest bar first; the series handed on is always sorted oldest first,
        whatever order the vendor sent.

        Returns ``None``, never an empty `BarSeries`, when no row survives
        parsing and the regular-session filter -- whether because the venue
        sent nothing, every row was unreadable, or every row fell outside the
        regular session. An empty series would be indistinguishable from a
        perfectly fresh one: `BarSeries.missed_bars` reads 0 when there is no
        newest bar, so a caller gating on ``missed_bars(now) <= 1`` (design
        §3.1) would see "fresh, zero bars" instead of "no data".
        `test_an_empty_bar_response_read_as_fresh` guards this. CLAUDE.md §7:
        stale (or absent) data must always be visibly stale, never quietly
        read as healthy.
        """
        _require_aware(now, "now")
        if end_time is not None:
            _require_aware(end_time, "end_time")
        if not symbol:
            return None
        if self._bar_breaker_open():
            return None
        sent = _clamp_bar_count(count)
        kwargs: dict[str, Any] = {"count": str(sent)}
        if end_time is not None:
            try:
                kwargs["end_time"] = int(end_time.timestamp() * 1000)
            except (OverflowError, OSError) as exc:
                raise ValueError("end_time is outside the representable "
                                 "range") from exc
        # Read BEFORE the request, not after the response (design 4.1).
        requested_at = self._wall_clock().astimezone(dt.UTC)
        sent_at = self._clock()
        try:
            resp = self._market_client().get_batch_history_bar(
                [symbol], _STOCK_CATEGORY, _BAR_TIMESPAN_1M, **kwargs)
        except Exception as exc:
            self._record_bar_failure(exc, sent=sent_at)
            return None
        self._record_bar_success(sent=sent_at)
        try:
            body = resp.json() if hasattr(resp, "json") else resp
        except Exception:
            log.warning("webull quotes: bars body for %r was not readable "
                        "JSON", symbol)
            return None
        try:
            group, rows = _bar_group_for_symbol(body, symbol)
            delay = _delay_minutes_from_group(group)
            series = _series_from_rows(symbol, rows, now)
        except Exception as exc:
            # A cycle never raises (CLAUDE.md section 6): whatever a body did
            # to the parser, the answer is "could not read", logged by type.
            log.warning("webull quotes: bars body for %r could not be read "
                        "(%s)", symbol, type(exc).__name__)
            return None
        return BarFetch(series=series, delay_minutes=delay,
                        endpoint=self._endpoint, requested_at=requested_at,
                        count=sent)

    def stock_bars(self, symbol: str, count: int = 200, *,
                   now: dt.datetime | None = None) -> BarSeries | None:
        """``symbol``'s regular-session 1-minute bars, or ``None`` unreadable.

        Unchanged signature and semantics; it is :meth:`stock_bars_fetch`'s
        ``.series``, and that method's docstring holds the reasoning. ``None``
        for no bars of any kind (never an empty series), the bars breaker
        open, or an unreadable answer. ``now`` defaults to the wall clock and
        must be aware when given. The WEBULL-BARS book does not use this: it
        needs the delay and the request time too.
        """
        fetch = self.stock_bars_fetch(
            symbol, count,
            now=now if now is not None else self._wall_clock())
        return fetch.series if fetch is not None else None

    # ------------------------------------------------- the record-only bars lane
    def _shadow_bars_breaker_open(self) -> bool:
        return (self._shadow_bars_open_until is not None
                and self._clock() < self._shadow_bars_open_until)

    def shadow_bars_breaker_reason(self) -> str | None:
        """Why the record-only bars lane is shut and until when, or ``None`` if it is open.

        Read-only. This is the lane's breaker and no other: ``bar_breaker_reason`` (the TSLA
        bars book's) and ``breaker_reason`` (the chain's) are untouched by it.
        """
        if not self._shadow_bars_breaker_open() or self._shadow_bars_open_until is None:
            return None
        remaining = max(0.0, self._shadow_bars_open_until - self._clock())
        reopen = (self._wall_clock().astimezone(dt.UTC)
                  + dt.timedelta(seconds=remaining)).astimezone(ET)
        cause = self._shadow_bars_open_reason or "breaker open"
        return (f"watcher bars: {cause}; not asking again until "
                f"{reopen.strftime('%H:%M:%S')} ET")

    def _shadow_bars_failed(self, exc: BaseException) -> None:
        kind = classify_failure(exc)
        self._shadow_bars_failures += 1
        log.warning("webull quotes: watcher bars fetch failed (%s: %s)",
                    type(exc).__name__, self._redacted(exc))
        if kind == FAILURE_RATE_LIMIT:
            hold, cause = SHADOW_BARS_RATE_LIMIT_HOLD_S, "rate limited (HTTP 429)"
        elif self._shadow_bars_failures >= SHADOW_BARS_FAILURES:
            hold = SHADOW_BARS_FAILURE_HOLD_S
            cause = f"{self._shadow_bars_failures} failures in a row ({kind})"
        else:
            return
        self._shadow_bars_open_until = self._clock() + hold
        self._shadow_bars_open_reason = cause
        log.warning("webull quotes: watcher bars %s against %s; not asking again for %.0fs. "
                    "The TSLA bars, the chain and the exits are unaffected -- they have their "
                    "own breakers.", cause, self._endpoint, hold)

    def _shadow_bars_answered(self) -> None:
        if self._shadow_bars_open_until is not None:
            log.info("webull quotes: watcher bars answered again; its breaker closed")
        self._shadow_bars_failures = 0
        self._shadow_bars_open_until = None
        self._shadow_bars_open_reason = None

    def shadow_bars_fetch(self, symbol: str, count: int = 200, *,
                          now: dt.datetime, category: str = "US_STOCK",
                          sessions: str = "RTH") -> BarFetch | None:
        """One 1-minute bars request for the RECORD-ONLY watcher: TSLA only, its own breaker.

        **Why a method of its own and not ``stock_bars_fetch``.** ``stock_bars_fetch`` is the
        TSLA bars book's reader, with the TSLA bars breaker: one HTTP 429 on it shuts the bars
        the exits and the MACD/RSI rule read for 900 s. The watcher's pre-market look is a
        record-only request, so it must be able to fail without ever touching that breaker.
        This method shares the credentialed client, the host and the body parser (one HTTP
        client, no new host) and shares NO failure state:
        ``test_a_watcher_429_opened_the_tsla_breaker``.

        ``symbol`` must be on :data:`SHADOW_BARS_SYMBOLS` (TSLA) and ``category`` is the venue's
        (``US_STOCK`` for TSLA); anything outside :data:`SHADOW_BARS_CATEGORIES` is not asked, and
        a symbol that is not listed is refused before any request. ``sessions`` ``RTH`` is the request the TSLA
        book sends; ``PRE,RTH`` adds the venue's ``trading_sessions`` and keeps the rows the
        venue tags ``PRE`` as well (the pre-market analysis; the series then holds extended-hours
        minutes, which the rule itself never reads). ``None`` when nothing was read: an empty
        symbol, an unknown category or session, the lane's breaker, a failed request or an
        unreadable body. A naive ``now`` raises ``ValueError`` (a caller's error). Never sleeps,
        never retries.
        """
        _require_aware(now, "now")
        if not symbol or symbol not in SHADOW_BARS_SYMBOLS \
                or category not in SHADOW_BARS_CATEGORIES \
                or sessions not in SHADOW_BARS_SESSIONS:
            return None
        if self._shadow_bars_breaker_open():
            return None
        sent = _clamp_bar_count(count)
        kwargs: dict[str, Any] = {"count": str(sent)}
        if sessions != "RTH":
            kwargs["trading_sessions"] = sessions
        requested_at = self._wall_clock().astimezone(dt.UTC)
        try:
            resp = self._market_client().get_batch_history_bar(
                [symbol], category, _BAR_TIMESPAN_1M, **kwargs)
        except Exception as exc:
            self._shadow_bars_failed(exc)
            return None
        self._shadow_bars_answered()
        try:
            body = resp.json() if hasattr(resp, "json") else resp
        except Exception:
            log.warning("webull quotes: watcher bars body for %r was not readable JSON", symbol)
            return None
        try:
            group, rows = _bar_group_for_symbol(body, symbol)
            delay = _delay_minutes_from_group(group)
            series = (_series_from_rows(symbol, rows, now) if sessions == "RTH"
                      else _series_with_pre_from_rows(symbol, rows, now))
        except Exception as exc:
            log.warning("webull quotes: watcher bars body for %r could not be read (%s)",
                        symbol, type(exc).__name__)
            return None
        return BarFetch(series=series, delay_minutes=delay, endpoint=self._endpoint,
                        requested_at=requested_at, count=sent)

    # ------------------------------------------------------- the market lane (F16)
    def _market_bars_breaker_open(self) -> bool:
        with self._market_bars_lock:
            return (self._market_bars_open_until is not None
                    and self._clock() < self._market_bars_open_until)

    def market_bars_breaker_reason(self) -> str | None:
        """Why the market lane is shut and until when, or ``None`` if it is open.

        Read-only. This is the market lane's breaker and no other: ``breaker_reason`` (the chain's),
        ``bar_breaker_reason`` (the TSLA bars book's) and ``shadow_bars_breaker_reason`` (the
        watcher's lane) are untouched by it.
        """
        with self._market_bars_lock:
            until, cause = self._market_bars_open_until, self._market_bars_open_reason
            if until is None or not self._clock() < until:
                return None
            remaining = max(0.0, until - self._clock())
        reopen = (self._wall_clock().astimezone(dt.UTC)
                  + dt.timedelta(seconds=remaining)).astimezone(ET)
        return (f"market bars: {cause or 'breaker open'}; not asking again until "
                f"{reopen.strftime('%H:%M:%S')} ET")

    def _market_bars_failed(self, exc: BaseException) -> None:
        kind = classify_failure(exc)
        with self._market_bars_lock:
            self._market_bars_failures += 1
            failures = self._market_bars_failures
        log.warning("webull quotes: market bars fetch failed (%s: %s)",
                    type(exc).__name__, self._redacted(exc))
        if kind == FAILURE_RATE_LIMIT:
            hold, cause = MARKET_BARS_RATE_LIMIT_HOLD_S, "rate limited (HTTP 429)"
        elif failures >= MARKET_BARS_FAILURES:
            hold = MARKET_BARS_FAILURE_HOLD_S
            cause = f"{failures} failures in a row ({kind})"
        else:
            return
        with self._market_bars_lock:
            self._market_bars_open_until = self._clock() + hold
            self._market_bars_open_reason = cause
        log.warning("webull quotes: market bars %s against %s; not asking again for %.0fs. "
                    "The chain, the held read, the TSLA bars and the watcher's look are unaffected "
                    "-- they have their own breakers.", cause, self._endpoint, hold)

    def _market_bars_answered(self) -> None:
        with self._market_bars_lock:
            was_open = self._market_bars_open_until is not None
            self._market_bars_failures = 0
            self._market_bars_open_until = None
            self._market_bars_open_reason = None
        if was_open:
            log.info("webull quotes: market bars answered again; its breaker closed")

    def market_bars_fetch(self, symbols: Any, count: int = 200, *,
                          now: dt.datetime) -> dict[str, BarFetch | None] | None:
        """ONE batched one-minute bars request for SPY and QQQ: the record-only market lane (F16).

        **Why a method of its own.** ``stock_bars_fetch`` is the TSLA bars book's reader and shares
        the TSLA bars breaker (a 429 there blinds the exits' bars for 900 s); ``stock_snapshot``
        shares the pair every chain read stops on; ``shadow_bars_fetch`` is the watcher's door and is
        TSLA-only by the N13 guards. This method shares the credentialed client, the host and the body
        parser (one HTTP client, no new host) and NO failure state:
        ``test_a_market_lane_429_opened_the_shared_breaker``.

        ``symbols`` must be exactly :data:`MARKET_BARS_SYMBOLS` as an ordered pair; anything else is
        refused before any request (and is not a failure). The category is always
        :data:`MARKET_BARS_CATEGORY` and is not an argument. One request carries both symbols
        (``count`` bars each, clamped to the venue's maximum); no session field, no end time: the
        same regular-session request the TSLA book sends.

        Returns ``None`` when nothing was read: a refused list, the lane's breaker, a failed request
        or an unreadable body. Otherwise a dict of both symbols: a :class:`BarFetch` for each symbol
        whose OWN group (matched by its own ``symbol``, never as "the lone group") is in the answer
        (``series`` is ``None`` when the venue had no regular-session minute), and ``None`` for a
        symbol the answer does not name. A missing group is not a transport failure and is not
        counted toward the breaker. A naive ``now`` raises ``ValueError`` (a caller's error).
        Never sleeps, never retries.
        """
        _require_aware(now, "now")
        if not isinstance(symbols, (tuple, list)) \
                or tuple(symbols) != MARKET_BARS_SYMBOLS:
            return None
        if self._market_bars_breaker_open():
            return None
        sent = _clamp_bar_count(count)
        requested_at = self._wall_clock().astimezone(dt.UTC)
        try:
            resp = self._market_client().get_batch_history_bar(
                list(MARKET_BARS_SYMBOLS), MARKET_BARS_CATEGORY, _BAR_TIMESPAN_1M,
                count=str(sent))
        except Exception as exc:
            self._market_bars_failed(exc)
            return None
        self._market_bars_answered()
        try:
            body = resp.json() if hasattr(resp, "json") else resp
        except Exception:
            log.warning("webull quotes: market bars body was not readable JSON")
            return None
        out: dict[str, BarFetch | None] = {}
        for symbol in MARKET_BARS_SYMBOLS:
            try:
                group, rows = _bar_group_for_symbol(body, symbol)
                # A batch of two reads a group only by its OWN name: the single-symbol rule's "lone
                # un-keyed group is this symbol's" would hand one group to both symbols, and a flat
                # body has no group at all.
                if group is None \
                        or str(group.get("symbol") or "").strip().upper() != symbol:
                    with self._market_bars_lock:
                        first = symbol not in self._market_bars_missing
                        self._market_bars_missing.add(symbol)
                    if first:
                        log.warning("webull quotes: the market bars answer holds no group named %s; "
                                    "that symbol records nothing until it is named again (said once "
                                    "for this episode, not once a cycle)", symbol)
                    out[symbol] = None
                    continue
                with self._market_bars_lock:
                    back = symbol in self._market_bars_missing
                    self._market_bars_missing.discard(symbol)
                if back:
                    log.info("webull quotes: the market bars answer names %s again; it records "
                             "again", symbol)
                delay = _delay_minutes_from_group(group)
                series = _series_from_rows(symbol, rows, now)
            except Exception as exc:
                log.warning("webull quotes: market bars body for %s could not be read (%s)",
                            symbol, type(exc).__name__)
                out[symbol] = None
                continue
            out[symbol] = BarFetch(series=series, delay_minutes=delay, endpoint=self._endpoint,
                                   requested_at=requested_at, count=sent)
        return out

    def overlays(self, symbols: list[str]) -> dict[str, Overlay]:
        """:meth:`snapshot`, translated into what the chain layer can use.

        This is the method the cycle calls. It exists so the trading loop never
        holds a Webull type: the loop asks for overlays, and
        :func:`tbot.data.quote_overlay.apply_overlay` decides what may be taken
        from them. A second source could be added tomorrow by writing another
        `overlay_from_...` and nothing above this line would change.

        Never raises, for the same reason :meth:`snapshot` does not: an empty
        answer is a degraded cycle, and the chain the bot already trusts is
        untouched.
        """
        try:
            return {sym: overlay_from_snapshot(snap)
                    for sym, snap in self.snapshot(symbols).items()}
        except Exception as exc:                       # pragma: no cover - guard
            log.warning("webull quotes: overlays failed (%s)",
                        type(exc).__name__)
            return {}
