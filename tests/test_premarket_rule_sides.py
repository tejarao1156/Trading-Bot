"""The rule has two sides, and both are pinned.

Build group PM-A, DESIGN-premarket-predictor-2026-09-28 sections 4, 5 and 7. The
first review round found that no test evaluated a NEGATIVE gap through ``decide``
or the recorder, and that every news vote in the suite was a down, unclear or
social cluster: an edit that made every gap-down morning record UP, or that
counted an up-cluster as negative, left all 54 tests green. The study needs both
directions for the base rate, the mirror and the 30-call sample, and a wrong-way
call would be graded as a real miss and end the study in a false ``no_edge`` or
``edge_fade``.

Every test is named after the mistake it guards and was mutation-proven: the
defect reinstated, the named test watched failing, the defect removed.
"""
from __future__ import annotations

import datetime as dt
import json

import pytest
from _premarket_support import (
    MON,
    SESSION,
    SOURCE,
    SYMBOL,
    BarsRead,
    NewsFeedState,
    Providers,
    cluster,
    et,
    gap_quote,
    healthy_feeds,
    make_db,
    minute_series,
    put_row,
    recorder,
    trading_days,
)

from tbot.compute import premarket as pm
from tbot.compute.premarket import NewsVote
from tbot.learning.premarket import analyze, build_view, votes_from_clusters
from tbot.storage import premarket_call as store

CALLED = et(9, 25)


def _news(*votes: tuple[str, float]) -> pm.NewsReading:
    """Healthy feeds and one non-social overnight cluster per ``(direction, conf)``."""
    return pm.read_news(
        [NewsVote(f"c{i}", d, c, et(6, 0), False) for i, (d, c) in enumerate(votes)],
        healthy_feeds(CALLED), SESSION, CALLED)


def _decide(gap: float, *votes: tuple[str, float]) -> pm.Decision:
    return pm.decide(pm.read_gap(gap_quote(gap=gap), SESSION, CALLED), _news(*votes))


# --------------------------------------------------------------- the rule itself
# (gap, news votes, expected call, expected reason)
SIDES = [
    (0.008, (), "up", "follow_gap"),
    (-0.008, (), "down", "follow_gap"),
    (0.008, (("up", 0.30),), "up", "follow_gap"),
    (-0.008, (("down", 0.30),), "down", "follow_gap"),
    (0.008, (("down", 0.30),), "no_call", "news_disagrees"),
    (-0.008, (("up", 0.30),), "no_call", "news_disagrees"),
    # News below the confidence floor is not a vote in either direction.
    (0.008, (("down", 0.10),), "up", "follow_gap"),
    (-0.008, (("up", 0.10),), "down", "follow_gap"),
    # Two clusters that net to the gap's side do not veto.
    (-0.008, (("down", 0.50), ("up", 0.30)), "down", "follow_gap"),
    (-0.008, (("up", 0.50), ("down", 0.30)), "no_call", "news_disagrees"),
    # The 30 bp minimum is symmetric.
    (0.0029, (), "no_call", "small_gap"),
    (-0.0029, (), "no_call", "small_gap"),
    (0.0031, (), "up", "follow_gap"),
    (-0.0031, (), "down", "follow_gap"),
]


@pytest.mark.parametrize("gap,votes,call,reason", SIDES)
def test_a_gap_down_morning_was_called_up_or_vetoed_the_wrong_way(gap, votes, call, reason):
    decision = _decide(gap, *votes)
    assert (decision.call, decision.reason) == (call, reason)
    assert decision.final is True


def test_the_rule_was_not_symmetric_between_a_gap_up_and_a_gap_down():
    """Negating the gap AND the news must negate the call, for every case above.
    A rule that treated one side differently would still pass each row by luck."""
    flip = {"up": "down", "down": "up", "no_call": "no_call"}
    for gap, votes, call, reason in SIDES:
        mirrored = tuple(("down" if d == "up" else "up", c) for d, c in votes)
        again = _decide(-gap, *mirrored)
        assert (again.call, again.reason) == (flip[call], reason), (gap, votes)


def test_positive_news_was_counted_as_negative():
    """An `up` cluster adds its confidence, a `down` cluster subtracts it."""
    assert _news(("up", 0.30)).net == pytest.approx(0.30)
    assert _news(("down", 0.30)).net == pytest.approx(-0.30)
    assert _news(("up", 0.50), ("down", 0.30)).net == pytest.approx(0.20)
    assert _news(("down", 0.50), ("up", 0.30)).net == pytest.approx(-0.20)
    below = _news(("up", 0.10))
    assert below.net == 0.0 and below.up == 1        # counted, but no vote
    reading = _news(("up", 0.30))
    assert [e["direction"] for e in reading.entries] == ["up"]


# ------------------------------------------------------------ through the recorder
def _cycle(tmp_path, gap, clusters=()):
    conn = make_db(tmp_path)
    recorder(conn, Providers(quote=gap_quote(gap=gap), clusters=list(clusters))).run(CALLED)
    return store.get_row(conn, MON, SYMBOL)


UP_NEWS = ("Tesla shares jump after record deliveries beat estimates", "reuters_business")
DOWN_NEWS = ("Tesla stock plunges, deliveries miss estimates", "reuters_business")


def test_a_gap_down_morning_was_recorded_as_an_up_call(tmp_path):
    row = _cycle(tmp_path, -0.008)
    assert (row["call"], row["reason"], row["final"]) == ("down", "follow_gap", 1)
    assert row["gap"] < -0.007 and row["gap_price"] < row["prior_close"]


def test_up_news_against_a_gap_down_did_not_veto_the_call(tmp_path):
    """The veto is against the gap's OWN direction: up news vetoes a gap down."""
    up = cluster("up", *UP_NEWS, et(7, 0))
    (vote,) = votes_from_clusters([up], CALLED)
    assert vote.direction == "up" and vote.confidence >= pm.NEWS_MIN_CONF
    row = _cycle(tmp_path / "a", -0.008, [up])
    assert (row["call"], row["reason"], row["final"]) == ("no_call", "news_disagrees", 1)
    assert row["news_net"] > pm.NEWS_MIN_CONF and row["news_up"] == 1

    # ...the same headline agrees with a gap up, and is not a veto there.
    row = _cycle(tmp_path / "b", 0.008, [up])
    assert (row["call"], row["reason"]) == ("up", "follow_gap")
    assert row["news_net"] > pm.NEWS_MIN_CONF

    # Down news agrees with a gap down, and vetoes a gap up.
    down = cluster("down", *DOWN_NEWS, et(7, 0))
    row = _cycle(tmp_path / "c", -0.008, [down])
    assert (row["call"], row["reason"]) == ("down", "follow_gap")
    assert row["news_net"] < -pm.NEWS_MIN_CONF
    row = _cycle(tmp_path / "d", 0.008, [down])
    assert (row["call"], row["reason"]) == ("no_call", "news_disagrees")


def test_a_down_call_was_graded_as_if_it_were_up(tmp_path):
    """A DOWN call is right when the market falls past the toll, wrong when it rises."""
    assert pm.result_for("down", "down") == "right"
    assert pm.result_for("down", "up") == "wrong"
    assert pm.result_for("up", "up") == "right"
    assert pm.result_for("up", "down") == "wrong"
    for label, end, expected in (("fell", 376.0, "right"), ("rose", 384.0, "wrong")):
        conn = make_db(tmp_path / label)
        p = Providers(quote=gap_quote(gap=-0.008),
                      bars=BarsRead(minute_series(SESSION, open_=380.0, end_close=end),
                                    SOURCE))
        r = recorder(conn, p)
        r.run(CALLED)
        r.run(et(9, 47))
        row = store.get_row(conn, MON, SYMBOL)
        assert (row["call"], row["result"]) == ("down", expected), label


# ------------------------------------------- what the row records about the news
def test_the_social_and_cluster_columns_recorded_the_wrong_votes(tmp_path):
    """The social tally and the cluster list are recorded per direction, apart from
    the votes: a swapped or dropped column would turn every social stratum and the
    audit trail into noise."""
    seen = et(7, 0)
    clusters = [
        cluster("n-up", "TSLA surges on strong earnings beat", "reuters_business", seen),
        cluster("n-dn", "Tesla recalls 500,000 vehicles over brake defect", "sec_edgar",
                et(6, 0)),
        cluster("n-un", "Tesla holds annual meeting", "reuters_business", seen),
        # Different ages give each social cluster its own confidence, so a column
        # read from the wrong tally cannot match by coincidence.
        cluster("s-up1", "TSLA surges on strong earnings beat", "stocktwits", et(4, 0)),
        cluster("s-up2", "TSLA rallies higher, record deliveries beat", "stocktwits",
                et(6, 30)),
        cluster("s-dn", "TSLA tumbles after recall", "stocktwits", et(8, 30)),
        cluster("s-un", "TSLA to the moon", "stocktwits", et(9, 20)),
    ]
    votes = {v.cluster_id: v for v in votes_from_clusters(clusters, CALLED)}
    assert {k: (v.direction, v.social) for k, v in votes.items()} == {
        "n-up": ("up", False), "n-dn": ("down", False), "n-un": ("unclear", False),
        "s-up1": ("up", True), "s-up2": ("up", True), "s-dn": ("down", True),
        "s-un": ("unclear", True)}

    social = [votes[k].confidence for k in ("s-up1", "s-up2", "s-dn", "s-un")]
    assert len({round(c, 6) for c in social}) == 4, "the fixture must tell the tallies apart"

    row = _cycle(tmp_path, 0.008, clusters)
    assert (row["call"], row["reason"]) == ("up", "follow_gap")
    assert (row["news_up"], row["news_down"], row["news_unclear"]) == (1, 1, 1)
    assert (row["social_up"], row["social_down"], row["social_unclear"]) == (2, 1, 1)
    assert row["social_up_conf"] == pytest.approx(
        votes["s-up1"].confidence + votes["s-up2"].confidence)
    assert row["social_down_conf"] == pytest.approx(votes["s-dn"].confidence)
    assert row["social_unclear_conf"] == pytest.approx(votes["s-un"].confidence)
    assert row["news_net"] == pytest.approx(
        votes["n-up"].confidence - votes["n-dn"].confidence)

    listed = json.loads(row["news_clusters_json"])
    assert [e["cluster_id"] for e in listed] == ["n-dn", "n-un", "n-up"]   # no social
    assert {e["cluster_id"]: (e["direction"], e["confidence"]) for e in listed} == {
        k: (votes[k].direction, votes[k].confidence) for k in ("n-up", "n-dn", "n-un")}
    assert all(e["first_seen"] for e in listed)


# ------------------------------------------------------------------ the strata
def _seed_strata(conn, rows):
    """``rows`` = [(call, right?, fields)]; a right call moves 1% its way."""
    days = trading_days(len(rows))
    for day, (call, right, fields) in zip(days, rows, strict=True):
        way = 0.01 if call == "up" else -0.01
        put_row(conn, day, call=call, move=way if right else -way, fields=fields)


def _strata(conn):
    report = analyze(store.rows_for(conn, SYMBOL))
    assert report.descriptives is not None
    return {(s.name, s.bucket): s for s in report.descriptives.strata}


def test_the_gex_stratum_split_on_the_wrong_side_of_zero_gamma(tmp_path):
    """Above zero gamma = the pre-market print is above the level; unknown when the
    level is unusable or missing, never a side."""
    conn = make_db(tmp_path)
    above = {"gex_usable": 1, "gex_why": None, "zero_gamma_level": 350.0, "gap_price": 380.0}
    below = {"gex_usable": 1, "gex_why": None, "zero_gamma_level": 400.0, "gap_price": 380.0}
    unusable = {"gex_usable": 0, "gex_why": "gex_stale", "zero_gamma_level": 350.0,
                "gap_price": 380.0}
    rows = ([("up", i < 20, above) for i in range(30)]          # 20 right
            + [("up", i < 12, below) for i in range(20)]        # 12 right
            + [("up", i < 5, unusable) for i in range(10)])     # 5 right
    _seed_strata(conn, rows)
    strata = _strata(conn)
    a = strata[("gex", "above_zero_gamma")]
    assert (a.n, a.verdict, a.right) == (30, "descriptive", 20)
    assert (strata[("gex", "below_zero_gamma")].n,
            strata[("gex", "below_zero_gamma")].verdict) == (20, "insufficient")
    assert strata[("gex", "gex_unknown")].n == 10
    assert set(b for (n, b) in strata if n == "gex") == {
        "above_zero_gamma", "below_zero_gamma", "gex_unknown"}


def test_the_social_stratum_counted_a_tie_or_the_wrong_side_as_agreement(tmp_path):
    """Agrees = social's net lean points the way the call points; a tie or no
    directional posts is silent. A DOWN call agrees with net-down social."""
    conn = make_db(tmp_path)
    up_lean = {"social_up": 1, "social_up_conf": 0.3, "social_down": 0, "social_down_conf": 0.0}
    dn_lean = {"social_up": 0, "social_up_conf": 0.0, "social_down": 1, "social_down_conf": 0.3}
    rows = (
        [("up", i < 14, up_lean) for i in range(18)]            # agrees: 14 right
        + [("down", i < 10, dn_lean) for i in range(12)]        # agrees: 10 right
        + [("up", i < 9, dn_lean) for i in range(17)]           # opposes: 9 right
        + [("down", i < 5, up_lean) for i in range(13)])        # opposes: 5 right
    _seed_strata(conn, rows)
    strata = _strata(conn)
    agrees, opposes = strata[("social", "agrees")], strata[("social", "opposes")]
    assert (agrees.n, agrees.verdict, agrees.right) == (30, "descriptive", 24)
    assert (opposes.n, opposes.verdict, opposes.right) == (30, "descriptive", 14)
    assert ("social", "silent") not in strata

    # A tie (equal up and down weight) and a silent room are both `silent`.
    conn2 = make_db(tmp_path / "b")
    tie = {"social_up": 1, "social_up_conf": 0.3, "social_down": 1, "social_down_conf": 0.3}
    quiet = {"social_up": 0, "social_up_conf": 0.0, "social_down": 0, "social_down_conf": 0.0}
    _seed_strata(conn2, [("down" if i % 2 else "up", i % 3 != 0, tie if i < 30 else quiet)
                         for i in range(60)])
    strata2 = _strata(conn2)
    assert set(b for (n, b) in strata2 if n == "social") == {"silent"}
    assert strata2[("social", "silent")].n == 60


def test_the_event_stratum_read_an_unrecorded_morning_as_an_event_free_one(tmp_path):
    """`[]` is a recorded quiet morning, NULL is a morning nobody asked about."""
    conn = make_db(tmp_path)
    event = {"events_json": json.dumps([{"name": "CPI", "kind": "macro",
                                         "at": "2026-06-02T08:30:00-04:00",
                                         "confirmed": True}])}
    quiet = {"events_json": "[]"}
    rows = ([("up", i < 18, event) for i in range(30)]           # 18 right
            + [("up", i < 7, quiet) for i in range(20)]          # 7 right
            + [("up", i < 4, {"events_json": None}) for i in range(10)])
    _seed_strata(conn, rows)
    strata = _strata(conn)
    e = strata[("event", "event_morning")]
    assert (e.n, e.verdict, e.right) == (30, "descriptive", 18)
    assert strata[("event", "no_event")].n == 20
    assert strata[("event", "events_unknown")].n == 10


# ------------------------------------------------------------------- the view
def test_an_unknown_news_reading_was_rendered_as_zero(tmp_path):
    """Silent feeds render `news_net` as unknown (None); healthy feeds with nothing
    in the window render a REAL 0.0. Zero and unknown are different facts."""
    conn = make_db(tmp_path)
    stale = lambda at: [NewsFeedState("reuters_business", False,   # noqa: E731
                                      at - dt.timedelta(hours=3))]
    recorder(conn, Providers(quote=gap_quote(), feeds_fn=stale)).run(CALLED)
    today = build_view(conn, et(9, 27)).today
    news = next(i for i in today.inputs if i.name == "news_net")
    assert news.value is None and news.usable is False and news.why

    conn2 = make_db(tmp_path / "b")
    recorder(conn2, Providers(quote=gap_quote())).run(CALLED)
    news2 = next(i for i in build_view(conn2, et(9, 27)).today.inputs
                 if i.name == "news_net")
    assert news2.value == 0.0 and news2.value is not None and news2.usable is True
