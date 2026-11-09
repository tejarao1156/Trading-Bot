"""The sidecar, whole: the real gate, a real ledger, a fake clock, no network (LLM-JEV).

A :class:`~_jev_support.Rig` builds a REAL ``Shadow`` over the REAL ``LiveGate`` and
a real ``SpendLedger`` on temporary files; ``respx`` stands in for the one provider
host. So every assertion about what was or was not sent is an assertion about the
gate doing its job, not about a stub. Every test is named after the mistake it
prevents.
"""
from __future__ import annotations

import ast
import datetime as dt
import importlib.util
import json
import logging
import pathlib
import sqlite3
import sys

import httpx
import pytest
import respx
from _jev_support import (
    KEY,
    Rig,
    add_cluster,
    add_spot,
    build_rig,
    decision_answers,
    drive_log,
    et,
)
from _llm_gate_support import CHAT_URL, DECISION_URL, JEV, MON, decision_reply_body

from tbot.llm.hours import Use
from tbot.llm.jev_inputs import FAIL_CLOSED_SOURCES
from tbot.llm.shadow import ASKS_PER_PASS, PREOPEN_TOP_N, SidecarLock, load_key

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "llm_shadow.py"
WEEKEND = dt.date(2026, 10, 4)


def story(n: int, *, source: str = "sec_edgar", conf: float | None = None,
          recorded: dt.datetime | None = None, title: str | None = None):
    """``(cluster_id, kwargs)`` for add_cluster: one allowed headline per story."""
    when = recorded or et(20, 0, day=WEEKEND)
    return (f"c{n}", dict(
        confidence=conf if conf is not None else 0.9 - n * 0.01, recorded_at=when,
        members=[(source, title or f"Tesla files filing number {n} about deliveries",
                  "sec.gov", when)]))


def seed(rig: Rig, n: int, **kw) -> None:
    for i in range(n):
        cid, args = story(i, **kw)
        add_cluster(rig.ledger_path, cid, **args)


def reply_with(word: str = "yes", confidence: float = 0.8):
    def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=decision_reply_body(
            answers=decision_answers(word, confidence)))
    return respond


def views(rig: Rig, where: str = "") -> list[dict]:
    conn = sqlite3.connect(rig.data_dir / "llm.sqlite3")
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute("SELECT * FROM jev_view" + (f" WHERE {where}" if where else "")
                            + " ORDER BY asked_at, subject").fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def calls(rig: Rig, where: str = "") -> list[dict]:
    conn = sqlite3.connect(rig.data_dir / "llm.sqlite3")
    conn.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in conn.execute(
            "SELECT * FROM llm_call" + (f" WHERE {where}" if where else ""))]
    finally:
        conn.close()


def bodies(route) -> list[dict]:
    return [json.loads(c.request.content) for c in route.calls]


@pytest.fixture
def provider():
    with respx.mock(assert_all_called=False) as mock:
        yield mock.post(DECISION_URL).mock(side_effect=reply_with("yes"))


# ----------------------------------------------------------------- the key
def test_the_sidecar_asked_without_a_key(tmp_path, monkeypatch, provider):
    rig = build_rig(tmp_path, monkeypatch, key=None)
    seed(rig, 3)
    report = rig.shadow.run_pass()
    assert report.state == "NO_KEY" and "OPENROUTER_SHADOW_KEY" in report.reason
    assert provider.call_count == 0
    assert rig.board()["state"] == "NO_KEY", "no key: the sidecar idles and SAYS so"
    assert views(rig) == []


def test_a_distinct_shadow_key_is_preferred_over_the_bots_own():
    key, problem = load_key(environ={"OPENROUTER_SHADOW_KEY": "or-same-value-123456",
                                     "OPENROUTER_API_KEY": "or-other"})
    assert key == "or-same-value-123456" and problem == ""


def test_the_sidecar_fell_back_to_the_bots_key_when_its_own_was_missing():
    """Operator's own choice, 8 Nov 2026, made after hearing the tradeoff: no distinct
    shadow key -> use the bot's own, never refuse."""
    key, problem = load_key(environ={"OPENROUTER_API_KEY": "or-bots-key-123456",
                                     "TYPESAFE_API_KEY": "ts-123456"})
    assert key == "or-bots-key-123456" and problem == ""


def test_the_sidecar_fell_back_to_the_bots_key_when_its_own_equalled_it():
    """Same fallback, reached the other way: a shadow key IS set but it equals the
    bot's own -- resolve_shadow_key refuses it exactly as before, and THIS function
    still falls back to the bot's key rather than refusing outright."""
    key, problem = load_key(environ={"OPENROUTER_SHADOW_KEY": "or-same-value-123456",
                                     "OPENROUTER_API_KEY": "or-same-value-123456"})
    assert key == "or-same-value-123456" and problem == ""


def test_neither_key_present_is_refused():
    key, problem = load_key(environ={})
    assert key == "" and "OPENROUTER_SHADOW_KEY" in problem and "OPENROUTER_API_KEY" in problem


def test_the_sidecar_read_a_dotenv_or_wrote_the_environment():
    """Structural: no dotenv import, no read of a file named ``.env``, no write to the
    process environment, in any module the sidecar loads."""
    offenders = []
    for name in ("shadow", "jev_view", "jev_store", "jev_grade", "jev_inputs", "jev_board"):
        path = SRC / "llm" / f"{name}.py"
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                names = [a.name for a in node.names] + [getattr(node, "module", "") or ""]
                if any("dotenv" in n for n in names):
                    offenders.append(f"{name}:{node.lineno} imports dotenv")
            if isinstance(node, ast.Constant) and node.value == ".env":
                offenders.append(f"{name}:{node.lineno} names .env")
            if (isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Subscript) and ast.unparse(t.value) == "os.environ"
                    for t in node.targets)):
                offenders.append(f"{name}:{node.lineno} writes os.environ")
            if isinstance(node, ast.Call) and ast.unparse(node.func) in (
                    "os.putenv", "os.environ.update", "os.environ.setdefault", "os.unsetenv"):
                offenders.append(f"{name}:{node.lineno} writes the environment")
    assert not offenders, offenders


def test_the_key_was_printed_or_stored(tmp_path, monkeypatch, provider, caplog):
    caplog.set_level(logging.DEBUG)
    rig = build_rig(tmp_path, monkeypatch)
    seed(rig, 2)
    rig.shadow.run_pass()
    rig.shadow.run_pass()
    assert provider.call_count >= 1
    for request in (c.request for c in provider.calls):
        assert KEY in request.headers["authorization"]
        assert KEY not in request.content.decode()
    haystack = "\n".join(r.getMessage() for r in caplog.records)
    assert KEY not in haystack and "or-test-shadow" not in haystack
    for path in rig.data_dir.iterdir():
        assert KEY.encode() not in path.read_bytes(), f"{path.name} holds the key"
    for line in (rig.data_dir / "llm.sqlite3-wal",):
        if line.exists():
            assert KEY.encode() not in line.read_bytes()
    assert KEY not in repr(rig.shadow.client), "the client's repr leaks the key"


# --------------------------------------------------------------- the lock, MiMo
def test_a_second_sidecar_held_the_same_gate(tmp_path, monkeypatch):
    first = build_rig(tmp_path, monkeypatch)
    other = first.shadow.__class__(
        data_dir=first.data_dir, ledger_path=first.ledger_path,
        settings_fn=first.shadow.settings_fn, key=KEY)
    assert other.start() == "another sidecar holds llm.lock"
    assert other.store is None and other.client is None, "it opened nothing"
    first.shadow.close()
    assert SidecarLock(first.data_dir / "llm.lock").acquire() is True


def test_a_start_that_failed_halfway_kept_the_lock(tmp_path, monkeypatch):
    """A start that cannot finish gives back what it took: the lock and the files."""
    import tbot.llm.shadow as shadow_mod

    rig = build_rig(tmp_path, monkeypatch, start=False)

    def boom(*a, **k):
        raise RuntimeError("the spend file is damaged")

    monkeypatch.setattr(shadow_mod, "SpendLedger", boom)
    assert rig.shadow.start() == "could not start: RuntimeError"
    assert rig.shadow.store is None and rig.shadow.client is None
    other = SidecarLock(rig.data_dir / "llm.lock")
    assert other.acquire() is True, "the failed start still holds llm.lock"
    other.release()


def test_mimo_was_called_by_the_sidecar(tmp_path, monkeypatch):
    with respx.mock(assert_all_called=False) as mock:
        decision = mock.post(DECISION_URL).mock(side_effect=reply_with("yes"))
        chat = mock.post(CHAT_URL).mock(return_value=httpx.Response(200, json={}))
        rig = build_rig(tmp_path, monkeypatch, llm_mimo_enabled=True)
        seed(rig, 3)
        rig.shadow.run_pass()
        assert decision.call_count == 3 and chat.call_count == 0
    names = {c["model_id"] for c in calls(rig)}
    assert names == {JEV}, "the spend ledger names no other model"


# ----------------------------------------------------------- what is asked
def test_a_pre_open_pass_asked_a_social_post_and_an_unchecked_source(tmp_path, monkeypatch,
                                                                    provider):
    """Only first-party, government and wire headlines may leave the machine until the
    operator decides the rest; a cluster with no such member is not asked at all."""
    rig = build_rig(tmp_path, monkeypatch)
    when = et(20, 0, day=WEEKEND)
    add_cluster(rig.ledger_path, "social", confidence=0.95, recorded_at=when,
                members=[("stocktwits", "$TSLA to the moon", "stocktwits.com", when)])
    add_cluster(rig.ledger_path, "outlet", confidence=0.94, recorded_at=when,
                members=[("bing_news", "Tesla stock jumps on analyst note", "bing.com", when)])
    add_cluster(rig.ledger_path, "mixed", confidence=0.80, recorded_at=when, members=[
        ("stocktwits", "$TSLA squeeze incoming!!", "stocktwits.com", when),
        ("pr_newswire", "Tesla announces Q3 delivery report date", "prnewswire.com", when)])
    rig.shadow.run_pass()
    assert provider.call_count == 1
    (body,) = bodies(provider)
    assert "Q3 delivery report" in body["state"]
    assert "moon" not in body["state"] and "squeeze" not in body["state"]
    assert "bing" not in body["state"]
    assert FAIL_CLOSED_SOURCES.isdisjoint({"stocktwits", "bing_news"})


def test_a_pre_open_pass_burst_past_the_hourly_cap_and_burned_the_stories(tmp_path, monkeypatch,
                                                                         provider):
    """Twelve stories, a gate that allows six NEWS calls an hour: six go now, none is
    refused-and-burned, and the other six go once the hour has passed."""
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    seed(rig, 15)
    for _ in range(5):
        rig.shadow.run_pass()
        rig.clock.set(rig.clock.now + dt.timedelta(seconds=30))
    assert provider.call_count == 6
    assert len(views(rig)) == 6 and {v["status"] for v in views(rig)} == {"ANSWERED"}
    assert {v["phase"] for v in views(rig)} == {"preopen"}
    assert calls(rig, "state='REFUSED'") == [], "a refusal was spent on a story"
    rig.at(9, 5)
    for _ in range(5):
        rig.shadow.run_pass()
        rig.clock.set(rig.clock.now + dt.timedelta(seconds=30))
    assert provider.call_count == PREOPEN_TOP_N == 12
    assert len(views(rig)) == 12
    rig.at(9, 20)
    rig.shadow.run_pass()
    assert provider.call_count == 12, "the thirteenth story is not in the top twelve"
    ranked = [v["subject"] for v in views(rig)]
    assert len(set(ranked)) == 12


def test_a_mondays_pre_open_dropped_the_weekends_news(tmp_path, monkeypatch, provider):
    """Friday evening's filing is 65 hours old at 08:00 Monday and is still the news
    since the last close: the age limit is measured from that close, not from 18 hours."""
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    friday = dt.date(2026, 10, 2)
    when = et(17, 5, day=friday)
    add_cluster(rig.ledger_path, "weekend", confidence=0.4, recorded_at=when,
                members=[("sec_edgar", "Tesla files a Friday evening 8-K", "sec.gov", when)])
    thursday = et(10, 0, day=dt.date(2026, 10, 1))
    add_cluster(rig.ledger_path, "stale", confidence=0.9, recorded_at=thursday,
                members=[("sec_edgar", "Tesla filed something last Thursday", "sec.gov",
                          thursday)])
    rig.shadow.run_pass()
    assert provider.call_count == 1
    assert "Friday evening" in bodies(provider)[0]["state"]


def test_a_slowly_built_story_was_never_asked_because_it_was_first_seen_hours_ago(
        tmp_path, monkeypatch, provider):
    """A cluster first written at 09:35 that crosses 0.20 and gains a headline at 11:50
    is a fresh story at 12:00: freshness is its newest headline, not its first write."""
    rig = session_rig(tmp_path, monkeypatch)
    add_cluster(rig.ledger_path, "slow", confidence=0.31, recorded_at=et(9, 35),
                members=[("sec_edgar", "Tesla files a routine form early", "sec.gov", et(9, 35)),
                         ("pr_newswire", "Tesla announces a new Supercharger milestone",
                          "prnewswire.com", et(11, 50))])
    rig.at(12, 0)
    rig.shadow.run_pass()
    assert provider.call_count == 1
    state = bodies(provider)[0]["state"]
    assert "Supercharger" in state and "routine form" not in state


def test_the_sidecar_loop_ran_until_asked_to_stop(tmp_path, monkeypatch, provider):
    """``serve`` runs passes and returns only when its stop event is set."""
    import threading

    rig = build_rig(tmp_path, monkeypatch)
    seed(rig, 1)
    stop = threading.Event()
    done = threading.Thread(target=rig.shadow.serve, args=(stop,),
                            kwargs={"interval_s": 0.01}, daemon=True)
    done.start()
    for _ in range(500):
        if rig.shadow.loop_n >= 3:
            break
        threading.Event().wait(0.01)
    assert rig.shadow.loop_n >= 3 and done.is_alive(), "the loop returned unasked"
    stop.set()
    done.join(timeout=5)
    assert not done.is_alive()
    assert provider.call_count == 1


def test_an_unwritable_board_stopped_the_sidecar(tmp_path, monkeypatch, provider):
    rig = build_rig(tmp_path, monkeypatch)
    seed(rig, 2)
    rig.board_path.mkdir()                       # the board cannot be replaced
    report = rig.shadow.run_pass()
    assert provider.call_count == 2, "the asks still happened and were recorded"
    assert any("board not written" in e for e in report.errors)
    assert len(views(rig)) == 2
    rig.board_path.rmdir()
    rig.shadow.run_pass()
    assert rig.board()["counts"]["ANSWERED"] == 2


def test_the_same_story_was_sent_to_the_model_every_cycle(tmp_path, monkeypatch, provider):
    rig = build_rig(tmp_path, monkeypatch)
    seed(rig, 3)
    for _ in range(10):
        rig.shadow.run_pass()
        rig.clock.set(rig.clock.now + dt.timedelta(seconds=30))
    assert provider.call_count == 3
    assert len(calls(rig)) == 3


def test_a_story_whose_cluster_id_changed_was_asked_again(tmp_path, monkeypatch, provider):
    rig = build_rig(tmp_path, monkeypatch)
    cid, args = story(0)
    add_cluster(rig.ledger_path, cid, **args)
    rig.shadow.run_pass()
    assert provider.call_count == 1
    # the cluster is re-keyed (a new id) and has grown: same headline hash
    add_cluster(rig.ledger_path, "renamed", confidence=0.95, recorded_at=et(20, 5, day=WEEKEND),
                members=[*args["members"],
                         ("sec_edgar", "Tesla files a second filing today", "sec.gov",
                          et(20, 5, day=WEEKEND))])
    rig.clock.set(rig.clock.now + dt.timedelta(seconds=30))
    rig.shadow.run_pass()
    assert provider.call_count == 1, "one story, asked once"


def test_a_restarted_sidecar_asked_the_model_again(tmp_path, monkeypatch, provider):
    rig = build_rig(tmp_path, monkeypatch)
    seed(rig, 3)
    rig.shadow.run_pass()
    assert provider.call_count == 3
    rig.shadow.close()
    again = rig.shadow.__class__(
        data_dir=rig.data_dir, ledger_path=rig.ledger_path,
        settings_fn=rig.shadow.settings_fn, key=KEY)
    assert again.start() == ""
    try:
        again.run_pass()
        again.run_pass()
    finally:
        again.close()
    assert provider.call_count == 3, "a restart re-sent a paid-for question"
    assert len(views(rig)) == 3


def test_a_view_left_pending_by_a_crash_was_sent_again(tmp_path, monkeypatch, provider):
    rig = build_rig(tmp_path, monkeypatch, start=False)
    cid, args = story(0)
    add_cluster(rig.ledger_path, cid, **args)
    # a previous process wrote the PENDING row and died before the reply
    from tbot.llm.jev_store import JevStore
    from tbot.llm.jev_view import PROMPT_VERSION

    seeded = JevStore(rig.data_dir / "llm.sqlite3")
    story_key = seeded.story_key_for(
        [__import__("hashlib").sha1(args["members"][0][1].encode()).hexdigest()[:16]], MON)
    seeded.begin(subject=f"news|{story_key}", phase="preopen", kind="news", market_date=MON,
                 asked_at=et(7, 59), prompt_version=PROMPT_VERSION, state_text="{}",
                 call_key="x")
    seeded.close()
    assert rig.shadow.start() == ""
    rig.shadow.run_pass()
    row = views(rig)[0]
    assert (row["status"], row["reason"]) == ("MISSED", "LOST_RESTART")
    assert provider.call_count == 0, "a lost view was re-asked"


# ---------------------------------------------------- through the gate, only
def test_a_model_call_was_sent_outside_the_window(tmp_path, monkeypatch, provider):
    rig = build_rig(tmp_path, monkeypatch, now=et(3, 0))
    seed(rig, 2)
    assert rig.shadow.run_pass().state == "IDLE"
    rig.at(15, 45)
    report = rig.shadow.run_pass()
    assert report.state in ("IDLE", "NO_PLAN")
    rig.at(18, 0)
    assert rig.shadow.run_pass().state == "IDLE"
    sat = dt.date(2026, 10, 3)
    rig.clock.set(et(10, 0, day=sat))
    assert rig.shadow.run_pass().reason == "no session today"
    assert provider.call_count == 0


def test_a_request_left_the_sidecar_without_a_reservation(tmp_path, monkeypatch, provider):
    """Every request that reached the host has a settled reservation behind it, under
    the pinned id, and the gate that made it is the live gate whose owner proof is the
    sidecar's own lock: let go of the lock and the GATE (not a pre-check) refuses."""
    from tbot.llm.gate import LiveGate
    from tbot.llm.hours import Phase
    from tbot.llm.jev_view import Kind
    from tbot.llm.shadow import PassReport

    rig = build_rig(tmp_path, monkeypatch)
    seed(rig, 4)
    rig.shadow.run_pass()
    assert isinstance(rig.shadow.client.gate, LiveGate)
    rows = calls(rig, "state='SETTLED'")
    assert provider.call_count == len(rows) == 4
    for row in rows:
        assert row["model_id"] == JEV and row["use"] == "NEWS" and row["route"] == "decision"
        assert row["reserved_micro_usd"] > 0 and row["prompt_sha256"] and row["http_status"] == 200
    rig.shadow.lock.release()
    report = PassReport(at=rig.clock.now)
    sent = rig.shadow._send(report, Kind.NEWS, Phase.SESSION, "news|manual", '{"x":1}', MON)
    assert sent is False and report.deferred == 1 and report.reason == "NOT_SENT:NOT_OWNER"
    assert provider.call_count == 4, "a request left without the lock"
    assert views(rig, "subject='news|manual'") == [], "the pending row was withdrawn"


def test_a_reservation_left_by_a_crash_stayed_reserved_forever(tmp_path, monkeypatch, provider):
    """A RESERVED row from a dead process can no longer be waited for: at boot it is
    UNKNOWN (still counted at its reservation) and nothing is re-sent."""
    rig = build_rig(tmp_path, monkeypatch, start=False)
    from tbot.llm.spend import open_llm_db

    conn = open_llm_db(rig.data_dir / "llm.sqlite3")
    conn.execute(
        "INSERT INTO llm_call (call_key, market_date, model_id, route, use, requested_at_utc,"
        " state, reserved_micro_usd, reserved_tokens) VALUES"
        " ('orphan', '2026-10-05', ?, 'decision', 'NEWS', ?, 'RESERVED', 42, 1256)",
        (JEV, (rig.clock.now - dt.timedelta(seconds=5)).astimezone(dt.UTC)
         .strftime("%Y-%m-%dT%H:%M:%S.%fZ")))
    conn.close()
    assert rig.shadow.start() == ""
    (row,) = calls(rig, "call_key='orphan'")
    assert (row["state"], row["outcome"], row["reserved_micro_usd"]) == (
        "UNKNOWN", "ORPHAN_SWEPT", 42)
    assert provider.call_count == 0


def test_the_llm_off_file_stopped_the_next_call_without_a_restart(tmp_path, monkeypatch,
                                                                  provider):
    rig = build_rig(tmp_path, monkeypatch)
    seed(rig, 6)
    rig.shadow.run_pass()
    assert provider.call_count == ASKS_PER_PASS
    (rig.data_dir / "llm.off").write_text("")
    report = rig.shadow.run_pass()
    assert report.state == "KILLED"
    assert provider.call_count == ASKS_PER_PASS
    (rig.data_dir / "llm.off").unlink()
    rig.shadow.run_pass()
    assert provider.call_count == 6, "removing the file resumed it, still without a restart"


def test_a_view_was_asked_when_no_plan_had_been_written_before_the_open(tmp_path, monkeypatch,
                                                                       provider):
    rig = build_rig(tmp_path, monkeypatch, now=et(9, 45))
    seed(rig, 2)
    report = rig.shadow.run_pass()
    assert report.state == "NO_PLAN" and "no plan row" in report.reason
    assert provider.call_count == 0
    assert calls(rig) == [] or all(c["state"] != "SETTLED" for c in calls(rig))


def test_the_days_dollar_ceiling_was_a_hope_and_not_software(tmp_path, monkeypatch, provider):
    """$0.10 a day is the default ceiling and is what the plan holds the worst case
    under; a tiny ceiling scales the day's caps down and the gate keeps to them."""
    rig = build_rig(tmp_path, monkeypatch)
    assert rig.shadow.settings_fn().day_usd_micro == 100_000
    rig.shadow.run_pass()
    plan = rig.shadow.spend.read_plan(MON)
    assert plan is not None and plan.armed and plan.held_usd_micro <= 100_000
    assert list(plan.held_by_model) == [JEV], "the held budget names Jev and no other model"

    small = tmp_path / "small"
    small.mkdir()
    tight = build_rig(small, monkeypatch, llm_day_ceiling_usd=0.0004)
    seed(tight, 12)
    for _ in range(4):
        tight.shadow.run_pass()
        tight.clock.set(tight.clock.now + dt.timedelta(seconds=30))
    plan = tight.shadow.spend.read_plan(MON)
    assert plan is not None and plan.held_usd_micro <= 400
    sent = [c for c in calls(tight) if c["state"] in ("RESERVED", "SETTLED", "UNKNOWN")]
    assert 0 < len(sent) <= plan.cap_for(Use.NEWS) < 24, "the plan scaled the caps down"
    spent = sum(c["settled_micro_usd"] or c["reserved_micro_usd"] for c in sent)
    assert spent <= 400, f"{spent} micro-dollars against a 400 ceiling"


def test_a_use_cap_refusal_burned_the_story_silently(tmp_path, monkeypatch, provider):
    """The plan's NEWS cap is four: the fifth story is MISSED with the reason, the
    request never left, and the count says so."""
    rig = build_rig(tmp_path, monkeypatch, llm_cap_news=4)
    seed(rig, 5)
    report = rig.shadow.run_pass()
    report2 = rig.shadow.run_pass()
    assert provider.call_count == 4
    missed = [v for v in views(rig) if v["status"] == "MISSED"]
    assert [m["reason"] for m in missed] == ["NOT_SENT:USE_CAP"]
    assert report.answered == 4 and report2.missed == 1


def test_a_circuit_breaker_open_burned_every_story(tmp_path, monkeypatch):
    """Three failures open the breaker; the stories after it are NOT burned: their
    pending rows are withdrawn and the next pass asks them."""
    with respx.mock(assert_all_called=False) as mock:
        route = mock.post(DECISION_URL).mock(return_value=httpx.Response(
            503, json={"error": {"code": 503, "message": "down"}}))
        rig = build_rig(tmp_path, monkeypatch)
        seed(rig, 6)
        report = rig.shadow.run_pass()
        assert route.call_count == 3, "the breaker opened after three failures"
        assert report.deferred >= 1
        rows = views(rig)
        assert [r["reason"] for r in rows if r["status"] == "MISSED"] \
            .count("HTTP_5XX") == 3
        assert len(rows) == 3, "the stories behind the breaker were not burned"


# ------------------------------------------------------------ answers recorded
def test_a_jev_parse_failure_defaulted_to_yes_in_the_sidecar(tmp_path, monkeypatch):
    with respx.mock(assert_all_called=False) as mock:
        mock.post(DECISION_URL).mock(return_value=httpx.Response(
            200, json=decision_reply_body(answers=decision_answers("yes", confidence=None))))
        rig = build_rig(tmp_path, monkeypatch)
        seed(rig, 2)
        rig.shadow.run_pass()
    rows = views(rig)
    assert [(r["status"], r["word"], r["reason"]) for r in rows] == [
        ("MISSED", None, "BAD_CONFIDENCE")] * 2
    assert rig.board()["entries"] == [], "a missed view is not on the board"


def test_an_answer_reached_the_board_with_its_word_and_integer(tmp_path, monkeypatch):
    with respx.mock(assert_all_called=False) as mock:
        mock.post(DECISION_URL).mock(side_effect=reply_with("no", 0.73))
        rig = build_rig(tmp_path, monkeypatch)
        seed(rig, 1)
        rig.shadow.run_pass()
    board = rig.board()
    (entry,) = board["entries"]
    assert (entry["word"], entry["confidence"], entry["phase"], entry["kind"]) == (
        "no", 73, "preopen", "news")
    assert entry["subject"].startswith("news|")
    assert dt.datetime.fromisoformat(entry["asked_at"]).utcoffset() == dt.timedelta(hours=-4)
    assert board["state"] == "ARMED" and board["counts"]["ANSWERED"] == 1


def test_the_prompt_the_model_received_was_not_the_one_that_was_graded(tmp_path, monkeypatch,
                                                                     provider):
    """The exact state text sent is the one stored, with its hash."""
    rig = build_rig(tmp_path, monkeypatch)
    seed(rig, 1)
    rig.shadow.run_pass()
    (row,) = views(rig)
    (body,) = bodies(provider)
    assert row["state_text"] == body["state"]
    assert row["state_sha256"] == __import__("hashlib").sha256(body["state"].encode()).hexdigest()
    assert set(body) == {"model", "state", "questions"} and body["model"] == "typesafe/jev-1.13"
    (q,) = body["questions"].values()
    assert set(q["criteria"]) == {"yes", "no", "unclear"}


# ------------------------------------------------------------------ grading
def test_a_pre_open_view_was_graded_from_the_story_time_price(tmp_path, monkeypatch):
    """End to end: asked at 08:00, entered at the first fresh price at or after 09:31
    (never the 09:00 premarket print), graded an hour later, from recorded prices."""
    with respx.mock(assert_all_called=False) as mock:
        mock.post(DECISION_URL).mock(side_effect=reply_with("no", 0.7))
        rig = build_rig(tmp_path, monkeypatch)
        seed(rig, 1)
        rig.shadow.run_pass()
        add_spot(rig.ledger_path, et(9, 0), 110.0)             # premarket: not an entry
        add_spot(rig.ledger_path, et(9, 31, 12), 100.0)
        for i in range(0, 75):
            add_spot(rig.ledger_path, et(9, 32) + dt.timedelta(minutes=i), 100.0 - 0.04 * i)
        rig.at(10, 20)
        rig.shadow.run_pass()
        assert views(rig, "kind='news'")[0]["graded"] == 0, "graded before its hour closed"
        rig.at(10, 40)
        report = rig.shadow.run_pass()
    (row,) = views(rig, "kind='news'")
    assert report.graded >= 1 and row["graded"] == 1
    assert row["entry_spot"] == 100.0 and row["entry_at"].startswith("2026-10-05T09:31:12")
    assert row["outcome"] == "DOWN" and row["scored"] == 1, "no, then a fall, is right"
    assert row["ret_bp"] < 0


# ------------------------------------------------------------------- the drive
def tape(rig: Rig, minutes: int = 8, start=(9, 30), step_bp: float = 4.0) -> None:
    t0 = et(*start)
    for i in range(minutes + 1):
        add_spot(rig.ledger_path, t0 + dt.timedelta(minutes=i),
                 400.0 * (1 + step_bp * i / 10_000.0))


def session_rig(tmp_path, monkeypatch, **cfg) -> Rig:
    """08:30 pass writes the plan; the clock then moves into the session."""
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 30), **cfg)
    rig.shadow.run_pass()
    return rig


def test_a_drive_view_was_asked_after_the_fire_it_was_about(tmp_path, monkeypatch, provider):
    rig = session_rig(tmp_path, monkeypatch)
    tape(rig)
    rig.at(9, 38)
    report = rig.shadow.run_pass()
    assert report.asked == 1
    (row,) = views(rig, "kind='drive'")
    assert row["subject"] == "drive|2026-10-05|1" and row["phase"] == "session"
    state = json.loads(row["state_text"])
    assert set(state) == {"minutes_since_open", "path_bp"} and state["path_bp"][0] == 0
    assert state["minutes_since_open"] == 8
    board = rig.board()
    assert board["drive"] == {"market_date": "2026-10-05", "next_ordinal": 1}
    assert [e["subject"] for e in board["entries"]] == ["drive|2026-10-05|1"]
    rig.at(9, 39)
    rig.shadow.run_pass()
    assert provider.call_count == 1, "one view per fire ordinal"


def test_the_drive_prompt_named_the_strategys_side(tmp_path, monkeypatch, provider):
    rig = session_rig(tmp_path, monkeypatch)
    tape(rig)
    rig.at(9, 38)
    rig.shadow.run_pass()
    (body,) = bodies(provider)
    text = json.dumps(body).lower()
    for forbidden in ("opening_drive", "drive", "fire", "buy", "sell", "call", "put", "strike",
                      "premium", "contract", "limit", "quantity", "position", "order",
                      "tsla2", "equity", "account"):
        assert forbidden not in text.replace("tsla share price", ""), forbidden


def test_a_drive_view_was_asked_on_a_tape_that_was_not_there(tmp_path, monkeypatch, provider):
    """Each of these readings sits on one of the tape's offsets, but the newest is six
    minutes old at 09:55: the bot recorded nothing since, and nothing is asked."""
    rig = session_rig(tmp_path, monkeypatch)
    for minute in (34, 44, 49):
        add_spot(rig.ledger_path, et(9, minute), 400.0 + minute / 10.0)
    rig.at(9, 55)
    rig.shadow.run_pass()
    assert provider.call_count == 0
    add_spot(rig.ledger_path, et(9, 55), 405.0, age_s=400)        # recorded, but stale
    rig.shadow.run_pass()
    assert provider.call_count == 0, "an old reading is not a tape"
    add_spot(rig.ledger_path, et(9, 55, 20), 405.5)                # a fresh reading: now it is
    rig.at(9, 55, 30)
    rig.shadow.run_pass()
    assert provider.call_count == 1


def test_the_witness_read_the_ledger_write_time_instead_of_the_reading(tmp_path, monkeypatch,
                                                                       provider):
    """The 2 Oct shape: rows recorded seconds ago that describe a snapshot two days
    old. Freshness is the reading's own instant, never when it was written."""
    rig = session_rig(tmp_path, monkeypatch)
    old = et(9, 31, day=dt.date(2026, 10, 2))
    conn = sqlite3.connect(rig.ledger_path)
    for i in range(5):
        at = old + dt.timedelta(minutes=i)
        conn.execute(
            "INSERT INTO chain_summary (snapshot_key, snapshot_ts, source, spot, contracts_seen,"
            " contracts_usable, data_age_s, age_is_measured, recorded_at)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (f"k{i}", at.astimezone(dt.UTC).isoformat(), "webull_chain", 400.0 + i, 10, 9, 4, 1,
             et(9, (31, 33, 35, 36, 38)[i]).astimezone(dt.UTC).isoformat()))
    conn.commit()
    conn.close()
    rig.at(9, 38)
    rig.shadow.run_pass()
    assert provider.call_count == 0


def test_a_fire_with_no_view_asked_before_it_was_asked_late(tmp_path, monkeypatch, provider):
    rig = session_rig(tmp_path, monkeypatch)
    tape(rig)
    drive_log(rig.data_dir, MON, fires=1, at=et(9, 36))
    rig.at(9, 38)
    rig.shadow.run_pass()
    first = next(v for v in views(rig) if v["subject"] == "drive|2026-10-05|1")
    assert (first["status"], first["reason"]) == ("MISSED", "NO_VIEW_BEFORE_FIRE")
    assert provider.call_count == 0, "ordinal 2 waits for the refire gap"
    assert rig.board()["drive"]["next_ordinal"] == 2


def test_a_refire_view_was_asked_long_before_the_refire_could_happen(tmp_path, monkeypatch,
                                                                    provider):
    """The re-fire gap is 30 minutes. The view for the NEXT fire is asked five
    minutes before it can happen, so it is fresh when the rule reads it."""
    rig = session_rig(tmp_path, monkeypatch)
    tape(rig, minutes=60)
    drive_log(rig.data_dir, MON, fires=1, at=et(9, 40))
    rig.at(9, 50)
    rig.shadow.run_pass()
    assert provider.call_count == 0
    rig.at(10, 4)
    rig.shadow.run_pass()
    assert provider.call_count == 0, "09:40 + 30 - 5 is 10:05"
    for i in range(61, 70):
        add_spot(rig.ledger_path, et(9, 30) + dt.timedelta(minutes=i), 400.0 + i * 0.1)
    rig.at(10, 6)
    rig.shadow.run_pass()
    assert provider.call_count == 1
    assert "drive|2026-10-05|2" in [v["subject"] for v in views(rig)]


def test_a_drive_log_that_could_not_be_read_was_read_as_nothing_fired(tmp_path, monkeypatch,
                                                                    provider):
    rig = session_rig(tmp_path, monkeypatch)
    tape(rig)
    (rig.data_dir / "opening_drive.json").write_text("{ torn")
    rig.at(9, 38)
    rig.shadow.run_pass()
    assert provider.call_count == 0
    assert rig.board()["drive"] is None, "the header is omitted, so the rule says MISSED"


def test_a_session_story_was_asked_again_after_its_pre_open_view(tmp_path, monkeypatch,
                                                                 provider):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    when = et(7, 50)
    add_cluster(rig.ledger_path, "early", confidence=0.5, recorded_at=when,
                members=[("sec_edgar", "Tesla files an early filing", "sec.gov", when)])
    rig.shadow.run_pass()
    assert provider.call_count == 1
    rig.at(10, 0)
    add_cluster(rig.ledger_path, "early", confidence=0.6, recorded_at=when,
                members=[("sec_edgar", "Tesla files an early filing", "sec.gov", et(9, 59))])
    rig.shadow.run_pass()
    assert provider.call_count == 1, "one story, once a market date, whichever phase got it"


def test_a_session_story_below_the_trigger_was_asked(tmp_path, monkeypatch, provider):
    rig = session_rig(tmp_path, monkeypatch)
    when = et(10, 0)
    add_cluster(rig.ledger_path, "weak", confidence=0.19, recorded_at=when,
                members=[("sec_edgar", "Tesla files a routine form", "sec.gov", when)])
    add_cluster(rig.ledger_path, "strong", confidence=0.20, recorded_at=when,
                members=[("sec_edgar", "Tesla files a material 8-K", "sec.gov", when)])
    rig.at(10, 1)
    rig.shadow.run_pass()
    assert provider.call_count == 1
    assert "material 8-K" in bodies(provider)[0]["state"]
    assert views(rig)[0]["phase"] == "session"


# ------------------------------------------------------------- the entry point
def _load_script():
    spec = importlib.util.spec_from_file_location("llm_shadow_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["llm_shadow_script"] = module
    spec.loader.exec_module(module)
    return module


def test_the_sidecar_loop_returned_cleanly_without_being_asked(monkeypatch):
    """A loop that returns on its own is a failure that looks like success: 70, so
    the supervisor restarts it. Asked to stop (a signal sets the flag) is 0."""
    script = _load_script()

    class Fake:
        def __init__(self, ask_stop: bool) -> None:
            self.ask_stop, self.closed = ask_stop, False

        def start(self) -> str:
            return ""

        def serve(self, stop) -> None:
            if self.ask_stop:
                stop.set()

        def close(self) -> None:
            self.closed = True

    for ask_stop, expected in ((False, 70), (True, 0)):
        fake = Fake(ask_stop)
        monkeypatch.setattr(script, "build_shadow", lambda fake=fake: fake)
        assert script.main(["--serve"]) == expected
        assert fake.closed is True

    class Unstartable(Fake):
        def start(self) -> str:
            return "another sidecar holds llm.lock"

    monkeypatch.setattr(script, "build_shadow", lambda: Unstartable(False))
    assert script.main(["--serve"]) == 75


def test_the_report_wrote_a_file(tmp_path, monkeypatch, capsys):
    script = _load_script()
    monkeypatch.setattr(script, "load_config", lambda: {"data_dir": str(tmp_path)})
    assert script.main(["--report"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["available"] is False
    assert list(tmp_path.iterdir()) == [], "a report writes nothing"


def test_the_sidecar_ran_a_pass_that_raised(tmp_path, monkeypatch, provider):
    """A failing stage is recorded and the loop continues; the board still says so."""
    rig = build_rig(tmp_path, monkeypatch)
    seed(rig, 2)

    def boom(*a, **k):
        raise RuntimeError("the ledger exploded")

    monkeypatch.setattr(rig.shadow.ledger.__class__, "clusters", boom)
    report = rig.shadow.run_pass()
    assert report.errors == ["RuntimeError"]
    assert rig.board_path.exists() and rig.board()["reason"] == "RuntimeError"
