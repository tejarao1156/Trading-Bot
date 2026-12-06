"""The CLAUDE.md entries written at the join of 18 Nov 2026, held to the code and to his words.

Six entries went in at the join: the warm-band priority read and the 429 stop (items 9b and 13,
section 2), the same-day sale (LONG-TERM-SAME-DAY) and the loss halts and R7 (PAPER-LOSS-HALTS-OFF,
section 4), the signal-desk what-if rows (DESK-SHADOW-BAR), the 14:19 correction and the daily
shadow tuning (SHADOW-DAILY-TUNING, section 5). The operator's words in them were copied from the
session transcript on 18 Nov 2026 (each message compared with the JSONL by a script, character for
character, whitespace aside). These tests keep an edit from turning a quotation into a paraphrase,
and keep every claim an entry makes about a key, a pin, a function or a seed file tied to the code.
They read text, so each says what it protects. Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import json
import pathlib

import tbot.data.webull_chain as wc
from tbot import config as cfg

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()


def _flat(text: str) -> str:
    return " ".join(text.split())


def _entry(lead: str, *, section_end: str) -> str:
    """From ``lead`` to the next top-level bullet (or the section's end), flattened."""
    begin = CLAUDE.index(lead)
    after = CLAUDE.find("\n- **", begin + 1)
    end = CLAUDE.index(section_end, begin)
    return _flat(CLAUDE[begin:min(x for x in (after, end) if x != -1)])


CHAIN = _entry("- **Webull chain, 18 Nov 2026: the warm band reads", section_end="## 3. The model boundary")
SAME_DAY = _entry("- **`long_term` sells every lot the day it is bought (LONG-TERM-SAME-DAY",
                  section_end="## 5. Learning integrity")
HALTS = _entry("- **No loss-triggered halt on paper, and R7 off for `long_term` buys",
               section_end="## 5. Learning integrity")
DESK = _entry("- **Signal-desk what-if rows under the shared bar (DESK-SHADOW-BAR",
              section_end="## 6. Failure and resilience")
CORRECTION = _entry("- **Correction to the 14:19 ET shadow settings of 18 Nov 2026",
                    section_end="## 6. Failure and resilience")
TUNING = _entry("- **Daily shadow tuning with no sample floor (SHADOW-DAILY-TUNING",
                section_end="## 6. Failure and resilience")

# Every quotation below is a whole message, or a stretch of one, of his on the day given (Eastern
# time). The text is what the transcript holds, not a tidied version of it.
QUOTES = {
    "10:32 same-day": (
        "In the long term, what I have identified is, if you're doing overnight trading, if you're "
        "not selling by the end of the day, next day morning it is not able to predict where the "
        "market is going. So what you can do is, you can ignore, write a rule where it has to be "
        "sold in that day. That's the one of the rule. And can do a research where what we can "
        "enhance in a long term trade. What rules we can write for better efficient trading. And "
        "you can say to start trading again."),
    "10:32 it shouldn't stop": (
        "And other thing is that paper trading is just for trading, right? It shouldn't stop. "
        "When we can remove that particular rule saying that two consecutive days something, "
        "right? Losing or some money,"),
    "11:22 overnight": (
        "but my question is, if you're holding overnight, you should be able to predict next "
        "day's turn, right? But you're not able to do it. And you have to intelligently sell. "
        "These are two rules. So you're saying that overnight trading made money, right?"),
    "12:00 paper rules": (
        "I've told you in paper trading we don't need to write all these rules, but maybe for the "
        "real money we can have these rules. For learning, I think it should be good, right? think "
        "if the paper money fails, why is shadow learning stopped? Because it is anyway not "
        "reading anything. Why did it stop?"),
    "14:15 switch": (
        "I mean to the strategies I ask you to tweak some parameters, right? So that it does good. "
        "So right now the strategies are overnight trading is not working. So you have to turn it "
        "off, right? Instead of removing, you have to turn it off, right? So that is what I'm "
        "trying to say. And for MSCDR, the shadow, it was not even trading. I'm not sure what is "
        "happening. So I'm talking about those."),
    "14:18 lenient": (
        "and just try making the rules more lenient so that it trades will know which is good and "
        "which is bad, right? At least make sure it trades for whatever it can, then every day at "
        "the end of the day we'll make sure that we tune it so that so just write all the rules "
        "for this shadow trading. It should trade all day, with whatever data, whatever rules it "
        "can be, just add it. Doesn't matter if it lose or winning, so after one day we'll see all "
        "the rules. Out of it we'll try to tune it, or if it's totally an failed one we can remove "
        "it, we can turn it off, right?"),
    "14:18 do not touch": (
        "No, just don't touch the paper trading long term. But in the long term, in the shadow, "
        "you can touch it and make changes."),
    "20:56 thirty trades": (
        "i have asked you to remove 30 trade limit right it have to do it daily with what it got"),
    "22:50 push": "can you push the long term changes for paper aswell?",
    "22:53 shadow rules for paper": (
        "what all rules we are adding for shadow that does for paper as well right?"),
    "22:55 trail": (
        "can you add to paper aswell. same rules. what all you think they will work just add "
        "those. if something is trail skip and just have it in shadow"),
    "16 Nov 20:09 thirty trades": (
        "The main purpose of shadow trading is it has to look at the market and just buys. I mean "
        "virtually, doesn't do it really, whereas long-term trade, it does really with the paper "
        "money. So your main purpose is to enhance look at the past trades, look at the strategy "
        "and how can we enhance it. No, you don't look at the 30 trades. It is not even trading. "
        "How do I get 30 trades? invoke multiple agents and try fixing or figuring out."),
    "9 Nov 00:43 floor": (
        "Don't wait on 20-30 trades for now. Let's put that floor, but still you can do it."),
    "10:47 looks good": (
        "This looks good. Did you plan anything for the learning? The above ones can add to a "
        "plan and do a research on this. How do we automatically make it learn so that it gets "
        "the best parameters out of it, and so that in your production it doesn't make any "
        "issue?"),
    "10:55 iterate": (
        "Okay, so what you can do is if something is missing from yesterday's and for "
        "yesterday's items, you can add to the plan and still iterate it until you're confident. "
        "Just like every day."),
    "11:01 building": "So you can start building during the trading hours. Not an issue.",
}
WHERE = {
    "10:32 same-day": (SAME_DAY,),
    "10:32 it shouldn't stop": (HALTS,),
    "11:22 overnight": (SAME_DAY,),
    "12:00 paper rules": (HALTS,),
    "14:15 switch": (SAME_DAY,),
    "14:18 lenient": (DESK,),
    "14:18 do not touch": (SAME_DAY, DESK),
    "20:56 thirty trades": (TUNING,),
    "22:50 push": (SAME_DAY, HALTS),
    "22:53 shadow rules for paper": (TUNING,),
    "22:55 trail": (TUNING,),
    "16 Nov 20:09 thirty trades": (TUNING,),
    "9 Nov 00:43 floor": (TUNING,),
    "10:47 looks good": (CHAIN,),
    "10:55 iterate": (CHAIN,),
    "11:01 building": (CHAIN,),
}


def test_a_quotation_of_his_was_edited_into_a_paraphrase():
    """Each quoted stretch of his words is in the entry that relies on it, character for
    character. A paraphrase inside quote marks once reached this file as his words."""
    for name, words in QUOTES.items():
        for entry in WHERE[name]:
            assert words in entry, f"{name!r} is no longer quoted exactly where it is relied on"


def test_a_quotation_was_dated_with_the_wrong_clock():
    """His times are Eastern, from the transcript's UTC stamps minus five hours in November."""
    for stamp in ("10:32 ET", "11:22 ET", "12:00 ET", "14:15 ET", "14:18 ET", "22:50 ET",
                  "22:53 ET", "22:55 ET"):
        assert stamp in " ".join((SAME_DAY, HALTS, DESK, TUNING)), stamp
    assert "20:56 ET" in TUNING and "16 Nov 2026, 20:09 ET" in TUNING
    assert "9 Nov 2026, 00:43 ET" in TUNING
    assert "10:47 ET" in CHAIN and "10:55 ET" in CHAIN and "11:01 ET" in CHAIN


def test_the_answer_a_was_written_as_his_word_and_not_as_a_reading():
    """He asked a question ("can you push ... aswell?"); "(a)" is the chat's label. The entries
    say the 22:50 words are READ as (a), and that the 14:18 words stayed in force until then."""
    for entry in (SAME_DAY, HALTS):
        assert "22:50 ET" in entry
    assert "His 22:50 words are read as (a). That is a reading" in SAME_DAY
    assert "he wrote a question, not \"(a)\"" in SAME_DAY
    assert "\"push\" is read as \"make live with tonight's restart\"" in SAME_DAY
    assert "Until you answer, they're being built but nothing goes live." in SAME_DAY
    assert "The 14:18 words are not read as withdrawn by silence" in SAME_DAY
    assert "reading of his 22:50 words as the answer (a)" in HALTS


def test_the_same_day_rollback_key_is_not_the_one_the_code_holds():
    """The rollback is one row set to FALSE; the pin holds a prod profile at TRUE; the paper
    default is TRUE (so a bare `config_sync --apply` that deleted the row would undo the rollback)."""
    key = "long_term_same_day_only"
    assert cfg.DEFAULTS[key] is True
    assert {key: True} == cfg.LONG_TERM_SAME_DAY_PINNED
    assert {key: False} == cfg.LONG_TERM_SAME_DAY_ROLLBACK
    assert f"`{key}` false" in SAME_DAY and "`LONG_TERM_SAME_DAY_ROLLBACK`" in SAME_DAY
    assert "`LONG_TERM_SAME_DAY_PINNED`" in SAME_DAY and "**true**" in SAME_DAY
    assert "LONG_TERM_SAME_DAY_PINNED" in cfg.__all__


def test_the_rollback_was_said_to_leave_the_loop_seeds_registerable():
    """With the row at false the freeze runs the overnight strategy and the two static seeds,
    which write the same-day exit, are refused at registration. The entry says so, and the seed
    files are what the entry says they are (370 minutes, `overnight` false)."""
    assert "**they become unregisterable.**" in SAME_DAY
    assert "`rules/seed/long_term@base.json`" in SAME_DAY
    assert "long_term@one_a_day.json" in SAME_DAY
    assert "`long_term@overnight` is the file that matches the rolled-back strategy" in SAME_DAY
    for name in ("long_term@base", "long_term@one_a_day"):
        exit_ = json.loads((ROOT / "rules" / "seed" / f"{name}.json").read_text())["exit"]
        assert exit_["max_hold_minutes"] == 370 and exit_["overnight"] is False, name
    overnight = json.loads((ROOT / "rules" / "seed" / "long_term@overnight.json").read_text())["exit"]
    assert overnight["overnight"] is True
    assert not (ROOT / "rules" / "seed" / "long_term@flat1540.json").exists(), \
        "the entry says long_term@flat1540 was deleted"


def test_the_late_entry_cut_off_was_stated_in_minutes_the_code_does_not_use():
    from tbot.paper_trading.risk import long_term_exits

    assert long_term_exits.LONG_TERM_LAST_ENTRY_BUFFER_MIN == 10
    assert "`LONG_TERM_LAST_ENTRY_BUFFER_MIN`" in SAME_DAY
    for words in ("15:29:00 (15:19:00 before a release, 12:29:00 on a half day)", "last 10 minutes"):
        assert words in SAME_DAY, words
    assert "`LONG_TERM_SESSION_END`" in SAME_DAY and "`MUST_FILL_REASONS`" in SAME_DAY
    from tbot.risk.exits import LONG_TERM_SESSION_END, MUST_FILL_REASONS

    assert LONG_TERM_SESSION_END in MUST_FILL_REASONS


def test_the_halts_rollback_rows_are_not_the_ones_the_code_holds(real_paper_loss_switches):
    """Two rows set to TRUE; both defaults FALSE on paper (read as shipped, past the conftest's
    patch to True); both pins TRUE on prod."""
    assert cfg.DEFAULTS["paper_loss_halts_enabled"] is False
    assert cfg.DEFAULTS["paper_friction_budget_enabled"] is False
    assert cfg.PAPER_LOSS_HALTS_PINNED == {"paper_loss_halts_enabled": True}
    assert cfg.PAPER_FRICTION_BUDGET_PINNED == {"paper_friction_budget_enabled": True}
    assert cfg.PAPER_LOSS_HALTS_ROLLBACK == {"paper_loss_halts_enabled": True}
    assert cfg.PAPER_FRICTION_BUDGET_ROLLBACK == {"paper_friction_budget_enabled": True}
    for words in ("`paper_loss_halts_enabled` true and `paper_friction_budget_enabled` true",
                  "`PAPER_LOSS_HALTS_ROLLBACK`", "`PAPER_FRICTION_BUDGET_ROLLBACK`",
                  "Each switch comes back alone"):
        assert words in HALTS, words


def test_the_r7_coupling_and_the_risk_allowed_break_were_left_out_of_the_entry():
    """The review found that long_term friction used up the budget every other strategy's R7 reads,
    and that `long_term_prediction.risk_allowed` changes meaning at the restart."""
    from tbot import app, engine

    assert hasattr(engine.Engine, "_friction_other_strategies_see")
    assert hasattr(engine.Engine, "_book_order") and hasattr(engine.Engine, "seed_r7_exempt_friction")
    assert hasattr(app, "_seed_r7_exempt_friction")
    for words in ("`Engine._book_order`", "`Engine._friction_other_strategies_see`",
                  "`app._seed_r7_exempt_friction`", "`ee7ec742`",
                  "`long_term_prediction.risk_allowed` changes meaning at the restart, with no "
                  "version bump", "must treat 19 Nov 2026 as a break",
                  "the Strategy Lab, the replays and the nightly rule loop never set it, so they "
                  "keep R7"):
        assert words in HALTS, words


def test_the_halts_entry_said_prod_was_pinned_for_settings_it_does_not_pin():
    """The pins hold the two switches, not the halt settings (a zero fraction on prod still
    switches that brake off), and the host's streak setting was read from the plan, not re-read."""
    assert "the pins hold the two switches, not the settings" in HALTS
    assert "was not re-read for this entry" in HALTS
    assert "Prod ceilings for them need his word (plan decision 8) and are not built" in HALTS
    assert "Real money keeps all of them." in HALTS


def test_the_chain_entry_said_it_was_locked_to_paper_when_the_code_does_not_lock_it():
    """Items 9b and 13 have no setting, no pin and no `TBOT_*` line. The entry says so, as the R4
    entry does, and this holds the claim to the code."""
    assert "**Not locked to paper in code, said plainly, as the R4 entry says of itself:**" in CHAIN
    for name in ("WARM_PRIORITY_BATCHES", "_RATE_LIMIT_KIND"):
        assert name not in (ROOT / "src" / "tbot" / "config.py").read_text(), \
            f"config.py now names {name}: the entry's claim is stale"
    # 3 became 4 on 20 Nov 2026 (N5, the 4/2 warm split). The 18 Nov entry keeps its own "3" as
    # history, with a dated pointer; tests/test_evening_20_nov_claude_md_entries.py owns the 4.
    # 26 Nov 2026 (R1 step 1): 4 is the share of a read that is not known to be clean (`WARM_PRIORITY_FALLBACK`); a clean read
    # reserves 7 of 9 (`WARM_PRIORITY_BATCHES`).
    assert wc.WARM_PRIORITY_FALLBACK == 4 and wc._RATE_LIMIT_KIND == "rate_limit"
    assert "the rollback is the branch" in CHAIN
    assert "`ll/r4-rollback`" in CHAIN and "cannot fast-forward from tonight's merge" in CHAIN
    assert "`ll/m-rollback-tonight`" in CHAIN and "`ll/m-rollback-r4`" in CHAIN


def test_the_desk_entry_gave_keys_and_numbers_the_code_does_not_hold():
    assert cfg.DEFAULTS["signal_desk_shadow_bar_enabled"] is True
    assert cfg.DEFAULTS["signal_desk_shadow_act_threshold"] == 0.08
    assert cfg.DEFAULTS["shadow_signal_desk_max_rows_per_day"] == 400
    assert cfg.DEFAULTS["shadow_confidence_refusal_max_rows_per_day"] == 100
    assert cfg.SIGNAL_DESK_SHADOW_BAR_PINNED == {"signal_desk_shadow_bar_enabled": False}
    assert cfg.SIGNAL_DESK_SHADOW_BAR_ROLLBACK == {"signal_desk_shadow_bar_enabled": False}
    assert cfg.SIGNAL_DESK_RANGES["signal_desk_shadow_act_threshold"] == (0.05, 0.33)
    for words in ("0.08, range 0.05 to 0.33", "`shadow_signal_desk_max_rows_per_day` (400",
                  "sets it to 400 at tonight's restart", "the same command with 100",
                  "recorded, never ordered", "it is NOT loosened", "`BELOW_SHADOW_BAR`",
                  "**Coverage gap:**", "Not claimed: any edge."):
        assert words in DESK, words
    from tbot.storage.shadow import COUNTERFACTUAL_SIGNALS

    for tag in ("conviction", "momentum", "mean_reversion", "macd_cross", "negative_gamma"):
        for suffix in ("", "_inverted"):
            assert f"{tag}{suffix}_below_bar" in COUNTERFACTUAL_SIGNALS


def test_the_correction_called_the_zero_floor_lenient_again():
    """The code adds the floor to a cross's strength, so 0.0 is the strictest value."""
    source = (ROOT / "src" / "tbot" / "shadow_learning" / "research" / "lab_signals.py").read_text()
    assert "strength = min(0.75, floor + min(1.0, hist) * 0.55)" in source
    assert cfg.DEFAULTS["signal_desk_macd_cross_floor"] == 0.20
    assert "0.0 is the STRICTEST value" in CORRECTION and "back to its default, 0.20" in CORRECTION
    assert "the other eight 14:19 rows stand" in CORRECTION


def test_the_tuning_entry_hid_its_conflict_with_the_sample_floor():
    """His no-floor words conflict with the first bullet of section 5. The entry says so, names
    the floors that stand, and says paper is unchanged and nothing is promoted."""
    assert "Nothing adapts below its sample floor." in CLAUDE
    for words in ("**The conflict, stated.**", "This entry grants that for ONE mechanism",
                  "Every other floor stands", "**Paper is unchanged.**",
                  "This entry changes nothing on paper.", "**Not claimed: any finding.**",
                  "Nothing here is a promotion to paper.",
                  "**Not locked to paper in code, said plainly:**",
                  "**The review sets nothing:**"):
        assert words in TUNING, words
    assert "SHADOW-AUTO-PROMOTE's 5 for its own writes" in TUNING


def test_an_entry_was_filed_under_the_wrong_section():
    """Section 2 holds the chain entry beside R4; section 4 holds the two paper entries after
    HELD-WATCH-ACT; section 5 holds the three shadow entries after the learning-loop decisions."""
    at = CLAUDE.index
    assert at("- **Webull chain concurrency (R4)") < at(CHAIN[:60]) < at("## 3. The model boundary")
    held = at("*Held-contract read at the exit stage, 2026-11-17 (HELD-WATCH-ACT)")
    same_day = at("- **`long_term` sells every lot the day it is bought")
    halts = at("- **No loss-triggered halt on paper")
    assert held < same_day < halts < at("- **Account state is recomputed")
    d45 = at("- **Learning-loop decisions D4 and D5")
    desk = at("- **Signal-desk what-if rows under the shared bar")
    correction = at("- **Correction to the 14:19 ET shadow settings")
    tuning = at("- **Daily shadow tuning with no sample floor")
    assert d45 < desk < correction < tuning < at("## 6. Failure and resilience")
    assert "*Amended 18 Nov 2026 (LONG-TERM-SAME-DAY" in CLAUDE[at("*Long-term strategy, 2026-10-27"):
                                                                at("*Cap revert, 2026-10-27")]


def test_an_entry_promised_profit_or_left_out_its_not_claimed_line():
    for name, entry in (("chain", CHAIN), ("same day", SAME_DAY), ("halts", HALTS), ("desk", DESK),
                        ("tuning", TUNING)):
        assert "Not claimed" in entry, name
        assert "**Rollback" in entry or "Rollback" in entry, name
    assert "Not claimed: any edge" in SAME_DAY and "Not claimed: any edge, or that this is safer" in HALTS
    assert "15:25" not in CHAIN
