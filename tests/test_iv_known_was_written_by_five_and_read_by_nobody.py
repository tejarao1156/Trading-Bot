"""``iv_known`` had five writers, a parquet column, and no reader at all.

The flag was added in the same commit that made ``implied_vol`` refuse, to say
on the column itself that a volatility was never solved. Five producers wrote
it -- ``nasdaq_chain``, ``yahoo_chain``, ``parse_cboe``, ``webull_quotes``,
``quote_overlay``, plus the two NaN builders -- and the only non-constructor
reference anywhere in ``src/`` was ``storage/option_book.py`` writing it into
parquet. That is the **writer**, not a reader.

Meanwhile the four sites that had already learned this lesson for ``vega``::

    "vega": quote.vega if quote.vega_known else None,
    "iv": quote.iv,                       # <- one line below, unguarded

So a Nasdaq row whose solve now refuses carries ``iv=0.0, iv_known=False`` and
still reached the reflection record and ``shadow_prediction.iv`` as a confident
zero, because ``attribution.attribute`` guards ``iv_in`` on ``None`` and only
on ``None``. The fix was one line from the fix, in the same dict literal, in
the same commit.

Proof it was unwired: hard-wiring ``"iv_known": True`` in the parquet writer
passed the entire suite, and so did deleting the overlay's flag restore.

Every test here is named after the mistake and every one was proved by
reinstating that mistake and watching the named test fail.
"""

from __future__ import annotations

import ast
import datetime as dt
import pathlib

import pytest

from tbot.data.chain import OptionQuote

SRC = pathlib.Path(__file__).resolve().parents[1] / "src" / "tbot"
EXPIRY = dt.date(2026, 9, 25)
ASOF = dt.date(2026, 9, 18)
INGEST = dt.datetime(2026, 9, 18, 15, 0, tzinfo=dt.UTC)


# --------------------------------------------------------------- the reader
def _iv_handoffs_beside_a_guarded_vega(path: pathlib.Path
                                       ) -> list[tuple[int, str]]:
    """Every site that guards ``vega`` on its flag and hands ``iv`` over bare.

    That exact shape is the defect: a place where somebody has already thought
    about "unknown is not zero" for one column and not for the one beside it.
    Scoping the rule to it rather than to every ``iv`` in the tree is what
    keeps it free of noise -- ``iv`` is a common key, and most uses of it are
    display, not attribution.

    A ``iv_known`` key or keyword travelling in the same literal or call is a
    guard on its own -- that is a PRODUCER setting both fields, which is the
    correct shape and the one all five writers already use. What is left after
    that is consumers, and there two spellings are accepted, both deliberate:

    * ``quote.iv if quote.iv_known else None`` -- the flag, which is right
      where a published zero must survive as a published zero.
    * ``q.iv or None`` -- right in ``webull_quotes.overlay_from``, where a zero
      is being offered to fill a gap and filling a gap with a zero *is* the
      gap. ``quote_overlay`` re-derives ``iv_known`` from presence there, so
      the flag would be the wrong tool.
    """
    return [(line, expr) for line, expr, guarded
            in _iv_beside_a_guarded_vega(path) if not guarded]


def _iv_beside_a_guarded_vega(path: pathlib.Path
                              ) -> list[tuple[int, str, bool]]:
    """Every such site, each flagged with whether its ``iv`` is guarded."""
    tree = ast.parse(path.read_text())
    out: list[tuple[int, str, bool]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Dict):
            keys = {k.value for k in node.keys
                    if isinstance(k, ast.Constant) and isinstance(k.value, str)}
            if not {"vega", "iv"} <= keys:
                continue
            pick = {k.value: v for k, v in zip(node.keys, node.values,
                                               strict=True)
                    if isinstance(k, ast.Constant)}
            vega_guarded = ("vega_known" in keys
                            or "vega_known" in ast.unparse(pick["vega"]))
            companion = "iv_known" in keys
            iv_expr = pick["iv"]
        elif isinstance(node, ast.Call):
            kw = {k.arg for k in node.keywords if k.arg}
            if not {"vega", "iv"} <= kw:
                continue
            pick = {k.arg: k.value for k in node.keywords if k.arg}
            vega_guarded = ("vega_known" in kw
                            or "vega_known" in ast.unparse(pick["vega"]))
            companion = "iv_known" in kw
            iv_expr = pick["iv"]
        else:
            continue
        if not vega_guarded or companion:
            continue
        rendered = ast.unparse(iv_expr)
        guarded = "iv_known" in rendered or rendered.endswith(" or None")
        out.append((getattr(iv_expr, "lineno", 0), rendered, guarded))
    return out


def test_a_volatility_nobody_solved_is_handed_on_beside_a_guarded_vega():
    """The structural guard, over the whole of ``src/tbot``.

    Deliberately not keyed on a file list. The ``vega_known`` guard was keyed
    on two paths and the fourth site was in a third file; this walks every
    module so the fifth cannot hide in a sixth.
    """
    offenders = {str(p.relative_to(SRC)): found
                 for p in sorted(SRC.rglob("*.py"))
                 if (found := _iv_handoffs_beside_a_guarded_vega(p))}
    assert not offenders, (
        "these sites guard vega on vega_known and hand iv over bare, so an "
        f"unsolved volatility is attributed as a confident zero: {offenders}")

    # And the guard is load-bearing rather than vacuously true: the four
    # consumer sites are really there and really read the flag. A rule that
    # passes because it matches nothing is the decoration this repo bans.
    covered = {
        f"{rel}:{line}": expr
        for rel in ("app.py", "shadow_learning/compute/signal_desk.py", "learning/shadow.py")
        for line, expr, guarded in _iv_beside_a_guarded_vega(SRC / rel)
        if guarded and "iv_known" in expr}
    # Four reflection/shadow consumers, the MACD/RSI strategy's own order meta (MACD-RSI),
    # (LONG-TERM-GREEKS, 9 Nov 2026) the long-term strategy's own order meta, and
    # (LONG-TERM-GATE-FIRST-SHADOW, 21 Nov 2026) the gate-first alternatives' order meta, which copies the live
    # long_term dict's shape and reads `iv_known` the same way (record only: never submitted).
    assert len(covered) == 7, (
        f"expected the seven reflection/shadow consumers to read iv_known, "
        f"found {len(covered)}: {covered}")


def test_an_unsolved_volatility_is_attributed_as_a_confident_zero():
    """``attribute`` guards ``iv_in`` on ``None`` and only on ``None``.

    The consumer end of the same defect, so this test fails if the guard is
    ever moved somewhere that still lets a float through.
    """
    from tbot.learning.attribution import attribute

    common = dict(net=50.0, entry_price=1.22, exit_price=1.72, quantity=1,
                  spot_in=368.0, spot_out=372.0, delta_at_entry=0.45,
                  theta_at_entry=-0.05, vega_at_entry=0.22,
                  holding_days=0.5, friction=10.0)

    unknown = attribute(iv_in=None, iv_out=0.50, **common)
    assert unknown.vega_pnl is None, (
        "an unsolved entry volatility must not price a volatility leg")

    # The defect, reproduced: iv=0.0 is what an unsolved Nasdaq row carries,
    # and it is not rejected -- it is priced, as a 50-point volatility move.
    fabricated = attribute(iv_in=0.0, iv_out=0.50, **common)
    assert fabricated.vega_pnl is not None and fabricated.vega_pnl != 0.0, (
        "the placeholder zero sails through the None guard; only the flag at "
        "the writing end can stop it")


def _quote(**kw) -> OptionQuote:
    base = dict(occ_symbol="TSLA260925C00370000", root="TSLA", expiry=EXPIRY,
                right="C", strike=370.0, bid=9.6, ask=9.8, last=9.7,
                bid_size=10.0, ask_size=12.0,
                volume=19315.0, open_interest=10604.0,
                iv=0.0, delta=0.0, gamma=0.0, theta=0.0, vega=0.0,
                iv_known=False, vega_known=False)
    base.update(kw)
    return OptionQuote(**base)


def test_the_reflection_record_carries_none_where_the_solve_refused():
    """End to end on the dict literal itself, not on a re-derivation of it.

    The three reflection sites build ``{"delta", "theta", "vega", "iv"}`` by
    hand. This evaluates the very expression each one writes, against a quote
    shaped exactly like a Nasdaq row whose solve refused, and asserts the
    result the learning loop would receive.
    """
    unsolved = _quote()
    solved = _quote(iv=0.4412, vega=0.2251, iv_known=True, vega_known=True)

    for rel in ("app.py", "shadow_learning/compute/signal_desk.py"):
        path = SRC / rel
        tree = ast.parse(path.read_text())
        dicts = [n for n in ast.walk(tree) if isinstance(n, ast.Dict)
                 and {"delta", "vega", "iv"} <= {
                     k.value for k in n.keys
                     if isinstance(k, ast.Constant) and isinstance(k.value, str)}]
        assert dicts, f"{rel} no longer builds a greeks dict"
        for node in dicts:
            pick = {k.value: v for k, v in zip(node.keys, node.values,
                                               strict=True)
                    if isinstance(k, ast.Constant)}
            expr = ast.unparse(pick["iv"])
            assert eval(expr, {}, {"quote": unsolved}) is None, (
                f"{rel}:{node.lineno} writes {expr!r}, which hands the "
                f"learning loop a 0.0 for a volatility nobody solved")
            assert eval(expr, {}, {"quote": solved}) == pytest.approx(
                0.4412), f"{rel}:{node.lineno} drops a volatility that WAS solved"


def test_the_shadow_prediction_records_an_unsolved_volatility_as_null():
    """``learning/shadow.py`` wrote ``iv=q.iv`` into a nullable column.

    The same reasoning the line above it already carried for ``vega``: a 0.0
    in this column is indistinguishable from a market that priced no
    volatility exposure, and NULL is the only thing it can say "nobody solved
    this" with.
    """
    source = (SRC / "learning" / "shadow.py").read_text()
    tree = ast.parse(source)
    calls = [n for n in ast.walk(tree) if isinstance(n, ast.Call)
             and {"vega", "iv"} <= {k.arg for k in n.keywords if k.arg}]
    assert calls, "learning/shadow.py no longer writes a shadow candidate"
    for call in calls:
        expr = ast.unparse(next(k.value for k in call.keywords if k.arg == "iv"))
        assert eval(expr, {}, {"q": _quote()}) is None, (
            f"shadow.py:{call.lineno} writes {expr!r}; a refused solve is "
            f"recorded as a confident 0.0")
        assert eval(
            expr, {}, {"q": _quote(iv=0.4412, iv_known=True)}
        ) == pytest.approx(0.4412)


# ------------------------------------------------- the flag's own producers
def test_an_overlaid_vendor_volatility_restores_the_flag_it_replaces():
    """Deleting the overlay's flag restore passed the whole suite.

    ``quote_overlay`` fills the greeks only where this book's own solve
    produced nothing, which is exactly the branch on which ``iv_known`` is
    False. Taking the vendor's volatility and leaving the flag alone reports a
    measured number as one nobody solved -- the mirror of the defect the flag
    exists for, and no test anywhere asserted it.
    """
    from tbot.data.quote_overlay import Overlay, apply_overlay

    unsolved = _quote()
    assert unsolved.iv_known is False and unsolved.vega_known is False
    snap = _snapshot(quotes=[unsolved])

    overlay = Overlay(source="webull_quotes", iv=0.4412, delta=0.51,
                      gamma=0.012, theta=-0.42, vega=0.2251)
    out, _report = apply_overlay(snap, {unsolved.occ_symbol: overlay})
    taken = out.quotes[0]

    assert taken.iv == pytest.approx(0.4412)
    assert taken.iv_known is True, (
        "a vendor's measured volatility was overlaid and still reported as "
        "one nobody solved")
    assert taken.vega_known is True


def test_the_recorded_parquet_column_carries_the_rows_own_flag():
    """``"iv_known": True`` hard-wired into the writer passed the whole suite.

    ``greeks_solved_at``'s value IS asserted; this column's never was, so the
    one field on disk that can tell a refused solve from a measured zero was
    free to be written as a constant.
    """
    from tbot.storage.option_book import band_rows

    unsolved = _quote(delta=0.51, gamma=0.012)
    solved = _quote(occ_symbol="TSLA260925C00380000", strike=380.0,
                    delta=0.42, gamma=0.011,
                    iv=0.4412, vega=0.2251, iv_known=True, vega_known=True)
    rows = band_rows(_snapshot(quotes=[unsolved, solved]), asof=ASOF)
    by_symbol = {r["occ_symbol"]: r["iv_known"] for r in rows}
    assert len(by_symbol) == 2, f"the band dropped a row: {by_symbol}"

    assert by_symbol[unsolved.occ_symbol] is False, (
        "the recorded row claims a volatility the solver refused")
    assert by_symbol[solved.occ_symbol] is True, (
        "the recorded row drops a volatility that WAS solved")


def _snapshot(*, quotes):
    from tbot.data.chain import ChainSnapshot

    return ChainSnapshot(
        source="nasdaq_chain", snapshot_ts=INGEST, ingest_ts=INGEST,
        spot=368.23, quotes=list(quotes),
        publisher_stamped=False, assumed_delay_s=900.0,
        greeks_source="solved", greeks_solved_at=INGEST)
