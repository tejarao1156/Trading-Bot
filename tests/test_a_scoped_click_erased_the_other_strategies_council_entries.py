"""A Run Council Now click that names one strategy must not erase the others' board entries
(G11, 17 Nov 2026).

The mistake. ``Shadow._run_council`` built the board from the entries of the proposals it
reviewed this pass and wrote only those. For a named click that is one strategy's rows, so
the pass replaced the whole board with them: every other strategy's reviewed entry, with its
own ``reviewed_at``, vanished until the next normal run.

The rule these tests pin: a named pass replaces only the named strategy's entries and keeps
every other strategy's entries exactly as they were. A missing or unreadable board is a fresh
board, never a crash. An unscoped pass still writes the whole board from what is pending.
"""
import datetime as dt
import json

import pytest
from _jev_support import build_rig
from _llm_gate_support import et

from tbot.llm import param_council_board as board
from tbot.llm.catalog import ModelCatalog
from tbot.llm.param_council import AggregateVerdict
from tbot.llm.shadow import PassReport, Shadow
from tbot.storage.db import connect
from tbot.storage.run_now_request import insert_run_now_request

MACD_KEY = "macd_rsi_rsi_low"
DESK_KEY = "signal_desk_mean_reversion_rsi_low"


def _click(rig, at: dt.datetime, *, strategy: str | None = None) -> int:
    conn = connect(rig.ledger_path)
    try:
        row = insert_run_now_request(conn, requested_at=at, source="test", strategy=strategy)
        conn.commit()
    finally:
        conn.close()
    return row.id


def _mark_tuner_consumed(rig, request_id: int) -> None:
    (rig.data_dir / "parameter_tuner_nightly.json").write_text(
        json.dumps({"last_run_date": None, "last_run_now_request_id": request_id}))


def _insert_proposal(rig, *, strategy: str, key: str, proposed_at: dt.datetime) -> None:
    conn = connect(rig.ledger_path)
    try:
        conn.execute(
            "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, "
            "proposed_value, measured_target, independent_n, status, proposed_at, "
            "recorded_at, source) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (strategy, key, 30.0, 25.0, 25.0, 24, "proposed",
             proposed_at.isoformat(), proposed_at.isoformat(), "measured"))
        conn.commit()
    finally:
        conn.close()


def _review_stub(self, primary, backup, row, now, day) -> dict:
    """What `_review_one` returns, minus the models: a real board entry stamped `now`."""
    return board.council_entry(
        review_id=f"{row.strategy}/{row.key}/{day.isoformat()}", strategy=row.strategy,
        key=row.key, current_value=row.current_value, proposed_value=row.proposed_value,
        proposed_at=row.proposed_at, verdict=AggregateVerdict.NO_OBJECTION, panel_asked=3,
        all_answers=[], reviewed_at=now)


@pytest.fixture()
def rig(tmp_path, monkeypatch):
    monkeypatch.setattr(ModelCatalog, "refresh", lambda self, now, **kw: False)
    monkeypatch.setattr(Shadow, "_review_one", _review_stub)
    rig = build_rig(tmp_path, monkeypatch, now=et(0, 5))
    _insert_proposal(rig, strategy="macd_rsi", key=MACD_KEY, proposed_at=et(0, 1))
    _insert_proposal(rig, strategy="signal_desk", key=DESK_KEY, proposed_at=et(0, 1))
    return rig


def _ask(rig) -> None:
    rig.shadow._ask_council(PassReport(at=rig.clock.now), rig.clock.now)


def _entries(rig) -> list[dict]:
    got = board.read_board(rig.data_dir / board.BOARD_FILENAME)
    assert got is not None, "the board must exist and be readable"
    return got


def _by_strategy(entries: list[dict]) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for entry in entries:
        out.setdefault(entry["strategy"], []).append(entry)
    return out


def _named_click_after_the_normal_run(rig, strategy: str) -> None:
    request_id = _click(rig, et(9, 0), strategy=strategy)
    _mark_tuner_consumed(rig, request_id)
    rig.at(9, 0)
    _ask(rig)


# ----------------------------------------------------------------------------- the mistake


def test_a_scoped_click_erased_the_other_strategies_council_entries(rig):
    _ask(rig)                                               # the day's normal run: both
    before = _by_strategy(_entries(rig))
    assert set(before) == {"macd_rsi", "signal_desk"}

    _named_click_after_the_normal_run(rig, "macd_rsi")

    after = _by_strategy(_entries(rig))
    assert set(after) == {"macd_rsi", "signal_desk"}, (
        "the named pass must not drop the strategies it did not review")
    assert after["signal_desk"] == before["signal_desk"], (
        "the other strategy's entry is kept exactly as it was, with its own reviewed_at")
    assert after["macd_rsi"][0]["reviewed_at"] != before["macd_rsi"][0]["reviewed_at"], (
        "the named strategy's entry is the fresh one")
    assert after["macd_rsi"][0]["reviewed_at"].startswith("2026-10-05T09:00")


def test_a_scoped_pass_replaces_only_the_named_strategys_entries(rig):
    """The named strategy's old entries are replaced as a set: a key that is no longer
    pending drops out, as it does on a normal run; the other strategy's entries are not
    touched."""
    stale_macd = board.council_entry(
        review_id="macd_rsi/macd_rsi_adx_flat/2026-10-02", strategy="macd_rsi",
        key="macd_rsi_adx_flat", current_value=20.0, proposed_value=18.0,
        proposed_at=et(0, 0), verdict=AggregateVerdict.NO_OBJECTION, panel_asked=3,
        all_answers=[], reviewed_at=et(0, 2))
    _ask(rig)
    kept = _entries(rig)
    board.write_board(rig.data_dir / board.BOARD_FILENAME, [*kept, stale_macd], now=et(0, 6))

    _named_click_after_the_normal_run(rig, "macd_rsi")

    after = _by_strategy(_entries(rig))
    assert [e["key"] for e in after["macd_rsi"]] == [MACD_KEY], (
        "the named strategy's entries are replaced by what is pending for it now")
    assert after["signal_desk"][0]["reviewed_at"].startswith("2026-10-05T00:05")


def test_a_scoped_pass_keeps_an_entry_that_names_no_strategy(rig):
    """An entry the pass cannot prove belongs to the named strategy is never dropped."""
    _ask(rig)
    odd = {"review_id": "odd", "key": "k", "reviewed_at": "2026-10-04T00:00:00-04:00"}
    board.write_board(rig.data_dir / board.BOARD_FILENAME,
                      [*_entries(rig), odd], now=et(0, 6))

    _named_click_after_the_normal_run(rig, "macd_rsi")

    assert odd in _entries(rig)


# ----------------------------------------------------- a missing or unreadable board is fresh


def test_a_scoped_pass_with_no_board_writes_a_fresh_one_and_does_not_crash(rig):
    _ask(rig)
    (rig.data_dir / board.BOARD_FILENAME).unlink()

    _named_click_after_the_normal_run(rig, "macd_rsi")

    after = _by_strategy(_entries(rig))
    assert set(after) == {"macd_rsi"}, "nothing prior to keep, so only the named strategy"


@pytest.mark.parametrize("text", ["{not json", "[]", '{"schema": 99, "entries": []}',
                                  '{"schema": 1, "entries": "x"}'],
                         ids=["bad_json", "not_a_dict", "unknown_schema", "entries_not_a_list"])
def test_a_scoped_pass_with_an_unreadable_board_writes_a_fresh_one(rig, text):
    _ask(rig)
    (rig.data_dir / board.BOARD_FILENAME).write_text(text)

    _named_click_after_the_normal_run(rig, "macd_rsi")

    assert set(_by_strategy(_entries(rig))) == {"macd_rsi"}


# --------------------------------------------------------------------- the unscoped pass


def test_an_unscoped_pass_still_writes_the_whole_board_from_what_is_pending(rig):
    stale = board.council_entry(
        review_id="long_term/x/2026-10-02", strategy="long_term", key="x",
        current_value=1.0, proposed_value=2.0, proposed_at=et(0, 0),
        verdict=AggregateVerdict.NO_OBJECTION, panel_asked=3, all_answers=[],
        reviewed_at=et(0, 2))
    board.write_board(rig.data_dir / board.BOARD_FILENAME, [stale], now=et(0, 3))

    _ask(rig)                                               # the normal run, no click

    assert set(_by_strategy(_entries(rig))) == {"macd_rsi", "signal_desk"}, (
        "a normal run replaces the board with what is pending; the stale entry goes")


def test_an_unscoped_click_still_replaces_the_whole_board(rig):
    _ask(rig)
    request_id = _click(rig, et(9, 0))
    _mark_tuner_consumed(rig, request_id)
    rig.at(9, 0)
    _ask(rig)

    after = _by_strategy(_entries(rig))
    assert set(after) == {"macd_rsi", "signal_desk"}
    assert all(e["reviewed_at"].startswith("2026-10-05T09:00")
               for entries in after.values() for e in entries)


# ------------------------------------------------------------------ the merge function itself


def test_merge_scoped_entries_keeps_the_others_in_order_and_replaces_the_named_one():
    a1 = {"strategy": "a", "key": "k1", "reviewed_at": "t1"}
    b1 = {"strategy": "b", "key": "k1", "reviewed_at": "t1"}
    a2 = {"strategy": "a", "key": "k2", "reviewed_at": "t2"}
    fresh_b = {"strategy": "b", "key": "k1", "reviewed_at": "t9"}
    merged = board.merge_scoped_entries([a1, b1, a2], [fresh_b], scope="b")
    assert merged == [a1, a2, fresh_b]


def test_merge_scoped_entries_with_no_prior_board_is_just_the_fresh_entries():
    fresh = [{"strategy": "b", "key": "k1"}]
    assert board.merge_scoped_entries(None, fresh, scope="b") == fresh


def test_merge_scoped_entries_does_not_modify_its_inputs():
    prior = [{"strategy": "a", "key": "k"}]
    fresh = [{"strategy": "b", "key": "k"}]
    board.merge_scoped_entries(prior, fresh, scope="b")
    assert prior == [{"strategy": "a", "key": "k"}]
    assert fresh == [{"strategy": "b", "key": "k"}]
