"""CADENCE-GUARD: the guard is visibility and recording. It must change no decision.

**The claim, and how it is proved.** The guard adds exactly one input to the trading
path: the status of one registry row, read by the capability ladder. It adds no entry
rule, no exit rule, no price, no size and no order. Three proofs, because a unit test
of the guard cannot show what the guard did NOT touch:

1. **A differential.** The same scripted cycles -- the same book, the same lot, the
   same candidate each cycle, the same host clock -- run once with the guard wired as
   the application wires it and once with the engine as it was before the guard
   existed. At a healthy cadence (60, 61, 72 s: the worst measured, and the exact
   warn line, 90 s) the orders, levels, exits and ledger are identical. Under a gap
   the exits are still identical and the guard can only *remove* an entry on the
   cycle the ladder is held down -- never add one, never move an exit.
2. **By AST.** No decision module (``engine``, ``risk``, ``broker``, ``compute``) names
   the guard, its row, its tables or its module, and the guard's own modules import no
   decision module. The engine reaches the guard only through the registry row.
3. **On every profile.** The thresholds are not pinned or capped by ``PROD_PINNED``,
   and a prod profile reads the same ones: it places nothing, so it is not a paper
   switch.
"""
import ast
import datetime as dt
import pathlib

from tbot.config import DEFAULTS, PROD_CEILINGS, PROD_PINNED, load_config
from tbot.market_calendar import ET
from tbot.ops.cadence import thresholds
from tests._cadence_support import Rig
from tests._host_sleep_support import HELD

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
START = dt.datetime(2026, 10, 6, 12, 55, 0, tzinfo=ET)
HEALTHY = [None, 60.0, 61.0, 72.0, 60.0, 90.0, 61.0, 60.0, 61.0, 72.0, 60.0, 61.0]


def _drive(guard: bool, steps, *, hours_held=1.9, offer_from=0):
    """The script: cycle ``i`` happens ``steps[i]`` seconds after the last; the
    proposer has a candidate from cycle ``offer_from`` on. Returns the rig, each cycle's
    level and exits, and the index of every cycle that sent an order, per side."""
    rig = Rig(START, guard=guard, hours_held=hours_held)
    levels, exits, sent_at = [], [], []
    for i, step in enumerate(steps):
        if step is not None:
            rig.host.run(step)
        before = len(rig.venue.sent)
        result = rig.cycle(offer=i >= offer_from)
        levels.append(str(result.level))
        exits.append(list(result.exits))
        sent_at += [(i, side, occ) for side, occ, *_ in rig.sent()[before:]]
    return rig, levels, exits, sent_at


def _ledger(rig):
    p = rig.engine.portfolio
    return (round(p.cash, 6), sorted((x.occ_symbol, x.quantity) for x in p.open_positions))


# --------------------------------------------------------- 1. the differential
def test_the_guard_changed_a_decision():
    """A healthy cadence: orders, levels, exits and the ledger are identical with the
    guard on and off. The scripted lot is due for its time exit part way through, so
    the comparison covers a sell and the entries around it."""
    on, levels_on, exits_on, _ = _drive(True, HEALTHY)
    off, levels_off, exits_off, _ = _drive(False, HEALTHY)

    assert on.sent() == off.sent(), "the guard changed an order"
    assert levels_on == levels_off, "the guard changed a declared level"
    assert exits_on == exits_off, "the guard changed an exit"
    assert _ledger(on) == _ledger(off), "the guard changed the ledger"
    assert on.proposed == off.proposed, "the guard changed how often the proposer ran"
    sides = [s for s, *_ in on.sent()]
    assert "sell" in sides and "buy" in sides, (
        "the premise: the script contains both an exit and an entry", on.sent())
    assert on.monitor.snapshot().last_gap is None


def test_a_late_gap_moves_no_exit_and_adds_no_entry():
    """One 100 s gap (warn, under the 120 s act line): the ladder reads L3 for the
    cycle, which can only shrink an entry. Every sell is identical."""
    steps = [*HEALTHY[:4], 100.0, *HEALTHY[5:]]
    on, _, exits_on, _ = _drive(True, steps)
    off, _, exits_off, _ = _drive(False, steps)
    assert [o for o in on.sent() if o[0] == "sell"] == [o for o in off.sent() if o[0] == "sell"]
    assert exits_on == exits_off
    assert len([o for o in on.sent() if o[0] == "buy"]) <= len(
        [o for o in off.sent() if o[0] == "buy"])


def test_a_long_gap_removes_entries_for_the_held_down_cycles_and_nothing_else():
    """A 30-minute silence at cycle 3, and from that cycle on a candidate is waiting.
    Without the guard the entry goes out on the wake cycle; with it, two cycles later --
    the ladder's own confirmation, no more -- and no sell moves."""
    steps = [*HEALTHY[:3], 1800.0, *HEALTHY[4:]]
    _on, levels_on, exits_on, sent_on = _drive(True, steps, offer_from=3)
    _off, levels_off, exits_off, sent_off = _drive(False, steps, offer_from=3)

    held = HELD
    assert ([(i, s) for i, s, occ in sent_on if occ == held]
            == [(i, s) for i, s, occ in sent_off if occ == held]), "an exit of the held lot moved"
    buy_on = [i for i, s, _ in sent_on if s == "buy"]
    buy_off = [i for i, s, _ in sent_off if s == "buy"]
    assert buy_off and buy_off[0] == 3, ("the premise: unguarded, the wake cycle opens", sent_off)
    assert buy_on and buy_on[0] == buy_off[0] + 2, (
        "the guard must hold the entry for exactly the ladder's two confirmations", sent_on)
    assert levels_on[3] == "L2" and levels_off[3] == "L4"
    held_down = [i for i, (a, b) in enumerate(zip(levels_on, levels_off, strict=True)) if a != b]
    assert held_down[0] == 3 and len(held_down) <= 2, held_down
    for i in range(len(levels_on)):
        if i not in held_down:
            assert exits_on[i] == exits_off[i], f"cycle {i}: an exit differs outside the held cycles"


# ------------------------------------------------------------------ 2. by AST
DECISION_DIRS = ("risk", "paper_trading/risk", "broker", "compute", "shadow_learning/compute", "paper_trading/compute")
NAMES = ("host_cadence", "host_gap", "CadenceSource", "CadenceMonitor", "WakeWatcher",
         "ops.cadence")


def _decision_files():
    files = [SRC / "engine.py"]
    for d in DECISION_DIRS:
        files += sorted((SRC / d).rglob("*.py"))
    return files


def _docstrings(tree):
    ids = set()
    for parent in ast.walk(tree):
        if isinstance(parent, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = parent.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def _mentions(path: pathlib.Path):
    tree = ast.parse(path.read_text())
    docs = _docstrings(tree)
    found = []
    for node in ast.walk(tree):
        text = None
        if isinstance(node, ast.Name):
            text = node.id
        elif isinstance(node, ast.Attribute):
            text = node.attr
        elif isinstance(node, (ast.ImportFrom, ast.Import)):
            text = " ".join([getattr(node, "module", "") or ""] + [a.name for a in node.names])
        elif isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docs:
            text = node.value
        if text and any(n.lower() in text.lower() for n in NAMES):
            found.append((getattr(node, "lineno", 0), text[:60]))
    return found


def test_no_decision_module_names_the_guard_its_row_or_its_tables():
    offenders = {str(p.relative_to(SRC)): _mentions(p) for p in _decision_files()}
    offenders = {k: v for k, v in offenders.items() if v}
    assert not offenders, (
        "a decision module now knows the cadence guard exists; the guard may reach the "
        f"trading path only as a registry row the ladder reads: {offenders}")


def test_nothing_in_the_trading_path_reads_the_host_gap_tables():
    """``host_gap`` and the ``cycle_loop`` heartbeat are display and learning only."""
    for path in _decision_files():
        text = path.read_text()
        assert "host_gap" not in text, path
        assert "FROM heartbeat" not in text and "INTO heartbeat" not in text, path


def test_the_guards_own_modules_import_no_decision_module():
    allowed = {"tbot.market_calendar", "tbot.ops.hostclock", "tbot.ops.cadence", "tbot.storage.db"}
    for rel in ("ops/cadence.py", "storage/host_gap.py"):
        tree = ast.parse((SRC / rel).read_text())
        mods = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("tbot"):
                mods.add(node.module)
            elif isinstance(node, ast.Import):
                mods |= {a.name for a in node.names if a.name.startswith("tbot")}
        assert mods <= allowed, (rel, mods - allowed)


def test_the_only_thing_the_application_hands_the_ladder_is_a_status():
    """``CadenceSource.status`` returns a ``Status`` from the monitor's class and takes
    nothing from the clock it is asked with; ``update`` only mirrors display fields."""
    tree = ast.parse((SRC / "ops" / "health.py").read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "CadenceSource")
    methods = {m.name for m in cls.body if isinstance(m, ast.FunctionDef)}
    assert methods == {"status", "update"}, methods


# ----------------------------------------------------------- 3. every profile
def test_the_guard_applies_on_every_profile_including_prod():
    keys = ("cadence_late_factor", "cadence_act_factor", "cadence_asleep_s")
    for key in keys:
        assert key in DEFAULTS
        assert key not in PROD_PINNED and key not in PROD_CEILINGS, (
            f"{key} is pinned on a prod profile: the guard places nothing, so a prod "
            "profile has the same reason to see a lost session")
    paper = load_config(env={})
    prod = load_config(env={"TBOT_PROFILE": "prod"})
    assert paper["profile"] != prod["profile"]
    assert all(paper[k] == prod[k] for k in keys)
    assert thresholds(paper) == thresholds(prod)
