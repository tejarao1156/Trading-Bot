"""Vendored Kronos model code. See NOTICE.md for source, commit and licence.

Nothing here is imported as ``tbot.research.kronos_vendor.model`` — Kronos's own
``kronos.py`` does ``from model.module import *`` (a top-level, not relative,
import), so a caller must add THIS directory (the one holding ``model/``,
not ``tbot``'s own root) to ``sys.path`` and import plain ``model``. See
``tbot.compute.kronos_forecast.load_predictor``, the only caller.
"""
