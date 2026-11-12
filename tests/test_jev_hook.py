"""Rule R19: a model's word may stop one opening-drive entry and can never make one.

Every test is named after the mistake it prevents. The board is written with the
sidecar's OWN writer (``tbot.llm.jev_board``), so a test of the rule is also a test
that the two ends agree. Nothing here touches a network or a database.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import json
import os
import pathlib
import threading

import pytest
from test_risk_rules import account, quote, single_leg

from tbot.config import DEFAULTS, load_config
from tbot.llm.jev_board import write_board
from tbot.market_calendar import ET
from tbot.risk import jev_hook
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import RULES, RuleContext, evaluate, r19_the_model_may_only_lower

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
DAY = dt.date(2026, 10, 5)
NOW = dt.datetime(2026, 10, 5, 9, 52, tzinfo=ET)


def when(minutes_ago: float) -> dt.datetime:
    return NOW - dt.timedelta(minutes=minutes_ago)


def view(subject="drive|2026-10-05|1", word="no", confidence=71, minutes_ago=4.0,
         phase="session", kind="drive") -> dict:
    return {"subject": subject, "phase": phase, "kind": kind, "status": "ANSWERED",
            "word": word, "confidence": confidence, "asked_at": when(minutes_ago).isoformat(),
            "market_date": DAY.isoformat()}


def post(tmp_path, *rows, ordinal=1, day=DAY, written_ago=0.2, state="ARMED"):
    """The sidecar writes its board, with its own writer."""
    write_board(tmp_path / "llm_board.json", rows, now=when(written_ago), state=state,
                drive_date=day, next_ordinal=ordinal,
                record={"scored": 3, "right": 2, "wrong": 1, "text": "insufficient (n=3 of 30)"},
                counts={"ANSWERED": len(rows), "MISSED": 0})


def intent(*, right="C", strategy="opening_drive", exit_=False, **kw) -> OrderIntent:
    base = single_leg(quote=quote(right=right,
                                  occ_symbol=f"TSLA260918{right}00380000"),
                      submitted_at=NOW)
    meta = {"strategy": strategy}
    if exit_:
        meta["exit"] = True
    return dataclasses.replace(base, meta=meta, **kw)


def context(tmp_path, *, lower=True, max_age=None, now=NOW, **cfg) -> RuleContext:
    config = {**load_config(env={}), "data_dir": str(tmp_path),
              "llm_jev_lower_enabled": lower, **cfg}
    if max_age is not None:
        config["llm_jev_board_max_age_min"] = max_age
    return RuleContext(account=account(), config=config, now=now, asof=DAY)


def log_rows(tmp_path) -> list[dict]:
    path = tmp_path / "llm_hook.jsonl"
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


@pytest.fixture(autouse=True)
def _a_fresh_hook_log(monkeypatch):
    """The hook throttles repeated lines per process; each test starts clean."""
    monkeypatch.setattr(jev_hook, "_LOG", jev_hook.HookLog())


# ------------------------------------------------------------------ the switch
def test_the_refusal_rule_acted_while_the_switch_was_off(tmp_path, monkeypatch):
    post(tmp_path, view(word="no"))
    opened: list = []
    real_open = os.open
    monkeypatch.setattr(os, "open", lambda *a, **k: opened.append(a) or real_open(*a, **k))
    v = r19_the_model_may_only_lower(intent(right="C"), context(tmp_path, lower=False))
    assert v.passed and v.rule == "R19" and v.detail == ""
    assert opened == [], "an off switch opens no file at all"
    assert not (tmp_path / "llm_jev_latch.json").exists() and log_rows(tmp_path) == []


def test_the_switch_that_lets_a_model_refuse_is_off_by_default_and_host_only():
    from tbot.storage.config_table import NEVER_SHARED, validate_overlay

    for key in ("llm_jev_lower_enabled", "llm_jev_raise_enabled"):
        assert DEFAULTS[key] is False, f"{key} ships ON"
        assert key in NEVER_SHARED, f"a settings row can arm {key}"
    assert "llm_jev_board_max_age_min" in NEVER_SHARED
    accepted, complaints = validate_overlay(
        {"llm_jev_lower_enabled": True, "llm_jev_raise_enabled": True}, dict(DEFAULTS))
    assert accepted == {} and len(complaints) == 2
    assert load_config(env={"TBOT_LLM_JEV_LOWER_ENABLED": "true"})["llm_jev_lower_enabled"] is True
    assert load_config(env={})["llm_jev_lower_enabled"] is False


# ---------------------------------------------------------------- the refusal
@pytest.mark.parametrize("word, right, refuses", [
    ("no", "C", True), ("yes", "P", True),
    ("yes", "C", False), ("no", "P", False),
    ("unclear", "C", False), ("unclear", "P", False),
])
def test_a_model_word_could_do_more_than_refuse(tmp_path, word, right, refuses):
    post(tmp_path, view(word=word))
    ctx = context(tmp_path)
    verdict = r19_the_model_may_only_lower(intent(right=right), ctx)
    assert verdict.passed is (not refuses), (word, right, verdict)
    decision = evaluate(intent(right=right), ctx)
    assert decision.allowed is (not refuses)
    if refuses:
        assert decision.reason_codes == ["R19"]
        assert "drive|2026-10-05|1" in decision.failures[0].detail


def test_a_model_confidence_decided_a_refusal(tmp_path):
    """The word decides; the model's own number never does."""
    outcomes = set()
    for conf in (0, 1, 50, 99, 100):
        for sub in tmp_path.iterdir():
            sub.unlink()
        post(tmp_path, view(word="no", confidence=conf))
        outcomes.add(r19_the_model_may_only_lower(intent(right="C"), context(tmp_path)).passed)
    assert outcomes == {False}


def test_the_rule_could_make_an_order_larger_or_earlier():
    """Structural: the rule returns a Verdict and nothing else, and the hook module
    has no function that makes a quantity, a price or a side."""
    tree = ast.parse((SRC / "risk" / "jev_hook.py").read_text())
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef):
            assert not any(word in node.name for word in
                           ("size", "quantity", "price", "limit", "enlarge", "boost", "add_")), \
                node.name
    assert r19_the_model_may_only_lower.__annotations__["return"] == "Verdict"


# ---------------------------------------------------------------- no effect
def test_a_stale_jev_answer_refused_an_entry(tmp_path):
    ctx = context(tmp_path)
    post(tmp_path, view(minutes_ago=19.5))
    assert r19_the_model_may_only_lower(intent(), ctx).passed is False, "19.5 min is fresh"
    for sub in tmp_path.iterdir():
        sub.unlink()
    post(tmp_path, view(minutes_ago=20.5))
    verdict = r19_the_model_may_only_lower(intent(), ctx)
    assert verdict.passed and verdict.detail.startswith("MISSED")
    (row,) = log_rows(tmp_path)
    assert row["outcome"] == "MISSED" and "min old" in row["reason"]
    assert not (tmp_path / "llm_jev_latch.json").exists()


def test_the_max_age_is_the_hosts_and_a_bad_value_is_never_looser(tmp_path):
    host = tmp_path / "host"
    host.mkdir()
    post(host, view(minutes_ago=30))
    assert r19_the_model_may_only_lower(intent(), context(host, max_age=45)).passed is False
    for n, bad in enumerate((0, -5, 1e9, float("nan"), "45", True, None)):
        # an unusable value reads as the 20 minute default, which is the stricter bound
        # against 30 minutes of age: no effect (and a fresh directory, so no latch)
        sub = tmp_path / f"bad{n}"
        sub.mkdir()
        post(sub, view(minutes_ago=30))
        assert r19_the_model_may_only_lower(intent(), context(sub, max_age=bad)).passed, bad


def test_a_dead_sidecars_old_answer_refused_the_next_fire(tmp_path):
    """The verifier's probe. The sidecar answered about fire 1 and died; fire 1 filled;
    45 minutes later fire 2 is evaluated. The header still says next_ordinal 1, the
    entry about fire 1 is 45 minutes old, and with the age lever raised to 60 it would
    be read as an answer about fire 2. The board's own stamp is what shows the sidecar
    is gone."""
    ctx = context(tmp_path, max_age=60)
    post(tmp_path, view(word="no", minutes_ago=45), ordinal=1, written_ago=44)
    verdict = r19_the_model_may_only_lower(intent(right="C"), ctx)
    assert verdict.passed, "a dead sidecar's old answer about fire 1 refused fire 2"
    assert verdict.detail.startswith("MISSED") and "heartbeat" in verdict.detail
    (row,) = log_rows(tmp_path)
    assert row["outcome"] == "MISSED" and row["age_s"] == 44 * 60
    assert not (tmp_path / "llm_jev_latch.json").exists(), "a no-effect must not latch"

    # the counter-case: a live sidecar (board written 30 s ago, answer 3 minutes old)
    live = tmp_path / "live"
    live.mkdir()
    post(live, view(word="no", minutes_ago=3), ordinal=1, written_ago=0.5)
    refused = r19_the_model_may_only_lower(intent(right="C"), context(live, max_age=60))
    assert refused.passed is False and "drive|2026-10-05|1" in refused.detail


@pytest.mark.parametrize("written_ago, refuses", [
    (0.0, True), (4.9, True), (5.5, False), (30.0, False)])
def test_the_boards_heartbeat_bound_is_five_minutes_at_most(tmp_path, written_ago, refuses):
    """A fresh answer does not save a board the sidecar stopped rewriting: the bound is
    five minutes whatever the entry max age is raised to."""
    post(tmp_path, view(word="no", minutes_ago=4.0), ordinal=1, written_ago=written_ago)
    verdict = r19_the_model_may_only_lower(intent(right="C"), context(tmp_path, max_age=60))
    assert verdict.passed is (not refuses), (written_ago, verdict)


def test_a_board_stamped_in_the_future_was_trusted(tmp_path):
    post(tmp_path, view(word="no", minutes_ago=4.0), ordinal=1, written_ago=-5.0)
    verdict = r19_the_model_may_only_lower(intent(right="C"), context(tmp_path))
    assert verdict.passed and "not usable" in verdict.detail


def test_an_answer_for_another_fire_refused_an_entry(tmp_path):
    """The board holds the view for drive|date|1; the drive's next fire is ordinal 2."""
    post(tmp_path, view(subject="drive|2026-10-05|1"), ordinal=2)
    verdict = r19_the_model_may_only_lower(intent(), context(tmp_path))
    assert verdict.passed and "no board entry for drive|2026-10-05|2" in verdict.detail
    for sub in tmp_path.iterdir():
        sub.unlink()
    post(tmp_path, view(subject="drive|2026-10-04|1"), ordinal=1, day=dt.date(2026, 10, 4))
    verdict = r19_the_model_may_only_lower(intent(), context(tmp_path))
    assert verdict.passed and "not for this market date" in verdict.detail
    for sub in tmp_path.iterdir():
        sub.unlink()
    post(tmp_path, view(subject="news|abc123", kind="news", word="no"))
    assert r19_the_model_may_only_lower(intent(), context(tmp_path)).passed


def test_a_news_view_refused_a_drive_entry(tmp_path):
    post(tmp_path, view(subject="news|1", kind="news", word="no"),
         view(subject="drive|2026-10-05|1", word="unclear"))
    assert r19_the_model_may_only_lower(intent(), context(tmp_path)).passed


def test_a_preopen_phase_view_was_taken_for_the_fire(tmp_path):
    post(tmp_path, view(phase="preopen", word="no"))
    assert r19_the_model_may_only_lower(intent(), context(tmp_path)).passed


@pytest.mark.parametrize("breakage", [
    "missing", "empty", "not json", "truncated", "a list", "wrong schema", "no written_at",
    "naive written_at", "entries not a list", "extra entry field", "word outside",
    "string confidence", "confidence too big", "naive asked_at", "bad drive header",
    "oversized", "a directory", "a fifo",
])
def test_a_missing_or_bad_board_refused_an_entry(tmp_path, breakage):
    board = tmp_path / "llm_board.json"
    post(tmp_path, view(word="no"))
    good = json.loads(board.read_text())
    entry = good["entries"][0]

    def put(doc):
        board.write_text(json.dumps(doc))

    if breakage == "missing":
        board.unlink()
    elif breakage == "empty":
        board.write_text("")
    elif breakage == "not json":
        board.write_text("{not json")
    elif breakage == "truncated":
        board.write_text(board.read_text()[: len(board.read_text()) // 2])
    elif breakage == "a list":
        put([good])
    elif breakage == "wrong schema":
        put({**good, "schema": 99})
    elif breakage == "no written_at":
        put({k: v for k, v in good.items() if k != "written_at"})
    elif breakage == "naive written_at":
        put({**good, "written_at": "2026-10-05T09:52:00"})
    elif breakage == "entries not a list":
        put({**good, "entries": {"a": 1}})
    elif breakage == "extra entry field":
        put({**good, "entries": [{**entry, "limit_price": 3.15}]})
    elif breakage == "word outside":
        put({**good, "entries": [{**entry, "word": "buy"}]})
    elif breakage == "string confidence":
        put({**good, "entries": [{**entry, "confidence": "71"}]})
    elif breakage == "confidence too big":
        put({**good, "entries": [{**entry, "confidence": 101}]})
    elif breakage == "naive asked_at":
        put({**good, "entries": [{**entry, "asked_at": "2026-10-05T09:48:00"}]})
    elif breakage == "bad drive header":
        put({**good, "drive": {"market_date": "2026-10-05", "next_ordinal": 0}})
    elif breakage == "oversized":
        board.write_text(json.dumps({**good, "pad": "x" * (jev_hook.MAX_BOARD_BYTES + 10)}))
    elif breakage == "a directory":
        board.unlink()
        board.mkdir()
    elif breakage == "a fifo":
        board.unlink()
        os.mkfifo(board)
    verdict = r19_the_model_may_only_lower(intent(right="C"), context(tmp_path))
    assert verdict.passed, f"{breakage}: a board that cannot be trusted refused an entry"
    assert verdict.detail.startswith("MISSED"), f"{breakage}: {verdict.detail!r}"
    (row,) = log_rows(tmp_path)
    assert row["outcome"] == "MISSED"


def test_the_refusal_rule_waited_on_jev(tmp_path):
    """No lock, no socket, no database: a board that is a named pipe nobody writes
    to is read in well under a second, and the module opens no connection."""
    board = tmp_path / "llm_board.json"
    os.mkfifo(board)
    done: list = []
    thread = threading.Thread(
        target=lambda: done.append(
            r19_the_model_may_only_lower(intent(), context(tmp_path))), daemon=True)
    thread.start()
    thread.join(timeout=3.0)
    assert not thread.is_alive(), "the rule blocked on the board file"
    assert done and done[0].passed
    # and structurally: nothing in the module can wait on, or talk to, a model
    tree = ast.parse((SRC / "risk" / "jev_hook.py").read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name.split(".")[0] for a in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert not imported & {"httpx", "requests", "socket", "sqlite3", "urllib", "asyncio",
                           "threading", "subprocess", "fcntl", "tbot.llm", "tbot.agents",
                           "tbot.storage", "tbot.shadow_learning.storage", "tbot.paper_trading.storage"}, sorted(imported)
    assert not any(m.startswith(("tbot.llm", "tbot.agents", "tbot.storage", "tbot.shadow_learning.storage",
                                              "tbot.paper_trading.storage")) for m in imported)


def test_the_refusal_rule_opened_a_database_or_a_file_it_does_not_own(tmp_path, monkeypatch):
    """The rule reads the board and, for its own bookkeeping, writes a latch and a log
    line. Every path it opens is one of those three, in the data directory."""
    post(tmp_path, view(word="no"))
    seen: list[str] = []
    real_open = os.open

    def spy(path, *args, **kwargs):
        seen.append(os.fspath(path))
        return real_open(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", spy)
    import builtins

    real_builtin_open = builtins.open
    monkeypatch.setattr(builtins, "open",
                        lambda p, *a, **k: seen.append(os.fspath(p)) or real_builtin_open(p, *a, **k))
    r19_the_model_may_only_lower(intent(), context(tmp_path))
    names = {pathlib.Path(p).name for p in seen if str(tmp_path) in p}
    assert names, "the rule touched no file at all"
    assert all(n.startswith(("llm_board.json", "llm_jev_latch.json", "llm_hook.jsonl"))
               for n in names), names
    assert not any(n.endswith((".sqlite3", ".db", ".env")) for n in names)


def test_the_hook_raised_into_the_risk_engine(tmp_path, monkeypatch):
    """The rules are not wrapped in a try: whatever goes wrong inside the hook is
    'no effect' and a MISSED line, never an exception into the candidate loop."""
    post(tmp_path, view(word="no"))

    def boom(*a, **k):
        raise RuntimeError("disk exploded")

    monkeypatch.setattr(jev_hook, "read_board", boom)
    verdict = r19_the_model_may_only_lower(intent(), context(tmp_path))
    assert verdict.passed and "failed" in verdict.detail
    monkeypatch.setattr(jev_hook, "_decide", boom)
    assert r19_the_model_may_only_lower(intent(), context(tmp_path)).passed
    decision = evaluate(intent(), context(tmp_path))
    assert decision.allowed


def test_a_clock_stamp_without_a_zone_refused_an_entry(tmp_path):
    post(tmp_path, view(word="no"))
    naive = RuleContext(account=account(), config=context(tmp_path).config,
                        now=dt.datetime(2026, 10, 5, 9, 52), asof=DAY)
    verdict = r19_the_model_may_only_lower(intent(), naive)
    assert verdict.passed and "timezone" in verdict.detail


def test_the_hook_read_the_utc_date_for_the_market_day(tmp_path):
    """At 21:34 ET the UTC date is already tomorrow. The subject is built from the
    market's date the engine hands in, never from the UTC date of the stamp."""
    late = dt.datetime(2026, 10, 5, 21, 34, tzinfo=ET)
    assert late.astimezone(dt.UTC).date() == dt.date(2026, 10, 6)
    write_board(tmp_path / "llm_board.json",
                [{**view(minutes_ago=0), "asked_at": late.isoformat()}],
                now=late, state="ARMED", drive_date=DAY, next_ordinal=1)
    verdict = r19_the_model_may_only_lower(intent(), context(tmp_path, now=late))
    assert verdict.passed is False and "drive|2026-10-05|1" in verdict.detail


# ------------------------------------------------------------ what it applies to
def test_the_rule_refused_an_exit_or_another_strategy(tmp_path):
    post(tmp_path, view(word="no"))
    ctx = context(tmp_path)
    assert r19_the_model_may_only_lower(intent(exit_=True), ctx).passed, "an exit is never refused"
    assert r19_the_model_may_only_lower(intent(strategy="mean_reversion"), ctx).passed
    assert r19_the_model_may_only_lower(single_leg(), ctx).passed, "no strategy tag at all"
    assert not (tmp_path / "llm_jev_latch.json").exists()


def test_a_spread_was_given_a_direction_it_did_not_have(tmp_path):
    post(tmp_path, view(word="no"))
    mixed = OrderIntent(
        legs=[Leg(quote=quote(right="C"), side=Side.BUY),
              Leg(quote=quote(right="P", occ_symbol="TSLA260918P00380000"), side=Side.BUY)],
        quantity=1, limit_price=1.0, submitted_at=NOW, meta={"strategy": "opening_drive"})
    verdict = r19_the_model_may_only_lower(mixed, context(tmp_path))
    assert verdict.passed and "direction" in verdict.detail


def test_the_named_strategy_drifted_from_the_drives_own_constant():
    from tbot.shadow_learning.compute.opening_drive import STRATEGY

    assert jev_hook.NAMED_STRATEGY == STRATEGY


# --------------------------------------------------------------------- latch
def test_a_cancelled_drive_fire_was_proposed_again_next_cycle(tmp_path):
    """The drive re-proposes the same fire every cycle while its move qualifies. A
    refusal that a later cycle could undo is a delayed, re-priced entry."""
    post(tmp_path, view(word="no"))
    ctx = context(tmp_path)
    first = r19_the_model_may_only_lower(intent(), ctx)
    assert first.passed is False
    latch = json.loads((tmp_path / "llm_jev_latch.json").read_text())
    assert latch[DAY.isoformat()]["subject"] == "drive|2026-10-05|1"
    # next cycle: the model's word flipped, then the board went stale, then vanished
    for variant in ("flipped", "stale", "missing"):
        for sub in tmp_path.glob("llm_board.json*"):
            sub.unlink()
        if variant == "flipped":
            post(tmp_path, view(word="yes"))
        elif variant == "stale":
            post(tmp_path, view(word="no", minutes_ago=90))
        later = dataclasses.replace(ctx, now=NOW + dt.timedelta(minutes=2))
        verdict = r19_the_model_may_only_lower(intent(), later)
        assert verdict.passed is False, f"{variant}: a refused fire was let through"
        assert "latched" in verdict.detail or "not re-entered" in verdict.detail
    assert {r["outcome"] for r in log_rows(tmp_path)} >= {"REFUSED", "LATCHED"}


def test_a_refused_fire_survived_a_restart_of_the_bot_only_in_memory(tmp_path, monkeypatch):
    post(tmp_path, view(word="no"))
    assert r19_the_model_may_only_lower(intent(), context(tmp_path)).passed is False
    # a new process: nothing in memory, the board gone
    monkeypatch.setattr(jev_hook, "_LOG", jev_hook.HookLog())
    (tmp_path / "llm_board.json").unlink()
    assert r19_the_model_may_only_lower(intent(), context(tmp_path)).passed is False


def test_the_latch_of_one_market_date_refused_the_next_dates_entry(tmp_path):
    post(tmp_path, view(word="no"))
    assert r19_the_model_may_only_lower(intent(), context(tmp_path)).passed is False
    tomorrow = dt.date(2026, 10, 6)
    ctx = RuleContext(account=account(), config=context(tmp_path).config,
                      now=NOW + dt.timedelta(days=1), asof=tomorrow)
    verdict = r19_the_model_may_only_lower(intent(), ctx)
    assert verdict.passed, "yesterday's refusal must not refuse today"


def test_a_refusal_was_applied_when_its_latch_could_not_be_written(tmp_path):
    """If the latch cannot be written nothing is refused: a refusal the next cycle
    could undo is not a cancel."""
    post(tmp_path, view(word="no"))
    (tmp_path / "llm_jev_latch.json").mkdir()
    verdict = r19_the_model_may_only_lower(intent(), context(tmp_path))
    assert verdict.passed and "latch" in verdict.detail
    assert [r["outcome"] for r in log_rows(tmp_path)] == ["MISSED"]


def test_a_cancel_consumed_the_fire_of_an_order_another_rule_had_already_refused(tmp_path):
    """R19 runs last and only if every other rule passed: a 'cancel' of an order
    that was never going to be sent must not latch the fire."""
    post(tmp_path, view(word="no"))
    ctx = context(tmp_path)
    thin = dataclasses.replace(
        single_leg(quote=quote(right="C", open_interest=10), submitted_at=NOW),
        meta={"strategy": "opening_drive"})            # R3: open interest below the floor
    decision = evaluate(thin, ctx)
    assert "R3" in decision.reason_codes and "R19" not in decision.reason_codes
    skipped = next(v for v in decision.verdicts if v.rule == "R19")
    assert skipped.passed and "not evaluated" in skipped.detail
    assert not (tmp_path / "llm_jev_latch.json").exists(), "the fire was latched anyway"
    assert len(decision.verdicts) == len(RULES), "one verdict per rule, still"
    # now a clean order for the same fire is refused, and latched
    clean = evaluate(intent(right="C"), ctx)
    assert clean.reason_codes == ["R19"]
    assert (tmp_path / "llm_jev_latch.json").exists()


def test_r19_is_the_last_rule_and_every_rule_still_reports(tmp_path):
    assert RULES[-1] is r19_the_model_may_only_lower
    assert getattr(RULES[-1], "after_the_others", False) is True
    decision = evaluate(single_leg(), context(tmp_path, lower=False))
    assert decision.allowed and len(decision.verdicts) == len(RULES)
    assert [v.rule for v in decision.verdicts].count("R19") == 1


# ---------------------------------------------------------------- the log
def test_a_missed_row_was_written_for_every_evaluation_of_the_same_stale_board(tmp_path):
    post(tmp_path, view(minutes_ago=60))
    ctx = context(tmp_path)
    for _ in range(5):
        r19_the_model_may_only_lower(intent(), ctx)
    assert len(log_rows(tmp_path)) == 1, "one line per distinct outcome and reason"
    (tmp_path / "llm_board.json").unlink()
    r19_the_model_may_only_lower(intent(), ctx)
    assert [r["outcome"] for r in log_rows(tmp_path)] == ["MISSED", "MISSED"]
    row = log_rows(tmp_path)[0]
    assert set(row) >= {"at", "market_date", "strategy", "subject", "outcome", "reason",
                        "word", "confidence", "age_s"}
    assert dt.datetime.fromisoformat(row["at"]).tzinfo is not None


def test_a_hook_log_that_grew_without_bound_filled_the_disk(tmp_path, monkeypatch):
    monkeypatch.setattr(jev_hook, "MAX_LOG_BYTES", 300)
    log_ = jev_hook.HookLog()
    wrote = [log_.append(tmp_path / "llm_hook.jsonl",
                         {"market_date": "d", "subject": f"s{n}", "outcome": "MISSED",
                          "reason": "x" * 80}, now_mono=float(n)) for n in range(10)]
    assert wrote.count(True) < 10 and log_.dropped > 0


def test_the_readout_dropped_a_hook_log_that_had_reached_its_size_cap(tmp_path, monkeypatch):
    """The appender stops a little past its cap; a log AT the cap is still summarised."""
    monkeypatch.setattr(jev_hook, "MAX_LOG_BYTES", 300)
    row = {"at": NOW.isoformat(), "market_date": DAY.isoformat(), "strategy": "opening_drive",
           "subject": "drive|2026-10-05|1", "outcome": "MISSED", "reason": "x" * 60}
    lines = [json.dumps({**row, "n": i}) for i in range(2)]
    text = "\n".join(lines) + "\n"
    assert len(text.encode()) > 300, "the log is past the appender's cap"
    (tmp_path / "llm_hook.jsonl").write_text(text)
    post(tmp_path, view(word="no"))
    assert 300 < len(text.encode()) <= 600
    assert jev_hook.summary(tmp_path, NOW)["hook_today"] == {"MISSED": 2}


def test_the_hook_log_was_replayed_from_a_stale_clock(tmp_path):
    """A line is throttled on a monotonic clock, never on the engine's stamp."""
    log_ = jev_hook.HookLog()
    row = {"market_date": "d", "subject": "s", "outcome": "MISSED", "reason": "r"}
    path = tmp_path / "llm_hook.jsonl"
    assert log_.append(path, row, now_mono=0.0)
    assert not log_.append(path, row, now_mono=10.0)
    assert log_.append(path, row, now_mono=400.0)


# ----------------------------------------------------------- the stub, the readout
def test_jev_raise_was_callable():
    """The 'raise' half is not built. The stub raises, and nothing in ``src`` calls it
    or reads its switch."""
    with pytest.raises(NotImplementedError):
        jev_hook.jev_raise()
    with pytest.raises(NotImplementedError):
        jev_hook.jev_raise(1, 2, size=3)
    calls, reads = [], []
    for path in sorted(SRC.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                name = (node.func.id if isinstance(node.func, ast.Name)
                        else getattr(node.func, "attr", ""))
                if name == "jev_raise":
                    calls.append(f"{path.relative_to(SRC)}:{node.lineno}")
                if (name in ("get", "__getitem__") and node.args
                        and isinstance(node.args[0], ast.Constant)
                        and node.args[0].value == "llm_jev_raise_enabled"):
                    reads.append(f"{path.relative_to(SRC)}:{node.lineno}")
            if (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant)
                    and node.slice.value == "llm_jev_raise_enabled"):
                reads.append(f"{path.relative_to(SRC)}:{node.lineno}")
    assert calls == [], f"jev_raise is called: {calls}"
    assert reads == [], f"the raise switch is read: {reads}"


def test_turning_the_raise_switch_on_changed_a_verdict(tmp_path):
    post(tmp_path, view(word="yes"))
    base = evaluate(intent(right="C"), context(tmp_path))
    flipped = evaluate(intent(right="C"), context(tmp_path, llm_jev_raise_enabled=True))
    assert [(v.rule, v.passed) for v in base.verdicts] == \
           [(v.rule, v.passed) for v in flipped.verdicts]


def test_the_readout_showed_a_dead_sidecar_as_healthy(tmp_path):
    post(tmp_path, view(word="no"), written_ago=45)
    out = jev_hook.summary(tmp_path, NOW)
    assert out["available"] and out["board_age_s"] == 45 * 60
    assert out["state"] == "ARMED" and out["entries"] == 1
    assert out["record"]["text"].startswith("insufficient")
    missing = jev_hook.summary(tmp_path / "nowhere", NOW)
    assert missing["available"] is False and "missing" in missing["note"]
    assert jev_hook.summary(None, NOW)["available"] is False
    post(tmp_path, view(word="no"))          # the sidecar is back: a fresh board
    r19_the_model_may_only_lower(intent(), context(tmp_path))
    out = jev_hook.summary(tmp_path, NOW)
    assert out["hook_today"] == {"REFUSED": 1} and out["latched_today"] is True
