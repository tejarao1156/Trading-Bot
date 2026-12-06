"""The held-contract read the exit stage may price a lot off (HELD-WATCH-ACT, 17 Nov 2026).

Types and one pure function, and nothing else: no reader, no clock, no network, no import of a
data source. :mod:`tbot.engine` imports this module and no other piece of the read, so the engine
stays free of the venue's reader (``tbot.data.webull_held_read`` is the one that asks, wired in by
``tbot.app``).

**Why a read of its own.** On 17 Nov 2026 a ``long_term`` lot could neither stop out nor take
profit for 69 cycles in a row: the chain scan was refused, so the exit stage found no fresh quote,
and ``long_term_exits.decide`` sells only off a FRESH, PRINTED bid. The held-position watch had
the prices (a bid every few seconds) and the engine could not use them, because a tick is 8 to
190 seconds old by the time the exit stage runs and the watch is silent exactly when the scan is
failing (``docs/audit/research/held-watch-act-2026-11-17.md``, section 2.2). So the engine asks
once, itself, right before the exit stage, and prices the lot off what comes back.

**Unknown is not zero, and unknown is not fresh.** A read carries a price only when the venue
answered two-sided and stamped it, and the stamp is not in the future. :func:`held_read_age_s` is
the one place that turns a read into an age, measured at the instant of the decision and never at
the instant it was received; ``None`` is "no age", which the exit rules read as stale, so no sale.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

from tbot.data.chain import OptionQuote
from tbot.market_calendar import ET

__all__ = [
    "HELD_AUTH_RETRY_S",
    "HELD_RATE_LIMIT_LADDER_S",
    "HELD_RATE_LIMIT_WAIT_WORDS",
    "HELD_REFUSED_WORDS",
    "MAX_STAMP_AHEAD_S",
    "EntryReadVerdict",
    "HeldRead",
    "HeldReadResult",
    "fresh_entry_quote",
    "held_read_age_s",
    "held_refusal_words",
]

HELD_RATE_LIMIT_WAIT_WORDS = "waiting for Webull's rate limit"
"""The words the held read's hold reason starts its sentence with while it waits after a rate limit
(HELD-READ-EVERY-5S, 22 Nov 2026). The producer (``WebullQuotes.held_hold_reason``) writes them and they reach the page as the
idle-gap watch's ``skipped`` text. **The page does NOT match on them** (fix round 1, N7): a tick that sent nothing draws the
health row ``degraded`` whatever its words are, and only :data:`HELD_REFUSED_WORDS` is matched (red). A test
(``tests/test_held_keep_trying_quotes.py``) holds the producer to these words. No word that a log parser reads: no
"breaker", no "consecutive", no "not asking again"."""

HELD_REFUSED_WORDS = "Webull refused access"
"""The words the held read's hold reason starts its sentence with while it waits after HTTP 401 or 403
(HELD-READ-EVERY-5S). The page draws the idle-gap watch RED for them (a refusal of access means no price check can work);
``web.api._watch_health_row`` matches on exactly this text, so the producer and the page share one spelling. It says "access" and
not "credentials" (fix round 1, N7): a 403 can be a key, a permission or a block of the source address, and the words must not
claim a cause the code cannot know. The sentence after them says which of the two statuses it was."""

_VENDOR_CODE = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,23}")
VENDOR_MESSAGE_CHARS = 80
"""How much of the vendor's own message is quoted (the rest is cut and ends in ``...``)."""
_LOG_PARSER_PHRASES = ("http status:", "breaker", "consecutive", "not asking again", "no chain snapshot", "traceback")
"""Phrases a consumer of the log reads (the monitor's ``HTTP Status: (401|403)``, the digest's ``breaker``, ``consecutive``, ``not asking
again``, ``no chain snapshot`` and ``Traceback``; ``tests/test_held_read_through_timeout_pause.py`` holds the list). A vendor message or
code that holds one is left out whole."""


def _vendor_text(value: object, limit: int) -> str | None:
    """The vendor's own text made safe to quote: printable ASCII only (anything else, a newline and a control character included, becomes
    a space), double quotes turned to single ones (the words hold ONE pair of quotes and the vendor cannot end it), spaces collapsed, cut
    to ``limit`` characters with ``...``. ``None`` (unknown is not a guess) when nothing is left, or when the text holds a phrase a log
    parser reads. Never raises."""
    if not isinstance(value, str):
        return None
    text = "".join(ch if 32 <= ord(ch) < 127 else " " for ch in value).replace('"', "'")
    text = " ".join(text.split())
    if not text or any(phrase in text.lower() for phrase in _LOG_PARSER_PHRASES):
        return None
    return text if len(text) <= limit else text[:limit - 3].rstrip() + "..."


def held_refusal_words(status: int, code: object, symbols: int, last_answer_at: object,
                       now: object = None, message: object = None) -> str:
    """The words of a refused held read (HTTP 401 or 403), built from facts and from nothing else (F11, 24 Nov 2026).

    **The mistake it replaces.** The text used to say "the credentials: no price check can work until the API key is
    fixed". That is a claim about a cause the code cannot know, and on 23 Nov 2026 it was false: the key had answered a
    held read 43 s before the first 401 and answered again six minutes after it. The operator read a dead key off a red
    row.

    **What it states.** The head, :data:`HELD_REFUSED_WORDS` (unchanged, so the page's RED rule needs no edit); the HTTP
    status; the vendor's own error code (``UNAUTHORIZED``, as it came), only when it is a short word of at most 24 ASCII
    letters, digits and underscores that holds no phrase a log parser reads, and left out otherwise (unknown is not a guess,
    and nothing the vendor wrote can reach a log line as anything but one word); the kind of request ("a held read of N
    symbol(s)"); the vendor's own MESSAGE (``Msg``), quoted and cut to :data:`VENDOR_MESSAGE_CHARS` characters (the review of
    24 Nov, F11 finding 1: the first build said "the answer does not say why", which was false on 23 Nov, when the answer said
    "Invalid credentials"; the message is the vendor's words, quoted, not a finding of ours), or "the answer carried no
    message"; the instant of the last held ANSWER, in Eastern time, with its day and date when it is not today in Eastern time,
    or "none in this run" (the stamp is memory only: a restart forgets it, and unknown is not a time). **What it does not
    state:** any cause, and any claim that something must be fixed: it says that the bot does not know the cause.

    Pure: no clock inside. ``last_answer_at`` and ``now`` are aware datetimes (a naive stamp is an error, not a default
    to UTC: the words say the time is unknown). The words contain none of the phrases a log parser reads (no
    ``HTTP Status:``, no "breaker", no "consecutive", no "not asking again") and do not start with ``held read:``."""
    parts = [f"HTTP {status}"]
    if isinstance(code, str) and _VENDOR_CODE.fullmatch(code) and not any(p in code.lower() for p in _LOG_PARSER_PHRASES):
        parts.append(code)
    said = _vendor_text(message, VENDOR_MESSAGE_CHARS)
    vendor = f"the vendor's own message, quoted: \"{said}\"" if said is not None else "the answer carried no message"
    asked = int(symbols) if isinstance(symbols, int) and not isinstance(symbols, bool) and symbols >= 0 else None
    kind = "a held read" if asked is None else f"a held read of {asked} symbol(s)"
    return (f"{HELD_REFUSED_WORDS} ({' '.join(parts)} on {kind}; {vendor}; the bot does not know the cause; "
            f"last held answer {_last_answer_words(last_answer_at, now)})")


def _last_answer_words(last_answer_at: object, now: object) -> str:
    """``10:32:16 ET`` (today, Eastern), ``Fri 20 Nov 15:58:41 ET`` (any other Eastern day), ``none in this run``
    (no held answer since the process started) or ``time unknown`` (a stamp that is not an aware datetime)."""
    if last_answer_at is None:
        return "none in this run"
    if not isinstance(last_answer_at, dt.datetime) or last_answer_at.tzinfo is None:
        return "time unknown"
    at = last_answer_at.astimezone(ET)
    today = (now.astimezone(ET).date()
             if isinstance(now, dt.datetime) and now.tzinfo is not None else None)
    if at.date() == today:
        return f"{at.strftime('%H:%M:%S')} ET"
    return f"{at.strftime('%a %d %b %H:%M:%S')} ET"


HELD_RATE_LIMIT_LADDER_S: tuple[float, ...] = (60.0, 120.0, 300.0, 900.0)
"""How long the held read waits after a rate limit (HTTP 429), by how many came in a row with no answer
between (HELD-READ-EVERY-5S, 22 Nov 2026, ``held_read_keep_trying`` ON): the 1st waits 60 s, the 2nd 120 s, the
3rd 300 s, the 4th and every later one 900 s (today's figure, and an ERROR line).

**Why 60 s and no less.** Every limit Webull publishes is "N per 60 s" (``docs/audit/webull-rate-limits-2026-09-27.md``):
if the window rolls, every request that caused the 429 has left it 60 s later; if it is fixed, it has reset by then.
Nothing shorter clears both readings, and a second 429 inside the window counts toward Webull's own warning that
repeated rejections "may result in temporary IP-level blocking" (``docs/audit/webull-api-terms.md``). The wait is counted
from the instant the 429 was RECORDED, never from the send (the vendor counts a request when it arrives, up to 5 s
after our stamp). Webull documents no ``Retry-After`` header, so no better number exists. **A module constant, not a dial**:
a dial for a vendor limit invites a number below the window. A floor of 60 is pinned by test."""

HELD_AUTH_RETRY_S = 60.0
"""How long the held read waits after HTTP 401 or 403 (a refusal of access). Asking every 5 s cannot fix a refused
key and looks like a login attack; one try a minute still finds the fix within a minute. ERROR, and red on the page."""

MAX_STAMP_AHEAD_S = 2.0
"""How far the venue's stamp may sit ahead of the instant the answer was received before the read
has no age at all.

The repo's general skew bound is 30 s (``tbot.data.quote.MAX_CLOCK_AHEAD_S``), and a stamp 29 s
ahead of the machine's clock reads as age 0 -- the freshest quote there could be, from a clock that
is wrong. For a SALE that is the optimistic reading of an unknown, so this read holds itself to
2 s. It costs nothing measured: of 3,110 held-quote observations on 16 and 17 Nov 2026, none was
stamped ahead of its receipt. (It was 5 s in the first build; the adversarial review of 18 Nov 2026
had the data for the tighter number.) A stamp further ahead than this is unknown, and unknown means
no sale (``test_a_held_read_stamped_in_the_future_was_sold_on``).
"""


@dataclass(frozen=True, slots=True)
class HeldRead:
    """What one held contract's read said (HELD-WATCH-ACT)."""

    occ_symbol: str
    received_at: dt.datetime
    """The host's wall clock (aware) when the answer was in hand: the base every later age is
    measured from."""
    quote: OptionQuote | None = None
    """The venue's own answer, as the book's quote type, or ``None`` when no two-sided row came
    back for this contract."""
    mark: float | None = None
    """The mid the read may be priced at, or ``None``: a GAP, never a price. Set only by the
    reader's own judgement of the answer (``judge_held_quote``): two-sided, above zero, stamped,
    and no older than the exits' own fresh-bid bound at receipt."""
    stamp_at: dt.datetime | None = None
    """The venue's stamp of the last change to the quote (aware), or ``None`` when absent."""
    gap: str | None = None
    """Why there is no mark, in words, or ``None`` when there is one."""


@dataclass(frozen=True, slots=True)
class HeldReadResult:
    """What one in-cycle request did (HELD-WATCH-ACT): every number a later reader audits the
    cost and the answer rate from."""

    reads: Mapping[str, HeldRead] = field(default_factory=dict)
    """One entry per contract that was ASKED (an unanswered one carries its gap)."""
    requests: int = 0
    """Option-snapshot requests actually sent: 0 when the read was skipped, 1 otherwise, and 2 when the
    first request failed (a timeout, a connection error, a server error) and the read asked once more
    (HELD-READ-EVERY-5S, ``held_read_keep_trying``; only in that mode)."""
    skipped: str | None = None
    """Why nothing was asked, in words (a breaker, a full window, no reader path), or ``None``."""
    latency_ms: float | None = None
    """Wall time the request took, or ``None`` when none was sent."""


def held_read_age_s(read: HeldRead | None, wall_now: dt.datetime) -> float | None:
    """How old the venue's quote is at ``wall_now``, or ``None`` when it has no age.

    ``None`` is returned, and means NO SALE, for: no read; a read with no quote or no mark; no
    stamp; a naive instant of any kind (a naive datetime is an error, not a guess); a stamp more
    than :data:`MAX_STAMP_AHEAD_S` ahead of the instant the answer was received; and a number that
    is not finite. Otherwise the age is ``wall_now`` minus the venue's stamp, never negative, and
    measured from the later of ``wall_now`` and the receipt (a clock that stepped back must not
    make the quote younger than it was when it arrived).

    The caller passes the instant the DECISION is made, not the instant the read was received: the
    seconds between the two are real, and a quote that was 29 s old on arrival is 31 s old when the
    order is built. The exit rules refuse anything past their own bound
    (``ExitRules.trail_max_quote_age_s``, 30 s) off this number.
    """
    if read is None or read.quote is None or read.mark is None or read.stamp_at is None:
        return None
    for instant in (read.stamp_at, read.received_at, wall_now):
        if getattr(instant, "tzinfo", None) is None:
            return None
    if (read.stamp_at - read.received_at).total_seconds() > MAX_STAMP_AHEAD_S:
        return None
    at = max(wall_now, read.received_at)
    age = max(0.0, (at - read.stamp_at).total_seconds())
    return age if math.isfinite(age) else None


# ---------------------------------------------------------------------------------------------
# LONG-TERM-ENTRY-READ (wave 3, plan row 16): the same read, judged for a BUY.
@dataclass(frozen=True, slots=True)
class EntryReadVerdict:
    """What one read of the picked contract is worth to an ENTRY (LONG-TERM-ENTRY-READ).

    ``status`` is one of three words. ``usable``: ``quote`` is the book's own quote with the read's bid, ask,
    sizes and stamp, and ``age_s`` is the read's age at the decision. ``unusable``: nothing to price off (no
    answer, another contract, no stamp, a stamp in the future, too old, not newer than the book's own row);
    the caller falls back to the chain row. ``no_market``: the venue answered for this contract and the
    answer is NOT a two-sided market (a zero or crossed bid or ask), whatever its stamp says: the evidence says
    there is nothing to buy, so the caller refuses and never falls back to the stale ask. ``why`` says it in
    words. ``age_s`` is set whenever a stamp could be dated (also for ``no_market``), else ``None``.
    """

    status: str
    why: str
    quote: OptionQuote | None = None
    age_s: float | None = None
    bid: float | None = None
    ask: float | None = None


def _stamp_age_s(read: HeldRead, wall_now: dt.datetime) -> float | None:
    """The age of the venue's own stamp at ``wall_now``, by the rules of :func:`held_read_age_s` but with no
    need for a mark (a one-sided answer has none). ``None`` when the stamp cannot be dated: no stamp, a naive
    instant of any kind, a stamp more than :data:`MAX_STAMP_AHEAD_S` ahead of the receipt, or a number that is
    not finite."""
    if read.stamp_at is None:
        return None
    for instant in (read.stamp_at, read.received_at, wall_now):
        if getattr(instant, "tzinfo", None) is None:
            return None
    if (read.stamp_at - read.received_at).total_seconds() > MAX_STAMP_AHEAD_S:
        return None
    age = max(0.0, (max(wall_now, read.received_at) - read.stamp_at).total_seconds())
    return age if math.isfinite(age) else None


def _two_sided(quote: OptionQuote) -> bool:
    bid, ask = getattr(quote, "bid", None), getattr(quote, "ask", None)
    return (isinstance(bid, (int, float)) and isinstance(ask, (int, float))
            and math.isfinite(bid) and math.isfinite(ask) and bid > 0.0 and ask >= bid)


def fresh_entry_quote(book_quote: OptionQuote, read: HeldRead | None, wall_now: dt.datetime,
                      max_age_s: float) -> EntryReadVerdict:
    """Judge one read of ``book_quote``'s contract for an ENTRY, and build the fresh quote from it.

    Pure: no clock, no network, no import of a data source. ``wall_now`` is the instant the DECISION is made
    (never the receipt), ``max_age_s`` the exits' own fresh-bid bound; a bound that is not a number makes
    every two-sided answer unusable (a missing bound is never an infinite one); a market that is not two-sided is
    refused whatever the bound. Never raises.

    **What is taken from the read, and what is not.** Only the bid, the ask, their sizes and the venue's stamp
    (and ``fetched_at`` = the instant the answer was in hand, ``carried`` False). The book's open interest,
    greeks, volume and last stay: a read row is not a listing row, R3 needs the book's known open interest and R4
    the book's delta. The result is one quote with fields from two instants; both instants travel on the order
    (``meta.long_term.entry_read``). ``fetched_at`` is documented as the START of a read: here it is the moment
    the answer arrived, up to the read's timeout (5 s) later.

    **Newer than the book, or not used.** A read whose stamp is older than the book row's own ``quoted_at`` is the
    same book or an older one: it is not fresher, so it is unusable (the exit requote's rule).
    """
    try:
        occ = book_quote.occ_symbol
        if read is None:
            return EntryReadVerdict("unusable", "the venue did not answer for it")
        if read.occ_symbol != occ or (read.quote is not None and read.quote.occ_symbol != occ):
            return EntryReadVerdict(
                "unusable", f"the answer was for another contract "
                            f"({getattr(read.quote, 'occ_symbol', None) or read.occ_symbol})")
        if read.quote is None:
            return EntryReadVerdict("unusable", read.gap or "the venue returned no row for this contract")
        age = _stamp_age_s(read, wall_now)
        bid, ask = getattr(read.quote, "bid", None), getattr(read.quote, "ask", None)
        if not _two_sided(read.quote):
            # The venue ANSWERED for this contract with a market that is not two-sided (a published zero, or
            # crossed). Refused whatever the stamp says, and whatever the bound is: a snapshot is the venue's
            # state at the time of the read, and the stamp only says when the quote last changed ("no bid,
            # unchanged for 45 s" still means there is no bid now). An age that cannot be read does not make a
            # one-sided answer two-sided. Review S1 of 22 Nov 2026: this used to need a stamp no older than the
            # bound, and an older or an unstamped answer fell back and bought at the stale chain row's ask.
            return EntryReadVerdict(
                "no_market", f"the read shows no two-sided market (bid {bid}, ask {ask})",
                age_s=age, bid=bid if isinstance(bid, (int, float)) else None,
                ask=ask if isinstance(ask, (int, float)) else None)
        if not isinstance(max_age_s, (int, float)) or isinstance(max_age_s, bool) \
                or not math.isfinite(max_age_s) or max_age_s < 0:
            return EntryReadVerdict("unusable", "no usable age bound")
        if read.mark is None or read.gap is not None:
            return EntryReadVerdict("unusable", read.gap or "the reader gave the answer no mark")
        age = held_read_age_s(read, wall_now)
        if age is None:
            return EntryReadVerdict(
                "unusable", "the quote's stamp is missing, or ahead of this machine's clock by more than "
                            "the bound, so its age is unknown")
        if age > max_age_s:
            return EntryReadVerdict(
                "unusable", f"its stamp is {age:.0f}s old, past the {max_age_s:.0f}s the exits accept",
                age_s=age)
        held = getattr(book_quote, "quoted_at", None)
        if (held is not None and getattr(held, "tzinfo", None) is not None
                and read.stamp_at is not None and read.stamp_at < held):
            return EntryReadVerdict(
                "unusable", "the read's stamp is older than the chain row's own, so it is not newer",
                age_s=age)
        quote = dataclasses.replace(
            book_quote, bid=float(read.quote.bid), ask=float(read.quote.ask),
            bid_size=read.quote.bid_size, ask_size=read.quote.ask_size,
            quoted_at=read.stamp_at, fetched_at=read.received_at, carried=False)
        return EntryReadVerdict("usable", "ok", quote=quote, age_s=age,
                                bid=float(read.quote.bid), ask=float(read.quote.ask))
    except Exception as exc:                      # a judge that raises must never raise into a cycle
        return EntryReadVerdict("unusable", f"the read could not be judged ({type(exc).__name__})")
