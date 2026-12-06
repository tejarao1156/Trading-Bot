"""The order-path scan of ``tests/_order_scan_support.py`` must be able to say no (moved from the deleted probe test, S1, 26 Nov 2026)."""
from __future__ import annotations

from tests._order_scan_support import order_capability_findings


def test_the_order_scan_could_pass_on_a_script_that_reaches_an_order_client(tmp_path):
    """The scanner must be able to say no. Build a fake tree where the
    probe's reader imports the broker, and a script that spells a trade call."""
    src = tmp_path / "src" / "tbot"
    (src / "data").mkdir(parents=True)
    (src / "broker").mkdir()
    for pkg in (src, src / "data", src / "broker"):
        (pkg / "__init__.py").write_text("")
    (src / "broker" / "webull.py").write_text("class WebullBroker:\n    def submit(self): ...\n")
    (src / "data" / "reader.py").write_text("from tbot.broker.webull import WebullBroker\n")
    script = tmp_path / "s.py"
    script.write_text("from tbot.data.reader import x\n")
    found = order_capability_findings(script, tmp_path / "src")
    assert any("reaches tbot.broker" in f for f in found), found
    script.write_text("from webull.trade.trade_client import TradeClient\n")
    found = order_capability_findings(script, tmp_path / "src")
    assert any("TradeClient" in f for f in found), found
    script.write_text('URL = "/openapi/trade/order/place"\n')
    assert order_capability_findings(script, tmp_path / "src")
    script.write_text("def cancel_order():\n    pass\n")
    assert order_capability_findings(script, tmp_path / "src")
