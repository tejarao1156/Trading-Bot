"""OpenRouter client and the deterministic fallback.

Kept deliberately small. The router decides *which* model; this only knows how
to talk to one, and how to give up.

Two rules the research made non-negotiable:

* **Never stream.** A mid-stream failure arrives as HTTP 200 with an error
  marker inside the body, which complicates retry accounting for no benefit on a
  200-token answer.
* **Treat every prompt as public.** Free endpoints generally require the
  "may train on prompts" setting, so nothing goes into one that would be harmful
  to publish. A redaction pass runs before every call.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass

import httpx

from tbot.llm.router import ModelSpec

__all__ = ["SECRET_PATTERNS", "OpenRouterClient", "extract_json", "redact"]

_ENDPOINT = "https://openrouter.ai/api/v1/chat/completions"

# Anything matching these never reaches a provider that may train on it.
SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"),           # OpenAI-style keys
    re.compile(r"\bPK[A-Z0-9]{16,}"),                  # Alpaca key ids
    re.compile(r"\beyJ[A-Za-z0-9_\-]{20,}\.[A-Za-z0-9_\-]{10,}"),   # JWTs
    re.compile(r"postgres(?:ql)?://[^\s]+"),           # connection strings
    re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"),        # email addresses
]


def redact(text: str) -> str:
    """Remove anything that must not be published.

    Free-tier prompts are used for training, so this is a hard boundary rather
    than a precaution.
    """
    for pattern in SECRET_PATTERNS:
        text = pattern.sub("[REDACTED]", text)
    return text


def extract_json(content: str) -> dict | None:
    """Pull a JSON object out of a model response.

    Free models frequently ignore a structured-output request and return prose
    with JSON embedded, so the first well-formed object is extracted rather than
    the response being rejected outright. Returns ``None`` when there is none,
    which the caller treats as a failed attempt.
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
    timeout_s: float = 25.0
    max_tokens: int = 300
    referer: str = "https://github.com/tejarao1156/Trading-Bot"
    title: str = "TSLA-PaperBot"
    _client: httpx.Client | None = None

    def __post_init__(self) -> None:
        if self._client is None:
            self._client = httpx.Client(timeout=self.timeout_s)

    def close(self) -> None:
        if self._client is not None:
            self._client.close()

    def call(self, model: ModelSpec, prompt: str,
             *, need_json: bool = True) -> tuple[int, str, int, int]:
        """Return ``(status, content, prompt_tokens, completion_tokens)``.

        Never raises. A transport failure is reported as status 0 so the router
        treats it as transient rather than as a provider verdict.
        """
        body: dict = {
            "model": model.model_id,
            "messages": [{"role": "user", "content": redact(prompt)}],
            "max_tokens": self.max_tokens,
            "stream": False,
            # Refuse to be silently upgraded to a paid model by a fallback.
            "max_price": {"prompt": 0, "completion": 0} if model.free else None,
        }
        if need_json and model.supports_json:
            body["response_format"] = {"type": "json_object"}
        body = {k: v for k, v in body.items() if v is not None}

        try:
            resp = self._client.post(
                _ENDPOINT,
                headers={
                    "Authorization": f"Bearer {self.api_key}",
                    "HTTP-Referer": self.referer,
                    "X-Title": self.title,
                },
                json=body,
            )
        except httpx.HTTPError as exc:
            return 0, f"{type(exc).__name__}: {exc}", 0, 0

        if resp.status_code != 200:
            return resp.status_code, resp.text[:500], 0, 0

        try:
            payload = resp.json()
        except ValueError:
            return 0, "unparseable response body", 0, 0

        if "error" in payload:
            message = str(payload["error"].get("message", ""))
            return payload["error"].get("code", 400), message, 0, 0

        choices = payload.get("choices") or []
        content = choices[0]["message"]["content"] if choices else ""
        usage = payload.get("usage") or {}
        return (
            200,
            content or "",
            int(usage.get("prompt_tokens") or 0),
            int(usage.get("completion_tokens") or 0),
        )

    def as_callable(self, *, need_json: bool = True) -> Callable:
        def call(model: ModelSpec, prompt: str):
            return self.call(model, prompt, need_json=need_json)
        return call
