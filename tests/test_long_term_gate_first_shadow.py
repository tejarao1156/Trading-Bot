"""LONG-TERM-GATE-FIRST-SHADOW (wave 3, row 17), engine side: ``Engine._gate_first_look``.

The mistakes they guard: the shadow moving a decision (an order, a refusal, an error text, a prediction
row), an alternative leaking into the learners' input, an alternative judged on another clock or another
account than the live pick, a fault in the shadow ending the cycle, the record running on prod, and a
second order site.

Alternatives are handed to the engine the way the proposer hands them: ``result.long_term_alternatives``.
The live pick is refused by R21 (the $2,000 envelope: four held lots of $400 each) and the cheaper
alternative passes every rule.
"""
from __future__ import annotations

import dataclasses
import datetime as dt
import logging

import tbot.engine as engine_module
from tbot.data.chain import ChainSnapshot
from tbot.market_calendar import ET
from tbot.paper_trading.risk.long_term_gate_first import GateFirstAlternatives
from tbot.paper_trading.storage.long_term_log import LongTermLog
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.risk.portfolio import Portfolio
from tbot.risk.rules import LONG_TERM
from tests._order_sites import assert_order_sites
from tests.test_long_term_capital_envelope import OPEN, OPENED_EARLIER, _cfg, _engine
from tests.test_long_term_exit_isolation import bought
from tests.test_risk_rules import quote

GF = "long_term_gate_first_shadow_enabled"
HELD = [f"TSLA260925C00{400 + 10 * n}000" for n in range(4)]    # four held calls at $400
HELD_PUTS = [f"TSLA260925P00{340 + 5 * n}000" for n in range(4)]
LIVE_OCC = "TSLA260925C00450000"                                 # $500: R21 refuses it ($1,600 + $500 > $2,000)
ALT_OCC = "TSLA260925C00460000"                                  # $300: R21 allows it ($1,900)


def _intent(occ: str, ask: float, *, right: str = "C", age: float = 10.0,
            tier: str | None = None, carried: bool | None = None,
            submitted_at: dt.datetime = OPEN) -> OrderIntent:
    spread = 0.10 if ask >= 5.0 else 0.05
    q = quote(occ_symbol=occ, expiry=dt.date(2026, 9, 25), strike=450.0 if right == "C" else 340.0,
              right=right, bid=round(ask - spread, 2), ask=ask, last=ask, delta=0.35 if right == "C" else -0.35,
              open_interest=500)
    return OrderIntent(
        legs=[Leg(quote=q, side=Side.BUY)], quantity=1, limit_price=ask, submitted_at=submitted_at,
        profit_target=round(0.15 * ask * 100.0, 2), quote_age_s=age, underlying_age_s=5.0,
        meta={"strategy": LONG_TERM, "direction": "up" if right == "C" else "down",
              "long_term": {"direction": "up" if right == "C" else "down", "book_tier": tier,
                            "carried": carried, "quote_age_s": age}})


def _alt(n: int, ask: float = 3.00, **kw) -> OrderIntent:
    return _intent(f"TSLA260925C00{500 + n}000", ask, **kw)


def _build(*, alts, live=None, held=None, cfg=None, hook_side="call", ranked_total=None):
    live = live or _intent(LIVE_OCC, 5.00)
    held = HELD if held is None else held
    pf = Portfolio(starting_cash=10_000.0)
    ltlog = LongTermLog(path=None)
    marks = {}
    for occ in held:
        bought(pf, occ, 4.00, OPENED_EARLIER)
        ltlog.note_entry(dt.date(2026, 8, 20), occ=occ, filled_at=OPENED_EARLIER, side=hook_side, qty=1)
        marks[occ] = 4.00
    quotes = [live.legs[0].quote] + [a.legs[0].quote for a in alts]
    snap = ChainSnapshot(source="cboe", snapshot_ts=OPEN, ingest_ts=OPEN, spot=372.80, quotes=quotes)

    def propose(_snap, _clusters, result):
        result.long_term_alternatives = GateFirstAlternatives(
            intents=tuple(alts), ranked_total=ranked_total or 1 + len(alts))
        return [live]

    cfg = {**_cfg(), GF: True, "profile": "paper"} if cfg is None else cfg
    eng = _engine(pf, snap, ltlog, cfg, marks, propose=propose)
    return eng


def _tick(**kw):
    eng = _build(**kw)
    return eng, eng.tick(OPEN)


def _shape(result):
    """Everything a decision, an order, a refusal or a record could read of a cycle."""
    return {
        "orders": [(o.intent.legs[0].quote.occ_symbol, o.idempotency_key,
                    o.intent.limit_price) for o in result.orders],
        "decisions": [(d.allowed, tuple(d.reason_codes), tuple(v.detail for v in d.failures))
                      for d in result.decisions],
        "priced": [(i.legs[0].quote.occ_symbol, d.allowed, tuple(d.reason_codes))
                   for i, d in result.priced_candidates],
        "errors": list(result.errors),
        "candidates": result.candidates,
    }


# ------------------------------------------------------------------------------------- the record
def test_the_gate_first_pick_was_recorded_when_the_live_pick_was_refused():
    _, result = _tick(alts=[_alt(0, tier="warm", carried=False, age=12.5)])
    look = result.long_term_gate_first
    assert look is not None, "the shadow wrote no record on a cycle with a refused live pick"
    assert (look.live_occ, look.live_allowed) == (LIVE_OCC, False)
    assert "R21" in look.live_refusing
    assert look.first_allowed_occ == "TSLA260925C00500000" and look.first_allowed_rank == 2
    assert (look.n_examined, look.n_ranked, look.walk_end) == (1, 2, "found")
    assert look.first_allowed_ask == 3.00 and look.first_allowed_quote_age_s == 12.5
    assert look.first_allowed_book_tier == "warm" and look.first_allowed_carried is False
    assert look.cycle_at == OPEN and look.market_date == dt.date(2026, 9, 3)
    assert look.direction == "up"
    assert not [o for o in result.orders if not (o.intent.meta or {}).get("exit")], "the shadow bought"


def test_unknown_provenance_stays_none_on_the_record():
    """No tier and no carried flag in the alternative's meta: the record says None, never "not carried"."""
    alt = dataclasses.replace(_alt(0), meta={"strategy": LONG_TERM})
    _, result = _tick(alts=[alt])
    look = result.long_term_gate_first
    assert look.first_allowed_occ == "TSLA260925C00500000"
    assert look.first_allowed_book_tier is None and look.first_allowed_carried is None
    assert look.first_allowed_quote_age_s == 10.0


def test_the_live_pick_allowed_was_walked_anyway():
    _, result = _tick(alts=[_alt(0)], held=[HELD[0]])           # $400 held: the $500 live pick fits
    look = result.long_term_gate_first
    assert look.live_allowed is True and look.live_refusing is None
    assert (look.walk_end, look.n_examined, look.first_allowed_rank) == ("skipped", 0, 1)
    assert look.first_allowed_occ == LIVE_OCC and look.first_allowed_ask == 5.00


def test_every_alternative_was_refused_and_the_walk_said_why():
    alts = [_alt(n, ask=6.00) for n in range(3)]                    # $600 each: R21 refuses all three
    _, result = _tick(alts=alts)
    look = result.long_term_gate_first
    assert (look.first_allowed_occ, look.first_allowed_rank) == (None, None)
    assert (look.n_examined, look.walk_end) == (3, "exhausted")
    assert look.examined_blockers.get("R21") == 3, look.examined_blockers


def test_the_gate_first_walk_ran_past_the_cap():
    alts = [_alt(n % 100, ask=6.00) for n in range(41)]
    _, result = _tick(alts=alts)
    look = result.long_term_gate_first
    assert (look.n_examined, look.walk_end) == (40, "cap"), (look.n_examined, look.walk_end)
    assert look.first_allowed_occ is None


def test_the_gate_first_walk_ran_past_the_cycle_deadline(monkeypatch):
    monkeypatch.setattr(engine_module, "GATE_FIRST_DEADLINE_MARGIN_S", 10 ** 9)
    _, result = _tick(alts=[_alt(0)])
    look = result.long_term_gate_first
    assert (look.walk_end, look.n_examined, look.first_allowed_occ) == ("deadline", 0, None)


def test_the_gate_first_pick_opened_a_call_beside_a_put():
    """R22 is in the gate set: a PUT is held, the live pick is a call (refused by R22 and R21), and a cheap
    call alternative is refused by R22 alone. Nothing passes: the shadow never picks the other side."""
    alts = [_alt(0, ask=3.00)]
    _, result = _tick(alts=alts, held=HELD_PUTS, hook_side="put")
    look = result.long_term_gate_first
    assert look.first_allowed_occ is None
    assert look.examined_blockers.get("R22") == 1, look.examined_blockers


# ------------------------------------------------------------------------------ never a decision
def test_the_gate_first_record_changed_an_order():
    """Full cycles, switch on and off, a refused live pick and an allowed one: orders, decisions,
    refusal texts, priced candidates, errors, candidate count identical."""
    for kwargs in ({"alts": [_alt(0)]},                                   # live refused
                   {"alts": [_alt(0)], "held": [HELD[0]]}):               # live allowed and filled
        _, on = _tick(**kwargs)
        off_cfg = {**_cfg(), GF: False, "profile": "paper"}
        _, off = _tick(cfg=off_cfg, **kwargs)
        assert _shape(on) == _shape(off), kwargs
        assert on.long_term_gate_first is not None and off.long_term_gate_first is None


def test_the_gate_first_shadow_wrote_a_cycle_error():
    """Routine texts must be in both NORMAL_CYCLE_NOTES and ROUTINE_CYCLE_NOTES, or they draw red every
    cycle (`tests/test_a_normal_cycle_note_was_drawn_red.py`). Rows 17 and 18 add none: `errors` is
    identical with the switch on and off, whatever happens inside the walk."""
    for alts in ([_alt(0)], [_alt(n, ask=6.00) for n in range(3)]):
        _, on = _tick(alts=alts)
        _, off = _tick(alts=alts, cfg={**_cfg(), GF: False, "profile": "paper"})
        assert on.errors == off.errors


def test_a_gate_first_alternative_became_a_priced_candidate():
    _, result = _tick(alts=[_alt(0), _alt(1)])
    names = [i.legs[0].quote.occ_symbol for i, _ in result.priced_candidates]
    assert names == [LIVE_OCC], names
    assert len(result.decisions) == 1
    assert not any("C005" in text for text in result.errors)


def test_the_alternatives_were_kept_alive_on_the_result():
    """The carrier is released after the walk: a CycleResult is kept by the dashboard, and 40 intents
    with their quotes must not ride along for a minute."""
    _, result = _tick(alts=[_alt(0)])
    assert result.long_term_alternatives is None


def test_a_prod_profile_wrote_the_gate_first_record():
    for cfg in ({**_cfg(), GF: True, "profile": "prod"},          # the second lock behind the pin
                {k: v for k, v in {**_cfg(), GF: True}.items() if k != "profile"},   # no profile at all
                {**_cfg(), GF: False, "profile": "paper"},
                {**_cfg(), GF: 1, "profile": "paper"},             # only the real True counts
                {k: v for k, v in {**_cfg(), "profile": "paper"}.items() if k != GF}):
        _, result = _tick(alts=[_alt(0)], cfg=cfg)
        assert result.long_term_gate_first is None, (cfg.get(GF), cfg.get("profile"))
        assert result.long_term_alternatives is None, "the carrier must be released when the shadow is off"


def test_the_shadow_wrote_a_row_with_no_live_pick():
    """No long_term candidate reaches `evaluate` (the proposer offered none, or the engine dropped it
    first): no record, and the carrier is released."""
    eng = _build(alts=[_alt(0)])
    eng.propose = lambda _s, _c, result: (setattr(result, "long_term_alternatives",
                                                  GateFirstAlternatives((_alt(0),), 2)) or [])
    result = eng.tick(OPEN)
    assert result.long_term_gate_first is None and result.long_term_alternatives is None


def test_a_non_long_term_candidate_seeded_the_gate_first_record():
    other = dataclasses.replace(_intent(LIVE_OCC, 5.00), meta={"strategy": "opening_drive"})
    _, result = _tick(alts=[_alt(0)], live=other)
    assert result.long_term_gate_first is None


# ---------------------------------------------------------------------------- the basis of a verdict
def test_a_gate_first_alternative_was_judged_on_the_proposers_clock():
    """The engine stamps the candidate's `submitted_at` with its own clock before the rules run (R13,
    R9 read it). An alternative arriving with a stale stamp (03:00 ET, outside the session) is stamped
    the same way, so it is judged on THIS cycle's clock."""
    stale = dt.datetime(2026, 9, 3, 3, 0, tzinfo=ET)
    _, result = _tick(alts=[_alt(0, submitted_at=stale)])
    assert result.long_term_gate_first.first_allowed_occ == "TSLA260925C00500000"


def test_the_gate_first_alternatives_were_judged_on_another_account_than_the_live_pick(monkeypatch):
    seen = []
    real = engine_module.evaluate

    def spy(intent, ctx, **kw):
        seen.append((intent.legs[0].quote.occ_symbol, ctx.account, ctx.now, ctx.config is not None))
        return real(intent, ctx, **kw)

    monkeypatch.setattr(engine_module, "evaluate", spy)
    _tick(alts=[_alt(0), _alt(1, ask=6.00)])
    assert seen[0][0] == LIVE_OCC and len(seen) >= 2
    live_account = seen[0][1]
    assert all(s[1] is live_account for s in seen), "an alternative got its own account state"
    assert all(s[2] == OPEN for s in seen)


def test_the_gate_first_shadow_wrote_a_file_for_a_long_term_alternative(tmp_path):
    """Evaluating alternatives writes no file under the data folder. (R19, the one rule that once had I/O, was
    removed on 25 Nov 2026 (D12); the test stays, because the property is the walk's, not the rule's.)"""
    cfg = {**_cfg(), GF: True, "profile": "paper", "data_dir": str(tmp_path)}
    _, result = _tick(alts=[_alt(0)], cfg=cfg)
    assert result.long_term_gate_first.first_allowed_occ == "TSLA260925C00500000"
    assert not list(tmp_path.iterdir()), [p.name for p in tmp_path.iterdir()]


# ------------------------------------------------------------------------------------- the faults
def test_a_fault_in_the_gate_first_shadow_changed_the_live_decision(monkeypatch, caplog):
    monkeypatch.setattr(engine_module, "_GATE_FIRST_FAULTS", set())

    def boom(*_a, **_k):
        raise RuntimeError("shadow fault")

    _, clean = _tick(alts=[_alt(0)], cfg={**_cfg(), GF: False, "profile": "paper"})
    monkeypatch.setattr(engine_module, "walk_alternatives", boom)
    with caplog.at_level(logging.ERROR):
        eng, hit = _tick(alts=[_alt(0)])
        hit2 = eng.tick(OPEN)
    assert _shape(hit) == _shape(clean)
    assert hit.long_term_gate_first is None and hit2.long_term_gate_first is None
    assert hit.long_term_alternatives is None
    faults = [r for r in caplog.records if "gate-first" in r.getMessage()]
    assert len(faults) == 1, "the traceback is logged once per cause, not once per cycle"


def test_a_fault_in_the_alternatives_rules_changed_the_live_decision(monkeypatch):
    """A rule that raises on an alternative only (the live evaluation already passed)."""
    real = engine_module.evaluate
    calls = {"n": 0}

    def flaky(intent, ctx, **kw):
        calls["n"] += 1
        if calls["n"] > 1:
            raise ValueError("alternative could not be priced")
        return real(intent, ctx, **kw)

    _, clean = _tick(alts=[_alt(0)], cfg={**_cfg(), GF: False, "profile": "paper"})
    monkeypatch.setattr(engine_module, "evaluate", flaky)
    _, hit = _tick(alts=[_alt(0)])
    assert _shape(hit) == _shape(clean)
    assert hit.long_term_gate_first is None, "a fault writes no partial row"


# ------------------------------------------------------------------------- the order-site counts
def test_the_gate_first_build_added_an_order_site():
    """The money-path structural counts: engine `broker.submit(` 3 and `OrderIntent(` 2, app 0 and 4."""
    import pathlib

    src = pathlib.Path(engine_module.__file__).parent
    engine, app = (src / "engine.py").read_text(), (src / "app.py").read_text()
    # G0a of the 5 Dec 2026 removal (plan R-F (1)): the order sites are a SITE pin (tests/_order_sites.py), true on every tree of the removal and on the rollback tree
    assert_order_sites(engine, app)
