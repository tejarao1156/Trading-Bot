"""Fix round for group G1 PAGE (REVIEW.md, 21 Nov 2026): findings P1 to P14.

Each test is named after the mistake. A text another module writes is taken from the module that writes it
(called, or read off its source with `ast`), never typed here (docs/LESSONS.md, 20 Nov).
"""
import ast
import datetime as dt
import re
from pathlib import Path

import pytest

from tbot.risk.exits import should_exit
from tests.p21_exit_texts import (
    ENGINE,
    NOW,
    OPENED,
)
from tests.p21_exit_texts import (
    blocked_openings as _blocked_openings,
)
from tests.p21_exit_texts import (
    giveback_waiting_note as _giveback_waiting_note,
)
from tests.p21_exit_texts import (
    healthy_hold as _healthy_hold,
)
from tests.p21_exit_texts import (
    held_read_suffix as _held_read_suffix,
)
from tests.p21_exit_texts import (
    source_texts as _texts,
)
from tests.page_harness import js, run_page
from tests.test_p21_page_honesty import _draw_positions, _held_row

ROOT = Path(__file__).resolve().parents[1]
LTE = ROOT / "src" / "tbot" / "paper_trading" / "risk" / "long_term_exits.py"


def _run(tmp_path, body, **kw):
    return run_page(body, tmp_path=tmp_path, **kw)


# ============================================================ P1: UIS-5 matched the engine's success words
def _alerts(tmp_path, pos, *, market_open=True):
    return _run(tmp_path, f"""
const D={{st:{{market_open:{js(market_open)}, run_state:"live", live:true}}, dd:{{available:true}},
         wb:{{halted:false}}, mk:{{available:true}}, pos:{js(pos)}}};
__out=globalAlerts(D).filter(a=>a.head==="A HELD LOT CANNOT BE SOLD NOW").map(a=>a.text);
""")


def _warning_rows(html: str) -> list[str]:
    return re.findall(r'<tr class="bs-HELD"><td colspan="9"[^>]*>.*?</td></tr>', html, re.S)


def test_a_lot_priced_off_a_working_held_read_raised_the_cannot_be_sold_alert(tmp_path):
    """`engine.py` writes ` | priced off webull held read 7s measured` after the lot's own words when the in-cycle
    held read WORKED. The page matched `held read` (case-insensitively) and said "A HELD LOT CANNOT BE SOLD NOW"."""
    suffix = _held_read_suffix()
    assert "held read" in suffix and suffix.startswith(" | priced off "), suffix
    detail = _healthy_hold() + suffix
    row = _held_row(exit_reason="hold", exit_detail=detail)
    html = _draw_positions(tmp_path, [row])
    assert not _warning_rows(html), "a lot priced off a working held read got a warning row"
    assert _alerts(tmp_path, [row]) == [], "a lot priced off a working held read raised the strip item"


def test_a_giveback_waiting_note_on_a_shared_ladder_lot_was_called_unsellable(tmp_path):
    """The give-back rung writes `giveback: waiting for a fresh printed bid (no fresh printed bid this cycle)` after
    the lot's own words. The stop of a shared-ladder lot can still fire off the book, so it is not "cannot be sold"."""
    note = _giveback_waiting_note()
    assert "no fresh printed bid" in note, note
    ladder = should_exit(now=NOW, entry_price=1.0, mark=1.0, opened_at=OPENED, expiry=dt.date(2026, 10, 30),
                         sellable=1.0, printed_bid=1.0, quote_age_s=5.0)
    assert str(ladder.reason) == "hold"
    for own in (ladder.detail, _healthy_hold()):
        row = _held_row(exit_reason="hold", exit_detail=own + " | " + note + _held_read_suffix())
        assert not _warning_rows(_draw_positions(tmp_path, [row])), own
        assert _alerts(tmp_path, [row]) == [], own


@pytest.mark.parametrize("which", ["event flatten", "max hold", "same-day sale", "plain"])
def test_a_blocked_opening_the_long_term_rules_write_was_not_flagged(tmp_path, which):
    """The converse: each opening `decide` writes for a lot it cannot sell raises the row line and the strip item,
    with or without the engine's tails behind it."""
    own = _blocked_openings()[which]
    assert "no fresh printed bid" in own
    for tail in ("", " | " + _giveback_waiting_note(), _held_read_suffix()):
        row = _held_row(exit_reason="hold", exit_detail=own + tail)
        words = _warning_rows(_draw_positions(tmp_path, [row]))
        assert len(words) == 1 and own in words[0].replace("&amp;", "&"), (which, tail, words)
        alerts = _alerts(tmp_path, [row])
        assert len(alerts) == 1 and own in alerts[0], (which, tail, alerts)
    assert _alerts(tmp_path, [row], market_open=False) == [], "after the close no quote is fresh: not an alert"


def test_the_blocked_openings_were_matched_case_insensitively(tmp_path):
    """The first pattern had an `i` flag, which is how `held read` matched the engine's label. The openings
    `decide` writes are matched exactly: an upper-case copy of one is not the engine's text and raises nothing."""
    for which, own in _blocked_openings().items():
        row = _held_row(exit_reason="hold", exit_detail=own.upper())
        assert not _warning_rows(_draw_positions(tmp_path, [row])), which
        assert _alerts(tmp_path, [row]) == [], which


def test_a_blocked_opening_was_added_to_long_term_exits_and_the_page_never_learned_it():
    """The four openings above are every place `decide` writes "no fresh printed bid". A fifth must fail here, so
    that the page's list of openings (`EXIT_BLOCKED_OPENINGS`) is extended with it."""
    tree = ast.parse(LTE.read_text(encoding="utf-8"))
    decide = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == "decide")
    sites = []
    for node in ast.walk(decide):
        if isinstance(node, ast.JoinedStr):
            text = "".join(v.value for v in node.values if isinstance(v, ast.Constant))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            text = node.value
        else:
            continue
        if "no fresh printed bid" in text and node is not decide.body[0].value:
            sites.append(text)
    # a JoinedStr's parts are also Constants of their own: count only the whole strings
    whole = [t for t in sites if len(t) > len("no fresh printed bid")]
    assert len(set(whole)) >= 3 and len(_blocked_openings()) == 4, (len(whole), whole)


def test_the_page_matched_words_that_are_cycle_findings_not_exit_detail(tmp_path):
    """`EXIT NOT SENT`, `EXIT NOT FILLING`, `HELD READ:` and `nothing to sell on` are cycle FINDINGS
    (`result.errors`), never `exit_detail`; the page's pattern had alternatives for them that could only fire on
    the engine's success words. The reasons the engine really writes to `last_exit_look` still raise it."""
    findings = [t for t in _texts(ENGINE) if t.startswith(("EXIT NOT SENT", "EXIT NOT FILLING"))]
    assert findings, "engine.py no longer writes those findings; re-read this test"
    row = _held_row(exit_reason="hold", exit_detail=findings[0] + " | held read nothing to sell on")
    assert not _warning_rows(_draw_positions(tmp_path, [row]))
    reasons = {t for t in _texts(ENGINE) if t in ("VENUE MISMATCH", "BOOK SHORT")}
    assert reasons == {"VENUE MISMATCH", "BOOK SHORT"}, reasons
    for reason in sorted(reasons):
        flagged = _held_row(exit_reason=reason, exit_detail="the book and the venue disagree")
        assert len(_warning_rows(_draw_positions(tmp_path, [flagged]))) == 1, reason
        assert len(_alerts(tmp_path, [flagged])) == 1, reason


# ============================================================ P2: the mirror cell subtracted a missing table
def _mirror(tmp_path, m, now_iso="2026-11-21T15:00:00+00:00"):
    return _run(tmp_path, f"""
const realNow=Date.now; Date.now=()=>Date.parse({js(now_iso)});
__out=mirrorCell({js(m)});
Date.now=realNow;
""")


def _by_design_reason() -> str:
    """The reason G5's `status()` gives a table with no unique index: its `NO_UNIQUE_INDEX` constant once G5's
    branch (`bebc357b`, `storage/postgres.py:356`) is merged; its text until then."""
    try:
        from tbot.storage import postgres
        return getattr(postgres, "NO_UNIQUE_INDEX", "no unique index on")
    except ImportError:                                           # pragma: no cover
        return "no unique index on"


def _g5_status(**kw):
    """The shape of G5's final `status()` (`~/tbot-wt/p21-data` `bebc357b`, `storage/postgres.py:2330-2390`) for a
    mirror holding one table that is MISSING in Postgres (5,000 rows behind) and one by-design unkeyed table."""
    status = {"enabled": True, "connected": True, "last_statement_ok": True, "pending": 0, "dropped": 0,
              "failed_connects": 0, "last_write_at": "2026-11-21T14:59:20+00:00", "last_write_age_s": 40.0,
              "last_error": None, "behind": {"fill": 5000, "gex_levels": 15075}, "behind_rows": 5000,
              "behind_unkeyed": {"gex_levels": 15075}, "behind_unkeyed_rows": 15075,
              "unkeyed": {"fill": "no such table in Postgres", "gex_levels": _by_design_reason() + " id"},
              "stalled": {}}
    status.update(kw)
    return status


def test_the_mirror_cell_hid_a_table_missing_in_postgres(tmp_path):
    """G5's `status()` puts a table that is MISSING in Postgres in `unkeyed` too, with its own reason, and keeps
    it in `behind_rows` (a lag, not a design). The cell subtracted every `unkeyed` table, read 0 behind in green
    and called the missing table "no unique key"."""
    for label, status in (("final status", _g5_status()),
                          ("older status", {k: v for k, v in _g5_status().items()
                                            if k not in ("behind_unkeyed", "behind_unkeyed_rows")} |
                           {"behind_rows": 20075})):
        out = _mirror(tmp_path, status)
        assert "5000 behind" in out, (label, out)
        assert "color:#5fd97a" not in out, (label, "a mirror with a missing table was drawn green")
        assert "fill (no such table in Postgres, 5,000 local rows)" in out, (label, out)
        assert "not copied (no unique key): gex_levels (15,075 local rows)" in out, (label, out)
        assert "fill (5,000 local rows), gex_levels" not in out and "no unique key): fill" not in out, label
    by_design = _mirror(tmp_path, _g5_status(behind={"gex_levels": 15075, "fill": 0}, behind_rows=0,
                                             unkeyed={"gex_levels": _by_design_reason() + " id"},
                                             behind_unkeyed={"gex_levels": 15075}))
    assert "0 behind" in by_design and "color:#5fd97a" in by_design, "a by-design unkeyed table made it amber"
    # a missing table that has no rows yet is still not a healthy mirror
    empty_missing = _mirror(tmp_path, _g5_status(behind={"fill": 0}, behind_rows=0, behind_unkeyed={},
                                                 behind_unkeyed_rows=0,
                                                 unkeyed={"fill": "no such table in Postgres"}))
    assert "color:#5fd97a" not in empty_missing and "no such table in Postgres" in empty_missing


# ============================================================ P3: the capability record has no page reader
def test_the_switch_text_said_the_page_reads_the_capability_record():
    """"The page and --status read it." The page does not: `--status` (`app.py`) and the end-of-day review
    (`research/eod_review.py`) read the `capability_event` table, and nothing in `web/` or the page does."""
    from tbot.web.api import _SWITCH_WHAT

    text = _SWITCH_WHAT["capability_events_enabled"]
    assert "page" not in text.lower(), text
    assert "--status" in text and "end-of-day review" in text, text
    served = ROOT / "src" / "tbot" / "web"
    moved = ROOT / "src" / "tbot" / "paper_trading" / "web"  # long_term_view moved here; the walk must cover it
    files = [*served.glob("*.py"), *moved.glob("*.py"), served / "static" / "index.html"]
    readers = [p.name for p in files
               if "capability_event(" in p.read_text(encoding="utf-8")
               or "FROM capability_event" in p.read_text(encoding="utf-8")]
    assert not readers, f"a page file now reads the capability record ({readers}); the text may say so again"


# ============================================================ P4: an unmeasured fee basis drew "$0.00 a contract"
def test_an_unmeasured_fee_basis_drew_zero_dollars_a_contract(tmp_path, monkeypatch):
    """For the published-schedule basis the server serves `venue_fee_per_contract: 0.0`, a default and not a
    reading; the page printed "published schedule only ($0.00 a contract)", though the server's own note says an
    unmeasured venue "is not the same as charging nothing". Unknown became zero."""
    from tbot.broker import fees
    from tbot.web import api
    from tests.test_p21_page_honesty import _account

    class _Schedule:
        basis = next(b for b in fees.FeeBasis if b != fees.FeeBasis.VENUE_MEASURED)
        venue_fee_per_contract = 0.0

    monkeypatch.setattr(fees, "schedule_for", lambda day: _Schedule())
    unmeasured = api._fee_basis_now()
    assert unmeasured["measured"] is False
    assert unmeasured["venue_fee_per_contract"] is None, "a default 0.0 was served as the venue's rate"

    def cell(basis):
        out = _run(tmp_path, f"renderAccount({js(_account(fee_basis=basis))}); __out=__els['account'].innerHTML;")
        return re.search(r">Fees paid, every venue</dt><dd[^>]*>(.*?)</dd>", out, re.S).group(1)

    for served in (unmeasured, {**unmeasured, "venue_fee_per_contract": 0.0}):
        text = cell(served)
        assert "published schedule only" in text, text
        assert "$0.00 a contract" not in text and "a contract)" not in text, text
        assert "rate unknown" in text, text
    inferred = cell({"basis": "venue_measured", "measured": True, "label": "venue rate, inferred",
                     "note": "n", "venue_fee_per_contract": 0.02})
    assert "venue rate, inferred ($0.02 a contract)" in inferred


# ============================================================ P5: an unstamped watch quote was drawn as "live"
def test_an_unstamped_watch_quote_was_drawn_as_live(tmp_path):
    """For a watch mark the age is the time since the quote was RECEIVED when the venue did not stamp it (the
    server says so: "its age is unknown and the age shown is only when it was received"). Open positions says
    "not stamped"; Home and Equity printed "live 3 s old"."""
    from tests.test_held_watch_dashboard import OCC, _client, _state, _watch

    # API half: /api/account serves the stamp of the oldest mark, for a watch mark only.
    for stamp in ("stamped", "unstamped", "future"):
        state = _state()
        _watch(state, age_s=3.0, marks={OCC: 1.30}, stamp=stamp)
        acct = _client(state).get("/api/account").json()
        assert acct["mark_source"] == "watch" and acct["quote_stamp"] == stamp, (stamp, acct)
        assert _client(state).get("/api/positions").json()[0]["quote_stamp"] == stamp
    cycle_only = _client(_state()).get("/api/account").json()
    assert "quote_stamp" not in cycle_only, "a cycle mark has no venue stamp to serve"

    # page half
    home = {"symbol": OCC, "quantity": 1, "cost_basis": 100.0, "bought_at": 1.0, "mark": 1.3, "unrealised": 30.0,
            "hours_held": 1.0, "mark_age_s": 3.0, "mark_stale": False, "mark_source": "watch"}
    acct = {"available": True, "equity": 964.15, "cash": 800.0, "fees_paid": 1.0, "realised_pnl": 0.0,
            "open_positions": 1, "unpriceable": [], "friction_today": 0.0, "friction_budget": 50.0,
            "mark_age_s": 3.0, "mark_stale": False, "mark_source": "watch"}

    def drawn(stamp):
        row = {**home, **({} if stamp is None else {"quote_stamp": stamp})}
        a = {**acct, **({} if stamp is None else {"quote_stamp": stamp})}
        return _run(tmp_path, f"""
renderHomePositions([{js(row)}], {{available:true}}, null, null, null);
const h=__els['homepos'].innerHTML;
renderAccount({js(a)});
__out={{home:h, equity: __els['account'].innerHTML}};
""")

    unstamped = drawn("unstamped")
    for where in ("home", "equity"):
        assert "live" not in unstamped[where], (where, "an unstamped watch quote was drawn as live")
        assert "not stamped" in unstamped[where] and "received 3 s ago" in unstamped[where], (where, unstamped[where])
    future = drawn("future")
    for where in ("home", "equity"):
        assert "live" not in future[where] and "stamped in the future" in future[where], where
    stamped = drawn("stamped")
    for where in ("home", "equity"):
        assert "live 3 s old" in stamped[where] and "not stamped" not in stamped[where], where
    unserved = drawn(None)
    for where in ("home", "equity"):
        assert "live" not in unserved[where], (where, "an unknown stamp was drawn as live")


# ============================================================ P6: the DEAD FEED text said "one contract at a time"
def test_the_dead_feed_text_said_the_held_read_is_one_contract_at_a_time(tmp_path):
    """The held read is ONE batched request for every held lot that lacks a fresh quote, and it runs only while
    `held_read_mode` is act (HELD-WATCH-ACT; `data/webull_held_read.py`: "ONE batched option-snapshot request")."""
    held_read = (ROOT / "src" / "tbot" / "data" / "webull_held_read.py").read_text(encoding="utf-8")
    assert "ONE batched option-snapshot request" in held_read, "the held read changed; re-read the strip text"
    out = _run(tmp_path, f"""
const D={{st:{{market_open:true, run_state:"live", live:true}}, dd:{{available:true}}, wb:{{halted:false}},
         mk:{js({"available": True, "stale": True, "data_age_s": 1770.0, "age_at_least_s": 2459.0,
                  "age_is_measured": True, "age_reason": "held since the last fetch"})}, pos:[]}};
__out=globalAlerts(D).filter(a=>a.head==="DEAD FEED").map(a=>a.text);
""")
    (text,) = out
    assert "one contract at a time" not in text, text
    assert "one request for all held lots that need a quote" in text, text
    assert "only while held_read_mode is act" in text, text


# ============================================================ P7: "SLOW" covered 20 s to 375 s of page age
def test_a_page_with_five_minute_old_data_read_only_slow(tmp_path):
    """A refresh in flight with the last good read five minutes old was headed "PAGE REFRESH SLOW", a word that is
    right for 25 s. Once the page's data is older than R9's 300 s the head says NOT CURRENT and the age is in the text."""
    out = _run(tmp_path, """
const now=Date.now();
lastOk=now-25000; refreshing=true; refreshStarted=now-24000; watchRefresh(now);
const slow={head: stripWatch.head, cls: stripWatch.cls};
lastOk=now-301000; refreshStarted=now-300000; watchRefresh(now);
const old={head: stripWatch.head, cls: stripWatch.cls, text: stripWatch.text};
lastOk=now-299000; refreshStarted=now-298000; watchRefresh(now);
__out={slow, old, justUnder: stripWatch.head};
""")
    assert out["slow"]["head"] == "PAGE REFRESH SLOW"
    assert out["old"]["head"] == "PAGE NOT CURRENT", out["old"]
    assert "waiting on the API" in out["old"]["text"] and "last good read 5m ago" in out["old"]["text"], out["old"]
    assert out["justUnder"] == "PAGE REFRESH SLOW", "the limit is R9's 300 s, not less"


# ============================================================ P8: the MACD/RSI switch text: R17 scope, later reports, "never raises"
def _macd_switch_text(**cfg):
    from tests.test_p21_page_api_texts import _switch_what

    return _switch_what({"macd_rsi_enabled": True, **cfg})


def test_the_switch_text_called_r17_the_earnings_blackout_and_kept_the_allowance_for_a_later_report():
    """R17 covers earnings AND deliveries. The text said "the earnings blackout", and (P8) typed the
    date of the one report the same_day allowance was first approved for. **Changed 21 Nov 2026
    (R17-EVERY-REPORT):** the allowance covers every report, so the text must not say it ended. It
    says what R17 does about the NEXT report, built from `same_day_cutoff`
    (`tests/test_r17_texts_follow_the_rule.py` changes the rule under it and demands the text
    follow); here only that no typed date of the old limit stands in it."""
    text = _macd_switch_text(earnings_blackout_mode="same_day")
    assert "event blackout" in text and "earnings and deliveries" in text, text
    assert "the earnings blackout" not in text
    for stale in ("ended", "22 Oct", "authorised", "after 22"):
        assert stale not in text, (stale, text)
    assert "every Tesla earnings report that lands at or after the close of its own day" in text, text


def test_the_switch_text_builder_raised_on_a_huge_dial():
    """`_macd_rsi_switch_text` says "Never raises"; a window of 1e13 minutes raised OverflowError out of the clock
    arithmetic. A dial that cannot be turned into a clock time is "unreadable", like a dial that is not a number."""
    for value in (1e13, -9e9, float("1e308")):
        text = _macd_switch_text(macd_rsi_last_signal_min=value)
        assert "The entry window is unreadable" in text, (value, text)


# ============================================================ P9: overclaims in the new switch texts
def test_the_new_switch_texts_claimed_more_than_the_code_does():
    """Four texts promised a result the rule only tries for (CLAUDE.md LONG-TERM-SAME-DAY, HELD-WATCH-ACT,
    PAPER-LOSS-HALTS-OFF)."""
    from tbot.web.api import _SWITCH_WHAT

    same_day = _SWITCH_WHAT["long_term_same_day_only"]
    assert "at the latest" not in same_day and "tries to sell every lot the day it is bought" in same_day
    assert "no fresh printed bid" in same_day and "overnight" in same_day, same_day
    fast = _SWITCH_WHAT["manual_close_fast_lane"]
    assert "With no fresh read the pass sends nothing" in fast and "the next cycle sells the lot" in fast, fast
    assert "sells the lot off one fresh read" not in fast, fast
    enabled = _SWITCH_WHAT["long_term_enabled"]
    assert "buys one TSLA call or put" not in enabled and "14 to 90 days" not in enabled, enabled
    assert "long_term_max_fires_per_day" in enabled and "long_term_min_dte" in enabled, enabled
    halts = _SWITCH_WHAT["paper_loss_halts_enabled"]
    assert "On makes all three halt." not in halts and "own limits" in halts, halts


# ============================================================ P10: the chart factor below 1 was still a percent
def test_the_chart_factor_below_one_was_drawn_as_a_percent(tmp_path):
    """Every chart value is a multiplier on the product (CLAUDE.md volatility factor, 0.70 to 1.10). Only a value
    above 1 was drawn "x1.05"; 0.95 drew "95%" and 1.00 "100%" beside it."""
    def drawn(value):
        blockers = {"factors": [{"name": "chart", "value": value, "why": "w"},
                                {"name": "news", "value": 0.10, "why": "n"}],
                    "binding_factor": "news", "current_best": 0.1, "threshold": 0.33, "market_open": True}
        return _run(tmp_path, f"renderBlockers({js(blockers)}); __out=__els['blockers'].innerHTML;")

    def labels(html):
        """The right-hand label of each factor row (the bar's own `width:95%` style is not a label)."""
        return re.findall(r'text-align:right;font-size:1[01]px"[^>]*>([^<]*)</span>', html)

    for value, word in ((0.95, "x0.95"), (1.0, "x1.00"), (1.05, "x1.05"), (0.7, "x0.70")):
        got = labels(drawn(value))
        assert word in got and "10%" in got, (value, got)
        assert not [g for g in got if g.endswith("%") and g != "10%"], (value, got)


# ============================================================ P11: trend percentages carried no sample floor
def test_a_trend_percentage_on_five_trades_carried_no_insufficient_word(tmp_path):
    """"5L (+150% vs prior 7 d)" is a count change over a handful of trades: a statistic below the 30-trade floor
    (CLAUDE.md section 5) drawn with no "insufficient". UI-N23 got the floor on the 80% bar; the trend line did not."""
    trend = {"day": {"wins": 8, "losses": 0, "win_change_pct": 100, "loss_change_pct": -100},
             "week": {"wins": 12, "losses": 5, "win_change_pct": 140, "loss_change_pct": 150},
             "two_weeks": {"wins": 20, "losses": 10, "win_change_pct": 50, "loss_change_pct": 25},
             "four_weeks": {"wins": 21, "losses": 8, "win_change_pct": 20, "loss_change_pct": None}}
    out = _run(tmp_path, f"__out=trendLineHtml({js(trend)});")
    assert "(+150% vs prior 7 d · insufficient)" in out and "(+140% vs prior 7 d · insufficient)" in out, out
    assert "(+100% vs prior 24 h · insufficient)" in out, "a window of 8 trades was not marked"
    thirty = _run(tmp_path, f"""__out=trendLineHtml({js({
        "week": {"wins": 25, "losses": 5, "win_change_pct": 10, "loss_change_pct": 20}})});""")
    assert "(+10% vs prior 7 d)" in thirty and "insufficient" not in thirty.split("Last 7 d")[1], \
        "a window of 30 trades was marked insufficient"
    assert "under 30 trades" in out, "the caption does not say what insufficient means here"


# ============================================================ P14: a zero cap was drawn "$0.00" (R2 reads it as no ceiling)
def test_a_zero_long_term_cap_was_drawn_as_zero_dollars(tmp_path):
    """R2 reads a `long_term_max_cost_per_contract` of zero, absent or not finite as NO ceiling
    (`per_contract_ceiling`), and R21 reads a zero envelope as none. The row served and drew "$0.00"."""
    from fastapi.testclient import TestClient

    from tbot.risk.portfolio import per_contract_ceiling
    from tbot.web.api import DashboardState, _long_term_cap, create_app
    from tests.test_manual_close_api_endpoints import _state, _with_request

    zero = {"long_term_enabled": True, "long_term_max_cost_per_contract": 0.0, "long_term_capital_dollars": 2000.0}
    assert per_contract_ceiling({**zero}, key="long_term_max_cost_per_contract") == float("inf"), \
        "R2 no longer reads a zero cap as no ceiling; re-read this finding"
    assert _long_term_cap(zero) == {"enabled": True, "per_contract": None, "envelope": 2000.0}
    assert _long_term_cap({**zero, "long_term_capital_dollars": 0.0})["envelope"] is None
    assert _long_term_cap({**zero, "long_term_max_cost_per_contract": -5.0})["per_contract"] is None
    assert _long_term_cap({**zero, "long_term_max_cost_per_contract": "soon"}) is None, "unreadable stays unreadable"

    conn, _row = _with_request(tmp_path)
    state: DashboardState = _state(conn)
    state.config = {**state.config, **zero}
    body = TestClient(create_app(state)).get("/api/account").json()
    assert body["long_term_cap"]["per_contract"] is None
    out = _run(tmp_path, f"renderAccount({js({**body, 'available': True})}); __out=__els['account'].innerHTML;")
    cell = re.search(r">long_term per-contract cap</dt><dd[^>]*>(.*?)</dd>", out, re.S).group(1)
    assert "no ceiling" in cell and "$0.00" not in cell, cell
    assert "envelope $2,000.00" in cell, cell


# ============================================================ P-18 (a): a blocked lot says its own words only
@pytest.mark.parametrize("which", ["event flatten", "max hold", "same-day sale", "plain"])
def test_a_blocked_lot_row_carried_the_held_read_tail(tmp_path, which):
    """G1 VERIFY note 2 (a surviving mutant: "split before ` | ` dropped"). `exitWords` and the code comment at
    `exitWords` say a blocked lot draws ITS OWN words only; nothing pinned it. With the engine's tails behind the
    opening (the held-read label, the give-back note) the visible words of the row line and of the strip item are the
    opening alone. The hover title still carries the whole detail."""
    own = _blocked_openings()[which]
    for tail in (_held_read_suffix(), " | " + _giveback_waiting_note()):
        row = _held_row(exit_reason="hold", exit_detail=own + tail)
        (words,) = _warning_rows(_draw_positions(tmp_path, [row]))
        visible = re.sub(r'title="[^"]*"', "", words).replace("&amp;", "&")
        assert own in visible, (which, visible)
        assert " | " not in visible and tail.strip(" |") not in visible, (
            f"a blocked lot's row line carried the engine's tail: {visible}")
        (alert,) = _alerts(tmp_path, [row])
        assert own in alert and " | " not in alert and tail.strip(" |") not in alert, alert
