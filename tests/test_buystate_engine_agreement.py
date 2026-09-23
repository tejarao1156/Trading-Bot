"""BUYING must mean the proposer will propose it, and CLOSE must not lie about why.

Two defects in `tbot.web.buystate`, both of the kind its module docstring says
it exists to prevent -- a colour that overstates what the engine would do.

1. BUYING was decided from ``confidence >= threshold`` alone, a second
   implementation of the proposer's gate. The proposer drops every signal that
   is ``not sig.is_actionable`` (app.py, the "below threshold" counter), and a
   signal can read at or over the bar while holding: `apply_volatility` lifts a
   hold's confidence and keeps ``action="hold"`` because it "can withdraw an
   action and never create one", and `score_contract` tests the unrounded
   confidence but stores ``round(confidence, 4)``, so 0.54996 is a hold that
   reads 0.55 against a 0.55 bar. Both painted a green BUYING row, quantity 0,
   for a contract `/api/signals` reported ``actionable: False`` and the
   proposer never proposed.

2. CLOSE told the operator a contract was "within one volatility re-weight of
   the bar". The published confidence is already post-volatility, and a
   re-weight never turns a hold into an order, so that route over the bar does
   not exist.
"""
import datetime as dt
from types import SimpleNamespace

from tbot.compute.contracts import ContractRow
from tbot.compute.decision import ContractSignal, apply_volatility
from tbot.config import load_config
from tbot.data.chain import OptionQuote
from tbot.web.buystate import buy_state

EXPIRY = dt.date(2026, 9, 18)
OCC = "TSLA260918C00380000"
CFG = load_config(env={})


def _quote():
    return OptionQuote(
        occ_symbol=OCC, root="TSLA", expiry=EXPIRY, right="C", strike=380.0,
        bid=3.40, ask=3.50, bid_size=50, ask_size=50, last=3.45, volume=9000,
        open_interest=2000, iv=0.45, delta=0.30, gamma=0.01, theta=-0.4,
        vega=0.2)


def _row():
    base = dict(occ_symbol=OCC, expiry=EXPIRY, dte=10, strike=380.0, right="C",
                premium=3.45, cost=345.0, bid=3.40, ask=3.50,
                spread_fraction=0.029, volume=9000, open_interest=2000,
                vol_oi=4.5, gex=0.0, delta=0.30, iv=0.45, friction=12.0,
                unusual=False)
    return ContractRow(**{k: v for k, v in base.items()
                          if k in ContractRow.__dataclass_fields__})


def _signal(confidence, action, quantity):
    return ContractSignal(
        row=_row(), direction="up", confidence=confidence, news_factor=1.0,
        flow_factor=0.95, precedent_factor=1.0, regime_factor=1.0,
        data_factor=0.9, action=action, quantity=quantity, reasons=[],
        blockers=[])


def _state(signal, threshold):
    return buy_state(
        occ_symbol=OCC, dte=10, cost=345.0, ask_cost=350.0, friction=12.0,
        quote=_quote(), signal=signal, watch=None, held_quantity=0,
        threshold=threshold, cap=800.0, config=CFG, dry_run=False,
        may_open=True)


def _lifted_hold():
    """The auditor's probe, through the engine's own re-weight.

    A 0.38 hold under a 0.40 bar, re-weighted by the most favourable read the
    bounds allow (1.10x), comes out at 0.418 and still holding.
    """
    held = _signal(0.38, "hold", 0)
    cheap = {EXPIRY: SimpleNamespace(buyer_factor=1.10, richness="CHEAP")}
    (sig,) = apply_volatility([held], cheap, act_threshold=0.40)
    assert sig.confidence >= 0.40 and not sig.is_actionable, \
        "precondition: the re-weight lifted the score and kept the hold"
    return sig


# ------------------------------------------------------------ finding 42
def test_a_hold_lifted_over_the_bar_by_a_volatility_reweight_is_never_painted_buying():
    """The proposer skips it as "below threshold"; the row must not say BUYING."""
    sig = _lifted_hold()
    s = _state(sig, threshold=0.40)
    assert s.state != "BUYING", (
        f"painted {s.label} for a contract the proposer drops as below threshold: "
        f"{s.why}")
    assert s.quantity == 0


def test_a_hold_that_reads_over_the_bar_only_after_rounding_is_never_painted_buying():
    """`score_contract` tests 0.54996 and stores 0.55.

    Against a 0.55 bar that is a hold on the engine and equal to the bar on the
    page.
    """
    assert round(0.54996, 4) == 0.55 and 0.54996 < 0.55
    s = _state(_signal(round(0.54996, 4), "hold", 0), threshold=0.55)
    assert s.state != "BUYING", f"painted {s.label} for a hold: {s.why}"


def test_an_actionable_signal_over_the_bar_still_reads_buying():
    """Requirement zero, the other direction: the guard withdraws only holds.

    A real buy from the engine, including one the re-weight kept as a buy, is
    still the strongest state on the page with the engine's quantity.
    """
    s = _state(_signal(0.60, "buy", 1), threshold=0.44)
    assert s.state == "BUYING" and s.quantity == 1

    kept = apply_volatility(
        [_signal(0.50, "buy", 1)],
        {EXPIRY: SimpleNamespace(buyer_factor=1.10, richness="CHEAP")},
        act_threshold=0.44)[0]
    assert kept.is_actionable
    assert _state(kept, threshold=0.44).state == "BUYING"


def test_buying_agrees_with_the_proposers_own_gate_on_every_published_signal():
    """The proposer's first test is `is_actionable`; BUYING is exactly that set.

    Walks a spread of confidences through `apply_volatility` at every factor its
    bounds allow, as the cycle does before publishing, and demands the page and
    the proposer agree on each one.
    """
    bar = 0.44
    for factor in (0.70, 0.85, 1.0, 1.05, 1.10):
        vols = {EXPIRY: SimpleNamespace(buyer_factor=factor, richness="X")}
        for c in (0.30, 0.38, 0.40, 0.4399, 0.44, 0.45, 0.50, 0.62, 0.90):
            action, qty = ("buy", 1) if c >= bar else ("hold", 0)
            (sig,) = apply_volatility([_signal(c, action, qty)], vols,
                                      act_threshold=bar)
            s = _state(sig, threshold=bar)
            assert (s.state == "BUYING") == sig.is_actionable, (
                f"factor {factor}, score {c}: page says {s.state}, proposer "
                f"actionable={sig.is_actionable}")


# ------------------------------------------------------------ finding 60
def test_close_never_claims_a_volatility_reweight_could_carry_a_hold_over_the_bar():
    """The published score is already re-weighted, and a re-weight creates nothing.

    `apply_volatility` keeps a hold a hold whatever factor it applies, so a row
    that tells the operator a favourable volatility read could produce an order
    describes a route the engine structurally cannot take.
    """
    under = _state(_signal(0.42, "hold", 0), threshold=0.44)
    assert under.state == "CLOSE"
    assert "within one volatility re-weight" not in under.why, under.why
    assert "volatility" not in under.why, under.why

    far = _state(_signal(0.20, "hold", 0), threshold=0.44)
    assert far.state == "NO"
    assert "volatility" not in far.why, far.why

    lifted = _state(_lifted_hold(), threshold=0.40)
    assert "never creates" in lifted.why or "never create" in lifted.why, \
        lifted.why


def _close_legend():
    """The CLOSE line of `buyLegend` in the served page, as the operator reads it."""
    import re
    from pathlib import Path
    page = (Path(__file__).resolve().parents[1] / "src" / "tbot" / "web"
            / "static" / "index.html").read_text(encoding="utf-8")
    fn = re.search(r"function buyLegend\(.*?\n\}", page, re.S)
    assert fn, "buyLegend is gone"
    row = re.search(r'\["CLOSE",\s*"CLOSE",\s*`([^`]*)`\]', fn.group(0))
    assert row, "the CLOSE line of the legend is gone"
    return row.group(1)


def test_the_close_legend_never_claims_a_volatility_reweight_could_carry_a_row_over_the_bar():
    """The server string was corrected; the legend beside the table was not.

    The legend is read on every render of the contracts and potential tables,
    so leaving "within one volatility re-weight of it" there kept telling the
    operator a favourable volatility read could produce an order -- the route
    `apply_volatility` structurally cannot take.
    """
    desc = _close_legend()
    assert "volatility" not in desc.lower(), desc
    assert "re-weight" not in desc.lower(), desc


def test_the_close_legend_does_not_define_close_as_only_under_the_bar():
    """CLOSE now also holds a row that READS over the bar while the engine holds.

    A legend that says CLOSE means "under 40%" beside a CLOSE row at 42%
    contradicts itself; it must name the engine-holding case.
    """
    desc = _close_legend()
    assert not desc.lstrip().lower().startswith("under"), desc
    assert "hold" in desc.lower(), desc
    # and the server's over-the-bar CLOSE really is at or over the bar, so the
    # legend's second case describes a state the page does render
    lifted = _state(_lifted_hold(), threshold=0.40)
    assert lifted.state == "CLOSE" and lifted.confidence >= 0.40
