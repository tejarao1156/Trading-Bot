"""``scripts/rule_loop.py``: new, validate, register, status (LEARNING-LOOP T1.2).

The command line is how the operator and Claude use the rules package. These tests run
``main`` in the process with every path under ``tmp_path``. ``try`` is a later task and is not a
subcommand yet (``approve`` and ``nightly`` are built: ``test_rule_loop_cli_nightly.py``).
"""
from __future__ import annotations

import importlib.util
import io
import json
import pathlib
import sys

import pytest

from tbot.shadow_learning.rules import schema as sc
from tbot.shadow_learning.rules import store
from tests._rule_loop_support import NOW, write_cache, write_dead_families, write_trials

SCRIPT = pathlib.Path(__file__).resolve().parents[1] / "scripts" / "rule_loop.py"


def _load():
    spec = importlib.util.spec_from_file_location("rule_loop_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


rule_loop = _load()


@pytest.fixture
def home(tmp_path):
    class Home:
        root = tmp_path / "rules"
        trials = write_trials(tmp_path, 3)
        cache = write_cache(tmp_path)
        dead = tmp_path / "dead-families.json"
        env_file = tmp_path / "launchagent-env.json"
    Home.env_file.write_text("{}")
    write_dead_families(Home.dead)             # the real format; register refuses without it
    return Home


def run(home, *argv, isatty=lambda: False, ask=None, extra=()):
    out = io.StringIO()
    common = ["--rules-root", str(home.root), "--trials-json", str(home.trials),
              "--config-cache", str(home.cache), "--dead-families", str(home.dead),
              "--launchagent-env", str(home.env_file), *extra]
    code = rule_loop.main([*common, *argv], now=NOW, isatty=isatty, ask=ask, out=out)
    return code, out.getvalue()


def write_rule(home, tmp_path, name, **overrides):
    raw = {**sc.template(name),
           "stated_reason": "Time of day alone is a dead family; this tests it on a reason.",
           **overrides}
    path = tmp_path / f"{name}.json"
    path.write_text(json.dumps(raw))
    return path


# ---------------------------------------------------------------------- new
def test_new_writes_a_template_into_the_inbox(home):
    code, out = run(home, "new", "my_idea")
    path = home.root / "inbox" / "my_idea.json"
    assert code == 0 and path.is_file() and str(path) in out
    template = json.loads(path.read_text())
    assert template["rule_id"] == "my_idea" and template["hypothesis"].startswith("TODO")
    assert "frozen_config" not in template


def test_new_overwrote_a_file_the_operator_had_edited(home):
    run(home, "new", "my_idea")
    path = home.root / "inbox" / "my_idea.json"
    path.write_text("edited by hand")
    code, out = run(home, "new", "my_idea")
    assert code == 2 and "already exists" in out
    assert path.read_text() == "edited by hand"


def test_new_accepted_a_name_that_is_a_path(home):
    code, out = run(home, "new", "../outside")
    assert code == 2 and "error" in out
    assert not (home.root.parent / "outside.json").exists()


# ----------------------------------------------------------------- validate
def test_a_template_passed_validate_with_its_todo_hypothesis(home):
    run(home, "new", "my_idea")
    code, out = run(home, "validate", str(home.root / "inbox" / "my_idea.json"))
    assert code == 1 and "hypothesis" in out and "REFUSED" in out


def test_validate_said_a_good_file_would_register_and_wrote_nothing(home, tmp_path):
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.",
                      stated_reason="Time of day alone is a dead family; this is the control.")
    code, out = run(home, "validate", str(path))
    assert code == 0 and "WOULD REGISTER" in out and "my_idea" in out
    assert "hash" in out
    assert not home.root.exists()


def test_validate_names_the_notes_it_has(home, tmp_path):
    home.dead.unlink()
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, out = run(home, "validate", str(path))
    assert code == 0 and "not found" in out, "the missing dead-family list must be said"


def test_validate_used_the_dead_family_list_it_was_given(home, tmp_path):
    write_dead_families(home.dead, ["time_of_day_alone"])
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.",
                      stated_reason=None)
    code, out = run(home, "validate", str(path))
    assert code == 1 and "time_of_day_alone" in out and "stated_reason" in out


def test_validate_of_the_real_dead_family_file_format_exited_with_an_error(home, tmp_path):
    """The real file is an object with no matching rules; the first loader exited 2 on it."""
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, out = run(home, "validate", str(path))
    assert code == 0 and "WOULD REGISTER" in out
    assert "realised_volatility_regime" in out and "passive_limit_orders" in out


def test_register_with_no_dead_family_list_registered_the_rule(home, tmp_path):
    home.dead.unlink()
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, out = run(home, "register", str(path))
    assert code == 1 and "dead-family list is not loaded" in out
    assert not (home.root / "registered").exists()
    code, out = run(home, "validate", str(path))
    assert code == 0 and "register will refuse" in out
    (event,) = store.read_log(home.root)
    assert event["event"] == "refused"


def test_validate_of_a_file_that_is_not_json_said_why(home, tmp_path):
    path = tmp_path / "bad.json"
    path.write_text('{"rule_id": "a", "rule_id": "b"}')
    code, out = run(home, "validate", str(path))
    assert code == 1 and "duplicate" in out


# ----------------------------------------------------------------- register
def test_register_wrote_the_rule_and_counted_the_trial(home, tmp_path):
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, out = run(home, "register", str(path))
    assert code == 0 and "REGISTERED" in out
    (back,) = store.registered_rules(home.root)
    assert back.rule.rule_id == "my_idea" and back.rule.data["frozen_config"]["values"]
    assert store.trial_count(home.root, home.trials).total == 4
    code, out = run(home, "register", str(path))
    assert code == 1 and "REFUSED" in out and "duplicate" in out
    assert store.trial_count(home.root, home.trials).total == 4


def test_register_of_a_template_kept_the_refusal(home):
    run(home, "new", "my_idea")
    code, out = run(home, "register", str(home.root / "inbox" / "my_idea.json"))
    assert code == 1 and "hypothesis" in out
    (event,) = store.read_log(home.root)
    assert event["event"] == "refused" and "hypothesis" in event["reason"]


def test_an_operator_rule_was_registered_where_no_one_could_ask_him(home, tmp_path):
    path = write_rule(home, tmp_path, "his_rule", origin="operator",
                      operator_words="buy puts when it turns down",
                      hypothesis="A turn down is a put.")
    code, out = run(home, "register", str(path), isatty=lambda: False)
    assert code == 1 and "operator" in out and "terminal" in out
    assert not home.root.joinpath("registered").exists()
    code, out = run(home, "register", str(path), isatty=lambda: True, ask=lambda p: "wrong")
    assert code == 1 and "not confirmed" in out
    assert not home.root.joinpath("registered").exists()
    code, out = run(home, "register", str(path), isatty=lambda: True, ask=lambda p: "his_rule")
    assert code == 0 and "REGISTERED" in out
    assert store.registered_rules(home.root)[0].rule.origin == "operator"


def test_validating_an_operator_rule_needed_him_at_the_terminal(home, tmp_path):
    path = write_rule(home, tmp_path, "his_rule", origin="operator",
                      operator_words="buy puts when it turns down",
                      hypothesis="A turn down is a put.")
    code, out = run(home, "validate", str(path), isatty=lambda: False)
    assert code == 0 and "WOULD REGISTER" in out


def test_a_claude_rule_asked_the_operator_to_confirm(home, tmp_path):
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, _ = run(home, "register", str(path), ask=lambda p: pytest.fail("asked"))
    assert code == 0


def test_register_counted_the_ledger_ideas_it_was_given(home, tmp_path):
    ideas = tmp_path / "ideas.txt"
    ideas.write_text("# comment\nfirst idea\n\nsecond idea\nFIRST   idea\n")
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, _ = run(home, "register", str(path), extra=["--ledger-ideas", str(ideas)])
    assert code == 0
    assert store.trial_count(home.root, home.trials).ledger_ideas == 2


# ------------------------------------------------------------------- errors
def test_register_with_no_settings_cache_froze_the_defaults(home, tmp_path):
    home.cache.unlink()
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, out = run(home, "register", str(path))
    assert code == 2 and "not found" in out and "error" in out
    assert not home.root.exists()


def test_register_froze_a_prod_profile(home, tmp_path):
    home.env_file.write_text(json.dumps({"TBOT_PROFILE": "prod"}))
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, out = run(home, "register", str(path))
    assert code == 2 and "paper" in out


def test_a_secret_in_the_launch_agent_environment_reached_the_rule_file(home, tmp_path):
    home.env_file.write_text(json.dumps({"TBOT_OPENROUTER_API_KEY": "sk-secret-value",
                                         "TBOT_STOP_FRACTION": "0.3"}))
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, _ = run(home, "register", str(path))
    assert code == 0
    text = (next((home.root / "registered").iterdir())).read_text()
    assert "sk-secret-value" not in text
    assert '"stop_fraction": 0.3' in text


# ---------------------------------------------------------------------------- --env-file
def test_an_environment_file_froze_its_tbot_values_and_nothing_else(home, tmp_path):
    env = tmp_path / "fixture.env"
    env.write_text("# fixture, not the real .env\nTBOT_STOP_FRACTION=0.3\n"
                   "OPENROUTER_API_KEY=sk-in-the-file\nTBOT_DATA_DIR=/elsewhere\n"
                   "TBOT_DRY_RUN=false\n")
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, out = run(home, "register", str(path), extra=["--env-file", str(env)])
    assert code == 0, out
    (registered,) = (home.root / "registered").iterdir()
    text = registered.read_text()
    assert '"stop_fraction": 0.3' in text
    assert "sk-in-the-file" not in text and "/elsewhere" not in text


def test_the_process_environment_was_overruled_by_the_environment_file(home, tmp_path):
    """``load_dotenv`` never overrides a variable that is already set: the process's value wins."""
    env = tmp_path / "fixture.env"
    env.write_text("TBOT_STOP_FRACTION=0.3\nTBOT_MAX_DTE=45\n")
    home.env_file.write_text(json.dumps({"TBOT_STOP_FRACTION": "0.4"}))
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, _ = run(home, "register", str(path), extra=["--env-file", str(env)])
    assert code == 0
    values = json.loads(next((home.root / "registered").iterdir()).read_text()
                        )["frozen_config"]["values"]
    assert values["stop_fraction"] == 0.4 and values["max_dte"] == 45


def test_real_money_credentials_in_the_environment_file_froze_a_paper_profile(home, tmp_path):
    env = tmp_path / "fixture.env"
    env.write_text("TBOT_STOP_FRACTION=0.3\nHOOD_USERNAME=someone-secret\n")
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, out = run(home, "register", str(path), extra=["--env-file", str(env)])
    assert code == 2 and "robinhood" in out and "someone-secret" not in out
    assert not home.root.exists()


def test_a_missing_environment_file_was_ignored(home, tmp_path):
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, out = run(home, "validate", str(path), extra=["--env-file", str(tmp_path / "none.env")])
    assert code == 2 and "not found" in out


def test_the_real_env_file_was_the_default_environment_file():
    args = rule_loop.build_parser().parse_args(["status"])
    assert args.env_file is None


# ------------------------------------------------------------------ the operator's confirmation
def test_an_operator_rule_was_registered_by_a_caller_that_did_not_ask_him(home, tmp_path):
    """The CLI is the only caller that confirms. Through ``intake`` with no confirmation the rule
    is refused and the attempt is kept in the log."""
    from tbot.shadow_learning.rules import intake as intake_mod
    from tbot.shadow_learning.rules import vocabulary as vocab
    from tbot.shadow_learning.rules.frozen import build_frozen
    path = write_rule(home, tmp_path, "his_rule", origin="operator",
                      operator_words="buy puts when it turns down",
                      hypothesis="A turn down is a put.")
    frozen = build_frozen({}, home.cache, now=NOW)
    out = intake_mod.submit_file(path, root=home.root, frozen=frozen,
                                 dead_families=vocab.load_dead_families(home.dead),
                                 trials_json=home.trials, now=NOW)
    assert isinstance(out, sc.Refusal) and "only the operator registers" in out.reason
    assert not (home.root / "registered").exists()
    (event,) = store.read_log(home.root)
    assert event["event"] == "refused" and event["rule_id"] == "his_rule"
    done = intake_mod.submit_file(path, root=home.root, frozen=frozen,
                                  dead_families=vocab.load_dead_families(home.dead),
                                  trials_json=home.trials, now=NOW, operator_confirmed=True)
    assert isinstance(done, store.Registration)


def test_the_command_line_confirmed_a_rule_that_is_not_the_operators(home, tmp_path):
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, _ = run(home, "register", str(path), ask=lambda p: pytest.fail("asked"))
    assert code == 0


def test_the_documented_limit_of_the_terminal_question_is_in_the_code():
    assert "not a lock" in store.register.__doc__ and "speed bump" in store.register.__doc__
    assert "does not lock" in rule_loop.__doc__


def test_a_launch_agent_environment_file_that_is_not_text_values(home, tmp_path):
    home.env_file.write_text(json.dumps({"TBOT_STOP_FRACTION": 0.3}))
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    code, out = run(home, "validate", str(path))
    assert code == 2 and "text" in out
    home.env_file.write_text("[1, 2]")
    code, out = run(home, "validate", str(path))
    assert code == 2 and "object" in out


def test_a_trial_file_that_lost_rows_registered_a_rule(home, tmp_path):
    path = write_rule(home, tmp_path, "my_idea", hypothesis="Calls after the first hour hold.")
    run(home, "register", str(path))
    home.trials.write_text("{}")
    other = write_rule(home, tmp_path, "other_idea", hypothesis="Puts after the first hour hold.")
    code, out = run(home, "register", str(other))
    assert code == 2 and "fell" in out


# -------------------------------------------------------------------- status
def test_status_reports_counts_the_trial_count_and_the_rules(home, tmp_path):
    run(home, "register", str(write_rule(home, tmp_path, "idea_a", hypothesis="First test.")))
    run(home, "new", "waiting")
    code, out = run(home, "status")
    assert code == 0
    for text in ("idea_a", "observed 1/20", "candidate 0/7", "trial count 4",
                 "trials.json 3", "loop 1", "inbox 1"):
        assert text in out, text


def test_status_of_an_empty_root_is_not_an_error_and_creates_nothing(home):
    code, out = run(home, "status")
    assert code == 0 and "no rules registered" in out
    assert not home.root.exists()


def test_status_of_a_registry_with_a_rule_current_code_refuses_said_damaged(home, tmp_path,
                                                                           monkeypatch):
    from tbot import config as tconfig
    run(home, "register", str(write_rule(home, tmp_path, "idea_a", hypothesis="First test.")))
    monkeypatch.delitem(tconfig.DEFAULTS, "long_term_event_flatten_lead_days")
    code, out = run(home, "status")
    assert code == 0 and "STALE" in out and "no longer allowed by current code" in out
    assert "PROBLEM" not in out


def test_status_said_nothing_of_a_trial_counted_for_a_rule_that_never_registered(
        home, tmp_path, monkeypatch):
    def crash(*a, **kw):
        raise OSError("disk went away")

    path = write_rule(home, tmp_path, "idea_a", hypothesis="First test.")
    monkeypatch.setattr(store, "_publish_new", crash)
    code, _ = run(home, "register", str(path))
    assert code == 2
    monkeypatch.undo()
    code, out = run(home, "status")
    assert code == 0 and "counted, never registered" in out and "PROBLEM" not in out
    assert run(home, "register", str(path))[0] == 0
    assert "never registered" not in run(home, "status")[1]


def test_status_of_a_damaged_registry_said_it_was_fine(home, tmp_path):
    run(home, "register", str(write_rule(home, tmp_path, "idea_a", hypothesis="First test.")))
    log = home.root / "registry_log.jsonl"
    log.write_text(log.read_text().replace('"seq":1', '"seq":7'))
    code, out = run(home, "status")
    assert code == 1 and "damaged" in out


# --------------------------------------------------------------- the surface
@pytest.mark.parametrize("word", ["try", "retire"])   # approve and nightly are built (T3.2, T3.4)
def test_a_later_task_was_stubbed_as_a_subcommand(home, word):
    with pytest.raises(SystemExit) as raised:
        run(home, word, "x")
    assert raised.value.code == 2


def test_the_defaults_are_under_the_operators_data_directory():
    args = rule_loop.build_parser().parse_args(["status"])
    data = pathlib.Path.home() / ".trading-bot"
    assert pathlib.Path(args.rules_root) == data / "rules"
    assert pathlib.Path(args.trials_json) == data / "trials.json"
    assert pathlib.Path(args.config_cache) == data / "config_cache.json"
    assert str(args.dead_families).endswith("docs/audit/research/dead-families.json")
