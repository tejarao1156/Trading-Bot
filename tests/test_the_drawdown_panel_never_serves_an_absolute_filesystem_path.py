"""``/api/drawdown`` served the absolute path of both latch files.

``"path": str(getattr(halt, "path", ""))`` sat in the drawdown block and again
in the consecutive-losing-days block, so an unauthenticated page behind a public
tunnel answered with ``/Users/<account name>/.trading-bot/...``. Nothing reads
the field (``index.html`` draws neither), and every sibling reader that reports a
file serves ``path.name``. The same path was also inside ``reason`` when the
latch file could not be read: ``DrawdownHalt._stored_record`` writes "the %s file
at <path> could not be read" into the record's reason, which the panel serves
verbatim, and which is exactly the case an operator is looking at the panel for.
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from tbot.config import load_config
from tbot.ops.health import SourceRegistry
from tbot.risk.drawdown import DrawdownHalt
from tbot.risk.losing_streak import ConsecutiveLossHalt
from tbot.risk.portfolio import Portfolio
from tbot.web.api import DashboardState, create_app

DD_FILE = "drawdown_halt_for_the_test.json"
STREAK_FILE = "consecutive_loss_halt_for_the_test.json"


def _body(tmp_path) -> tuple[dict, str]:
    state = DashboardState(
        config={**load_config(env={}), "capital": 1000.0},
        portfolio=Portfolio(starting_cash=1000.0), registry=SourceRegistry(),
        snapshot=None)
    state.drawdown_halt = DrawdownHalt(tmp_path / DD_FILE)
    state.consecutive_loss_halt = ConsecutiveLossHalt(tmp_path / STREAK_FILE)
    response = TestClient(create_app(state)).get("/api/drawdown")
    assert response.status_code == 200
    return response.json(), response.text


def test_the_drawdown_panel_never_serves_an_absolute_filesystem_path(tmp_path):
    body, text = _body(tmp_path)

    assert str(tmp_path) not in text, "an absolute path reached the page"
    assert "/private/" not in text and "/Users/" not in text
    # The file is still named, as the sibling readers name theirs.
    assert body["path"] == DD_FILE
    assert body["consecutive_losses"]["path"] == STREAK_FILE


def test_an_unreadable_latch_file_is_named_without_its_absolute_path(tmp_path):
    """The halt stands (an unreadable latch is never an absent one), and the
    reason an operator reads still says which file, but not where it lives."""
    (tmp_path / DD_FILE).write_text("{ this is not json")
    (tmp_path / STREAK_FILE).write_text("[1, 2, 3]")

    body, text = _body(tmp_path)

    assert body["armed"] is True, "an unreadable halt is treated as standing"
    assert body["consecutive_losses"]["armed"] is True
    assert str(tmp_path) not in text, "the reason carried the latch file's path"
    assert DD_FILE in body["reason"]
    assert STREAK_FILE in body["consecutive_losses"]["reason"]
    assert "could not be read" in body["reason"], "and the sentence is still whole"
