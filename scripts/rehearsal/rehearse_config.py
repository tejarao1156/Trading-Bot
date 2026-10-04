"""The live configuration, composed the way ``app.build()`` composes it, from a COPY of the settings cache.

Real functions: ``tbot.config.load_config``, ``tbot.storage.config_table.ConfigTable.load`` (cache branch,
no mirror), ``tbot.storage.config_sync.apply_overlay`` and the clamp ``build()`` applies. Reads no ``.env``
and no credential, and never ``os.environ``: the environment handed to ``load_config`` is the three
``TBOT_`` variables the launchd plist sets (their names are in code below, their values are not secret),
which is the whole of what the plist contributes.
"""
from __future__ import annotations

import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "src"))

from tbot.config import load_config
from tbot.storage.config_sync import apply_overlay
from tbot.storage.config_table import ConfigTable

PLIST_ENV = {
    "TBOT_ALLOW_WEBULL": "1",
    "TBOT_DATA_DIR": str(pathlib.Path.home() / ".trading-bot"),
    "TBOT_DRY_RUN": "false",
}


def live_config(cache, env=None):
    """``(cfg, base, overlay, complaints)`` for the settings-cache COPY at ``cache`` (a path)."""
    env = dict(PLIST_ENV if env is None else env)
    base = load_config(env)
    table = ConfigTable(mirror=None, cache_path=pathlib.Path(cache))
    overlay = table.load(base)
    cfg = apply_overlay(base, overlay, env=env)
    from tbot.app import WEBULL_ENTRY_MAX_AGE_S

    cfg["max_chain_staleness_s"] = min(cfg["max_chain_staleness_s"], WEBULL_ENTRY_MAX_AGE_S)
    cfg["exit_arms_enabled"] = bool(cfg["exit_arms_shadow_enabled"])
    return cfg, base, overlay, table.complaints
