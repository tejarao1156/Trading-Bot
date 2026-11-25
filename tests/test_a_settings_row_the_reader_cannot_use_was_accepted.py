"""Settings rows that passed every check and then broke, or did nothing.

Five findings from the 2026-09-22 blind audit of the settings table (W4-2),
each a row ``validate_overlay`` accepted with no complaint:

* ``expiry_no_open_after`` of ``"3pm"``, ``"15:00:00"`` or ``"15"``: R11 parses
  it with ``int(x) for x in v.split(":")`` before it looks for a same-day leg, so
  every candidate on every trading day raised out of ``evaluate``. ``"23:59"``
  switched R11 off without raising anything.
* ``account_type`` of ``"CASH"``: R1 compares with ``== "cash"``, so the account
  was treated as margin.
* ``commission_per_contract`` and ``databento_budget_usd``: accepted, logged as
  "the table wins", and read by nobody -- their readers call ``load_config()``
  themselves and never see the overlay.
* ``seed`` wrote this host's ``TBOT_*`` values into a shared table as defaults.
* ``max_concurrent_positions`` of ``2.5``: an integer setting took a fraction,
  so live R15 allowed three positions while the replay truncated to two.

And one test that had no test: the three floors that keep an unmeasured zero out
could be lowered to 0 with the whole suite still green.
"""
from __future__ import annotations

import datetime as dt
import json
from types import SimpleNamespace

import pytest

from tbot.config import DEFAULTS, load_config
from tbot.market_calendar import ET
from tbot.risk.rules import r11_expiry_discipline
from tbot.storage import config_table
from tbot.storage.config_table import (
    FORMATS,
    HOST_ONLY,
    NEVER_SHARED,
    NOT_YET_READ,
    ConfigTable,
    validate_overlay,
)


def _refused(key, value):
    accepted, complaints = validate_overlay({key: value}, DEFAULTS)
    return key not in accepted and any(c.startswith(f"{key}:") for c in complaints)


def _r11(cutoff: str, at: dt.datetime):
    """R11 itself, on one same-day leg, with ``cutoff`` as its config."""
    leg = SimpleNamespace(quote=SimpleNamespace(expiry=at.date()))
    intent = SimpleNamespace(legs=[leg])
    ctx = SimpleNamespace(now=at, config={"expiry_no_open_after": cutoff})
    return r11_expiry_discipline(intent, ctx)


# A full regular session: Wednesday 2026-09-23, 15:30 Eastern.
_LATE = dt.datetime(2026, 9, 23, 15, 30, tzinfo=ET)


# ------------------------------------------------------------ finding 1 (R11)
@pytest.mark.parametrize("bad", ["3pm", "15:00:00", "15", "", " 15:00",
                                 "15:60", "24:00", "15h00"])
def test_a_malformed_expiry_cutoff_row_was_accepted_and_crashed_r11(bad):
    """Each of these was accepted with ``complaints == []``. R11 parses before
    it checks for a 0DTE leg, so the row raised on every candidate, every
    trading day, out of an ``evaluate`` with no try around it."""
    assert _refused("expiry_no_open_after", bad), bad


@pytest.mark.parametrize("late", ["16:00", "16:30", "23:59"])
def test_a_cutoff_at_or_after_the_close_was_accepted_and_switched_r11_off(late):
    """No exception, and no rule: ``local >= cutoff`` cannot hold inside a
    session that ends at 16:00, so 0DTE opens were allowed to the bell."""
    assert _refused("expiry_no_open_after", late), late


@pytest.mark.parametrize("good", ["15:00", "9:30", "09:30", "12:00", "15:59",
                                  "00:00"])
def test_every_cutoff_the_row_check_accepts_is_one_r11_can_read(good):
    """The other direction: a well-formed cutoff inside the session is still a
    setting an operator may write, including an early one, which only ever
    refuses more. Each accepted value is then handed to R11 itself, which must
    not raise, so the check and the reader cannot drift apart."""
    accepted, complaints = validate_overlay(
        {"expiry_no_open_after": good}, DEFAULTS)
    assert accepted == {"expiry_no_open_after": good}, complaints
    _r11(good, _LATE)                                  # must not raise


# Every HH:MM of the day, the malformed shapes that were accepted, and the
# boundaries either side of the close.
_CUTOFF_SWEEP = ([f"{h:02d}:{m:02d}" for h in range(24) for m in (0, 30, 59)]
                 + ["9:30", "3pm", "15:00:00", "15", "16:00", "23:59"])


def test_an_accepted_cutoff_let_a_0dte_open_through_in_the_last_minute():
    """What the row check promises, stated against the reader rather than as a
    list of strings: any cutoff it accepts is one R11 can parse *and* one that
    still refuses a same-day open at 15:59 Eastern. ``"23:59"`` passed the old
    check and R11 then allowed 0DTE opens to the bell; ``"3pm"`` passed it and
    R11 raised."""
    last_minute = dt.datetime(2026, 9, 23, 15, 59, 30, tzinfo=ET)
    accepted = [c for c in _CUTOFF_SWEEP
                if validate_overlay({"expiry_no_open_after": c}, DEFAULTS)[0]]
    assert "15:00" in accepted and "09:30" in accepted     # not refusing all
    for cutoff in accepted:
        assert not _r11(cutoff, last_minute).passed, cutoff


def test_an_uppercase_account_type_was_accepted_and_read_as_margin():
    """R1 tests ``account_type == "cash"``, so ``"CASH"`` meant margin, and a
    cash account was allowed the spreads a cash account cannot hold."""
    assert _refused("account_type", "CASH")
    assert _refused("account_type", "Cash")
    assert _refused("account_type", "portfolio_margin")
    for good in ("cash", "margin"):
        assert validate_overlay({"account_type": good}, DEFAULTS)[0] == {
            "account_type": good}


def test_every_text_setting_a_row_can_reach_has_a_format():
    """``isinstance(value, str)`` was the whole check on a text setting, so any
    string at all was policy. A new text key must say what it accepts before a
    row can set it, and the built-in value must satisfy its own format."""
    reachable = {k for k, v in DEFAULTS.items() if isinstance(v, str)
                 and k not in NEVER_SHARED | NOT_YET_READ | HOST_ONLY}
    assert reachable <= set(FORMATS), sorted(reachable - set(FORMATS))
    for key in FORMATS:
        assert not _refused(key, DEFAULTS[key]), key


# ------------------------------------------------------ finding 10 (inert keys)
@pytest.mark.parametrize("key,value", [("commission_per_contract", 0.65),
                                       ("databento_budget_usd", 20.0)])
def test_a_commission_row_was_logged_as_winning_while_fees_charged_zero(key, value):
    """``apply_overlay`` merged 0.65 and logged that the table won; then
    ``fees.commission_per_contract()`` returned 0.0, because it calls
    ``load_config()`` itself and never sees the overlay. The Databento budget
    is read the same way by its CLI. A row that is obeyed by nobody is refused
    and says where the setting does live."""
    accepted, complaints = validate_overlay({key: value}, DEFAULTS)
    assert accepted == {}
    assert f"TBOT_{key.upper()}" in complaints[0]


def test_a_negative_or_nan_commission_row_is_refused_too():
    """The same rows were accepted at -1.0 and at NaN."""
    assert _refused("commission_per_contract", -1.0)
    assert _refused("commission_per_contract", float("nan"))


# The files that may name a host-only key where a configuration is read, and
# what each reads it from. Anything else naming one -- `app.build` handing the
# overlaid config to `fees.set_commission_per_contract`, a venue constructed
# with `commission_per_contract=config[...]` -- is a reader the table *can*
# reach, and the key no longer belongs in HOST_ONLY.
#
# `databento_budget_usd` has a second reader since G12 (17 Nov 2026): the rule loop's nightly
# shows the guard dollars beside the spend it counts. It reads the key the way the fee schedule
# does, `load_config(...)[key]` on the environment it was given, and never from the resolved
# settings (`values`), which is where a settings row would be overlaid had the table not refused
# it. The form is pinned in `_HOST_ONLY_READ_AS` below.
_NIGHTLY = "shadow_learning/rules/research/nightly.py"
_HOST_ONLY_READERS = {
    "commission_per_contract": {"broker/fees.py"},
    "databento_budget_usd": {"data/databento_cli.py", _NIGHTLY},
}
_HOST_ONLY_READ_AS = {
    ("commission_per_contract", "broker/fees.py"): ("is", "load_config()"),
    ("databento_budget_usd", _NIGHTLY): ("starts with", "load_config("),
}
"""For a reader that is not simply the key's own CLI: what its read of the key must be. The fee
schedule's is exactly ``load_config()``; the nightly hands ``load_config`` its own environment."""


def _config_reads(key: str) -> dict[str, list[str]]:
    """Every ``x[key]`` and ``x.get(key)`` in ``src/tbot``, by file, with the
    source of ``x``."""
    import ast
    from pathlib import Path

    import tbot

    root = Path(tbot.__file__).parent
    found: dict[str, list[str]] = {}
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            target = None
            if (isinstance(node, ast.Subscript)
                    and isinstance(node.slice, ast.Constant)
                    and node.slice.value == key):
                target = node.value
            elif (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "get" and node.args
                    and isinstance(node.args[0], ast.Constant)
                    and node.args[0].value == key):
                target = node.func.value
            if target is not None:
                rel = path.relative_to(root).as_posix()
                found.setdefault(rel, []).append(ast.unparse(target))
    return found


@pytest.mark.parametrize("key", sorted(_HOST_ONLY_READERS))
def test_a_host_only_row_was_accepted_while_every_reader_took_load_config(key):
    """A row for this key was merged and logged as winning while its reader
    called ``load_config()`` itself. Two halves, so neither can drift alone:
    the row is refused, and the refusal stays true only while every read of
    the key is in a file that takes this host's configuration. The fee
    schedule's read must be ``load_config()[...]`` itself; wiring it to the
    overlaid config anywhere fails here and means deleting the key from
    HOST_ONLY in the same change."""
    assert _refused(key, DEFAULTS[key])
    reads = _config_reads(key)
    assert set(reads) <= _HOST_ONLY_READERS[key], reads
    assert reads, f"nothing reads {key}; it belongs in NOT_YET_READ"
    for (pinned_key, reader), (how, form) in _HOST_ONLY_READ_AS.items():
        if pinned_key != key or reader not in reads:
            continue
        if how == "is":
            assert reads[reader] == [form], reads
        else:
            assert all(target.startswith(form) for target in reads[reader]), reads


def test_host_only_keys_are_neither_seeded_nor_left_in_the_table():
    """Not offered, and an older build's row is purged like any key nothing
    that reads the table consults."""
    spy = _SeedSpy()
    ConfigTable(mirror=spy).seed(DEFAULTS, now="2026-09-23T00:00:00Z")
    assert not (set(spy.written) & HOST_ONLY)

    purger = _PurgeSpy()
    ConfigTable(mirror=purger).purge_excluded(DEFAULTS)
    assert set(purger.deleted) >= HOST_ONLY


def test_the_exclusion_lists_do_not_overlap():
    """One reason per key, so the complaint an operator reads is the true one."""
    assert not (HOST_ONLY & NEVER_SHARED)
    assert not (HOST_ONLY & NOT_YET_READ)
    assert set(DEFAULTS) >= HOST_ONLY


# ----------------------------------------------------- finding 12 (seed values)
def _seeded(env: dict[str, str]) -> tuple[dict, dict]:
    """Seed an empty table from the configuration ``build`` loads under
    ``env``, and read the rows back the way ``ConfigTable.load`` accepts them."""
    config = load_config(env)
    spy = _SeedSpy()
    ConfigTable(mirror=spy).seed(config, now="2026-09-23T00:00:00Z")
    rows = {k: json.loads(v) for k, v in spy.values.items()}
    accepted, complaints = validate_overlay(rows, config)
    assert complaints == [], complaints
    return config, accepted


def test_a_host_env_override_was_seeded_into_the_shared_table_as_the_default():
    """``seed(load_config({"TBOT_MAX_COST_PER_CONTRACT": "500"}))`` wrote 500.0
    where the default is 250.0. ``ON CONFLICT DO NOTHING`` then kept it for
    good: remove the variable, or start a second host on the same table, and a
    value one machine was told about outranks the built-in default everywhere.
    Nothing is written for a key this host has overridden; the first boot
    without the override seeds the built-in value.
    """
    # D12 (25 Nov 2026): the second variable was `TBOT_LLM_TIMEOUT_S`; that key is retired and has no environment name now.
    env = {"TBOT_MAX_COST_PER_CONTRACT": "500", "TBOT_MAX_UNDERLYING_STALENESS_S": "300"}
    config, rows = _seeded(env)
    assert config["max_cost_per_contract"] == 500.0         # the host did speak
    assert "max_cost_per_contract" not in rows, rows.get("max_cost_per_contract")
    assert config["max_underlying_staleness_s"] == 300
    assert "max_underlying_staleness_s" not in rows, rows.get("max_underlying_staleness_s")


def test_a_prod_ceiling_is_not_seeded_as_everyones_default():
    """The profile clamp is a property of this host too: a prod host holding
    one position must not seed ``max_concurrent_positions = 1`` for a paper
    host that shares the table, nor ``profile = "prod"``."""
    config, rows = _seeded({"TBOT_PROFILE": "prod"})
    assert config["max_concurrent_positions"] < DEFAULTS["max_concurrent_positions"]
    for key, value in rows.items():
        assert value == DEFAULTS[key], (key, value)


@pytest.mark.parametrize("env", [
    {"TBOT_PROFILE": "prod"},
    {"HOOD_USERNAME": "x"},
    {"TBOT_MAX_COST_PER_CONTRACT": "500"},
], ids=["prod-profile", "real-money-credentials", "tbot-variable"])
def test_seeding_the_built_in_value_made_every_boot_say_the_table_overruled_this_host(
        env, caplog, monkeypatch):
    """The first fix for the test above wrote the *built-in* value instead,
    which the table's own drift check then compared against this host's
    configuration: a prod host with an empty table logged six WARNINGs that a
    row of 0.8 was overruling its 0.3 drawdown halt, a host with Robinhood
    credentials was told the table had put it on the paper profile, and the
    pre-deploy check ``python -m tbot.storage.config_sync`` exited 1 on every
    run -- with a remedy that cleared the rows only for the next boot to seed
    them again. None of it was true: the clamp and the pin still won. A row
    this host seeds must agree with this host, so the boot is quiet and the
    check passes."""
    from tbot.storage import config_sync

    config, rows = _seeded(env)
    with caplog.at_level("WARNING", logger="tbot.storage.config_sync"):
        merged = config_sync.apply_overlay(config, rows, env=env)
    assert "the table wins" not in caplog.text, caplog.text
    assert merged == config                         # nothing the host set moved

    monkeypatch.setattr(config_sync, "load_config", lambda: load_config(env))
    assert config_sync.main([], table=SimpleNamespace(), overlay=rows) == 0


def test_seeding_the_built_in_defaults_writes_exactly_them():
    """The other direction: with no host override every shareable key is
    offered, each at its built-in value, so skipping overridden keys cannot
    quietly become skipping everything."""
    _, rows = _seeded({})
    assert set(rows) == set(DEFAULTS) - NEVER_SHARED - NOT_YET_READ - HOST_ONLY
    for key, value in rows.items():
        assert value == DEFAULTS[key], key


# ------------------------------------------------ finding 16 (untested floors)
@pytest.mark.parametrize("key,zero", [("min_open_interest", 0),
                                      ("signal_grading_horizon_min", 0.0),
                                      ("option_book_min_abs_delta", 0.0)])
def test_lowering_a_floor_that_keeps_an_unmeasured_zero_out_went_unnoticed(key, zero):
    """Each floor excludes exactly a zero that means "nobody measured this":
    open interest Nasdaq printed as ``--``, a delta the IV solve never produced,
    a grading window that cannot hold. All three were lowered to 0 together and
    the full suite stayed green."""
    assert _refused(key, zero)
    assert not _refused(key, config_table.BOUNDS[key][0])


# ------------------------------------------------ finding 17 (whole numbers)
def test_a_fractional_position_count_was_accepted_for_a_whole_number_setting():
    """``max_concurrent_positions = 2.5`` was accepted: live R15 tests
    ``open >= 2.5`` and allows three, the replay truncates to two, and the
    replay stops measuring the rule it replays."""
    assert _refused("max_concurrent_positions", 2.5)
    assert _refused("min_open_interest", 200.5)
    assert _refused("max_concurrent_positions", float("nan"))


def test_a_whole_number_written_with_a_decimal_point_is_still_accepted():
    """The other direction: ``3.0`` is a whole number an editor may well write,
    and refusing it would be refusing the operator's own value. It is stored
    as the integer the reader expects."""
    accepted, complaints = validate_overlay(
        {"max_concurrent_positions": 3.0, "min_open_interest": 200}, DEFAULTS)
    assert accepted == {"max_concurrent_positions": 3, "min_open_interest": 200}
    assert type(accepted["max_concurrent_positions"]) is int
    assert complaints == []
    # JSON has one number type, so a float setting written as `1000` arrives
    # as an int and is taken as it is.
    assert validate_overlay({"capital": 1000}, DEFAULTS)[0] == {"capital": 1000}


# ------------------------------------------------------------------- doubles
class _SeedSpy:
    """A mirror that records what ``seed`` asked it to write."""

    enabled = True

    def __init__(self):
        self.written: list[str] = []
        self.values: dict[str, str] = {}

    def apply_schema(self, sql):
        return True

    def connect(self):
        return False

    def write(self, table, row, conflict_key=None):
        self.written.append(row["key"])
        self.values[row["key"]] = row["value_json"]
        return True


class _PurgeSpy:
    """A mirror whose cursor records the keys ``purge_excluded`` deletes."""

    enabled = True

    def __init__(self):
        self.deleted: list[str] = []
        spy = self

        class _Cur:
            rowcount = 0

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def execute(self, sql, params=None):
                if sql.startswith("DELETE"):
                    spy.deleted = list(params[0])

            def fetchall(self):
                return []

        self._conn = SimpleNamespace(cursor=_Cur)

    def connect(self):
        return True
