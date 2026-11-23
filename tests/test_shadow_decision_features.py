"""The raw decision-time feature capture (RAW-FEATURE-CAPTURE, 7 Nov 2026).

The operator's own words: "can you store all these values... at what time, at what price, and
all these parameters... so that in the future we can make it to learn." Phase 1 of the
per-strategy learning loop (`parameter_tuner.register_measured_target`) found it could not
compute a real target for any entry-side knob because the raw RSI/ADX/move value that actually
drove a decision was discarded at the write site -- only a derived `confidence` scalar survived.
This is the fix: a new sibling table, `shadow_decision_features`, written by the SAME function
that writes `shadow_prediction` (`record_shadow_candidate`'s new `features` argument), under the
same natural key, the same pattern `shadow_prediction_context` already established.

Write-only infrastructure as of this commit: nothing reads this table into any decision.
"""
from __future__ import annotations

import ast
import datetime as dt
import pathlib
import sqlite3

import pytest

from tbot.data.chain import OptionQuote
from tbot.learning.shadow import decision_features, record_forward_cycle
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.rules import RiskDecision
from tbot.storage.db import connect, migrate

ROOT = pathlib.Path(__file__).resolve().parents[1]
SRC = ROOT / "src" / "tbot"

AT = dt.datetime(2026, 11, 9, 10, 0, tzinfo=ET)


@pytest.fixture()
def conn(tmp_path):
    c = connect(tmp_path / "tbot.sqlite3")
    migrate(c)
    yield c
    c.close()


def _quote(**overrides) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA261113C00400000", root="TSLA",
        expiry=dt.date(2026, 11, 13), right="C", strike=400.0,
        bid=1.0, ask=1.1, bid_size=10.0, ask_size=10.0, last=1.05,
        volume=321.0, open_interest=4567.0, iv=0.5,
        delta=0.4, gamma=0.02, theta=-0.05, vega=0.1,
    )
    base.update(overrides)
    return OptionQuote(**base)


def _candidate_row(conn, *, meta: dict, quote: OptionQuote | None = None,
                   quote_age_s: float = 0.0, underlying_age_s: float = 0.0):
    """Run a single candidate through the real recording path and return its
    ``shadow_decision_features`` row (or ``None`` if nothing was written)."""
    from tbot.engine import CycleResult

    q = quote or _quote()
    intent = OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                        limit_price=q.ask, submitted_at=AT, meta=meta,
                        quote_age_s=quote_age_s, underlying_age_s=underlying_age_s)
    decision = RiskDecision(allowed=True, verdicts=[])
    result = CycleResult(at=AT, level=Level.L4_FULL, market_open=True,
                         priced_candidates=[(intent, decision)])
    written = record_forward_cycle(conn, result, config={}, spot=400.0,
                                   spot_source="test")
    assert written == 1
    row = conn.execute(
        "SELECT * FROM shadow_decision_features WHERE cycle_at = ? AND occ_symbol = ?",
        (AT.astimezone(dt.UTC).isoformat(), q.occ_symbol)).fetchone()
    return row


def test_the_table_exists_with_every_column_the_writer_uses(conn):
    cols = {r[1] for r in conn.execute("PRAGMA table_info(shadow_decision_features)")}
    expected = {
        "cycle_at", "occ_symbol", "signal", "market_date",
        "od_move", "od_session_open", "od_last", "od_why", "od_bar_age_s", "od_in_window",
        "od_quote_age_s", "od_underlying_age_s", "od_macd_hist", "od_ema", "od_rsi",
        "od_close", "od_bars", "od_adx",
        "mr_rsi", "mr_rsi_prev", "mr_macd", "mr_signal", "mr_hist", "mr_hist_prev",
        "mr_hist_prev2", "mr_adx", "mr_move_pct", "mr_move_mult",
        "ss_strength", "ss_bound", "ss_mean", "ss_sd", "ss_n", "ss_score",
        "volume", "open_interest", "recorded_at",
    }
    assert expected <= cols, f"missing columns: {expected - cols}"


def test_an_opening_drive_candidate_populates_od_and_leaves_mr_null(conn):
    meta = {
        "strategy": "opening_drive",
        "drive": {"direction": "up", "move": 0.004, "session_open": 400.0, "last": 401.6,
                  "why": "opening drive +0.40% from the open: chart agrees",
                  "bar_age_s": 7.5, "in_window": True,
                  "chart": {"macd_hist": 0.12, "ema": 399.5, "rsi": 61.0, "close": 401.6,
                            "bars": 14},
                  "trend": {"adx": 23.4}},
    }
    row = _candidate_row(conn, meta=meta, quote_age_s=3.2, underlying_age_s=1.1)
    assert row["od_move"] == pytest.approx(0.004)
    assert row["od_session_open"] == pytest.approx(400.0)
    assert row["od_last"] == pytest.approx(401.6)
    assert row["od_why"] == "opening drive +0.40% from the open: chart agrees"
    assert row["od_bar_age_s"] == pytest.approx(7.5)
    assert row["od_in_window"] == 1
    assert row["od_quote_age_s"] == pytest.approx(3.2)
    assert row["od_underlying_age_s"] == pytest.approx(1.1)
    assert row["od_macd_hist"] == pytest.approx(0.12)
    assert row["od_ema"] == pytest.approx(399.5)
    assert row["od_rsi"] == pytest.approx(61.0)
    assert row["od_close"] == pytest.approx(401.6)
    assert row["od_bars"] == 14
    assert row["od_adx"] == pytest.approx(23.4)
    for col in ("mr_rsi", "mr_rsi_prev", "mr_macd", "mr_signal", "mr_hist",
                "mr_hist_prev", "mr_hist_prev2", "mr_adx", "mr_move_pct", "mr_move_mult",
                "ss_strength", "ss_bound", "ss_mean", "ss_sd", "ss_n", "ss_score"):
        assert row[col] is None, f"{col} should be NULL for an opening_drive row"


def test_opening_drive_maximal_capture_fields_are_null_not_fabricated_when_unknown(conn):
    """CLAUDE.md section 2: a cycle whose ``DriveReading`` carries no ``why``/``bar_age_s``
    and whose ``in_window`` is ``False`` (a valid, real reading -- outside the window is a
    real fact, not an unknown) must round-trip exactly, and a cycle built with NO real
    ``OrderIntent`` age fields (the confidence-refusal counterfactual's own shape) must leave
    ``od_quote_age_s``/``od_underlying_age_s`` NULL rather than a fabricated 0.0."""
    meta = {
        "strategy": "opening_drive",
        "drive": {"direction": "up", "move": 0.004, "session_open": 400.0, "last": 401.6,
                  "in_window": False},
    }
    out = decision_features(meta, _quote())
    assert out["od_why"] is None
    assert out["od_bar_age_s"] is None
    assert out["od_in_window"] is False
    assert out["od_quote_age_s"] is None
    assert out["od_underlying_age_s"] is None
    row = _candidate_row(conn, meta=meta)
    assert row["od_why"] is None
    assert row["od_bar_age_s"] is None
    assert row["od_in_window"] == 0
    # `_candidate_row`'s own default `quote_age_s=0.0`/`underlying_age_s=0.0` is a REAL
    # OrderIntent's real reading (every real intent carries a float, never None) -- it is
    # written through, not fabricated, and is the honest value for a real order built with
    # no measured age.
    assert row["od_quote_age_s"] == pytest.approx(0.0)
    assert row["od_underlying_age_s"] == pytest.approx(0.0)


def test_a_macd_rsi_candidate_populates_mr_and_leaves_od_null(conn):
    meta = {
        "strategy": "macd_rsi",
        "macd_rsi": {"side": "call", "signal": "bull_cross", "rsi": 55.0, "rsi_prev": 48.0,
                    "macd": 0.3, "macd_signal": 0.25, "hist": 0.05, "hist_prev": 0.02,
                    "hist_prev2": -0.01, "adx": 19.0, "move_pct": 1.2, "move_mult": 2.1},
    }
    row = _candidate_row(conn, meta=meta)
    assert row["mr_rsi"] == pytest.approx(55.0)
    assert row["mr_rsi_prev"] == pytest.approx(48.0)
    assert row["mr_macd"] == pytest.approx(0.3)
    assert row["mr_signal"] == pytest.approx(0.25)
    assert row["mr_hist"] == pytest.approx(0.05)
    assert row["mr_hist_prev"] == pytest.approx(0.02)
    assert row["mr_hist_prev2"] == pytest.approx(-0.01)
    assert row["mr_adx"] == pytest.approx(19.0)
    assert row["mr_move_pct"] == pytest.approx(1.2)
    assert row["mr_move_mult"] == pytest.approx(2.1)
    for col in ("od_move", "od_session_open", "od_last", "od_macd_hist", "od_ema",
                "od_rsi", "od_close", "od_bars", "od_adx",
                "ss_strength", "ss_bound", "ss_mean", "ss_sd", "ss_n", "ss_score"):
        assert row[col] is None, f"{col} should be NULL for a macd_rsi row"


def test_macd_rsi_maximal_capture_fields_are_null_not_fabricated_when_unknown(conn):
    """CLAUDE.md section 2: a macd_rsi cycle whose ``Decision``/``BarReading`` carries no
    ``reason``/``bar_ts``/``closes_at``/``age_s``/``slot_ts`` and whose ``in_window`` is
    ``False`` and ``holes`` is ``0`` (real, measured facts -- outside the window and zero
    holes are real readings, not unknowns) must round-trip exactly: the real falsy values
    survive as themselves and the genuinely absent fields read back NULL, never a fabricated
    ``0``, ``""``, or ``False``."""
    meta = {
        "strategy": "macd_rsi",
        "macd_rsi": {"side": "call", "signal": "bull_cross", "rsi": 55.0, "rsi_prev": 48.0,
                    "macd": 0.3, "macd_signal": 0.25, "hist": 0.05, "hist_prev": 0.02,
                    "hist_prev2": -0.01, "adx": 19.0, "move_pct": 1.2, "move_mult": 2.1,
                    "in_window": False, "holes": 0},
    }
    out = decision_features(meta, _quote())
    assert out["mr_reason"] is None
    assert out["mr_bar_ts"] is None
    assert out["mr_closes_at"] is None
    assert out["mr_age_s"] is None
    assert out["mr_slot_ts"] is None
    assert out["mr_in_window"] is False
    assert out["mr_holes"] == 0
    row = _candidate_row(conn, meta=meta)
    assert row["mr_reason"] is None
    assert row["mr_bar_ts"] is None
    assert row["mr_closes_at"] is None
    assert row["mr_age_s"] is None
    assert row["mr_slot_ts"] is None
    assert row["mr_in_window"] == 0
    assert row["mr_holes"] == 0


def test_a_strategy_space_candidate_populates_ss_and_leaves_od_and_mr_null(conn):
    meta = {
        "strategy": "strategy_space",
        "strategy_space": {"strategy_id": "S-RSI30M5", "side": "call", "tier": "underlying",
                           "n": 60, "score": 1.4, "signal_key": "S-RSI30M5:call",
                           "strength": 0.9, "bound": 0.15, "mean": 0.3, "sd": 0.2},
    }
    row = _candidate_row(conn, meta=meta)
    assert row["ss_strength"] == pytest.approx(0.9)
    assert row["ss_bound"] == pytest.approx(0.15)
    assert row["ss_mean"] == pytest.approx(0.3)
    assert row["ss_sd"] == pytest.approx(0.2)
    assert row["ss_n"] == 60
    assert row["ss_score"] == pytest.approx(1.4)
    for col in ("od_move", "od_session_open", "od_last", "od_macd_hist", "od_ema",
                "od_rsi", "od_close", "od_bars", "od_adx",
                "mr_rsi", "mr_rsi_prev", "mr_macd", "mr_signal", "mr_hist",
                "mr_hist_prev", "mr_hist_prev2", "mr_adx", "mr_move_pct", "mr_move_mult"):
        assert row[col] is None, f"{col} should be NULL for a strategy_space row"


def test_strategy_space_with_no_raw_reading_is_null_not_zero(conn):
    """Data honesty (CLAUDE.md section 2): a strategy_space candidate whose evidence carried no
    finite bound/mean/sd (e.g. an upstream reading that could not be computed) writes NULL, never
    a fabricated 0.0 -- the same rule `_number` already enforces for every other column here."""
    meta = {
        "strategy": "strategy_space",
        "strategy_space": {"strategy_id": "S-RSI30M5", "side": "call", "n": 60,
                           "score": 1.4, "strength": None, "bound": None, "mean": None,
                           "sd": None},
    }
    row = _candidate_row(conn, meta=meta)
    assert row["ss_strength"] is None
    assert row["ss_bound"] is None
    assert row["ss_mean"] is None
    assert row["ss_sd"] is None
    assert row["ss_n"] == 60
    assert row["ss_score"] == pytest.approx(1.4)


def test_volume_and_open_interest_populate_for_every_signal(conn):
    q = _quote(volume=777.0, open_interest=8888.0)
    row = _candidate_row(conn, meta={"strategy": "signal_desk"}, quote=q)
    assert row["volume"] == pytest.approx(777.0)
    assert row["open_interest"] == pytest.approx(8888.0)
    # No raw drive/macd_rsi/strategy_space reading -- none of the three sub-dicts is in meta --
    # so all three sides are NULL, not a fabricated zero.
    assert row["od_move"] is None
    assert row["mr_rsi"] is None
    assert row["ss_strength"] is None


def test_unknown_volume_or_open_interest_is_null_not_zero(conn):
    q = _quote(volume=0.0, open_interest=0.0, volume_known=False, open_interest_known=False)
    row = _candidate_row(conn, meta={"strategy": "opening_drive"}, quote=q)
    assert row["volume"] is None
    assert row["open_interest"] is None


def test_decision_features_flattens_meta_directly():
    """Unit-level check of the flattening helper itself, independent of the DB round trip."""
    meta = {"drive": {"move": 0.01, "why": "opening drive +1.00% from the open",
                      "bar_age_s": 4.0, "in_window": True,
                      "chart": {"rsi": 70.0}, "trend": {"adx": 30.0}},
           "macd_rsi": {"rsi": 40.0},
           "strategy_space": {"strength": 0.8, "bound": 0.12, "mean": 0.25, "sd": 0.18,
                              "n": 45, "score": 1.1}}
    q = _quote()
    out = decision_features(meta, q, quote_age_s=2.5, underlying_age_s=0.8)
    assert out["od_move"] == 0.01
    assert out["od_why"] == "opening drive +1.00% from the open"
    assert out["od_bar_age_s"] == 4.0
    assert out["od_in_window"] is True
    assert out["od_quote_age_s"] == 2.5
    assert out["od_underlying_age_s"] == 0.8
    assert out["od_rsi"] == 70.0
    assert out["od_adx"] == 30.0
    assert out["mr_rsi"] == 40.0
    assert out["ss_strength"] == 0.8
    assert out["ss_bound"] == 0.12
    assert out["ss_mean"] == 0.25
    assert out["ss_sd"] == 0.18
    assert out["ss_n"] == 45
    assert out["ss_score"] == 1.1
    assert out["volume"] == q.volume
    assert out["open_interest"] == q.open_interest


def test_decision_features_defaults_the_new_age_fields_to_none():
    """The confidence-refusal counterfactual's own call shape (no `quote_age_s`/
    `underlying_age_s` keyword) must read `None`, not a fabricated `0.0`."""
    out = decision_features({"drive": {"move": 0.01}}, _quote())
    assert out["od_quote_age_s"] is None
    assert out["od_underlying_age_s"] is None


# ----------------------------------------------------- only a reviewed display reader exists
NEEDLE = "shadow_decision_features"
WRITERS = {"src/tbot/storage/shadow.py", "src/tbot/learning/shadow.py"}
"""The low-level writer (`_write_decision_features`, `_FEATURE_COLUMNS`), the public flattener
that builds the `features` mapping (`decision_features`, called from `record_forward_cycle` and,
since OPENING-DRIVE-SHADOW-GAP (9 Nov 2026), from `record_confidence_refusal` too -- made public,
no longer `_decision_features`, for exactly that second caller), and -- same file -- the display
reader `load_decision_features` (RAW-FEATURE-CAPTURE-DISPLAY, 8 Nov 2026)."""

DISPLAY_READERS = {"src/tbot/web/api.py", "src/tbot/research/eod_review.py"}
"""Read-only dashboard display code that joins `load_decision_features`'s output onto a trade
entry for `GET /api/strategy_boxes` (`_feature_readout`, `_shadow_strategy_box`). This is a
per-trade READOUT for a human to look at, never an input to any decision -- CLAUDE.md section 7
(the dashboard cannot act) already guards the direction this could go wrong in.

`tbot.research.eod_review` (S-C4, 20 Nov 2026) reads `od_move` of the drive's what-if rows into a
REPORT table by size of move: the review writes one report file, sets no value, and no tuning line
reads the table (`tests/test_eod_review_what_if_gradient.py::test_the_gradient_never_reached_a_tuning_line`)."""

TUNER_READERS = {"src/tbot/learning/parameter_tuner.py"}
"""`_opening_drive_move_threshold_target` (8 Nov 2026), the first real
`register_measured_target` method this table's own docstring anticipated -- the whole
reason the test's own failure message says "update this test deliberately when that
happens." Not a `DISPLAY_READER` (nothing renders this to a human) and not a decision path
either: it reads the table to compute a *proposal*, written to `strategy_parameter_proposal`
and never applied by this module (CLAUDE.md section 3; `tests/
test_parameter_tuner_cannot_reach_the_live_desk.py` proves no live-order-path module can
ever reach it)."""

ADVISORY_READERS = {"src/tbot/llm/daily_review_inputs.py"}
"""`ReviewInputsDoor.closed_trades` (COUNCIL-DISCUSSION, 9 Nov 2026) joins each closed
trade to its own entry-decision reading here -- the operator's own explicit ask, to
discuss "what made this fire, and does that look right" per trade, not just a dollar
outcome with no reading behind it. Same non-decision guarantee as `DISPLAY_READERS`,
for an LLM-advisory prompt instead of a dashboard panel: the reading only ever reaches
a free-text, logged-only model reply (`tbot.llm.daily_review_discussion`), never a
settings row or a decision input -- proven the same way `DISPLAY_READERS`' own claim is
proven, by `tests/test_daily_review_discussion_cannot_reach_the_live_desk.py`'s AST
import-closure check rather than by this docstring alone."""

SCHEMA_READERS = {"src/tbot/storage/db.py"}
"""`_migrate_v13` (STRATEGY-SPACE-FEATURES-MIGRATION, 9 Nov 2026) names the table only to
`ALTER TABLE ... ADD COLUMN` the six `ss_*` columns `schema.sql` had already declared but no
migration ever added to an existing database -- pure DDL, never a row's VALUE, never a
decision. Not a `DISPLAY_READER`/`TUNER_READER`/`ADVISORY_READER`: it is schema machinery,
the same category `schema.sql`'s own `CREATE TABLE` already sits in (that file is never
scanned here at all, since this scan is `*.py`-only) -- this is its one `.py`-file
counterpart."""

REVIEW_PROPOSAL_READERS = {"scripts/daily_rule_review.py"}
"""The offline daily review (DR-LEARN, wave 4, 23 Nov 2026; reviewed, and checked by its independent verifier). It loads
`tbot.research.eod_review.load_move_features` and `load_decision_features` (the script names this table as the label of
those two loads). The move at the fire is NOT display only: the script passes it into
`tbot.research.rule_review.build_split_inputs`, and split S1 uses it to choose a PROPOSED shadow step. A step is applied only
after the operator approves the day's list (`scripts/approve_shadow_steps.py`) and then only by `scripts/apply_shadow_step.py`,
on shadow settings only, never a paper key. The decision features feed the day file's trade-book cards (display). So
`eod_review.load_move_features`, listed under `DISPLAY_READERS`, now also feeds these proposals through this script. Not a
decision path of the bot: it is a script the bot does not run, and no module of the order path imports the review
(`tests/test_rule_review_cannot_reach_the_live_desk.py`). Added deliberately at the wave-4 join (join fix F)."""

DECISION_PATH_FILES = (
    "src/tbot/engine.py", "src/tbot/paper_trading/compute/long_term.py",
    "src/tbot/shadow_learning/compute/opening_drive.py", "src/tbot/shadow_learning/compute/macd_rsi.py",
    "src/tbot/compute/contract_selection.py",
)
"""The modules that actually decide something. None of these may mention the table -- a decision
reader is the thing this test exists to catch, named explicitly rather than only by exclusion."""


def test_nothing_reads_the_raw_feature_table_into_a_decision_yet():
    found = set()
    for base in (SRC, ROOT / "scripts"):
        for p in base.rglob("*.py"):
            if NEEDLE in p.read_text():
                found.add(str(p.relative_to(ROOT)))
    allowed = WRITERS | DISPLAY_READERS | TUNER_READERS | ADVISORY_READERS | SCHEMA_READERS | REVIEW_PROPOSAL_READERS
    extra = found - allowed
    assert not extra, (
        f"a new reader of shadow_decision_features decided something about it, with no "
        f"review: {sorted(extra)}. This table may only be read for display "
        f"(`DISPLAY_READERS`), by a reviewed parameter_tuner measured-target method "
        f"(`TUNER_READERS`), or by a reviewed LLM-advisory prompt builder "
        f"(`ADVISORY_READERS`) -- update this test deliberately when a new one lands, "
        f"don't let it drift in unreviewed.")
    for path in DECISION_PATH_FILES:
        full = ROOT / path
        if full.exists():
            assert NEEDLE not in full.read_text(), (
                f"{path} is a decision path and must never read shadow_decision_features")


def test_load_decision_features_reads_back_exactly_what_was_written(conn):
    from tbot.storage.shadow import load_decision_features

    meta = {"strategy": "opening_drive",
           "drive": {"move": 0.004, "why": "opening drive +0.40% from the open",
                     "bar_age_s": 9.0, "in_window": True,
                     "chart": {"rsi": 61.0}, "trend": {"adx": 23.4}}}
    row = _candidate_row(conn, meta=meta, quote_age_s=5.0, underlying_age_s=2.0)
    out = load_decision_features(conn)
    key = (row["cycle_at"], row["occ_symbol"])
    assert key in out
    assert out[key]["signal"] == "opening_drive"
    assert out[key]["od_move"] == pytest.approx(0.004)
    assert out[key]["od_why"] == "opening drive +0.40% from the open"
    assert out[key]["od_bar_age_s"] == pytest.approx(9.0)
    assert out[key]["od_in_window"] == 1
    assert out[key]["od_quote_age_s"] == pytest.approx(5.0)
    assert out[key]["od_underlying_age_s"] == pytest.approx(2.0)
    assert out[key]["od_rsi"] == pytest.approx(61.0)
    assert out[key]["od_adx"] == pytest.approx(23.4)
    assert out[key]["mr_rsi"] is None

    # The None case: a row with no why/bar_age_s/in_window reading at all round-trips as NULL,
    # not a fabricated value (CLAUDE.md section 2).
    none_meta = {"strategy": "opening_drive", "drive": {"move": 0.001}}
    none_row = _candidate_row(conn, meta=none_meta,
                              quote=_quote(occ_symbol="TSLA261113C00420000"))
    none_out = load_decision_features(conn)
    none_key = (none_row["cycle_at"], none_row["occ_symbol"])
    assert none_out[none_key]["od_why"] is None
    assert none_out[none_key]["od_bar_age_s"] is None
    assert none_out[none_key]["od_in_window"] is None


def test_load_decision_features_filters_by_signal(conn):
    from tbot.storage.shadow import load_decision_features

    _candidate_row(conn, meta={"strategy": "opening_drive"})
    _candidate_row(conn, meta={"strategy": "macd_rsi"},
                   quote=_quote(occ_symbol="TSLA261113C00410000"))
    assert len(load_decision_features(conn)) == 2
    only_mr = load_decision_features(conn, signal="macd_rsi")
    assert len(only_mr) == 1
    assert next(iter(only_mr.values()))["signal"] == "macd_rsi"


def test_load_decision_features_is_empty_not_an_error_on_an_unmigrated_ledger():
    from tbot.storage.shadow import load_decision_features

    bare = sqlite3.connect(":memory:")
    assert load_decision_features(bare) == {}


def test_the_flattener_is_not_itself_dead_code():
    """`decision_features` has real callers (`record_forward_cycle`, and since
    OPENING-DRIVE-SHADOW-GAP `record_confidence_refusal`) -- confirmed by AST, not by the
    function simply existing with passing unit tests above it."""
    tree = ast.parse((SRC / "learning" / "shadow.py").read_text())
    calls = [n.func.id for n in ast.walk(tree)
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)]
    assert calls.count("decision_features") >= 1
