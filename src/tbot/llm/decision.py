"""The decision-model client: typed questions in, typed answers or REVIEW out.

``typesafe/jev-1.13`` answers a question as a typed choice or a yes/no probability
rather than as text, which fits the model boundary (CLAUDE.md section 3) better
than a chat model does: there is no free-text field in a reply at all, so there is
no rationale to store and no sentence in which "buy the 400C" could be written.

What this module is for, and what it is not:

* It sends through :class:`~tbot.llm.egress.Egress` and so through the same gate as
  the chat client: hours, plan, pin, breaker, reservation, kill file, owner check
  and identity rule. ``gate`` is REQUIRED, with no default.
* **Everything that is not a fully valid answer is REVIEW, with a reason.** A
  choice that is not among the declared options, a missing key in ``answers``, a
  probability that is not finite, outside [0, 1], keyed outside the options or
  summing more than 0.05 from 1, a confidence outside [0, 1], a probabilities
  *list* (its shape is unverified) -- each is REVIEW and none is a neutral default.
  An HTTP 401, 402, 404, 422, 429, 529 or 5xx, a timeout and a transport failure are
  REVIEW too, each with its own reason, and none is retried here.
* **The numbers a model emits are hypotheses, recorded and never read.**
  ``DecisionAnswer.claimed_probabilities`` and ``claimed_confidence`` exist here and
  nowhere else, no function in ``tbot.llm`` turns them into anything but the
  validated value they hold, and no trading module can import them
  (``tests/test_model_layer_import_boundary.py``). They are never an input to a
  size, a price or a limit.
* **A route that fails is paused, not worked around.** A 404 on the path pauses the
  route for the market date as ``ROUTE_NOT_FOUND`` and any other 4xx but 401, 402
  and 429 as ``ROUTE_REJECTED``. Nothing here tries the other path, or another body
  shape, after a refusal.
* Every string that leaves -- the state, each instruction, each option description --
  goes through ``redact`` and the account-state check, and an account-state hit
  REFUSES the whole request (never scrubs it). Choice options come from a closed
  vocabulary, so a contract or a price cannot be smuggled in as an option name.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from enum import StrEnum
from types import MappingProxyType

import httpx

from tbot.agents.schemas import Conviction, Direction, Subject, YesNo
from tbot.llm import hours
from tbot.llm.budget import USE_SPECS
from tbot.llm.client import leak_report, redact, usage_count, usd_to_micro
from tbot.llm.egress import (
    DECISION_REPLY_CAP,
    Egress,
    EgressResult,
    Kind,
    Parsed,
    RawReply,
    classify_http,
)
from tbot.llm.gate import Disposition, EgressGate, EgressRequest, Refusal, SettleInfo
from tbot.llm.hours import Use
from tbot.llm.pinned import PinnedModel, Route
from tbot.llm.prompt_shape import estimate_tokens

__all__ = [
    "VOCABULARY",
    "Choice",
    "DecisionAnswer",
    "DecisionClient",
    "DecisionReply",
    "DecisionRequest",
    "DecisionStatus",
    "Noul",
    "Question",
    "ReviewReason",
    "Score",
]

log = logging.getLogger(__name__)

# ===================================================================== NOT VERIFIED
# Each constant in this block is a fact about the provider's wire format. Those
# marked "probe" were observed once, on 4 Oct 2026, through the operator's own key
# and a public prompt; the rest were read from documentation and never called. Any
# change in the provider is a change HERE, in one place, and a test pins the block.
TYPE_CHOICE = "choice"      # probe: lowercase literal
TYPE_NOUL = "noul"          # probe: lowercase literal
TYPE_SCORE = "score"        # docs only. NOT supported: a Score question is REVIEW.
REPLY_ANSWERS_KEY = "answers"    # probe: a map keyed by the caller's question keys
REPLY_MODEL_KEY = "model"        # probe: the DATED id, which is the served-id pin
REPLY_USAGE_KEYS = ("input_tokens", "output_tokens", "cost")   # probe; cost is USD
CHOICE_FIELDS = ("choice", "probabilities", "confidence")      # probe: probabilities is a map
NOUL_FIELD = "noul"              # probe: a bare number from 0 to 1
# The alpha path is selectable only by the host-only key `llm_decision_path`, is
# never called by default and is never a fallback: its body shape was not verified.
# ====================================================================================

PROBABILITY_SUM_TOLERANCE = 0.05
MAX_QUESTIONS = 8
MAX_OPTIONS = 8
MAX_INSTRUCTION_CHARS = 300
MAX_DESCRIPTION_CHARS = 160
MAX_STATE_CHARS = 4000
_KEY = re.compile(r"[a-z][a-z0-9_]{0,39}")

VOCABULARY: frozenset[str] = frozenset(
    {d.value for d in Direction if d is not Direction.REVIEW}
    | {c.value for c in Conviction if c is not Conviction.NONE}
    | {s.value for s in Subject if s is not Subject.REVIEW}
    | {y.value for y in YesNo})
"""The only option names a Choice may carry: the Direction, Conviction, Subject and
YesNo words. Free options would let a contract or a price travel as an "option"."""


class ReviewReason(StrEnum):
    HTTP_401 = "HTTP_401"
    HTTP_402 = "HTTP_402"
    HTTP_404 = "HTTP_404"
    HTTP_422 = "HTTP_422"
    HTTP_429 = "HTTP_429"
    HTTP_529 = "HTTP_529"
    HTTP_5XX = "HTTP_5XX"
    HTTP_4XX = "HTTP_4XX"
    """Any other 4xx. Added beside the closed list because a 400 or a 403 must not
    be mislabelled as one of the named statuses; it pauses the route."""
    TIMEOUT = "TIMEOUT"
    TRANSPORT = "TRANSPORT"
    NOT_JSON = "NOT_JSON"
    TOO_LARGE = "TOO_LARGE"
    MISSING_ANSWER = "MISSING_ANSWER"
    CHOICE_OUTSIDE_OPTIONS = "CHOICE_OUTSIDE_OPTIONS"
    BAD_PROBABILITY = "BAD_PROBABILITY"
    BAD_CONFIDENCE = "BAD_CONFIDENCE"
    SERVED_MODEL_MISMATCH = "SERVED_MODEL_MISMATCH"
    UNSUPPORTED_QUESTION = "UNSUPPORTED_QUESTION"


class DecisionStatus(StrEnum):
    ANSWERED = "ANSWERED"
    REVIEW = "REVIEW"
    REFUSED = "REFUSED"
    """The gate (or this client) refused to send: nothing left the machine."""


def _plain(text: object, limit: int, what: str) -> str:
    if not isinstance(text, str):
        raise ValueError(f"{what} must be text")
    if len(text) > limit:
        raise ValueError(f"{what} is {len(text)} characters; the limit is {limit}")
    return text


@dataclass(frozen=True, slots=True)
class Choice:
    """Which one of these options. ``options`` maps a vocabulary word to a short
    description of when it applies."""

    instructions: str
    options: Mapping[str, str]

    def __post_init__(self) -> None:
        _plain(self.instructions, MAX_INSTRUCTION_CHARS, "instructions")
        if not isinstance(self.options, Mapping) or not 2 <= len(self.options) <= MAX_OPTIONS:
            raise ValueError(f"a Choice needs 2 to {MAX_OPTIONS} options")
        for name, description in self.options.items():
            if name not in VOCABULARY:
                raise ValueError(
                    f"option {str(name)[:40]!r} is outside the closed vocabulary; a "
                    "contract or a price must not travel as an option name")
            _plain(description, MAX_DESCRIPTION_CHARS, f"description of {name}")


@dataclass(frozen=True, slots=True)
class Noul:
    """A yes/no probability from 0 to 1."""

    instructions: str
    true_description: str = ""
    false_description: str = ""

    def __post_init__(self) -> None:
        _plain(self.instructions, MAX_INSTRUCTION_CHARS, "instructions")
        _plain(self.true_description, MAX_DESCRIPTION_CHARS, "true_description")
        _plain(self.false_description, MAX_DESCRIPTION_CHARS, "false_description")


@dataclass(frozen=True, slots=True)
class Score:
    """A position on an ordered rubric. Its wire shape is unverified, so a request
    carrying one is REVIEW (``UNSUPPORTED_QUESTION``) and nothing is sent."""

    instructions: str
    levels: tuple[str, ...] = ()


Question = Choice | Noul | Score


@dataclass(frozen=True, slots=True)
class DecisionRequest:
    """One set of typed questions about one compact state string."""

    model: PinnedModel
    use: Use
    call_key: str
    state: str
    questions: Mapping[str, Question]
    prompt_version: str = ""
    attempt: int = 1

    def __post_init__(self) -> None:
        if not isinstance(self.model, PinnedModel):
            raise TypeError("DecisionRequest.model must be a PinnedModel")
        if self.model.route is not Route.DECISION:
            raise ValueError(f"{self.model.model_id} is not a decision model")
        if self.use is Use.LEGACY:
            raise ValueError("a pinned request is never the legacy use")
        # A sanitised STRING, built by the caller. An object or a list would let a
        # structure the sanitiser never saw through.
        _plain(self.state, MAX_STATE_CHARS, "state")
        if not isinstance(self.questions, Mapping) or not 1 <= len(self.questions) <= MAX_QUESTIONS:
            raise ValueError(f"a request needs 1 to {MAX_QUESTIONS} questions")
        for key in self.questions:
            if not isinstance(key, str) or not _KEY.fullmatch(key):
                raise ValueError(f"question key {str(key)[:40]!r} is not a short identifier")


@dataclass(frozen=True, slots=True)
class DecisionAnswer:
    """One answered question. **The only place a model-emitted number lives.**

    Every ``claimed_*`` field is the model's own hypothesis, validated as finite
    and in range and then only RECORDED. Nothing reads one to size, price, limit or
    gate anything, and a test fails the build if a trading module can import this
    class.
    """

    key: str
    kind: str
    choice: str | None = None
    claimed_probabilities: Mapping[str, float] | None = None
    claimed_confidence: float | None = None
    claimed_noul: float | None = None



@dataclass(frozen=True, slots=True)
class DecisionReply:
    status: DecisionStatus
    model_id: str
    """Always the id that was REQUESTED."""
    call_key: str
    answers: Mapping[str, DecisionAnswer] = field(default_factory=lambda: MappingProxyType({}))
    review: ReviewReason | None = None
    refusal: Refusal | None = None
    detail: str = ""
    http_status: int | None = None
    served_model: str | None = None
    served_provider: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    reported_micro_usd: int | None = None
    latency_ms: int | None = None
    late: bool = False

    @property
    def is_answer(self) -> bool:
        return self.status is DecisionStatus.ANSWERED


def _number(value: object) -> float | None:
    """A finite real number, or ``None``. ``True`` is not 1 and ``"0.5"`` is not 0.5."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) else None


def _in_unit(value: object) -> float | None:
    number = _number(value)
    return number if number is not None and 0.0 <= number <= 1.0 else None


def _status_reason(status: int) -> ReviewReason:
    named = {401: ReviewReason.HTTP_401, 402: ReviewReason.HTTP_402,
             404: ReviewReason.HTTP_404, 422: ReviewReason.HTTP_422,
             429: ReviewReason.HTTP_429, 529: ReviewReason.HTTP_529}
    if status in named:
        return named[status]
    return ReviewReason.HTTP_5XX if status >= 500 else ReviewReason.HTTP_4XX


def _check_choice(key: str, question: Choice, raw: object
                  ) -> DecisionAnswer | ReviewReason:
    if not isinstance(raw, dict):
        return ReviewReason.MISSING_ANSWER
    choice = raw.get("choice")
    if not isinstance(choice, str) or choice not in question.options:
        return ReviewReason.CHOICE_OUTSIDE_OPTIONS
    probabilities = raw.get("probabilities")
    # The shape is unverified beyond one probe: a MAP is accepted, a list is not.
    if not isinstance(probabilities, dict) or not probabilities:
        return ReviewReason.BAD_PROBABILITY
    checked: dict[str, float] = {}
    for option, value in probabilities.items():
        number = _in_unit(value)
        if option not in question.options or number is None:
            return ReviewReason.BAD_PROBABILITY
        checked[option] = number
    if abs(sum(checked.values()) - 1.0) > PROBABILITY_SUM_TOLERANCE:
        return ReviewReason.BAD_PROBABILITY
    confidence = _in_unit(raw.get("confidence"))
    if confidence is None:
        return ReviewReason.BAD_CONFIDENCE
    return DecisionAnswer(key, TYPE_CHOICE, choice=choice,
                          claimed_probabilities=MappingProxyType(checked),
                          claimed_confidence=confidence)


def _check_noul(key: str, raw: object) -> DecisionAnswer | ReviewReason:
    if not isinstance(raw, dict):
        return ReviewReason.MISSING_ANSWER
    value = _in_unit(raw.get(NOUL_FIELD))
    if value is None:
        return ReviewReason.BAD_PROBABILITY
    return DecisionAnswer(key, TYPE_NOUL, claimed_noul=value)


@dataclass
class DecisionClient:
    """Sends typed questions to a pinned decision model, through a gate."""

    api_key: str = field(repr=False)
    gate: EgressGate
    timeout_s: float = 30.0
    path: str = "v1_systemone"
    secrets: tuple[str, ...] = field(default=(), repr=False)
    refusals: list[str] = field(default_factory=list)
    """Requests refused for carrying account state: a pattern name and an eight-hex
    hash, never the matched text."""

    _client: httpx.Client | None = field(default=None, repr=False)
    _egress: Egress | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.gate is None:
            raise TypeError("DecisionClient needs a gate; there is no default")
        if self._client is None:
            self._client = httpx.Client(timeout=self.timeout_s)
        self._egress = Egress(self.gate, self.api_key, client=self._client,
                              timeout_s=self.timeout_s)

    def close(self) -> None:
        if self._egress is not None:
            self._egress.close()
        if self._client is not None:
            self._client.close()

    # ------------------------------------------------------------------ build
    def _body(self, request: DecisionRequest) -> tuple[dict | None, str]:
        """The exact JSON body, or ``(None, label)`` when a string carries account
        state. Every string is redacted first; an account-state hit REFUSES."""
        def clean(text: str) -> str:
            return redact(text, self.secrets)

        state = clean(request.state)
        questions: dict[str, dict] = {}
        strings = [state]
        for key, question in request.questions.items():
            if isinstance(question, Choice):
                criteria = {name: clean(desc) for name, desc in question.options.items()}
                entry = {"type": TYPE_CHOICE, "instructions": clean(question.instructions),
                         "criteria": criteria}
                strings.extend(criteria.values())
            else:
                assert isinstance(question, Noul)
                entry = {"type": TYPE_NOUL, "instructions": clean(question.instructions)}
                if question.true_description or question.false_description:
                    entry["criteria"] = {"true": clean(question.true_description),
                                         "false": clean(question.false_description)}
                    strings.extend(entry["criteria"].values())
            strings.append(entry["instructions"])
            questions[key] = entry
        for text in strings:
            label = leak_report(text)
            if label:
                return None, label
        model_name = request.model.request_model or request.model.model_id
        return {"model": model_name, "state": state, "questions": questions}, ""

    # ------------------------------------------------------------------- send
    def send(self, request: DecisionRequest) -> DecisionReply:
        """Ask the questions. Never raises; nothing is retried or repaired."""
        model = request.model
        mid, key = model.model_id, request.call_key
        if any(not isinstance(q, (Choice, Noul)) for q in request.questions.values()):
            return DecisionReply(DecisionStatus.REVIEW, mid, key,
                                 review=ReviewReason.UNSUPPORTED_QUESTION,
                                 detail="only Choice and Noul questions are supported")
        for question in request.questions.values():
            if isinstance(question, Choice) and set(question.options) - VOCABULARY:
                return DecisionReply(DecisionStatus.REFUSED, mid, key,
                                     refusal=Refusal.BODY_KEY_NOT_ALLOWED,
                                     detail="a Choice option is outside the vocabulary")
        body, label = self._body(request)
        if body is None:
            log.error(
                "refusing to send a decision containing account state (pattern %s). "
                "Every prompt is public; this is a caller defect.", label)
            self.refusals.append(label)
            del self.refusals[:-20]
            return DecisionReply(DecisionStatus.REFUSED, mid, key, detail=label)
        text = json.dumps(body, separators=(",", ":"))
        out_cap = USE_SPECS[request.use].out_cap(Route.DECISION)
        egress_request = EgressRequest(
            route=Route.DECISION, model_id=mid, use=request.use, call_key=key, body=body,
            est_prompt_tokens=estimate_tokens(text), max_out_tokens=out_cap,
            prompt_sha256=hashlib.sha256(text.encode("utf-8", "replace")).hexdigest(),
            prompt_chars=len(text), prompt_version=request.prompt_version,
            attempt=request.attempt, free=False,
            rate_in_micro=model.rate_in_micro_per_mtok,
            rate_out_micro=model.rate_out_micro_per_mtok, reasoning=model.reasoning,
            temperature=None, decision_path=self.path)

        def parse(raw: RawReply) -> Parsed:
            return self._parse(raw, request)

        result = self._egress.execute(egress_request, parse, reply_cap=DECISION_REPLY_CAP)
        return self._reply(result, request)

    # ------------------------------------------------------------------ parse
    @staticmethod
    def _parse(raw: RawReply, request: DecisionRequest) -> Parsed:
        """A 200 body as a DecisionReply and a settlement. Never raises.

        The settlement is SETTLED even when the answer is REVIEW: the provider
        billed the call whatever we made of it.
        """
        model = request.model
        mid, key = model.model_id, request.call_key
        digest = {"reply_sha256": hashlib.sha256(raw.body).hexdigest(),
                  "reply_chars": len(raw.body)}

        def settled(status: DecisionStatus, outcome: str, seen: dict, *,
                    review: ReviewReason | None = None, detail: str = "",
                    answers: Mapping[str, DecisionAnswer] | None = None) -> Parsed:
            reply = DecisionReply(
                status, mid, key, answers=answers or MappingProxyType({}), review=review,
                detail=detail, http_status=200, served_model=seen.get("served_model"),
                served_provider=seen.get("served_provider"),
                input_tokens=seen.get("input_tokens"), output_tokens=seen.get("output_tokens"),
                reported_micro_usd=seen.get("reported_micro_usd"))
            return Parsed(SettleInfo(
                Disposition.SETTLED, http_status=200, outcome=outcome,
                served_model=seen.get("served_model"),
                served_provider=seen.get("served_provider"),
                prompt_tokens=seen.get("input_tokens"),
                completion_tokens=seen.get("output_tokens"),
                reported_micro_usd=seen.get("reported_micro_usd"), **digest), reply)

        def review(reason: ReviewReason, seen: dict, detail: str = "") -> Parsed:
            return settled(DecisionStatus.REVIEW, f"REVIEW_{reason}", seen, review=reason,
                           detail=detail)

        try:
            payload = json.loads(raw.body)
        except ValueError:
            return review(ReviewReason.NOT_JSON, {})
        if not isinstance(payload, dict):
            return review(ReviewReason.NOT_JSON, {})
        if "error" in payload:
            error = payload["error"]
            code = error.get("code") if isinstance(error, dict) else None
            status = code if isinstance(code, int) and not isinstance(code, bool) else 500
            message = str(error.get("message", "")) if isinstance(error, dict) else str(error)
            verdict = classify_http(Route.DECISION, status, message, {}, hours.wall_now())
            return Parsed(
                SettleInfo(verdict.disposition, http_status=status, outcome=f"HTTP_{status}",
                           effect=verdict.effect, retry_until=verdict.retry_until),
                DecisionReply(DecisionStatus.REVIEW, mid, key, review=_status_reason(status),
                              http_status=status, detail=message[:200]))

        usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
        served = payload.get(REPLY_MODEL_KEY)
        provider = payload.get("provider")
        seen: dict = {
            "served_model": served if isinstance(served, str) else None,
            "served_provider": provider if isinstance(provider, str) else None,
            "input_tokens": usage_count(usage.get("input_tokens")),
            "output_tokens": usage_count(usage.get("output_tokens")),
            "reported_micro_usd": usd_to_micro(usage.get("cost")),
        }
        if seen["served_model"] is not None and seen["served_model"] not in model.served_ids:
            return review(ReviewReason.SERVED_MODEL_MISMATCH, seen,
                          f"asked for {mid}, served {seen['served_model'][:80]}")
        answers_raw = payload.get(REPLY_ANSWERS_KEY)
        if not isinstance(answers_raw, dict):
            return review(ReviewReason.MISSING_ANSWER, seen)
        answers: dict[str, DecisionAnswer] = {}
        for qkey, question in request.questions.items():
            if qkey not in answers_raw:
                return review(ReviewReason.MISSING_ANSWER, seen, qkey)
            checked = (_check_choice(qkey, question, answers_raw[qkey])
                       if isinstance(question, Choice)
                       else _check_noul(qkey, answers_raw[qkey]))
            if isinstance(checked, ReviewReason):
                return review(checked, seen, qkey)
            answers[qkey] = checked
        return settled(DecisionStatus.ANSWERED, "OK", seen,
                       answers=MappingProxyType(answers))

    @staticmethod
    def _reply(result: EgressResult, request: DecisionRequest) -> DecisionReply:
        mid, key = request.model.model_id, request.call_key
        kind, info = result.kind, result.info
        latency = info.latency_ms if info else None
        late = bool(info and info.late)
        if kind is Kind.REFUSED:
            return DecisionReply(DecisionStatus.REFUSED, mid, key, refusal=result.refusal,
                                 detail=result.detail)
        if isinstance(result.value, DecisionReply):
            return replace(result.value, latency_ms=latency, late=late)
        if kind is Kind.HTTP_ERROR and result.raw is not None and result.raw.status is not None:
            return DecisionReply(DecisionStatus.REVIEW, mid, key,
                                 review=_status_reason(result.raw.status),
                                 http_status=result.raw.status, latency_ms=latency, late=late)
        if kind is Kind.TOO_LARGE:
            return DecisionReply(DecisionStatus.REVIEW, mid, key,
                                 review=ReviewReason.TOO_LARGE, http_status=200,
                                 latency_ms=latency, late=late)
        if kind is Kind.DEADLINE:
            return DecisionReply(DecisionStatus.REVIEW, mid, key, review=ReviewReason.TIMEOUT,
                                 detail=result.detail)
        if kind is Kind.CANCELLED:
            return DecisionReply(DecisionStatus.REFUSED, mid, key, detail=result.detail)
        return DecisionReply(DecisionStatus.REVIEW, mid, key, review=ReviewReason.TRANSPORT,
                             detail=result.detail[:200], latency_ms=latency)

