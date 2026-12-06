"""A news feed that nobody could read was one cause of the capability ladder reading L3 for 46 days (CAPABILITY-LEVEL-SRC, F1, 25 Nov 2026).

The ladder reads L3 ("a non-critical source down: half size, ceiling 0.75") when the registry holds
any source that is not HEALTHY and not UNKNOWN (`CapabilityLadder._target`, `group_impaired`). Nothing
asks whether a reader needs that source. `globe_newswire` answered HTTP 403 from 9 Oct 2026 13:43:56 UTC
and never recovered: all 937 L3 rows of `capability_event` since then name it. It was a NECESSARY cause and
not a sufficient one: on 24 Nov the read timeouts of two NHTSA feeds held L3 for all but 0.8% of the session,
so with this feed off and nothing else changed the level reads L4 about a third of the time (35.4% over the 5
sessions 18 to 24 Nov, a hindsight replay in the research brief), not all of it.

Its `robots.txt` cannot be read from this host either (HTTP 403, `server: AkamaiGHost`, "Access Denied"). That is
this repository's own "CANNOT BE CLEARED" standard (`sources.py`, the first-party block): a robots.txt and terms
that are unread are not permission, and "an unknown ships off", as `ir_tesla` does. CLAUDE.md section 8 asks that
a disabled source say why in code; it says that of sources that PROHIBIT automated access, and an unread policy
has not been shown to prohibit anything (the first build of the note said section 8 covers it: it does not). The
bot still sent the feed about 9 requests a day. StockTwits is the precedent (DATA-6,
`tests/test_stocktwits_shipped_enabled_with_no_reason.py`).

What this file pins, and what it does not claim:

* The shipped spec is disabled, says why, and keeps its place in the list. Its note is short, because
  `tbot --status` prints a spec's note on one line.
* A disabled spec is never asked, and the repository's own ladder class reads it UNKNOWN, not impaired:
  with every other source answering, the level is L4. The same path with the spec forced back on and
  answering 403 reads L3, so the test shows the CAUSE and not only a level.
* Nothing else about the level moved: a real impairment of another feed and a dead critical source still
  read L3 and L2.
* L3 changes no order: every buy is one contract, `sized_for_level` floors at one for a level that may open,
  and `long_term` reads no capability level. If any of these stops being true, the entry in CLAUDE.md that
  says "L3 against L4 changes no order" is stale and must be read again.

Every test is named after the mistake it guards.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import pathlib

import httpx
import pytest
import respx

from tbot.app import _register_sources
from tbot.compute.decision import sized_for_level
from tbot.data.fetch import Fetcher
from tbot.data.sources import NEWS_SOURCES, SourceSpec, fetch_news
from tbot.data.webull_chain import SOURCE_NAME as WEBULL_CHAIN_SOURCE_NAME
from tbot.ops.health import CapabilityLadder, Level, SourceRegistry, Status

# Tue 24 Nov 2026, 10:00 ET: inside the session, so no cadence is judged against a shut market.
T0 = dt.datetime(2026, 11, 24, 15, 0, tzinfo=dt.UTC)
ROOT = pathlib.Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _clean():
    from tbot.data.sources import _EMPTY_STREAK, _LAST_ITEMS, _PENDING

    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()
    yield
    for store in (_LAST_ITEMS, _PENDING, _EMPTY_STREAK):
        store.clear()


def _globe() -> SourceSpec:
    return next(s for s in NEWS_SOURCES if s.name == "globe_newswire")


def _rig() -> SourceRegistry:
    """The REAL registry (`_register_sources`), every enabled feed except `globe_newswire` answering, and the
    option chain healthy. So the only source that can differ between two runs is `globe_newswire` itself."""
    registry = SourceRegistry()
    _register_sources(registry)
    healthy = [s.name for s in NEWS_SOURCES if s.enabled and s.name != "globe_newswire"]
    for name in (*healthy, WEBULL_CHAIN_SOURCE_NAME):
        registry.sources[name].record_success(T0, content_ts=T0)
    return registry


def _chain_answers(registry: SourceRegistry, at: dt.datetime) -> None:
    """The chain is read every cycle and judged against a 60 s cadence, so a healthy chain is a chain that
    answered at THIS reading; the feeds' cadences are 24 minutes and longer and need no refresh."""
    registry.sources[WEBULL_CHAIN_SOURCE_NAME].record_success(at, content_ts=at)


def _settle(ladder: CapabilityLadder, cycles: int = 3) -> Level:
    """Run the ladder until it has climbed to where the sources put it (an upgrade needs two readings)."""
    level = ladder.level
    for c in range(cycles):
        at = T0 + dt.timedelta(seconds=60 * c)
        _chain_answers(ladder.registry, at)
        level = ladder.evaluate(at, market_open=True)
    return level


def _poll(registry: SourceRegistry, spec: SourceSpec):
    """One cycle of the real news stage over one spec, the host answering 403 as it has since 9 Oct.
    Returns the respx route, so a caller can say how many requests went out."""
    with respx.mock:
        route = respx.get(spec.url).mock(
            return_value=httpx.Response(403, content=b"Access Denied"))
        fetcher = Fetcher(registry=registry, max_retries=0)
        try:
            fetch_news(fetcher, [spec], now=T0, stage_deadline_s=5.0)
        finally:
            fetcher.close()
    return route


# ------------------------------------------------------------------ the mistake, and its cause
def test_a_dead_news_feed_capped_every_strategy_at_l3_for_seven_weeks():
    """Both halves, so the pin shows the cause and not only a level.

    Half one is the shipped list: the spec is never asked, the ladder class reads it UNKNOWN, it is not in
    the impaired list, and with every other source answering the level is L4 ("all observed sources
    healthy"). Half two puts the SAME spec back on (a copy with ``enabled=True``) over the SAME host
    answer, and the same registry reads L3, "impaired: globe_newswire" -- the 937 rows of 9 Oct to 24 Nov.
    """
    registry = _rig()
    ladder = CapabilityLadder(registry)

    shipped_route = _poll(registry, _globe())
    health = registry.sources["globe_newswire"]
    assert shipped_route.call_count == 0, "the shipped spec was asked"
    assert health.status(T0) is Status.UNKNOWN, health.status(T0)
    assert registry.group_impaired(T0) == [], registry.group_impaired(T0)
    assert _settle(ladder) is Level.L4_FULL, ladder.describe()
    assert ladder.last_reason == "all observed sources healthy", ladder.last_reason

    # The same spec, asked, and answered 403 by the host as it was every day since 9 Oct.
    registry = _rig()
    ladder = CapabilityLadder(registry)
    asked = dataclasses.replace(_globe(), enabled=True)
    route = _poll(registry, asked)
    assert route.call_count == 1
    assert registry.sources["globe_newswire"].status(T0) is Status.DEAD
    assert registry.group_impaired(T0) == ["globe_newswire"]
    assert _settle(ladder) is Level.L3_REDUCED, ladder.describe()
    assert ladder.last_reason == "impaired: globe_newswire", ladder.last_reason


def test_globe_newswire_shipped_enabled_with_no_way_to_read_its_terms():
    """The standard for a host whose robots.txt cannot be read is the first-party block of `sources.py`
    ("CANNOT BE CLEARED": not permission) and the `ir_tesla` precedent ("an unknown ships off"). The spec
    shipped enabled with a note about what the feed carries and nothing about that. The note now says the
    facts, as StockTwits' does."""
    spec = _globe()
    assert spec.enabled is False, "a feed whose robots.txt cannot be read is polled"
    assert spec.note.startswith("DISABLED"), (
        "a disabled source says why in its own note, as stocktwits and google_news do")
    for needle in ("robots.txt", "Akamai", "CANNOT BE CLEARED", "ir_tesla", "403", "9 Oct 2026",
                   "terms", "Re-enable only"):
        assert needle in spec.note, f"the note does not say {needle!r}"


def test_the_note_said_section_8_forbids_a_source_whose_terms_are_unread():
    """CLAUDE.md section 8 says that sources that PROHIBIT automated access are disabled by default with the
    reason stated in code. A host whose robots.txt and terms cannot be read has not been shown to prohibit
    anything. The first build of the note said "CLAUDE.md section 8: a source whose terms cannot be read is
    shipped off", which section 8 does not say. The unread-terms standard is the first-party block and the
    ir_tesla and StockTwits precedents, and the note cites those."""
    note = _globe().note
    assert "section 8" not in note, "the note cites section 8 for a rule section 8 does not state"
    assert "shipped off" not in note
    assert "neither permission nor prohibition" in note


def test_the_note_said_one_dead_feed_held_the_ladder_at_l3_alone():
    """Necessary, not sufficient. All 937 L3 rows since 9 Oct name this feed, but with it off and nothing else
    changed the level reads L4 for 35.4% of the 5 sessions 18 to 24 Nov and for 0.8% of 24 Nov: the NHTSA read
    timeouts hold L3 the rest. The note must not say the feed alone held the ladder."""
    note = _globe().note
    assert "held the capability ladder at L3" not in note
    assert "one cause" in note and "not the only one" in note


def test_the_status_page_printed_a_two_kilobyte_note_on_one_line():
    """`tbot --status` prints each spec's note on one line (`print(f"  {state} {spec.name:<16}{note}")`).
    The first build of this note was 1.9 KB. It keeps every needle in about half of that."""
    note = _globe().note
    assert len(note) <= 1_200, len(note)
    status_src = (ROOT / "src/tbot/app.py").read_text()
    assert 'print(f"  {state} {spec.name:<16}{note}")' in status_src, (
        "the status report no longer prints the note on one line: this test's reason is stale")


def test_a_disabled_globe_newswire_was_still_asked():
    """The one proof that a disabled spec costs the host nothing: `fetch_news` sends no request."""
    spec = _globe()
    with respx.mock:
        route = respx.get(spec.url).mock(return_value=httpx.Response(200, content=b"<rss/>"))
        registry = SourceRegistry()
        fetcher = Fetcher(registry=registry, max_retries=0)
        try:
            fetch_news(fetcher, [spec], now=T0)
        finally:
            fetcher.close()
    assert route.call_count == 0


def test_globe_newswire_kept_its_place_in_the_list():
    """`tests/test_fetch.py` addresses `NEWS_SOURCES` by index (`NEWS_SOURCES[1]` is `yahoo_finance`).
    Disabling must not move a row, and it must not delete the spec: `WIRE_SOURCES`, `SOURCE_RELIABILITY` and
    eleven tests name it, and a stored item of this feed is still scored by them."""
    names = [s.name for s in NEWS_SOURCES]
    assert names.index("globe_newswire") == names.index("pr_newswire") + 1
    assert names.index("inside_evs") == names.index("globe_newswire") + 1
    assert NEWS_SOURCES[1].name == "yahoo_finance"
    from tbot.data.news import SOURCE_RELIABILITY, WIRE_SOURCES

    assert "globe_newswire" in WIRE_SOURCES and SOURCE_RELIABILITY["globe_newswire"] == 0.85


def test_a_disabled_feed_was_dropped_from_the_registry():
    """The other way to make a feed "not impaired" is to leave it out of the registry, and that hides it:
    `/api/health` and the boot lines list every spec. `_register_sources` registers every spec, enabled or
    not (its docstring says why), and the disabled one reads UNKNOWN there."""
    registry = SourceRegistry()
    _register_sources(registry)
    assert "globe_newswire" in registry.sources
    assert registry.sources["globe_newswire"].status(T0) is Status.UNKNOWN
    assert registry.sources["globe_newswire"].critical is False


# ------------------------------------------------------------------ nothing else about the level moved
def test_disabling_the_dead_feed_hid_a_real_impairment_from_the_ladder():
    """F1 removes ONE source from the impaired list and nothing else. With `globe_newswire` unasked, a
    real timeout on another feed still reads L3 and names that feed, and a dead critical source still reads
    L2. A fix that "ignored every feed nobody could read" would pass the first test and fail these."""
    registry = _rig()
    ladder = CapabilityLadder(registry)
    assert _settle(ladder) is Level.L4_FULL

    registry.sources["nhtsa_model_3"].record_failure(T0 + dt.timedelta(seconds=200), "ReadTimeout")
    _chain_answers(registry, T0 + dt.timedelta(seconds=210))
    target, reason = ladder._target(T0 + dt.timedelta(seconds=210), market_open=True,
                                    kill_switch=False, has_unpriceable_position=False)
    assert target is Level.L3_REDUCED and reason == "impaired: nhtsa_model_3", (target, reason)

    chain = registry.sources[WEBULL_CHAIN_SOURCE_NAME]
    for k in range(3):
        chain.record_failure(T0 + dt.timedelta(seconds=220 + k), "no book")
    target, reason = ladder._target(T0 + dt.timedelta(seconds=230), market_open=True,
                                    kill_switch=False, has_unpriceable_position=False)
    assert target is Level.L2_DEFENSIVE, (target, reason)
    assert reason == f"critical source down: {WEBULL_CHAIN_SOURCE_NAME}", reason


# ------------------------------------------------------------------ the claims the CLAUDE.md entry makes
def test_a_one_contract_order_was_sized_differently_at_l3_and_l4():
    """The entry says L3 against L4 changes no order. Its first reason: every buy is one contract and
    `sized_for_level` floors at one for a level that may open. The multiplier (0.5 against 1.0) and the
    ceiling (0.75 against 1.0) are real; for a one-contract order the size is the same. If a proposer ever
    sends more than one contract, this stays true and the claim in the entry does not."""
    assert Level.L3_REDUCED.size_multiplier == 0.5 and Level.L4_FULL.size_multiplier == 1.0
    assert sized_for_level(1, Level.L3_REDUCED) == sized_for_level(1, Level.L4_FULL) == 1
    assert sized_for_level(1, Level.L2_DEFENSIVE) == 0, "a level that may not open sized to a contract"
    assert Level.L3_REDUCED.may_open and Level.L4_FULL.may_open


def test_a_long_term_entry_was_sized_or_capped_by_the_capability_level():
    """The entry's second reason: `long_term` reads no level, no ceiling and no multiplier, so L3 against L4
    changes none of its entries, exits or sizes. (L2 and below stop every entry in the engine's own gate; that
    is the engine's, not `long_term`'s, and is the same at L3 and L4.) An AST scan, not a text search: a comment
    that says "level" is fine, an attribute read is not."""
    forbidden = {"level", "confidence_ceiling", "size_multiplier", "may_open", "ladder", "capability_level"}
    tree = ast.parse((ROOT / "src/tbot/app.py").read_text())
    scanned = {"_long_term_intents", "_long_term_direction", "_long_term_gate_first_carrier",
               "_chain_book_tier", "_note_long_term"}
    found, seen = [], set()
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name in scanned:
            seen.add(node.name)
            for sub in ast.walk(node):
                if isinstance(sub, ast.Attribute) and sub.attr in forbidden:
                    found.append((node.name, sub.attr, sub.lineno))
                if isinstance(sub, ast.Name) and sub.id in forbidden:
                    found.append((node.name, sub.id, sub.lineno))
    assert seen == scanned, f"the scan no longer finds {sorted(scanned - seen)}: it checks nothing"
    for rel in ("src/tbot/paper_trading/compute/long_term.py",
                "src/tbot/paper_trading/risk/long_term_exits.py",
                "src/tbot/paper_trading/risk/long_term_gate_first.py"):
        module = ast.parse((ROOT / rel).read_text())
        for sub in ast.walk(module):
            if isinstance(sub, ast.Attribute) and sub.attr in forbidden:
                found.append((rel, sub.attr, sub.lineno))
            if isinstance(sub, (ast.Import, ast.ImportFrom)):
                names = [getattr(sub, "module", None) or ""] + [a.name for a in sub.names]
                if any("ops.health" in n for n in names):
                    found.append((rel, "imports the health module", sub.lineno))
    assert not found, (
        f"a long_term path now reads the capability level: {found}. The CLAUDE.md entry "
        "'L3 against L4 changes no order' (CAPABILITY-LEVEL-SRC) is stale: read it again")
