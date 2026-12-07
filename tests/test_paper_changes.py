"""E1 (W3, 27 Nov 2026): the dated log of the paper changes the table holds, with the instant each went live READ from the bot's own start rows.

THE MISTAKE. "Compare with the previous trades, what changes we made, and how did it respond" had no list to compare against: the changes
of 18 to 27 Nov were dated from memory and from go-live prose, the grader's dials table typed a PROVISIONAL instant (27 Nov 09:30:00; the
boot was 06:32:42), and a change that touched the paper path with no listed row was absorbed into the last listed period without a word.
These tests hold the table to the ledger's own `process start` rows and to the dials table.

Each test is named after a way this could have been built wrong. No network, no write outside ``tmp_path``.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import itertools
import pathlib

from tests._evening_arms_support import starts

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULE = ROOT / "src" / "tbot" / "research" / "paper_changes.py"
UTC = dt.UTC


def pc():
    import tbot.research.paper_changes as module

    return module


def _t(raw: str) -> dt.datetime:
    return dt.datetime.fromisoformat(raw)


# The brief's table (section 4): the start that loaded each listed change, from the bot's own process-start rows (UTC).
LOADED_BY = {
    "held-watch-act": "2026-11-18T07:03:38.376776+00:00",
    "same-day-sale+r7-off": "2026-11-19T11:18:24.255136+00:00",
    "exact-edge": "2026-11-22T07:25:49.571307+00:00",
    "entry-read+r22+held-through-pause": "2026-11-22T14:12:31.723881+00:00",
    "held-keep-trying": "2026-11-23T11:38:21.611845+00:00",
    "stop-15": "2026-11-24T11:03:58.467934+00:00",
    "profit-floor": "2026-11-24T12:03:24.784719+00:00",
    "close-sale-stale+stop-count-off": "2026-11-25T11:18:26.357018+00:00",
    "floor-level-5": "2026-11-26T00:00:02.671447+00:00",
    "stop-10+close-sale-extension": "2026-11-27T11:32:42.221491+00:00",
}


def test_the_seeds_instants_were_not_the_bots_own_start_rows():
    """The ten changes of 18 to 27 Nov, derived from a copy of the real `process start` rows (17 to 27 Nov), land on the start the brief names. The four rows added in
    W3 fix round 1 (R1 step 1, written 27 Nov 18:59, after the last start row of the copy, and the three pending rows) are loaded by no row of this copy."""
    m = pc()
    got = {c.id: m.derive_live_from(c, starts()) for c in m.PAPER_CHANGES}
    added = {"more-warm-batches", "stop-2readings", "first-entry-20", "build-id-token",
             "long-term-off", "long-term-f2-gate",      # 6 Dec 2026 (G-W): two rows written after the last start row of the copy
             "long-term-r17-span-lift"}                 # 7 Dec 2026 (R17-SPAN-LIFT): a pending row, loaded by no start of the copy
    assert set(got) - added == set(LOADED_BY), sorted((set(got) - added) ^ set(LOADED_BY))
    for cid, derived in got.items():
        if cid in added:
            assert derived is None, cid
            continue
        assert derived is not None, cid
        assert derived.at == _t(LOADED_BY[cid]), (cid, derived.at)
        assert derived.at in starts(), cid                    # a row that exists, never an instant typed


def test_a_live_instant_was_typed_not_read_from_the_bots_own_start():
    """``PaperChange`` has no ``live_from`` field; the derived instant follows the start rows it is given."""
    m = pc()
    assert "live_from" not in {f.name for f in m.PaperChange.__dataclass_fields__.values()}
    change = next(c for c in m.PAPER_CHANGES if c.id == "stop-15")
    later = [dt.datetime(2026, 11, 24, 15, 0, tzinfo=UTC)]
    assert m.derive_live_from(change, later).at == later[0]
    assert m.derive_live_from(change, []) is None             # not loaded by any start yet: not live, said so
    first = m.derive_live_from(change, starts())
    assert "process start" in first.source and change.written_at <= first.at


def test_a_dry_run_start_loaded_a_change():
    """A candidate or ``--dry-run`` start (its token says ``dry_run``) is not the start that loaded a change."""
    m = pc()
    change = next(c for c in m.PAPER_CHANGES if c.id == "stop-10+close-sale-extension")
    rows = [m.StartRow(dt.datetime(2026, 11, 27, 11, 31, tzinfo=UTC), "abc", "123", True),
            m.StartRow(dt.datetime(2026, 11, 27, 11, 32, 42, tzinfo=UTC), "abc", "123", False)]
    assert m.derive_live_from(change, rows).at == rows[1].at


def test_a_tier_change_was_dated_by_the_next_restart():
    """A key the bot re-reads every cycle (a tier) is live from the write, not from the next restart."""
    m = pc()
    change = m.PaperChange(id="tier", kind="setting", summary="x", entry="x", commit=None, written_at=dt.datetime(2026, 12, 1, 14, 0, tzinfo=UTC),
                           written_source="config_sync --set", keys={"long_term_mode": ("shadow", "act")}, live_read_keys=("long_term_mode",),
                           aim="x", measure="net_per_lot", replay=None)
    got = m.derive_live_from(change, [dt.datetime(2026, 12, 2, 11, 0, tzinfo=UTC)])
    assert got.at == change.written_at and "every cycle" in got.source


def test_one_period_was_credited_to_one_of_two_changes():
    """Two changes loaded by ONE start are one period named for both (the credit is the group's)."""
    m = pc()
    a = m.PaperChange(id="a", kind="build", summary="a", entry="a", commit=None, written_at=dt.datetime(2026, 12, 1, 10, 0, tzinfo=UTC),
                      written_source="base_tsla reflog", keys={}, live_read_keys=(), aim="a", measure="net_per_lot", replay=None)
    b = dataclasses.replace(a, id="b", written_at=dt.datetime(2026, 12, 1, 10, 30, tzinfo=UTC))
    c = dataclasses.replace(a, id="c", written_at=dt.datetime(2026, 12, 1, 12, 30, tzinfo=UTC))
    s = [dt.datetime(2026, 12, 1, 11, 0, tzinfo=UTC), dt.datetime(2026, 12, 1, 13, 0, tzinfo=UTC)]
    periods = m.group_periods([a, b, c], s)
    assert [p.ids for p in periods] == [("a", "b"), ("c",)]
    assert periods[0].start == s[0] and periods[0].end == s[1] and periods[1].end is None
    assert "a" in periods[0].label and "b" in periods[0].label


def test_the_seeds_periods_were_restart_groups():
    """On the real start rows the ten seeded rows are ten periods (each loaded by its own start), oldest first, each ending where the next starts."""
    m = pc()
    periods = m.group_periods(m.PAPER_CHANGES, starts())
    assert len(periods) == 10
    assert all(p.end == q.start for p, q in itertools.pairwise(periods)) and periods[-1].end is None
    assert [p.start for p in periods] == sorted(p.start for p in periods)


def test_the_table_disagreed_with_the_graders_dials():
    """Every setting row's new value is the dials table's value from its live instant, and the old value is the one before it; the last
    value of each key is the live one. The dials row of the 10% stop is no longer PROVISIONAL: it carries the boot's own instant (06:32:42)."""
    from tbot.research.what_if_ladder import GRADER_DIALS_BY_DATE, LONG_TERM_LADDER, dials_at

    m = pc()
    assert m.dials_disagreements(starts()) == []
    stop10 = next(c for c in m.PAPER_CHANGES if c.id.startswith("stop-10"))
    live = m.derive_live_from(stop10, starts()).at
    assert dials_at(LONG_TERM_LADDER, live).values["long_term_stop_fraction"] == 0.10
    assert dials_at(LONG_TERM_LADDER, live - dt.timedelta(seconds=2)).values["long_term_stop_fraction"] == 0.15
    row = next(r for r in GRADER_DIALS_BY_DATE[LONG_TERM_LADDER] if r.effective_from.astimezone(UTC).replace(microsecond=0) == live.replace(microsecond=0))
    assert "PROVISIONAL" not in row.source and row.values["long_term_stop_fraction"] == 0.10


def test_a_disagreeing_dials_row_was_not_named():
    """The guard has teeth: a table that says a stop the dials do not hold is named."""
    m = pc()
    stop10 = next(c for c in m.PAPER_CHANGES if c.id.startswith("stop-10"))
    wrong = dataclasses.replace(stop10, keys={"long_term_stop_fraction": (0.15, 0.12)})
    found = m.dials_disagreements(starts(), changes=[*[c for c in m.PAPER_CHANGES if c.id != stop10.id], wrong])
    assert found and "long_term_stop_fraction" in found[0]


def test_an_unlisted_change_was_attributed_to_the_last_listed_change():
    """A settings value that differs from the last listed one, and a file of the paper path that changed since the last listed build, are
    printed as ``UNLISTED PAPER CHANGE`` and the periods they touch are refused by E4."""
    m = pc()
    defaults = {"long_term_stop_fraction": 0.20, "long_term_profit_floor_level": 0.0, "long_term_take_profit_fraction": 0.15}
    ok = m.unlisted_findings({"long_term_stop_fraction": 0.10, "long_term_profit_floor_level": 0.05, "long_term_take_profit_fraction": 0.15},
                             defaults=defaults, changed_files=[])
    assert ok == []
    moved = m.unlisted_findings({"long_term_stop_fraction": 0.12, "long_term_profit_floor_level": 0.05, "long_term_take_profit_fraction": 0.30},
                                defaults=defaults, changed_files=[])
    assert len(moved) == 2 and all(line.startswith("UNLISTED PAPER CHANGE:") for line in moved)
    assert any("long_term_stop_fraction" in line and "0.12" in line and "0.1" in line for line in moved)
    assert any("long_term_take_profit_fraction" in line for line in moved)
    files = m.unlisted_findings({"long_term_stop_fraction": 0.10, "long_term_profit_floor_level": 0.05}, defaults=defaults,
                                changed_files=["src/tbot/engine.py", "src/tbot/web/api.py", "src/tbot/paper_trading/risk/long_term_exits.py"])
    assert len(files) == 1 and "engine.py" in files[0] and "long_term_exits.py" in files[0] and "api.py" not in files[0]


def test_a_paper_change_was_written_into_the_shadow_change_ledger():
    """Paper rows live in code. The module never imports the shadow ledger's writer, and the ledger's own writer refuses a paper key."""
    tree = ast.parse(MODULE.read_text())
    imported = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    imported |= {f"{n.module}.{a.name}" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
    assert not any("change_ledger" in name for name in imported), imported
    src = MODULE.read_text()
    assert "change_ledger.jsonl" not in src and "append_change" not in src


def test_the_paper_change_module_reached_the_live_desk():
    """Offline research code: nothing of the order path, no settings writer, no clock, no I/O."""
    tree = ast.parse(MODULE.read_text())
    imported = {(n.module or "") for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    banned = ("tbot.engine", "tbot.app", "tbot.broker", "tbot.risk", "tbot.paper_trading.risk", "tbot.storage.config", "tbot.web", "tbot.paper_trading.web", "subprocess", "socket", "sqlite3")
    assert not [i for i in imported if i.startswith(banned)], imported
    src = MODULE.read_text()
    for needle in ("datetime.now(", "datetime.utcnow(", "time.time(", "open(", ".write_text(", "os.environ"):
        assert needle not in src, needle
