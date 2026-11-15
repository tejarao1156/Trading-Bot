"""SHADOW-AUTO-PROMOTE's own boot line (10 Nov 2026): every other tunable in this project
gets a boot-time line naming its value and source (e.g. `manual_close_enabled`,
`_report_manual_close`) -- `shadow_auto_promotion_enabled` did not, found by this session's
own Opus end-to-end integration audit. Mirrors `tests/test_manual_close_boot_line.py`'s
own pattern exactly.
"""
import logging

import tbot.app as app_module
from tbot.config import load_config


def test_the_boot_line_names_the_switch_and_its_source(caplog):
    config = load_config(env={})
    with caplog.at_level(logging.INFO, logger="tbot"):
        app_module._report_shadow_auto_promotion(config, dict(config), {}, {})
    text = "\n".join(r.message for r in caplog.records if r.name.startswith("tbot"))
    assert "shadow_auto_promotion_enabled" in text, text
    assert "long_term" in text, text


def test_the_boot_line_never_raises_on_a_broken_config():
    app_module._report_shadow_auto_promotion({}, {}, {}, {})   # no keys at all; must not raise


def test_the_on_and_off_lines_say_different_things():
    built_in = load_config(env={})
    assert built_in["shadow_auto_promotion_enabled"] is True

    on_records: list[str] = []

    class _OnHandler(logging.Handler):
        def emit(self, record):
            on_records.append(record.getMessage())

    logger = logging.getLogger("tbot")
    handler = _OnHandler()
    old_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        app_module._report_shadow_auto_promotion(built_in, built_in, {}, {})
    finally:
        logger.removeHandler(handler)
    on_text = "\n".join(on_records)

    off_config = {**built_in, "shadow_auto_promotion_enabled": False}
    off_records: list[str] = []

    class _OffHandler(logging.Handler):
        def emit(self, record):
            off_records.append(record.getMessage())

    handler2 = _OffHandler()
    logger.addHandler(handler2)
    try:
        app_module._report_shadow_auto_promotion(off_config, built_in, {}, {})
    finally:
        logger.removeHandler(handler2)
        logger.setLevel(old_level)
    off_text = "\n".join(off_records)
    assert "ON." in on_text, on_text
    assert "OFF." in off_text, off_text
    assert "auto-applied" in off_text, off_text


def test_the_boot_line_reports_a_settings_row_source():
    built_in = load_config(env={})
    assert built_in["shadow_auto_promotion_enabled"] is True
    config = {**built_in, "shadow_auto_promotion_enabled": False}
    rows = {"shadow_auto_promotion_enabled": False}
    records: list[str] = []

    class _Handler(logging.Handler):
        def emit(self, record):
            records.append(record.getMessage())

    logger = logging.getLogger("tbot")
    handler = _Handler()
    old_level = logger.level
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    try:
        app_module._report_shadow_auto_promotion(config, built_in, rows, {})
    finally:
        logger.removeHandler(handler)
        logger.setLevel(old_level)
    text = "\n".join(records)
    assert "settings row" in text, text
    assert "shadow_auto_promotion_enabled=False" in text, text
