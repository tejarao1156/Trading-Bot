"""The news -> trade panel: will this story make it buy, and if not, what is missing?

The operator's question, in the operator's own order. News arrives, it is
rated, the chart either confirms that story's direction or does not, and out of
it comes a buy or a named reason there was not one.

Every part of that was already being served and no panel drew the chain.
``/api/news`` published each story's rating and the three components behind it;
``/api/blockers`` published the factors that multiply it and the bar in force.
So the one number that kept being asked about -- why a story rating 0.097
reaches the bar as 0.061 -- could be derived from two panels and was stated on
neither. The missing third of it is the data factor.

The tests below are in two halves. The first half is about *honesty*: an
unmeasured factor is never printed as a measurement, an absent story is a state
with a stated cause rather than an empty box, and nothing on the panel implies
a live tape when the loop runs once a minute. The second half is about the
panel not becoming a second decision: every number it draws is pinned to the
endpoint that published it, and the product is pinned to ``/api/blockers``
itself, so the two panels cannot come to disagree about one cycle.
"""
import datetime as dt
import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from freezegun import freeze_time

from tbot.compute.regime import Extension, Momentum, Regime
from tbot.data.news import EventClass, NewsCluster, NewsItem
from tbot.risk.portfolio import Portfolio
from tbot.web.api import (
    DashboardState,
    _capping_term,
    _news_to_trade,
    create_app,
)
from tbot.web.api_namespace import namespaced_path

INDEX = (Path(__file__).resolve().parents[1]
         / "src" / "tbot" / "web" / "static" / "index.html")
SCRIPT_RE = re.compile(r"<script[^>]*>(.*?)</script>", re.S)
ENDPOINT = "/api/news_to_trade"

DOWN_STORY = "Tesla recalls 200,000 Model Y over a brake defect"
UP_STORY = "Tesla deliveries beat estimates, shares surge"


# ------------------------------------------------------------------ fixtures
def script_source() -> str:
    blocks = SCRIPT_RE.findall(INDEX.read_text(encoding="utf-8"))
    assert blocks, "index.html has no <script> block"
    return "\n".join(blocks)


def _fn(name: str) -> str:
    src = script_source()
    m = (re.search(rf"function {name}\(.*?\n\}}", src, re.S)
         or re.search(rf"^const {name}=.*$", src, re.M))
    assert m, f"{name} is not a top-level helper in the dashboard script"
    return m.group(0)


def _render(payload: dict, expr: str) -> str:
    """Run the page's own renderer over a payload, in node.

    Asserting on a grep of the script says the string is in the file. This says
    the function produces it, which is the difference that matters when the
    question is what an operator will actually read.
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH; the served helpers cannot be run here")
    prog = ("\n".join(_fn(n) for n in
                      ("esc", "factorPct", "ago", "n2tWord", "n2tBody", "n2tCard"))
            + "\nconst x=" + json.dumps(payload) + ";"
            + f"\nconsole.log({expr});\n")
    proc = subprocess.run([node, "-e", prog], capture_output=True, text=True,
                          timeout=60)
    assert proc.returncode == 0, proc.stderr
    return proc.stdout


def _cluster(now, *, title=DOWN_STORY, event=EventClass.RECALL,
             origins=("electrek.co",), minutes=8.0, cluster_id="c1"):
    return NewsCluster(
        cluster_id=cluster_id, event_class=event,
        items=[NewsItem(news_id=f"n{i}", source=o.split(".")[0], title=title,
                        published_ts=now - dt.timedelta(minutes=minutes),
                        origin_domain=o)
               for i, o in enumerate(origins)])


@pytest.fixture()
def now():
    return dt.datetime.now(dt.UTC)


def _state(snapshot=None, clusters=(), regime=None):
    st = DashboardState(
        config={"symbol": "TSLA", "capital": 5000.0, "dry_run": True,
                "learning_mode": True, "learning_act_threshold": 0.40},
        portfolio=Portfolio(starting_cash=5000.0),
        snapshot=snapshot, clusters=list(clusters))
    st.regime = regime
    return st


def _client(st) -> TestClient:
    return TestClient(create_app(st))


RISING = Regime(momentum=Momentum.RISING, extension=Extension.NEUTRAL, rsi=58.0,
                macd_line=0.4, macd_signal=0.2, macd_histogram=0.2,
                bars_used=260)


# ------------------------------------------------------------- read-only
def test_the_panel_cannot_act_on_the_bot(snapshot, now):
    """A dashboard that can act is a second path to trading around the risk
    engine. This one names what is missing; it cannot supply it."""
    st = _state(snapshot, [_cluster(now)])
    client = _client(st)
    for route in client.app.routes:
        if getattr(route, "path", "") != ENDPOINT:
            continue
        methods = getattr(route, "methods", set()) or set()
        assert methods <= {"GET", "HEAD", "OPTIONS"}, methods
    assert client.post(ENDPOINT).status_code in (404, 405)


# -------------------------------------------------- the capping reason
def test_the_panel_states_what_is_capping_the_rating_not_only_the_number(
        snapshot, now):
    """The live reading is 0.097 with "1 source(s)", and the useful half of
    that is the sentence, not the number.

    A rating with no stated reason is a number to stare at. The reason -- *one
    outlet is carrying this, and a second would settle it* -- is a thing an
    operator can go and do something about, and it was on no panel at all.
    """
    body = _client(_state(snapshot, [_cluster(now)])).get(ENDPOINT).json()
    story = body["stories"][0]
    cap = story["capping"]
    assert cap["term"] == "C", "one outlet: corroboration is the capping term"
    assert cap["fix"] == "needs a second independent outlet on one story"

    html = _render(body, "x.stories.map(s=>n2tCard(s,x)).join('')")
    assert "capped by corroboration" in html
    assert "needs a second independent outlet on one story" in html


def test_the_capping_sentence_is_the_one_the_blockers_panel_already_uses(
        snapshot, now):
    """Two panels naming one constraint on one number must not word it twice.

    `/api/blockers` has said "needs a second independent outlet on one story"
    since it was written. An operator reading both panels is reading about the
    same missing outlet, and two phrasings of it read as two different problems.
    """
    client = _client(_state(snapshot, [_cluster(now)]))
    blockers = client.get("/api/blockers").json()
    news_fix = next(f["fix"] for f in blockers["factors"] if f["name"] == "news")
    assert news_fix
    assert client.get(ENDPOINT).json()["stories"][0]["capping"]["fix"] == news_fix


def test_a_corroborated_story_is_not_told_it_needs_a_second_outlet(
        snapshot, now):
    """The capping term is read off the published components, not assumed.

    Four independent outlets on one story leaves corroboration at 1.0, and
    printing "needs a second outlet" there would send the operator after the
    one thing that is already done.
    """
    corroborated = NewsCluster(
        cluster_id="c1", event_class=EventClass.RECALL,
        items=[NewsItem(news_id=f"n{i}", source=src, title=DOWN_STORY,
                        published_ts=now - dt.timedelta(minutes=1),
                        origin_domain=f"{src}.com")
               for i, src in enumerate(
                   ("sec_edgar", "cnbc", "marketwatch", "reuters_business"))])
    body = _client(_state(snapshot, [corroborated])).get(ENDPOINT).json()
    cap = body["stories"][0]["capping"]
    assert cap["value"] == pytest.approx(
        body["stories"][0]["components"][cap["term"]], abs=5e-4), \
        "the capping value is not the published component, rounded"
    assert cap["term"] != "C", (
        "four independent outlets, and the panel still asks for a second one")
    assert "second independent outlet" not in " ".join(
        body["stories"][0]["missing"])


# --------------------------------------------------------- the data haircut
def test_the_data_haircut_is_stated_rather_than_left_to_be_derived(
        snapshot, now):
    """0.097 of news arrives at the bar as 0.061 and nothing said why.

    The data factor was multiplied into the product every cycle, published in
    `/api/blockers` as one factor among four, and the fact that it alone takes
    ~37% off every rating on the page appeared nowhere. Two panels could be
    read and divided; no panel stated it.
    """
    body = _client(_state(snapshot, [_cluster(now)])).get(ENDPOINT).json()
    data = body["data"]
    assert data["measured"] is True
    assert data["haircut"] == pytest.approx(1.0 - data["value"], abs=1e-9)

    story = body["stories"][0]
    assert any("data quality" in m for m in story["missing"]), story["missing"]

    html = _render(body, "x.stories.map(s=>n2tCard(s,x)).join('')")
    assert "data <b>" in html, "the data term is not drawn in the product"


def test_the_product_is_drawn_term_by_term_so_the_haircut_is_visible(
        snapshot, now):
    """news x flow x chart x data, in the order the engine forms it."""
    body = _client(_state(snapshot, [_cluster(now)])).get(ENDPOINT).json()
    html = _render(body, "x.stories.map(s=>n2tCard(s,x)).join('')")
    for term in ("news <b>", "flow <b>", "chart <b>", "data <b>"):
        assert term in html, term
    assert "against the" in html and "% bar" in html


def test_the_gap_to_the_bar_is_published_and_drawn(snapshot, now):
    """"How far off is it" is the operator's next question after "is it enough"."""
    body = _client(_state(snapshot, [_cluster(now)])).get(ENDPOINT).json()
    story = body["stories"][0]
    assert story["gap"] == pytest.approx(
        body["threshold"] - story["combined"], abs=1e-9)
    assert not story["clears"]
    assert "short by" in _render(body, "n2tCard(x.stories[0],x)")


# ------------------------------------------------- never a second decision
def test_the_panel_never_disagrees_with_the_blockers_panel_it_reads(
        snapshot, now):
    """A second implementation of a decision is a second decision.

    This repository has paid for that twice, which is why the panel re-scores
    nothing: it multiplies the confidence `/api/news` published by the factors
    `/api/blockers` published. For the best story on an up view the two must
    therefore produce the same number to the digit `/api/blockers` rounds to.
    If this ever fails, one of the two panels is telling the operator something
    the engine did not say.
    """
    up = _cluster(now, title=UP_STORY, event=EventClass.UNCLASSIFIED)
    client = _client(_state(snapshot, [up], regime=RISING))
    body = client.get(ENDPOINT).json()
    blockers = client.get("/api/blockers").json()

    story = body["stories"][0]
    assert story["direction"] == "up", "this fixture must exercise the up path"
    assert round(story["combined"], 3) == blockers["current_best"]
    assert body["threshold"] == blockers["threshold"]


def test_the_rating_direction_and_band_are_the_ones_the_news_panel_published(
        snapshot, now):
    """Not re-derived here. The dashboard has already shipped a panel that
    resolved direction its own way and then disagreed with the engine it was
    displaying; that is why `direction_for_cluster` exists as one resolver.

    OPENE-1 review (2026-09-27): `/api/news` and `/api/news_to_trade` each
    stamp their own `dt.datetime.now(UTC)` (`news()` in api.py is called a
    second time, in-process, by the `/api/news_to_trade` handler). This test
    used to call both with the real clock running underneath, betting that
    two calls made microseconds apart could never move the continuously
    decaying recency term past the 1e-6 tolerance below. On a quiet host
    that held; on a254f33's full-suite run, with a dozen other worktrees'
    pytest processes competing for CPU, the gap between the two reads
    widened enough to break it -- one failure in 6471 tests, absent when the
    test was re-run alone. Freezing the clock for both calls removes the
    dependence on how fast the host happens to be, rather than loosening the
    tolerance and hiding a real second scorer.
    """
    client = _client(_state(snapshot, [_cluster(now)]))
    with freeze_time(now):
        published = client.get("/api/news").json()
        rows = {r["cluster_id"]: r
                for bucket in ("unscheduled", "unknown", "scheduled")
                for r in published[bucket]}
        stories = client.get(ENDPOINT).json()["stories"]
    for story in stories:
        row = rows[story["cluster_id"]]
        assert story["direction"] == row["direction"]
        assert story["band"] == row["band"]
        assert story["blockers"] == row["blockers"]
        # Frozen above, so this is now bit-for-bit rather than merely close.
        # The tolerance stays: the claim under test is that the panel carries
        # the published reading through rather than deriving its own, and a
        # tolerance of 1e-6 cannot hide a second scorer.
        assert story["news_confidence"] == pytest.approx(
            row["confidence"], abs=1e-6)
        assert set(story["components"]) == set(row["components"])
        for term, value in row["components"].items():
            assert story["components"][term] == pytest.approx(value, abs=1e-6)


def test_a_real_clock_gap_between_the_two_internal_now_reads_must_not_flake_the_comparison(
        snapshot, now):
    """Named after the mistake in the test above: it flaked, once, in
    a254f33's full-suite run (6471 tests, 1 failure, disappeared when the
    test was re-run alone), because the real clock kept running between its
    two internal `dt.datetime.now(UTC)` reads and a busy host widened that
    gap past the 1e-6 tolerance the "D" (recency) component is compared with.
    `news_confidence` itself is rounded to 3 places before it is served
    (``ConfidenceReading.confidence = round(confidence, 3)``,
    tbot/compute/confidence.py) and so almost always absorbs the drift; the
    unrounded "D" entry in ``components`` -- compared in the test above at
    the same 1e-6 tolerance -- does not, and is the actual comparison this
    file's own flake hit.

    This test measures the mechanism deterministically instead of waiting on
    ambient host load: a real 500ms sleep between the two calls -- measured
    on this checkout to move "D" by ~1.6e-5, sixteen times the 1e-6
    tolerance, for this fixture's own RECALL/8-minute/6h-half-life numbers --
    stands in for the scheduling delay a loaded host produced. With the fix
    (the clock frozen for both calls, as above) that real delay must have
    zero effect, because the mocked clock does not advance on its own; only
    `freeze_time` or an explicit `.tick()` moves it.

    Mutation check performed by hand: remove the `with freeze_time(now):`
    wrapper (i.e. reinstate the bug the test above used to have) and this
    test fails on the "D" assertion, every run
    (measured: 0.9846976199791003 != 0.9847138675444763 +/- 1e-06), because
    the injected 500ms sleep now lands on the real clock the handlers read.
    Restoring the wrapper makes it pass again regardless of the sleep.
    """
    client = _client(_state(snapshot, [_cluster(now)]))
    with freeze_time(now):
        published = client.get("/api/news").json()
        time.sleep(0.5)  # the load-induced gap the review caught
        stories = client.get(ENDPOINT).json()["stories"]
    rows = {r["cluster_id"]: r for bucket in ("unscheduled", "unknown", "scheduled")
            for r in published[bucket]}
    assert stories, "fixture produced no story to compare"
    for story in stories:
        row = rows[story["cluster_id"]]
        assert story["components"]["D"] == pytest.approx(
            row["components"]["D"], abs=1e-6), (
            "a real clock gap between the two internal now() reads moved "
            "the comparison past tolerance -- the clock is not frozen for "
            "both calls")


def test_the_chart_is_read_for_the_story_s_own_direction_not_always_up(
        snapshot, now):
    """"Does the chart confirm *this* story" is the question that was asked.

    `/api/blockers` reads the chart for an up view, because it names one
    constraint for the whole cycle. The engine reads it for the direction of
    the thing it is scoring -- `decision.py` calls `regime.factor(direction)`
    -- and a panel that showed the up reading beside a bearish story would tell
    the operator the chart agreed when the engine had been told it did not.
    """
    down = _cluster(now, title=DOWN_STORY, event=EventClass.RECALL)
    client = _client(_state(snapshot, [down], regime=RISING))
    body = client.get(ENDPOINT).json()
    story = body["stories"][0]

    assert story["direction"] == "down"
    assert story["chart"]["verdict"] == "against"
    assert story["chart"]["factor"] == pytest.approx(RISING.factor("down")[0])
    assert story["chart"]["factor"] != pytest.approx(RISING.factor("up")[0])

    html = _render(body, "n2tCard(x.stories[0],x)")
    assert "the chart is against this story" in html


def test_the_chart_reason_is_not_printed_twice_when_it_is_its_own_verdict(
        snapshot, now):
    """Found on the first live run, which is the only place it was visible.

    The card printed the panel's word for the chart's verdict and then the
    engine's own reason for it, joined by a dash. On a story the chart cannot
    check those are the same sentence, and the live panel read "no direction to
    check the chart against — no direction to check the chart against". Every
    test passed: both halves were correct, and only the pair was wrong.
    """
    vague = _cluster(now, title="Tesla to hold its annual shareholder meeting "
                                "in Austin", event=EventClass.UNCLASSIFIED)
    body = _client(_state(snapshot, [vague], regime=RISING)).get(ENDPOINT).json()
    story = body["stories"][0]
    assert story["direction"] == "unclear", "this fixture must exercise the path"
    assert story["chart"]["verdict"] == "no direction"

    html = _render(body, "n2tCard(x.stories[0],x)")
    sentence = "no direction to check the chart against"
    assert html.count(sentence) == 1, html


def test_a_confirming_chart_is_named_as_confirming(snapshot, now):
    """The operator's own words: if the chart is going up, that is the
    confirmation. Rising momentum under an up story is the case that should
    read as agreement, and it is the only one that lifts the product."""
    up = _cluster(now, title=UP_STORY, event=EventClass.UNCLASSIFIED)
    body = _client(_state(snapshot, [up], regime=RISING)).get(ENDPOINT).json()
    story = body["stories"][0]
    assert story["chart"]["verdict"] == "with"
    assert story["chart"]["factor"] > 1.0
    assert "the chart agrees with this story" in _render(
        body, "n2tCard(x.stories[0],x)")


def test_the_panel_does_not_show_a_put_for_a_cluster_whose_negation_leaked(
        snapshot, now):
    """The panel reads direction through the engine's resolver, so the
    resolver's bug was the panel's bug: a "Musk says no" in one headline
    flipped the delivery beat after it, and the card called a bullish story
    bearish and read the chart against it. The operator sees the same fixed
    direction the engine now trades."""
    titles = ("Tesla to cut jobs? Musk says no", "Tesla beats delivery estimates")
    leak = NewsCluster(
        cluster_id="leak", event_class=EventClass.DELIVERIES,
        items=[NewsItem(news_id=f"n{i}", source=o.split(".")[0], title=t,
                        published_ts=now - dt.timedelta(minutes=8), origin_domain=o)
               for i, (o, t) in enumerate(zip(("electrek.co", "cnbc.com"), titles,
                                              strict=True))])
    story = _client(_state(snapshot, [leak], regime=RISING)).get(
        ENDPOINT).json()["stories"][0]
    assert story["direction"] == "up"
    assert story["chart"]["verdict"] == "with"


def test_a_ceo_share_purchase_that_lifts_the_stock_reads_up_on_the_panel(
        snapshot, now):
    """EXEC_CHANGE is UNCLEAR in the prior because a change of executive has no
    established direction, not because its headline cannot have one. The class
    matches any "CEO", so making that prior final showed this card as unclear
    and told the operator a stated rally was no reason to trade."""
    buy = _cluster(now, title="Tesla shares jump after CEO Elon Musk buys $1 billion of stock",
                   event=EventClass.EXEC_CHANGE)
    story = _client(_state(snapshot, [buy], regime=RISING)).get(
        ENDPOINT).json()["stories"][0]
    assert story["direction"] == "up"
    assert story["chart"]["verdict"] == "with"


def test_a_top_engineer_departing_is_unclear_on_the_panel(snapshot, now):
    """Bare "top" used to score bullish, so this card read UP and the panel told
    the operator a departure was a reason to buy calls."""
    exit_ = _cluster(now, title="Tesla's top engineer departs",
                     event=EventClass.EXEC_CHANGE)
    story = _client(_state(snapshot, [exit_], regime=RISING)).get(
        ENDPOINT).json()["stories"][0]
    assert story["direction"] == "unclear"
    assert story["chart"]["verdict"] == "no direction"


def test_the_card_leads_with_the_answer_to_the_question_that_was_asked(
        snapshot, now):
    """"Is this one going to make us buy?" is answered in a sentence, above the
    arithmetic that produced it. A panel that shows only the working makes the
    reader do the last step, which is the step they asked for."""
    body = _client(_state(snapshot, [_cluster(now)])).get(ENDPOINT).json()
    story = body["stories"][0]
    assert story["verdict"]
    assert story["verdict"] in _render(body, "n2tCard(x.stories[0],x)")


# ------------------------------------------------- unknown is never a number
def test_an_unread_chart_is_labelled_rather_than_scored(snapshot, now):
    """The engine carries a missing chart at 1.0 and this carries the same 1.0,
    because carrying a different one would be a second decision. What it must
    not do is print it as a measurement: 100% beside a chart nobody read is a
    claim about the chart."""
    body = _client(_state(snapshot, [_cluster(now)])).get(ENDPOINT).json()
    story = body["stories"][0]
    assert story["chart"]["measured"] is False
    assert story["chart"]["verdict"] == "unread"
    assert "no chart read" in _render(body, "n2tCard(x.stories[0],x)")


def test_a_flow_factor_measured_with_no_chain_fails_rather_than_skips(now):
    """Unknown is not zero and it is not the old optimistic 0.95.

    `/api/blockers` decides what an unmeasurable flow factor is carried through
    the product at, and states it. This reads that decision rather than making
    a second one, and the page prints the word "assumed" beside it.

    This test used to skip whenever the flow factor came back measured. The
    fixture has no chain snapshot, so there is nothing to measure flow against,
    and a measured value here is an invented one: the skip hid exactly that
    regression and reported it as SKIPPED with exit 0.
    """
    body = _client(_state(None, [_cluster(now)])).get(ENDPOINT).json()
    flow = body["flow"]
    assert flow["measured"] is False, (
        "a flow factor was reported as measured with no chain to measure it on")
    assert flow["value"] is None
    assert flow["used"] is not None
    assert flow["used"] != 0.95


def test_an_unread_chain_is_never_rendered_as_a_zero_per_cent_data_factor(now):
    """`/api/blockers` carries an unread chain through its product as 0.0.

    That is right for a product and wrong on a panel: drawn as a haircut it
    reads "the data is bad" when the truth is "no chain was fetched", and the
    two demand opposite responses. It is carried as unmeasured instead, and
    then no product is formed at all -- an unmeasured factor must never produce
    a measured-looking score.
    """
    body = _client(_state(None, [_cluster(now)])).get(ENDPOINT).json()
    assert body["data"]["measured"] is False
    assert body["data"]["value"] is None
    assert body["data"]["haircut"] is None
    story = body["stories"][0]
    assert story["combined"] is None
    assert story["gap"] is None
    assert story["clears"] is False
    assert "no chain was read" in story["verdict"]
    assert "0%" not in _render(body, "n2tCard(x.stories[0],x)")


def test_components_that_were_not_published_cannot_name_a_capping_term():
    """"We cannot say" and "nothing is capping it" are different answers."""
    assert _capping_term(None) is None
    assert _capping_term({}) is None
    assert _capping_term({"R": None, "C": None}) is None
    assert _capping_term({"R": 0.6, "C": 0.36, "D": 0.98})["term"] == "C"
    assert _capping_term({"R": 0.2, "C": 1.0, "D": 0.98})["term"] == "R"
    assert _capping_term({"R": 0.9, "C": 1.0, "D": 0.05})["term"] == "D"


# ------------------------------------------------------ absence is a state
def test_no_story_renders_a_stated_reason_rather_than_an_empty_box(snapshot):
    """"Nothing above the floor" is the common reading and it has more than
    one cause: no feed read at all, an archive with nothing recent in it, and a
    page of message-board chatter are three different situations that a blank
    panel renders identically."""
    body = _client(_state(snapshot, [])).get(ENDPOINT).json()
    assert body["stories"] == []
    assert body["note"], "an empty panel with no stated cause"
    assert "no news clusters at all" in body["note"]


def test_an_archive_is_not_reported_as_breaking_news(snapshot):
    """Measured median item age across eight live sources was 10 days. A story
    outside the window is excluded, and the count of what was excluded is the
    honest reason the panel is empty."""
    old = dt.datetime.now(dt.UTC) - dt.timedelta(days=9)
    body = _client(_state(snapshot, [_cluster(old, minutes=0)])).get(ENDPOINT).json()
    assert body["stories"] == []
    assert "archive, not breaking news" in body["note"]
    assert body["total_clusters"] == 1
    assert body["considered"] == 0


def test_a_stocktwits_only_cluster_on_the_stories_panel_fails_rather_than_skips(
        snapshot, now):
    """StockTwits alone produced most of the recent volume in live testing, and
    at a 0.20 reliability prior it can never clear an action threshold. A panel
    that goes blank on a day of pure chatter hides the reason it is blank.

    This test used to open with ``if body["stories"]: pytest.skip(...)``, and a
    chatter cluster on the stories panel is exactly the regression it exists to
    catch. With ``NewsCluster.is_social_only`` forced to False the chatter
    reached the panel, the test reported SKIPPED and the suite exited 0. The
    fixture is pinned to a social-only source here instead, so if the
    classification drifts the test fails and says which half moved.
    """
    chatter = NewsCluster(cluster_id="s1", event_class=EventClass.UNCLASSIFIED,
                          items=[NewsItem(news_id="s", source="stocktwits",
                                          title="TSLA to the moon",
                                          published_ts=now - dt.timedelta(minutes=2))])
    assert chatter.sources == {"stocktwits"}, (
        "the fixture no longer reads as a StockTwits-only cluster")
    body = _client(_state(snapshot, [chatter])).get(ENDPOINT).json()
    assert not body["stories"], "a stocktwits-only cluster reached the stories panel"
    assert "social chatter" in body["note"]


# --------------------------------------------------- never a live tape
def test_the_panel_never_implies_a_live_tape(snapshot, now):
    """The page polls every five seconds and the loop runs every sixty.

    A panel that implies otherwise invites the operator to watch it for a move
    that cannot appear between polls, and then to read a frozen number as a
    market that has stopped.
    """
    body = _client(_state(snapshot, [_cluster(now)])).get(ENDPOINT).json()
    assert body["cycle_seconds"] == 60.0
    src = _fn("renderNewsToTrade")
    assert "not a live tape" in src
    assert "cycle_age_s" in src, "the age of the reading is never shown"


def test_a_reading_that_spans_two_cycles_says_so(snapshot, now):
    """The news on this panel and the factors beside it must come from one
    cycle. `/api/news` once reported 309 clusters beside an `/api/blockers`
    that had scored 308 of them, which is two panels disagreeing rather than
    one panel being wrong. Both readings are taken inside one request here, and
    whether that held is reported rather than assumed."""
    body = _client(_state(snapshot, [_cluster(now)])).get(ENDPOINT).json()
    assert body["one_cycle"] is True
    assert "one_cycle" in _fn("renderNewsToTrade"), "nothing reads the flag"


def test_the_endpoint_answers_with_nothing_published_at_all():
    """A failing stage is recorded and the loop continues; a panel that raises
    on an empty state is a panel that is blank exactly when the operator is
    first looking at it."""
    r = _client(_state(None, [])).get(ENDPOINT)
    assert r.status_code == 200
    body = r.json()
    assert body["stories"] == []
    assert body["note"]
    assert body["cycle_age_s"] is None


# -------------------------------------- the page reads what the API serves
def _page_reads(prefix: str) -> set[str]:
    src = _fn("n2tBody") + "\n" + _fn("n2tCard") + "\n" + _fn("renderNewsToTrade")
    return set(re.findall(rf"\b{prefix}\.([A-Za-z_][\w]*)", src))


def test_every_field_the_endpoint_serves_has_a_reader_in_the_panel(
        snapshot, now):
    """`refresh_rates` merged with zero callers; `venue_status` was served and
    rendered with nothing writing it. Five instances of the same defect landed
    in one day, and every one had passing tests.

    So both directions are walked here rather than asserted by hand: a key
    added to the payload and to no renderer fails this, and so does a field the
    renderer reads and the payload never carries.
    """
    body = _client(_state(snapshot, [_cluster(now)], regime=RISING)).get(
        ENDPOINT).json()
    served = set(body) - {"stories"}
    read = _page_reads("x")
    assert not served - read, f"served and read by nothing: {sorted(served - read)}"

    story = body["stories"][0]
    served_story = set(story)
    read_story = _page_reads("s")
    assert not served_story - read_story, (
        f"served per story and read by nothing: "
        f"{sorted(served_story - read_story)}")


def test_every_field_the_panel_reads_is_served_by_the_endpoint(snapshot, now):
    """The other direction: a renderer reading a field nobody publishes draws
    `undefined`, which renders as a dash and looks exactly like a measurement
    that came back empty."""
    body = _client(_state(snapshot, [_cluster(now)], regime=RISING)).get(
        ENDPOINT).json()
    assert not _page_reads("x") - set(body) - {"length", "map"}, sorted(
        _page_reads("x") - set(body))
    story = body["stories"][0]
    assert not _page_reads("s") - set(story), sorted(
        _page_reads("s") - set(story))


def test_the_page_fetches_the_endpoint_but_no_longer_renders_it(snapshot, now):
    """UI-8 step 1 (dashboard-and-shadow-learning redesign, 2026-11-05) cut the News tab,
    including this panel's own markup -- deliberately, not the "built, tested, never called"
    accident this test used to guard against (the reflection log had no writer and the
    calibrator had no caller, both with passing tests, and neither was a stated decision).

    The endpoint is still fetched unconditionally in `refresh()`: `renderCalChip` (the header's
    c-cal chip) reads `nw.calendar` and the cycle log reads `n2t.cycle_seconds` for its timing
    column, both unrelated to this panel. `renderNewsToTrade` is left defined (its own tests
    below exercise it directly) but is no longer called, and its markup is gone.
    """
    src = script_source()
    assert ENDPOINT in src, "the page never fetches the endpoint"
    refresh = src.split("async function refresh(")[1]
    assert f'get("{namespaced_path(ENDPOINT)}")' in refresh
    assert "renderNewsToTrade(n2t" not in refresh
    html = INDEX.read_text(encoding="utf-8")
    for element in ('id="n2t"', 'id="t-n2t"', 'id="n2thead"', 'id="n2tnote"'):
        assert element not in html, element


# -------------------------------------------------------------- escaping
def test_a_headline_from_a_feed_cannot_inject_markup(snapshot, now):
    """The injecting party is any of sixteen external RSS feeds, and this page
    is served through a public tunnel. Every string this process did not author
    goes through `esc()` before it reaches the DOM as markup."""
    nasty = _cluster(now, title='Tesla <img src=x onerror="alert(1)"> recall')
    body = _client(_state(snapshot, [nasty])).get(ENDPOINT).json()
    html = _render(body, "n2tCard(x.stories[0],x)")
    assert "<img" not in html
    assert "&lt;img" in html
    assert "onerror=&quot;" in html


def test_the_empty_state_escapes_the_server_authored_note(snapshot):
    """The absent-story sentence is built server-side from feed counts and
    still goes through `esc()`: the rule is the class of string, not the field."""
    body = _client(_state(snapshot, [])).get(ENDPOINT).json()
    body = dict(body, stories=[], note="<script>alert(1)</script>")
    html = _render(body, "(function(){let out='';"
                         "const el={innerHTML:''};"
                         "out=`<div class=\"empty\">${esc(x.note)}</div>`;"
                         "return out})()")
    assert "<script>" not in html


# ------------------------------------------------------------ the pure join
def test_the_join_invents_no_score_when_a_factor_is_missing():
    """The helper is pure and is exercised directly here, because every branch
    that turns an absent factor into a number is a branch that turns "we do not
    know" into a decision."""
    news = {"unscheduled": [{"cluster_id": "c", "headline": "h", "age_s": 60.0,
                             "confidence": 0.5, "direction": "up",
                             "components": {"R": 0.5, "C": 0.5, "D": 1.0},
                             "blockers": [], "band": "watch"}],
            "total_clusters": 1, "fresh_clusters": 1, "social_count": 0,
            "window_hours": 24.0}
    blockers = {"threshold": 0.4, "binding_factor": "news", "factors": [
        {"name": "news", "value": 0.5, "why": "", "fix": ""},
        {"name": "flow", "value": None, "assumed_for_product": 0.5,
         "why": "nothing to measure", "fix": "a liquid contract"},
        {"name": "chart", "value": 1.0, "why": "", "fix": ""},
        {"name": "data", "value": 0.0, "why": "no chain", "fix": "a source"},
    ]}
    chart = {"up": {"factor": 1.05, "why": "with the view", "verdict": "with"}}

    out = _news_to_trade(news, blockers, chart=chart, chart_measured=True,
                         data_measured=False, limit=6)
    assert out["stories"][0]["combined"] is None, "an unread chain scored anyway"
    assert out["data"]["value"] is None

    out = _news_to_trade(news, blockers, chart=chart, chart_measured=True,
                         data_measured=True, limit=6)
    assert out["stories"][0]["combined"] == pytest.approx(0.5 * 0.5 * 1.05 * 0.0)
    assert out["flow"]["used"] == 0.5, "the assumed value is the one blockers stated"
    assert out["flow"]["measured"] is False


def test_the_join_orders_stories_by_the_confidence_that_was_published():
    """Not a new ranking: the same key `/api/news` sorts its own buckets by,
    applied across all three so the operator reads one list."""
    def row(cid, conf, age):
        return {"cluster_id": cid, "headline": cid, "age_s": age,
                "confidence": conf, "direction": "up", "components": {},
                "blockers": []}
    news = {"unscheduled": [row("a", 0.2, 10.0)],
            "unknown": [row("b", 0.6, 300.0)],
            "scheduled": [row("c", 0.4, 30.0)],
            "total_clusters": 3, "fresh_clusters": 3, "social_count": 0}
    blockers = {"threshold": 0.4, "binding_factor": "news", "factors": [
        {"name": "flow", "value": 1.0}, {"name": "data", "value": 1.0}]}
    out = _news_to_trade(news, blockers,
                         chart={"up": {"factor": 1.0, "why": "", "verdict": "neutral"}},
                         chart_measured=True, data_measured=True, limit=6)
    assert [s["cluster_id"] for s in out["stories"]] == ["b", "c", "a"]
