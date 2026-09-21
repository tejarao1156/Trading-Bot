"""`/api/protection` said `armed: true`. The broker said nothing at all.

`protective_orders_armed(config)` is read by the engine and published by the
dashboard. The **adapter that actually places the order** takes the switch as a
constructor argument defaulting to `False`, and `protective_orders_enabled=`
appeared in **zero callers anywhere in `src`**. So `WebullBroker.protect()` hit

    if not self._protective_enabled:
        return self._disarmed(coid)

and returned `NONE` -- silently, by design, because the disarmed path logs
nothing. The engine read `NONE`, called `protect()`, got `NONE` back, and
reported::

    NO STANDING SELL for TSLA260925C00402500: the venue answered none to a
    placement under 2ed13b15e320720bb1151ee8980d6f54.

**The venue answered nothing. The venue was never asked.** Measured on the live
process 2026-09-21 09:49-10:07 ET: 18 consecutive cycles, one open position
carrying $86 of the float, no standing sell at the venue, and not one `webull:`
line in the log to say so. The position was closable only by this process, and
by nothing at all if this process stopped -- which is the single failure the
whole protective-order module exists to prevent.

CLAUDE.md: "A component that is built, tested and never called is not a
feature... Trace the call path from the entry point before believing a
subsystem is wired in."
"""
import ast
import inspect
import pathlib

from tbot.broker.webull import WebullBroker, protective_orders_armed

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"


def _constructions(path: pathlib.Path) -> list[ast.Call]:
    """Every `WebullBroker(...)` call in a module."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [n for n in ast.walk(tree)
            if isinstance(n, ast.Call)
            and ((isinstance(n.func, ast.Name) and n.func.id == "WebullBroker")
                 or (isinstance(n.func, ast.Attribute)
                     and n.func.attr == "WebullBroker"))]


def test_the_default_is_off_so_a_caller_that_forgets_places_nothing():
    """Pinning the trap. The default is `False` and the disarmed return is
    silent, so a caller that omits the switch fails closed AND quietly."""
    sig = inspect.signature(WebullBroker.__init__)
    param = sig.parameters["protective_orders_enabled"]
    assert param.default is False, (
        "the default changed; if it is now True the defect is inverted and a "
        "process that never configured protection would start placing sells")


def test_every_live_construction_of_the_broker_is_told_about_the_switch():
    """The defect exactly. A construction that omits it cannot ever protect.

    Scoped to the modules that build a broker for the real loop. A test fixture
    may construct one bare; the application may not.
    """
    offenders = []
    for path in sorted(SRC.rglob("*.py")):
        for call in _constructions(path):
            names = {kw.arg for kw in call.keywords if kw.arg}
            starstar = any(kw.arg is None for kw in call.keywords)
            if "protective_orders_enabled" in names:
                continue
            # `**creds` alone cannot carry it: webull_credentials() builds the
            # endpoint/region/key triple and has never held this key.
            offenders.append(
                f"{path.relative_to(SRC.parent.parent)}:{call.lineno}"
                f"{' (**kwargs only)' if starstar else ''}")
    assert not offenders, (
        "WebullBroker constructed without the standing-sell switch, so "
        "protect() returns NONE without asking the venue: " + ", ".join(offenders))


def test_the_switch_the_dashboard_reads_is_the_one_the_broker_is_given():
    """Two readers of one decision must not be able to disagree.

    `/api/protection` publishes `protective_orders_armed(config)`. If the
    application hands the broker anything else, the page can say `armed: true`
    over a broker that will never place an order -- which is exactly what it
    said for 18 cycles.
    """
    # **At the call site, not anywhere in the file.** A substring search over
    # app.py passes on the import line alone -- found by mutating this very
    # test: replacing the argument with `bool(config.get(...))` left the import
    # standing and the check went green over a broker that could once more
    # disagree with the page.
    tree = ast.parse((SRC / "app.py").read_text(encoding="utf-8"))
    derived = False
    for call in ast.walk(tree):
        if not (isinstance(call, ast.Call) and isinstance(call.func, ast.Name)
                and call.func.id == "_live_broker"):
            continue
        for kw in call.keywords:
            if kw.arg != "protective":
                continue
            assert (isinstance(kw.value, ast.Call)
                    and isinstance(kw.value.func, ast.Name)
                    and kw.value.func.id == "protective_orders_armed"), (
                "the broker's switch is no longer derived from "
                "protective_orders_armed(), the same function /api/protection "
                "publishes, so the page and the broker can drift apart again")
            derived = True
    assert derived, (
        "_live_broker is called without `protective=`, so the adapter takes "
        "its False default and protect() never asks the venue")

    # And the value itself round-trips: armed config -> armed broker.
    for armed in (True, False):
        cfg = {"protective_orders_enabled": armed}
        assert protective_orders_armed(cfg) is armed
        broker = WebullBroker(
            endpoint="api.sandbox.webull.com", region="us", app_key="k",
            app_secret="s", account_id="a",
            protective_orders_enabled=protective_orders_armed(cfg))
        assert broker._protective_enabled is armed, (
            "the broker did not take the arming decision it was handed")
