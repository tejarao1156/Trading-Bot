"""The operator's price check and the spend guard must never disagree.

``databento_cli price`` printed ``cost * 1.25`` and gated affordability on
``cost * 1.25``, while the guard reserved ``estimate * DEFAULT_MARGIN``. One
constant, two copies. They agree today at 1.25 and would silently stop agreeing
the moment either moved -- the CLI telling an operator a query is affordable
that ``_reserve`` refuses, or, worse, calling refusable a query the guard would
have allowed, which reads as the vendor's fault rather than as a bug here.

This file asserts agreement *behaviourally*, by running the CLI's own verdict
and the guard's own ``_reserve`` over the same ledger and comparing them, and
structurally, by parsing the CLI for a second copy of the number.

**No money is at risk in this file.** ``_reserve`` opens no socket -- it reads
``spent_usd`` and writes a ledger row -- and ``estimate_usd`` is replaced with
a fixed number so nothing calls the vendor at all. ``TBOT_ALLOW_DATABENTO`` is
never set, ``billable`` is never called, and every ledger here is a throwaway
SQLite file under ``tmp_path``.
"""
import argparse
import ast
import pathlib

import pytest

from tbot.data import databento as dbmod
from tbot.data import databento_cli as cli
from tbot.storage.db import connect, migrate

CLI_SOURCE = pathlib.Path("src/tbot/data/databento_cli.py")

ARGS = argparse.Namespace(
    dataset="OPRA.PILLAR", symbols="TSLA.OPT", schema="cbbo-1m",
    stype_in="parent", start="2026-09-18T13:30:00Z",
    end="2026-09-18T20:00:00Z")


def _config(tmp_path, name: str, budget: float) -> dict:
    """A throwaway ledger and a budget. One directory per case, because
    ``_reserve`` writes a row and the next case must not inherit it."""
    d = tmp_path / name
    d.mkdir()
    return {"sqlite_path": str(d / "bot.db"), "data_dir": str(d),
            "databento_budget_usd": budget}


def _no_dotenv(monkeypatch) -> None:
    """``_open`` calls ``load_dotenv()``, which on the operator's machine reads
    real credentials into ``os.environ``. A test has no business doing that."""
    import tbot.storage.postgres as pg
    monkeypatch.setattr(pg, "load_dotenv", lambda *a, **k: 0)


def _fixed_estimate(monkeypatch, cost: float) -> None:
    """``estimate_usd`` is the one call in ``_price`` that reaches the vendor.
    It is free, but a test must not depend on a network or on a price."""
    monkeypatch.setattr(dbmod.DatabentoClient, "estimate_usd",
                        lambda self, **params: cost)


def _seed(config: dict, *, settled: float) -> None:
    """Money already committed, written the way the guard would have."""
    conn = connect(config["sqlite_path"])
    migrate(conn)
    conn.execute(
        "INSERT INTO databento_spend (requested_at, endpoint, fingerprint, "
        "estimate_usd, reserved_usd, settled_usd, state) "
        "VALUES ('2026-09-18T13:30:00+00:00','timeseries.get_range','seed',"
        "?,?,?,'SETTLED')",
        (settled, settled, settled))
    conn.close()


def _cli_says_affordable(config, monkeypatch, capsys, cost: float) -> bool:
    _no_dotenv(monkeypatch)
    _fixed_estimate(monkeypatch, cost)
    assert cli._price(config, ARGS) == 0
    out = capsys.readouterr().out
    assert "affordable" in out or "REFUSED" in out, out
    return out.rstrip().endswith("affordable")


def _guard_allows(config, cost: float) -> bool:
    """What ``_reserve`` itself does with the same ledger and the same number.

    This is the guard, not a restatement of it: the same method ``billable``
    calls before it opens a socket. It writes a ledger row and issues no
    request, which is why it is safe to call here.
    """
    conn = connect(config["sqlite_path"])
    migrate(conn)
    client = dbmod.DatabentoClient(
        conn, budget_usd=float(config["databento_budget_usd"]), key="unused")
    try:
        client._reserve("timeseries.get_range", {"dataset": "OPRA.PILLAR"}, cost)
        return True
    except dbmod.BudgetExceeded:
        return False
    finally:
        conn.close()


# --------------------------------------------------------------- agreement
@pytest.mark.parametrize("budget,already,cost", [
    (10.0, 0.0, 0.0),        # free, empty ledger
    (10.0, 0.0, 7.99),       # comfortably inside
    (10.0, 0.0, 8.0),        # exactly at the ceiling: 8.00 x 1.25 = 10.00
    (10.0, 0.0, 8.01),       # one cent past it
    (10.0, 0.0, 100.0),      # nowhere near
    (10.0, 4.0, 4.8),        # ceiling with money already committed
    (10.0, 4.0, 4.81),       # one cent past that
    (10.0, 12.0, 0.0),       # FREE against an over-committed ledger
    (10.0, 12.0, 1.0),       # anything against an over-committed ledger
])
def test_the_cli_reserves_what_the_guard_reserves(
        tmp_path, monkeypatch, capsys, budget, already, cost):
    """Same ledger, same estimate, same answer -- at the boundary and past it.

    The two cases with ``already = 12`` against a budget of 10 are the corner
    the old code got wrong, and it is reachable: ``databento_budget_usd`` is an
    operator-editable config value, and a settlement can land above the
    reservation that held it. ``SpendSummary.remaining_usd`` is floored at zero,
    so ``$0.0000 <= $0.0000`` read as "affordable" while the guard refused.
    """
    cfg_cli = _config(tmp_path, "cli", budget)
    cfg_guard = _config(tmp_path, "guard", budget)
    if already:
        _seed(cfg_cli, settled=already)
        _seed(cfg_guard, settled=already)

    said = _cli_says_affordable(cfg_cli, monkeypatch, capsys, cost)
    did = _guard_allows(cfg_guard, cost)
    assert said == did, (
        f"budget ${budget}, ${already} committed, estimate ${cost}: the CLI "
        f"said {'affordable' if said else 'REFUSED'} and the guard "
        f"{'allowed' if did else 'refused'} it")


# ------------------------------------------------------------ one constant
def test_the_cli_reads_the_margin_rather_than_keeping_a_copy_of_its_value(
        tmp_path, monkeypatch, capsys):
    """Move the constant and the printed reservation must move with it.

    A literal passes every test written against today's 1.25. This one changes
    the number, which is the only question that matters: is the CLI *reading*
    the guard's constant, or restating what it currently equals?
    """
    monkeypatch.setattr(cli, "DEFAULT_MARGIN", 2.0)
    cfg = _config(tmp_path, "margin", 100.0)
    _no_dotenv(monkeypatch)
    _fixed_estimate(monkeypatch, 3.0)
    assert cli._price(cfg, ARGS) == 0
    out = capsys.readouterr().out
    assert "reserved as   $6.0000" in out, out
    assert "estimate x 2 margin" in out, out


def test_the_margin_is_imported_from_the_guard_not_redefined_in_the_cli():
    """Structural, so it fails the build rather than waiting for a run.

    Checked by AST rather than by grep: a comment or a docstring mentioning the
    name must not be able to satisfy it, and a docstring mentioning the number
    must not be able to break it.
    """
    tree = ast.parse(CLI_SOURCE.read_text())

    imported = {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, ast.ImportFrom) and node.module == "tbot.data.databento"
        for alias in node.names
    }
    assert "DEFAULT_MARGIN" in imported, (
        "the CLI no longer imports the guard's margin")

    assigned = {
        t.id
        for node in ast.walk(tree) if isinstance(node, ast.Assign)
        for t in node.targets if isinstance(t, ast.Name)
    }
    assert "DEFAULT_MARGIN" not in assigned, "the CLI shadows the guard's margin"

    numbers = {
        n.value for n in ast.walk(tree)
        if isinstance(n, ast.Constant) and isinstance(n.value, int | float)
        and not isinstance(n.value, bool)
    }
    assert dbmod.DEFAULT_MARGIN not in numbers, (
        f"{dbmod.DEFAULT_MARGIN} appears as a literal in the CLI -- that is "
        "the second copy this test exists to prevent")


def test_the_price_subcommand_reaches_the_corrected_verdict_from_main(
        tmp_path, monkeypatch, capsys):
    """A fix nothing calls is not a fix.

    ``_price`` is reached only through ``main``'s subcommand table, so this
    walks the operator's actual entry point -- ``python -m tbot.data.databento_cli
    price --start ... --end ...`` -- rather than calling the function directly
    and assuming the argument parser still routes to it.

    ``TBOT_ALLOW_DATABENTO`` is not set and ``price`` cannot spend even when it
    is: ``_fetch`` is the only subcommand that reaches ``billable``.
    """
    cfg = _config(tmp_path, "main", 10.0)
    monkeypatch.setattr(cli, "load_config", lambda *a, **k: cfg)
    monkeypatch.delenv("TBOT_ALLOW_DATABENTO", raising=False)
    _no_dotenv(monkeypatch)
    _fixed_estimate(monkeypatch, 8.01)

    rc = cli.main(["price", "--start", "2026-09-18T13:30:00Z",
                   "--end", "2026-09-18T20:00:00Z"])
    out = capsys.readouterr().out
    assert rc == 0
    assert "reserved as   $10.0125" in out, out
    assert "REFUSED" in out, (
        "the entry point did not reach the corrected verdict: $8.01 x 1.25 is "
        "$10.0125 against a $10.00 ceiling")


def test_the_margin_itself_is_unchanged_and_still_reserves_above_the_estimate():
    """The PRD is explicit that this fix must not move the value.

    "estimates ran exactly 1.00x" is a tautology -- ``billable`` settles at the
    estimate, so ``settled_usd == estimate_usd`` by construction -- and is not
    evidence the margin is too wide. Nothing here is a reason to narrow it.
    """
    assert dbmod.DEFAULT_MARGIN == 1.25
    assert dbmod.DEFAULT_MARGIN > 1.0, "a margin at or below 1 reserves nothing"
