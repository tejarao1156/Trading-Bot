"""Night build 20-21 Nov 2026, group G1 PAGE: texts the API serves that said something false.

Each test reads the served payload (TestClient) and, where a page reader is involved, draws it
with the served script (tests/page_harness.py).
"""
import datetime as dt

from fastapi.testclient import TestClient

from tbot.paper_trading.web import long_term_view
from tbot.web.api import STRATEGY_BUILT_OFF, STRATEGY_LIVE, DashboardState, create_app
from tests.page_harness import js, run_page


def _client(cfg, **extra):
    st = DashboardState(config=cfg)
    for key, value in extra.items():
        setattr(st, key, value)
    return TestClient(create_app(st))


def _catalogue(cfg, **extra):
    body = _client(cfg, **extra).get("/api/strategy_status").json()
    assert body["available"] is True, body
    return {r["name"]: r for r in body["features"]}


# ------------------------------------------------------------------ UI-N7
def test_the_feature_catalogue_called_a_shadow_strategy_live():
    """opening_drive and macd_rsi run in shadow mode (`*_mode` "shadow"): they record graded
    what-ifs and place no order. The catalogue read only `*_enabled` and drew both as LIVE."""
    rows = _catalogue({"opening_drive_enabled": True, "opening_drive_mode": "shadow",
                       "macd_rsi_enabled": True, "macd_rsi_mode": "shadow"})
    for name, mode_key in (("opening_drive", "opening_drive_mode"), ("macd_rsi", "macd_rsi_mode")):
        assert rows[name]["status"] == STRATEGY_BUILT_OFF, rows[name]
        assert "shadow" in rows[name]["evidence"] and mode_key in rows[name]["evidence"]
        assert "no order" in rows[name]["evidence"]
    acting = _catalogue({"opening_drive_enabled": True, "opening_drive_mode": "act",
                         "macd_rsi_enabled": True, "macd_rsi_mode": "act"})
    assert acting["opening_drive"]["status"] == STRATEGY_LIVE
    assert acting["macd_rsi"]["status"] == STRATEGY_LIVE
    # A mode the page cannot read is never read as acting (tier_from_mode: only "act" is paper).
    odd = _catalogue({"opening_drive_enabled": True, "opening_drive_mode": "typo"})
    assert odd["opening_drive"]["status"] == STRATEGY_BUILT_OFF


def test_the_feature_catalogue_called_a_same_day_lot_a_multi_week_hold():
    on = _catalogue({"long_term_enabled": True, "long_term_same_day_only": True},
                    long_term_log=object())["long_term"]
    assert "2 to 4+ weeks" not in on["description"]
    assert "same day" in on["description"]
    off = _catalogue({"long_term_enabled": True, "long_term_same_day_only": False},
                     long_term_log=object())["long_term"]
    assert "weeks" in off["description"] and "same day" not in off["description"]
    # A lot with a long_term_mode that is not "act" is not live either.
    shadow = _catalogue({"long_term_enabled": True, "long_term_mode": "shadow"},
                        long_term_log=object())["long_term"]
    assert shadow["status"] == STRATEGY_BUILT_OFF


def test_the_long_term_caption_served_no_word_on_the_same_day_rule():
    now = dt.datetime(2026, 11, 20, 12, 0, tzinfo=dt.UTC)
    assert long_term_view.payload({"long_term_same_day_only": True}, None, None, now)[
        "same_day_only"] is True
    assert long_term_view.payload({"long_term_same_day_only": False}, None, None, now)[
        "same_day_only"] is False
    assert long_term_view.payload({}, None, None, now)["same_day_only"] is None, \
        "an unread rule was served as a definite answer"


def test_the_long_term_caption_called_a_same_day_lot_multi_week(tmp_path):
    served = {"available": True, "enabled": True, "n_open": 0, "n_closed_trades": 29,
              "label": "x", "paper_experiment": "PAPER EXPERIMENT. UNPROVEN at this (multi-week) horizon.",
              "same_day_only": True}
    out = run_page(f"""
renderLongTerm({js(served)});
const on=__els['longterm-cap'].textContent;
renderLongTerm({js({**served, "same_day_only": False})});
const off=__els['longterm-cap'].textContent;
renderLongTerm({js({**served, "same_day_only": None})});
__out={{on, off, unknown: __els['longterm-cap'].textContent}};
""", tmp_path=tmp_path)
    assert "sold the day it is bought" in out["on"] and "multi-week" in out["on"]
    assert "sold the day it is bought" not in out["off"]
    assert "sold the day it is bought" not in out["unknown"]


# ------------------------------------------------------------------ UI-N8
def _switch_what(cfg, name="macd_rsi_enabled"):
    body = _client(cfg).get("/api/switches").json()
    assert body["available"] is True, body
    return {r["name"]: r for r in body["rows"]}[name]["what"]


def test_the_switch_text_named_a_cap_the_row_no_longer_holds():
    """The MACD/RSI switch text typed in "09:35 to 15:00 ET", "(10) entries each day", "macd_rsi_min_dte
    (5)", a $30 target and "the Tesla report of 21 Oct 2026". The running rows held 15 entries, a
    window to 15:55 and a different day. The text is built from the running configuration now."""
    cfg = {"macd_rsi_enabled": True, "macd_rsi_mode": "shadow",
           "macd_rsi_first_signal_min": 5.0, "macd_rsi_last_signal_min": 385.0,
           "macd_rsi_max_fires_per_day": 15, "macd_rsi_min_dte": 7,
           "macd_rsi_take_profit_dollars": 35.0, "earnings_blackout_mode": "full"}
    text = _switch_what(cfg)
    assert "From 09:35 to 15:55 ET" in text
    assert "macd_rsi_max_fires_per_day (15)" in text
    assert "macd_rsi_min_dte (7)" in text
    assert "$35" in text
    for stale in ("(10) entries", "09:35 to 15:00", "21 Oct 2026", "(5) calendar", "default target is $30"):
        assert stale not in text, f"the text still says {stale!r}"
    assert "SHADOW" in text and "no order" in text, "a shadow strategy was described as trading"
    assert "earnings_blackout_mode is full" in text
    acting = _switch_what({**cfg, "macd_rsi_mode": "act", "earnings_blackout_mode": "same_day"})
    assert "paper money" in acting and "SHADOW" not in acting
    assert "earnings_blackout_mode is same_day" in acting


def test_the_switch_text_survived_an_unreadable_dial():
    """A dial that is not a number is "unreadable" in the text, never a made-up 0 or 15:00."""
    text = _switch_what({"macd_rsi_enabled": True, "macd_rsi_last_signal_min": "soon",
                         "macd_rsi_max_fires_per_day": None})
    assert "unreadable" in text
    assert "15:00" not in text


def test_the_built_switch_text_was_not_simple_technical_english():
    """The text filled from the configuration keeps the sentence limits of the template (ASD-STE100:
    at most 25 words in a descriptive sentence, 20 in an instruction, no semicolon or dash)."""
    import re

    for cfg in ({"macd_rsi_mode": "shadow"}, {"macd_rsi_mode": "act"},
                {"macd_rsi_mode": "act", "earnings_blackout_mode": "same_day"},
                {"macd_rsi_last_signal_min": "soon", "macd_rsi_mode": None}):
        text = _switch_what({"macd_rsi_enabled": True, **cfg})
        assert ";" not in text and "—" not in text, cfg
        for sentence in re.split(r"(?<=\.)\s+(?=[A-Z])", text.strip()):
            limit = 20 if sentence.startswith("To ") else 25
            assert len(sentence.split()) <= limit, (cfg, len(sentence.split()), sentence)


# ------------------------------------------------------------------ UI-N9
def test_a_served_switch_had_no_description():
    """20 of the page's switches said "no description has been written for this switch yet",
    among them the loss halts, the same-day rule, the Sell button and its fast lane."""
    from tbot.web.api import _SWITCH_WHAT

    body = _client({}).get("/api/switches").json()
    nameless = [r["name"] for r in body["rows"]
                if r["kind"] == "config" and "no description has been written" in r["what"]]
    assert not nameless, f"{len(nameless)} switches have no description: {nameless}"
    for name in ("manual_close_fast_lane", "long_term_same_day_only", "paper_loss_halts_enabled",
                 "paper_friction_budget_enabled", "rule_loop_enabled"):
        assert name in _SWITCH_WHAT and len(_SWITCH_WHAT[name].split()) >= 8, name


def test_the_new_switch_descriptions_were_not_simple_technical_english():
    import re

    from tbot.web.api import _SWITCH_WHAT

    for name in ("paper_loss_halts_enabled", "paper_friction_budget_enabled", "trend_strength_enabled",
                 "long_term_enabled", "long_term_same_day_only", "capability_events_enabled",
                 "manual_close_enabled", "manual_close_fast_lane", "premarket_recorder_enabled",
                 "news_widened_direction_enabled", "news_cluster_enabled", "llm_shadow_enabled",
                 "llm_preopen_enabled", "llm_mimo_enabled", "llm_jev_enabled",
                 "shadow_auto_promotion_enabled", "run_now_trigger_enabled", "rule_loop_enabled",
                 "rule_promotion_gate_enabled", "opening_drive_earn_back_override",
                 "long_term_one_side_only", "long_term_gate_first_shadow_enabled"):
        text = _SWITCH_WHAT[name]
        assert ";" not in text and "—" not in text, name
        for sentence in re.split(r"(?<=\.)\s+(?=[A-Z])", text.strip()):
            limit = 20 if sentence.startswith("To ") else 25
            assert len(sentence.split()) <= limit, (name, len(sentence.split()), sentence)


# ------------------------------------------------------------------ UI-N12 + F-UI2
def _shadow_rows():
    def row(signal, label, age_s, n=5):
        return {"signal": signal, "label": label, "n": n, "effective_n": 3, "sessions": 2,
                "verdict": "insufficient", "independent_wins": None, "interval": None, "unknown": 0,
                "excluded_degraded": 0, "undated": 0, "last_graded_at": "2026-11-20T10:00:00-05:00",
                "last_graded_age_s": age_s}
    return [row("strategy_space", "strategy_space", 1388224.9, 7),
            row("mean_reversion", "Pull-back (RSI)", 5462259.2),
            row("macd_rsi", "macd_rsi", 12487.3, 3)]


def test_a_removed_strategy_was_still_listed_in_top_picks(tmp_path):
    """"Top picks, graded" listed every signal ever graded: strategy_space (removed 12 Nov 2026) and
    the Pull-back signal (last graded 63 days ago) beside the live picks, all drawn alike."""
    rows = _shadow_rows()
    for r in rows:      # the API marks a removed strategy; the page reads the mark
        r["removed"] = "removed 12 Nov 2026" if r["signal"] == "strategy_space" else None
    served = {"available": True, "hold_hours": 1.0, "floor": 30, "by_signal": rows,
              "provenance": "modelled", "definition": "d"}
    out = run_page(f"""
renderShadow({js(served)});
__out=__els['shadow'].innerHTML;
""", tmp_path=tmp_path)
    assert "removed 12 Nov 2026" in out, "a removed strategy was drawn like a live pick"
    assert "no new grade for 63 days" in out, "a signal with no grade for two months looked live"
    live = out.index("macd_rsi")
    assert live < out.index("Pull-back (RSI)") < out.index("strategy_space"), \
        "live picks do not come first"
    live_row = out[out.rindex("<tr", 0, live):out.index("</tr>", live)]
    assert "removed" not in live_row and "no new grade" not in live_row


def test_the_api_marked_no_signal_as_removed():
    """The mark the page reads is served by the API, from one named table of removed strategies."""
    from tbot.web import api as api_mod

    assert api_mod._REMOVED_SIGNALS.get("strategy_space") == "removed 12 Nov 2026"


def test_two_old_strategy_space_rows_were_listed_as_proposals(tmp_path):
    """/api/parameter_proposals served every stored row, including two for strategy_space, a
    strategy removed on 12 Nov. The rows are not deleted (the table is the record); they are not
    listed as proposals, and the count of what was left out is served and drawn."""
    from tbot.storage.db import connect, migrate

    conn = connect(tmp_path / "ledger.sqlite3")
    migrate(conn)
    now = dt.datetime(2026, 11, 20, 12, 0, tzinfo=dt.UTC).isoformat()
    for strategy, key in (("long_term", "long_term_stop_fraction"),
                          ("strategy_space", "strategy_space_bound_z"),
                          ("strategy_space", "strategy_space_min_trades")):
        conn.execute(
            "INSERT INTO strategy_parameter_proposal (strategy, key, current_value, proposed_value,"
            " measured_target, independent_n, status, reason, proposed_at, recorded_at, source)"
            " VALUES (?, ?, 0.2, 0.25, 0.25, 22, 'proposed', '', ?, ?, 'test')",
            (strategy, key, now, now))
    conn.commit()
    client = TestClient(create_app(DashboardState(config={}, conn=conn)))
    body = client.get("/api/parameter_proposals").json()
    assert body["available"] is True, body
    assert {p["strategy"] for p in body["proposals"]} == {"long_term"}
    assert body["hidden_removed"] == {"strategy_space": 2}
    drawn = run_page(f"__out=parameterProposalsHtml({js(body)});", tmp_path=tmp_path)
    assert "strategy_space" in drawn and "2" in drawn and "not listed" in drawn
    assert "long_term/long_term_stop_fraction" in drawn


# ------------------------------------------------------------------ P-18 (b) and (c): the switch texts are true
def _pins() -> dict[str, list[bool]]:
    """Every `*_PINNED` dict of `tbot.config` (what a prod profile is forced to), by key."""
    from tbot import config

    out: dict[str, list[bool]] = {}
    for name in dir(config):
        value = getattr(config, name)
        if name.endswith("_PINNED") and isinstance(value, dict):
            for key, pinned in value.items():
                if isinstance(pinned, bool):
                    out.setdefault(key, []).append(pinned)
    return out


def _prod_claim_errors(texts: dict[str, str], pins: dict[str, list[bool]]) -> list[str]:
    """A text that says "A prod profile always sets this switch to ON/OFF" must say what the pin says."""
    import re

    errors = []
    for key, text in texts.items():
        said = re.search(r"always sets this switch to (ON|OFF)", text)
        if said is None:
            continue
        if key not in pins:
            errors.append(f"{key}: the text names a prod pin and config has none")
        elif any(p != (said.group(1) == "ON") for p in pins[key]):
            errors.append(f"{key}: the text says {said.group(1)}, the pin is {pins[key]}")
    return errors


def _default_claim_errors(texts: dict[str, str]) -> list[str]:
    """"On is the default" / "Off is the paper default" must match `DEFAULTS`."""
    import re

    from tbot.config import DEFAULTS

    errors = []
    for key, text in texts.items():
        said = re.search(r"\b(On|Off) is the (?:paper )?default", text)
        if said is not None and DEFAULTS.get(key) is not (said.group(1) == "On"):
            errors.append(f"{key}: the text says {said.group(1)} is the default, DEFAULTS has {DEFAULTS.get(key)!r}")
    return errors


def test_a_switch_text_named_a_prod_pin_the_config_does_not_hold():
    """G1 VERIFY note 8: only `long_term_same_day_only` was mutated. The same claim ("A prod profile always sets this
    switch to ON/OFF") is checked for EVERY text against the `*_PINNED` dicts, which covers `manual_close_fast_lane`,
    `long_term_enabled` and `paper_loss_halts_enabled`."""
    from tbot.web.api import _SWITCH_WHAT

    assert _prod_claim_errors(_SWITCH_WHAT, _pins()) == []
    for name in ("manual_close_fast_lane", "long_term_enabled", "paper_loss_halts_enabled"):
        assert "always sets this switch to" in _SWITCH_WHAT[name], f"{name}: the premise"


def test_the_pin_check_caught_a_reversed_claim():
    """Mutation proof, in the test: the same check over a text with the word reversed fails."""
    from tbot.web.api import _SWITCH_WHAT

    for name in ("manual_close_fast_lane", "long_term_enabled", "paper_loss_halts_enabled"):
        text = _SWITCH_WHAT[name]
        flipped = text.replace("to OFF.", "to ON.") if "to OFF." in text else text.replace("to ON.", "to OFF.")
        assert flipped != text
        assert _prod_claim_errors({**_SWITCH_WHAT, name: flipped}, _pins()), name


def test_a_switch_text_named_a_default_the_config_does_not_hold(real_paper_loss_switches):
    """The two paper loss switches ship False; the test session holds them True unless a test asks for the shipped
    value (`real_paper_loss_switches`, tests/conftest.py), so this reads the shipped defaults."""
    from tbot.web.api import _SWITCH_WHAT

    assert _default_claim_errors(_SWITCH_WHAT) == []
    flipped = _SWITCH_WHAT["paper_loss_halts_enabled"].replace("Off is the paper default", "On is the paper default")
    assert _default_claim_errors({**_SWITCH_WHAT, "paper_loss_halts_enabled": flipped})


def test_a_switch_text_named_a_dial_that_is_not_a_setting():
    """Every dial a text names (a `snake_case` word that starts with the switch's family) is a real key."""
    import re

    from tbot.config import DEFAULTS
    from tbot.web.api import _SWITCH_WHAT

    for name in ("long_term_enabled", "manual_close_fast_lane", "paper_loss_halts_enabled",
                 "long_term_same_day_only", "llm_preopen_enabled", "long_term_one_side_only",
                 "long_term_gate_first_shadow_enabled"):
        for word in re.findall(r"\b[a-z]+(?:_[a-z0-9]+){2,}\b", _SWITCH_WHAT[name]):
            assert word in DEFAULTS or word in {name}, f"{name}: the text names {word}, which is not a setting"


def test_a_switch_text_named_a_number_the_default_no_longer_holds():
    """P9: "the test for these texts checks length and punctuation only, not truth". One truth check per text that
    names a number, each against the value the code holds."""
    import datetime as dt

    from tbot.config import DEFAULTS
    from tbot.data.watch_bars import PREMARKET_EVERY_S
    from tbot.shadow_learning.learning.shadow_auto_promotion import MIN_INDEPENDENT_TRADES
    from tbot.shadow_learning.research.macd_rsi_watcher import PREMARKET_FROM
    from tbot.web.api import _SWITCH_WHAT

    # long_term_same_day_only: "its 45-day limit"
    assert "45-day limit" in _SWITCH_WHAT["long_term_same_day_only"]
    assert DEFAULTS["long_term_max_hold_days"] == 45
    # llm_preopen_enabled: "llm_window_start_et (04:00 ET)"
    assert "llm_window_start_et (04:00 ET)" in _SWITCH_WHAT["llm_preopen_enabled"]
    assert DEFAULTS["llm_window_start_et"] == "04:00"
    # shadow_auto_promotion_enabled: "cleared 5 independent trades"
    assert "cleared 5 independent trades" in _SWITCH_WHAT["shadow_auto_promotion_enabled"]
    assert MIN_INDEPENDENT_TRADES == 5
    # macd_rsi_watch_enabled: "From 08:00 ET ... one bars request every five minutes"
    watcher = _SWITCH_WHAT["macd_rsi_watch_enabled"]
    assert "From 08:00 ET" in watcher and "every five minutes" in watcher
    assert dt.time(8, 0) == PREMARKET_FROM and PREMARKET_EVERY_S == 300.0
    # paper_loss_halts_enabled: "all three" halts, each a real setting
    assert "all three" in _SWITCH_WHAT["paper_loss_halts_enabled"]
    for halt in ("kill_switch_daily_loss_fraction", "drawdown_halt_fraction", "consecutive_loss_days"):
        assert halt in DEFAULTS, halt
