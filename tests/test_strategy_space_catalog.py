"""The strategy-space catalog: each test is named after the mistake it catches.

The triage table below is the pre-registered one (the build brief and docs/strategy-space.md
section 3). A change to a decision, a strategy id, a relevance score, a parameter or a warm-up
count must change it here too, on purpose.
"""

from __future__ import annotations

import collections
import re
from pathlib import Path
from types import MappingProxyType

import pytest

from tbot.shadow_learning.strategy_space import catalog as C
from tbot.shadow_learning.strategy_space import signals as S

ROOT = Path(__file__).resolve().parent.parent

# id -> (decision, strategy id, relevance)
TRIAGE = {
    "O01": ("ADAPT", "S-SMA2050D", 3), "O02": ("ADAPT", "S-RSI35D", 3),
    "O03": ("ADAPT", "S-RSI40D", 2), "O04": ("ADAPT", "S-PULLBACK", 4),
    "O05": ("ADAPT", "S-BRK20D", 3), "O06": ("SAME_AS", "S-SMA2050D", 3),
    "O07": ("SAME_AS", "S-BRK20D", 2), "O08": ("SAME_AS", "S-SMA2050D", 3),
    "O09": ("SAME_AS", "S-SMA2050D", 3), "O10": ("ADAPT", "S-RSI38D", 4),
    "O11": ("SAME_AS", "S-SMA2050D", 3), "O12": ("SAME_AS", "S-SMA2050D", 3),
    "O13": ("SAME_AS", "S-RSI35D", 5), "O14": ("NA", None, 1),
    "O15": ("ADAPT", "S-RSI30M5", 7), "O16": ("ADAPT", "S-BRK12M30", 6),
    "O17": ("NA", None, 1), "O18": ("SAME_AS", "S-SMA2050D", 3),
    "O19": ("ADAPT", "S-MOM126D", 2), "O20": ("ADAPT", "S-DON55D", 2),
    "W01": ("ADAPT", "S-SMA50200D", 2), "W02": ("SAME_AS", "S-SMA50200D", 1),
    "W03": ("ADAPT", "S-RSI35W", 6), "W04": ("NA", None, 2), "W05": ("NA", None, 1),
    "W06": ("NA", None, 3), "W07": ("ADAPT", "S-RSI35M15", 7),
    "W08": ("ADAPT", "S-EMA921M1", 5), "W09": ("ADAPT", "S-SMA1030H1", 4),
    "W10": ("SAME_AS", "S-SMA50200D", 2), "W11": ("NA", None, 2), "W12": ("NA", None, 1),
    "W13": ("NA", None, 5), "W14": ("NA", None, 3), "W15": ("NA", None, 1),
    "W16": ("NA", None, 2), "W17": ("SAME_AS", "S-SMA50200D", 2), "W18": ("NA", None, 2),
    "W19": ("NA", None, 1), "W20": ("NA", None, 1), "W21": ("ADAPT", "S-BB20D", 7),
    "W22": ("ADAPT", "S-MACDD", 7), "W23": ("SAME_AS", "S-MOM126D", 3),
    "W24": ("NA", None, 1), "W25": ("ADAPT", "S-MA63252D", 4),
    "WF01": ("METHOD", None, 0), "WF02": ("METHOD", None, 0), "WF03": ("METHOD", None, 0),
    "WF04": ("METHOD", None, 0), "WF05": ("METHOD", None, 0),
}

# strategy id -> (timeframe, warm-up bars, params): the gallery's numbers, section 3's table.
PARAMS = {
    "S-SMA2050D": ("1d", 51, {"fast": 20, "slow": 50}),
    "S-RSI35D": ("1d", 15, {"period": 14, "entry": 35, "mirror": 65}),
    "S-RSI40D": ("1d", 15, {"period": 14, "entry": 40, "mirror": 60}),
    "S-PULLBACK": ("1m", 51, {"sma": 50, "call_factor": 0.99, "put_factor": 1.01}),
    "S-BRK20D": ("1m", 20, {"window": 20, "call_factor": 1.002, "put_factor": 0.998}),
    "S-RSI38D": ("1d", 15, {"period": 14, "entry": 38, "mirror": 62}),
    "S-RSI30M5": ("5m", 15, {"period": 14, "entry": 30, "mirror": 70}),
    "S-BRK12M30": ("1m", 12, {"bars": 12, "call_factor": 1.001, "put_factor": 0.999}),
    "S-MOM126D": ("1d", 127, {"lookback": 126}),
    "S-DON55D": ("1d", 56, {"window": 55}),
    "S-SMA50200D": ("1d", 201, {"fast": 50, "slow": 200}),
    "S-RSI35W": ("1w", 15, {"period": 14, "entry": 35, "mirror": 65}),
    "S-RSI35M15": ("15m", 15, {"period": 14, "entry": 35, "mirror": 65}),
    "S-EMA921M1": ("1m", 21, {"fast": 9, "slow": 21}),
    "S-SMA1030H1": ("60m", 30, {"fast": 10, "slow": 30}),
    "S-BB20D": ("1d", 20, {"window": 20, "num_std": 2.0}),
    "S-MACDD": ("1d", 35, {"fast": 12, "slow": 26, "signal": 9}),
    "S-MA63252D": ("1d", 253, {"fast": 63, "slow": 252}),
}



def test_the_catalog_lost_or_duplicated_an_entry():
    ids = [e.id for e in C.CATALOG]
    assert len(C.CATALOG) == 50 and len(set(ids)) == 50
    assert ids == ([f"O{i:02d}" for i in range(1, 21)] + [f"W{i:02d}" for i in range(1, 26)]
                   + [f"WF{i:02d}" for i in range(1, 6)])
    assert collections.Counter(e.decision for e in C.CATALOG) == {
        "ADAPT": 18, "SAME_AS": 12, "NA": 15, "METHOD": 5}
    assert len({e.source_file for e in C.CATALOG}) == 50
    for e in C.CATALOG:
        family = {"O": "orders", "W": "weights"}.get(e.id[0], "wf")
        if e.id.startswith("WF"):
            family = "wf"
        assert re.fullmatch(rf"example_{family}_{re.sub(r'^[A-Z]+', '', e.id)}_[a-z0-9_]+\.py",
                            e.source_file), (e.id, e.source_file)
        assert e.source_url == ("https://github.com/QuantJourneyOrg/quantjourney-bt/blob/main/"
                                "strategies/" + e.source_file)


def test_the_triage_changed_without_the_table_changing():
    assert set(TRIAGE) == {e.id for e in C.CATALOG}
    for e in C.CATALOG:
        assert (e.decision, e.strategy_id, e.relevance) == TRIAGE[e.id], e.id


def test_the_non_signal_entries_were_marked_real():
    fake = {e.id for e in C.CATALOG if not e.real_signal}
    assert fake == {"O14", "W05", "W19", "W20", "WF01", "WF02", "WF03", "WF04", "WF05"}


def test_a_same_as_entry_pointed_at_a_strategy_that_is_not_adapted():
    adapted = {e.strategy_id for e in C.CATALOG if e.decision == "ADAPT"}
    assert len(adapted) == 18
    for e in C.CATALOG:
        if e.decision == "SAME_AS":
            assert e.strategy_id in adapted, e.id
            assert e.reason.strip(), f"{e.id}: a SAME_AS entry says why it is the same"
        elif e.decision in ("NA", "METHOD"):
            assert e.strategy_id is None and e.reason.strip(), e.id
        else:
            assert e.strategy_id is not None, e.id


def test_an_adapted_entry_had_no_spec_or_a_spec_cited_the_wrong_entries():
    assert len(C.SPECS) == 18
    assert [s.strategy_id for s in C.SPECS] == list(PARAMS)
    by_id = {s.strategy_id: s for s in C.SPECS}
    assert len(by_id) == 18
    for e in C.CATALOG:
        if e.decision == "ADAPT":
            assert e.strategy_id in by_id and e.id in by_id[e.strategy_id].from_ids
    for sid, s in by_id.items():
        mine = {e.id for e in C.CATALOG if e.strategy_id == sid}
        assert set(s.from_ids) == mine and len(s.from_ids) == len(mine), sid
        for fid in s.from_ids:
            assert C.entry(fid).decision in ("ADAPT", "SAME_AS")
        assert sum(1 for fid in s.from_ids if C.entry(fid).decision == "ADAPT") == 1


def test_a_parameter_or_warm_up_changed_from_the_gallery_and_the_table():
    for s in C.SPECS:
        timeframe, warmup, params = PARAMS[s.strategy_id]
        assert (s.timeframe, s.warmup_bars, dict(s.params)) == (timeframe, warmup, params), \
            s.strategy_id
        assert s.call_rule.strip() and s.put_rule.strip() and s.call_rule != s.put_rule
    assert set(S._FAMILY) == set(PARAMS), "every spec needs a computation and vice versa"


def test_a_spec_called_for_a_timeframe_the_builders_do_not_make():
    from tbot.shadow_learning.strategy_space.types import INTRADAY

    assert {s.timeframe for s in C.SPECS} <= INTRADAY | {"1d", "1w"}


def test_the_gallery_fields_were_left_empty_or_the_lines_were_not_citations():
    for e in C.CATALOG:
        for text in (e.title, e.gallery_logic, e.gallery_bars, e.gallery_instrument,
                     e.source_lines):
            assert text.strip(), (e.id, "empty field")
        assert 0 <= e.relevance <= 9
        parts = [p.strip() for p in e.source_lines.split(";")]
        assert parts, e.id
        for part in parts:
            m = re.fullmatch(r"(?:docstring )?(\d+)(?:-(\d+))? \S.*", part)
            assert m, (e.id, part)
            lo, hi = int(m.group(1)), int(m.group(2) or m.group(1))
            assert 1 <= lo <= hi <= 160, (e.id, part)


def test_the_source_wins_deviations_were_not_recorded_on_their_entries():
    assert "CLOSE" in C.entry("O05").reason and "line 80" in C.entry("O05").reason
    assert "DAILY" in C.entry("W03").reason and "line 78" in C.entry("W03").reason
    assert "ddof=1" in C.entry("W21").reason and "line 51" in C.entry("W21").reason
    assert "adjust=False" in C.entry("W22").reason and "49-52" in C.entry("W22").reason
    assert C.entry("O14").reason.startswith("no signal: it fires on a bar count")
    assert "walk-forward" in C.entry("WF01").reason
    assert C.entry("W04").reason == "cross-sectional: ranks many assets"


def test_the_bot_strategies_read_a_tab_or_endpoint_that_does_not_exist():
    assert [b.id for b in C.BOT_STRATEGIES] == ["BOT-DRIVE", "BOT-MACDRSI", "BOT-LONGTERM",
                                                "BOT-DESK"]
    html = (ROOT / "src/tbot/web/static/index.html").read_text()
    tabs = re.search(r"const TABS=\[([^\]]*)\]", html)
    assert tabs, "the page's TABS list moved"
    known = set(re.findall(r'"([a-z]+)"', tabs.group(1)))
    api = (ROOT / "src/tbot/web/api.py").read_text()
    for b in C.BOT_STRATEGIES:
        assert b.tab in known, (b.id, b.tab, known)
        assert f'"{b.endpoint}"' in api, (b.id, b.endpoint)
        assert b.title.strip() and b.logic.strip() and b.logic.endswith(".")
    assert {b.endpoint for b in C.BOT_STRATEGIES} == {
        "/api/opening_drive", "/api/macd_rsi", "/api/long_term", "/api/signals"}


# Which tab each bot strategy links to. A tab that exists is not enough: remapping BOT-DESK
# from "learning" to "home" passed a test that only asked whether the tab was a tab.
# UI-8 step 1 (2026-11-05): twelve tabs became two ("paper", "shadow"); the opening drive,
# MACD/RSI and the long-term strategy each have their real panel on Paper Trading, the signal
# desk's ranking table sits on Shadow/Learning.
TAB_OF = {"BOT-DRIVE": "paper", "BOT-MACDRSI": "paper", "BOT-LONGTERM": "paper",
          "BOT-DESK": "shadow"}
# The element that shows each strategy on the page. The opening drive is a chip in the header,
# above every pane, so it is visible on all tabs and its natural home is Paper Trading.
SHOWN_BY = {"BOT-MACDRSI": 'id="macdrsi-sec"', "BOT-LONGTERM": 'id="t-longterm"',
            "BOT-DESK": 'id="t-signals"'}


def test_a_bot_strategy_linked_to_a_tab_that_does_not_show_it():
    assert {b.id: b.tab for b in C.BOT_STRATEGIES} == TAB_OF
    html = (ROOT / "src/tbot/web/static/index.html").read_text()
    panes = [(m.start(), m.group(1))
             for m in re.finditer(r'<div class="pane" id="pane-([a-z]+)"', html)]
    assert panes, "the page's panes moved"

    def pane_of(marker: str) -> str | None:
        at = html.index(marker)
        before = [name for start, name in panes if start < at]
        return before[-1] if before else None

    for strategy_id, marker in SHOWN_BY.items():
        assert pane_of(marker) == TAB_OF[strategy_id], (strategy_id, marker)
    assert pane_of('id="c-drive"') is None, "the drive chip moved into a pane"


def test_the_drive_was_described_as_firing_once_a_day():
    # The paper default is 15 fires a day and a prod profile is clamped to 1 (`tbot.config`).
    # The page said "Once a day", copied from the module docstring of the drive.
    from tbot import config

    drive = next(b for b in C.BOT_STRATEGIES if b.id == "BOT-DRIVE")
    paper = config.DEFAULTS["opening_drive_max_fires_per_day"]
    prod = config.PROD_CEILINGS["opening_drive_max_fires_per_day"]
    assert prod == 1, "the text below says once a day on a prod profile: change both"
    assert "opening_drive_max_fires_per_day" in drive.logic
    assert f"{paper} times a day on paper" in drive.logic
    assert "once a day on a prod profile" in drive.logic
    assert not drive.logic.startswith("Once a day")


def test_a_pre_registered_parameter_was_changed_in_a_running_process():
    # A frozen dataclass does not freeze a dict inside it: this used to succeed and stick.
    for s in C.SPECS:
        assert isinstance(s.params, MappingProxyType), s.strategy_id
    s = C.spec("S-RSI35D")
    with pytest.raises(TypeError):
        s.params["entry"] = 99      # type: ignore[index]
    with pytest.raises(TypeError):
        del s.params["entry"]       # type: ignore[attr-defined]
    assert dict(C.spec("S-RSI35D").params) == PARAMS["S-RSI35D"][2]
    source = {"period": 14.0}
    made = C._s("S-X", (), "1d", "call", "put", source, 15)
    source["period"] = 99.0
    assert made.params["period"] == 14.0, "the spec must not share the caller's dict"


def test_an_unknown_id_was_looked_up_without_an_error():
    assert C.entry("O01").id == "O01" and C.spec("S-MACDD").strategy_id == "S-MACDD"
    for bad in ("O21", "o01", "", "WF06", "S-MACDD"):
        with pytest.raises(KeyError):
            C.entry(bad)
    for bad in ("S-NOPE", "O01", "", "s-macdd"):
        with pytest.raises(KeyError):
            C.spec(bad)

