"""The scan for server strings that reach the page's markup without `esc()` (P3-1, W3-PAGE, 21 Nov 2026).

`tests/test_dashboard_render.py::test_no_server_authored_string_reaches_innerhtml_unescaped` was a list of field
NAMES, and a list of names cannot see a name it does not hold. It missed `#accnotes` (the variable is `x`), the
`whyList` values (the whole `${why}` fragment was skipped), `#lab`'s `book` and `sig`, the Features `since`, the
days table's `day`, a health `status` inside a class attribute and the cycle table's `level`.

This is that scan, made stricter in four ways. The class-wide guard is not here: it is
`tests/test_a_server_string_reached_the_page_as_markup.py`, which draws the real page with a hostile prefix on every
string leaf and does not look at names at all. This scan is the cheap check that runs without node.

1. A `${}` is skipped as `textContent` only when `textContent=` comes BEFORE it on the line and `innerHTML` does
   not. The old scan skipped a whole line that held the word anywhere.
2. The `${why}` fragment of a `whyList` call is no longer skipped without a look: `whyList` draws each value as
   markup (the CALLER escapes), so every `["label", value]` pair is checked.
3. A name that is only a property read (`x.book`) is flagged. A bare local of the same name (`day`, `level`) is a
   number in several places on this page, which is why these names are not in the whole-word list.
4. A `.map(x=>...${x}...)` over a list of strings (`notes`, `errors`) is flagged: the variable `x` is on no list.
"""
from __future__ import annotations

import re

UNTRUSTED_FIELDS = (
    "headline", "event_class", "band", "action", "blockers[0]",
    "needs", "why", "label", "reason", "detail", "venue",
    "name", "kind", "note", "occ_symbol", "rule_code", "line",
    "warning", "lapse", "source", "order_id", "signal", "plain",
    "state", "evidence_strength", "evidence_confidence", "evidence_reason",
    "overfit_risk", "overfit_confidence", "overfit_reason",
    "conflict_check", "conflict_confidence", "conflict_reason",
    "magnitude_check", "magnitude_confidence", "magnitude_reason",
    # STRATEGY-DATA-MAXIMAL-CAPTURE (13 Nov 2026): the free text and the words each strategy now records at
    # decision time, drawn by featureReadoutHtml.
    "od_why", "mr_reason", "carried_by", "chart_momentum", "chart_extension", "chart_just_crossed", "gamma_regime",
)
"""Whole-word names, matched anywhere in a `${}` expression. (`gap` is left out on purpose: the page has three
numeric locals of that name, and the served key is `lapse`.)"""

UNTRUSTED_PROPERTIES = (
    "book", "scheduled_at", "side", "agreement", "strategy", "right", "current_value", "proposed_value",
    "old_value", "new_value", "measured_target", "since", "day", "level", "status", "notes", "verdict",
)
"""Names that are flagged only as a PROPERTY read (`x.book`). A property that is only COMPARED with a string
(`x.side==="buy"?"BUY":"SELL"`) is not a read that reaches the markup and is removed first (:func:`strip_calls`'s
neighbour, `_COMPARISON`). Counts such as `independent_n` are not listed: they are numbers on every panel that draws
them, and the proposal rows that draw them escape them anyway (`tests/test_p3_page_escaping.py`)."""

UNTRUSTED_COLLECTIONS = ("notes", "errors", "reasons", "warnings", "lines", "failures")
"""A `.map(x=>...${x}...)` over one of these draws each element as markup unless it is escaped."""

NUMBER_HELPERS = (
    "etStamp", "etTime", "signed", "money", "Number", "pmLegs", "pmEntry", "pmProof", "postExitTraceText",
    "pmUsd", "durText", "ago", "pct", "chR", "n", "k",
    # They map a verdict word to a CSS class or a label from a fixed table: the word is looked up, never drawn.
    "verdictTag", "llmBadgeClass", "llmBadgeText", "drBadgeClass", "drBadgeText",
)
"""Helpers that return a number, a time, a fixed word, or markup they escaped themselves."""

_COMPARISON = re.compile(r"""\.\w+\s*(?:===?|!==?)\s*(?:"[^"]*"|'[^']*')""")
_EXPR = re.compile(r"\$\{([^}]{0,80})\}")
_ESCAPED = re.compile(r"\besc(?:OrDash)?\(")
_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')


def without_comments(src: str) -> str:
    """The script with `//` line comments removed (the same rule as `test_dashboard_render._without_comments`)."""
    return "\n".join(re.sub(r"//.*$", "", line) for line in src.splitlines())


def strip_calls(expr: str, names: tuple[str, ...] = NUMBER_HELPERS) -> str:
    """`expr` with every balanced `name(...)` call of the named helpers replaced by `0`."""
    pattern = re.compile(r"(?<![\w.])(?:" + "|".join(names) + r")\(")
    while True:
        m = pattern.search(expr)
        if not m:
            return expr
        depth, i = 1, m.end()
        while i < len(expr) and depth:
            depth += {"(": 1, ")": -1}.get(expr[i], 0)
            i += 1
        expr = expr[:m.start()] + "0" + expr[i:]


def unescaped_whylist_values(code: str) -> list[str]:
    """Every `["label", value]` pair of a `whyList([...])` call whose value is a bare property read.

    A value passes when it contains `esc(`, is `null`, is a bare local, or has no property read left once the
    helpers that return numbers or already-escaped markup are removed."""
    bad: list[str] = []
    for block in re.finditer(r"whyList\(\[(.*?)\n\s*\]\)", code, re.S):
        for chunk in re.split(r'(?m)^\s*\[\s*"', block.group(1))[1:]:
            label, _, rest = chunk.partition('",')
            value = re.sub(r"\],?\s*$", "", rest.strip())
            if _ESCAPED.search(value) or value.strip() == "null":
                continue
            left = _STRING.sub("", strip_calls(value))
            if re.search(r"\b[A-Za-z_]\w*\.[A-Za-z_]\w*", left):
                bad.append(f"{label}: {' '.join(value.split())[:70]}")
    return bad


def unescaped_server_strings(script: str) -> list[str]:
    """The template expressions of `script` that draw a server-authored string without `esc()`."""
    code = without_comments(script)
    bad = [f"whyList value {v}" for v in unescaped_whylist_values(code)]
    for line in code.splitlines():
        mapped = re.search(r"\b(\w+)\.map\(\(?\s*(\w+)\s*\)?\s*=>", line)
        for m in _EXPR.finditer(line):
            expr = m.group(1)
            before = line[:m.start()]
            if re.search(r"textContent\s*\+?=", before) and "innerHTML" not in before:
                continue                   # a string assigned to textContent is never parsed as markup
            if _ESCAPED.search(expr) or re.search(r"\.toFixed\([^)]*\)\s*$", expr):
                continue
            if expr.strip() == "why" and "whyList" in code:
                continue                   # a whyList fragment; its values are checked above
            if mapped and mapped.group(1) in UNTRUSTED_COLLECTIONS and expr.strip() == mapped.group(2):
                bad.append(expr.strip())
                continue
            named = any(re.search(rf"\b{re.escape(field)}\b", expr) for field in UNTRUSTED_FIELDS)
            read = _COMPARISON.sub("0", strip_calls(expr))
            if named or any(re.search(rf"\.{re.escape(prop)}\b", read) for prop in UNTRUSTED_PROPERTIES):
                bad.append(expr.strip())
    return bad
