"""CACHE-BOOT-WARNING (25 Nov 2026): a settings load that came from the local copy said so at INFO, like every other load.

``ConfigTable.load`` reads the shared Postgres table first and the local copy ``config_cache.json`` when Postgres cannot be read.
Both wrote the same kind of line at the same level, and the boot overlay is never read again, so a process that started on the
copy ran on it for its whole life with nothing in the log to say so. The copy was read 4 times in the whole log (17, 23 and 30
Oct and once in September), each at a boot, and the mirror was down for 15 h 11 min of the six days 19 to 24 Nov.

What these tests hold: the new lines (a WARNING at a boot on the copy, one per hour in a long spell, one on recovery that names the
rows that differ, an ERROR when both sources fail), the silence of a reader that has no database by design, the page filter that must
not eat them, and, above all, that ``load`` returns what it always returned, in the same statement order, and never raises.
Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import ast
import datetime as dt
import inspect
import itertools
import json
import logging
import pathlib
import statistics
import textwrap
import threading
import time

import pytest
import respx

from tbot.config import DEFAULTS
from tbot.storage import config_table as ct
from tbot.storage.config_table import ConfigTable
from tests._settings_source_support import FakeMirror, install_clock, write_copy

LOGGER = "tbot.storage.config_table"

COPY = {"long_term_stop_fraction": 0.2, "max_trades_per_day": 7, "long_term_mode": "act"}


@pytest.fixture
def clock(monkeypatch):
    return install_clock(monkeypatch)


def records(caplog, *levels):
    return [r for r in caplog.records if r.name == LOGGER and (not levels or r.levelno in levels)]


def said(caplog, *levels):
    return [r.getMessage() for r in records(caplog, *levels)]


def boot_on_the_copy(tmp_path, clock, *, rows=COPY, age_s=360, mirror=None):
    cache = tmp_path / "config_cache.json"
    write_copy(cache, rows, clock, age_s=age_s)
    mirror = mirror if mirror is not None else FakeMirror(connects=False)
    return ConfigTable(mirror=mirror, cache_path=cache), mirror, cache


# ---------------------------------------------------------------- 1. the boot line
def test_a_boot_on_the_settings_cache_looked_like_a_normal_boot(tmp_path, clock, caplog):
    table, _mirror, _cache = boot_on_the_copy(tmp_path, clock)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        out = table.load(DEFAULTS)
    assert out == COPY
    warnings = said(caplog, logging.WARNING)
    assert len(warnings) == 1, warnings
    text = warnings[0]
    assert "LOCAL COPY" in text and "started on" in text
    assert "config_cache.json" in text and "3 rows" in text
    assert "6 min ago" in text, "the copy's age is the file's own mtime"
    assert "NOT in force" in text and "restart" in text
    # The existing INFO line is untouched, byte for byte.
    assert said(caplog, logging.INFO) == ["3 settings loaded from local cache"]


def test_the_info_line_of_a_load_changed_its_words(tmp_path, clock, caplog):
    """``tests/test_webull_only_no_book_minute.py`` needs ``settings loaded from local cache``; the refused suffix is part of it."""
    rows = {"long_term_stop_fraction": 0.2, "no_such_key": 1}
    table, _m, _c = boot_on_the_copy(tmp_path, clock, rows=rows)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load(DEFAULTS)
    assert "1 settings loaded from local cache, 1 refused" in said(caplog, logging.INFO)
    pg = FakeMirror({"long_term_stop_fraction": 0.15, "no_such_key": 1})
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        ConfigTable(mirror=pg, cache_path=tmp_path / "other.json").load(DEFAULTS)
    assert "1 settings loaded from postgres, 1 refused" in said(caplog, logging.INFO)
    assert not [m for m in said(caplog, logging.WARNING) if m.startswith("settings:")], "a Postgres boot must be silent"


def test_a_boot_on_postgres_wrote_a_settings_warning(tmp_path, clock, caplog):
    cache = tmp_path / "config_cache.json"
    table = ConfigTable(mirror=FakeMirror(COPY), cache_path=cache)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        for _ in range(5):
            clock.advance(120)
            assert table.load(DEFAULTS) == COPY
    assert said(caplog, logging.WARNING) == [] and said(caplog, logging.ERROR) == []


def test_a_copy_boot_with_a_slow_postgres_was_not_named(tmp_path, clock, caplog):
    """23 Oct: a statement exceeded its deadline and the connection was cut, so Postgres was not dead, only slow. The boot read the copy."""
    table, _m, _c = boot_on_the_copy(tmp_path, clock, mirror=FakeMirror(COPY, select_fails=True))
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert table.load(DEFAULTS) == COPY
    assert len(said(caplog, logging.WARNING)) == 1 and "LOCAL COPY" in said(caplog, logging.WARNING)[0]


# ---------------------------------------------------------------- 2. the recovery line
def test_rows_changed_during_a_cache_spell_were_not_named(tmp_path, clock, caplog):
    table, mirror, _c = boot_on_the_copy(tmp_path, clock, rows=COPY, age_s=60)
    table.load(DEFAULTS)                                           # the boot, on the copy
    clock.advance(3 * 3600 + 26 * 60)
    mirror.connects = True
    mirror.rows = {"long_term_stop_fraction": 0.15, "max_trades_per_day": 7, "long_term_mode": "act"}
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        out = table.load(DEFAULTS)
    assert out["long_term_stop_fraction"] == 0.15
    warnings = said(caplog, logging.WARNING)
    assert len(warnings) == 1, warnings
    text = warnings[0]
    assert "Postgres is back after 3 h 26 min" in text
    assert "1 row(s) differ" in text and "long_term_stop_fraction 0.2 -> 0.15" in text
    assert "max_trades_per_day" not in text and "long_term_mode" not in text, "an equal row was named"
    assert "started on the copy" in text and "restart while flat to apply the rows above" in text, (
        "a process that booted on the copy must be told to restart, and when: while flat (a restart rule of this repository)")


def test_a_recovery_with_no_difference_said_so(tmp_path, clock, caplog):
    table, mirror, _c = boot_on_the_copy(tmp_path, clock)
    table.load(DEFAULTS)
    clock.advance(1800)
    mirror.connects = True
    mirror.rows = dict(COPY)
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load(DEFAULTS)
    (line,) = [m for m in said(caplog) if m.startswith("settings:")]
    assert "Postgres is back after 30 min" in line and "no row differs" in line
    assert "no restart is needed" in line
    assert said(caplog, logging.WARNING) == [line], (
        "the boot was announced at WARNING, so its end is too: the page's quiet filter drops INFO and the page's read is the one that sees "
        "Postgres return")


def test_the_end_of_a_spell_that_said_nothing_was_called_a_warning(tmp_path, clock, caplog):
    """A mirror blip under 300 s wrote nothing, so its end is an INFO line at most; and a spell that WAS announced is closed at WARNING,
    inside the page's own read too."""
    from tbot.app import _quiet_page_read

    cache = tmp_path / "config_cache.json"
    mirror = FakeMirror(COPY)
    table = ConfigTable(mirror=mirror, cache_path=cache)
    table.load(DEFAULTS)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        write_copy(cache, COPY, clock, age_s=10)
        mirror.connects = False
        table.load(DEFAULTS)
        clock.advance(100)
        mirror.connects = True
        table.load(DEFAULTS)                                       # a 100 s blip, then Postgres, nothing differs
        assert [r.levelno for r in records(caplog) if r.getMessage().startswith("settings:")] == [logging.INFO]
        caplog.clear()
        write_copy(cache, COPY, clock, age_s=10)
        mirror.connects = False
        with _quiet_page_read():
            table.load(DEFAULTS)
            clock.advance(ct.SPELL_WARN_AFTER_S + 1)
            table.load(DEFAULTS)                                   # announced at WARNING
            mirror.connects = True
            clock.advance(60)
            table.load(DEFAULTS)                                   # and closed at WARNING, in the page's read
    lines = [(r.levelno, r.getMessage()) for r in records(caplog) if r.getMessage().startswith("settings:")]
    assert [level for level, _ in lines] == [logging.WARNING, logging.WARNING], lines
    assert "tiers have been read" in lines[0][1] and "Postgres is back" in lines[1][1] and "no row differs" in lines[1][1]


def test_a_process_that_booted_on_postgres_was_told_to_restart(tmp_path, clock, caplog):
    """A spell inside a process that booted on Postgres: only the strategy tiers were read from the copy, and they follow Postgres again."""
    cache = tmp_path / "config_cache.json"
    mirror = FakeMirror(COPY)
    table = ConfigTable(mirror=mirror, cache_path=cache)
    table.load(DEFAULTS)
    mirror.connects = False
    write_copy(cache, COPY, clock, age_s=120)
    clock.advance(10)
    table.load(DEFAULTS)                                           # the spell opens
    clock.advance(900)
    mirror.connects = True
    mirror.rows = {**COPY, "long_term_mode": "shadow"}
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load(DEFAULTS)
    (text,) = said(caplog, logging.WARNING)
    assert "Postgres is back after 15 min" in text and "long_term_mode \"act\" -> \"shadow\"" in text
    assert "strategy tiers" in text and "follow Postgres again" in text
    assert "started on the copy" not in text and "restart" not in text


def test_a_recovery_named_a_row_that_only_one_side_held(tmp_path, clock, caplog):
    """A row the copy served and Postgres no longer holds (or the reverse) is a difference too: it is named, with ``(absent)``."""
    table, mirror, _c = boot_on_the_copy(tmp_path, clock, rows=COPY)
    table.load(DEFAULTS)
    mirror.connects = True
    mirror.rows = {"long_term_stop_fraction": 0.15, "long_term_mode": "act", "max_dte": 50}
    clock.advance(600)
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load(DEFAULTS)
    (text,) = said(caplog, logging.WARNING)
    assert "3 row(s) differ" in text
    assert "long_term_stop_fraction 0.2 -> 0.15" in text
    assert "max_dte (absent) -> 50" in text and "max_trades_per_day 7 -> (absent)" in text
    assert text.index("long_term_stop_fraction") < text.index("max_dte") < text.index("max_trades_per_day"), "rows are named in key order"
    assert "long_term_mode" not in text


def test_a_row_that_changed_type_was_called_unchanged(tmp_path, clock, caplog):
    """``800`` and ``800.0`` are equal in Python and are two different rows in the table's JSON (and ``True`` equals ``1``). A comparison with
    ``==`` alone says nothing differs; the recovery line names the row."""
    table, mirror, _c = boot_on_the_copy(tmp_path, clock, rows={"max_cost_per_contract": 800})
    table.load(DEFAULTS)
    mirror.connects = True
    mirror.rows = {"max_cost_per_contract": 800.0}
    clock.advance(120)
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load(DEFAULTS)
    (text,) = said(caplog, logging.WARNING)
    assert "1 row(s) differ" in text and "max_cost_per_contract 800 -> 800.0" in text, text


def test_a_caller_that_edited_the_returned_rows_changed_the_recovery(tmp_path, clock, caplog):
    """``load`` hands its caller the accepted mapping. What the watch keeps of the copy's rows is a COPY of it: a caller that clears or edits
    what it was given must not change what the recovery compares."""
    table, mirror, _c = boot_on_the_copy(tmp_path, clock)
    served = table.load(DEFAULTS)
    served.clear()                                                  # the caller owns the mapping it was returned
    mirror.connects = True
    mirror.rows = dict(COPY)
    clock.advance(30)
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load(DEFAULTS)
    (line,) = [m for m in said(caplog) if m.startswith("settings: Postgres is back")]
    assert "no row differs" in line, line


def test_a_recovery_named_more_than_ten_rows(tmp_path, clock, caplog, monkeypatch):
    """At most ten names and the rest counted: a long list must not push the one line past a screen."""
    many_before = {f"k{n:02d}": n for n in range(14)}
    many_after = {f"k{n:02d}": n + 1 for n in range(14)}
    monkeypatch.setattr(ct, "validate_overlay", lambda raw, defaults: (dict(raw), []))
    cache = tmp_path / "config_cache.json"
    write_copy(cache, many_before, clock, age_s=60)
    mirror = FakeMirror(connects=False)
    table = ConfigTable(mirror=mirror, cache_path=cache)
    table.load({})
    mirror.connects = True
    mirror.rows = many_after
    clock.advance(400)
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load({})
    (text,) = said(caplog, logging.WARNING)
    assert "14 row(s) differ" in text and "k00 0 -> 1" in text and "k09 9 -> 10" in text
    assert "k10 " not in text and "and 4 more" in text


def test_the_warning_leaked_a_setting_value_that_is_a_secret(tmp_path, clock, caplog):
    """The copy holds only rows the table accepts: a credential is refused by ``validate_overlay`` before any line can name it, and a long
    value is cut to 40 characters."""
    secret = "sk-or-v1-THE-SECRET-VALUE"
    long_value = "x" * 200
    rows = {"long_term_stop_fraction": 0.2, "openrouter_api_key": secret, "sqlite_path": "/tmp/" + secret}
    table, mirror, _c = boot_on_the_copy(tmp_path, clock, rows=rows)
    table.load(DEFAULTS)
    clock.advance(500)
    mirror.connects = True
    mirror.rows = {"long_term_stop_fraction": 0.15}
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load(DEFAULTS)
    assert secret not in " ".join(r.getMessage() for r in caplog.records), "a credential reached the log"
    assert len(ct._show_value(long_value)) <= 43 and ct._show_value(long_value).endswith("...")
    assert ct._show_value("k" * 100, ).startswith("\"kkkk")
    assert ct._show_name("n" * 100).endswith("...") and len(ct._show_name("n" * 100)) <= 43


def test_a_value_of_exactly_forty_characters_was_cut():
    """The cut is at 40 characters, inclusive: a 40-character name or value is written whole, a 41-character one is cut to 40 and marked."""
    whole = '"' + "x" * 38 + '"'
    assert len(whole) == 40 and ct._show_value("x" * 38) == whole
    assert ct._show_value("x" * 39) == '"' + "x" * 39 + "..."
    assert ct._show_name("n" * 40) == "n" * 40 and ct._show_name("n" * 41) == "n" * 40 + "..."


# ---------------------------------------------------------------- 3 and 4. silence by design
def test_a_reader_with_no_mirror_was_warned_about_its_cache(tmp_path, clock, caplog):
    """capital, the end-of-day review and manual close read the copy on purpose (``mirror=None``): no WARNING, no ERROR."""
    cache = tmp_path / "config_cache.json"
    write_copy(cache, COPY, clock, age_s=86_400)
    table = ConfigTable(mirror=None, cache_path=cache)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        for _ in range(3):
            assert table.load(DEFAULTS) == COPY
            clock.advance(900)
        empty = ConfigTable(mirror=None, cache_path=tmp_path / "absent.json")
        assert empty.load(DEFAULTS) == {}
    assert said(caplog, logging.WARNING) == [] and said(caplog, logging.ERROR) == []
    status = table.status()
    assert status["by_design"] is True and status["degraded"] is False and status["booted_on_copy"] is False


def test_a_host_with_no_database_was_warned_about_its_cache(tmp_path, clock, caplog):
    """No ``SUPABASE_DB_URL``: "a supported configuration" (``app.build``). The real mirror reports ``enabled`` False."""
    from tbot.storage.postgres import PostgresMirror

    mirror = PostgresMirror(dsn="", queue_path=tmp_path / "q.db")
    assert mirror.enabled is False
    cache = tmp_path / "config_cache.json"
    write_copy(cache, COPY, clock, age_s=7200)
    table = ConfigTable(mirror=mirror, cache_path=cache)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert table.load(DEFAULTS) == COPY
        clock.advance(7200)
        assert table.load(DEFAULTS) == COPY
        assert ConfigTable(mirror=mirror, cache_path=tmp_path / "absent.json").load(DEFAULTS) == {}
    assert said(caplog, logging.WARNING) == [] and said(caplog, logging.ERROR) == []
    assert table.status()["by_design"] is True and table.status()["degraded"] is False


def test_a_mirror_that_cannot_say_whether_it_is_enabled_was_called_a_database(tmp_path, clock, caplog):
    """A stand-in with no ``enabled`` attribute (the older test doubles) is read as no database, like ``ensure`` reads it."""

    class Bare:
        def connect(self):
            return False

    table, _m, _c = boot_on_the_copy(tmp_path, clock, mirror=Bare())
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert table.load(DEFAULTS) == COPY
    assert said(caplog, logging.WARNING) == []


# ---------------------------------------------------------------- 5 and 6. the spell
def test_a_cache_spell_wrote_a_warning_every_cycle(tmp_path, clock, caplog):
    table, _m, _c = boot_on_the_copy(tmp_path, clock)
    stamps = []
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        for _ in range(1000):                                     # 1,000 loads at 60 s: 16 h 39 min on the copy
            before = len(records(caplog, logging.WARNING))
            table.load(DEFAULTS)
            if len(records(caplog, logging.WARNING)) > before:
                stamps.append(clock.mono)
            clock.advance(60)
    warnings = said(caplog, logging.WARNING)
    assert 1 <= len(warnings) <= 17, f"{len(warnings)} lines for 16 h 39 min"
    assert all(b - a >= ct.SPELL_REWARN_EVERY_S for a, b in itertools.pairwise(stamps)), stamps
    assert "started on" in warnings[0]
    assert all("tiers have been read from the LOCAL COPY for" in w for w in warnings[1:]), warnings[1]


def test_a_short_mirror_blip_was_called_a_cache_spell(tmp_path, clock, caplog):
    cache = tmp_path / "config_cache.json"
    mirror = FakeMirror(COPY)
    table = ConfigTable(mirror=mirror, cache_path=cache)
    table.load(DEFAULTS)                                           # a normal boot on Postgres
    write_copy(cache, COPY, clock, age_s=100)
    clock.advance(100)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        mirror.connects = False
        table.load(DEFAULTS)                                       # the spell opens: nothing is said
        clock.advance(150)
        table.load(DEFAULTS)
        clock.advance(149)
        table.load(DEFAULTS)                                       # 299 s into the spell
        assert said(caplog, logging.WARNING) == [], "a blip under 300 s must write nothing"
        mirror.connects = True
        table.load(DEFAULTS)                                       # recovery, nothing differs
    assert said(caplog, logging.WARNING) == []
    # And a spell that lasts 300 s or more does warn, once.
    write_copy(cache, COPY, clock, age_s=10)
    mirror.connects = False
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load(DEFAULTS)
        clock.advance(ct.SPELL_WARN_AFTER_S)
        table.load(DEFAULTS)
        table.load(DEFAULTS)
    warnings = said(caplog, logging.WARNING)
    assert len(warnings) == 1 and "tiers have been read from the LOCAL COPY for 5 min" in warnings[0], warnings
    assert "started on" not in warnings[0]


def test_a_recovered_spell_was_never_closed(tmp_path, clock, caplog):
    cache = tmp_path / "config_cache.json"
    mirror = FakeMirror(COPY)
    table = ConfigTable(mirror=mirror, cache_path=cache)
    table.load(DEFAULTS)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        for spell in (1, 2):
            write_copy(cache, COPY, clock, age_s=30)
            mirror.connects = False
            clock.advance(60)
            table.load(DEFAULTS)
            assert table.status()["since"] is not None and table.status()["degraded"] is True
            clock.advance(400)
            table.load(DEFAULTS)
            spell_lines = [m for m in said(caplog, logging.WARNING) if "tiers have been read" in m]
            assert len(spell_lines) == spell, "each spell warns by itself, even within an hour of the last"
            mirror.connects = True
            clock.advance(60)
            table.load(DEFAULTS)
            status = table.status()
            assert status["since"] is None and status["degraded"] is False and status["source"] == "postgres"
            assert status["recovered_at"] is not None
    closing = [m for m in said(caplog) if m.startswith("settings: Postgres is back")]
    assert len(closing) == 2, "the first good Postgres load after a spell writes exactly one line"


def test_a_recovery_line_was_written_with_no_spell(tmp_path, clock, caplog):
    mirror = FakeMirror(COPY)
    table = ConfigTable(mirror=mirror, cache_path=tmp_path / "config_cache.json")
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        for _ in range(4):
            table.load(DEFAULTS)
    assert not [m for m in said(caplog) if m.startswith("settings:")]


@pytest.mark.parametrize("wall_step_s", [10 * 3600, -2 * 3600])
def test_a_step_of_the_wall_clock_changed_the_length_of_a_spell(wall_step_s, tmp_path, clock, caplog):
    """A spell is timed on the MONOTONIC clock. A step of the wall clock, forward or back, cannot lengthen or shorten it; and the host's SLEEP
    is not counted either, because on macOS that clock stops while the machine sleeps. So after a 10-hour sleep the closing line says the
    awake minutes (3), while ``status()``'s stamps (the wall clock, what the page shows) are 10 hours apart. The line is a diagnostic. (A
    correction by ``tbot.ops.hostclock.hidden_seconds`` was weighed and not made: that module imports pandas through
    ``tbot.market_calendar``, and this module is on the boot path of every reader of the settings.)"""
    table, mirror, _c = boot_on_the_copy(tmp_path, clock)
    table.load(DEFAULTS)                                            # the boot, on the copy: the spell opens here
    opened = clock.wall
    clock.wall += dt.timedelta(seconds=wall_step_s)                 # the wall clock steps (or the host sleeps) ...
    clock.mono += 180                                               # ... and the monotonic clock saw 3 minutes
    mirror.connects = True
    mirror.rows = {**COPY, "max_trades_per_day": 9}
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load(DEFAULTS)
    (text,) = said(caplog, logging.WARNING)
    assert "Postgres is back after 3 min" in text, text
    gap = dt.datetime.fromisoformat(table.status()["recovered_at"]) - opened
    assert gap == dt.timedelta(seconds=wall_step_s), "the status stamps are the wall clock's"


# ---------------------------------------------------------------- 7. the page's quiet filter
def test_the_cache_warning_was_dropped_by_the_page_read_filter(tmp_path, clock, caplog):
    """The page's own tier read runs inside ``_quiet_page_read`` and, in an outage, IS the main reader. Its filter drops INFO and two
    routine WARNINGs; every new WARNING and ERROR must still reach the log."""
    from tbot.app import _ROUTINE_PAGE_READ_WARNINGS, _quiet_page_read

    table, mirror, _c = boot_on_the_copy(tmp_path, clock)
    none_table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=tmp_path / "absent.json")
    with caplog.at_level(logging.DEBUG, logger=LOGGER), _quiet_page_read():
        table.load(DEFAULTS)                                       # the boot warning
        clock.advance(400)
        table.load(DEFAULTS)                                       # a spell that is already one warning old: silent
        clock.advance(ct.SPELL_REWARN_EVERY_S)
        table.load(DEFAULTS)                                       # the hourly warning
        mirror.connects = True
        mirror.rows = {"long_term_stop_fraction": 0.15}
        table.load(DEFAULTS)                                       # the recovery
        none_table.load(DEFAULTS)                                  # the ERROR
    texts = said(caplog, logging.WARNING, logging.ERROR)
    assert [t for t in texts if "started on" in t], "the boot warning was dropped by the page read filter"
    assert [t for t in texts if "tiers have been read" in t], "the spell warning was dropped by the page read filter"
    assert [t for t in texts if "Postgres is back" in t], "the recovery warning was dropped by the page read filter"
    assert [t for t in texts if "BUILT-IN defaults" in t], "the ERROR was dropped by the page read filter"
    assert not [m for m in said(caplog, logging.INFO)], "the page read keeps its INFO lines out of the log"
    for text in texts:
        for routine in _ROUTINE_PAGE_READ_WARNINGS:
            assert routine not in text, f"{text!r} holds a phrase the page filter drops"


def test_a_new_line_held_a_phrase_the_page_filter_drops(tmp_path, clock, caplog, monkeypatch):
    """Every kind of line the feature writes, from one run that produces them all (boot, the hourly warning, both recoveries, the ERROR and the
    watch's own failure), holds neither routine phrase of ``_QuietPageRead``."""
    from tbot.app import _ROUTINE_PAGE_READ_WARNINGS

    table, mirror, _c = boot_on_the_copy(tmp_path, clock)
    none_table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=tmp_path / "absent.json")
    broken = ConfigTable(mirror=FakeMirror(connects=False), cache_path=tmp_path / "config_cache.json")
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load(DEFAULTS)
        clock.advance(ct.SPELL_REWARN_EVERY_S)
        table.load(DEFAULTS)
        mirror.connects = True
        mirror.rows = {"long_term_stop_fraction": 0.15}
        table.load(DEFAULTS)                                       # a recovery with differing rows
        mirror.connects = False
        clock.advance(10)
        table.load(DEFAULTS)
        mirror.connects = True
        mirror.rows = {"long_term_stop_fraction": 0.15}
        clock.advance(10)
        table.load(DEFAULTS)                                       # a recovery with none (copy was rewritten from Postgres)
        none_table.load(DEFAULTS)
        monkeypatch.setattr(ct, "_wall_now", lambda: (_ for _ in ()).throw(RuntimeError("x")))
        broken.load(DEFAULTS)
    mine = [m for m in said(caplog) if m.startswith("settings:")]
    kinds = ("started on", "tiers have been read", "Postgres is back", "no readable local copy", "watch failed")
    for kind in kinds:
        assert [m for m in mine if kind in m], f"the run never produced a {kind!r} line: {mine}"
    for text in mine:
        for routine in _ROUTINE_PAGE_READ_WARNINGS:
            assert routine not in text, f"{text!r} holds a phrase the page filter drops"


# ---------------------------------------------------------------- 8. both sources failing
def test_no_settings_source_at_all_booted_on_the_built_in_defaults_in_silence(tmp_path, clock, caplog):
    table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=tmp_path / "config_cache.json")
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert table.load(DEFAULTS) == {}
        errors = said(caplog, logging.ERROR)
        assert len(errors) == 1, errors
        text = errors[0]
        assert "no readable local copy" in text and "BUILT-IN defaults" in text
        assert "long_term_stop_fraction" in text and "0.2" in text, "the example must name a key whose built-in value differs from the table's"
        assert "restart while flat" in text.lower()
        clock.advance(60)
        table.load(DEFAULTS)
        clock.advance(1800)
        table.load(DEFAULTS)
        assert len(said(caplog, logging.ERROR)) == 1, "at most one ERROR an hour"
        clock.advance(1800)
        table.load(DEFAULTS)
        errors = said(caplog, logging.ERROR)
        assert len(errors) == 2
        assert "strategy tiers are read from the BUILT-IN defaults" in errors[1] and "moved between shadow and paper" in errors[1]
        assert "this process runs on the BUILT-IN defaults" not in errors[1], "the later line is not the boot line"
    status = table.status()
    assert status["source"] == "none" and status["degraded"] is True and status["loads"] == 4


def test_an_unreadable_copy_and_a_dead_postgres_were_one_quiet_boot(tmp_path, clock, caplog):
    cache = tmp_path / "config_cache.json"
    cache.write_text("{ this is not json")
    table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=cache)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert table.load(DEFAULTS) == {}
    assert any(m.startswith("last-known-good settings unreadable") for m in said(caplog, logging.WARNING))
    (error,) = said(caplog, logging.ERROR)
    assert "BUILT-IN defaults" in error


def test_a_host_with_no_database_and_no_copy_was_called_an_error(tmp_path, clock, caplog):
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert ConfigTable(mirror=None, cache_path=tmp_path / "absent.json").load(DEFAULTS) == {}
        assert ConfigTable(mirror=FakeMirror(enabled=False, connects=False), cache_path=None).load(DEFAULTS) == {}
    assert said(caplog, logging.ERROR) == [] and said(caplog, logging.WARNING) == []


def test_a_boot_with_no_source_that_later_reached_postgres_was_not_closed(tmp_path, clock, caplog):
    mirror = FakeMirror({"long_term_stop_fraction": 0.15}, connects=False)
    table = ConfigTable(mirror=mirror, cache_path=tmp_path / "config_cache.json")
    table.load(DEFAULTS)
    clock.advance(240)
    mirror.connects = True
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert table.load(DEFAULTS) == {"long_term_stop_fraction": 0.15}
    (text,) = said(caplog, logging.WARNING)
    assert "Postgres is back after 4 min with no settings source" in text
    assert "BUILT-IN defaults" in text and "restart" in text
    assert table.status()["source"] == "postgres" and table.status()["booted_on_defaults"] is True


def test_a_boot_on_the_defaults_that_later_read_a_copy_was_not_told_to_restart(tmp_path, clock, caplog):
    """Started with no source at all, then a copy appeared, then Postgres came back and agreed with the copy: the process still runs on
    the built-in defaults, so "no row differs" would be a false comfort. It is told to restart, at WARNING, whatever the diff."""
    cache = tmp_path / "config_cache.json"
    mirror = FakeMirror(dict(COPY), connects=False)
    table = ConfigTable(mirror=mirror, cache_path=cache)
    table.load(DEFAULTS)                                           # nothing answers: the boot is on the defaults
    write_copy(cache, COPY, clock, age_s=30)
    clock.advance(120)
    assert table.load(DEFAULTS) == COPY                            # a copy can be read now
    status = table.status()
    assert status["source"] == "local cache" and status["booted_on_defaults"] is True and status["booted_on_copy"] is False
    mirror.connects = True
    clock.advance(120)
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load(DEFAULTS)
    (text,) = said(caplog, logging.WARNING)
    assert "no row differs" in text and "started on the BUILT-IN defaults" in text and "restart while flat to read them" in text
    assert table.status()["needs_restart"] is True and table.status()["differing_rows"] == 0


def test_a_later_spell_forgot_that_the_process_booted_on_stale_rows(tmp_path, clock, caplog):
    """A process that started on a copy that differed from Postgres keeps running on those rows: a LATER spell's recovery says so again."""
    table, mirror, cache = boot_on_the_copy(tmp_path, clock, rows=COPY)
    table.load(DEFAULTS)
    mirror.connects = True
    mirror.rows = {**COPY, "max_trades_per_day": 9}
    clock.advance(200)
    table.load(DEFAULTS)                                           # the boot spell ends: 1 row differs
    assert table.status()["needs_restart"] is True
    write_copy(cache, mirror.rows, clock, age_s=10)
    mirror.connects = False
    clock.advance(100)
    table.load(DEFAULTS)
    clock.advance(100)
    mirror.connects = True
    caplog.clear()
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load(DEFAULTS)
    (line,) = [m for m in said(caplog) if m.startswith("settings: Postgres is back")]
    assert "no row differs" in line and "still runs on the rows it booted with" in line and "started on the copy," not in line


# ---------------------------------------------------------------- 9. the age
def test_an_unreadable_cache_age_was_called_zero(tmp_path, clock, caplog):
    class StatFails(pathlib.PosixPath):
        def stat(self, *args, **kwargs):
            raise PermissionError("stat refused")

        def exists(self, *args, **kwargs):
            return True

    cache = StatFails(tmp_path / "config_cache.json")
    cache.write_text(json.dumps(COPY))
    table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=cache)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert table.load(DEFAULTS) == COPY
    (text,) = said(caplog, logging.WARNING)
    assert "age unknown" in text and "0 min" not in text and "0 s" not in text and "last written" not in text
    assert table.status()["copy_written_at"] is None


def test_an_mtime_in_the_future_was_called_zero(tmp_path, clock, caplog):
    table, _m, _c = boot_on_the_copy(tmp_path, clock, age_s=-3600)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        table.load(DEFAULTS)
    (text,) = said(caplog, logging.WARNING)
    assert "age unknown" in text and "0 min" not in text and "ago" not in text.split("(")[1].split(")")[0]
    assert table.status()["copy_written_at"] is None


def test_the_copy_age_words(tmp_path):
    assert ct.duration_words(0) == "0 s" and ct.duration_words(45) == "45 s"
    assert ct.duration_words(60) == "1 min" and ct.duration_words(52 * 60 + 59) == "52 min"
    assert ct.duration_words(3 * 3600 + 26 * 60) == "3 h 26 min" and ct.duration_words(7200) == "2 h"
    assert ct.duration_words(26 * 3600) == "1 d 2 h" and ct.duration_words(-5) == "0 s"


# ---------------------------------------------------------------- 10. what load returns
def _scenario(kind, tmp_path, clock):
    """One table, one sequence of loads. Returns what the loader returned each time, its complaints, the copy's bytes and the
    log lines that are NOT the new ``settings:`` ones, in order."""
    cache = tmp_path / "config_cache.json"
    rows = {"long_term_stop_fraction": 0.15, "max_trades_per_day": 7, "no_such_key": 3}
    if kind == "postgres":
        mirror, steps = FakeMirror(rows), [0, 0]
    elif kind == "cache":
        write_copy(cache, rows, clock, age_s=600)
        mirror, steps = FakeMirror(connects=False), [0, 400, 3700]
    elif kind == "empty_cache":
        write_copy(cache, {}, clock, age_s=600)
        mirror, steps = FakeMirror(connects=False), [0, 0]
    elif kind == "corrupt_cache":
        cache.write_text("{ not json")
        mirror, steps = FakeMirror(connects=False), [0, 0]
    elif kind == "both_failing":
        mirror, steps = FakeMirror(connects=False), [0, 400]
    elif kind == "recovery":
        write_copy(cache, {"long_term_stop_fraction": 0.2}, clock, age_s=600)
        mirror, steps = FakeMirror(rows, connects=False), [0, 500, "up"]
    elif kind == "select_fails":
        write_copy(cache, rows, clock, age_s=600)
        mirror, steps = FakeMirror(rows, select_fails=True), [0, 0]
    else:                                                          # "no_mirror"
        write_copy(cache, rows, clock, age_s=600)
        mirror, steps = None, [0, 0]
    table = ConfigTable(mirror=mirror, cache_path=cache)
    returned = []
    for step in steps:
        if step == "up":
            mirror.connects = True
        elif step:
            clock.advance(step)
        returned.append(table.load(dict(DEFAULTS)))
    complaints = list(table.complaints)
    blob = cache.read_bytes() if cache.exists() else None
    return returned, complaints, blob


KINDS = ("postgres", "cache", "empty_cache", "corrupt_cache", "both_failing", "recovery", "select_fails", "no_mirror")


@pytest.mark.parametrize("kind", KINDS)
def test_the_settings_line_changed_what_the_loader_returned(kind, tmp_path, clock, caplog, monkeypatch):
    """The alarm is an observer: with it on and off, the same inputs give the same mapping, the same complaints, the same copy file and
    the same OTHER log lines in the same order. The only difference is lines that start with ``settings:``."""
    out = {}
    for switch in (True, False):
        monkeypatch.setattr(ct, "WARN_ON_CACHE_SPELL", switch)
        sub = tmp_path / ("on" if switch else "off")
        sub.mkdir()
        caplog.clear()
        with caplog.at_level(logging.DEBUG, logger=LOGGER):
            result = _scenario(kind, sub, clock)
        other = [(r.levelno, r.getMessage()) for r in records(caplog) if not r.getMessage().startswith("settings:")]
        mine = [r.getMessage() for r in records(caplog) if r.getMessage().startswith("settings:")]
        out[switch] = (result, other, mine)
    (on_result, on_other, _on_mine), (off_result, off_other, off_mine) = out[True], out[False]
    assert on_result[0] == off_result[0], "the returned mapping differs with the alarm on"
    assert on_result[1] == off_result[1], "the complaints differ with the alarm on"
    assert on_result[2] == off_result[2], "the copy file differs with the alarm on"
    assert on_other == off_other, "an existing log line moved, changed or vanished with the alarm on"
    assert off_mine == [], "the switch off must write none of the new lines"


def test_the_load_function_lost_a_statement_or_reordered_two(tmp_path):
    """``load`` is the boot path. Its statements, with the two observer calls taken out, are the statements of ``20529576`` in the same order."""
    old = textwrap.dedent("""
        raw = self._from_postgres()
        source = "postgres"
        if raw is None:
            raw = self._from_cache()
            source = "local cache"
        if raw is None:
            self._declare_cadence(defaults, {})
            return {}

        accepted, complaints = validate_overlay(raw, defaults)
        self._declare_cadence(defaults, accepted)
        self.complaints = complaints
        for c in complaints:
            log.warning("config row refused (%s): %s", source, c)
        if accepted and source == "postgres":
            self._to_cache(raw)
        if accepted:
            log.info("%d settings loaded from %s%s", len(accepted), source,
                     f", {len(complaints)} refused" if complaints else "")
        return accepted
    """)

    class _Strip(ast.NodeTransformer):
        removed = 0

        def visit_Expr(self, node):
            call = node.value
            if (isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute)
                    and isinstance(call.func.value, ast.Name) and call.func.value.id == "self"
                    and call.func.attr.startswith("_watch_")):
                _Strip.removed += 1
                return None
            return node

    tree = ast.parse(textwrap.dedent(inspect.getsource(ConfigTable.load)))
    func = tree.body[0]
    body = func.body[1:] if (isinstance(func.body[0], ast.Expr) and isinstance(func.body[0].value, ast.Constant)) else func.body
    func.body = body
    func = _Strip().visit(func)
    ast.fix_missing_locations(func)
    assert _Strip.removed == 2, f"load calls {_Strip.removed} observer hooks, not two"
    now = [ast.dump(s) for s in func.body]
    then = [ast.dump(s) for s in ast.parse(old).body]
    assert now == then, "a statement of ConfigTable.load was edited, removed or reordered"


def test_the_source_watch_raised_into_the_boot_path(tmp_path, clock, caplog, monkeypatch):
    """A fault in the watch is logged once at WARNING and never reaches the loader: it returns what it always returned."""
    table, _m, _c = boot_on_the_copy(tmp_path, clock)

    def boom():
        raise RuntimeError("the clock failed")

    monkeypatch.setattr(ct, "_wall_now", boom)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        for _ in range(3):
            assert table.load(DEFAULTS) == COPY
    failures = [m for m in said(caplog, logging.WARNING) if "watch failed" in m]
    assert len(failures) == 1, failures
    assert "RuntimeError" in failures[0] and "loading is unaffected" in failures[0]


@pytest.mark.parametrize("exc", [RuntimeError, TypeError, OverflowError, OSError, ValueError, AttributeError, KeyError])
@pytest.mark.parametrize("kind", ["copy", "postgres", "none"])
def test_a_faulting_watch_raised_into_the_load(exc, kind, tmp_path, clock, caplog, monkeypatch):
    """The watch is an observer on the boot path. Whatever class its fault has, and whichever of the three hooks calls it (a read of the copy,
    a read of Postgres, no source at all), ``load`` returns what it returns with a healthy watch, three times, and the fault is ONE WARNING that
    names the class. A hook that caught only ``RuntimeError`` would let a ``TypeError`` or an ``OSError`` out of ``ConfigTable.load`` into
    ``build()``: a boot crash loop (review S1; the first form of this test injected one class on one path)."""

    def make(folder):
        folder.mkdir()
        cache = folder / "config_cache.json"
        if kind == "copy":
            write_copy(cache, COPY, clock, age_s=60)
        return ConfigTable(mirror=FakeMirror(dict(COPY), connects=(kind == "postgres")), cache_path=cache)

    expected = make(tmp_path / "healthy").load(dict(DEFAULTS))                    # the watch healthy
    assert expected == (COPY if kind != "none" else {})

    def boom():
        raise exc("the watch's clock failed")

    monkeypatch.setattr(ct, "_wall_now", boom)
    table = make(tmp_path / "faulting")
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        got = [table.load(dict(DEFAULTS)) for _ in range(3)]
    assert got == [expected] * 3, "a faulting watch changed what load returned"
    failures = [m for m in said(caplog, logging.WARNING) if "watch failed" in m]
    assert len(failures) == 1 and f"({exc.__name__})" in failures[0], failures


def test_the_status_of_a_broken_watch_raised(tmp_path, clock):
    table, _m, _c = boot_on_the_copy(tmp_path, clock)
    table.load(DEFAULTS)
    table._watch.spell_since = object()                              # a stamp that cannot be written as text
    status = table.status()
    assert isinstance(status, dict) and "source" in status and status.get("reported") is True


def test_the_switch_off_wrote_nothing_and_said_not_reported(tmp_path, clock, caplog, monkeypatch):
    monkeypatch.setattr(ct, "WARN_ON_CACHE_SPELL", False)
    table, _m, _c = boot_on_the_copy(tmp_path, clock)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert table.load(DEFAULTS) == COPY
    assert [m for m in said(caplog) if m.startswith("settings:")] == []
    assert said(caplog, logging.INFO) == ["3 settings loaded from local cache"]
    assert table.status()["reported"] is False and table.status()["source"] is None


def test_the_source_watch_slowed_the_load(tmp_path, clock, monkeypatch):
    """Median cost of a load with the watch on, minus off, over 400 loads of each path. The watch is a few attribute writes and, for a
    copy read, one ``stat``; a millisecond is already a thousand times what it needs."""
    cache = tmp_path / "config_cache.json"
    write_copy(cache, {**COPY, "held_read_mode": "off"}, clock, age_s=60)

    def median_cost(switch, connects):
        monkeypatch.setattr(ct, "WARN_ON_CACHE_SPELL", switch)
        mirror = FakeMirror({**COPY, "held_read_mode": "off"}, connects=connects)
        table = ConfigTable(mirror=mirror, cache_path=cache)
        cost = []
        for _ in range(400):
            start = time.perf_counter()
            table.load(DEFAULTS)
            cost.append(time.perf_counter() - start)
        return statistics.median(cost)

    for connects in (True, False):
        on = min(median_cost(True, connects) for _ in range(3))
        off = min(median_cost(False, connects) for _ in range(3))
        assert on - off < 0.001, f"the watch added {(on - off) * 1e6:.0f} microseconds to a load (connects={connects})"


# ---------------------------------------------------------------- 14. threads
class _SlowLoads:
    """The count of loads, as a descriptor that yields the processor for 2 ms after every read.

    Whatever critical section reads the count then holds its thread there long enough for another thread to arrive: with the lock, the
    others wait and the decision "is this the first load?" is made once; without it, or with the read taken before the lock, two
    threads both read 0 and both write the boot line. A deterministic seam where a race would otherwise show once in a thousand runs."""

    def __get__(self, obj, owner=None):
        if obj is None:
            return 0
        value = obj.__dict__.get("_loads", 0)
        time.sleep(0.002)
        return value

    def __set__(self, obj, value):
        obj.__dict__["_loads"] = value


def test_the_cache_warning_took_the_lock_from_another_thread(tmp_path, clock, caplog, monkeypatch):
    """Six threads load at once on a table that has never loaded: exactly one is the boot, and exactly one boot line is written."""
    monkeypatch.setattr(ct._SourceWatch, "loads", _SlowLoads())
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        for round_ in range(8):
            caplog.clear()
            cache = tmp_path / f"copy{round_}.json"
            write_copy(cache, COPY, clock, age_s=60)
            barrier = threading.Barrier(6)
            table = ConfigTable(mirror=FakeMirror(connects=False, barrier=barrier), cache_path=cache)
            results = []
            threads = [threading.Thread(target=lambda r=results, t=table: r.append(t.load(DEFAULTS))) for _ in range(6)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()
            assert results == [COPY] * 6
            boots = [m for m in said(caplog, logging.WARNING) if "started on" in m]
            assert len(boots) == 1, f"round {round_}: {len(boots)} boot lines from six threads"
            assert table.status()["loads"] == 6


def test_the_lock_was_held_while_a_line_was_written(tmp_path, clock, caplog):
    """Lines are decided under the watch's lock and written AFTER it. A handler that asks for the lock while it receives a ``settings:`` record
    must find it free: with the lock held across ``log.log``, a handler that logs back or reads ``status()`` would deadlock the loader."""
    table, mirror, _c = boot_on_the_copy(tmp_path, clock)
    none_table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=tmp_path / "absent.json")
    seen = []

    class Probe(logging.Handler):
        def emit(self, record):
            if record.getMessage().startswith("settings:"):
                for watched in (table, none_table):
                    free = watched._watch.lock.acquire(blocking=False)
                    if free:
                        watched._watch.lock.release()
                    seen.append(free)

    probe = Probe(level=logging.DEBUG)
    logging.getLogger(LOGGER).addHandler(probe)
    try:
        with caplog.at_level(logging.DEBUG, logger=LOGGER):
            table.load(DEFAULTS)                                    # the boot line
            none_table.load(DEFAULTS)                               # the ERROR
            mirror.connects = True
            mirror.rows = {"long_term_stop_fraction": 0.15}
            clock.advance(60)
            table.load(DEFAULTS)                                    # the recovery line
    finally:
        logging.getLogger(LOGGER).removeHandler(probe)
    assert len(seen) >= 6 and all(seen), "a line was written while the watch's lock was held"


# ---------------------------------------------------------------- status()
def test_the_status_of_a_table_that_never_loaded(tmp_path):
    status = ConfigTable(mirror=FakeMirror(), cache_path=tmp_path / "c.json").status()
    assert status["loads"] == 0 and status["source"] is None and status["degraded"] is False
    assert status["reported"] is True and status["as_of"] is None and status["since"] is None


def test_the_status_of_a_boot_on_the_copy(tmp_path, clock):
    table, mirror, _c = boot_on_the_copy(tmp_path, clock, age_s=360)
    table.load(DEFAULTS)
    status = table.status()
    assert status["source"] == "local cache" and status["boot_source"] == "local cache"
    assert status["booted_on_copy"] is True and status["degraded"] is True and status["by_design"] is False
    assert dt.datetime.fromisoformat(status["since"]) == clock.wall
    written = dt.datetime.fromisoformat(status["copy_written_at"])
    assert abs((written - (clock.wall - dt.timedelta(seconds=360))).total_seconds()) < 0.01
    assert status["loads"] == 1 and status["differing_rows"] is None
    clock.advance(30)
    mirror.connects = True
    mirror.rows = {**COPY, "max_trades_per_day": 9}
    table.load(DEFAULTS)
    status = table.status()
    assert status["source"] == "postgres" and status["degraded"] is False and status["booted_on_copy"] is True
    assert status["differing_rows"] == 1 and status["recovered_at"] is not None and status["since"] is None


def test_the_status_stamps_are_aware(tmp_path, clock):
    table, _m, _c = boot_on_the_copy(tmp_path, clock)
    table.load(DEFAULTS)
    status = table.status()
    for key in ("as_of", "since", "copy_written_at"):
        assert dt.datetime.fromisoformat(status[key]).tzinfo is not None, key


# ============================================ 26 Nov 2026: a copy that is not an object does not stop the boot
# His answer of 20:33:21 ET ("Boot on built-in defaults (Recommended)") replaced the held "Found on the way, not changed" of the entry: ``_from_cache`` now
# refuses a value that is not a JSON object (and a copy that nests too deep) and the load takes its existing no-source path.
NOT_AN_OBJECT = [("[]", "list"), ("42", "number"), ("4.5", "number"), ('"x"', "string"), ("true", "boolean"), ("null", "null"),
                 ('[{"long_term_stop_fraction": 0.15}]', "list")]
NOT_A_TABLE = "last-known-good settings are not a table of settings rows"


@pytest.mark.parametrize("text,kind", NOT_AN_OBJECT)
def test_a_settings_copy_that_was_not_an_object_crashed_the_boot(text, kind, tmp_path, clock, caplog):
    """The database down at the same boot, and the copy hand-edited into a JSON value that is not an object: ``validate_overlay`` called ``.items()`` on it and
    ``load`` raised ``AttributeError`` out of the boot (a crash loop). Now: ``{}``, ONE WARNING that names the JSON kind (a ``null`` copy too), and the existing
    ERROR that says what the process runs on."""
    cache = tmp_path / "config_cache.json"
    cache.write_text(text)
    table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=cache)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        out = table.load(dict(DEFAULTS))
    assert out == {}
    warnings = [m for m in said(caplog, logging.WARNING) if m.startswith(NOT_A_TABLE)]
    assert len(warnings) == 1 and f"the file holds a JSON {kind}, not an object" in warnings[0] and "the copy is not used" in warnings[0], warnings
    errors = said(caplog, logging.ERROR)
    assert len(errors) == 1, errors
    for words in ("no readable local copy", "BUILT-IN defaults", "long_term_stop_fraction reads 0.2 here", "Restart while flat"):
        assert words in errors[0], (words, errors[0])
    status = table.status()
    assert status["source"] == "none" and status["booted_on_defaults"] is True, status


def test_a_settings_copy_that_nested_too_deep_crashed_the_boot(tmp_path, clock, caplog):
    """A copy that nests too deep raised ``RecursionError`` out of ``json.loads`` (not a ``ValueError``): the same crash, so the same answer. Both a
    deeply nested array and a deep value inside an object."""
    for text in ("[" * 200000, '{"long_term_stop_fraction": ' + "[" * 200000):
        cache = tmp_path / "config_cache.json"
        cache.write_text(text)
        table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=cache)
        caplog.clear()
        with caplog.at_level(logging.DEBUG, logger=LOGGER):
            out = table.load(dict(DEFAULTS))
        assert out == {}
        assert len([m for m in said(caplog, logging.WARNING) if m.startswith("last-known-good settings unreadable")]) == 1, said(caplog)
        assert len(said(caplog, logging.ERROR)) == 1 and "BUILT-IN defaults" in said(caplog, logging.ERROR)[0]


def test_the_no_source_error_named_a_stop_the_boot_does_not_run(tmp_path, clock, caplog):
    """The ERROR says the stop reads 0.2 here: after the overlay the configuration really holds 0.2 (and the profit floor's level 0.0), not the
    0.15 and 0.05 of the operator's rows."""
    from tbot.config import load_config
    from tbot.storage import config_sync

    cache = tmp_path / "config_cache.json"
    cache.write_text("[]")
    table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=cache)
    config = load_config(env={})
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        merged = config_sync.apply_overlay(dict(config), table.load(dict(config)), env={})
    assert merged["long_term_stop_fraction"] == 0.2 and merged["long_term_profit_floor_level"] == 0.0
    assert f"long_term_stop_fraction reads {merged['long_term_stop_fraction']} here" in said(caplog, logging.ERROR)[0]


@pytest.mark.parametrize("mirror", ["none", "disabled"])
def test_a_bad_settings_copy_on_a_host_with_no_database_raised_out_of_the_load(mirror, tmp_path, clock, caplog):
    """A host with no database reads the copy by design and the watch is silent by design, so the WARNING is the only line; the load still returns ``{}``."""
    cache = tmp_path / "config_cache.json"
    cache.write_text("[]")
    table = ConfigTable(mirror=None if mirror == "none" else FakeMirror(enabled=False, connects=False), cache_path=cache)
    with caplog.at_level(logging.DEBUG, logger=LOGGER):
        assert table.load(dict(DEFAULTS)) == {}
    assert len([m for m in said(caplog, logging.WARNING) if m.startswith(NOT_A_TABLE)]) == 1
    assert said(caplog, logging.ERROR) == [], "a host with no database must stay silent beyond the one WARNING"


def test_the_bad_copy_warning_was_dropped_by_the_page_read_filter(tmp_path, clock, caplog):
    """The tier re-read of the page runs inside ``_quiet_page_read``, which drops INFO and two routine WARNINGs: the new WARNING holds neither phrase."""
    from tbot.app import _quiet_page_read

    cache = tmp_path / "config_cache.json"
    cache.write_text("[]")
    table = ConfigTable(mirror=FakeMirror(connects=False), cache_path=cache)
    with caplog.at_level(logging.DEBUG, logger=LOGGER), _quiet_page_read():
        table.load(dict(DEFAULTS))
    assert len([m for m in said(caplog, logging.WARNING) if m.startswith(NOT_A_TABLE)]) == 1


def test_a_good_postgres_read_left_a_bad_copy_on_disk(tmp_path, clock):
    """The bad file heals: the first good Postgres read rewrites the copy as one object, and a later load with Postgres down reads its rows."""
    cache = tmp_path / "config_cache.json"
    cache.write_text("[]")
    mirror = FakeMirror(COPY)
    table = ConfigTable(mirror=mirror, cache_path=cache)
    assert table.load(dict(DEFAULTS)) == COPY
    assert json.loads(cache.read_text()) == COPY
    mirror.connects = False
    assert ConfigTable(mirror=mirror, cache_path=cache).load(dict(DEFAULTS)) == COPY


@respx.mock
def test_a_bad_settings_copy_stopped_the_boot(tmp_path, capsys):
    """Through the real ``build()``: the suite blanks ``SUPABASE_DB_URL``, so the copy is the only source. A copy of ``[]`` raised ``AttributeError`` out of
    ``build`` (a crash loop under launchd); now the application is built on the built-in values and the stop reads 0.2. ``build`` sets its own logging up, so
    the WARNING is read from what it wrote to stderr (``caplog`` loses its handler there)."""
    import httpx

    from tbot.app import build
    from tbot.data.sources import NEWS_SOURCES
    from tests.test_app import RSS

    for spec in NEWS_SOURCES:
        if spec.enabled:
            respx.get(spec.url).mock(return_value=httpx.Response(200, content=RSS))
    (tmp_path / "config_cache.json").write_text("[]")
    app = build({"TBOT_DATA_DIR": str(tmp_path), "TBOT_DRY_RUN": "true"})
    try:
        assert app.engine.config["long_term_stop_fraction"] == 0.2 and app.engine.config["long_term_profit_floor_level"] == 0.0
        assert NOT_A_TABLE in capsys.readouterr().err, "build wrote no line about a copy that is not a table of settings rows"
    finally:
        app.close()


def test_the_rehearsal_said_the_loader_crashes_on_a_json_list():
    """``scripts/rehearse_half_day.py`` still refuses a settings copy that is not an object (exit 3), but its docstring said the bot's loader "crashes on a JSON
    list": it does not any more. It says the loader reads such a copy as no copy and the process runs on the built-in values."""
    path = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "rehearse_half_day.py"
    tree = ast.parse(path.read_text())
    func = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "read_settings_copy")
    doc = " ".join((ast.get_docstring(func) or "").split())
    assert "crashes on a JSON list" not in doc, doc
    assert "built-in" in doc and "JSON list" in doc, doc
