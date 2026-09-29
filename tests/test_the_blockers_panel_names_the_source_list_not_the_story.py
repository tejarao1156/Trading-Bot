"""The panel whose job is naming the constraint was naming the wrong one.

**The defect.** ``/api/blockers`` published

    ceiling_with_perfect_news = 1.0 x flow x chart x data

and called the cycle ``reachable`` whenever that cleared the bar. The ``1.0``
is the arithmetic maximum of ``R x C x D``, and it is attainable only by a
**tier-one** item, whose corroboration short-circuits to 1.0 from a single
origin. With the live terms it came to 0.628 against a 0.40 bar, so the panel
reported ``reachable: true`` and *"waiting for a strong enough story"* through
a fortnight in which **no story ever got close**: 473 clusters recorded, best
confidence **0.3340**, zero above 0.40. Reclustered at the most generous
possible freshness the best non-tier-1 cluster reaches 0.428 news -- 0.269
product -- still under the bar.

Two lies came out of one number. The panel said the bot was waiting for a
better story when it was waiting for a better *source list*; and the news
factor's fix said *"needs a second independent outlet on one story"* purely
from an origin count, which is wrong in both directions -- a second outlet on a
0.50-reliability story still cannot clear the bar, and a tier-one filing needs
no second outlet at all.

**The second defect, in the same handler.** The news factor reached the page as
one rounded percentage. R, C and D were computed every cycle for ~300 clusters
and published for none of them, so there was no record of *how close* anything
got or *which term* stopped it -- nothing to improve against.

Everything below is measured, never asserted: the measured ceiling comes from
the ``news_cluster`` ledger the loop already writes, carries its own sample
count, and is reported as insufficient below the 30-observation floor rather
than as a finding.

**Provenance of the figures above.** 473 / 0.3340 / 0.628 / 0.428 come from
the sweep of the operator's live ledger and are not re-measured here -- this
worktree has no live database. They are used only as the *shape* of the
fixture; every assertion below is against numbers this process computed from
the real endpoint and the real page helpers.
"""
import datetime as dt
import json
import re
import shutil
import sqlite3
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tbot.data.news import EventClass, NewsCluster, NewsItem, TimestampKind
from tbot.risk.portfolio import Portfolio
from tbot.storage.db import connect, migrate
from tbot.web.api import DashboardState, create_app

INDEX = (Path(__file__).resolve().parents[1]
         / "src" / "tbot" / "web" / "static" / "index.html")
SCRIPT_RE = re.compile(r"<script[^>]*>(.*?)</script>", re.S)
ENDPOINT = "/api/blockers"

# The bar the bot actually decides at in learning mode.
BAR = 0.40
# The measured facts this file is written from.
RECORDED_CLUSTERS = 473
BEST_EVER_RECORDED = 0.3340
SAMPLE_FLOOR = 30


# ------------------------------------------------------------------ fixtures
@pytest.fixture()
def now():
    return dt.datetime.now(dt.UTC)


@pytest.fixture()
def ledger(tmp_path):
    """A real ledger on the real schema. A stub would prove nothing about SQL."""
    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    yield conn
    conn.close()


def _record(conn, confidences, *, now, clipped_by_ladder=False):
    """Write `news_cluster` rows exactly as `news_store.record_cycle` does.

    **The components must multiply to the confidence.** The first version of
    this helper wrote constant `(0.60, 0.60, 0.90)` alongside a varying
    `confidence`, so `r*c*d` was 0.324 on every row whatever the row claimed to
    score. That is not a shape `record_cycle` can produce: it writes the three
    components and the confidence from the SAME `ConfidenceBreakdown`, and the
    confidence is their product, capped at the cycle's capability ceiling.

    The distinction matters because the measured ceiling is now read from
    `r*c*d` rather than from `confidence` -- deliberately, since `confidence` is
    written capped at the capability ceiling (0.0 at L2/L1/L0) and 90 of 486
    rows on the live ledger carry a positive product against a stored zero.
    Reading the capped column reported the LADDER's worst moments as the SOURCE
    LIST's ceiling, and "periods when the system was degraded are excluded".

    ``clipped_by_ladder`` writes the degraded shape on purpose -- real
    components, confidence forced to 0.0 -- so a test can prove those rows no
    longer drag the ceiling down.
    """
    stamp = now.isoformat()
    for i, conf in enumerate(confidences):
        conf = float(conf)
        # r and c fixed, d carries the difference, so the product IS the
        # confidence and the row is one `record_cycle` could have written.
        r, c = 0.60, 0.60
        d = min(1.0, max(0.0, conf / (r * c))) if r * c else 0.0
        conn.execute(
            "INSERT INTO news_cluster (cluster_id, first_seen, event_class,"
            " r_component, c_component, d_component, confidence, recorded_at)"
            " VALUES (?,?,?,?,?,?,?,?)",
            (f"recorded-{i}", stamp, str(EventClass.UNCLASSIFIED),
             r, c, d, 0.0 if clipped_by_ladder else conf, stamp))


def _story(now, *, minutes=8.0, origins=("electrek.co",),
           title="Tesla recalls 200,000 Model Y over a brake defect",
           event=EventClass.RECALL):
    return NewsCluster(
        cluster_id="c1", event_class=event,
        items=[NewsItem(news_id=f"n{i}", source=o.split(".")[0], title=title,
                        published_ts=now - dt.timedelta(minutes=minutes),
                        origin_domain=o)
               for i, o in enumerate(origins)])


def _filing(now, *, minutes=10.0):
    """A fresh Tesla 8-K: the one route that clears the bar from one origin."""
    return NewsCluster(
        cluster_id="f1", event_class=EventClass.FILING_8K,
        items=[NewsItem(
            news_id="sec_edgar:0001318605-26-000123", source="sec_edgar",
            title="8-K - Tesla, Inc. (0001318605) (Filer)",
            published_ts=now - dt.timedelta(minutes=minutes),
            ts_kind=TimestampKind.ACCEPTED, origin_domain="sec.gov",
            url="https://www.sec.gov/Archives/edgar/data/1318605/x/tsla-8k.htm")])


def _state(snapshot=None, clusters=(), conn=None):
    st = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True,
                "learning_mode": True, "learning_act_threshold": BAR},
        portfolio=Portfolio(starting_cash=5000.0),
        snapshot=snapshot, clusters=list(clusters))
    st.conn = conn
    return st


def _blockers(snapshot=None, clusters=(), conn=None) -> dict:
    return TestClient(create_app(
        _state(snapshot, clusters, conn))).get(ENDPOINT).json()


def _fn(name: str) -> str:
    src = "\n".join(SCRIPT_RE.findall(INDEX.read_text(encoding="utf-8")))
    m = (re.search(rf"function {name}\(.*?\n\}}", src, re.S)
         or re.search(rf"^const {name}=.*$", src, re.M))
    assert m, f"{name} is not a top-level helper in the dashboard script"
    return m.group(0)


def _render(names, payload, expr) -> str:
    """Run the page's own helper over a payload, in node.

    A grep says the string is in the file; this says the function produces it,
    which is the difference that matters when the question is what an operator
    actually reads.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH; the served helpers cannot be run here")
    prog = ("\n".join(_fn(n) for n in names)
            + "\nconst x=" + json.dumps(payload) + ";"
            + f"\nconsole.log({expr});\n")
    proc = subprocess.run([node, "-e", prog], capture_output=True, text=True,
                          timeout=60)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


# ------------------------------------------- the ceiling nobody ever produced
def test_a_ceiling_the_source_list_has_never_produced_is_not_called_reachable(
        snapshot, ledger, now):
    """0.628 >= 0.40 was published as "reachable" for a fortnight.

    It was arithmetic about a term the source list never delivers. The measured
    ceiling -- the best confidence anything has ever actually reached here,
    multiplied by the same flow, chart and data factors -- is what decides now.
    """
    _record(ledger, [BEST_EVER_RECORDED] + [0.10] * (RECORDED_CLUSTERS - 1),
            now=now)
    body = _blockers(snapshot, [_story(now)], ledger)

    assert body["threshold"] == BAR
    assert body["ceiling_with_perfect_news"] >= BAR, (
        "this fixture must reproduce the defect: perfect news clears the bar")
    assert body["reachable_in_theory"] is True

    measured = body["ceiling_with_best_recorded_news"]
    assert measured is not None and measured < BAR
    assert body["reachable_on_the_record"] is False
    assert body["reachable"] is False, (
        "a ceiling the source list has never produced was published as reachable")


def test_the_verdict_names_the_source_list_rather_than_the_story(
        snapshot, ledger, now):
    """"Waiting for a strong enough story" sent the operator after the wrong thing.

    No story on this list can clear the bar, so waiting is not the fix; the
    source list is. The verdict must say so, and must say what *would* clear it.
    """
    _record(ledger, [BEST_EVER_RECORDED] + [0.10] * (RECORDED_CLUSTERS - 1),
            now=now)
    body = _blockers(snapshot, [_story(now)], ledger)
    verdict = body["verdict"]

    assert "waiting for a strong enough story" not in verdict
    assert "SOURCE LIST" in verdict
    assert "tier-one" in verdict and "sec_edgar" in verdict, (
        "the verdict must name what would actually clear the bar")
    assert str(RECORDED_CLUSTERS) in verdict, "the number carries its sample"


def test_the_two_ceilings_are_published_side_by_side_and_never_blended(
        snapshot, ledger, now):
    """Provenance travels with every result and tiers are never blended.

    One number is arithmetic and one is evidence. Replacing the first with the
    second would hide that the product *could* clear the bar; averaging them
    would produce a figure nothing measured.
    """
    _record(ledger, [BEST_EVER_RECORDED] + [0.10] * (RECORDED_CLUSTERS - 1),
            now=now)
    body = _blockers(snapshot, [_story(now)], ledger)

    assert body["ceiling_with_perfect_news"] != body["ceiling_with_best_recorded_news"]
    m = body["news_ceiling_measured"]
    assert m["best_confidence"] == pytest.approx(BEST_EVER_RECORDED, abs=1e-4)
    assert m["sample"] == RECORDED_CLUSTERS
    assert m["sufficient"] is True
    assert "news_cluster" in m["source"], "the number must name where it came from"


# ------------------------------------------------------- the sample floor
def test_a_measured_ceiling_below_the_sample_floor_is_insufficient_not_a_finding(
        snapshot, ledger, now):
    """Nothing adapts below thirty observations.

    Twenty-nine clusters is not evidence that the source list cannot clear the
    bar; it is not enough to say either way. The measured ceiling is withheld
    and reachability falls back to the arithmetic one, which is the direction
    that refuses to conclude rather than the one that refuses to trade.
    """
    _record(ledger, [0.05] * (SAMPLE_FLOOR - 1), now=now)
    body = _blockers(snapshot, [_story(now)], ledger)

    m = body["news_ceiling_measured"]
    assert m["available"] is True
    assert m["sample"] == SAMPLE_FLOOR - 1
    assert m["sufficient"] is False
    assert "insufficient" in m["note"]
    assert body["ceiling_with_best_recorded_news"] is None
    assert body["reachable_on_the_record"] is None
    assert body["reachable"] is body["reachable_in_theory"]


def test_an_absent_news_ledger_is_not_a_measured_ceiling_of_zero(snapshot, now):
    """Unknown is not zero, and it is not a refusal to trade either.

    With no ledger attached there is no evidence about what the source list has
    produced. Reading that as "the measured ceiling is 0" would publish
    `reachable: false` on a dashboard that had simply not been given a database.
    """
    body = _blockers(snapshot, [_story(now)], None)
    m = body["news_ceiling_measured"]

    assert m["available"] is False
    assert m["best_confidence"] is None
    assert m["sample"] is None, "no ledger is not a sample of zero"
    assert body["ceiling_with_best_recorded_news"] is None
    assert body["reachable_on_the_record"] is None
    assert body["reachable"] is body["reachable_in_theory"]


def test_an_empty_news_ledger_is_reported_as_empty_rather_than_as_a_ceiling(
        snapshot, ledger, now):
    """A table with no rows says nothing has been recorded, not that nothing scores."""
    body = _blockers(snapshot, [_story(now)], ledger)
    m = body["news_ceiling_measured"]
    assert m["available"] is True and m["sample"] == 0
    assert m["best_confidence"] is None
    assert body["ceiling_with_best_recorded_news"] is None
    assert body["reachable"] is body["reachable_in_theory"]


def test_an_unreadable_news_ledger_does_not_take_the_panel_down(snapshot, now):
    """A panel that can break takes the page with it. This one reports itself.

    The trading loop and this request drive the same connection object, and the
    two live 500s on 2026-09-14 came from exactly that shape.
    """
    class Broken:
        def execute(self, *a, **k):
            raise sqlite3.OperationalError("no such table: news_cluster")

    body = _blockers(snapshot, [_story(now)], Broken())
    m = body["news_ceiling_measured"]
    assert m["available"] is False
    assert "could not be read" in m["note"]
    assert body["reachable"] is body["reachable_in_theory"]


def test_the_live_cycle_counts_so_the_record_cannot_contradict_this_minute(
        snapshot, ledger, now):
    """The ledger is written after the tick, so it lags by one cycle.

    A filing scoring 0.93 right now beside a ledger whose best is 0.10 must not
    produce "nothing here has ever exceeded 10%". The measured ceiling takes
    the larger of the record and the cycle in hand.
    """
    _record(ledger, [0.10] * RECORDED_CLUSTERS, now=now)
    body = _blockers(snapshot, [_filing(now)], ledger)

    assert body["factors"][0]["name"] == "news"
    live = body["factors"][0]["value"]
    assert live >= 0.85, "this fixture must exercise the tier-one route"
    assert body["news_ceiling_measured"]["best_confidence"] == pytest.approx(0.10)
    # The measured ceiling is built from the live 0.93, not the recorded 0.10.
    perfect = body["ceiling_with_perfect_news"]
    assert body["ceiling_with_best_recorded_news"] == pytest.approx(
        live * perfect, abs=2e-3)
    assert body["ceiling_with_best_recorded_news"] > 8 * (0.10 * perfect), (
        "the record contradicted the cycle in hand")
    # And the panel still refuses to call this reachable if the *other* factors
    # hold it down: on this snapshot the data factor is 0.591, so even a 93%
    # filing arrives under the bar. That is the data factor's constraint, not
    # the source list's, and `reachable_on_the_record` says which.
    assert body["reachable_on_the_record"] is (
        body["ceiling_with_best_recorded_news"] >= BAR)


def test_the_sentence_quotes_the_number_the_ceiling_was_built_from(
        snapshot, ledger, now):
    """A percentage in the verdict must be the one on the bar beside it.

    The ceiling takes the larger of the ledger and the cycle in hand, so
    quoting the stored 33% while the ceiling was computed from a live 93%
    would be a sentence about a different measurement -- the same class of
    mistake as printing a modelled price as a recorded one.
    """
    _record(ledger, [BEST_EVER_RECORDED] + [0.10] * (RECORDED_CLUSTERS - 1),
            now=now)
    body = _blockers(snapshot, [_story(now)], ledger)
    m = body["news_ceiling_measured"]
    used = m["best_including_this_cycle"]

    assert used is not None
    assert used >= m["best_confidence"], "the cycle in hand can only raise it"
    assert body["ceiling_with_best_recorded_news"] == pytest.approx(
        used * body["ceiling_with_perfect_news"], abs=2e-3)
    assert f"{used:.0%}" in body["verdict"]


# ---------------------------------------- the fix that named the wrong thing
def test_a_tier_one_filing_is_not_told_it_needs_a_second_independent_outlet(
        snapshot, ledger, now):
    """The origin count decided the fix, and for a filing it decides it backwards.

    `score_cluster` short-circuits corroboration to 1.0 for any tier-one item,
    so a fresh 8-K is at C = 1.0 from ONE origin and is the only thing in this
    scorer that clears the bar. The panel told it to go and find a second
    outlet, because `best_sources < 2`.
    """
    body = _blockers(snapshot, [_filing(now)], ledger)
    news = next(f for f in body["factors"] if f["name"] == "news")

    assert news["value"] >= 0.85
    assert "second independent outlet" not in (news["fix"] or ""), (
        "a tier-one filing was told to find a second outlet")
    assert news["fix"] == "", "a story already over the bar has nothing to fix"
    assert body["news_detail"]["components"]["C"] == pytest.approx(1.0)
    assert body["news_detail"]["origin_count"] == 1
    assert body["news_detail"]["is_tier1"] is True


def test_a_story_capped_by_recency_is_not_told_that_nothing_is_missing(
        snapshot, ledger, now):
    """`best_sources < 2` was wrong in the other direction too.

    Two independent outlets and a fix of "" said nothing was missing, on a
    story whose recency term had decayed to a tenth. The capping term is read
    off the published components instead, so the sentence follows the smallest
    one wherever it is.
    """
    stale = _story(now, minutes=20 * 60,
                   origins=("electrek.co", "teslarati.com"))
    body = _blockers(snapshot, [stale], ledger)
    detail = body["news_detail"]

    assert detail["origin_count"] == 2, "this fixture must have two outlets"
    assert detail["capping"]["term"] == "D", "20 hours: recency is the small term"
    news = next(f for f in body["factors"] if f["name"] == "news")
    assert news["fix"] == detail["capping"]["fix"]
    assert news["fix"], "a decaying story was told nothing was missing"


def test_the_capping_sentence_is_the_one_the_story_panel_already_uses(
        snapshot, ledger, now):
    """Two panels naming one constraint on one number must not word it twice."""
    client = TestClient(create_app(_state(snapshot, [_story(now)], ledger)))
    blockers = client.get(ENDPOINT).json()
    story = client.get("/api/news_to_trade").json()["stories"][0]
    news_fix = next(f["fix"] for f in blockers["factors"] if f["name"] == "news")
    assert news_fix == story["capping"]["fix"]


# ------------------------------------------------- instrumenting the path
def test_the_best_cluster_is_served_with_r_c_d_its_origins_and_what_capped_it(
        snapshot, ledger, now):
    """One rounded percentage was the whole record of the news term.

    R, C and D were computed for ~300 clusters a cycle and published for none,
    so a fortnight of never clearing the bar left nothing saying how close
    anything got or which term stopped it. A term nobody can see is a term
    nobody can improve.
    """
    body = _blockers(snapshot, [_story(now)], ledger)
    d = body["news_detail"]

    assert d["available"] is True
    assert set(d["components"]) == {"R", "C", "D"}
    assert d["components"]["R"] == pytest.approx(0.60, abs=5e-4), "electrek's prior"
    assert d["components"]["C"] == pytest.approx(0.36, abs=5e-4), "one origin"
    assert d["components"]["D"] > 0.95, "eight minutes old"
    # The product the panel publishes is the product of the terms it publishes.
    assert d["confidence"] == pytest.approx(
        d["components"]["R"] * d["components"]["C"] * d["components"]["D"],
        abs=1e-3)
    assert d["origin_count"] == 1 and d["origins"] == ["electrek.co"]
    assert d["is_tier1"] is False
    assert d["capping"]["term"] == "C"
    assert d["half_life_s"] == 21_600.0, "RECALL decays on the six-hour clock"
    assert d["age_s"] == pytest.approx(480, abs=30)
    assert d["cluster_count"] == 1


def test_the_instrumentation_is_absent_rather_than_zero_when_nothing_was_scored(
        snapshot, ledger):
    """"No story scored 0%" and "no story was scored" are different facts.

    Drawing a row of zeroes for the second is the same mistake as reading an
    unknown bid size as zero: it reads as a measurement of the news when it is
    a statement about there being none.
    """
    d = _blockers(snapshot, [], ledger)["news_detail"]
    assert d["available"] is False
    assert "components" not in d
    assert d["cluster_count"] == 0
    assert d["note"]


def test_the_instrumentation_reaches_the_page(snapshot, ledger, now):
    """A served field with no reader is not a feature.

    The reflection log had no writer, the calibrator had no caller, and every
    one of them passed its tests. This runs the page's own renderer over the
    payload the endpoint actually served.
    """
    body = _blockers(snapshot, [_story(now)], ledger)
    out = _render(["esc", "ago", "newsPathLine"], body, "newsPathLine(x)")

    assert "R 60%" in out and "C 36%" in out
    assert "1 origin(s)" in out
    assert "capped by corroboration" in out
    assert "half-life" in out

    blank = _render(["esc", "ago", "newsPathLine"],
                    _blockers(snapshot, [], ledger), "newsPathLine(x)")
    assert "0%" not in blank, "an unscored cycle was drawn as a measured zero"


def test_the_measured_ceiling_reaches_the_page(snapshot, ledger, now, tmp_path):
    """The page said "waiting for a strong enough story" too.

    Fixing the endpoint and leaving the sentence would leave the operator
    reading the same wrong constraint off the same panel.
    """
    _record(ledger, [BEST_EVER_RECORDED] + [0.10] * (RECORDED_CLUSTERS - 1),
            now=now)
    body = _blockers(snapshot, [_story(now)], ledger)
    out = _render(["esc", "factorPct", "reachLine"], body, "reachLine(x)")

    # NUMBERS ONLY (UI-7). `reachLine` used to end "the constraint is the
    # source list, not the story", and it fires whenever the record is
    # unreachable whichever factor binds -- the server says "source list" only
    # when news binds, so the two could contradict each other on one panel. The
    # sentence now lives in the server's verdict, which `renderBlockers` prints
    # first; `reachLine` keeps the measurement that backs it.
    assert "Best story ever recorded" in out
    assert f"{RECORDED_CLUSTERS:,} clusters" in out
    assert "the constraint is the source list" not in out
    assert "Weakest factor caps it" not in out
    # The whole panel, through the page's own renderer: the server's verdict
    # (compared case-insensitively -- the endpoint writes SOURCE LIST) leads it.
    from tests.page_harness import js, run_page

    panel = run_page(
        f"renderBlockers({js(body)}); __out=__els['blockers'].innerHTML;",
        tmp_path=tmp_path)
    assert "source list" in panel.lower(), (
        "the server's verdict, which names the source list, is not on the panel")
    assert "Binding now" in panel


def test_the_page_does_not_claim_a_measured_ceiling_below_the_sample_floor(
        snapshot, ledger, now):
    """A statistic below its floor is reported as insufficient, on the page too."""
    _record(ledger, [0.05] * (SAMPLE_FLOOR - 1), now=now)
    body = _blockers(snapshot, [_story(now)], ledger)
    out = _render(["esc", "factorPct", "reachLine"], body, "reachLine(x)")

    assert f"{SAMPLE_FLOOR}-observation floor" in out
    assert "no measured ceiling is claimed" in out


def test_the_instrumentation_is_not_a_helper_the_panel_never_calls():
    """A helper that exists and is never called is the same defect one level up.

    The two tests above run `newsPathLine` and `reachLine` directly, which
    proves they work and proves nothing about anyone calling them -- exactly
    how the reflection log, the calibrator and `refresh_rates` all shipped
    green. This is the check that fails the build instead of asking anyone to
    remember.
    """
    fn = _fn("renderBlockers")
    assert "newsPathLine(bl)" in fn
    assert "reachLine(bl)" in fn


def test_the_panel_is_still_read_only(snapshot, ledger, now):
    """Reading the ledger must not have opened a second path into the market."""
    client = TestClient(create_app(_state(snapshot, [_story(now)], ledger)))
    for route in client.app.routes:
        if getattr(route, "path", "") != ENDPOINT:
            continue
        assert (getattr(route, "methods", set()) or set()) <= {
            "GET", "HEAD", "OPTIONS"}
    assert client.post(ENDPOINT).status_code in (404, 405)
    before = ledger.execute("SELECT count(*) FROM news_cluster").fetchone()[0]
    client.get(ENDPOINT)
    assert ledger.execute(
        "SELECT count(*) FROM news_cluster").fetchone()[0] == before


def test_a_cycle_the_ladder_clipped_does_not_become_the_source_lists_ceiling(
        snapshot, ledger, now):
    """`news_cluster.confidence` is written CAPPED at the capability ceiling --
    0.0 at L2/L1/L0 -- so a story that scored 0.30 during a degraded cycle is
    recorded as 0.0. Measured on the live ledger: 90 of 486 rows carry a
    positive `r*c*d` against a stored confidence of zero.

    Reading the capped column answered "the best after the ladder clipped it",
    and reported the LADDER's worst moments as the SOURCE LIST's ceiling.

    *"Periods when the system was degraded are excluded. An outage is not a
    market condition."*
    """
    _record(ledger, [0.30] * RECORDED_CLUSTERS, now=now, clipped_by_ladder=True)
    body = _blockers(snapshot, [_story(now)], ledger)
    m = body["news_ceiling_measured"]
    assert m["best_confidence"] == pytest.approx(0.30, abs=1e-4), (
        f"the ceiling reads {m['best_confidence']}; an outage was recorded as "
        "the source list's limit")


def test_the_source_list_is_not_blamed_when_news_is_not_what_binds(
        snapshot, ledger, now):
    """The misattribution this endpoint exists to stop, one level down.

    With a live tier-one filing the payload publishes news ~0.93 while another
    factor binds -- and the verdict still read "no source on the list has
    produced it: the constraint is the SOURCE LIST, not the story". The recorded
    ceiling is a fact about history; it is not the constraint when this minute
    has already beaten it.
    """
    _record(ledger, [0.10] * RECORDED_CLUSTERS, now=now)
    body = _blockers(snapshot, [_filing(now)], ledger)

    news = next(f for f in body["factors"] if f["name"] == "news")
    binding = str(body.get("binding_factor") or "").lower()
    if news["value"] < 0.85 or binding.startswith("news"):
        pytest.skip("fixture does not exercise tier-one-with-another-factor-binding")

    assert "SOURCE LIST" not in (body.get("verdict") or ""), (
        f"news is {news['value']:.0%} and {binding!r} binds, yet the verdict "
        f"blames the source list: {body.get('verdict')!r}")


def test_the_blockers_panel_blamed_the_source_list_while_the_server_named_another_factor(
        tmp_path):
    """The page could say "source list" beside a server verdict naming another factor.

    `reachLine`'s first branch fired whenever the record was unreachable,
    whichever factor bound, and ended "the constraint is the source list, not
    the story". The server writes "source list" only when NEWS is the binding
    factor (`/api/blockers`), so with the data factor binding the panel could
    print the server's data-factor verdict and, under it, a sentence of its own
    contradicting it. Two deciders of one fact is one too many: the sentence
    was removed from the page and the server's is the one printed.
    """
    from tests.page_harness import js, run_page

    body = {
        "threshold": 0.40, "current_best": 0.31,
        "reachable": False, "reachable_on_the_record": False,
        "ceiling_with_best_recorded_news": 0.31, "ceiling_with_perfect_news": 0.62,
        "news_ceiling_measured": {"sample": 4586, "sample_floor": 30,
                                  "best_confidence": 0.50},
        "binding_factor": "data",
        "verdict": "The data factor is the constraint: the chain arrives too old.",
        "factors": [
            {"name": "news", "value": 0.31, "why": "best story", "fix": None},
            {"name": "data", "value": 0.42, "why": "old chain", "fix": "fetch sooner"},
        ],
    }
    out = run_page(
        f"renderBlockers({js(body)}); __out=__els['blockers'].innerHTML;",
        tmp_path=tmp_path)
    assert "data factor is the constraint" in out
    assert "the constraint is the source list" not in out.lower(), (
        "the page blamed the source list under a verdict that names the data factor")
    assert "not the story" not in out
    assert "Best story ever recorded: 50% across 4,586 clusters" in out
