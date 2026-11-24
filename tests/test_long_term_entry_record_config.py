"""The switch ``long_term_entry_record_enabled`` (LONG-TERM-ENTRY-RECORD, 24 Nov 2026): default, rollback row and
what the settings table accepts. Every test is named after the mistake it prevents.

Ships ON (record only). NOT pinned to paper in code, said plainly: the record only describes, and ``long_term`` itself is
held off on a prod profile by ``LONG_TERM_PINNED``. The way back is one row to SET, and ``standing_rollback_rows`` keeps it
through a bare ``config_sync --apply``. A plain boolean: no ``BOUNDS`` entry, no ``FORMATS`` entry.
"""
from __future__ import annotations

import os

import pytest

from tbot.config import (
    DEFAULTS,
    LONG_TERM_ENTRY_RECORD_ROLLBACK,
    LONG_TERM_PINNED,
    PROD_PINNED,
    ConfigError,
    load_config,
    standing_rollback_rows,
)
from tbot.storage.config_table import BOUNDS, FORMATS, validate_overlay

KEY = "long_term_entry_record_enabled"


@pytest.fixture(autouse=True)
def _no_tbot_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("TBOT_"):
            monkeypatch.delenv(name)


def test_the_entry_record_ships_on_and_has_no_pin():
    assert DEFAULTS[KEY] is True and load_config(env={})[KEY] is True
    assert LONG_TERM_ENTRY_RECORD_ROLLBACK == {KEY: False}
    assert KEY not in PROD_PINNED and KEY not in LONG_TERM_PINNED, "no pin: it only describes"


def test_the_entry_record_switch_was_not_a_rollback_row():
    """A bare ``config_sync --apply`` deletes a row that equals nothing in the code; the rollback row must be kept."""
    assert KEY in standing_rollback_rows(DEFAULTS, {KEY: False})


@pytest.mark.parametrize("row", [0, "false", None, True])
def test_a_row_that_is_not_the_entry_record_rollback_value_did_not_fool_the_rollback_check(row):
    assert KEY not in standing_rollback_rows(DEFAULTS, {KEY: row})


def test_the_environment_switched_the_entry_record_off():
    assert load_config(env={"TBOT_LONG_TERM_ENTRY_RECORD_ENABLED": "false"})[KEY] is False
    with pytest.raises(ConfigError, match="not a boolean"):
        load_config(env={"TBOT_LONG_TERM_ENTRY_RECORD_ENABLED": "nonsense"})


def test_the_settings_table_accepted_an_entry_record_row_the_reader_could_not_use():
    config = load_config(env={})
    assert KEY not in BOUNDS and KEY not in FORMATS
    for good in (True, False):
        accepted, complaints = validate_overlay({KEY: good}, dict(config))
        assert accepted == {KEY: good} and not complaints, (good, complaints)
    for bad in ("false", 0, 1, None, 0.5):
        accepted, _ = validate_overlay({KEY: bad}, dict(config))
        assert KEY not in accepted, bad


def test_the_entry_record_switch_text_was_not_simple_technical_english():
    """The page's text for the switch: short sentences, no semicolon, and it names only settings that exist."""
    import re

    from tbot.web.api import _SWITCH_WHAT

    text = _SWITCH_WHAT[KEY]
    assert ";" not in text and "—" not in text
    for sentence in re.split(r"(?<=\.)\s+(?=[A-Z])", text.strip()):
        limit = 20 if sentence.startswith("To ") else 25
        assert len(sentence.split()) <= limit, (len(sentence.split()), sentence)
    for word in re.findall(r"\b[a-z]+(?:_[a-z0-9]+){2,}\b", text):
        assert word in DEFAULTS, f"the text names {word}, which is not a setting"
