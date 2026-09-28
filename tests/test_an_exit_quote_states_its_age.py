"""An exit's own quote said nothing about how old it was.

DESIGN-webull-only-2026-09-27.md section 4.5 (gap F12/F18) and section 4.6,
build group WO-G, closing OPEN finding ``engine-3#6``. Once Webull is the only
option-price source, a no-book outage freezes ``_held_quote_map``'s history
layer (``_safe_held_quotes``, wired to ``app.get_held_quotes``) exactly where
it stood: that layer's own docstring gives no age bound at all, so it hands
back the same frozen print for as long as no fresher snapshot ever re-quotes
the contract. Two things were true and both were silent:

* ``book_by_symbol`` -- what ``_run_exits`` stamps onto every exit line and
  onto the order's own ``meta["book"]`` -- always read ``None`` for a
  history-layer quote, even though every :class:`OptionQuote` the layer hands
  back carries the vendor's own ``quoted_at`` stamp. An operator reading a
  fired stop could not tell a fresh book from one that had been frozen for
  twenty minutes (**G1**).
* Nothing on the desk ever said a held position was being priced off a book
  that old. ``EXIT NOT FILLING`` exists for a sell that will not go out;
  nothing existed for a sell that *would* go out priced off data nobody had
  looked at the age of (**G2**).

Design decision D1 governs both: freshness may only ever *add* an exit, never
remove one (refusing to act on a stale mark cost -$54,470 over 139,000
replayed positions, F10). So neither fix here withholds, delays or reprices a
single exit -- a stop still fires off a book of any age -- and what is added
is a name for a condition that had none.
"""
import datetime as dt

from tbot.broker.simulator import SimulatedBroker
from tbot.engine import CycleResult, _is_routine_cycle_note
from tbot.market_calendar import ET
from tbot.ops.health import Level
from tests.test_exits_and_marks import HELD, NOW, _book, _engine, _ladder, _snap
from tests.test_risk_rules import quote


def test_an_exit_priced_off_an_older_book_said_nothing_about_its_age():
    """G1: the history layer's own vendor stamp was dropped on the floor.

    ``_safe_held_quotes`` (wired in production to ``app.get_held_quotes``)
    hands back the same :class:`OptionQuote` object for as long as no fresher
    snapshot re-quotes the contract, and every parser stamps that quote's own
    ``quoted_at``. Before this fix, ``_held_quote_map`` read that stamp for
    nothing: ``book_by_symbol`` was set to a bare ``None`` regardless, so an
    exit fired off a book that had been frozen for ten minutes was logged
    identically to one fired the instant it arrived.
    """
    quoted_at = NOW - dt.timedelta(seconds=600)
    q = quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18), bid=2.15, ask=2.25,
              delta=0.30071118, theta=-0.6, quoted_at=quoted_at)

    def frozen_history(missing):
        return {HELD: q} if HELD in missing else {}

    pf = _book()
    eng = _engine(pf, None, held_quotes=frozen_history,
                  broker=SimulatedBroker(clock=NOW,
                                         corrected_marks=lambda: {HELD: 1.059}))

    # No book at all this cycle: the history layer is the only quote there is.
    lines = eng._run_exits(NOW, marks={HELD: 1.059}, snapshot=None)
    assert lines, "the stop did not fire at all"
    assert "[closed]" in lines[0], (
        f"the stop fired and the order could not fill: {lines}")
    assert "(book history quoted 600s ago)" in lines[0], (
        "the history layer's own vendor stamp was not reported on the exit "
        f"line: {lines}")

    # An unstamped quote: "unknown is not zero". `None`, never a guessed
    # source or a guessed age, and the line carries no `(book ...)` fragment
    # at all rather than a fabricated one.
    unstamped = quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18), bid=2.15,
                      ask=2.25, delta=0.30071118, theta=-0.6)

    def frozen_unstamped(missing):
        return {HELD: unstamped} if HELD in missing else {}

    eng2 = _engine(_book(), None, held_quotes=frozen_unstamped,
                   broker=SimulatedBroker(clock=NOW,
                                          corrected_marks=lambda: {HELD: 1.059}))
    lines2 = eng2._run_exits(NOW, marks={HELD: 1.059}, snapshot=None)
    assert lines2, "the stop did not fire at all"
    assert "[closed]" in lines2[0], lines2
    assert "(book" not in lines2[0], (
        f"an unstamped history quote was labelled with an invented book: "
        f"{lines2}")


def test_an_outage_longer_than_the_engine_memory_priced_a_held_position_in_silence():
    """G2: an exit's quote could be arbitrarily old with no finding anywhere.

    One Webull book at T0, then in-session cycles with no book at all to
    T0+20 minutes -- past :data:`tbot.engine.REMEMBERED_QUOTE_MAX_AGE_S`
    (900s), so only the *history* layer, which has no age bound, can still be
    answering. Closes OPEN finding ``engine-3#6``.
    """
    t0 = NOW
    q = quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18), bid=2.15, ask=2.25,
              delta=0.30071118, theta=-0.6, quoted_at=t0)

    def frozen_history(missing):
        return {HELD: q} if HELD in missing else {}

    pf = _book(at=t0)
    eng = _engine(pf, None, held_quotes=frozen_history,
                  broker=SimulatedBroker(clock=t0,
                                         corrected_marks=lambda: {HELD: 1.059}))

    # T0: a fresh book. This cycle's own snapshot quotes the contract
    # directly, so the history layer is never asked and nothing is said.
    lines = eng._run_exits(t0, marks={HELD: 2.28}, snapshot=_snap([q], t0))
    assert not lines, "a mark equal to entry must not fire an exit on its own"
    assert eng.exit_findings() == [], (
        "a fresh book's own age is already visible through the book "
        "provenance string and the ladder; it must not also raise this "
        "finding")

    # T0+4min = 240s: no book since T0, so the history layer answers with the
    # same frozen quote -- 240s old, under the bound, so nothing is said yet.
    under = t0 + dt.timedelta(minutes=4)
    lines = eng._run_exits(under, marks={HELD: 2.28}, snapshot=None)
    assert not lines
    assert eng.exit_findings() == [], (
        "the finding fired before its own bound")

    # T0+6min = 360s: past STALE_HELD_QUOTE_FINDING_S (300s). Nothing about
    # the exit itself changed -- no order is placed, nothing is withheld --
    # but the desk now says the position is priced off a book this old.
    over = t0 + dt.timedelta(minutes=6)
    lines = eng._run_exits(over, marks={HELD: 2.28}, snapshot=None)
    assert not lines, "the finding must not fire, withhold or reprice an exit"
    findings = eng.exit_findings()
    assert any("HELD ON A STALE BOOK" in f and HELD in f for f in findings), (
        f"no finding past the bound: {findings}")

    # T0+20min = 1200s -- past the 900s engine-memory bound
    # (`REMEMBERED_QUOTE_MAX_AGE_S`), so a stop firing here can only be
    # priced by the *history* layer, which this fix proves has no ceiling of
    # its own (design decision D1; the measured cost of a ceiling is F10,
    # -$54,470 over 139,000 replayed positions).
    outage_end = t0 + dt.timedelta(minutes=20)
    lines = eng._run_exits(outage_end, marks={HELD: 1.059}, snapshot=None)
    assert lines, "a stop must still fire off a book this old"
    assert "[closed]" in lines[0], (
        f"the stop fired and the order could not fill: {lines}")
    assert "(book history quoted 1200s ago)" in lines[0], (
        f"the exit's own quote age was not reported: {lines}")
    findings = eng.exit_findings()
    stale = [f for f in findings if "HELD ON A STALE BOOK" in f]
    assert stale and "1200" in stale[0], (
        f"the stale-held finding did not name the real age: {findings}")

    # Out of session: `tick`'s own market-open gate returns before the exit
    # stage is ever reached (the same gate `_run_exits` itself relies on), so
    # the frozen history is never asked and the finding is never said.
    closed_market = t0.replace(hour=20, minute=0)
    quiet = _book(at=t0)
    live = _engine(quiet, None, held_quotes=frozen_history,
                  ladder=_ladder(closed_market), dry_run=True)
    result = live.tick(closed_market)
    assert not result.market_open
    assert not any("HELD ON A STALE BOOK" in e for e in result.errors), (
        result.errors)

    # The wording must not accidentally read as routine (OPENE-2): an entry
    # matching `ROUTINE_CYCLE_NOTES` stops counting toward `summary()`'s
    # `errors N` token, which is exactly what makes that token trustworthy to
    # grep.
    assert not _is_routine_cycle_note(stale[0]), stale[0]
    result = CycleResult(at=outage_end.astimezone(ET), level=Level.L4_FULL,
                         market_open=True, errors=list(findings))
    assert "errors 1" in result.summary(), result.summary()


def test_an_unstamped_quote_never_raised_the_stale_book_finding():
    """M9 (fix-WO-G-verify.md section 2.2): "unknown is not zero" has to reach
    the finding, not just the label.

    The original G1 test proved only that an unstamped history quote gets no
    *invented* book label (``book_by_symbol`` stays ``None``). It never
    checked the other half of the same design row (design section 4.5, F18:
    "an unstamped quote counts as older than the bound"): that the quote
    still reaches ``exit_findings()``. A mutant that special-cased an
    infinite age to skip "HELD ON A STALE BOOK" passed both of WO-G's
    original tests untouched, because neither one reads ``exit_findings()``
    for the unstamped case -- G1 checks only the exit line's ``(book ...)``
    fragment.
    """
    unstamped = quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18), bid=2.15,
                      ask=2.25, delta=0.30071118, theta=-0.6)

    def frozen_unstamped(missing):
        return {HELD: unstamped} if HELD in missing else {}

    eng = _engine(_book(), None, held_quotes=frozen_unstamped,
                 broker=SimulatedBroker(clock=NOW,
                                        corrected_marks=lambda: {HELD: 1.059}))
    lines = eng._run_exits(NOW, marks={HELD: 1.059}, snapshot=None)
    assert lines, "the stop did not fire at all"
    findings = eng.exit_findings()
    stale = [f for f in findings if "HELD ON A STALE BOOK" in f and HELD in f]
    assert stale, (
        "an unstamped (infinite-age) history quote never raised the "
        f"stale-book finding: {findings}")
    assert "unstamped" in stale[0], (
        f"the finding did not say the quote's age is unknown: {stale[0]}")


def test_a_remembered_layer_quote_never_reached_the_stale_book_finding():
    """M10 (fix-WO-G-verify.md section 2.2): the remembered layer's own age
    has to flow into the same finding as the history layer's.

    ``_held_quote_map`` fills ``age_by_symbol`` from three layers (design
    docstring), but both of WO-G's original tests only ever reached it
    through the *history* layer's vendor stamp (``held_quotes`` answering).
    A mutant that dropped ``age_by_symbol.setdefault(occ, remembered_age)``
    from the remembered-layer branch passed both original tests untouched,
    because the history layer answers first whenever ``held_quotes`` returns
    anything at all. Here ``held_quotes`` never answers, so the *only* way
    this contract's price can reach a later cycle is this engine's own
    remembered print of a fresh book it saw directly (``_remembered_quote``,
    never the history callback).
    """
    t0 = NOW
    pf = _book(at=t0)
    eng = _engine(pf, None, held_quotes=lambda missing: {})

    # T0: a fresh book, quoted directly by this cycle's own snapshot and
    # remembered for later. `held_quotes` never answers, so the history layer
    # contributes nothing at any point in this test.
    q = quote(occ_symbol=HELD, expiry=dt.date(2026, 9, 18), bid=2.15, ask=2.25,
              delta=0.30071118, theta=-0.6, quoted_at=t0)
    lines = eng._run_exits(t0, marks={HELD: 2.28}, snapshot=_snap([q], t0))
    assert not lines, "a mark equal to entry must not fire an exit on its own"
    assert eng.exit_findings() == [], (
        "a fresh book's own age is already visible elsewhere; it must not "
        "also raise this finding")

    # T0+600s: no book at all, and `held_quotes` still answers nothing, so
    # the only layer left standing is this engine's own memory of the T0
    # print -- 600s old, past STALE_HELD_QUOTE_FINDING_S (300s) and under
    # REMEMBERED_QUOTE_MAX_AGE_S (900s).
    over = t0 + dt.timedelta(seconds=600)
    lines = eng._run_exits(over, marks={HELD: 2.28}, snapshot=None)
    assert not lines, "the finding must not fire, withhold or reprice an exit"
    findings = eng.exit_findings()
    stale = [f for f in findings if "HELD ON A STALE BOOK" in f and HELD in f]
    assert stale, (
        "a remembered-layer quote's own age never reached the stale-book "
        f"finding: {findings}")
    assert "600" in stale[0] and "remembered" in stale[0], (
        f"the finding did not name the remembered layer's own age: {stale[0]}")
