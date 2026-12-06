"""P-9 (W2-PAGE, UI-N21, 21 Nov 2026): the path table said "9 trades, 78%" for a strategy with 29 closed lots.

`path_performance` grades INDEPENDENT WINDOWS (`n`), not lots, and `wins` is "was right directionally"
(`Outcome.was_right_directionally`), not a profit. The page printed `wins/n` under "W/N" and the Shadow tab printed
`n` under "Live-fill trades": two names for one thing and a hit rate called a win rate. The sentence rules, one name
per thing: "lots" for rows, "windows" for independent rows, "right on direction" for the hit rate, "insufficient: 9
of 30 windows" with no verdict colour, and the lessons the learner set aside with what they made.

The path rows are produced by the real calibrator (`calibrate`), never typed here (docs/LESSONS.md, 20 Nov 2026).
"""
from __future__ import annotations

import datetime as dt
import re
from pathlib import Path

from tbot.learning.calibration import MIN_PATH_SAMPLE, calibrate
from tbot.learning.reflection import Outcome, Reflection
from tests.page_harness import js, run_page

NOW = dt.datetime(2026, 9, 22, 13, 32, 41, tzinfo=dt.UTC)
STATUS = {"live": True, "run_state": "live", "level": "L4", "market_open": True, "dry_run": False,
          "heartbeat_age_s": 3}
PAGE = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "static" / "index.html"


def _lesson(did, at, *, right=True, impaired=False, path="long_term"):
    return Reflection(
        decision_id=did, resolved_at=at, direction="up", event_class="STRUCTURAL", sources=(path,),
        outcome=Outcome(realised_pnl=40.0 if right else -40.0, friction=8.0, fees=0.5, holding_s=3600.0,
                        benchmark_move=0.01 if right else -0.01),
        lesson="", carried_by=path, venue="webull", impaired=impaired)


def _real_path_row(*, usable: int = 4, wrong: int = 1, dropped: int = 2, dropped_net: float = 100.0) -> dict:
    """What `calibrate` really serves: usable lessons spread three holds apart (each its own window), `wrong`
    of them wrong on direction, and `dropped` lessons taken while degraded."""
    rows = [_lesson(f"a{k}", NOW + dt.timedelta(hours=3 * (k + 1)), right=k >= wrong) for k in range(usable)]
    rows += [_lesson(f"i{k}", NOW + dt.timedelta(hours=100 + 3 * k), impaired=True) for k in range(dropped)]
    net = {r.decision_id: dropped_net / max(dropped, 1) if r.impaired else 100.0 for r in rows}
    cal = calibrate(rows, prior_band_floors={}, prior_source_weights={}, prior_class_direction={}, now=NOW,
                    round_trip_net=net)
    return cal.path_performance["long_term"]


def _paths(tmp_path, rows: dict) -> str:
    return run_page(f"""
__responses={{'/api/status':{js(STATUS)}, '/api/learning':{js({"path_performance": rows})}}};
await refresh();
__out=__els['learnpaths'].innerHTML;""", tmp_path=tmp_path)


def _cell(html: str, path: str) -> str:
    part = html[html.index(f"<td>{path}</td>"):]
    return part[:part.index("</tr>")]


def _stats(tmp_path, rows: dict) -> dict:
    return run_page(f"""
renderShadowStats({js({"path_performance": rows})}, null, null, null);
__out={{html: __els['shadow-stats'].innerHTML, tag: __els['t-shadow-stats'].textContent}};""", tmp_path=tmp_path)


# ============================================================ the mistake: a hit rate called a win rate
def test_a_direction_hit_rate_was_called_a_win_rate(tmp_path):
    row = _real_path_row()
    assert (row["n"], row["wins"], row["lots"]) == (4, 3, 4), row
    cell = _cell(_paths(tmp_path, {"long_term": row}), "long_term")
    assert "3 of 4 windows right on direction" in cell, cell
    assert f"{row['wins']}/{row['n']}" not in cell, "the bare W/N fraction is still drawn"
    page = PAGE.read_text(encoding="utf-8")
    assert "<th>W/N</th>" not in page and "Right on direction" in page, "the column header still says W/N"


def test_the_lots_behind_a_path_were_not_drawn(tmp_path):
    row = _real_path_row()
    cell = _cell(_paths(tmp_path, {"long_term": row}), "long_term")
    assert f"{row['lots']} lots" in cell, cell


def test_a_path_row_under_30_windows_drew_a_verdict_colour(tmp_path):
    row = _real_path_row()
    assert row["verdict"] == "insufficient" and row["needs"] == MIN_PATH_SAMPLE - row["n"], row
    cell = _cell(_paths(tmp_path, {"long_term": row}), "long_term")
    state = cell[cell.rindex("<td"):]
    assert f"insufficient: {row['n']} of {MIN_PATH_SAMPLE} windows" in state, state
    assert not re.search(r'class="(pos|neg|bad|warn|good)"|color:var\(--(good|bad|warn)\)', state), \
        "an insufficient row must carry no verdict colour"


def test_the_shadow_glance_table_called_windows_trades(tmp_path):
    row = _real_path_row()
    out = _stats(tmp_path, {"long_term": row})
    assert "Live-fill trades" not in out["html"], "windows are not trades"
    assert "windows" in out["html"] and "right on direction" in out["html"].lower()
    assert f"({row['lots']} lots)" in _cell(out["html"], "long_term"), "the lots behind the windows"
    assert "trade" not in out["tag"] and "windows" in out["tag"], out["tag"]
    assert "not the modelled record below" in out["tag"]


def test_the_glance_table_judged_a_hit_rate_under_the_floor(tmp_path):
    row = _real_path_row()
    one = _cell(_stats(tmp_path, {"long_term": row})["html"], "long_term")
    assert f"insufficient: {row['n']} of {MIN_PATH_SAMPLE} windows" in one, one
    assert "at or above the 80% bar" not in one


# ============================================================ the dropped lessons and what they made
def test_the_set_aside_lessons_were_dropped_without_their_money(tmp_path):
    row = _real_path_row(dropped_net=723.26)
    assert row["impaired"] == 2 and row["impaired_net"] == 723.26, row
    cell = _cell(_paths(tmp_path, {"long_term": row}), "long_term")
    assert "2 of 6 lessons dropped as degraded" in cell, cell
    assert "+$723.26" in cell, "the dropped lessons' money must be said, signed"


def test_a_loss_among_the_dropped_lessons_was_drawn_as_a_gain(tmp_path):
    row = _real_path_row(dropped_net=-184.0)
    assert "-$184.00" in _cell(_paths(tmp_path, {"long_term": row}), "long_term")


def test_an_unknown_money_of_the_dropped_lessons_was_drawn_as_zero(tmp_path):
    row = {**_real_path_row(), "impaired_net": None}
    cell = _cell(_paths(tmp_path, {"long_term": row}), "long_term")
    assert "what they made is unknown" in cell and "$0.00" not in cell.split("lessons dropped")[1]


def test_a_row_without_lots_drew_a_zero(tmp_path):
    row = {k: v for k, v in _real_path_row().items() if k != "lots"}
    cell = _cell(_paths(tmp_path, {"long_term": row}), "long_term")
    assert " lots" not in cell.split("<td")[2], "an older server serves no `lots`: none is claimed"


# ============================================================ a ledger rate beside the path rate
def test_a_ledger_win_rate_sat_beside_the_path_rate_unlabelled(tmp_path):
    trades = {"available": True, "count": 3, "trades": [
        {"occ_symbol": "TSLA261218P00300000", "net": 40.0, "closed_at": "2026-09-22T14:00:00+00:00"},
        {"occ_symbol": "TSLA261218P00300000", "net": 30.0, "closed_at": "2026-09-22T15:00:00+00:00"},
        {"occ_symbol": "TSLA261218P00300000", "net": -10.0, "closed_at": "2026-09-22T16:00:00+00:00"}]}
    html = run_page(f"renderPaperStats({js(trades)}, null, null); __out=__els['paper-stats'].innerHTML;",
                    tmp_path=tmp_path)
    label = re.search(r"<dt>(Win rate[^<]*)</dt>", html)
    assert label and "ledger" in label.group(1) and "closed lot" in label.group(1), label and label.group(1)


def test_a_path_table_text_was_drawn_as_markup(tmp_path):
    row = {**_real_path_row(), "net_source": "<img src=x onerror=alert(1)>"}
    html = _paths(tmp_path, {"<b>x</b>": row})
    assert "<img" not in html and "<b>x</b>" not in html
