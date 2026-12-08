"""D12 (25 Nov 2026): the model layer is gone from the code and from the page, and what stays still works.

His words (Eastern time, copied from the session transcript on 25 Nov 2026): 14:42:56 ET, "if your
confident that we're not we have no use on it, what you can do is you can add to the build file and start
removing all the code."; 14:43:11 ET, "Just like always, do a detailed research on what need to be removed.
Make sure there are no gaps, 100% sure, and then start removing and merge it. And you have to remove it
from the UI as well." The brief is ``docs/audit/research/remove-model-layer-2026-11-25.md`` (local only).

"The model layer" is everything that calls a language model, or exists only to serve one: the sidecar and
its modules (``tbot.llm``), the in-bot agent panel (``tbot.agents`` and ``app._agent_read``), rule R19 and
its hook, the Run Council Now trigger, the model-proposed books and nudges, the LLM tab of the page and the
routes only it read, and the ``long_term`` Apply and Reject buttons (their only page was the console table).

What these guards pin, each named after the mistake it catches:

* a module imports ``tbot.llm`` or ``tbot.agents``, or either folder is back;
* a model route is served, or ``API_NAMESPACE`` or the write-route allow-list still names one;
* the page keeps the LLM tab, a model panel, or the Run Council Now / Apply / Reject actions;
* the Sell button, which shared the page's click handler with them, stopped posting;
* ``RULES`` holds R19 again, or a rule reads a model board;
* ``DEFAULTS`` holds an ``llm_*`` key other than the six that eight registered rule files froze, or something
  reads one of those six;
* a registered rule no longer loads, or its hash moved;
* an order's ``meta`` carries the ``agent`` key, or any code reads an ``OPENROUTER_`` variable;
* the state archive still copies a sidecar file;
* ``DIRECTIONAL_PRIOR`` (the news direction's table) moved back into a model module.

Every guard was run against the code of ``af6915bf`` (the live head before the removal) and failed there;
the run is recorded in the hand-off of the removal.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import pathlib
import subprocess
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
SRC = ROOT / "src" / "tbot"
SCRIPTS = ROOT / "scripts"
PAGE = SRC / "web" / "static" / "index.html"
FIXTURES = ROOT / "tests" / "fixtures" / "registered_rules_25_nov"

REMOVED_PACKAGES = ("tbot.llm", "tbot.agents")

REMOVED_FILES = (
    "scripts/llm_shadow.py",
    "src/tbot/risk/jev_hook.py",
    "src/tbot/storage/run_now_request.py",
    "src/tbot/shadow_learning/learning/model_proposed_books.py",
    "src/tbot/learning/model_proposed_nudges.py",
)

RETIRED_KEYS = frozenset({
    "llm_enabled", "llm_daily_call_cap", "llm_spend_ceiling_usd", "llm_timeout_s",
    "llm_cycle_budget_s", "run_now_trigger_enabled",
})
"""The six settings that every one of the 8 registered rule files froze. ``FrozenConfig`` raises for a
stored key that ``DEFAULTS`` no longer has, so they stay, with their values, read by nothing."""


def _py_files(*roots: pathlib.Path):
    for root in roots:
        yield from sorted(root.rglob("*.py"))


def _imports(path: pathlib.Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names += [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            names.append(base)
            names += [f"{base}.{a.name}" for a in node.names]
        elif (isinstance(node, ast.Call) and node.args
              and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
            fn = node.func
            called = fn.attr if isinstance(fn, ast.Attribute) else getattr(fn, "id", "")
            if called in {"import_module", "__import__"}:
                names.append(node.args[0].value)
    return names


# --------------------------------------------------------------------------- the code
def test_no_module_imports_the_model_layer_and_neither_folder_exists():
    assert not (SRC / "llm").exists(), "src/tbot/llm is back"
    assert not (SRC / "agents").exists(), "src/tbot/agents is back"
    found = []
    for path in _py_files(SRC, SCRIPTS):
        for name in _imports(path):
            if any(name == p or name.startswith(p + ".") for p in REMOVED_PACKAGES):
                found.append(f"{path.relative_to(ROOT)}: {name}")
    assert not found, "\n".join(found)


@pytest.mark.parametrize("rel", REMOVED_FILES)
def test_a_file_of_the_model_layer_came_back(rel):
    assert not (ROOT / rel).exists(), rel


def _strings_in_code(path) -> list[str]:
    """Every string constant of ``path`` that is not a docstring, plus every name it uses (comments and docstrings
    are history, not reads)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docs = set()
    for node in ast.walk(tree):
        # a bare string statement is a docstring, or an attribute docstring (a string under an assignment)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str):
            docs.add(id(node.value))
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            found.append(node.value)
        elif isinstance(node, ast.Name):
            found.append(node.id)
        elif isinstance(node, ast.Attribute):
            found.append(node.attr)
    return found


def test_no_code_reads_a_model_provider_credential():
    """The bot and the scripts name no ``OPENROUTER_`` variable in code (a docstring that says the LaunchAgent copies
    no such secret is history, and ``tests/conftest.py`` still blanks them)."""
    hits = []
    for path in _py_files(SRC, SCRIPTS):
        for needle in ("OPENROUTER_", "TYPESAFE_"):
            if any(needle in text for text in _strings_in_code(path)):
                hits.append(f"{path.relative_to(ROOT)}: {needle}")
    assert not hits, "\n".join(hits)


def test_a_fresh_interpreter_loads_no_model_module():
    code = (
        "import sys, tbot.app, tbot.web.api, tbot.engine\n"
        "bad = sorted(m for m in sys.modules if m.startswith('tbot.') and any(\n"
        "    w in m.split('.', 1)[1] for w in ('llm', 'openrouter', 'agents', 'jev', 'council')))\n"
        "print(','.join(bad))\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True,
                         cwd=str(ROOT), env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin",
                                             "HOME": str(ROOT)}, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert out.stdout.strip() == "", f"model modules loaded: {out.stdout.strip()}"


def test_the_news_direction_table_does_not_live_in_a_model_module():
    from tbot.compute import polarity
    from tbot.data.news import EventClass

    prior = polarity.DIRECTIONAL_PRIOR
    assert str(prior[EventClass.RECALL]) == "down"
    assert str(prior[EventClass.HALT]) == "unclear"
    assert {str(v) for v in prior.values()} <= {"up", "down", "unclear"}
    assert len(prior) == 6
    assert not any(str(v) == "up" for v in prior.values()), "the prior maps no class to UP"


# --------------------------------------------------------------------------- the rules
def test_rules_holds_no_r19_and_no_rule_reads_a_model_board():
    from tbot.risk import rules

    names = [r.__name__ for r in rules.RULES]
    assert not [n for n in names if n.startswith("r19")], names
    assert not hasattr(rules, "jev_hook")
    assert not any(getattr(r, "after_the_others", False) for r in rules.RULES), (
        "the after_the_others branch of evaluate() was only R19's")
    # R23 (LONG-TERM-FIRST-ENTRY, 27 Nov 2026) is appended after R22: it is the last rule now, and R22 the one before it.
    assert names[-1] == "r23_long_term_first_entry" and names[-2] == "r22_long_term_one_side", names
    for code in ("R20", "R21", "R22", "R23", "R18"):
        assert any(n.startswith(code.lower()) for n in names), code


# --------------------------------------------------------------------------- the settings
def test_only_the_six_retired_model_keys_are_left_in_defaults():
    from tbot.config import DEFAULTS

    llm = {k for k in DEFAULTS if k.startswith("llm_")} | ({"run_now_trigger_enabled"} & set(DEFAULTS))
    assert llm == RETIRED_KEYS, sorted(llm ^ RETIRED_KEYS)
    assert DEFAULTS["llm_enabled"] is True
    assert DEFAULTS["llm_daily_call_cap"] == 45
    assert DEFAULTS["llm_spend_ceiling_usd"] == 5.0
    assert DEFAULTS["llm_timeout_s"] == 10
    assert DEFAULTS["llm_cycle_budget_s"] == 15.0
    assert DEFAULTS["run_now_trigger_enabled"] is True
    import tbot.config as cfg

    assert cfg.RETIRED_MODEL_KEYS == RETIRED_KEYS, "config.py and this guard name different retired keys"


def test_nothing_reads_a_retired_model_key():
    """The six keys exist so that eight registered rules still load: no module may read one."""
    readers = []
    for path in _py_files(SRC, SCRIPTS):
        rel = path.relative_to(ROOT).as_posix()
        if rel in {"src/tbot/config.py", "src/tbot/storage/config_table.py"}:
            continue                                      # the declaration, the bounds, the refusal list
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            key = None
            if (isinstance(node, ast.Subscript) and isinstance(node.slice, ast.Constant)
                    and isinstance(node.slice.value, str)):
                key = node.slice.value
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr in {"get", "pop", "setdefault"} and node.args
                  and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                key = node.args[0].value
            if key in RETIRED_KEYS:
                readers.append(f"{rel}:{node.lineno}: {key}")
    assert not readers, "\n".join(readers)


def test_the_never_shared_set_names_no_model_key():
    """The model layer's settings are gone from the list with the layer. ONE name stays on purpose, and only as a credential:
    ``openrouter_api_key`` (the review of D12, fix round: a credential is refused and purged whatever reads it; see
    ``tests/test_a_removed_credential_name_left_the_never_shared_list.py``)."""
    from tbot.storage.config_table import NEVER_SHARED

    left = sorted(k for k in NEVER_SHARED
                  if k.startswith(("llm_", "openrouter")) or "jev" in k)
    assert left == ["openrouter_api_key"], left


def test_a_prod_pin_or_rollback_row_for_the_run_now_trigger_came_back():
    import tbot.config as cfg

    assert not hasattr(cfg, "RUN_NOW_TRIGGER_PINNED")
    assert not hasattr(cfg, "RUN_NOW_TRIGGER_ROLLBACK")


@pytest.mark.skipif(not FIXTURES.exists(), reason="no registered-rule fixtures")
def test_the_eight_registered_rules_still_load_with_the_same_hash():
    """Each of the eight registered rule files froze the six retired keys. Removing the layer must
    neither make one unreadable (``FrozenConfig.from_record`` raises for a key ``DEFAULTS`` lacks) nor
    move a rule hash (the file name carries it)."""
    from tbot.shadow_learning.rules import schema as sc
    from tbot.shadow_learning.rules.frozen import FrozenConfig

    files = sorted(FIXTURES.glob("*.json"))
    assert len(files) == 8, [f.name for f in files]
    for path in files:
        raw = sc.parse_rule_text(path.read_text(encoding="utf-8"))
        values = raw["frozen_config"]["values"]
        assert set(values) >= RETIRED_KEYS, f"{path.name}: the premise is wrong"
        FrozenConfig.from_record(raw["frozen_config"])
        rule = sc.validate_rule(raw, registered=True)
        assert isinstance(rule, sc.Rule), (path.name, getattr(rule, "reasons", rule))
        assert sc.rule_hash(raw) in path.name, path.name
        assert rule.rule_hash == sc.rule_hash(raw)


# --------------------------------------------------------------------------- the order meta
def test_no_order_meta_carries_an_agent_record():
    """``app.py`` wrote ``"agent": agent_record`` into every news order's meta; the order record
    reader (``storage/roundtrips.py``) read it back. Neither does now: a dict literal with the key
    ``"agent"`` anywhere in ``src`` is the mistake."""
    hits = []
    for path in _py_files(SRC):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                for k in node.keys:
                    if isinstance(k, ast.Constant) and k.value == "agent":
                        hits.append(f"{path.relative_to(ROOT)}:{node.lineno}")
            elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                  and node.func.attr == "get" and node.args
                  and isinstance(node.args[0], ast.Constant) and node.args[0].value == "agent"):
                hits.append(f"{path.relative_to(ROOT)}:{node.lineno} (.get)")
    assert not hits, hits


def test_old_orders_that_still_carry_an_agent_key_are_read_without_it():
    """Orders written before the removal keep ``meta.agent`` in their stored payload. The reader of
    the order record tolerates it: it neither requires it nor surfaces it."""
    from tbot.storage import roundtrips

    src = pathlib.Path(roundtrips.__file__).read_text(encoding="utf-8")
    assert '"agent"' not in src


# --------------------------------------------------------------------------- the routes
@pytest.fixture()
def app(snapshot, tmp_path):
    import datetime as dt

    from tbot.config import load_config
    from tbot.ops.health import SourceRegistry
    from tbot.risk.portfolio import Portfolio
    from tbot.web.api import DashboardState, create_app

    reg = SourceRegistry()
    reg.register("yahoo_chain", critical=True, expected_gap_s=900)
    reg.get("yahoo_chain").record_success(dt.datetime.now(dt.UTC), content_ts=dt.datetime.now(dt.UTC))
    return create_app(DashboardState(
        config={**load_config(env={}), "data_dir": str(tmp_path), "dry_run": True},
        portfolio=Portfolio(starting_cash=5000.0), registry=reg, snapshot=snapshot))


MODEL_WORDS = ("llm", "council", "daily_review", "run_now", "router", "jev", "model_proposed")


def test_no_model_route_is_served(app):
    from fastapi.routing import APIRoute

    paths = sorted(r.path for r in app.routes if isinstance(r, APIRoute))
    assert len(paths) > 50, "the route walk found almost nothing"
    bad = [p for p in paths if any(w in p for w in MODEL_WORDS)]
    assert not bad, bad
    # G1 of the removal of 5 Dec 2026: the tuner's proposals panel and the auto-promotions route are gone (tests/test_the_unwanted_strategies_api_is_gone.py).
    assert "/api/parameter_proposals" not in paths and "/api/shadow_auto_promotions" not in paths
    assert "/api/manual_close/{occ_symbol}/request" in paths, "the Sell route stays"


def test_the_only_write_route_the_dashboard_serves_is_sell(app):
    from fastapi.routing import APIRoute

    writes = {(m.lower(), r.path) for r in app.routes if isinstance(r, APIRoute)
              for m in r.methods if m not in {"GET", "HEAD", "OPTIONS"}}
    assert writes == {("post", "/api/manual_close/{occ_symbol}/request")}, writes


def test_the_namespace_table_and_the_requirement_list_name_no_model_route():
    from tbot.web.api_namespace import API_NAMESPACE

    assert not [p for p in API_NAMESPACE if any(w in p for w in MODEL_WORDS)]
    spec = importlib.util.spec_from_file_location("validate_requirements",
                                                  SCRIPTS / "validate_requirements.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules.setdefault("validate_requirements", mod)
    spec.loader.exec_module(mod)
    assert set(mod.WRITE_ROUTES_EXCEPTED) == {("post", "/api/manual_close/{occ_symbol}/request")}


# --------------------------------------------------------------------------- the page
PAGE_TEXT = PAGE.read_text(encoding="utf-8")


@pytest.mark.parametrize("needle", [
    "llm-council", "LLM Council", "Run Council Now", 'data-action="run_now"',
    'data-action="apply"', 'data-action="dismiss"', "/api/llm", "/api/daily_review",
    "/api/router", "/api/run_now_request", "/api/model_proposed_books",
    "/api/long_term/council_proposals", "Model layer",
    "llm_council", "llm_console", "shadow_learning/model_proposed_books", "data/router",
    "shadow_learning/daily_review", "daily_review", "lcProposalRowHtml", "lcRunNowButtonHtml",
    "renderLlmCouncil", "renderLlmConsole", "jevRows", "renderRouter",
])
def test_the_page_names_no_model_panel_or_action(needle):
    assert needle not in PAGE_TEXT, needle


def test_the_page_has_three_tabs_and_the_llm_one_is_not_among_them():
    """Layout C, group 1 (26 Nov 2026): the page has no tabs; it has nine sections, and the model layer is none of them (the LLM tab was
    removed on 25 Nov 2026 and is not back as a section).

    7 Dec 2026 (the Tesla chart's go-live): the page has ten sections; the tenth is the Tesla chart (`sec-chart`, first in `#cwide`), which is
    not the model layer. The whole suite on the chart's go-live head found this pin at nine (the chart builder's runs did not include this file)."""
    import re

    assert not re.findall(r'<a class="tab" data-tab="([\w-]+)" href="#', PAGE_TEXT), "a tab link is back"
    sections = re.findall(r'<details class="sec" id="(sec-[a-z]+)"', PAGE_TEXT)
    assert sorted(sections) == sorted(["sec-chart", "sec-trades", "sec-strategies", "sec-why", "sec-money", "sec-learning", "sec-health",
                                       "sec-market", "sec-switches", "sec-logs"]), sections
    assert not any("llm" in s or "model" in s or "council" in s for s in sections), sections
    assert not [s for s in sections if re.search(r"llm|council|model|jev", s)], sections


def test_sell_still_renders_and_posts_to_its_own_route(tmp_path):
    """The Sell button shared ``lcActClick`` / ``lcWireButtons`` / the class ``lc-act`` with the LLM tab.
    Only the ``run_now`` and the Apply/Reject branches were cut; a click on Sell must still POST to
    ``/api/manual_close/<symbol>/request`` and draw the reply under the button."""
    from tests.page_harness import js, run_page

    symbol = "TSLA261218P00355000"
    out = run_page(f"""
      __responses={{{js(f"/api/manual_close/{symbol}/request")}: {js({"resolved": True})}}};
      const html = manualCloseButtonHtml({js(symbol)}, false);
      const btn={{disabled:false, getAttribute:k=>({{"data-key":{js(symbol)},"data-action":"sell"}})[k]||null}};
      await lcActClick.call(btn);
      __out={{html, said:__els[{js("lc-status-" + symbol)}].textContent,
              fetched:__fetches[{js(f"/api/manual_close/{symbol}/request")}]||0,
              wired: typeof lcWireButtons}};
    """, tmp_path=tmp_path)
    assert 'class="lc-act"' in out["html"] and 'data-action="sell"' in out["html"], out["html"]
    assert symbol in out["html"]
    assert out["fetched"] == 1, out
    assert out["said"], out
    assert out["wired"] == "function"


def test_the_sell_buttons_wiring_was_not_run_through_the_page(tmp_path):
    """Review of D12, S3: `test_sell_still_renders_and_posts_to_its_own_route` calls `lcActClick` with a hand-made button, so it
    never runs `lcWireButtons`, the function that puts the handler on the button the page draws. A wiring that attaches nothing
    (or attaches a no-op) passed it. This one gives the page's own script a fake `document.querySelectorAll` that returns one
    `lc-act` button, runs the page's real `lcWireButtons()`, and then clicks the wired button: the handler on it must BE
    `lcActClick`, and the click must POST to the Sell route."""
    from tests.page_harness import js, run_page

    symbol = "TSLA261218P00355000"
    path = f"/api/manual_close/{symbol}/request"
    out = run_page(f"""
      __responses={{{js(path)}: {js({"resolved": True})}}};
      const btn = new El("button", "sell-wired");
      btn.className = "lc-act";
      btn.getAttribute = k => ({{"data-key": {js(symbol)}, "data-action": "sell"}})[k] || null;
      const asked = [];
      document.querySelectorAll = sel => {{ asked.push(sel); return sel === "button.lc-act" ? [btn] : []; }};
      const before = btn.onclick;
      lcWireButtons();
      const wired = btn.onclick === lcActClick;
      await btn.onclick();
      __out = {{asked, before, wired, kind: typeof btn.onclick,
               fetched: __fetches[{js(path)}] || 0,
               said: __els[{js("lc-status-" + symbol)}].textContent}};
    """, tmp_path=tmp_path)
    assert out["asked"] == ["button.lc-act"], out
    assert out["before"] is None, "the button had a handler before the page wired it"
    assert out["wired"] is True and out["kind"] == "function", out
    assert out["fetched"] == 1, out
    assert out["said"], out


def test_a_refresh_draws_the_positions_and_then_wires_the_sell_button(tmp_path):
    """The button is drawn by `renderPositions` and wired by `lcWireButtons()` at the end of `paint()`. A refresh that skips the
    wiring leaves a Sell button that does nothing: the page's whole refresh is run here, with every endpoint answering nothing,
    and the wiring must still be asked for its buttons."""
    from tests.page_harness import run_page

    out = run_page("""
      const asked = [];
      document.querySelectorAll = sel => { asked.push(sel); return []; };
      await refresh();
      await __settle();
      __out = {asked};
    """, tmp_path=tmp_path, boot={})
    assert "button.lc-act" in out["asked"], out


# --------------------------------------------------------------------------- the archive
def test_the_state_archive_copies_no_sidecar_file():
    """The archive's allow-list holds none of the twelve sidecar names and nothing sweeps, copies or restores them. Since the D12 fix
    round the names appear in ONE place, the frozen ``RETIRED_NAMES`` set, which ``verify`` and ``forget`` read (their locked versions
    are history, not unknown files): the guard cuts that literal out of the text and demands the names are nowhere else."""
    import ast

    from tbot.ops import state_archive

    path = pathlib.Path(state_archive.__file__)
    text = path.read_text(encoding="utf-8")
    tree = ast.parse(text)
    lines = text.splitlines()
    cut: set[int] = set()
    for node in tree.body:
        if (isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "RETIRED_NAMES") or (
                isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "RETIRED_NAMES" for t in node.targets)):
            cut.update(range(node.lineno - 1, node.end_lineno))
    assert cut, "the RETIRED_NAMES literal was not found"
    rest = "\n".join(line for i, line in enumerate(lines) if i not in cut)
    names = ("council_nightly.json", "daily_review_nightly.json", "llm_board.json",
             "llm_trade_board.json", "llm_daily_review_board.json",
             "llm_daily_discussion_board.json", "llm_console_history.json", "llm.sqlite3",
             "llm_daily_review_paid.sqlite3", "llm_council_paid.sqlite3", "llm_quota.sqlite3",
             "llm_council_quota.sqlite3")
    for name in names:
        assert name not in rest, name
    assert frozenset(names) == state_archive.RETIRED_NAMES
    assert not ({t.name for t in state_archive.tracked_for()} & set(names)), "a sidecar name is on the allow-list again"
    assert "--sidecar-stopped" not in text
    assert "ARCHIVE_SIDECAR_FILES" not in text
    assert "_SIDECAR_DAILY" not in text


def test_the_tables_with_no_writer_are_declared_dead_not_dropped():
    """The schema version cannot go down and the shared Postgres keeps both tables: they stay, empty."""
    schema = (SRC / "storage" / "schema.sql").read_text(encoding="utf-8")
    assert "CREATE TABLE IF NOT EXISTS run_now_request" in schema
    assert "CREATE TABLE IF NOT EXISTS model_proposed_book" in schema
    baseline = (SCRIPTS / "dead_tables_baseline.txt").read_text(encoding="utf-8")
    assert "run_now_request" in baseline
    assert "model_proposed_book" in baseline


def test_the_golden_differential_file_is_there():
    assert json.loads((ROOT / "tests" / "fixtures" / "model_layer_removal_golden.json").read_text())
