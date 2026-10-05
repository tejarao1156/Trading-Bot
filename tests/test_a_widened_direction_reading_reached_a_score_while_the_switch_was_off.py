"""NEWS-SWITCH: the headline-direction widening decides nothing while its switch is off.

The mistake this file exists to catch. On 4 Oct 2026 the polarity reader learned
"topping expectation" and "beating / exceeding / surpassing estimates" (commit
1a937f8). Measured on the stored news it moved 3 of 6,397 clusters, none near the
0.40 floor -- but a future four-outlet headline of that kind clears the floor and
carries the news path, the first news trade this bot has ever made, on a reader
whose accuracy was never measured. The operator chose to record it first
(BUILD-STATUS A7). So ``news_widened_direction_enabled`` ships False:

* False: the OLD rules decide a cluster's direction and score, and the widened
  reading is computed beside them and recorded;
* True: the widened reading decides, byte for byte as 1a937f8 did.

The frozen references. ``tests/_polarity_as_of_341e733.py`` and
``tests/_polarity_as_of_1a937f8.py`` are the verbatim ``polarity.py`` of the commit
before the widening and of the commit that added it (``git show <commit>:src/tbot/
compute/polarity.py``; ``diff`` them against that to check). Both differentials
below compare the live module with one of them over every headline the test suite
already carries plus the 200+ written here. They are a tripwire on purpose: they
fail when the bullish or bearish table changes for ANY reason, so that no change to
what a headline means arrives unseen while this switch exists. When the switch is
retired (the operator has said "live" or "never") they are deleted with it; a
change made on purpose in between updates the frozen copies in the same commit.
"""
from __future__ import annotations

import ast
import datetime as dt
import logging
import pathlib
from types import SimpleNamespace

import pytest

import tbot
import tests._polarity_as_of_1a937f8 as as_of_1a937f8
import tests._polarity_as_of_341e733 as as_of_341e733
from tbot.compute import polarity
from tbot.compute.polarity import direction_for_cluster, read_polarity
from tbot.data.news import (
    THIRD_PARTY_WIRE_RELIABILITY,
    EventClass,
    NewsCluster,
    NewsItem,
    score_cluster,
)

TESTS = pathlib.Path(__file__).resolve().parent
AT = dt.datetime(2026, 10, 2, 13, 0, tzinfo=dt.UTC)

# The real Q3 deliveries headlines (verbatim from the ledger) that read unclear
# before the widening, and the one that read down on "Fall" alone.
Q3_TOPPING = "Tesla reports 486,532 vehicle deliveries for third quarter, topping expectation"
Q3_BEATING = "Tesla Announces Q3 2026 Vehicle Deliveries — Beating Analyst Estimates"
Q3_CONSENSUS = (
    "$TSLA \n \nTesla delivered 486,532 vehicles in Q3, beating its own "
    "company-compiled analyst consensus of 461,974 by about 5.3%. The stock was up "
    "over 5% Friday. \n \nThe comparison needs context. The 497,")
Q3_FELL_AND_BEAT = (
    "Tesla Q3 Deliveries Fall 2.1% to 486,532, Beating Estimates — EV $TSLA  \n"
    "https://eletric-vehicles.com/tesla/tesla-q3-deliveries-fall-2-1-to-486532-"
    "beating-estimates/")
WIDENED_ONLY = [Q3_TOPPING, Q3_BEATING, Q3_CONSENSUS]


@pytest.fixture
def switch_off(monkeypatch):
    monkeypatch.setattr(polarity, "_widened_switch", False)
    monkeypatch.setattr(polarity, "_RECORDS", {})


@pytest.fixture
def switch_on(monkeypatch):
    monkeypatch.setattr(polarity, "_widened_switch", True)
    monkeypatch.setattr(polarity, "_RECORDS", {})


def _cluster(cluster_id: str, *titles: str, event=EventClass.DELIVERIES,
             origins: tuple[str, ...] = ("cnbc.com",)) -> NewsCluster:
    items = [NewsItem(news_id=f"{cluster_id}:{i}", source=origins[i % len(origins)].split(".")[0],
                      title=t, published_ts=AT - dt.timedelta(minutes=5),
                      origin_domain=origins[i % len(origins)])
             for i, t in enumerate(titles)]
    return NewsCluster(cluster_id=cluster_id, event_class=event, items=items)


def _shape(p) -> tuple:
    """A reading as plain values, so two modules' ``Polarity`` classes compare."""
    return (p.direction, p.score, tuple(p.bullish_hits), tuple(p.bearish_hits))


# ------------------------------------------------------------------ the corpus
def _string_literals(path: pathlib.Path) -> list[str]:
    """Headline-shaped string literals of a test file: not docstrings, with a space."""
    tree = ast.parse(path.read_text())
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            first = node.body[0] if node.body else None
            if (isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant)
                    and isinstance(first.value.value, str)):
                docstrings.add(id(first.value))
    return [n.value for n in ast.walk(tree)
            if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in docstrings and 8 <= len(n.value) <= 800 and " " in n.value]


def _titles_the_suite_already_carries() -> list[str]:
    """Every headline-shaped literal of every test that reads polarity: the recorded
    titles (the stored Q3 headlines, the stored "Stopping U.S. diesel exports" post,
    the stored building ceremonies) and the hand-written ones of the older tests."""
    found: set[str] = set()
    for path in sorted(TESTS.glob("test_*.py")):
        text = path.read_text()
        if "read_polarity" in text or "direction_for_cluster" in text:
            found.update(_string_literals(path))
    return sorted(found)


# 130 headlines written for this switch: bullish, bearish, mixed, negated, neutral,
# and every near-miss of the two widened keys.
HEADLINES = [
    # bullish by the old words
    "Tesla shares surge after record deliveries",
    "Tesla beats Q3 delivery estimates",
    "Tesla stock jumps as robotaxi launch wins approval",
    "Wedbush raises price target on Tesla to $500",
    "Analyst upgrades Tesla to buy on energy storage growth",
    "Tesla soars on strong earnings",
    "Tesla stock rallying into the close",
    "Tesla climbs as China sales rebound",
    "Tesla announces partnership with a major utility",
    "Tesla deal with Samsung lifts the stock",
    "Tesla breakthrough in battery cost",
    "Tesla profit rises on energy storage",
    "Tesla swings to a profit in the quarter",
    "Tesla outperform rating reiterated by Morgan Stanley",
    "Tesla stronger than expected demand in Europe",
    "Tesla expands Supercharger network to 70,000 stalls",
    "Tesla launches cheaper Model Y in Germany",
    "Tesla record quarterly revenue reported",
    "Tesla exceeded delivery expectations last quarter",
    "Tesla beaten only by BYD in global EV sales",
    # bearish by the old words
    "Tesla misses delivery estimates",
    "Tesla stock plunges after margin warning",
    "Tesla recalls 120,000 vehicles over software fault",
    "Tesla shares slump as sales fall in China",
    "Analyst downgrades Tesla to sell",
    "Tesla cuts price target at Barclays",
    "NHTSA opens probe into Tesla Autopilot crashes",
    "Tesla faces fine over safety reporting",
    "Tesla sued by shareholders over robotaxi claims",
    "Tesla production halted at Giga Texas",
    "Tesla delays Cybercab launch again",
    "Tesla stock tumbles on weaker than expected sales",
    "Tesla layoffs hit 10% of staff",
    "Tesla executive resigns amid investigation",
    "Tesla shortfall in deliveries worries investors",
    "Tesla sinks as rivals cut prices",
    "Tesla declining margins alarm analysts",
    "Tesla defect found in steering rack",
    "Tesla slowdown in Europe deepens",
    "Tesla sluggish sales in the first quarter",
    # negated
    "Tesla did not miss delivery estimates",
    "Tesla denies recall rumours",
    "Tesla does not beat estimates",
    "Tesla never exceeded expectations in Q2",
    "Musk rejects claims of production delays",
    "Tesla avoids a recall after software update",
    "Tesla without a miss for four quarters",
    "No surge in Tesla demand despite price cuts",
    "Tesla not topping expectations this time",
    "Tesla is not surpassing estimates",
    # mixed and contradictory
    "Tesla beats estimates but shares fall",
    "Tesla record revenue, big profit miss",
    "Tesla jumps on upgrade, then drops on recall",
    "Tesla tops estimates but warns on margins",
    "Tesla topping expectations but shares fall",
    "Tesla beating estimates as CEO resigns",
    "Tesla exceeding forecasts yet delays launch",
    "Tesla surpassing consensus while recall widens",
    "Tesla deliveries fall 2% even as it beats estimates",
    "Tesla shares drop despite topping estimates",
    # neutral
    "Tesla to hold annual shareholder meeting in June",
    "Tesla opens new store in Austin",
    "Elon Musk posts about the future of Optimus",
    "Tesla files annual report with the SEC",
    "Tesla names new board member",
    "What to watch in Tesla's earnings call",
    "Tesla Model 3 owners report charging tweaks",
    "Tesla and the future of autonomous driving",
    "Tesla stock: what the options market is saying",
    "Why Tesla's top engineer left",
    # near-misses of the widened keys
    "Stopping U.S. diesel exports would trim delivery estimates",
    "Tesla stops publishing delivery estimates",
    "Tesla stopped sharing its own expectations",
    "Tesla desktop app now shows the consensus",
    "Hot topics for Tesla estimates this week",
    "Pizza toppings consensus ahead of the vote",
    "Tesla topology of forecasts is changing",
    "Tesla heartbeating again as analysts check the estimates",
    "Tesla unexceeding forecasts stay flat",
    "Tesla exceedingly cautious on delivery estimates",
    "Tesla beatings of rivals follow the consensus",
    "Tesla surpassingly rare consensus call",
    "Tesla stock beating the market this year",
    "Cybertruck exceeding the speed limit on a closed track",
    "Tesla surpassing 5 million vehicles built",
    "Flatkey Raises $10M Series A After Surpassing 10,000 Developers in Two Months",
    "Tesla stock topping out as analysts underestimate demand",
    "Tesla topping out while Wall Street overestimates demand",
    "Tesla stock topping out near the estimated peak",
    "Tesla stock topping out says one forecaster",
    "Tesla stock topping out in forecasting models",
    "Tesla beating the market while analysts underestimate demand",
    "Tesla exceeding the estimated delivery range",
    "Tesla surpassing forecasters at their own game",
    "Steel Topping Off ceremony at the new Tesla service centre",
    "Tesla stock topping list of worst performers",
    "Tesla stock topping out near 480. Analysts update estimates",
    "Tesla beating the market. Analysts update estimates",
    "Is Tesla beating the market? Analysts update estimates",
    "Tesla beating the market! Analysts update estimates",
    "Tesla exceeding capacity; consensus forms slowly",
    # the widened keys in their natural habitat
    "Tesla reports deliveries, topping expectations",
    "Tesla delivers 486,532 vehicles, topping estimates",
    "Tesla topping Wall Street forecasts",
    "Tesla topping consensus on deliveries",
    "Tesla tops expectation",
    "Tesla top expectation",
    "Tesla topped estimates",
    "TESLA TOPPING EXPECTATIONS",
    "TESLA BEATING ESTIMATES",
    "Tesla Exceeding Analyst Expectations",
    "Tesla deliveries surpassing Wall Street consensus",
    "Tesla, beating estimates, sees demand recover",
    "Rivian tops Q3 delivery expectations, reconfirms 2026 guidance",
    "Tesla delivered 486,532 electric vehicles in Q3, beating estimates. The stock is moving.",
    "Tesla deliveries beating expectations lifts the stock, then shares fall",
    "Tesla topping estimates and record revenue",
    "Tesla exceeding estimates and an upgrade from Goldman",
    "Tesla beating forecasts: bullish call from Wedbush",
    "Tesla surpassing estimates amid a recall",
    "Tesla topping expectations. Tesla also recalls vehicles",
    "Tesla not topping expectations and shares drop",
]

# 84 verb x noun pairs, the window edges of both keys, and every sentence stop.
_VERBS = ["top", "tops", "topped", "topping", "beat", "beats", "beating",
          "exceed", "exceeds", "exceeding", "surpass", "surpassing"]
_NOUNS = ["estimate", "estimates", "expectation", "expectations",
          "forecast", "forecasts", "consensus"]
TEMPLATED = (
    [f"Tesla {v} {n} on Q3 deliveries" for v in _VERBS for n in _NOUNS]
    + [f"Tesla {v}{' ' + 'w' * (g - 2) + ' '}estimates"
       for v in ("topping", "beating") for g in (2, 25, 39, 40, 41, 80)]
    + [f"Tesla {v} the market{stop} Analysts update estimates"
       for v in ("topping", "beating", "exceeding") for stop in (".", "?", "!", ";", ",")]
)


def _corpus() -> list[str]:
    return sorted({*_titles_the_suite_already_carries(), *HEADLINES, *TEMPLATED})


CORPUS = _corpus()


def _cluster_sets() -> list[list[str]]:
    """One-title clusters, and clusters of up to five titles joined as the resolver joins them."""
    singles = [[t] for t in CORPUS]
    groups = [CORPUS[i:i + 5] for i in range(0, len(CORPUS), 3)]
    widened_with_bearish = [[t, "Tesla recalls vehicles and shares fall"] for t in (
        Q3_TOPPING, Q3_BEATING, Q3_CONSENSUS, Q3_FELL_AND_BEAT)]
    return singles + groups + widened_with_bearish


# --------------------------------------------------------------- the corpus itself
def test_the_corpus_holds_the_recorded_titles_and_two_hundred_written_ones():
    assert len(HEADLINES) + len(TEMPLATED) >= 200
    assert len(set(HEADLINES) | set(TEMPLATED)) >= 200, "the written headlines repeat"
    assert len(CORPUS) >= 400, len(CORPUS)
    for title in (Q3_TOPPING, Q3_BEATING, Q3_CONSENSUS, Q3_FELL_AND_BEAT):
        assert title in CORPUS, title[:60]
    assert any("Stopping U.S. diesel exports" in t for t in CORPUS), "the stored post is not carried"


def test_the_frozen_references_are_the_two_commits_and_differ_only_where_the_widening_does():
    """A frozen copy that was itself edited would make both differentials agree with
    the wrong thing. The two references read every corpus title identically except
    where a widened key is in play; checked structurally, not by listing titles."""
    trigger = ("topping", "expectation", "beating", "exceeding", "surpassing")
    moved = [t for t in CORPUS
             if _shape(as_of_341e733.read_polarity(t)) != _shape(as_of_1a937f8.read_polarity(t))]
    assert moved, "the corpus holds no title the widening moves; it proves nothing"
    assert all(any(w in t.lower() for w in trigger) for t in moved), [
        t for t in moved if not any(w in t.lower() for w in trigger)]


# ------------------------------------------------------- the switch off: old rules
def test_a_widened_direction_reading_reached_a_score_while_the_switch_was_off(
        switch_off, snapshot, monkeypatch):
    """The headline mistake, end to end. Off, the real Q3 headlines read exactly as
    they did before 4 Oct -- unclear, and the "fell and beat" one down -- and a
    four-outlet cluster of one clears the 0.40 floor and is STILL not carried by
    news. The same cluster with the switch on is carried (the control: without it
    this test would pass on a cluster nothing could carry)."""
    from tbot.compute.marketview import NEWS_FLOOR, build_view

    for title in WIDENED_ONLY:
        old = as_of_341e733.read_polarity(title)
        assert old.direction == "unclear", old                  # the premise
        assert _shape(read_polarity(title)) == _shape(old), title[:60]
        assert direction_for_cluster(_cluster("c", title)) == "unclear", title[:60]
    assert read_polarity(Q3_FELL_AND_BEAT).direction == "down"
    assert direction_for_cluster(_cluster("fb", Q3_FELL_AND_BEAT)) == "down"

    at = snapshot.ingest_ts
    origins = ("reuters.com", "bloomberg.com", "cnbc.com", "wsj.com")
    for cid, title in (("q3t", Q3_TOPPING), ("q3b", Q3_BEATING)):
        cluster = NewsCluster(
            cluster_id=cid, event_class=EventClass.DELIVERIES,
            items=[NewsItem(news_id=f"{cid}:{i}", source=o.split(".")[0], title=title,
                            published_ts=at - dt.timedelta(minutes=5), origin_domain=o)
                   for i, o in enumerate(origins)])
        assert score_cluster(cluster, at, ceiling=1.0).confidence >= NEWS_FLOOR
        assert build_view(snapshot, [cluster], now=at).carried_by != "news", cid

        monkeypatch.setattr(polarity, "_widened_switch", True)       # the control
        view = build_view(snapshot, [cluster], now=at)
        assert view.carried_by == "news" and view.reading.direction == "up", cid
        monkeypatch.setattr(polarity, "_widened_switch", False)


def test_the_switch_off_changed_a_reading_the_old_rules_made(switch_off):
    """Off, every headline reads as it did at 341e733 -- direction, score and the
    words that produced it -- and so does every cluster of up to five of them."""
    moved = [t[:70] for t in CORPUS
             if _shape(read_polarity(t)) != _shape(as_of_341e733.read_polarity(t))]
    assert not moved, moved
    for k, titles in enumerate(_cluster_sets()):
        cluster = _cluster(f"k{k}", *titles)
        assert direction_for_cluster(cluster) == as_of_341e733.direction_for_cluster(cluster), titles


def test_the_unwidened_table_drifted_from_the_old_rules():
    """The table the off switch reads is the one before 4 Oct, key for key, weight for
    weight AND in the same order (the order is the order of the words in a hit list)."""
    assert list(polarity._BULLISH_UNWIDENED.items()) == list(as_of_341e733._BULLISH.items())
    assert list(polarity._BEARISH.items()) == list(as_of_341e733._BEARISH.items())
    assert polarity._NEGATIONS.pattern == as_of_341e733._NEGATIONS.pattern
    assert polarity._CLAUSE_END.pattern == as_of_341e733._CLAUSE_END.pattern
    assert polarity._NEG_WINDOW == as_of_341e733._NEG_WINDOW


# -------------------------------------------------------- the switch on: 1a937f8
def test_the_switch_on_changed_nothing_from_1a937f8(switch_on):
    """On, the module is the one commit 1a937f8 shipped: every headline, every
    cluster, direction, score and hit list, over the recorded titles plus 200
    written for this switch."""
    moved = [t[:70] for t in CORPUS
             if _shape(read_polarity(t)) != _shape(as_of_1a937f8.read_polarity(t))]
    assert not moved, moved
    for k, titles in enumerate(_cluster_sets()):
        cluster = _cluster(f"k{k}", *titles)
        assert direction_for_cluster(cluster) == as_of_1a937f8.direction_for_cluster(cluster), titles
    # ... and it moved something: the three stored Q3 headlines now read up
    for title in WIDENED_ONLY:
        assert read_polarity(title).direction == "up", title[:60]
    assert direction_for_cluster(_cluster("fb", Q3_FELL_AND_BEAT)) == "unclear"


def test_the_widened_table_drifted_from_1a937f8():
    assert list(polarity._BULLISH.items()) == list(as_of_1a937f8._BULLISH.items())
    assert list(polarity._BEARISH.items()) == list(as_of_1a937f8._BEARISH.items())
    assert polarity._NEGATIONS.pattern == as_of_1a937f8._NEGATIONS.pattern


def test_the_switch_on_path_wrote_a_record_it_was_never_meant_to(switch_on, caplog):
    """On, the widened reading IS the reading; there is no second one to record, and
    the on path stays what 1a937f8 was."""
    with caplog.at_level(logging.DEBUG, logger="tbot.compute.polarity"):
        assert direction_for_cluster(_cluster("q3", Q3_TOPPING)) == "up"
    assert polarity._recorded() == []
    assert caplog.records == []


# ------------------------------------------------------------------ the record
def test_the_widened_reading_was_not_recorded_while_the_switch_was_off(
        switch_off, snapshot, caplog):
    """Off, the widened reading is computed beside the live one and kept, written by
    the engine's own caller (``build_view``) and not only by a direct call. It names
    both readings, the words, and that the widening would change the direction."""
    from tbot.compute.marketview import build_view

    at = snapshot.ingest_ts
    origins = ("reuters.com", "bloomberg.com", "cnbc.com", "wsj.com")
    cluster = NewsCluster(
        cluster_id="q3", event_class=EventClass.DELIVERIES,
        items=[NewsItem(news_id=f"n{i}", source=o.split(".")[0], title=Q3_TOPPING,
                        published_ts=at - dt.timedelta(minutes=5), origin_domain=o)
               for i, o in enumerate(origins)])
    with caplog.at_level(logging.INFO, logger="tbot.compute.polarity"):
        build_view(snapshot, [cluster], now=at)

    (record,) = polarity._recorded()
    titles = " . ".join(i.title for i in cluster.items[:5])
    widened = as_of_1a937f8.read_polarity(titles)
    assert record.cluster_id == "q3"
    assert (record.live_direction, record.live_score) == ("unclear", 0.0)
    assert (record.widened_direction, record.widened_score) == (widened.direction, widened.score)
    assert record.widened_direction == "up" and record.widened_words == ("topping",)
    assert record.changes_direction is True
    said = [r.getMessage() for r in caplog.records if "widened-direction record" in r.getMessage()]
    assert len(said) == 1 and "q3" in said[0] and "unclear" in said[0] and "up" in said[0], said


def test_a_cluster_the_widening_does_not_change_was_logged_as_a_difference(
        switch_off, caplog):
    """The record covers every cluster the words decide -- the denominator a later
    comparison needs -- but a log line is for the ones the widening would CHANGE:
    saying all of them would bury the rare one that matters."""
    plain = _cluster("plain", "Tesla shares jump after record quarter")
    with caplog.at_level(logging.INFO, logger="tbot.compute.polarity"):
        assert direction_for_cluster(plain) == "up"
    (record,) = polarity._recorded()
    assert record.live_direction == record.widened_direction == "up"
    assert record.changes_direction is False
    assert caplog.records == []


def test_a_re_read_cluster_was_recorded_and_logged_twice(switch_off, caplog):
    """The loop resolves the same cluster every 60 seconds. The cluster id is the
    key: 390 reads are one record and one log line, a restart rebuilds the same
    record, and a cluster that grows is the same key with a new value."""
    cluster = _cluster("q3", Q3_TOPPING)
    with caplog.at_level(logging.INFO, logger="tbot.compute.polarity"):
        for _ in range(390):
            assert direction_for_cluster(cluster) == "unclear"
    first = polarity._recorded()
    assert len(first) == 1
    assert len([r for r in caplog.records if "widened-direction record" in r.getMessage()]) == 1

    polarity._RECORDS.clear()                                   # a restart
    direction_for_cluster(cluster)
    assert polarity._recorded() == first, "a restart rebuilt a different record"

    grown = _cluster("q3", Q3_TOPPING, "Tesla beating estimates as shares rally")
    direction_for_cluster(grown)
    (after,) = polarity._recorded()
    assert after.cluster_id == "q3" and after != first[0]
    assert set(after.widened_words) >= {"topping", "beating"}, after


def test_an_unreadable_widened_reading_was_recorded_as_a_made_up_one(switch_off, monkeypatch):
    """Unknown stays unknown. If the widened scan cannot run, the record says ``None``
    -- not "unclear", which is a real answer, and not 0.0, which is a real score --
    and the live reading is untouched."""
    real = polarity._read_bullish_table

    def read(text, table, threshold):
        if table is polarity._BULLISH:
            raise RuntimeError("widened scan failed")
        return real(text, table, threshold)

    monkeypatch.setattr(polarity, "_read_bullish_table", read)
    assert direction_for_cluster(_cluster("q3", Q3_TOPPING)) == "unclear"
    (record,) = polarity._recorded()
    assert record.widened_direction is None and record.widened_score is None
    assert record.widened_words == () and record.changes_direction is None
    assert (record.live_direction, record.live_score) == ("unclear", 0.0)


def test_a_cluster_with_no_key_or_decided_by_its_class_was_recorded_with_a_widened_reading(
        switch_off):
    """Nothing is recorded when there is nothing to compare. A cluster without a
    ``cluster_id`` cannot be told from itself on a second sighting, so an invented
    key would duplicate every cycle; a cluster whose event class decides (a recall
    is down whatever it says) never consults the words, so the widened reading would
    be a number nothing used."""
    items = [SimpleNamespace(title=Q3_TOPPING)]
    for cluster in (SimpleNamespace(event_class=EventClass.DELIVERIES, items=items),
                    SimpleNamespace(cluster_id="", event_class=EventClass.DELIVERIES, items=items),
                    SimpleNamespace(cluster_id=None, event_class=EventClass.DELIVERIES, items=items)):
        assert direction_for_cluster(cluster) == "unclear"
    recall = _cluster("recall", "Tesla recall, topping expectations", event=EventClass.RECALL)
    assert direction_for_cluster(recall) == "down"
    assert polarity._recorded() == []


class _GuardedRecords(dict):
    """A record that insists its lock is held for every read and write."""

    def __init__(self, lock):
        super().__init__()
        self.lock = lock

    def _held(self):
        assert self.lock.held, "the record was touched outside its lock"

    def get(self, *a):
        self._held()
        return super().get(*a)

    def __setitem__(self, k, v):
        self._held()
        super().__setitem__(k, v)

    def __delitem__(self, k):
        self._held()
        super().__delitem__(k)

    def values(self):
        self._held()
        return super().values()


class _SpyLock:
    def __init__(self):
        self.held = False

    def __enter__(self):
        self.held = True

    def __exit__(self, *exc):
        self.held = False
        return False


def test_the_widened_record_was_mutated_outside_its_lock(switch_off, monkeypatch):
    """The dashboard thread and the trading loop both resolve clusters. Every read
    and write of the record happens under its lock, including eviction."""
    lock = _SpyLock()
    records = _GuardedRecords(lock)
    monkeypatch.setattr(polarity, "_RECORD_LOCK", lock)
    monkeypatch.setattr(polarity, "_RECORDS", records)
    monkeypatch.setattr(polarity, "_RECORD_CAP", 3)
    for n in range(6):
        direction_for_cluster(_cluster(f"c{n}", Q3_TOPPING + f" {n}"))
    assert len(records) == 3, "the guarded record dropped writes: a mutation ran unlocked"
    assert polarity._recorded() and len(polarity._recorded()) == 3


def test_the_widened_record_grew_without_bound(switch_off, monkeypatch):
    """A process that runs for weeks sees thousands of clusters. The record is capped,
    drops the oldest first, and keeps the newest."""
    monkeypatch.setattr(polarity, "_RECORD_CAP", 50)
    for n in range(80):
        direction_for_cluster(_cluster(f"c{n:03d}", f"Tesla topping estimates number {n}"))
    ids = [r.cluster_id for r in polarity._recorded()]
    assert len(ids) == 50
    assert ids[0] == "c030" and ids[-1] == "c079", (ids[0], ids[-1])


@pytest.mark.parametrize("break_it", ["registry", "lock"])
def test_recording_the_widened_reading_stopped_the_live_one(switch_off, monkeypatch, break_it):
    """A cycle never raises, and the live reading is decided before anything is
    recorded. A record that cannot be written costs the record and nothing else."""
    class Broken:
        def __enter__(self):
            raise RuntimeError("broken lock")

        def __exit__(self, *exc):
            return False

        def get(self, *a):
            raise RuntimeError("broken registry")

        def __setitem__(self, k, v):
            raise RuntimeError("broken registry")

    monkeypatch.setattr(polarity, "_RECORD_LOCK" if break_it == "lock" else "_RECORDS", Broken())
    assert direction_for_cluster(_cluster("q3", Q3_TOPPING)) == "unclear"
    assert direction_for_cluster(_cluster("fb", Q3_FELL_AND_BEAT)) == "down"


# ------------------------------------------------------- the wire cap, either way
@pytest.mark.parametrize("switch", [False, True], ids=["switch-off", "switch-on"])
def test_the_wire_issuer_cap_was_switched_off_with_the_direction_switch(monkeypatch, switch):
    """The third-party wire cap is a different change and stays live whichever way
    the direction switch is set. A KIDZ-style release whose headline also says
    "topping expectations" is a one-member cluster the widened reading would read UP
    and the old rules read unclear; capped to 0.20 it is under the 0.40 floor either way."""
    from tbot.compute.marketview import NEWS_FLOOR

    monkeypatch.setattr(polarity, "_widened_switch", switch)
    third_party = NewsItem(
        news_id="globe_newswire:cap", source="globe_newswire",
        title="KIDZ AI Fleet Order for 500 Tesla Robotaxis Topping Expectations",
        published_ts=AT - dt.timedelta(minutes=5), origin_domain="globenewswire.com")
    own = NewsItem(
        news_id="globe_newswire:own", source="globe_newswire",
        title="Tesla launches a new Robotaxi service area",
        published_ts=AT - dt.timedelta(minutes=5), origin_domain="globenewswire.com")
    assert third_party.reliability == THIRD_PARTY_WIRE_RELIABILITY
    assert own.reliability == pytest.approx(0.85)
    cluster = NewsCluster(cluster_id="cap", event_class=EventClass.DELIVERIES, items=[third_party])
    assert score_cluster(cluster, AT, ceiling=1.0).confidence < NEWS_FLOOR
    assert direction_for_cluster(cluster) == ("up" if switch else "unclear")


# --------------------------------------------------------- no way round the switch
def _names(tree: ast.AST) -> set[str]:
    return ({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
            | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
            | {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names})


def test_a_second_reader_of_the_widened_table_bypassed_the_switch():
    """The widened words may be read from exactly two places, and both are
    switch-aware: ``read_polarity`` (which asks the switch unless told) and the
    record (which is the point of the off state). No other module names the widened
    table or the widened keys, none passes ``widened=True``, and inside
    ``polarity.py`` no other function reaches ``_BULLISH``."""
    src = pathlib.Path(tbot.__file__).parent
    private = {"_BULLISH", "_BEATING_KEY", "_TOPPING_KEY", "_read_bullish_table"}
    for path in sorted(src.rglob("*.py")):
        if path.name == "polarity.py":
            continue
        tree = ast.parse(path.read_text())
        assert not (_names(tree) & private), (path, _names(tree) & private)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    assert not (kw.arg == "widened"
                                and isinstance(kw.value, ast.Constant) and kw.value.value is True), (
                        f"{path.name}:{node.lineno} reads the widened words directly")

    tree = ast.parse((src / "compute" / "polarity.py").read_text())
    users = {fn.name for fn in ast.walk(tree) if isinstance(fn, ast.FunctionDef)
             and any(isinstance(n, ast.Name) and n.id == "_BULLISH" for n in ast.walk(fn))}
    assert users == {"read_polarity", "_record_widened"}, users
