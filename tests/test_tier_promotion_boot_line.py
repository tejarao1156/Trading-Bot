"""TIER-PROMOTION (5 Nov 2026): the boot line names every strategy's tier and the source of
the value that put it there -- the same requirement every other dial in this project (e.g.
`strategy_space_mode`, `_report_strategy_space`) is already held to.
"""
import logging

import tbot.app as app_module
from tbot.config import load_config


def test_the_boot_line_names_every_strategys_tier_and_source(caplog):
    config = load_config(env={})
    with caplog.at_level(logging.INFO, logger="tbot"):
        app_module._report_tier_promotion(config, dict(config), {}, {})
    text = "\n".join(r.message for r in caplog.records if r.name.startswith("tbot"))
    assert "long_term" in text and "paper" in text, text
    assert "opening_drive" in text, text
    for key in app_module.TIER_PROMOTION_BOOT_KEYS:
        assert key in text, f"{key} missing from the boot line: {text}"


def test_the_boot_line_never_raises_on_a_broken_config():
    app_module._report_tier_promotion({}, {}, {}, {})   # no keys at all; must not raise


def test_the_boot_line_reports_a_settings_row_source():
    """A row that moved `opening_drive_mode` off its built-in default must say so, the same
    way `_report_strategy_space` reports a settings row for `strategy_space_mode`.
    """
    built_in = load_config(env={})
    assert built_in["opening_drive_mode"] == "shadow"
    config = {**built_in, "opening_drive_mode": "act"}
    rows = {"opening_drive_mode": "act"}
    caplog_records = []

    class _Handler(logging.Handler):
        def emit(self, record):
            caplog_records.append(record.getMessage())

    logger = logging.getLogger("tbot")
    handler = _Handler()
    old_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        app_module._report_tier_promotion(config, built_in, rows, {})
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)
    text = "\n".join(caplog_records)
    assert "settings row" in text, text
    assert "opening_drive='paper'" in text, text
