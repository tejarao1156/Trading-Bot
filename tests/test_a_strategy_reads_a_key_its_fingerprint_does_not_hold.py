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
"""

from __future__ import annotations

from tbot.learning import promotion as p


def test_a_strategy_reads_a_key_its_fingerprint_does_not_hold():
    every_key_read = frozenset().union(
        *(p._literal_config_keys(m) for m in p._strategy_modules()))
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
    from tbot.compute.signal_desk import SIGNAL_CONFIG_KEYS

    every_key_read = frozenset().union(
        *(p._literal_config_keys(m) for m in p._strategy_modules()),
        SIGNAL_CONFIG_KEYS.values())
    for path, keys in p.PATH_KEYS.items():
        stray = keys - every_key_read
        assert not stray, f"{path}: {sorted(stray)} not read by any strategy module"


def test_the_ast_scanner_ignores_an_fstring_built_key():
    """A key assembled at runtime is invisible to the parser on purpose --
    the same reasoning `signal_desk.SIGNAL_CONFIG_KEYS` states for why each
    signal's switch is spelled out literally rather than templated."""
    import ast
    import textwrap

    src = textwrap.dedent('''
        def f(config, name):
            return config.get(f"signal_desk_{name}_enabled")
    ''')
    tree = ast.parse(src)
    keys = set()
    for node in ast.walk(tree):
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and p._config_var_names(node.func.value) == "config"
                and node.args and isinstance(node.args[0], ast.Constant)):
            keys.add(node.args[0].value)
    assert keys == set()
