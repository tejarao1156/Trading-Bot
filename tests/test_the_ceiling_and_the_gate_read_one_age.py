"""A ceiling that differs from the gate it claims to mirror is a silent divergence.

``ChainRouter.max_age_s`` says, in its own docstring, that it is
``max_chain_staleness_s`` -- "the figure ``risk.rules.r9_quote_freshness``
already refuses an entry on" -- so that "the ceiling refuses to *prefer*
precisely what the risk engine refuses to *trade*, and the two cannot drift
apart without a test failing." There was no such test, and they were about to
drift: ``_age_at_least_s`` floors an age by the exchange calendar and is being
wired into R9, while the router went on comparing the raw ``data_age_s``.

``data_age_s`` is not an age out of session. Measured on the live store,
read-only at 2026-09-19T19:35Z: ``age_is_measured`` is 0 on all 6,080 rows of
``chain_summary`` and ``nasdaq_chain.data_age_s`` is exactly **900 on all
5,339** of its own -- a stamped constant, applied whether the market is open or
shut. At 22:21 ET on 2026-09-18 that made the header read "15m old" beside a
price frozen since the 16:00 close: 6.4 hours, understated by a factor of 25.

Three readers were named for one function. **Two of them read it.**

    data.chain_router.ChainRouter       what may be preferred   READS IT
    web.api._age_at_least_s             what the operator is told  READS IT
    risk.rules.r9_quote_freshness       what may be traded      DOES NOT

That last line is the point of this file rather than a footnote to it. An
earlier draft asserted on the first two and *claimed* the third in prose, so it
passed while the drift it exists to prevent was live --
``grep -n age_at_least_s src/tbot/risk/rules.py`` returns nothing, and
``r9_quote_freshness`` gates on ``data_age_s`` unfloored. The ceiling is
therefore STRICTER than the gate out of session, which is the safe direction and
is still a divergence.

``test_the_ceiling_does_not_claim_a_mirror_that_r9_has_not_got`` holds the
docstring and the code to each other: it fails if the prose claims a mirror R9
has not got, and it fails again when R9 gains it and the prose is not updated.
A test that can only go red in one direction would have let this through twice.
"""
import datetime as dt

import pytest

from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.data.chain_router import ChainRouter
from tbot.market_calendar import ET, age_at_least_s

# 22:21 ET on Friday 2026-09-18: the exact instant in the header defect, four
# and a half hours after a 16:00 close. And 11:00 ET the same day, mid-session.
AFTER_HOURS = dt.datetime(2026, 9, 18, 22, 21, tzinfo=ET)
IN_SESSION = dt.datetime(2026, 9, 18, 11, 0, tzinfo=ET)
CLOSE_TO_2221 = (AFTER_HOURS - dt.datetime(2026, 9, 18, 16, 0, tzinfo=ET)
                 ).total_seconds()


def _quote(strike: float) -> OptionQuote:
    return OptionQuote(
        occ_symbol=f"TSLA260925C{int(strike * 1000):08d}",
        root="TSLA", expiry=dt.date(2026, 9, 25), right="C", strike=strike,
        bid=1.0, ask=1.1, bid_size=10, ask_size=10, last=1.05,
        volume=100, open_interest=500,
        iv=0.5, delta=0.5, gamma=0.01, theta=-0.05, vega=0.1,
    )


def _snap(source: str, at: dt.datetime, *, age_s: float,
          measured: bool = False, n: int = 40) -> ChainSnapshot:
    """A book presented as ``age_s`` old, stamped or assumed as asked.

    ``data_age_s`` adds the assumed delay to the measured gap, so the two cases
    are spelled differently on purpose: a stamped book carries the age in its
    timestamp, an assumed one carries it in ``assumed_delay_s``. Getting that
    wrong would double every age under test.
    """
    return ChainSnapshot(
        source=source,
        snapshot_ts=(at - dt.timedelta(seconds=age_s)) if measured else at,
        ingest_ts=at,
        spot=400.0,
        quotes=[_quote(380.0 + i) for i in range(n)],
        publisher_stamped=measured,
        assumed_delay_s=0.0 if measured else age_s,
    )


# ------------------------------------------------------- the shared function
def _calls_in(func) -> set[str]:
    """Every function name called in ``func``'s body, docstring excluded.

    Parsed rather than grepped. A docstring that *mentions* the shared helper
    satisfies a substring search while the code below it does its own
    arithmetic -- which is the exact defect under test, passing the test written
    to catch it. The first check written here did that.
    """
    import ast
    import inspect
    import textwrap

    tree = ast.parse(textwrap.dedent(inspect.getsource(func)))
    fn = tree.body[0]
    body = fn.body[1:] if (fn.body and isinstance(fn.body[0], ast.Expr)
                           and isinstance(fn.body[0].value, ast.Constant)
                           and isinstance(fn.body[0].value.value, str)) else fn.body
    names = set()
    for stmt in body:
        for node in ast.walk(stmt):
            if isinstance(node, ast.Call):
                f = node.func
                names.add(f.id if isinstance(f, ast.Name)
                          else getattr(f, "attr", ""))
    return names


def test_the_floor_is_one_function_and_not_three_copies():
    """Each of the three readers must reach the same arithmetic.

    Named for the failure it prevents rather than the structure it asserts: a
    copy is how the ceiling and the gate drift apart while both look correct.
    """
    from tbot.web.api import _age_at_least_s

    assert "age_at_least_s" in _calls_in(ChainRouter._ceiling_age), \
        "the router computes its own floor instead of calling the shared one"
    assert "age_at_least_s" in _calls_in(_age_at_least_s), \
        "the dashboard computes its own floor instead of calling the shared one"


def test_an_assumed_age_out_of_session_is_floored_to_the_last_close():
    """900 seconds is a vendor policy, not an age, at 22:21 ET."""
    assert age_at_least_s(900.0, AFTER_HOURS) == pytest.approx(CLOSE_TO_2221)
    assert CLOSE_TO_2221 > 4 * 3600, "the fixture is not actually after hours"


def test_a_measured_age_is_never_floored_because_it_is_the_thing_itself():
    """A real venue stamp needs no calendar. Provenance, not arithmetic."""
    assert age_at_least_s(42.0, AFTER_HOURS, measured=True) == 42.0


def test_in_session_the_floor_is_inert_so_nothing_about_a_normal_day_changes():
    assert age_at_least_s(900.0, IN_SESSION) == 900.0


def test_an_absent_age_stays_absent_rather_than_becoming_a_number():
    """Unknown is not zero, and it is not the time since the close either."""
    assert age_at_least_s(None, AFTER_HOURS) is None


# --------------------------------------------------------- the router ceiling
def test_the_router_ceiling_reads_the_floored_age_not_the_vendors_constant():
    """The divergence itself: a book R9 refuses, preferred by the router.

    At 22:21 ET a source claiming the standard assumed 900s is inside a 1,200s
    ceiling and outside the same 1,200s gate once that gate reads the calendar.
    The router would have gone on *preferring* precisely what the risk engine
    refuses to trade.
    """
    router = ChainRouter(
        fetchers=[("nasdaq_chain",
                   lambda now: _snap("nasdaq_chain", now, age_s=900.0))],
        max_age_s=1200.0, min_tradeable=1,
    )
    sel = router.fetch(AFTER_HOURS)
    assert sel.ok, "the marks still need a book, flagged rather than withheld"
    assert sel.beyond_ceiling, (
        "a book frozen since the 16:00 close cleared a 20-minute ceiling")
    assert sel.age_s == pytest.approx(CLOSE_TO_2221), (
        "the selection reports the vendor's constant rather than the real floor")


def test_in_session_the_router_behaves_exactly_as_it_did():
    """The floor must not change a single ordinary trading cycle."""
    router = ChainRouter(
        fetchers=[("nasdaq_chain",
                   lambda now: _snap("nasdaq_chain", now, age_s=900.0))],
        max_age_s=1200.0, min_tradeable=1, min_quality=0.0,
        min_quotable_share=0.0,
    )
    sel = router.fetch(IN_SESSION)
    assert sel.ok and not sel.beyond_ceiling
    assert sel.age_s == 900.0


def test_a_tie_on_the_floored_age_is_broken_by_quality_not_by_list_position():
    """Out of session every source floors to the same number, and that is a tie.

    "Choose between alternatives by measured quality every cycle, never by
    position in a list" -- the rule the whole module exists for, which a bare
    ``age < best_age`` comparison would have quietly reintroduced the moment the
    floor made every age equal. The thin source is listed FIRST on purpose.
    """
    thin = lambda now: _snap("thin", now, age_s=900.0, n=3)        # noqa: E731
    deep = lambda now: _snap("deep", now, age_s=900.0, n=60)       # noqa: E731
    router = ChainRouter(fetchers=[("thin", thin), ("deep", deep)],
                         max_age_s=1200.0, min_tradeable=1,
                         count_tradeable=lambda s: len(s.quotes))
    sel = router.fetch(AFTER_HOURS)
    assert sel.beyond_ceiling
    assert sel.chosen == "deep", (
        "the first source in the list won a tie the calendar created")


def test_a_genuinely_fresher_source_still_wins_the_fallback_outright():
    """Age first, and only a tie falls through. The tiebreak is not a reorder."""
    older = lambda now: _snap("older", now, age_s=90_000.0, n=60)  # noqa: E731
    newer = lambda now: _snap("newer", now, age_s=1300.0, n=3)     # noqa: E731
    router = ChainRouter(fetchers=[("older", older), ("newer", newer)],
                         max_age_s=1200.0, min_tradeable=1)
    sel = router.fetch(IN_SESSION)
    assert sel.beyond_ceiling and sel.chosen == "newer"


def test_the_router_never_raises_when_the_calendar_cannot_answer():
    """A router that throws costs the cycle its chain, which costs the marks."""
    import tbot.data.chain_router as mod

    real = mod.age_at_least_s
    mod.age_at_least_s = lambda *a, **k: (_ for _ in ()).throw(
        RuntimeError("no calendar"))
    try:
        router = ChainRouter(
            fetchers=[("nasdaq_chain",
                       lambda now: _snap("nasdaq_chain", now, age_s=900.0))],
            max_age_s=1200.0, min_tradeable=1, min_quality=0.0,
            min_quotable_share=0.0,
        )
        sel = router.fetch(AFTER_HOURS)
        assert sel.ok and sel.age_s == 900.0, (
            "the fallback must be the vendor's claim, not an exception")
    finally:
        mod.age_at_least_s = real


# ----------------------------------- the floor is not a publisher's timestamp
def test_the_calendar_floor_never_reaches_the_health_record_as_a_publisher_stamp():
    """``ChainAttempt.age_s`` has a consumer outside this module, and it bit.

    ``app.py`` does ``content = stamped_at or (now - timedelta(attempt.age_s))``
    and hands that to ``SourceHealth.record_success`` as ``content_ts`` -- a
    field documented as "the newest content this source published". When
    ``age_s`` briefly carried the calendar-floored age, the health record's
    ``last_content_ts`` became the exchange close.

    MEASURED at Friday 22:21 ET on the live code before the split::

        attempt.age_s        900  ->  22,860
        last_content_ts    22:06  ->  16:00:00
        /api/health staleness_s for cboe_delayed   900  ->  22,860

    For Cboe ``liveness_ts`` returns ``None`` outside the session, so the
    fallback is what fires. "Provenance travels with every result and tiers are
    never blended; modelled prices must never be quoted as recorded ones."
    """
    router = ChainRouter(
        fetchers=[("cboe_delayed",
                   lambda now: _snap("cboe_delayed", now, age_s=900.0))],
        max_age_s=1200.0, min_tradeable=1,
    )
    sel = router.fetch(AFTER_HOURS)
    attempt = sel.attempts[0]

    assert attempt.age_s == 900.0, (
        "the attempt reports a derived age as the source's own claim; that "
        "number becomes a publisher content timestamp in app.py")
    assert attempt.ceiling_age_s == pytest.approx(CLOSE_TO_2221), (
        "the floored age the ceiling judged on is not carried anywhere")
    assert attempt.ceiling_age_s > attempt.age_s * 20, (
        "the fixture is not actually out of session, so this proves nothing")

    # What app.py then writes, replayed exactly.
    from tbot.ops.health import SourceHealth
    health = SourceHealth(name="cboe_delayed", critical=True, expected_gap_s=900.0)
    health.record_success(
        AFTER_HOURS,
        content_ts=AFTER_HOURS - dt.timedelta(seconds=max(0.0, attempt.age_s)))
    assert health.last_content_ts == AFTER_HOURS - dt.timedelta(seconds=900), (
        "the health record's 'newest content this source published' is a "
        "calendar artefact rather than anything the vendor said")
    assert health.staleness_s(AFTER_HOURS) == pytest.approx(900.0)


def test_app_derives_the_content_timestamp_from_the_recorded_age_not_the_floor():
    """The structural half, and it is parsed rather than grepped.

    ``app.py`` now carries a comment that names ``ceiling_age_s`` in order to
    say "never this one". A substring search would read that comment as a
    reader and pass while the code below it did the wrong thing -- which is
    exactly the defect ``_served_keys`` shipped with in the dashboard test.
    """
    import ast
    from pathlib import Path

    tree = ast.parse(Path("src/tbot/app.py").read_text(encoding="utf-8"))
    reads: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Assign):
            continue
        if not any(isinstance(t, ast.Name) and t.id == "content"
                   for t in node.targets):
            continue
        reads += [n.attr for n in ast.walk(node.value)
                  if isinstance(n, ast.Attribute)
                  and n.attr in {"age_s", "ceiling_age_s"}]

    assert "age_s" in reads, (
        "app.py no longer derives the chain content timestamp from the age the "
        "source itself reported; if that moved, this coupling moved with it")
    assert "ceiling_age_s" not in reads, (
        "the calendar floor is being written into the health record as a "
        "publisher content timestamp -- a derived number quoted as a recorded "
        "one, and it makes cboe_delayed's served staleness jump to hours "
        "out of session")


# --------------------------------------- the third reader, and the drift itself
def _field_docstring(module_path: str, cls: str, field: str) -> str:
    """The prose written under a dataclass field, read out of the source.

    A field docstring is a bare string expression: Python evaluates and discards
    it, so there is no attribute to read at runtime and it has to come off the
    AST. Parsed rather than grepped, for the reason the rest of this file exists.
    """
    import ast
    from pathlib import Path

    tree = ast.parse(Path(module_path).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not (isinstance(node, ast.ClassDef) and node.name == cls):
            continue
        body = node.body
        for i, stmt in enumerate(body[:-1]):
            named = (isinstance(stmt, ast.AnnAssign)
                     and isinstance(stmt.target, ast.Name)
                     and stmt.target.id == field)
            if not named:
                continue
            nxt = body[i + 1]
            if (isinstance(nxt, ast.Expr) and isinstance(nxt.value, ast.Constant)
                    and isinstance(nxt.value.value, str)):
                return nxt.value.value
            raise AssertionError(f"{cls}.{field} has no docstring under it")
    raise AssertionError(f"{cls}.{field} not found in {module_path}")


NO_MIRROR_YET = "R9 does not read that floor yet"

# Every spelling of "the calendar floor" this repository has. A tripwire that
# knew only ONE of them would stay green while R9 gained the floor by the other
# name -- and that is not hypothetical: the risk branch floors R9 with
# `seconds_since_last_close`, which computes the same fact as `age_at_least_s`
# and was written independently, in the same file, at the same time. Checking
# one name would have let the very drift this file exists for walk straight
# past it.
FLOOR_FUNCTIONS = ("age_at_least_s", "seconds_since_last_close")


def test_the_ceiling_does_not_claim_a_mirror_that_r9_has_not_got():
    """The claim and the code, held to each other in BOTH directions.

    ``max_age_s`` asserted in the present tense that the floor "is the *same
    function* R9 and the dashboard header read, so 'the figure the risk engine
    refuses to trade' stays one figure". R9 did not read it and does not today:
    ``r9_quote_freshness`` gates on ``OrderIntent.quote_age_s``, which is
    ``ChainSnapshot.quote_age_for(quote)``, which returns ``data_age_s``
    unchanged for an unstamped row -- every row in the live store.

    So the docstring must say so. And when R9 *does* gain the floor -- PRD 4.3,
    on the risk branch that owns ``risk/rules.py`` -- this fails, because a
    paragraph explaining a divergence that no longer exists is the next version
    of the same lie. One line to update, and the build tells you rather than
    trusting anyone to remember.

    Checked against **every** spelling of the floor, not just this module's.
    """
    from tbot.risk.rules import r9_quote_freshness

    doc = _field_docstring("src/tbot/data/chain_router.py",
                           "ChainRouter", "max_age_s")
    called = _calls_in(r9_quote_freshness)
    r9_floors = any(f in called for f in FLOOR_FUNCTIONS)

    if r9_floors:
        assert NO_MIRROR_YET not in doc, (
            "R9 now reads the calendar floor, so the ceiling and the gate DO "
            "mirror each other -- and max_age_s still carries the paragraph "
            "saying they do not. Delete it; the divergence it describes is "
            "over. (This failure is the handover from PRD 4.3's R9 half.) "
            "AND CHECK WHICH FLOOR IT READ: if R9 calls "
            "`seconds_since_last_close` while the router calls "
            "`age_at_least_s`, the gates agree today by coincidence and not "
            "by construction -- two implementations of one calendar fact is "
            "the copy this whole file exists to prevent. Consolidate them.")
    else:
        assert NO_MIRROR_YET in doc, (
            "max_age_s claims a mirror R9 has not got. r9_quote_freshness does "
            "not call age_at_least_s, so out of session the ceiling and the "
            "gate read different numbers and nothing says so")


def test_the_ceiling_is_never_looser_than_the_gate_it_claims_to_mirror():
    """Stricter is survivable; looser is the ceiling failing at its one job.

    ``max_age_s`` exists so the router "refuses to *prefer* precisely what the
    risk engine refuses to *trade*". While R9 reads the raw ``data_age_s`` and
    the router reads the floor, the two differ -- but the floor only ever
    *raises* an age, so the router stays at least as strict. This is the
    invariant that must survive whichever of the two moves next.

    Checked for an unstamped book, which is every row of the live store, at both
    an in-session and an after-hours instant.
    """
    for now in (IN_SESSION, AFTER_HOURS):
        snap = _snap("nasdaq_chain", now, age_s=900.0)
        ceiling_age = ChainRouter._ceiling_age(snap, now)
        gate_age = snap.quote_age_for(*snap.quotes)
        assert ceiling_age >= gate_age, (
            f"at {now:%a %H:%M} the router would prefer a book R9 refuses: "
            f"ceiling reads {ceiling_age:,.0f}s, the gate reads "
            f"{gate_age:,.0f}s")
