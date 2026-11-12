"""Every config key a strategy module reads by literal name is covered by
some path's fingerprint, or excluded by name as a clamp/risk key.

DESIGN-real-money-switch.md sec 3.4: "An AST test fails if a strategy module
reads a key that is missing from `PATH_KEYS`." A fingerprint that silently
stopped covering a real config read would let a path's evidence survive a
change to that key unrevoked -- exactly the failure a fingerprint exists to
prevent.

This is a completeness check on the ACTUAL current source of the four
strategy modules `PATH_KEYS` is built from, not a fixed list: it re-derives
the same AST scan `promotion.py` uses to build `PATH_KEYS`, so it fails the
day a new `config.get("...")` is added to one of those modules without a
matching change to `PATH_KEYS`.

``chart_cap`` and the acting threshold never appear as a literal
``config[...]``/``config.get(...)`` read inside `conviction.py` or
`decision.py` themselves -- their one producer is `app.py:decision_levels`,
which resolves both before either module ever sees them. `every_key_read`
below therefore also re-derives `promotion._literal_config_keys_in_function`'s
own scan of that one function, for the same reason it derives the four
modules': a hand-typed set here would stop tracking `promotion.py`'s actual
behaviour the day either scan's source changed.
"""

from __future__ import annotations

from tbot.learning import promotion as p


def _every_key_read() -> frozenset[str]:
    return frozenset().union(
        *(p._literal_config_keys(m) for m in p._strategy_modules()),
        p._literal_config_keys_in_function(
            p._DECISION_LEVELS_MODULE, p._DECISION_LEVELS_FUNC))


def test_a_strategy_reads_a_key_its_fingerprint_does_not_hold():
    every_key_read = _every_key_read()
    covered = frozenset().union(*p.PATH_KEYS.values()) | p.EXCLUDED_CLAMP_KEYS

    missing = every_key_read - covered
    assert not missing, (
        f"{sorted(missing)} read by a strategy module but not in any path's "
        f"PATH_KEYS and not excluded as a clamp/risk key")


def test_path_keys_never_holds_a_key_no_strategy_module_actually_reads():
    """The reverse direction: a fingerprint that depends on a key nothing
    reads any more is dead weight that could reset evidence on a change to a
    value no strategy has ever looked at.

    `SIGNAL_CONFIG_KEYS`'s own values count as "read": `signal_desk.py` looks
    each one up dynamically (`config.get(SIGNAL_CONFIG_KEYS[name], True)`),
    invisible to a literal-constant AST scan by the same reasoning an
    f-string is -- so its docstring spells each one out as a literal
    elsewhere, and this test's notion of "read" has to include that literal
    declaration or every desk path would look like dead weight.
    """
    from tbot.shadow_learning.compute.signal_desk import SIGNAL_CONFIG_KEYS

    every_key_read = _every_key_read() | frozenset(SIGNAL_CONFIG_KEYS.values())
    for path, keys in p.PATH_KEYS.items():
        stray = keys - every_key_read
        assert not stray, f"{path}: {sorted(stray)} not read by any strategy module"


# --------------------------------------------------------------------------
# Review finding (MAJOR, RM-B fix round): PATH_KEYS was the empty frozenset
# for the three instrument-reading paths and both composites, because
# chart_cap/the acting threshold reach conviction.py/decision.py as
# already-resolved call arguments from app.py -- invisible to a literal scan
# of conviction.py/decision.py alone. fingerprint_of() for five of sixteen
# paths never changed when the config that actually governs their acting
# threshold changed.
# --------------------------------------------------------------------------

def test_a_chart_cap_change_did_not_change_the_news_fingerprint():
    """`news`, `chart`, `structure` and both composites must have a non-empty
    `PATH_KEYS`, and `fingerprint_of` for each must change when `chart_cap`
    or `learning_act_threshold` changes -- the two config keys
    `app.py:decision_levels` resolves into the already-computed
    `chart_cap`/`act_threshold` arguments `conviction.py`/`decision.py`
    actually act on.

    Mutation: revert `_instrument_path_keys` to
    ``(_literal_config_keys(conviction) | _literal_config_keys(decision)) -
    EXCLUDED_CLAMP_KEYS`` (this module's pre-fix body, with no
    `app.py:decision_levels` scan) and this fails on every path checked here,
    because `PATH_KEYS[path]` goes back to the empty set and
    `fingerprint_of(path, cfg_a) == fingerprint_of(path, cfg_b)` for two
    configs that differ only in `chart_cap`.
    """
    base = {"chart_cap": 0.30, "learning_act_threshold": 0.44,
            "learning_mode": True, "dry_run": True}
    for path in ("news", "chart", "structure", "news+chart", "news+structure"):
        assert p.PATH_KEYS[path], (
            f"{path}: PATH_KEYS is empty -- its fingerprint cannot depend on "
            f"any config value")

        louder_cap = dict(base, chart_cap=0.60)
        assert p.fingerprint_of(path, base) != p.fingerprint_of(path, louder_cap), (
            f"{path}: fingerprint did not change when chart_cap changed")

        looser_threshold = dict(base, learning_act_threshold=0.75)
        assert p.fingerprint_of(path, base) != p.fingerprint_of(path, looser_threshold), (
            f"{path}: fingerprint did not change when learning_act_threshold "
            f"changed")


def test_the_ast_scanner_ignores_an_fstring_built_key():
    """A key assembled at runtime is invisible to the parser on purpose --
    the same reasoning `signal_desk.SIGNAL_CONFIG_KEYS` states for why each
    signal's switch is spelled out literally rather than templated.

    Round-2 review (decorative, N5): this test used to re-implement the AST
    scan inline instead of calling the real scanner, so it kept passing even
    when `promotion._keys_from_nodes` itself had a defect that made it
    ACCEPT an f-string key -- the inline copy and the module under test could
    drift apart with nobody noticing. It now calls
    `promotion._keys_from_nodes` directly, the exact function `PATH_KEYS` is
    built from.

    Mutation: in `_keys_from_nodes`, drop the
    `isinstance(arg0, ast.Constant)` guard on the `.get(...)` branch (accept
    any first argument, including an `ast.JoinedStr` f-string) -- this test
    then fails, because `keys` gains the f-string node instead of staying
    empty.
    """
    import ast
    import textwrap

    # Both read shapes the scanner handles: `.get(...)` and `config[...]`
    # (round 3: the subscript branch had no f-string case, so a scanner that
    # accepted `config[f"..."]` survived mutation).
    src = textwrap.dedent('''
        def f(config, name):
            return (config.get(f"signal_desk_{name}_enabled"),
                    config[f"signal_desk_{name}_threshold"])
    ''')
    tree = ast.parse(src)
    keys = p._keys_from_nodes(ast.walk(tree), ("config",))
    assert keys == set()
