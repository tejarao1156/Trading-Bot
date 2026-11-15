"""CONFIDENCE-REFUSAL-DEFAULTS (10 Nov 2026), named after the mistake: the confidence-refusal
recorder's two dials were read by the code but were not in ``config.DEFAULTS``.

``tbot.learning.shadow.record_confidence_refusal`` reads ``shadow_confidence_refusal_enabled``
and ``shadow_confidence_refusal_max_rows_per_day`` with built-in fallbacks (True, 100). With no
``DEFAULTS`` entry, ``ENV_OVERRIDES`` had no ``TBOT_*`` line for either (it is built from
``DEFAULTS``), and the settings table refused a row for either as an unknown key -- so the
documented rollback ("set it to false, then restart") could not be done by any door.
"""
from __future__ import annotations

import datetime as dt
from types import SimpleNamespace

from tbot.config import DEFAULTS, ENV_OVERRIDES, load_config
from tbot.data.chain import OptionQuote
from tbot.learning import shadow as shadow_loop
from tbot.market_calendar import ET
from tbot.storage import shadow as shadow_db
from tbot.storage.config_table import validate_overlay
from tbot.storage.db import connect, migrate

ENABLED = shadow_loop.CONFIDENCE_REFUSAL_ENABLED_KEY
CEILING = shadow_loop.CONFIDENCE_REFUSAL_DAILY_CEILING_KEY
AT = dt.datetime(2026, 11, 9, 10, 0, tzinfo=ET)


def _batch(i: int):
    quote = OptionQuote(
        occ_symbol=f"TSLA261113C00{400000 + 1000 * i:06d}", root="TSLA",
        expiry=dt.date(2026, 11, 13), right="C", strike=400.0 + i, bid=1.0, ask=1.1,
        bid_size=10.0, ask_size=10.0, last=1.05, volume=321.0, open_interest=4567.0,
        iv=0.5, delta=0.4, gamma=0.02, theta=-0.05, vega=0.1)
    return shadow_loop.stage_confidence_refusal(
        quote, price_of=lambda q: SimpleNamespace(price=1.05),
        cycle_at=AT + dt.timedelta(minutes=i), confidence=0.4, act_threshold=0.55,
        earned_reason="unproven", drive_meta={}, spot=400.0, spot_source="t")


def _written(tmp_path, config, n: int) -> int:
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    try:
        for i in range(n):
            shadow_loop.record_confidence_refusal(conn, _batch(i), config=config)
        return shadow_db.count_signal_rows(conn, shadow_db.CONFIDENCE_REFUSAL_SIGNAL,
                                           AT.date())
    finally:
        conn.close()


def test_the_confidence_refusal_dials_were_not_in_defaults():
    """Both keys exist, at the values the recorder already ran with, so nothing moves."""
    assert DEFAULTS[ENABLED] is True
    assert DEFAULTS[CEILING] == shadow_loop.CONFIDENCE_REFUSAL_DEFAULT_DAILY_CEILING == 100
    assert type(DEFAULTS[CEILING]) is int


def test_a_tbot_line_now_reaches_both_dials():
    assert ENV_OVERRIDES["TBOT_SHADOW_CONFIDENCE_REFUSAL_ENABLED"] == ENABLED
    assert ENV_OVERRIDES["TBOT_SHADOW_CONFIDENCE_REFUSAL_MAX_ROWS_PER_DAY"] == CEILING
    cfg = load_config(env={"TBOT_SHADOW_CONFIDENCE_REFUSAL_ENABLED": "false",
                           "TBOT_SHADOW_CONFIDENCE_REFUSAL_MAX_ROWS_PER_DAY": "3"})
    assert cfg[ENABLED] is False and cfg[CEILING] == 3
    plain = load_config(env={})
    assert plain[ENABLED] is True and plain[CEILING] == 100


def test_a_settings_row_for_either_dial_is_accepted_not_refused_as_unknown():
    accepted, complaints = validate_overlay({ENABLED: False, CEILING: 7}, dict(DEFAULTS))
    assert accepted == {ENABLED: False, CEILING: 7}, complaints


def test_the_recorder_obeys_the_dials_as_the_loader_reads_them(tmp_path):
    """Read correctly means obeyed: the ceiling from a TBOT_* line stops the 4th row, and the
    switch off writes none."""
    capped = load_config(env={"TBOT_SHADOW_CONFIDENCE_REFUSAL_MAX_ROWS_PER_DAY": "3"})
    assert _written(tmp_path / "a", capped, 5) == 3
    off = load_config(env={"TBOT_SHADOW_CONFIDENCE_REFUSAL_ENABLED": "false"})
    assert _written(tmp_path / "b", off, 5) == 0
