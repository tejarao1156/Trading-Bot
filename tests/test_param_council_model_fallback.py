"""A primary (free/cheap) model panel, falling back to a backup panel, once, only
when the primary panel was empty or came back ``AggregateVerdict.INSUFFICIENT_PANEL``
for that one proposal (TRADE-LEARNING-LOOP, 8 Nov 2026, operator's own instruction:
"first try with those free models, then if that doesn't work, go on with the backup
models").

Neither list exists yet -- the operator's own model ids are supplied later -- so
every test here either leaves both env vars unset (proving today's unchanged
default) or sets them by hand to prove the mechanism, never to a real model id.
"""
from __future__ import annotations

import datetime as dt

from _jev_support import build_rig
from _llm_gate_support import MON, et

from tbot.llm.param_council import AggregateVerdict
from tbot.llm.param_council_inputs import ProposedRow
from tbot.llm.quota import QuotaLedger
from tbot.llm.router import DEFAULT_QUOTAS, FreeFirstRouter, ModelSpec
from tbot.llm.shadow import BACKUP_MODELS_ENV, PRIMARY_MODELS_ENV, Shadow

ALPHA = ModelSpec("free/alpha:free", "openrouter")
BETA = ModelSpec("free/beta:free", "openrouter")
GAMMA = ModelSpec("free/gamma:free", "openrouter")


def _router(tmp_path, models):
    ledger = QuotaLedger(tmp_path / "quota.sqlite3", quotas=dict(DEFAULT_QUOTAS))
    return FreeFirstRouter(ledger=ledger, models=list(models))


# ------------------------------------------------------------------- the env reader


def test_configured_models_is_empty_when_the_env_var_is_unset(monkeypatch):
    monkeypatch.delenv(PRIMARY_MODELS_ENV, raising=False)
    assert Shadow._council_configured_models(None, PRIMARY_MODELS_ENV) == ()


def test_configured_models_splits_trims_and_drops_blank_entries(monkeypatch):
    monkeypatch.setenv(PRIMARY_MODELS_ENV, " free/alpha:free, free/beta:free ,,  ")
    assert (Shadow._council_configured_models(None, PRIMARY_MODELS_ENV)
           == ("free/alpha:free", "free/beta:free"))


def test_the_primary_and_backup_env_vars_are_read_independently(monkeypatch):
    monkeypatch.setenv(PRIMARY_MODELS_ENV, "free/alpha:free")
    monkeypatch.setenv(BACKUP_MODELS_ENV, "free/beta:free,free/gamma:free")
    assert Shadow._council_configured_models(None, PRIMARY_MODELS_ENV) == ("free/alpha:free",)
    assert (Shadow._council_configured_models(None, BACKUP_MODELS_ENV)
           == ("free/beta:free", "free/gamma:free"))


# -------------------------------------------------------------------- panel resolution


def test_resolve_panel_with_no_configured_ids_is_todays_unchanged_default(tmp_path):
    router = _router(tmp_path, [ALPHA, BETA, GAMMA])
    now = et(8, 0)
    panel = Shadow._council_resolve_panel(None, router, now, ())
    assert panel == router.candidates(now)[:4]       # COUNCIL_SIZE, unchanged behaviour


def test_resolve_panel_restricts_to_the_configured_ids_in_the_routers_own_order(tmp_path):
    router = _router(tmp_path, [ALPHA, BETA, GAMMA])
    now = et(8, 0)
    # Asked for gamma and alpha, in THAT order; the router's own measured order
    # (unchanged: all three are equally fresh) must still decide, never the
    # operator's own list order.
    panel = Shadow._council_resolve_panel(
        None, router, now, ("free/gamma:free", "free/alpha:free"))
    ranked_ids = [m.model_id for m in router.candidates(now)]
    expected = [m for m in router.candidates(now)
               if m.model_id in {"free/gamma:free", "free/alpha:free"}]
    assert panel == expected
    assert [m.model_id for m in panel] == [i for i in ranked_ids
                                           if i in {"free/gamma:free", "free/alpha:free"}]


def test_resolve_panel_silently_drops_a_configured_id_the_catalogue_does_not_know(tmp_path):
    router = _router(tmp_path, [ALPHA])
    now = et(8, 0)
    panel = Shadow._council_resolve_panel(
        None, router, now, ("free/alpha:free", "free/not-a-real-model:free"))
    assert [m.model_id for m in panel] == ["free/alpha:free"]


def test_resolve_panel_is_empty_when_none_of_the_configured_ids_are_usable(tmp_path):
    router = _router(tmp_path, [ALPHA])
    now = et(8, 0)
    assert Shadow._council_resolve_panel(None, router, now, ("free/ghost:free",)) == []


# ------------------------------------------------------------------- the fallback itself


def _row(now: dt.datetime) -> ProposedRow:
    return ProposedRow(strategy="opening_drive", key="opening_drive_move_threshold",
                       current_value=0.01, proposed_value=0.012, proposed_at=now)


def test_the_backup_panel_is_never_asked_when_the_primary_panel_was_sufficient(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    asked: list[str] = []

    def fake_post(self, model, prompt, row, day):
        asked.append(model.model_id)
        return 200, '{"verdict":"NO_OBJECTION","category":"NONE","severity":"NONE"}'

    monkeypatch.setattr(Shadow, "_post_council", fake_post)
    primary = [ALPHA, BETA]           # 2 models: meets MIN_PANEL_ANSWERED on its own
    backup = [GAMMA]
    entry = rig.shadow._review_one(primary, backup, _row(rig.clock.now), rig.clock.now, MON)

    assert asked == ["free/alpha:free", "free/beta:free"]   # backup never touched
    assert entry["verdict"] == AggregateVerdict.NO_OBJECTION.value
    assert entry["panel_asked"] == 2


def test_the_backup_panel_is_asked_once_when_the_primary_panel_is_insufficient(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    asked: list[str] = []

    def fake_post(self, model, prompt, row, day):
        asked.append(model.model_id)
        if model.model_id == "free/alpha:free":
            return 0, ""                                  # primary: did not answer at all
        return 200, '{"verdict":"NO_OBJECTION","category":"NONE","severity":"NONE"}'

    monkeypatch.setattr(Shadow, "_post_council", fake_post)
    primary = [ALPHA]                 # 1 model, 0 answers: INSUFFICIENT_PANEL
    backup = [BETA, GAMMA]             # 2 models, both answer: a real panel
    entry = rig.shadow._review_one(primary, backup, _row(rig.clock.now), rig.clock.now, MON)

    assert asked == ["free/alpha:free", "free/beta:free", "free/gamma:free"]
    assert entry["verdict"] == AggregateVerdict.NO_OBJECTION.value
    assert entry["panel_asked"] == 2           # the backup panel's own size, not the primary's


def test_an_insufficient_backup_panel_still_reports_insufficient_panel(
        tmp_path, monkeypatch):
    """The backup is a second try, not a guaranteed rescue: if it is ALSO too
    thin, the board must say so honestly, never silently keep the primary's
    (also insufficient) attempt instead."""
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    monkeypatch.setattr(Shadow, "_post_council", lambda self, m, p, r, d: (0, ""))

    primary = [ALPHA]
    backup = [BETA]
    entry = rig.shadow._review_one(primary, backup, _row(rig.clock.now), rig.clock.now, MON)

    assert entry["verdict"] == AggregateVerdict.INSUFFICIENT_PANEL.value
    assert entry["panel_asked"] == 1
    assert entry["panel_answered"] == 0


def test_an_empty_primary_panel_with_no_backup_configured_is_insufficient_panel(
        tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, now=et(8, 0))
    calls = {"n": 0}
    monkeypatch.setattr(Shadow, "_post_council",
                        lambda self, m, p, r, d: calls.__setitem__("n", calls["n"] + 1)
                        or (200, '{"verdict":"NO_OBJECTION","category":"NONE","severity":"NONE"}'))

    entry = rig.shadow._review_one([], [], _row(rig.clock.now), rig.clock.now, MON)

    assert calls["n"] == 0                      # nothing to ask on either side
    assert entry["verdict"] == AggregateVerdict.INSUFFICIENT_PANEL.value
    assert entry["panel_asked"] == 0
