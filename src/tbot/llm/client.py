"""OpenRouter chat client and the deterministic fallback.

Kept deliberately small. The router decides *which* model; this only knows how
to talk to one, and how to give up. It builds a request and reads a reply; the
**socket belongs to** :mod:`tbot.llm.egress`, and **every request passes through a
gate** (:mod:`tbot.llm.gate`) that the caller must hand it. There is no default
gate and no way to switch one off: see :class:`OpenRouterClient`.

Rules the research and the live run made non-negotiable:

* **Never stream.** A mid-stream failure arrives as HTTP 200 with an error
  marker inside the body, which complicates retry accounting for no benefit on a
  small answer. (The transport reads the reply through ``.stream()`` only to cut
  it at a byte cap; the request never asks the provider to stream.)
* **Treat every prompt as public.** Free endpoints generally require the
  "may train on prompts" setting, and the pinned paid models have no stated
  retention policy, so nothing goes into one that would be harmful to publish. A
  redaction pass runs before every call, and a prompt carrying account state is
  **refused**, not redacted -- see :func:`leaks_account_state`.
* **Leave room for hidden reasoning** *on the old path*. Measured 2026-09-08: at
  ``max_tokens=300`` two free models returned ``content: null`` with
  ``finish_reason: "length"``, having spent the entire budget on reasoning tokens
  the API bills as completion and never shows. The pinned models are called with
  reasoning switched OFF and a hard output cap instead, and a reply that stops on
  length is REVIEW, counted, never repaired and never retried.
* **A request carries no identity.** No ``X-Title``, no ``HTTP-Referer``, no
  ``user`` field: the transport's header and body allow-lists are the guarantee.
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from decimal import Decimal, InvalidOperation
from enum import StrEnum

import httpx

from tbot.llm import hours
from tbot.llm.egress import (
    CHAT_REPLY_CAP,
    Egress,
    EgressResult,
    Kind,
    Parsed,
    RawReply,
    classify_http,
)
from tbot.llm.gate import Disposition, EgressGate, EgressRequest, Refusal, SettleInfo
from tbot.llm.hours import Use
from tbot.llm.parse import MIN_SECRET_LEN, extract_json_object
from tbot.llm.pinned import PinnedModel, Route
from tbot.llm.prompt_shape import estimate_tokens
from tbot.llm.router import NO_VERDICT, NOT_SENT, ModelSpec

__all__ = [
    "ACCOUNT_PATTERNS",
    "ACCOUNT_PATTERN_NAMES",
    "MIN_SECRET_LEN",
    "SECRET_PATTERNS",
    "ChatReply",
    "ChatRequest",
    "OpenRouterClient",
    "ReplyStatus",
    "extract_json",
    "leak_report",
    "leaks_account_state",
    "redact",
    "usage_count",
    "usd_to_micro",
]

log = logging.getLogger(__name__)


def _pin_http_loggers() -> None:
    """``httpx`` and ``httpcore`` log request headers at DEBUG, and the
    ``Authorization`` header is one of them. Pinned to WARNING or above on import,
    so no log configuration anywhere else can put the key in a log line."""
    for name in ("httpx", "httpcore"):
        logger = logging.getLogger(name)
        if logger.level == logging.NOTSET or logger.level < logging.INFO:
            logger.setLevel(logging.INFO)


_pin_http_loggers()

# Anything matching these never reaches a provider that may train on it.
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),           # OpenAI-style keys
    re.compile(r"\bPK[A-Z0-9]{16,}"),                  # Alpaca key ids
    re.compile(r"\beyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{10,}"),   # JWTs
    re.compile(r"postgres(?:ql)?://[^\s]+"),           # connection strings
    re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"),        # email addresses
]

# Account state. Deliberately narrow, and narrow for a reason that matters more
# than it looks: a broad money filter would veto the news this layer exists to
# read. "Tesla's gross margin fell to 16%", "Tesla's cash pile grew to $37bn"
# and "Tesla cuts Model Y price by $2,000" are all headlines, all material, and
# all contain a money word next to a number.
#
# So these match the shapes *this codebase* produces when it formats account
# state -- a labelled field, a key-value pair, an OCC contract symbol -- and not
# the shapes a wire service produces. A match is a bug in a caller, not a
# suspicious headline, and the call is refused rather than scrubbed: a redacted
# balance still discloses that there was one.
#
# The money phrases below are anchored on a *value*, not on the phrase alone.
# Bare, they refused "Inflation erodes consumer buying power", "ARK's portfolio
# value slides", "Cash: Tesla's hoard grows to $37bn", "Hedge funds' positions:
# Tesla shorts rise" and "Net liquidation of Tesla stake by fund" -- each logged
# at ERROR as a caller defect and counted on the dashboard as a leak. The value
# may follow a separator, a dollar sign or a numeric wrapper such as
# ``np.float64(``, which covers every shape ``src`` writes account state in:
# ``buying_power=5539.73``, ``"cash": 5539.73``, "exceeds buying power $5,539".
_VALUE = r"(?=\s*[:=]?\s*(?:[A-Za-z_][\w.]*\()?-?[$]?\d)"
_PATTERN_TABLE: list[tuple[str, re.Pattern[str]]] = [
    ("account_number_or_state", re.compile(r"\baccount\s+(?:number|state)\b", re.I)),
    ("account_value", re.compile(r"\baccount\s+(?:value|balance|equity)" + _VALUE, re.I)),
    ("buying_power", re.compile(r"\bbuying\s+power" + _VALUE, re.I)),
    ("net_liquidation", re.compile(r"\bnet\s+liquidation" + _VALUE, re.I)),
    ("portfolio_value", re.compile(r"\bportfolio\s+value" + _VALUE, re.I)),
    ("cash_value", re.compile(
        r"\bcash\s*[:=](?=\s*(?:[A-Za-z_][\w.]*\()?-?[$]?\d)", re.I)),
    # A list, a mapping, a count or a constructor: the shapes a book takes.
    ("positions", re.compile(
        r"\b(?:open\s+)?positions?\s*[:=](?=\s*(?:[-\d\[{(]|[A-Za-z_][\w.]*\())", re.I)),
    # Anchored on a number, so "equity markets: lower" is a headline and
    # `"equity": 5539.73` is the book. The bare word is far too common in
    # financial copy to refuse on its own.
    ("labelled_figure", re.compile(
        r"\b(?:equity|buying power|maintenance excess|friction spent"
        r"|trades today|starting cash)\s*[:=]\s*-?[$]?\d", re.I)),
    # "shares" and "size" are deliberately absent: "Tesla shares: 3% lower" is a
    # headline, and a filter that refuses it disables the layer it protects.
    ("quantity", re.compile(r"\b(?:qty|quantity|contracts|position_size)\s*[:=]\s*-?\d", re.I)),
    ("limit_price", re.compile(r"\blimit[\s_]?price\s*[:=]", re.I)),
    ("pnl", re.compile(r"\b(?:day|realis|unrealis)\w*\s*(?:pn ?l|p&l)\b", re.I)),
    # An OCC option symbol. TSLA260918C00360000 can only have come from a chain
    # snapshot or an order, never from a headline.
    ("occ_symbol", re.compile(r"\b[A-Z]{1,6}\d{6}[CP]\d{8}\b")),
]
ACCOUNT_PATTERN_NAMES = tuple(name for name, _ in _PATTERN_TABLE)
ACCOUNT_PATTERNS = [pattern for _, pattern in _PATTERN_TABLE]


def redact(text: str, secrets: Iterable[str] = ()) -> str:
    """Remove anything that must not be published.

    Free-tier prompts are used for training, so this is a boundary rather than a
    precaution.

    ``secrets`` are exact strings scrubbed in addition to the patterns. Patterns
    only catch credentials with a recognisable shape, and an Alpaca secret or a
    Supabase service key has none; passing the configured values makes the
    guarantee hold for them too, whatever they look like.
    """
    for secret in secrets:
        if secret and len(secret) >= MIN_SECRET_LEN:
            text = text.replace(secret, "[REDACTED]")
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def _account_probe(text: str) -> str:
    # Matched against a normalised copy. The patterns were written for the
    # `repr()` shape -- `cash=5539.73` -- and JSON is what this codebase
    # actually serialises account state in: the account endpoint, the Postgres
    # mirror rows, the checkpoint, and the context dict `_agent_read` hands to
    # the panel. `"cash": 5539.73` slipped through because the closing quote
    # sits between the key and the colon, and `open_positions` carries an
    # underscore where the pattern wanted a word boundary. So the single most
    # likely accidental leak -- a caller passing account state as an object --
    # was the one shape the guard could not see.
    #
    # Quotes and underscores are removed rather than added to every pattern:
    # one normalisation is checkable, ten near-identical regexes are not. It
    # widens nothing, because every pattern still requires its own separator
    # immediately after the keyword.
    return text.replace("_", " ").replace('"', "").replace("'", "")


def leaks_account_state(text: str) -> str:
    """The first account-state match in ``text``, or ``""``.

    A hit means a caller built a prompt out of something it should not have,
    which is a defect to fix and not a condition to route around. The matched
    text is returned for the caller's tests; **nothing may log it**. A log line
    gets :func:`leak_report`'s pattern name and an eight-hex hash instead.
    """
    probe = _account_probe(text)
    for pattern in ACCOUNT_PATTERNS:
        found = pattern.search(probe)
        if found is not None:
            return found.group(0)
    return ""


def leak_report(text: str) -> str:
    """``"<pattern name>:<8 hex of the match's sha256>"``, or ``""``.

    What the refusal log and :attr:`OpenRouterClient.refusals` carry. The matched
    figure is account state, and a log line that names it publishes the thing the
    refusal exists to keep private.
    """
    if not leaks_account_state(text):
        return ""
    probe = _account_probe(text)
    for name, pattern in _PATTERN_TABLE:
        found = pattern.search(probe)
        if found is not None:
            digest = hashlib.sha256(found.group(0).encode("utf-8", "replace")).hexdigest()
            return f"{name}:{digest[:8]}"
    return ""


def extract_json(content: str) -> dict | None:
    """Pull a JSON object out of a model response.

    Free models frequently ignore a structured-output request and return prose
    with JSON embedded, so the first well-formed object is extracted rather than
    the response being rejected outright. Measured 2026-09-08, three of the four
    free models that answered wrapped their object in a `````json`` fence and
    one returned it bare. Returns ``None`` when there is none, which the caller
    treats as a failed attempt.

    The rules live in :mod:`tbot.llm.parse`: only *top-level* spans are
    candidates, braces inside JSON strings do not count, a span that fails to
    parse is skipped whole and never searched inside, ``<think>`` blocks are
    removed first, a duplicate key, ``NaN`` and ``Infinity`` are rejected, and two
    different objects in one reply are ``None`` rather than "the first wins".
    """
    return extract_json_object(content)


def _tokens(value: object) -> int:
    """A usage count, or 0 when the provider sent something unreadable.

    Zero is the existing convention for an absent ``usage`` block on the OLD path,
    and it is stated here rather than hidden: the count feeds only the old
    ledger's token tally. The pinned path uses :func:`_count`, which keeps
    "unknown" as ``None`` so the spend ledger books the reservation instead.
    """
    try:
        return max(int(value or 0), 0)
    except (TypeError, ValueError):
        return 0


def usage_count(value: object) -> int | None:
    """A non-negative integer count, or ``None`` when it is absent or unreadable."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and (value != value or value in (float("inf"), float("-inf"))):
        return None
    return int(value) if value >= 0 else None


def usd_to_micro(value: object) -> int | None:
    """The provider's reported cost in whole micro-dollars, rounded UP, or ``None``."""
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None
    try:
        dollars = Decimal(str(value))
    except InvalidOperation:
        return None
    if not dollars.is_finite() or dollars < 0:
        return None
    return int((dollars * 1_000_000).to_integral_value(rounding="ROUND_CEILING"))


def _content_text(content: object) -> str:
    """``message.content`` as text. It may be a list of parts, and the router
    called ``.strip()`` on that list and raised."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(part["text"] for part in content
                       if isinstance(part, dict) and isinstance(part.get("text"), str))
    return ""


def _parse_body(payload: object) -> tuple[int, str, int, int]:
    """A 200 body as ``(status, content, prompt_tokens, completion_tokens)``.

    May raise on a shape it does not know; the caller turns that into status 0.
    """
    if not isinstance(payload, dict):
        raise TypeError(f"body is a {type(payload).__name__}")
    if "error" in payload:
        error = payload["error"]
        if not isinstance(error, dict):
            return 400, str(error), 0, 0
        message = str(error.get("message", ""))
        meta = error.get("metadata") or {}
        if not isinstance(meta, dict):
            meta = {}
        # The account-wide and per-model 429s are told apart by the body, and
        # the distinguishing words live in ``metadata.raw`` rather than in
        # ``message``, which reads "Provider returned error" for both.
        detail = " ".join(str(v) for v in meta.values() if isinstance(v, str))
        headers = meta.get("headers")
        if isinstance(headers, dict):
            reset = {k.lower(): v for k, v in headers.items()}.get("x-ratelimit-reset")
            if reset is not None:
                detail = f"{detail} X-RateLimit-Reset: {reset}"
        try:
            code = int(error.get("code", 400))
        except (TypeError, ValueError):
            code = 0
        return code, f"{message} {detail}".strip(), 0, 0

    choices = payload.get("choices") or []
    if not isinstance(choices, list):
        raise TypeError(f"choices is a {type(choices).__name__}")
    message = choices[0].get("message") if choices else None
    content = _content_text(message.get("content")) if isinstance(message, dict) else ""
    usage = payload.get("usage") or {}
    if not isinstance(usage, dict):
        usage = {}
    return (200, content, _tokens(usage.get("prompt_tokens")),
            _tokens(usage.get("completion_tokens")))


# ------------------------------------------------------------ the new request
class ReplyStatus(StrEnum):
    """What a pinned-model call came to. Only ``OK`` carries an answer."""

    OK = "OK"
    REVIEW = "REVIEW"
    """The model answered and the answer cannot be used: empty, cut by length,
    ended by anything but ``stop``, or carrying tool calls. Booked, never retried,
    never repaired."""
    SERVED_MODEL_MISMATCH = "SERVED_MODEL_MISMATCH"
    REFUSED = "REFUSED"
    PROMPT_REFUSED = "PROMPT_REFUSED"
    HTTP_ERROR = "HTTP_ERROR"
    TRANSPORT = "TRANSPORT"
    TIMEOUT = "TIMEOUT"
    TOO_LARGE = "TOO_LARGE"


@dataclass(frozen=True, slots=True)
class ChatRequest:
    """One question to a pinned chat model: rules in a system message, data in a
    user message, and a hard cap on the reply.

    ``model`` is a :class:`~tbot.llm.pinned.PinnedModel`, so a free ``ModelSpec``
    cannot be passed. ``max_out_tokens`` has no default and must be positive: the
    reservation is made on the cap that is sent, never on an estimate of the reply.
    """

    model: PinnedModel
    use: Use
    call_key: str
    system: str
    user: str
    max_out_tokens: int
    prompt_version: str = ""
    attempt: int = 1
    reasoning: str = "off"
    temperature: float = 0.0

    def __post_init__(self) -> None:
        if not isinstance(self.model, PinnedModel):
            raise TypeError("ChatRequest.model must be a PinnedModel, not "
                            f"{type(self.model).__name__}")
        if self.model.route is not Route.CHAT:
            raise ValueError(f"{self.model.model_id} is not a chat model")
        if (isinstance(self.max_out_tokens, bool) or not isinstance(self.max_out_tokens, int)
                or self.max_out_tokens <= 0):
            raise ValueError("a request needs a positive max_out_tokens: an uncapped "
                             "answer is up to 131,072 tokens")
        if self.use is Use.LEGACY:
            raise ValueError("a pinned request is never the legacy use")


@dataclass(frozen=True, slots=True)
class ChatReply:
    """The outcome of a pinned-model call.

    ``model_id`` is always the id that was **requested**. ``served_model`` and
    ``served_provider`` are what the reply said, ``None`` when it said nothing --
    never the requested id written into the served column, which would make a
    silent provider swap invisible. ``content`` is empty unless ``status`` is OK.
    """

    status: ReplyStatus
    model_id: str
    call_key: str
    content: str = ""
    review: str = ""
    detail: str = ""
    refusal: Refusal | None = None
    http_status: int | None = None
    finish_reason: str | None = None
    served_model: str | None = None
    served_provider: str | None = None
    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    reasoning_tokens: int | None = None
    cached_tokens: int | None = None
    reported_micro_usd: int | None = None
    latency_ms: int | None = None
    late: bool = False

    @property
    def is_answer(self) -> bool:
        return self.status is ReplyStatus.OK


@dataclass
class OpenRouterClient:
    """A minimal, non-streaming OpenRouter chat client.

    ``gate`` is REQUIRED, positional or keyword, with no default: every request is
    admitted by it twice and settled by it afterwards. Production constructs this
    class at two places only -- ``app._build_agents`` with
    :class:`~tbot.llm.gate.DenyAll`, so the old in-bot layer cannot send, and the
    sidecar with :class:`~tbot.llm.gate.LiveGate` -- and a test that fails to find
    any other construction in ``src`` fails the build.
    """

    api_key: str = field(repr=False)
    gate: EgressGate
    timeout_s: float = 10.0
    """Ten seconds of wall clock, measured rather than chosen.

    The four free models that returned a usable verdict on 2026-09-08 answered
    in 1.9s, 3.5s, 5.6s and 6.7s. The two that answered outside that took 60s
    and 167s, inside a loop with a 60-second budget, so a generous timeout does
    not buy an answer -- it buys a missed cycle.

    Enforced against the clock rather than by ``httpx``, whose read timeout
    restarts on every byte and is therefore no bound at all against a provider
    that pads the wait. See :class:`~tbot.llm.egress.Egress`.
    """

    max_tokens: int = 800
    """The OLD path's completion budget, enough for the thinking and not only the
    verdict. The pinned path never uses it: every :class:`ChatRequest` carries its
    own cap."""

    secrets: tuple[str, ...] = field(default=(), repr=False)
    """Exact credential values to scrub from every prompt, whatever their shape."""

    refusals: list[str] = field(default_factory=list)
    """Prompts refused for carrying account state, newest last, capped at 20, each
    as the pattern's name and an eight-hex hash -- never the matched figure.

    Nothing outside this module reads it. The count an operator sees is
    ``AgentPanel.refusals`` (``prompt_refusals`` on /api/router), whose identical
    check runs first on the unredacted prompt, so this second check is a backstop
    that production traffic should never reach. The ERROR log line is its visible
    trace."""

    _client: httpx.Client | None = field(default=None, repr=False)
    _egress: Egress | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.gate is None:
            raise TypeError("OpenRouterClient needs a gate; there is no default")
        if self._client is None:
            self._client = httpx.Client(timeout=self.timeout_s)
        self._egress = Egress(self.gate, self.api_key, client=self._client,
                              timeout_s=self.timeout_s)

    def close(self) -> None:
        """Abandoned requests are not waited for. The bot is shutting down and
        a model's answer is the last thing worth blocking on."""
        if self._egress is not None:
            self._egress.close()
        if self._client is not None:
            self._client.close()

    def _refuse_account_state(self, texts: Iterable[str]) -> str:
        for text in texts:
            label = leak_report(text)
            if label:
                log.error("refusing to send a prompt containing account state "
                          "(pattern %s). Every prompt is public; this is a caller defect.",
                          label)
                self.refusals.append(label)
                del self.refusals[:-20]
                return label
        return ""

    # ------------------------------------------------------------ the old path
    def call(self, model: ModelSpec, prompt: str, *, need_json: bool = True,
             timeout_s: float | None = None) -> tuple[int, str, int, int]:
        """Return ``(status, content, prompt_tokens, completion_tokens)``.

        The OLD free-model path, kept for the router. It goes through the same gate
        and the same socket as everything else, with :attr:`Use.LEGACY`, which the
        live gate refuses outright and the in-bot client's ``DenyAll`` refuses too.
        Never raises. A transport failure is reported as status 0 so the router
        treats it as transient rather than as a provider verdict; a gate refusal is
        ``(NOT_SENT, "gate: <REASON>", 0, 0)``: nothing is sent, nothing is spent,
        and the rotation stops instead of finding the same refusal on the next
        model.

        Two statuses are the router's own: ``NOT_SENT`` when the request never left
        the process, and ``NO_VERDICT`` when ``need_json`` is set and a 200 holds
        prose with no JSON object in it.

        ``timeout_s`` is the router's *remaining stage budget*, and it can only
        shorten this request, never lengthen it. Without it the stage overruns
        by up to one full timeout: measured live, a 15-second budget ran 22.8
        seconds because the final attempt started at 14.9s.
        """
        text = redact(prompt, self.secrets)
        label = self._refuse_account_state([text])
        if label:
            return 0, f"refused: prompt contains account state ({label})", 0, 0

        body: dict = {
            "model": model.model_id,
            "messages": [{"role": "user", "content": text}],
            "max_tokens": self.max_tokens,
            "stream": False,
            # Refuse to be silently upgraded to a paid model by a fallback.
            "max_price": {"prompt": 0, "completion": 0} if model.free else None,
        }
        if need_json and model.supports_json:
            body["response_format"] = {"type": "json_object"}
        body = {k: v for k, v in body.items() if v is not None}

        budget = self.timeout_s if timeout_s is None else min(self.timeout_s, timeout_s)
        if budget <= 0:
            return 0, "no time left in the stage budget", 0, 0

        request = EgressRequest(
            route=Route.CHAT, model_id=model.model_id, use=Use.LEGACY, call_key="",
            body=body, est_prompt_tokens=estimate_tokens(text),
            max_out_tokens=self.max_tokens,
            prompt_sha256=hashlib.sha256(text.encode("utf-8", "replace")).hexdigest(),
            prompt_chars=len(text), free=model.free,
            rate_in_micro=round(model.cost_per_million_input * 1_000_000),
            rate_out_micro=round(model.cost_per_million_output * 1_000_000),
            reasoning="n/a", temperature=None)
        result = self._egress.execute(request, self._parse_legacy,
                                      reply_cap=CHAT_REPLY_CAP, budget_s=budget)
        return self._legacy_tuple(result, need_json)

    @staticmethod
    def _parse_legacy(raw: RawReply) -> Parsed:
        """The old reading of a 200: the router's 4-tuple, plus what the gate books."""
        try:
            payload = json.loads(raw.body)
        except ValueError:
            return Parsed(SettleInfo(Disposition.SETTLED, http_status=200,
                                     outcome="UNPARSEABLE"),
                          (0, "unparseable response body", 0, 0))
        try:
            status, content, pt, ct = _parse_body(payload)
        except (AttributeError, KeyError, TypeError, ValueError, IndexError) as exc:
            # "Never raises" did raise: a string ``error``, a list body, a choice
            # without ``message``. The exception left the router before the
            # booking, so the request went unrecorded and the same model led every
            # later rotation. Status 0: we could not tell.
            return Parsed(SettleInfo(Disposition.SETTLED, http_status=200,
                                     outcome="MALFORMED"),
                          (0, f"malformed response body: {type(exc).__name__}", 0, 0))
        if status != 200:
            verdict = classify_http(Route.CHAT, status, content, {}, hours.wall_now())
            return Parsed(SettleInfo(verdict.disposition, http_status=status,
                                     outcome=f"HTTP_{status}", effect=verdict.effect,
                                     retry_until=verdict.retry_until),
                          (status, content, 0, 0))
        return Parsed(SettleInfo(Disposition.SETTLED, http_status=200, outcome="OK",
                                 prompt_tokens=pt, completion_tokens=ct),
                      (200, content, pt, ct))

    @staticmethod
    def _legacy_tuple(result: EgressResult, need_json: bool) -> tuple[int, str, int, int]:
        kind = result.kind
        if kind is Kind.REFUSED:
            return NOT_SENT, f"gate: {result.refusal}", 0, 0
        if kind is Kind.CANCELLED:
            # Still queued behind abandoned slow requests: it never left the
            # process. Reported as a timeout, it was booked against the 50-a-day
            # allowance and blamed on the model -- 12 booked for 4 sent in the
            # audit probe.
            return NOT_SENT, result.detail or "not sent: llm pool saturated", 0, 0
        if kind is Kind.DEADLINE:
            return 0, result.detail, 0, 0
        if kind in (Kind.NOT_SENT, Kind.TRANSPORT):
            return 0, result.detail, 0, 0
        raw = result.raw
        if kind is Kind.TOO_LARGE:
            return 0, "reply larger than the byte cap", 0, 0
        if kind is Kind.HTTP_ERROR and isinstance(result.value, tuple):
            return result.value            # an error object inside a 200 body
        if kind is Kind.HTTP_ERROR and raw is not None and raw.status is not None:
            # The provider's own reset time rides on the error response. It is
            # carried in the text because the tuple is the router's contract; the
            # router reads it with `observed_reset`. Without it every daily 429
            # blocked until UTC midnight whatever the provider's window.
            text = raw.text[:500]
            reset = raw.headers.get("x-ratelimit-reset")
            if reset:
                text = f"{text} X-RateLimit-Reset: {reset}"
            return raw.status, text, 0, 0
        status, content, pt, ct = result.value  # type: ignore[misc]
        if status == 200 and need_json and content.strip() and extract_json(content) is None:
            # A refusal or prose, not a verdict. As a plain 200 it made the
            # refusing model the proven, fastest one, so it led every rotation and
            # every triage came back REVIEW while the layer looked live.
            return NO_VERDICT, content, pt, ct
        return status, content, pt, ct

    def as_callable(self, *, need_json: bool = True) -> Callable:
        """The router's ``call``. The ``timeout_s`` parameter is part of the
        contract: the router inspects for it and hands over what is left of the
        stage budget when it is there."""
        def call(model: ModelSpec, prompt: str, timeout_s: float | None = None):
            return self.call(model, prompt, need_json=need_json, timeout_s=timeout_s)
        # Carried so the dashboard's model card can say whether this layer can send
        # at all: a client built with DenyAll answers every request NOT_SENT, and a
        # card that said "enabled, available" for it would be a stale-looking-fine lie.
        call.gate = self.gate                                     # type: ignore[attr-defined]
        return call

    # ------------------------------------------------------------ the new path
    def send(self, request: ChatRequest) -> ChatReply:
        """Ask a pinned model one question. Never raises.

        The body is fixed by this method, not by the caller: reasoning OFF as an
        explicit field, temperature 0, ``max_tokens`` the request's cap, a JSON
        object, and ``provider: {"data_collection": "deny"}``. Anything but a
        ``stop`` finish is REVIEW; a reply carrying tool calls is REVIEW; a served
        model other than the pin is ``SERVED_MODEL_MISMATCH``. None of these is
        retried or repaired.
        """
        model = request.model
        system = redact(request.system, self.secrets)
        user = redact(request.user, self.secrets)
        label = self._refuse_account_state([system, user])
        if label:
            return ChatReply(ReplyStatus.PROMPT_REFUSED, model.model_id, request.call_key,
                             detail=label)
        body: dict = {
            "model": model.model_id,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "max_tokens": request.max_out_tokens,
            "stream": False,
            "temperature": request.temperature,
            "response_format": {"type": "json_object"},
            "reasoning": {"enabled": request.reasoning != "off"},
            "provider": {"data_collection": "deny"},
        }
        combined = f"{system}\n\x1e\n{user}"
        egress_request = EgressRequest(
            route=Route.CHAT, model_id=model.model_id, use=request.use,
            call_key=request.call_key, body=body,
            est_prompt_tokens=estimate_tokens(system) + estimate_tokens(user) + 8,
            max_out_tokens=request.max_out_tokens,
            prompt_sha256=hashlib.sha256(combined.encode("utf-8", "replace")).hexdigest(),
            prompt_chars=len(combined), prompt_version=request.prompt_version,
            attempt=request.attempt, free=False,
            rate_in_micro=model.rate_in_micro_per_mtok,
            rate_out_micro=model.rate_out_micro_per_mtok,
            reasoning=request.reasoning, temperature=request.temperature)

        def parse(raw: RawReply) -> Parsed:
            return self._parse_chat(raw, model, request)

        result = self._egress.execute(egress_request, parse, reply_cap=CHAT_REPLY_CAP)
        return self._reply(result, model, request)

    @staticmethod
    def _parse_chat(raw: RawReply, model: PinnedModel, request: ChatRequest) -> Parsed:
        """A 200 body as a :class:`ChatReply` and a settlement. Never raises."""
        key, mid = request.call_key, model.model_id

        def settled(status: ReplyStatus, outcome: str, seen: dict, digest: dict,
                    *, review: str = "", content: str = "", detail: str = "") -> Parsed:
            reply = ChatReply(status, mid, key, content=content, review=review,
                              detail=detail, http_status=200, **seen)
            return Parsed(SettleInfo(Disposition.SETTLED, http_status=200, outcome=outcome,
                                     **seen, **digest), reply)

        try:
            payload = json.loads(raw.body)
        except ValueError:
            return settled(ReplyStatus.REVIEW, "REVIEW_NOT_JSON", {}, {}, review="NOT_JSON")
        if not isinstance(payload, dict):
            return settled(ReplyStatus.REVIEW, "REVIEW_NOT_JSON", {}, {}, review="NOT_JSON")
        if "error" in payload:
            try:
                code, message, _, _ = _parse_body(payload)
            except (AttributeError, KeyError, TypeError, ValueError, IndexError):
                return settled(ReplyStatus.REVIEW, "REVIEW_MALFORMED", {}, {},
                               review="MALFORMED")
            verdict = classify_http(Route.CHAT, code or 500, message, {}, hours.wall_now())
            return Parsed(
                SettleInfo(verdict.disposition, http_status=code or 500,
                           outcome=f"HTTP_{code}", effect=verdict.effect,
                           retry_until=verdict.retry_until),
                ChatReply(ReplyStatus.HTTP_ERROR, mid, key, http_status=code,
                          detail=message[:200]))

        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        details = usage.get("completion_tokens_details")
        prompt_details = usage.get("prompt_tokens_details")
        provider = payload.get("provider")
        seen: dict = {
            "served_model": payload["model"] if isinstance(payload.get("model"), str) else None,
            "served_provider": provider if isinstance(provider, str) else None,
            "prompt_tokens": usage_count(usage.get("prompt_tokens")),
            "completion_tokens": usage_count(usage.get("completion_tokens")),
            "reasoning_tokens": (usage_count(details.get("reasoning_tokens"))
                                 if isinstance(details, dict) else None),
            "cached_tokens": (usage_count(prompt_details.get("cached_tokens"))
                              if isinstance(prompt_details, dict) else None),
            "reported_micro_usd": usd_to_micro(usage.get("cost")),
            "finish_reason": None,
        }
        choices = payload.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices else None
        message = choice.get("message") if isinstance(choice, dict) else None
        if not isinstance(choice, dict) or not isinstance(message, dict):
            return settled(ReplyStatus.REVIEW, "REVIEW_NO_CHOICE", seen, {}, review="NO_CHOICE")
        finish = choice.get("finish_reason")
        seen["finish_reason"] = finish if isinstance(finish, str) else None
        content = _content_text(message.get("content"))
        digest = {"reply_sha256": hashlib.sha256(content.encode("utf-8", "replace")).hexdigest(),
                  "reply_chars": len(content)}

        served = seen["served_model"]
        if served is not None and served not in model.served_ids:
            return settled(ReplyStatus.SERVED_MODEL_MISMATCH, "SERVED_MODEL_MISMATCH", seen,
                           digest, detail=f"asked for {mid}, served {served[:80]}")
        if message.get("tool_calls"):
            return settled(ReplyStatus.REVIEW, "REVIEW_TOOL_CALLS", seen, digest,
                           review="TOOL_CALLS")
        if seen["finish_reason"] != "stop":
            why = ("LENGTH" if seen["finish_reason"] == "length"
                   else f"FINISH_{(seen['finish_reason'] or 'NONE').upper()}")
            return settled(ReplyStatus.REVIEW, f"REVIEW_{why}", seen, digest, review=why)
        if not content.strip():
            return settled(ReplyStatus.REVIEW, "REVIEW_EMPTY", seen, digest, review="EMPTY")
        return settled(ReplyStatus.OK, "OK", seen, digest, content=content)

    @staticmethod
    def _reply(result: EgressResult, model: PinnedModel, request: ChatRequest) -> ChatReply:
        mid, key = model.model_id, request.call_key
        kind = result.kind
        if kind is Kind.REFUSED:
            return ChatReply(ReplyStatus.REFUSED, mid, key, refusal=result.refusal,
                             detail=result.detail)
        if isinstance(result.value, ChatReply):
            reply = result.value
            info = result.info
            if info is not None:
                reply = replace(reply, latency_ms=info.latency_ms, late=info.late)
            return reply
        info = result.info
        latency = info.latency_ms if info else None
        if kind is Kind.HTTP_ERROR and result.raw is not None:
            return ChatReply(ReplyStatus.HTTP_ERROR, mid, key, http_status=result.raw.status,
                             detail=result.raw.text[:200], latency_ms=latency,
                             late=bool(info and info.late))
        if kind is Kind.TOO_LARGE:
            return ChatReply(ReplyStatus.TOO_LARGE, mid, key, http_status=200,
                             latency_ms=latency, late=bool(info and info.late))
        if kind is Kind.DEADLINE:
            return ChatReply(ReplyStatus.TIMEOUT, mid, key, detail=result.detail)
        return ChatReply(ReplyStatus.TRANSPORT, mid, key, detail=result.detail[:200],
                         latency_ms=latency)
