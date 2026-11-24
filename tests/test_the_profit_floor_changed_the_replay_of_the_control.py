"""The control's replay does not move with the live profit floor (review REG, S-5, 24 Nov 2026).

``long_term@base`` is the live strategy WITHOUT the profit floor: the rule format has no floor rung and the replay keeps no floor memory
(``docs/research/long-term-arms-preregistration-2026-11-24.md``, section 2). That is a claim about the replay, so it is held by a
differential: the same session is replayed for the control under a freeze with ``long_term_profit_floor_enabled`` True and under one with
it False, and the results must be equal. **Before the profit-floor build joins, the three keys are not in ``DEFAULTS``; the test then adds
them with ``monkeypatch``, which proves the machinery and an equality that cannot fail. After the join the keys are real and the equality is
the check** (the build sets the flag off in ``interpret.long_term_profile_for``; a build that forgets turns this red). It is the join-time
gate of the hand-off: run it on the head that carries the floor.
"""
from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from tbot.config import DEFAULTS
from tests._rule_loop_support import trial_rows
from tests._rule_replay_support import SEED_DIR
from tests.test_rule_loop_replay_cli import D2, NOW, _world, script

OWN_FIELDS = ("lots_opened", "lots_closed", "lots_open_at_end", "lots_not_counted", "session_net", "closed_lot_net", "raw_net",
              "carried_in_net", "modelled_net", "stale_marks", "refusals", "stage_counts", "reason_for_no_trade", "unfilled",
              "judged", "exposure")
FLOOR_KEYS = {"long_term_profit_floor_enabled": True, "long_term_profit_floor_arm": 0.10, "long_term_profit_floor_level": 0.0}


def _replay(tmp_path: Path, flag: bool) -> str:
    """The result of one session for the control under a freeze with the floor flag at ``flag``, with the hash of the rule (which covers
    the freeze, so it differs between the two runs by design) taken out of the text."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    world = _world(tmp_path)
    cache = tmp_path / "config_cache.json"
    cache.write_text(json.dumps({**trial_rows(), "long_term_profit_floor_enabled": flag}))
    out = io.StringIO()
    argv = ["--rules-root", str(tmp_path / "rules"), "--config-cache", str(cache), "--trials-json", str(tmp_path / "trials.json"),
            "replay", "--session", D2.isoformat(), "--out", str(tmp_path / "loop"), "--book-root", str(world.root),
            "--data-dir", str(world.data), "--allow-gap", "--file", str(SEED_DIR / "long_term@base.json")]
    code = script.main(argv, env={}, now=NOW, out=out)
    assert code == 0, out.getvalue()
    text = (tmp_path / "loop" / f"{D2.isoformat()}.replay.json").read_text(encoding="utf-8")
    rules = json.loads(text)["rules"]
    assert len(rules) == 1 and next(iter(rules)).startswith("long_term@base.v1."), list(rules)
    key, rule = next(iter(rules.items()))
    # the rule's own lots and money. The matched random arms (``controls``, ``paired``, ``contributions``) are drawn from a seed that
    # includes the rule hash, which covers the freeze, so they differ between the two runs by design and say nothing about the rule.
    own = {name: rule[name] for name in OWN_FIELDS}
    return json.dumps(own, sort_keys=True).replace(key, "long_term@base.v1.<hash>")


def test_the_profit_floor_changed_the_replay_of_the_control(tmp_path, monkeypatch):
    for key, value in FLOOR_KEYS.items():
        if key not in DEFAULTS:
            monkeypatch.setitem(DEFAULTS, key, value)
    on, off = _replay(tmp_path / "on", True), _replay(tmp_path / "off", False)
    own = json.loads(on)
    assert own["judged"] is True and len(own["lots_opened"]) >= 1, "the replay opened no lot: the equality proves nothing"
    assert on == off, "the replay of the control moved with long_term_profit_floor_enabled"


def test_the_profit_floor_keys_were_real_or_added_by_the_test():
    """A reminder for the join: when the build has joined, the three keys are in ``DEFAULTS`` and the test above is the real check."""
    present = [key for key in FLOOR_KEYS if key in DEFAULTS]
    assert present in ([], list(FLOOR_KEYS)), f"only some of the floor keys exist: {present}"
    if not present:
        pytest.skip("the profit-floor build has not joined: the differential above ran on keys the test added")
