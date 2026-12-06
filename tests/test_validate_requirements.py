"""The validator is checked the way it checks everything else.

A tool that reports on dead code and is itself untested is one edit away from
reporting on nothing. Every test below is named after a real mistake this file
was written to make impossible:

* ``hasattr`` said a class was wired because it existed (``data/rates.py``);
* a substring search called a *comment* a call site (``read_gamma_regime``);
* the validator kept its own copy of the operator's budget and drifted from it
  by $1,100 and $650 without anything failing.

The call-graph tests run against a synthetic package written into ``tmp_path``
rather than against ``src/tbot``, so they assert what the analysis *does* and
not what today's repository happens to contain. Two tests at the end do run
against the real repository, because a call graph that only works on toys is
the same false comfort in a different shape.
"""

from __future__ import annotations

import importlib.util
import json
import os
import pathlib
import sys
import textwrap

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SCRIPT = ROOT / "scripts" / "validate_requirements.py"


def _load():
    """Import the script by path.

    ``sys.modules`` has to be populated before ``exec_module``: the script
    defines dataclasses, and ``dataclasses`` resolves a class's annotations
    through ``sys.modules[cls.__module__]``, which raises ``AttributeError`` on
    a module that is being executed but is not registered.
    """
    spec = importlib.util.spec_from_file_location("validate_requirements", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


validator = _load()


# ---------------------------------------------------------------- fixtures
@pytest.fixture(autouse=True)
def _no_home_directory(tmp_path_factory, monkeypatch):
    """Nothing in this file may read ``~/.trading-bot``.

    Three tests called ``effective_config()`` with no argument, so a plain
    ``pytest`` run read the operator's live cache off the machine it happened
    to be on. Operator values could not raise -- a failing predicate returns
    False, it does not throw -- but the suite's answer depended on a file
    outside the repository, in the same file that lists "End-to-end test is
    hermetic" as a requirement. Tests that want a cache write their own and
    pass the path.
    """
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path_factory.mktemp("no-home")))


def write_package(tmp_path: pathlib.Path, files: dict[str, str]) -> pathlib.Path:
    """Write a small ``demo`` package under ``tmp_path/src`` and return the root."""
    src = tmp_path / "src"
    for name, body in files.items():
        path = src / "demo" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(textwrap.dedent(body))
    (src / "demo" / "__init__.py").touch()
    return src


def graph_for(tmp_path: pathlib.Path, files: dict[str, str]):
    src = write_package(tmp_path, files)
    return validator.CallGraph.build(src, "demo")


def reach_for(tmp_path: pathlib.Path, files: dict[str, str], entry: str = "demo.app:main"):
    return graph_for(tmp_path, files).reachable((entry,))


# ------------------------------------------------- existence is not wiring
def test_hasattr_said_wired_when_nothing_constructed_it(tmp_path):
    """The ``data/rates.py`` mistake, in miniature.

    ``TreasuryRates`` was defined, exported, documented and tested, and no line
    in ``src/`` ever constructed it. ``hasattr(module, "TreasuryRates")``
    answered True and the requirement was reported met for days while every
    pricing call still used the ``r = 0.04`` placeholder the class replaced.
    """
    reach = reach_for(tmp_path, {
        "app.py": """
            def main():
                return 1
            """,
        "rates.py": '''
            __all__ = ["TreasuryRates"]


            class TreasuryRates:
                """The curve. Nothing constructs this."""

                def rate_for(self, years):
                    return 0.04
            ''',
    })
    ok, detail = reach.is_wired("demo.rates:TreasuryRates")
    assert ok is False
    assert "never called or constructed" in detail


def test_a_name_in_a_docstring_or_a_comment_is_not_a_call(tmp_path):
    """``"read_gamma_regime" in src(APP)`` passed on a comment.

    The only occurrence of the name in ``app.py`` was a comment explaining why
    the function is computed elsewhere. The requirement "GEX reaches the
    DECISION" was green on the strength of prose.
    """
    reach = reach_for(tmp_path, {
        "app.py": '''
            """This module explains read_gamma_regime without calling it."""


            def main():
                # `read_gamma_regime` is deliberately not called here.
                names = ["read_gamma_regime"]
                return names
            ''',
        "gex.py": """
            def read_gamma_regime():
                return "long"
            """,
    })
    ok, _ = reach.is_wired("demo.gex:read_gamma_regime")
    assert ok is False


def test_a_type_annotation_is_not_construction(tmp_path):
    """``client: TreasuryRates | None = None`` names a class and creates none."""
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.rates import TreasuryRates


            def main(client: TreasuryRates | None = None) -> TreasuryRates | None:
                holder: TreasuryRates | None = client
                return holder
            """,
        "rates.py": """
            class TreasuryRates:
                pass
            """,
    })
    ok, _ = reach.is_wired("demo.rates:TreasuryRates")
    assert ok is False


def test_an_import_is_not_a_call(tmp_path):
    """Importing a module runs its body; it does not use what the body defines."""
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo import rates


            def main():
                return rates.DEFAULT_RATE
            """,
        "rates.py": """
            DEFAULT_RATE = 0.04


            class TreasuryRates:
                pass
            """,
    })
    assert reach.is_wired("demo.rates:DEFAULT_RATE")[0] is True
    assert reach.is_wired("demo.rates:TreasuryRates")[0] is False
    assert "demo.rates" in reach.reached, "the module body still runs on import"


# ------------------------------------------------------- positive controls
def test_a_constructed_class_is_wired_and_the_site_is_reported(tmp_path):
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.rates import TreasuryRates


            def main():
                return TreasuryRates()
            """,
        "rates.py": """
            class TreasuryRates:
                pass
            """,
    })
    ok, detail = reach.is_wired("demo.rates:TreasuryRates")
    assert ok is True
    assert "app.py:6" in detail and "call" in detail


def test_a_closure_passed_as_a_callback_counts_as_wired(tmp_path):
    """``build()`` wires readers by passing them, never by calling them.

    ``mark_reader=get_marks`` is the whole mechanism. A rule that demanded a
    call would report the entire data layer as dead.
    """
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.engine import Engine
            from demo.freshmark import shift_marks


            def build():
                def get_marks():
                    return shift_marks({})

                return Engine(mark_reader=get_marks)


            def main():
                return build()
            """,
        "engine.py": """
            class Engine:
                def __init__(self, mark_reader=None):
                    self._mark_reader = mark_reader
            """,
        "freshmark.py": """
            def shift_marks(marks):
                return marks
            """,
    })
    assert reach.is_wired("demo.freshmark:shift_marks")[0] is True
    assert reach.is_wired("demo.app:build.get_marks")[0] is True


def test_a_function_registered_by_its_decorator_is_reachable(tmp_path):
    """A route is never called by name; the decorator puts it on the router."""
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.api import create_app


            def main():
                return create_app()
            """,
        "api.py": """
            class Router:
                def get(self, path):
                    def wrap(fn):
                        return fn
                    return wrap


            def create_app():
                app = Router()

                @app.get("/api/watchlist")
                def watchlist():
                    return build_watchlist()

                return app


            def build_watchlist():
                return []
            """,
    })
    assert reach.is_wired("demo.api:create_app.watchlist")[0] is True
    assert reach.is_wired("demo.api:build_watchlist")[0] is True


def test_an_unreferenced_nested_function_is_dead(tmp_path):
    reach = reach_for(tmp_path, {
        "app.py": """
            def main():
                def helper():
                    return 1

                return 2
            """,
    })
    assert reach.is_wired("demo.app:main.helper")[0] is False


# ------------------------------------------------------- receivers by name
def test_a_call_on_one_class_does_not_vouch_for_another_of_the_same_name(tmp_path):
    """``drive_log.record(...)`` must not report ``PrecedentBook.record`` written.

    Both classes have a ``record``. Matching on the attribute name alone made a
    call to the opening-drive log stand as evidence that the precedent book was
    being written, which is the "built, tested, never called" failure wearing a
    call site that belongs to something else.
    """
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.books import DriveLog, PrecedentBook


            def main():
                drive_log = DriveLog()
                book = PrecedentBook()
                drive_log.record(1)
                return book
            """,
        "books.py": """
            class DriveLog:
                def record(self, value):
                    return value


            class PrecedentBook:
                def record(self, value):
                    return value
            """,
    })
    assert reach.is_wired("demo.books:PrecedentBook")[0] is True, "it is constructed"
    assert reach.is_wired("demo.books:DriveLog.record")[0] is True
    assert reach.is_wired("demo.books:PrecedentBook.record")[0] is False


def test_a_method_on_an_attribute_assigned_in_init_resolves_to_its_class(tmp_path):
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.books import Holder


            def main():
                return Holder().save()
            """,
        "books.py": """
            class PrecedentBook:
                def record(self, value):
                    return value


            class Holder:
                def __init__(self):
                    self._book = PrecedentBook()

                def save(self):
                    return self._book.record(1)
            """,
    })
    assert reach.is_wired("demo.books:PrecedentBook.record")[0] is True


def test_a_dataclass_field_names_the_class_its_methods_belong_to(tmp_path):
    """``precedent: PrecedentBook = field(default_factory=PrecedentBook)``.

    This is how ``LearningLoop`` holds its book, and without reading the
    ``default_factory`` the call at ``loop.py:344`` cannot be placed, so the
    report cites ``drive_log.record`` in ``app.py`` -- a different class -- as
    the proof that precedent is written.
    """
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.loop import Loop


            def main():
                return Loop().settle()
            """,
        "loop.py": """
            from dataclasses import dataclass, field

            from demo.books import PrecedentBook


            @dataclass
            class Loop:
                precedent: PrecedentBook = field(default_factory=PrecedentBook)

                def settle(self):
                    return self.precedent.record(1)
            """,
        "books.py": """
            class PrecedentBook:
                def record(self, value):
                    return value
            """,
    })
    ok, detail = reach.is_wired("demo.books:PrecedentBook.record", proven=True)
    assert ok is True
    assert "loop.py:12" in detail


def test_proven_refuses_evidence_that_is_only_a_matching_method_name(tmp_path):
    """The precedent-book check must not accept a call to a different class."""
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.books import PrecedentBook


            def main(drive_log):
                book = PrecedentBook()
                drive_log.record(1)
                return book
            """,
        "books.py": """
            class PrecedentBook:
                def record(self, value):
                    return value
            """,
    })
    assert reach.is_wired("demo.books:PrecedentBook.record", proven=False)[0] is True
    ok, detail = reach.is_wired("demo.books:PrecedentBook.record")
    assert ok is False, "the strong answer is the default now"
    assert "matching the attribute name" in detail


def test_an_unproven_receiver_says_so_rather_than_claiming_certainty(tmp_path):
    """Unknown is not zero, and it is not silent certainty either.

    When the receiver's type cannot be read off an assignment the method is
    still treated as reached -- refusing would report most of the codebase dead
    -- but the site it is reported with says the receiver was not proven, so an
    operator reading the line knows which kind of evidence they have.
    """
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.books import make


            def main():
                thing = make()
                return thing.record(1)
            """,
        "books.py": """
            class PrecedentBook:
                def record(self, value):
                    return value


            def make():
                return PrecedentBook()
            """,
    })
    ok, detail = reach.is_wired("demo.books:PrecedentBook.record", proven=False)
    assert ok is True
    assert "receiver type not proven" in detail
    assert reach.is_wired("demo.books:PrecedentBook.record")[0] is False


# -------------------------------------------------------------- from where
def test_reachable_from_the_proposer_is_stricter_than_reachable_from_main(tmp_path):
    """"Reaches the DECISION" has to be asked from the decision, not from main."""
    graph = graph_for(tmp_path, {
        "app.py": """
            from demo.gex import read_gamma_regime


            def dashboard():
                return read_gamma_regime()


            def propose():
                return 1


            def main():
                dashboard()
                return propose()
            """,
        "gex.py": """
            def read_gamma_regime():
                return "long"
            """,
    })
    from_main = graph.reachable(("demo.app:main",))
    from_propose = graph.reachable(("demo.app:propose",))
    assert from_main.is_wired("demo.gex:read_gamma_regime")[0] is True
    assert from_propose.is_wired("demo.gex:read_gamma_regime")[0] is False


def test_site_in_rejects_a_symbol_reached_only_from_somewhere_else(tmp_path):
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.api import panel


            def main():
                return panel()
            """,
        "api.py": """
            from demo.flow import compute_flow


            def panel():
                return compute_flow()
            """,
        "flow.py": """
            def compute_flow():
                return {}
            """,
    })
    assert reach.is_wired("demo.flow:compute_flow")[0] is True
    ok, detail = reach.is_wired("demo.flow:compute_flow", site_in={"demo.app"})
    assert ok is False
    assert "demo.api" in detail


def test_dead_symbols_lists_the_unreached_and_nothing_else(tmp_path):
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.live import used


            def main():
                return used()
            """,
        "live.py": """
            def used():
                return 1


            def unused():
                return 2
            """,
    })
    dead = {sym.node_id for sym in reach.dead_symbols()}
    assert "demo.live:unused" in dead
    assert "demo.live:used" not in dead


def test_an_entry_point_that_does_not_exist_is_an_error_not_an_empty_answer(tmp_path):
    """A typo in an entry point would otherwise report the whole system dead."""
    graph = graph_for(tmp_path, {"app.py": "def main():\n    return 1\n"})
    with pytest.raises(KeyError):
        graph.reachable(("demo.app:mian",))


# ------------------------------------------------------------ the config
def test_the_validator_keeps_no_second_copy_of_the_budget():
    """The $500/$150 mistake.

    Two checks asserted ``daily_trading_budget == 500.0`` and
    ``max_cost_per_contract == 150.0`` long after the operator raised them to
    $1,600 and $800. Both passed the day they were written and were fiction by
    the time anyone read them, because the validator held its own copy of the
    numbers. It now reads the table the bot reads, so the only way to be wrong
    is for the bot to be wrong too.
    """
    from tbot.config import DEFAULTS

    config = validator.effective_config(pathlib.Path("/nonexistent/config_cache.json"))
    assert config["daily_trading_budget"].value == DEFAULTS["daily_trading_budget"]
    assert config["max_cost_per_contract"].value == DEFAULTS["max_cost_per_contract"]

    # Proved by moving the numbers rather than by reading the file: the check
    # follows whatever config it is handed, so it cannot hold a stale copy.
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    reach = graph.reachable()

    def verdict(budget: float, cap: float) -> tuple[bool, str]:
        fake = dict(config)
        fake["daily_trading_budget"] = validator.Setting(
            "daily_trading_budget", budget, "test")
        fake["max_cost_per_contract"] = validator.Setting(
            "max_cost_per_contract", cap, "test")
        checks = {c.name: c for c in validator.build_checks(reach, fake)}
        return checks["Daily budget covers one contract at the cap"].run()

    ok, detail = verdict(budget=9999.0, cap=10000.0)
    assert ok is False, "a budget below the per-contract cap can never place a trade"
    assert "9999" in detail
    assert verdict(budget=20000.0, cap=10000.0)[0] is True


def test_the_live_cache_wins_over_the_default_and_says_where_the_value_came_from(tmp_path):
    """Provenance travels with the value; the live number is what was enforced."""
    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps({"max_cost_per_contract": 1234.0}))
    config = validator.effective_config(cache)
    setting = config["max_cost_per_contract"]
    assert setting.value == 1234.0
    assert "live config_cache.json" in setting.source
    assert setting.default != 1234.0
    assert "default" in str(setting)


def test_the_operators_config_cache_is_never_written(tmp_path):
    """Read-only means read-only: the live file is the running bot's state."""
    cache = tmp_path / "config_cache.json"
    payload = json.dumps({"capital": 5000.0})
    cache.write_text(payload)
    before = cache.stat().st_mtime_ns
    validator.effective_config(cache)
    assert cache.read_text() == payload
    assert cache.stat().st_mtime_ns == before


def test_a_missing_or_corrupt_cache_falls_back_to_the_defaults(tmp_path):
    corrupt = tmp_path / "config_cache.json"
    corrupt.write_text("{not json")
    from tbot.config import DEFAULTS

    for path in (corrupt, tmp_path / "absent.json"):
        config = validator.effective_config(path)
        assert config["capital"].value == DEFAULTS["capital"]
        assert config["capital"].source == "config.py DEFAULTS"


def test_an_env_pin_beats_the_cache_but_effective_config_called_the_cache_live(
        monkeypatch, tmp_path):
    """The validator merged only DEFAULTS with the live cache.

    A ``TBOT_*`` variable outranks a settings-table row on the running bot
    (``config_sync.apply_overlay`` drops the row for a key the environment
    pins). ``effective_config`` never read the environment at all, so it
    reported the cache's number as live -- the exact thing the docstring
    claims never happens: "the live value is what the bot enforced". Here the
    cache says 999.0 and the bot actually runs at 42.0.
    """
    monkeypatch.setenv("TBOT_MAX_COST_PER_CONTRACT", "42.0")
    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps({"max_cost_per_contract": 999.0}))

    config = validator.effective_config(cache)
    setting = config["max_cost_per_contract"]
    assert setting.value == 42.0, (
        "the bot runs at the environment's 42.0, not the cache's 999.0, but "
        f"effective_config reported {setting.value!r}")
    assert "TBOT_MAX_COST_PER_CONTRACT" in setting.source, setting.source


def test_a_prod_ceiling_clamp_is_invisible_in_effective_config(monkeypatch, tmp_path):
    """The validator never applied ``PROD_CEILINGS``.

    On a prod host a settings-table row asking for a wider drawdown halt than
    the ceiling is clamped by ``enforce_profile`` before the bot ever sees it
    (``config.py``: "prod may only TIGHTEN"). The cache here asks for 0.90;
    the running bot is held to the 0.30 ceiling. ``effective_config`` read the
    cache's 0.90 and called it what the bot enforced.
    """
    monkeypatch.setenv("TBOT_PROFILE", "prod")
    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps({"drawdown_halt_fraction": 0.90}))

    config = validator.effective_config(cache)
    setting = config["drawdown_halt_fraction"]
    assert setting.value == 0.30, (
        "prod clamps drawdown_halt_fraction to the 0.30 ceiling, but "
        f"effective_config reported {setting.value!r} as what the bot enforced")


def test_a_relations_refusal_on_paper_is_not_credited_to_a_prod_ceiling_clamp(
        monkeypatch, tmp_path):
    """W6-22 review, MAJOR #1: any divergence used to be labelled a ceiling clamp.

    ``config_sync._keep_orderings`` refuses a settings row that breaks a
    ``RELATIONS`` ordering and reverts it, on every profile -- ``PROD_CEILINGS``
    is not involved and ``enforce_profile`` returns its input unchanged unless
    the profile is prod (``config.py``: "prod may only TIGHTEN"). Here the
    profile is paper (no ``TBOT_PROFILE`` set) and neither key is even in
    ``PROD_CEILINGS``, so crediting the divergence to a prod ceiling clamp is
    simply false -- the same wrong-mechanism defect the original fix was meant
    to close, just relabelled. Reproduces the reviewer's exact repro: a
    ``single_leg_delta_min``/``max`` row of 0.5/0.1 is refused as a set by
    ``config_table.RELATIONS`` (``lo <= hi`` fails) and reverted to the shipped
    defaults, 0.08/0.65.
    """
    monkeypatch.delenv("TBOT_PROFILE", raising=False)
    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps({
        "single_leg_delta_min": 0.5, "single_leg_delta_max": 0.1,
    }))

    config = validator.effective_config(cache)
    lo, hi = config["single_leg_delta_min"], config["single_leg_delta_max"]

    assert (lo.value, hi.value) == (0.08, 0.65), (
        "a refused RELATIONS pair reverts to the shipped defaults, but "
        f"effective_config reported {lo.value!r}/{hi.value!r}")
    assert "prod ceiling" not in lo.source, (
        f"single_leg_delta_min is not in PROD_CEILINGS and the profile is "
        f"paper -- a ceiling clamp is impossible, but the source said "
        f"{lo.source!r}")
    assert "prod ceiling" not in hi.source, hi.source
    assert "RELATIONS" in lo.source, lo.source
    assert "RELATIONS" in hi.source, hi.source


def test_a_tbot_pin_set_only_in_dot_env_was_invisible_to_effective_config(
        tmp_path, monkeypatch):
    """W6-22 review, MAJOR #2: effective_config never called ``load_dotenv``.

    ``app.build`` calls ``tbot.storage.postgres.load_dotenv()`` before it
    reads a single ``TBOT_*`` variable, precisely because a key set only in
    ``.env`` -- the documented way ``.env.example`` sets every one of them --
    must still count as pinned. ``effective_config`` read only the shell's
    already-exported ``os.environ`` and never merged ``.env``, so it reported
    the stale cache value as "live" for the exact case the fix's own docstring
    says never happens. Reproduces the reviewer's repro:
    ``TBOT_MAX_COST_PER_CONTRACT=42.0`` written to ``.env`` (nothing exported
    to the shell), a cache of 999.0; the real bot runs at 42.0.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TBOT_MAX_COST_PER_CONTRACT", raising=False)
    (tmp_path / ".env").write_text("TBOT_MAX_COST_PER_CONTRACT=42.0\n")
    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps({"max_cost_per_contract": 999.0}))

    before = dict(os.environ)
    config = validator.effective_config(cache)
    setting = config["max_cost_per_contract"]

    assert setting.value == 42.0, (
        "the bot runs at the .env pin (42.0), not the cache's 999.0, but "
        f"effective_config reported {setting.value!r}")
    assert "TBOT_MAX_COST_PER_CONTRACT" in setting.source, setting.source
    assert os.environ == before, (
        "effective_config must not leave .env merged into the live process "
        "environment -- it is a read-only diagnostic")


def test_env_with_dotenv_reads_dot_env_without_leaking_it_into_os_environ(
        tmp_path, monkeypatch):
    """The helper behind the fix above, tested directly.

    ``load_dotenv`` only ever fills in a key that is missing and mutates
    ``os.environ`` to do it -- there is no way to ask what it would add
    without letting it act once. ``_env_with_dotenv`` has to let it act and
    then put the process back exactly as it found it, or every caller in this
    file becomes a second, quieter version of the ``.env``-invisible bug.
    """
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("TBOT_PROBE_ONLY_IN_DOTENV", raising=False)
    monkeypatch.setenv("TBOT_PROBE_ALREADY_EXPORTED", "shell")
    (tmp_path / ".env").write_text(
        "TBOT_PROBE_ONLY_IN_DOTENV=fromfile\n"
        "TBOT_PROBE_ALREADY_EXPORTED=fromfile\n")

    before = dict(os.environ)
    env = validator._env_with_dotenv()

    assert env["TBOT_PROBE_ONLY_IN_DOTENV"] == "fromfile"
    assert env["TBOT_PROBE_ALREADY_EXPORTED"] == "shell", (
        "an already-exported variable must win over .env, the same rule "
        "load_dotenv itself applies")
    assert os.environ == before, "reading .env must not merge it into os.environ"
    assert "TBOT_PROBE_ONLY_IN_DOTENV" not in os.environ


def test_a_config_key_nobody_reads_is_not_a_working_control(tmp_path):
    """A setting no reachable module reads is a dial connected to nothing."""
    graph = graph_for(tmp_path, {
        "app.py": """
            def main(config):
                return config["capital"]
            """,
    })
    reach = graph.reachable(("demo.app:main",))
    assert validator.config_key_sites(graph, reach, "capital")
    assert validator.config_key_sites(graph, reach, "max_cost_per_contract") == []


# ---------------------------------------------------------- the dashboard
def test_the_read_only_dashboard_check_sees_a_mutating_route(tmp_path):
    """``"POST" not in src(API).upper()`` was a substring test on a whole file.

    It would have failed on the word POST inside a docstring and passed on a
    route registered through ``add_api_route``. The rule it guards -- the
    dashboard cannot act on the bot -- is worth an actual parse.
    """
    graph = graph_for(tmp_path, {
        "api.py": """
            def create_app():
                app = Router()

                @app.get("/api/watchlist")
                def watchlist():
                    return []

                @app.post("/api/order")
                def order():
                    return {}

                return app
            """,
    })
    ok, detail = validator.read_only(graph, "demo.api")
    assert ok is False
    assert "POST /api/order" in detail


def test_a_dashboard_of_only_get_routes_passes(tmp_path):
    graph = graph_for(tmp_path, {
        "api.py": '''
            def create_app():
                """This docstring says POST, PUT and DELETE, and registers none."""
                app = Router()

                @app.get("/api/watchlist")
                def watchlist():
                    return []

                return app
            ''',
    })
    ok, detail = validator.read_only(graph, "demo.api")
    assert ok is True
    assert "1 read-only routes" in detail
    assert validator.route_check(graph, "/api/watchlist", "demo.api")[0] is True
    assert validator.route_check(graph, "/api/missing", "demo.api")[0] is False


def test_a_route_added_without_a_decorator_is_not_waved_through(tmp_path):
    graph = graph_for(tmp_path, {
        "api.py": """
            def create_app():
                app = Router()
                app.add_api_route("/api/order", order, methods=["POST"])
                return app
            """,
    })
    ok, detail = validator.read_only(graph, "demo.api")
    assert ok is False
    assert "add_api_route" in detail


# ------------------------------------------------- two things must agree
def test_two_definitions_of_one_shared_helper_are_reported(tmp_path):
    """"Share ONE resolver" is a claim about the number of implementations."""
    graph = graph_for(tmp_path, {
        "app.py": """
            from demo.polarity import direction_for_cluster


            def main():
                return direction_for_cluster(None)
            """,
        "polarity.py": """
            def direction_for_cluster(cluster):
                return "up"
            """,
        "legacy.py": """
            def direction_for_cluster(cluster):
                return "down"
            """,
    })
    twins = sorted(node for node, sym in graph.symbols.items()
                   if sym.qualname == "direction_for_cluster" and sym.kind == "function")
    assert twins == ["demo.legacy:direction_for_cluster", "demo.polarity:direction_for_cluster"]


def test_config_keys_read_by_a_function_are_collected_from_the_parse_tree(tmp_path):
    """Two implementations of one gate stay comparable through the keys they read."""
    graph = graph_for(tmp_path, {
        "rules.py": '''
            def passes_liquidity(quote, config):
                """Mentions min_open_interest in prose and does not read it."""
                if quote.mid < config["min_premium"]:
                    return False
                return quote.spread <= config.get("max_spread_fraction")
            ''',
    })
    keys = validator.config_keys_in(graph, "demo.rules", "passes_liquidity")
    assert keys == {"min_premium", "max_spread_fraction"}


def test_a_return_is_read_from_the_tree_not_from_the_files_text(tmp_path):
    """Which basis ``get_marks`` returns decides whether the shift is live.

    A comment in ``app.py`` discusses ``m.value`` at length while the function
    returns ``m.recorded``. Reading the return expression tells them apart;
    searching the file for ``m.value`` does not.
    """
    graph = graph_for(tmp_path, {
        "app.py": """
            def get_marks():
                # One day this will return m.value instead.
                return {occ: m.recorded for occ, m in detail.items()}
            """,
    })
    returns = validator.returned_expressions(graph, "demo.app", "get_marks")
    assert returns == ["{occ: m.recorded for occ, m in detail.items()}"]
    assert any(".recorded" in expr for expr in returns)
    assert not any(".value" in expr for expr in returns)


# ----------------------------------------------------- against this repo
def test_every_check_runs_against_the_real_repository_without_raising():
    """A check that raises is indistinguishable from a requirement that failed.

    ``run_checks`` turns an exception into a FAIL with the exception in the
    detail, which is right at runtime and hides a broken check from a reader
    skimming for asterisks. This asserts none of them raises at all.
    """
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    reach = graph.reachable()
    results = validator.run_checks(validator.build_checks(reach, validator.effective_config()))
    assert results
    raised = [r for r in results if "raised" in r.detail]
    assert raised == []
    names = [r.name for r in results]
    assert len(names) == len(set(names)), "two checks share a name"
    assert all(r.evidence in {"wired", "behaviour", "config", "ast", "text", "file"}
               for r in results)


def test_the_real_entry_points_exist_and_reach_the_trading_loop():
    """If ``build`` or ``main`` is renamed the graph must fail loudly, not empty."""
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    reach = graph.reachable()
    assert reach.is_wired("tbot.engine:Engine")[0] is True
    assert reach.is_wired("tbot.engine:Engine.tick")[0] is True
    assert reach.is_wired("tbot.risk.exits:should_exit")[0] is True


def test_the_report_separates_proof_of_wiring_from_proof_of_presence():
    results = [
        validator.Result("wired thing", "wired", True, "call from somewhere"),
        validator.Result("a file", "file", True, "exists"),
        validator.Result("broken", "wired", False, "never called"),
    ]
    body = validator.render(results)
    assert "** FAIL **" in body
    assert "2 pass, 1 fail out of 3" in body
    assert "1 of the 2 passes rest on a string match or a file existing" in body


def test_the_script_exits_non_zero_while_anything_is_unwired(capsys):
    """The whole point is that a failure is visible to a shell, not just to a reader."""
    code = validator.main([])
    captured = capsys.readouterr().out
    assert "REQUIREMENT" in captured
    assert code in (0, 1)
    failed = [line for line in captured.splitlines() if "** FAIL **" in line]
    assert (code == 1) == bool(failed)


# =========================================================================
# The second round. Every test below is named after a defect an adversarial
# review found in the *first* version of this validator, and every one of them
# fails against that version.
# =========================================================================

# --------------------------------- the attribute-name fixpoint was hasattr
def test_a_method_reached_only_by_a_matching_name_is_not_reported_wired(tmp_path):
    """``hasattr`` wearing an AST costume.

    The fixpoint marked a method reached when its class was reachable and
    *any* reachable code used that attribute name anywhere. Three methods
    injected into ``ExitRules`` that nothing on earth called came back WIRED,
    vouched for by ``OpenRouterClient.call``, ``PostgresMirror.close`` and one
    ``.describe()`` in ``_gamma_factor``. That is evidence of existence
    reported as evidence of wiring -- the exact defect this tool was written
    to remove, with the blast radius narrowed rather than closed.
    """
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.mirror import Mirror
            from demo.exits import ExitRules


            def main(whatever):
                mirror = Mirror()
                mirror.close()          # resolvable: this is proof about Mirror
                whatever.close()        # unresolvable: puts "close" in the pool
                return ExitRules()
            """,
        "mirror.py": """
            class Mirror:
                def close(self):
                    return 1
            """,
        "exits.py": """
            class ExitRules:
                def close(self):
                    return "nothing calls this"
            """,
    })
    assert reach.is_wired("demo.exits:ExitRules")[0] is True, "it is constructed"
    ok, detail = reach.is_wired("demo.exits:ExitRules.close")
    assert ok is False, "a Mirror.close() call is not evidence about ExitRules"
    assert "matching the attribute name" in detail
    # The weak answer is still available, and it still labels itself.
    weak_ok, weak_detail = reach.is_wired("demo.exits:ExitRules.close", proven=False)
    assert weak_ok is True
    assert "receiver type not proven" in weak_detail


def test_a_wired_check_defaults_to_proven_so_a_name_match_cannot_pass_it(tmp_path):
    """Dropping ``proven=True`` from a check used to change nothing at all.

    It was opt-in and exactly one of the thirty-six ``wired`` checks used it,
    so the strong-sounding word ``wired`` was attached to name-matching almost
    everywhere. It is now the default, and the opt-out labels itself ``wired?``
    so the footer counts it among the passes that prove presence, not wiring.
    """
    graph = graph_for(tmp_path, {
        "app.py": """
            from demo.mirror import Mirror
            from demo.exits import ExitRules


            def main(whatever):
                mirror = Mirror()
                mirror.close()          # resolvable: this is proof about Mirror
                whatever.close()        # unresolvable: puts "close" in the pool
                return ExitRules()
            """,
        "mirror.py": "class Mirror:\n    def close(self):\n        return 1\n",
        "exits.py": "class ExitRules:\n    def close(self):\n        return 2\n",
    })
    reach = graph.reachable(("demo.app:main",))
    builder = validator.CheckBuilder(reach, {})
    builder.wired("strict by default", "demo.exits:ExitRules.close")
    builder.wired("weak on purpose", "demo.exits:ExitRules.close", proven=False)
    strict, weak = builder.checks
    assert strict.evidence == "wired"
    assert strict.run()[0] is False
    assert weak.evidence == "wired?"
    assert weak.run()[0] is True
    assert weak.evidence not in validator.STRONG, "a name match is not strong evidence"


def test_the_name_only_symbols_are_counted_and_listed(tmp_path):
    """138 of 1,197 reached symbols rested on nothing but a matching name.

    None of them appeared in ``--dead``, so the report showed neither a wiring
    proof nor a warning. They are now a named category with a count.
    """
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.mirror import Mirror
            from demo.exits import ExitRules


            def main(whatever):
                mirror = Mirror()
                mirror.close()          # resolvable: this is proof about Mirror
                whatever.close()        # unresolvable: puts "close" in the pool
                return ExitRules()
            """,
        "mirror.py": "class Mirror:\n    def close(self):\n        return 1\n",
        "exits.py": "class ExitRules:\n    def close(self):\n        return 2\n",
    })
    name_only = {sym.node_id for sym in reach.name_only_symbols()}
    assert "demo.exits:ExitRules.close" in name_only
    assert "demo.mirror:Mirror.close" not in name_only, "that one has a real call site"


def test_dead_symbols_sees_methods_not_only_top_level_functions(tmp_path):
    """``--dead`` skipped every method and nested function by construction.

    ``dead_symbols`` dropped anything whose qualname contained a dot, so "22
    unreached public symbols" was a floor over top-level defs and said nothing
    about the methods below them.
    """
    reach = reach_for(tmp_path, {
        "app.py": """
            from demo.live import Engine


            def main():
                return Engine().tick()
            """,
        "live.py": """
            class Engine:
                def tick(self):
                    return 1

                def never_called_by_anyone(self):
                    return 2
            """,
    })
    dead = {sym.node_id for sym in reach.dead_symbols()}
    assert "demo.live:Engine.never_called_by_anyone" in dead
    assert "demo.live:Engine.tick" not in dead
    assert "demo.live:Engine" not in dead


# ------------------------------------------- the read-only dashboard rule
def test_a_post_route_declared_through_api_route_is_not_read_only(tmp_path):
    """House rule 7, and the rewrite was a coverage regression against it.

    ``http_routes`` filtered on the decorator's *attribute name*, so
    ``@app.api_route("/api/kill", methods=["POST"])`` was invisible and the
    check returned "1 read-only routes, no POST/PUT/PATCH/DELETE decorator".
    The old substring test would have caught this one.
    """
    graph = graph_for(tmp_path, {
        "api.py": """
            def create_app():
                app = Router()

                @app.get("/api/state")
                def state():
                    return {}

                @app.api_route("/api/kill", methods=["POST"])
                def kill():
                    return bot.request_stop()

                return app
            """,
    })
    ok, detail = validator.read_only(graph, "demo.api")
    assert ok is False
    assert "/api/kill" in detail


def test_a_control_websocket_is_not_a_read_only_dashboard(tmp_path):
    """A bidirectional channel is a write path with no method to filter on.

    ``@app.websocket("/ws/control")`` taking an order off the socket passed
    the rewrite, and it also passes ``tests/test_web.py``'s guard, because a
    ``WebSocketRoute`` has no ``.methods`` for ``methods & {"POST", ...}`` to
    intersect. This check is the stricter of the two on purpose.
    """
    graph = graph_for(tmp_path, {
        "api.py": """
            def create_app():
                app = Router()

                @app.websocket("/ws/control")
                async def control(ws):
                    return bot.submit_order(await ws.receive_json())

                return app
            """,
    })
    ok, detail = validator.read_only(graph, "demo.api")
    assert ok is False
    assert "/ws/control" in detail


def test_the_live_route_table_is_read_not_the_decorators_when_the_app_builds():
    """The authority on what the dashboard exposes is the built application.

    Decorators are a proxy for the routing table; ``include_router``,
    ``mount`` and a route added at runtime are not decorators at all.
    """
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    ok, detail = validator.read_only(graph)
    assert ok is True
    assert "built application" in detail, detail
    assert "no websocket" in detail


def test_the_real_tree_has_exactly_the_one_pinned_write_route():
    """LLM-CONSOLE Features 7 and 7b (14 Nov 2026) plus RUN-NOW-TRIGGER (15 Nov 2026): the
    dashboard's deliberate, operator-authorized write routes. Pinned by exact name here too,
    so a second write route anywhere in the real app -- or Sell moved to a different path or
    method -- still fails the build. (D12, 25 Nov 2026: Apply, Reject and Run Council Now were removed; the
    other three of the four routes this docstring first counted are gone.) See the next two tests."""
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    routes = validator.live_routes(validator.API)
    assert routes is not None
    mutating = sorted((m, path) for m, path, _kind in routes if m in validator.MUTATING)
    assert mutating == sorted(validator.WRITE_ROUTES_EXCEPTED)
    ok, _detail = validator.read_only(graph)
    assert ok is True


def test_a_fourth_write_route_in_the_real_app_would_still_fail(tmp_path):
    """The exception is scoped to the real `tbot.web.api` module by (method, path) --
    never a bare allowlist a synthetic module could also claim. Proven here by reusing
    the REAL pinned string (Sell, the one write route left since D12, 25 Nov 2026) inside a
    fake module and confirming the check still refuses it, because the module name does not match."""
    graph = graph_for(tmp_path, {
        "api.py": """
            def create_app():
                app = Router()

                @app.post("/api/manual_close/{occ_symbol}/request")
                def sell(occ_symbol):
                    return bot.close(occ_symbol)

                return app
            """,
    })
    ok, detail = validator.read_only(graph, "demo.api")
    assert ok is False
    assert "/api/manual_close/{occ_symbol}/request" in detail


def test_a_router_included_wholesale_is_not_waved_through(tmp_path):
    graph = graph_for(tmp_path, {
        "api.py": """
            def create_app():
                app = Router()
                app.include_router(orders_router)
                return app
            """,
    })
    ok, detail = validator.read_only(graph, "demo.api")
    assert ok is False
    assert "include_router" in detail


# ------------------------------------ a renamed key used to kill the tool
def test_a_renamed_config_key_fails_one_check_instead_of_killing_the_tool():
    """``build_checks`` had no try/except and this f-string was eager::

        f"below max_cost_per_contract={config['max_cost_per_contract'].value!r}"

    Renaming the key in ``DEFAULTS`` produced ``KeyError`` out of
    ``build_checks``: no table, no partial result, exit by traceback. That is
    precisely the drift the tool exists to catch, and it died instead of
    reporting it.
    """
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    reach = graph.reachable()
    config = validator.effective_config(pathlib.Path("/nonexistent/config_cache.json"))
    del config["max_cost_per_contract"]

    checks = validator.build_checks(reach, config)          # must not raise
    results = validator.run_checks(checks)
    assert len(results) > 50, "the whole table still runs"
    failed = [r for r in results if not r.ok]
    assert any("max_cost_per_contract" in r.detail for r in failed)
    assert any(r.ok for r in results), "one missing key does not fail everything"


def test_a_config_key_no_reachable_module_reads_fails_its_check(tmp_path):
    """The guard was itself an unwired guard.

    ``config_read`` returned False when nothing read the key, and the only
    test covered the *helper* ``config_key_sites``. Deleting the guard from
    the check left all thirty-two tests green -- a dial connected to nothing,
    inside the tool that hunts for dials connected to nothing.
    """
    graph = graph_for(tmp_path, {
        "app.py": """
            def main(config):
                return config["capital"]
            """,
    })
    reach = graph.reachable(("demo.app:main",))
    settings = {
        "capital": validator.Setting("capital", 5000.0, "test"),
        "ghost_dial": validator.Setting("ghost_dial", 1.0, "test"),
    }
    builder = validator.CheckBuilder(reach, settings)
    builder.config_read("read by the code", "capital")
    builder.config_read("read by nobody", "ghost_dial")
    live, ghost = builder.checks
    assert live.run()[0] is True
    ok, detail = ghost.run()
    assert ok is False
    assert "no reachable module reads" in detail


def test_a_relation_across_two_sources_names_both_sources(tmp_path):
    """Never mix sources inside one snapshot.

    ``daily_trading_budget >= max_cost_per_contract`` can compare a live
    operator value against a shipped default and report one verdict. The
    relation is still worth asserting; the provenance of *both* sides now
    travels with the answer instead of only the left-hand one.
    """
    graph = graph_for(tmp_path, {
        "app.py": """
            def main(config):
                return config["daily_trading_budget"], config["max_cost_per_contract"]
            """,
    })
    reach = graph.reachable(("demo.app:main",))
    settings = {
        "daily_trading_budget": validator.Setting(
            "daily_trading_budget", 1600.0, "live config_cache.json", 500.0),
        "max_cost_per_contract": validator.Setting(
            "max_cost_per_contract", 800.0, "config.py DEFAULTS"),
    }
    builder = validator.CheckBuilder(reach, settings)
    builder.config_read("budget covers a contract", "daily_trading_budget",
                        lambda v: v >= 800.0, "too small", against="max_cost_per_contract")
    ok, detail = builder.checks[0].run()
    assert ok is True
    assert "live config_cache.json" in detail
    assert "config.py DEFAULTS" in detail
    assert "two sources" in detail


# ------------------------------------------- the proposer entry point moved
def test_renaming_the_proposer_factory_does_not_redden_five_requirements():
    """``PROPOSER`` hard-coded a private closure qualname inside ``app.py``.

    Renaming ``_make_proposer`` to ``_build_proposer`` -- a cosmetic refactor
    in the one file the orchestrator merges -- turned five requirements red
    with a message naming the tool's internals rather than the requirement.
    The entry point is now found by shape.
    """
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    node, how = validator.proposer_entry(graph)
    assert node == "tbot.app:_make_proposer.propose"
    assert "named" in how

    # Now pretend the refactor happened: the exact name is gone, one
    # ``*.propose`` remains in ``tbot.app``.
    renamed = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    moved = renamed.symbols.pop("tbot.app:_make_proposer.propose")
    renamed.symbols["tbot.app:_build_proposer.propose"] = moved
    node, how = validator.proposer_entry(renamed)
    assert node == "tbot.app:_build_proposer.propose"
    assert "shape" in how or "only" in how


def test_a_proposer_that_vanished_is_one_diagnostic_not_five_failures(tmp_path):
    """When nothing proposer-shaped is left, say that once."""
    graph = graph_for(tmp_path, {
        "app.py": """
            def main():
                return 1
            """,
    })
    node, how = validator.proposer_entry(graph, package="demo")
    assert node is None
    assert "no" in how.lower()

    reach = graph.reachable(("demo.app:main",))
    builder = validator.CheckBuilder(reach, {})
    builder.path("reaches the decision", None, "demo.app:main")
    ok, detail = builder.checks[0].run()
    assert ok is False
    assert "proposer entry point" in detail


# ----------------------------------------------- the cache's age is visible
def test_a_config_cache_of_unknown_age_is_not_quoted_as_live(tmp_path):
    """A 200 response is not health, and neither is a readable file.

    ``config_cache.json`` carries no timestamp field. The validator quoted its
    values as "live" with no staleness marker, so a cache the bot stopped
    writing three weeks ago read exactly like one written this cycle.
    """
    import os
    import time

    path = tmp_path / "config_cache.json"
    path.write_text(json.dumps({"capital": 9999.0}))
    old = time.time() - 21 * 86400
    os.utime(path, (old, old))

    config = validator.effective_config(path)
    assert config["capital"].value == 9999.0
    assert "21" in config["capital"].source, config["capital"].source
    assert "days" in config["capital"].source
    assert config["capital"].age_days is not None
    assert 20.5 < config["capital"].age_days < 21.5


def test_the_suite_never_reads_the_operators_home_directory(monkeypatch, tmp_path):
    """The hermeticity this very file lists as a requirement.

    Three tests called ``effective_config()`` with no argument, so a pytest run
    read ``~/.trading-bot/config_cache.json``. Operator values could not raise,
    but the suite's answer depended on a machine outside the repository.
    """
    monkeypatch.setenv("TBOT_DATA_DIR", str(tmp_path))
    assert validator.live_config_path() == tmp_path / "config_cache.json"
    config = validator.effective_config()
    assert all(s.source.startswith("config.py DEFAULTS") for s in config.values())


def test_an_annotation_types_a_receiver_but_still_does_not_construct_the_class(tmp_path):
    """``self.engine.tick()`` had no resolvable receiver and rested on the name.

    ``Application`` is a dataclass and its engine arrives as ``engine: Engine``
    with no default, so the trading loop's own heartbeat was matched by the
    word ``tick``. A declared type resolves the receiver exactly. It must not
    do anything more than that: ``client: TreasuryRates | None = None`` names
    the class this whole file was written about, and the class is still not
    constructed by being named.
    """
    reach = reach_for(tmp_path, {
        "app.py": """
            from dataclasses import dataclass

            from demo.live import Engine
            from demo.rates import TreasuryRates


            @dataclass
            class Application:
                engine: Engine
                client: TreasuryRates | None = None

                def run(self):
                    self.client.fetch()
                    return self.engine.tick()


            def main(engine):
                return Application(engine).run()
            """,
        "live.py": """
            class Engine:
                def tick(self):
                    return 1

                def never(self):
                    return 2
            """,
        "rates.py": """
            class TreasuryRates:
                def fetch(self):
                    return 0.04
            """,
    })
    ok, detail = reach.is_wired("demo.live:Engine.tick")
    assert ok is True, detail
    assert "receiver type not proven" not in detail
    assert reach.is_wired("demo.live:Engine.never")[0] is False

    # The annotation resolved the receiver and constructed nothing.
    assert reach.is_wired("demo.rates:TreasuryRates")[0] is False, \
        "an annotation is still not a construction"
    assert "demo.rates:TreasuryRates" in {s.node_id for s in reach.dead_symbols()}


def test_a_key_the_operators_cache_carries_but_the_code_dropped_is_a_finding(tmp_path):
    """A rename hides behind the live cache on the one machine that matters.

    The cache layers over ``DEFAULTS``, so a key deleted from ``config.py``
    goes on answering here and vanishes on a fresh install. Renaming
    ``max_cost_per_contract`` produced no failure at all on the operator's box
    once the crash was fixed, because their cache still carried the key.
    """
    path = tmp_path / "config_cache.json"
    path.write_text(json.dumps({"capital": 5000.0, "a_key_the_code_forgot": 1}))
    ok, detail = validator.orphaned_cache_keys(path)
    assert ok is False
    assert "a_key_the_code_forgot" in detail
    assert "fresh install" in detail

    path.write_text(json.dumps({"capital": 5000.0}))
    ok, detail = validator.orphaned_cache_keys(path)
    assert ok is True
    assert "days ago" in detail or "age unknown" in detail

    ok, detail = validator.orphaned_cache_keys(tmp_path / "absent.json")
    assert ok is True
    assert "nothing to compare" in detail


def test_the_proposer_locator_is_a_row_in_the_table_not_a_silent_assumption():
    """A component built, tested and never called is not a feature."""
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    reach = graph.reachable()
    config = validator.effective_config(pathlib.Path("/nonexistent/cache.json"))
    names = [c.name for c in validator.build_checks(reach, config)]
    assert "The proposer entry point is where this tool looks" in names
    assert "Live cache keys are all still shipped in DEFAULTS" in names


def test_quiet_never_swallows_the_reason_a_check_failed():
    """A bare ``** FAIL **`` with no reason is nothing to act on.

    ``--quiet`` passed ``verbose=False`` into a condition that gated failures
    too, so the one line saying *why* the run exited 1 disappeared exactly
    where an operator would look first. And the fresh-mark check passes on
    either basis and reports which one the engine acts on only in its detail:
    flipping ``get_marks`` from ``m.recorded`` to ``m.value`` changes what the
    bot trades on and moves no status, so that detail survives ``--quiet`` too.
    """
    results = [
        validator.Result("a failure", "wired", False, "here is exactly why"),
        validator.Result("a routine pass", "text", True, "some string was present"),
        validator.Result("a notable pass", "ast", True, "the basis is recorded",
                         notable=True),
    ]
    quiet = validator.render(results, verbose=False)
    assert "here is exactly why" in quiet
    assert "the basis is recorded" in quiet
    assert "some string was present" not in quiet


def test_the_load_bearing_computations_are_reachable_from_the_entry_point():
    """A component that is built, tested and never called is not a feature.

    This repository's signature defect, and it keeps landing in the same shape:
    a commit implements both halves of a change and only one half gets wired.
    ``entry_limit`` shipped with 100 lines of measured justification and 650
    lines of tests, and both live entry paths kept pricing off the uncorrected
    repricer -- so the correction existed, passed its suite, and never touched
    an order. ``refresh_rates`` had zero callers for weeks. ``venue_status``
    was served and rendered with nothing writing it.

    Every name below is one whose absence from the call graph would be silent
    and would cost money. Listing them here is cheap; discovering the next one
    by reading a ledger is not.
    """
    graph = validator.CallGraph.build(validator.SRC, validator.PACKAGE)
    reach = graph.reachable()

    load_bearing = (
        # The entry correction. Both halves: the candidate book and the limit.
        "tbot.compute.marketview:entry_limit",
        "tbot.compute.marketview:MarketView.entry_cost",
        # The curve every option is priced against. Had zero callers for weeks.
        "tbot.data.rates:refresh_rates",
        # The exits. Nothing else closes a position.
        "tbot.risk.exits:should_exit",
        "tbot.engine:Engine.tick",
        # The halts, each of which waits on a person once it fires.
        "tbot.risk.drawdown:float_state",
        "tbot.risk.losing_streak:losing_streak",
    )

    unwired = [name for name in load_bearing if not reach.is_wired(name)[0]]
    assert unwired == [], (
        "built, tested and never called: " + ", ".join(unwired)
        + " -- each of these is reachable from tbot.app:main or it does nothing"
    )
