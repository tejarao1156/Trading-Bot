"""Build group DATA-HOUSEKEEPING, item 4 / N1 (G-V1-FOLLOW): one spelling of "which real
venues has this ledger recorded a fill at".

``tbot.risk.portfolio.real_venues_named`` says it is "the exact semantics of
``app._venues_of`` -- one spelling of 'has this ledger ever recorded a fill at a real
venue'". It was true only because a test pinned two copies equal
(``test_the_two_answers_to_is_this_a_real_desk_disagreed``). The G-V1 verifier found the
design asked for ONE function: ``_venues_of`` still carried its own loop over
``venue_parts``, ``SIMULATED_VENUES`` and ``VENUE_UNKNOWN``. A second spelling is how a sixth
simulated-venue name gets added to one and not the other.

``_venues_of`` now calls ``real_venues_named`` and nothing else. Behaviour is identical.
"""
from __future__ import annotations

import ast
import inspect
from types import SimpleNamespace

import pytest

import tbot.app as tbot_app
from tbot.app import _venues_of
from tbot.risk.portfolio import real_venues_named


def _rows(*venues):
    """``load_fills`` rows: ``(order_id, key, fill)``."""
    return [(f"o{i}", f"k{i}", SimpleNamespace(venue=v)) for i, v in enumerate(venues)]


def _body_names(func) -> set[str]:
    tree = ast.parse(inspect.getsource(func).lstrip())
    return ({n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
            | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)})


def test_app_spelled_the_real_desk_rule_a_second_time_in_venues_of():
    """Read from source: ``_venues_of`` calls the one rule and names none of its parts."""
    names = _body_names(_venues_of)

    assert "real_venues_named" in names
    assert not names & {"venue_parts", "SIMULATED_VENUES", "VENUE_UNKNOWN"}, (
        "app._venues_of spells the real-desk rule itself again: "
        f"{sorted(names & {'venue_parts', 'SIMULATED_VENUES', 'VENUE_UNKNOWN'})}")


def test_venues_of_answered_for_itself_and_not_through_the_one_rule(monkeypatch):
    """Behaviour, not spelling: replace the one rule and ``_venues_of`` follows it, handed
    the fills' venue labels in ledger order (a missing label as ``None``)."""
    handed: list = []

    def fake(venues):
        handed.append(list(venues))
        return ("whatever-the-one-rule-says",)

    monkeypatch.setattr(tbot_app, "real_venues_named", fake)

    got = _venues_of(_rows("simulator", "webull", None))

    assert got == ("whatever-the-one-rule-says",)
    assert handed == [["simulator", "webull", None]]


@pytest.mark.parametrize("venues, expected", [
    ((), ()),
    (("simulator",), ()),
    (("paper_sim", "backtest", "lab", "simulator", "unknown", None, ""), ()),
    (("webull",), ("webull",)),
    (("simulator", "webull", "webull"), ("webull",)),
    (("simulator+webull",), ("webull",)),
    (("simulator->webull",), ("webull",)),
    (("Webull", "IBKR", "webull"), ("webull", "ibkr")),
    (("unknown", "webull+unknown"), ("webull",)),
])
def test_venues_of_changed_what_it_answered_when_it_stopped_spelling_the_rule(venues, expected):
    """Identical to what it answered before, and to the one rule, on every label shape the
    ledger holds (compound labels, case, the simulated names, the unknown marker)."""
    rows = _rows(*venues)

    assert _venues_of(rows) == expected
    assert real_venues_named(venues) == expected
