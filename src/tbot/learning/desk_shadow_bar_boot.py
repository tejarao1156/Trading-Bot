"""The boot line for the signal desk's what-if rows (DESK-SHADOW-BAR, 18 Nov 2026).

Every switch in this project says, at every boot, what it is set to and where the value came from
(a default, a settings row, or the environment), and says so when a prod profile overruled what
was asked. This module does that for ``signal_desk_shadow_bar_enabled`` and its bar
``signal_desk_shadow_act_threshold``: on paper the desk, a SHADOW strategy that can never act at
the shared bar, records a what-if row for each view whose actable reading is at or over the shadow
bar and under the shared one. The line names the shared bar and the chart cap and says the cap is
unchanged, and that the rows are recorded, never ordered.

The report is a function of its arguments and the log. It reads no file and writes nothing.

WRITER / CYCLE: none; it writes a log line. READER / VISIBLE: the operator, in the boot log, once
per start. CALLER: ``app.build`` calls it after ``report_earnings_blackout``
(``tests/test_the_boot_never_reported_the_desk_shadow_bar.py`` fails the build if it does not).
"""
from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

from tbot.compute.conviction import CHART_CAP_WHEN_LIVE, effective_chart_cap
from tbot.compute.decision import ACT_THRESHOLD
from tbot.learning.shadow import (
    DESK_SHADOW_BAR_KEY,
    DESK_SHADOW_DAILY_CEILING_KEY,
    DESK_SHADOW_ENABLED_KEY,
    desk_shadow_bar,
)
from tbot.storage.config_sync import value_sources

log = logging.getLogger(__name__)

__all__ = ["report_desk_shadow_bar"]


def _source(key: str, config: Mapping[str, Any], built_in: Mapping[str, Any],
            rows: Mapping[str, Any], env: Mapping[str, str] | None, source: str) -> str:
    """Where ``key``'s value came from, and what the profile did to it if it changed it."""
    source = str(source)
    asked = built_in.get(key)
    if source.startswith("settings row"):
        asked = rows[key]
    elif source == "environment":
        raw = (env or {}).get(f"TBOT_{key.upper()}")
        asked = str(raw).strip().lower() in ("1", "true", "yes", "on")
    if key in config and asked is not None and config[key] != asked:
        return (f"{source}, asked {asked!r}, pinned to {config[key]!r} "
                f"by the {config.get('profile', '?')} profile")
    return source


def _levels(config: Mapping[str, Any]) -> tuple[float, float]:
    """``(shared_bar, chart_cap)`` the way ``tbot.app.decision_levels`` reads them. Read here only
    to be SAID at boot; nothing in this module sets either."""
    learning = bool(config.get("learning_mode", True))
    shared = float(config.get("learning_act_threshold", 0.44)) if learning else ACT_THRESHOLD
    cap = effective_chart_cap(
        act_threshold=shared, live_money=not bool(config.get("dry_run", True)),
        configured=float(config.get("chart_cap", CHART_CAP_WHEN_LIVE)))
    return shared, cap


def report_desk_shadow_bar(config: Mapping[str, Any], built_in: Mapping[str, Any],
                           rows: Mapping[str, Any],
                           env: Mapping[str, str] | None) -> list[str]:
    """Log, at INFO, one line: the switch's value and source, the bar, and what the rows are.

    ``config`` is the configuration the bot runs with (after the settings table and the profile);
    ``built_in`` is the configuration before the table; ``rows`` is the settings table as read;
    ``env`` is the environment the bot booted with. Returns the lines it logged, so a test can
    read them. Never raises: this runs in ``build``, and a broken report must not stop the bot
    (it logs the failure and returns an empty list).
    """
    try:
        sources = value_sources((DESK_SHADOW_ENABLED_KEY, DESK_SHADOW_BAR_KEY), built_in, rows,
                                env=env)
        on_source = _source(DESK_SHADOW_ENABLED_KEY, config, built_in, rows, env,
                            sources[DESK_SHADOW_ENABLED_KEY])
        bar_source = _source(DESK_SHADOW_BAR_KEY, config, built_in, rows, env,
                             sources[DESK_SHADOW_BAR_KEY])
        shared, cap = _levels(config)
        bar = desk_shadow_bar(config, shared)
        values = (f"Values and sources: {DESK_SHADOW_ENABLED_KEY}="
                  f"{config.get(DESK_SHADOW_ENABLED_KEY)!r} [{on_source}], "
                  f"{DESK_SHADOW_BAR_KEY}={config.get(DESK_SHADOW_BAR_KEY)!r} [{bar_source}], "
                  f"{DESK_SHADOW_DAILY_CEILING_KEY}="
                  f"{config.get(DESK_SHADOW_DAILY_CEILING_KEY)!r}")
        if bar is not None:
            line = (f"desk_shadow_bar ON. The signal desk, a shadow strategy, records a what-if "
                    f"row (signal <tag>_below_bar) for each view whose actable reading is at or "
                    f"over {bar:.2f} (a bar on the contract score) and under the shared acting "
                    f"bar {shared:.2f}, graded after the hold. The shared bar is unchanged and the "
                    f"chart cap is unchanged at {cap:.3f}. The rows are recorded, never ordered: "
                    f"nothing is sent to a venue, and they never count as the desk's own record. A prod "
                    f"profile keeps this off. To stop it, set {DESK_SHADOW_ENABLED_KEY} to false "
                    f"and restart. {values}")
        else:
            line = (f"desk_shadow_bar OFF. The signal desk records no what-if rows under the "
                    f"shared acting bar {shared:.2f} (it is off, or this is not a paper profile, "
                    f"or its bar is not under the shared bar). The chart cap is unchanged at "
                    f"{cap:.3f}. A prod profile keeps this off. To start it on paper, set "
                    f"{DESK_SHADOW_ENABLED_KEY} to true and restart. {values}")
        log.info("%s", line)
        return [line]
    except Exception:
        log.exception("could not report the desk what-if bar; trading is unaffected")
        return []
