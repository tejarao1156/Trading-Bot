"""The shape and size of a prompt, enforced before it can cost anything.

Three mistakes this owns (E-062, E-064, E-065), each reproduced on this
repository's own data:

* **One giant headline inflated the prompt.** A cluster can have 246 members and
  a title 498 characters long; a 50,000-character title gave a 50,751-character
  prompt. Every item is clipped to ``max_chars`` at a word boundary, or dropped
  when it has none: never cut in the middle of a word.
* **The same headline arrived six times.** A syndicated story is 132 rows for 13
  headlines. Items are deduplicated on a normalised hash before they count.
* **The rules came after the data.** Static text first lets a provider's prompt
  cache help and keeps an instruction from being the last thing a headline can
  overwrite. The rules go in the system message and the fenced data in the user
  message.

Whole items are dropped from the tail until the conservative token estimate fits;
if not even one item fits, the answer is ``PROMPT_OVER_BUDGET`` and nothing is
sent. Control characters, bidirectional and zero-width characters, newlines and
markup are removed by the *sanitiser* that builds the items; this module enforces
shape and size only.

The estimate is conservative on purpose. No tokenizer is available offline, so it
is the larger of bytes/3 and a count that charges a digit or symbol run one token
per character: an identifier or a figure can tokenise near one token a character,
and plain bytes/3 would let such a prompt run sixty percent over its cap.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Sequence
from dataclasses import dataclass

from tbot.llm.gate import Refusal

__all__ = ["FENCE_CLOSE", "FENCE_OPEN", "PromptParts", "assemble", "estimate_tokens"]

FENCE_OPEN = "<<<DATA"
FENCE_CLOSE = "DATA>>>"

_RUN = re.compile(r"[0-9]+|[^\w\s]+")
_SPACE = re.compile(r"\s")
_WORDS = re.compile(r"\W+")


def estimate_tokens(text: str) -> int:
    """A conservative token count: never below bytes/3, and one token per digit or
    symbol character."""
    if not text:
        return 0
    by_bytes = -(-len(text.encode("utf-8")) // 3)
    run_chars = sum(len(m.group(0)) for m in _RUN.finditer(text))
    rest = len(_RUN.sub("", text).encode("utf-8"))
    return max(by_bytes, run_chars + -(-rest // 3))


@dataclass(frozen=True, slots=True)
class PromptParts:
    """A shaped prompt: rules first, then the fenced data."""

    rules: str
    data: str
    items: tuple[str, ...]
    est_tokens: int
    dropped_duplicates: int = 0
    clipped: int = 0
    dropped_unclippable: int = 0
    dropped_fence: int = 0
    dropped_over_cap: int = 0
    refusal: Refusal | None = None

    @property
    def text(self) -> str:
        """The prompt as one string, static rules first."""
        return f"{self.rules}\n\n{self.data}" if self.data else self.rules

    @property
    def ok(self) -> bool:
        return self.refusal is None


def _clip(item: str, max_chars: int) -> str | None:
    """``item`` cut to at most ``max_chars`` at a word boundary, or ``None`` when
    its first ``max_chars`` characters hold no boundary (one unbroken token)."""
    if len(item) <= max_chars:
        return item
    if _SPACE.match(item[max_chars]):
        return item[:max_chars].rstrip() or None
    head = item[:max_chars]
    cut = max((m.start() for m in _SPACE.finditer(head)), default=-1)
    return head[:cut].rstrip() or None if cut > 0 else None


def _render(items: Sequence[str]) -> str:
    if not items:
        return ""
    return "\n".join([FENCE_OPEN, *(f"- {i}" for i in items), FENCE_CLOSE])


def assemble(static_rules: str, dynamic_items: Sequence[str], *, max_items: int = 6,
             max_chars: int = 160, token_cap: int) -> PromptParts:
    """Shape a prompt. ``token_cap`` is the whole prompt's estimated-token ceiling."""
    seen: set[str] = set()
    kept: list[str] = []
    duplicates = clipped = unclippable = fenced = 0
    for raw in dynamic_items:
        item = str(raw).strip()
        if not item:
            continue
        if FENCE_OPEN in item or FENCE_CLOSE in item:
            fenced += 1
            continue
        digest = hashlib.sha1(
            _WORDS.sub(" ", item.casefold()).strip().encode("utf-8", "replace")).hexdigest()
        if digest in seen:
            duplicates += 1
            continue
        seen.add(digest)
        cut = _clip(item, max_chars)
        if cut is None:
            unclippable += 1
            continue
        if cut != item:
            clipped += 1
        kept.append(cut)
        if len(kept) >= max_items:
            break

    candidates = len(kept)
    dropped_cap = 0
    while kept and estimate_tokens(f"{static_rules}\n\n{_render(kept)}") > token_cap:
        kept.pop()
        dropped_cap += 1
    refusal = None
    if (candidates and not kept) or estimate_tokens(static_rules) > token_cap:
        refusal = Refusal.PROMPT_OVER_BUDGET
    data = _render(kept)
    return PromptParts(
        rules=static_rules, data=data, items=tuple(kept),
        est_tokens=estimate_tokens(f"{static_rules}\n\n{data}" if data else static_rules),
        dropped_duplicates=duplicates, clipped=clipped, dropped_unclippable=unclippable,
        dropped_fence=fenced, dropped_over_cap=dropped_cap, refusal=refusal)
