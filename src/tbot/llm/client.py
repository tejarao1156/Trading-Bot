"""OpenRouter client and the deterministic fallback.

Kept deliberately small. The router decides *which* model; this only knows how
to talk to one, and how to give up.

Three rules the research and the live run made non-negotiable:

* **Never stream.** A mid-stream failure arrives as HTTP 200 with an error
  marker inside the body, which complicates retry accounting for no benefit on a
  200-token answer.
* **Treat every prompt as public.** Free endpoints generally require the
  "may train on prompts" setting, so nothing goes into one that would be harmful
  to publish. A redaction pass runs before every call, and a prompt carrying
  account state is **refused**, not redacted -- see :func:`leaks_account_state`.
* **Leave room for hidden reasoning.** Measured 2026-09-08: at ``max_tokens=300``
  two free models returned ``content: null`` with ``finish_reason: "length"``,
  having spent the entire budget on reasoning tokens the API bills as completion
  and never shows. The verdict itself is under 80 tokens; the budget has to
  cover the thinking in front of it.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from dataclasses import dataclass, field

import httpx

from tbot.llm.router import ModelSpec

__all__ = [
    "ACCOUNT_PATTERNS",
    "SECRET_PATTERNS",
    "OpenRouterClient",
    "extract_json",
    "leaks_account_state",
    "redact",
]

log = logging.getLogger(__name__)

_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"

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
ACCOUNT_PATTERNS = [
    re.compile(r"\baccount\s+(?:value|balance|equity|number|state)\b", re.I),
    re.compile(r"\bbuying\s+power\b", re.I),
    re.compile(r"\bnet\s+liquidation\b", re.I),
    re.compile(r"\bportfolio\s+value\b", re.I),
    re.compile(r"\bcash\s*[:=]", re.I),
    re.compile(r"\b(?:open\s+)?positions?\s*[:=]", re.I),
    # Anchored on a number, so "equity markets: lower" is a headline and
    # `"equity": 5539.73` is the book. The bare word is far too common in
    # financial copy to refuse on its own.
    re.compile(r"\b(?:equity|buying power|maintenance excess|friction spent"
               r"|trades today|starting cash)\s*[:=]\s*-?[$]?\d", re.I),
    # "shares" and "size" are deliberately absent: "Tesla shares: 3% lower" is a
    # headline, and a filter that refuses it disables the layer it protects.
    re.compile(r"\b(?:qty|quantity|contracts|position_size)\s*[:=]\s*-?\d", re.I),
    re.compile(r"\blimit[\s_]?price\s*[:=]", re.I),
    re.compile(r"\b(?:day|realis|unrealis)\w*\s*(?:pn ?l|p&l)\b", re.I),
    # An OCC option symbol. TSLA260918C00360000 can only have come from a chain
    # snapshot or an order, never from a headline.
    re.compile(r"\b[A-Z]{1,6}\d{6}[CP]\d{8}\b"),
]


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
        if secret and len(secret) >= 8:
            text = text.replace(secret, "[REDACTED]")
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def leaks_account_state(text: str) -> str:
    """The first account-state match in ``text``, or ``""``.

    Returns the offending match rather than a bool so the log names what was
    caught. A hit means a caller built a prompt out of something it should not
    have, which is a defect to fix and not a condition to route around.
    """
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
    probe = text.replace("_", " ").replace('"', "").replace("'", "")
    for pattern in ACCOUNT_PATTERNS:
        found = pattern.search(probe)
        if found is not None:
            return found.group(0)
    return ""


def extract_json(content: str) -> dict | None:
    """Pull a JSON object out of a model response.

    Free models frequently ignore a structured-output request and return prose
    with JSON embedded, so the first well-formed object is extracted rather than
    the response being rejected outright. Measured 2026-09-08, three of the four
    free models that answered wrapped their object in a `````json`` fence and
    one returned it bare. Returns ``None`` when there is none, which the caller
    treats as a failed attempt.
    """
    content = content.strip()
    try:
        parsed = json.loads(content)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        pass
    start = content.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(content)):
            if content[i] == "{":
                depth += 1
            elif content[i] == "}":
                depth -= 1
                if depth == 0:
                    try:
                        parsed = json.loads(content[start : i + 1])
                        if isinstance(parsed, dict):
                            return parsed
                    except ValueError:
                        break
        start = content.find("{", start + 1)
    return None


@dataclass
class OpenRouterClient:
    """A minimal, non-streaming OpenRouter client."""

    api_key: str
    timeout_s: float = 10.0
    """Ten seconds of wall clock, measured rather than chosen.

    The four free models that returned a usable verdict on 2026-09-08 answered
    in 1.9s, 3.5s, 5.6s and 6.7s. The two that answered outside that took 60s
    and 167s, inside a loop with a 60-second budget, so a generous timeout does
    not buy an answer -- it buys a missed cycle.

    Enforced against the clock rather than by ``httpx``, whose read timeout
    restarts on every byte and is therefore no bound at all against a provider
    that pads the wait. See :meth:`call`.
    """

    max_tokens: int = 800
    """Enough for the thinking, not only the verdict. See the module docstring."""

    referer: str = "https://github.com/tejarao1156/Trading-Bot"
    title: str = "TSLA-PaperBot"
    secrets: tuple[str, ...] = ()
    """Exact credential values to scrub from every prompt, whatever their shape."""

    refusals: list[str] = field(default_factory=list)
    """Prompts refused for carrying account state, newest last. Read by the
    dashboard so a caller's defect is visible rather than silently degraded."""

    _client: httpx.Client | None = None
    _pool: ThreadPoolExecutor | None = None

    def __post_init__(self) -> None:
        if self._client is None:
            self._client = httpx.Client(timeout=self.timeout_s)
        if self._pool is None:
            # Four, because a request abandoned at the stage deadline keeps
            # running: measured, one held a connection for 167 seconds. Four
            # covers the rotation's attempts without letting a bad afternoon
            # accumulate threads.
            self._pool = ThreadPoolExecutor(max_workers=4,
                                            thread_name_prefix="llm")

    def close(self) -> None:
        """Abandoned requests are not waited for. The bot is shutting down and
        a model's answer is the last thing worth blocking on."""
        if self._pool is not None:
            self._pool.shutdown(wait=False, cancel_futures=True)
        if self._client is not None:
            self._client.close()

    def call(self, model: ModelSpec, prompt: str, *, need_json: bool = True,
             timeout_s: float | None = None) -> tuple[int, str, int, int]:
        """Return ``(status, content, prompt_tokens, completion_tokens)``.

        Never raises. A transport failure is reported as status 0 so the router
        treats it as transient rather than as a provider verdict, and so is a
        refusal: nothing is sent, nothing is spent, and the rotation moves on to
        find the same refusal on the next model before degrading.

        ``timeout_s`` is the router's *remaining stage budget*, and it can only
        shorten this request, never lengthen it. Without it the stage overruns
        by up to one full timeout: measured live, a 15-second budget ran 22.8
        seconds because the final attempt started at 14.9s.
        """
        text = redact(prompt, self.secrets)
        leak = leaks_account_state(text)
        if leak:
            log.error("refusing to send a prompt containing account state (%r). "
                      "Every prompt is public; this is a caller defect.", leak)
            self.refusals.append(leak)
            del self.refusals[:-20]
            return 0, f"refused: prompt contains account state ({leak})", 0, 0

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

        # A wall clock, not an HTTP timeout. httpx's read timeout is per read,
        # so it restarts every time a byte arrives, and OpenRouter sends
        # keep-alive padding while a model thinks. Measured on the wired path:
        # a request with a 10-second read timeout ran for 92 seconds, and a
        # stage with a 15-second budget ran for 103. The request itself cannot
        # be interrupted, so it is left to finish into a thread nobody reads
        # while the caller gets its answer back on time. The pool is bounded, so
        # a run of slow answers cannot grow threads without limit -- it queues,
        # and a queued request times out here like any other.
        future = self._pool.submit(self._post, body, budget)
        try:
            return future.result(timeout=budget)
        except FuturesTimeout:
            future.cancel()
            return 0, f"stage deadline: no answer within {budget:.1f}s", 0, 0

    def _post(self, body: dict, budget: float) -> tuple[int, str, int, int]:
        """The blocking half. Never raises; the future's reader may be gone."""
        try:
            resp = self._client.post(
                _ENDPOINT,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "HTTP-Referer": self.referer,
                    "X-Title": self.title,
                },
                json=body,
                timeout=budget,
            )
        except Exception as exc:
            return 0, f"{type(exc).__name__}: {exc}", 0, 0

        if resp.status_code != 200:
            return resp.status_code, resp.text[:500], 0, 0

        try:
            payload = resp.json()
        except ValueError:
            return 0, "unparseable response body", 0, 0

        if "error" in payload:
            message = str(payload["error"].get("message", ""))
            meta = payload["error"].get("metadata") or {}
            # The account-wide and per-model 429s are told apart by the body, and
            # the distinguishing words live in ``metadata.raw`` rather than in
            # ``message``, which reads "Provider returned error" for both.
            detail = " ".join(str(v) for v in meta.values() if isinstance(v, str))
            return payload["error"].get("code", 400), f"{message} {detail}".strip(), 0, 0

        choices = payload.get("choices") or []
        content = (choices[0]["message"].get("content") if choices else "") or ""
        usage = payload.get("usage") or {}
        return (
            200,
            content,
            int(usage.get("prompt_tokens") or 0),
            int(usage.get("completion_tokens") or 0),
        )

    def as_callable(self, *, need_json: bool = True) -> Callable:
        """The router's ``call``. The ``timeout_s`` parameter is part of the
        contract: the router inspects for it and hands over what is left of the
        stage budget when it is there."""
        def call(model: ModelSpec, prompt: str, timeout_s: float | None = None):
            return self.call(model, prompt, need_json=need_json, timeout_s=timeout_s)
        return call
