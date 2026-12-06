"""Eight of thirteen round trips came from `opening_drive`. None of its editable
numbers had a `BOUNDS` entry, so a settings row could set any of them to
anything and `apply_overlay` would accept it in silence.

The one that mattered most is coupled to a constant in a different package by
arithmetic and by nothing else. ``opening_drive_start_min`` (now retired and
replaced by ``opening_drive_first_entry_min``, 3 Oct 2026, see below) was 16.0 minutes
after the official open; the chain the proposal is priced from is
``ASSUMED_DELAY_S`` = 900s behind. At open+16 the freshest chain content is
stamped one minute *after* the bell. At open+14 it is stamped one minute
*before* it -- the previous session's book, wearing today's clock.

That is measured rather than argued: every opening-window Nasdaq book in the
recorded store is 100.0% identical, mid for mid, to the previous session's last
book, while the first book after open+15m is 0.0% identical on 538-558 shared
contracts. One minute is the entire margin, and nothing in the build knew the
two numbers were related.

**And then the ledger was selected by a name.** The first version of this file
chose which keys to check with ``k.startswith("opening_drive_")``, which is a
claim about spelling rather than about what the money path reads. Three things
were wrong with the work it guarded, and all three are regression-tested below:

(a) The prefix missed a live key. ``drive_refire_min_gap_min`` is read at
    ``opening_drive.py:656``, on the same line of the same function as two keys
    the prefix did catch, and is a live settings row. It had no bound, and
    ``blocked`` skips the whole time condition when it is 0 -- so a row of zero
    deleted a guard rather than loosening it. The prefix test passed, and always
    would have.

(b) Two of the six bounds did not enforce what their own comments claimed.
    ``opening_drive_max_cost_fraction`` ceilinged at 1.0 against an inclusive
    check, admitting the single value at which ``lab_budget < desk`` -- asserted
    by two other tests -- is false. And ``opening_drive_end_min``'s comment said
    its floor stopped a row putting the end at or below the start; two
    independent scalar ranges cannot say that, and ``{start: 60, end: 17}``
    passed both.

(c) The unbounded key that mattered most was not in the drive at all.
    ``target_friction_multiple`` is R6, the cost gate that the house rules put
    before every other consideration, and a row could set it to 1.

So the ledger is now derived from the READERS: the AST of the money-path
modules, every ``config.get("k")`` and ``config["k"]`` in them, narrowed to the
numeric keys ``DEFAULTS`` declares. A key that is read and not bounded fails the
build, and an exemption must name a key that is still read or it fails too.
"""
import ast
import pathlib

import tbot
from tbot.config import DEFAULTS
from tbot.data.nasdaq_chain import ASSUMED_DELAY_S
from tbot.shadow_learning.compute.opening_drive import lab_budget
from tbot.storage.config_table import (
    BOUNDS,
    NEVER_SHARED,
    NOT_YET_READ,
    RELATIONS,
    validate_overlay,
)

SRC = pathlib.Path(tbot.__file__).parent

MONEY_PATH = (
    "risk/rules.py",            # the rules that refuse or allow an order
    "risk/cost_gate.py",        # R6's line, written once (QUICK-PROFIT-2): R6 and every ranker call it
    "shadow_learning/compute/signal_desk.py",   # the live signal desk's proposer
    "shadow_learning/compute/opening_drive.py", # the proposer that has actually traded
    "compute/contract_selection.py",  # its contract pick, shared with two others (11 Nov 2026)
    "compute/decision.py",      # the ranker every proposer draws from
    "app.py",                   # the cycle that assembles and submits
    "paper_trading/compute/long_term.py",       # the proposer that trades on paper since 27 Oct 2026, and its profile
    "paper_trading/risk/long_term_exits.py",    # long_term's own exit rule (the stop, the target, the profit floor)
)
"""The modules a number has to be read in before it can move money.

Named rather than globbed. A glob over ``src`` would pull in the offline
Strategy Lab, the research writers and the dashboard, and a bound justified
"because something somewhere reads it" is a bound nobody can argue with or
check. These seven are where an intent is built, priced, gated and sent.
"""

CONFIG_HOLDERS = frozenset({"config", "cfg"})
"""What the configuration dict is called where it is read.

``config``, ``cfg``, ``self.config``, ``ctx.config``, ``app.config`` -- the
match is on the final identifier, so an attribute chain of any length counts.
"""

BOUNDS_EXEMPT: dict[str, str] = {
    # key: why a hard range would be wrong for it, in one sentence.
    #
    # Empty, and that is the current truth rather than an omission: all 40
    # numeric keys the money path reads are bounded. The mechanism exists
    # because "I could not justify a range from the reader" must be sayable out
    # loud instead of by quietly leaving a key off a list -- and because an
    # exemption that outlives its key is the same stale-ledger failure this
    # project has already paid for twice. `test_an_exemption_for_a_key_nobody_
    # reads_any_more_fails_the_build` is what stops that.
}
"""Keys the money path reads that are deliberately left unbounded, and why.

An entry is a promise that the reader was looked at and no honest range came
out of it. It is not a place to park a key that is merely inconvenient, and it
cannot go stale: naming a key nothing reads any more fails the build.
"""


# --------------------------------------------------------------- the ledger
def _reads_config(node: ast.AST) -> bool:
    """Whether this expression is the configuration dict under some name."""
    if isinstance(node, ast.Name):
        return node.id in CONFIG_HOLDERS
    if isinstance(node, ast.Attribute):
        return node.attr in CONFIG_HOLDERS
    return False


def config_keys_read(path: pathlib.Path) -> dict[str, int]:
    """Every literal config key one module reads, mapped to its first line.

    Both spellings, because both are used on the money path and the two are
    the same act: ``config["k"]`` in `risk/rules.py`, ``config.get("k", d)`` in
    `shadow_learning/compute/opening_drive.py`. A non-literal subscript -- ``config.get(
    SIGNAL_CONFIG_KEYS[name])`` -- is not matched, deliberately: this ledger
    reports what it can prove rather than guessing at a name.
    """
    found: dict[str, int] = {}
    for node in ast.walk(ast.parse(path.read_text())):
        key: str | None = None
        if (isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and node.func.attr == "get"
                and _reads_config(node.func.value)
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)):
            key = node.args[0].value
        elif (isinstance(node, ast.Subscript)
                and _reads_config(node.value)
                and isinstance(node.slice, ast.Constant)
                and isinstance(node.slice.value, str)):
            key = node.slice.value
        if key is not None:
            found.setdefault(key, node.lineno)
    return found


def money_path_reads() -> dict[str, str]:
    """``{key: "module:line"}`` for every config key the money path reads."""
    out: dict[str, str] = {}
    for rel in MONEY_PATH:
        for key, line in config_keys_read(SRC / rel).items():
            out.setdefault(key, f"{rel}:{line}")
    return out


def numbers_the_money_path_reads() -> dict[str, str]:
    """The subset a settings row could put a number into.

    ``NEVER_SHARED`` keys never travel through the table in either direction
    and ``NOT_YET_READ`` keys are refused on the way in, so neither can be set
    by a row and neither needs a range. Booleans are excluded because a bound
    on a switch says nothing.
    """
    return {k: where for k, where in money_path_reads().items()
            if k in DEFAULTS
            and isinstance(DEFAULTS[k], (int, float))
            and not isinstance(DEFAULTS[k], bool)
            and k not in NEVER_SHARED
            and k not in NOT_YET_READ}


def unbounded(read: dict[str, str], bounds, exempt) -> dict[str, str]:
    """Keys read on the money path with neither a bound nor an exemption."""
    return {k: where for k, where in read.items()
            if k not in bounds and k not in exempt}


def stale_exemptions(read: dict[str, str], exempt) -> list[str]:
    """Exemptions naming a key the money path no longer reads."""
    return sorted(k for k in exempt if k not in read)


# ------------------------------------------------- the ledger, on this repo
def test_the_money_path_ledger_is_not_empty_and_is_derived_from_readers():
    """If the AST walk ever matches nothing, every check below passes vacuously.

    The real risk of deriving a ledger from source is that the derivation
    quietly stops working -- a refactor renames ``config`` to ``settings``, the
    walk matches nothing, and a test that fails the build for unbounded keys
    reports success because it has no keys at all.
    """
    read = numbers_the_money_path_reads()
    assert len(read) >= 35, (
        f"the reader walk found only {len(read)} numeric keys on the money "
        f"path; it found 40 when written, so either the money path has been "
        f"gutted or the walk has stopped matching how config is read")
    # Three spellings that must all be matched, from three different modules.
    for key, spelling in (
            ("target_friction_multiple", 'ctx.config["k"]'),
            ("opening_drive_first_entry_min", 'config.get("k", default)'),
            ("signal_grading_horizon_min", 'config.get("k", default)')):
        assert key in read, f"the walk missed {key}, read as {spelling}"


def test_every_number_the_money_path_reads_has_a_bound():
    """A key with no `BOUNDS` entry is accepted at any value a row can hold."""
    read = numbers_the_money_path_reads()
    missing = unbounded(read, BOUNDS, BOUNDS_EXEMPT)
    assert not missing, (
        "read on the money path and settable to anything: "
        + ", ".join(f"{k} ({where})" for k, where in sorted(missing.items())))


def test_a_name_prefix_is_not_a_reader_and_missed_a_live_key():
    """The ledger was selected by spelling, so it could not see this one.

    ``drive_refire_min_gap_min`` is read at `opening_drive.py:656`, two lines
    below ``opening_drive_max_fires_per_day`` and in the same call. It is a
    live settings row. It does not begin with "opening_drive_", so the
    prefix-selected ledger that was supposed to find unbounded drive numbers
    never looked at it -- and would never have looked at it, at any value, on
    any day.
    """
    read = numbers_the_money_path_reads()
    key = "drive_refire_min_gap_min"
    assert key in read, f"{key} is no longer read on the money path"
    assert not key.startswith("opening_drive_"), (
        "the key has been renamed into the prefix, which makes this test's "
        "point moot -- but check the ledger is still derived from readers")
    assert key in BOUNDS, (
        f"{key} is read at {read[key]} and has no bound; a prefix said "
        f"otherwise because it was reading the name and not the module")


def test_a_row_of_zero_deletes_the_refire_guard_instead_of_loosening_it():
    """`blocked` tests `min_gap_min > 0` before it measures anything.

    So zero is not "no minimum gap", it is the time condition removed: the only
    thing left standing between a fire and the identical reading a minute later
    is the move-change check. That is the 2026-09-15 defect -- consecutive
    one-minute cycles on a single reading, the first trade in double size --
    with one of its two guards switched off by a number.
    """
    accepted, complaints = validate_overlay(
        {"drive_refire_min_gap_min": 0.0}, DEFAULTS)
    assert "drive_refire_min_gap_min" not in accepted
    assert any("drive_refire_min_gap_min" in c for c in complaints), complaints

    ok, _ = validate_overlay({"drive_refire_min_gap_min": 45.0}, DEFAULTS)
    assert ok["drive_refire_min_gap_min"] == 45.0, \
        "a longer gap is the safer direction and must stay settable"


def test_an_exemption_for_a_key_nobody_reads_any_more_fails_the_build():
    """A ledger that can go stale is a ledger that stops being read.

    Checked on the real exemption list, and the mechanism is checked on a
    synthetic one -- otherwise an empty list would make this pass for the wrong
    reason, which is exactly the shape of the bug this file exists about.
    """
    read = numbers_the_money_path_reads()
    assert not stale_exemptions(read, BOUNDS_EXEMPT), (
        "exempted from bounds and no longer read on the money path: "
        + ", ".join(stale_exemptions(read, BOUNDS_EXEMPT)))

    # The mechanism itself, on inputs that do not depend on today's source.
    assert stale_exemptions({"a": "x.py:1"}, {"b": "gone"}) == ["b"]
    assert stale_exemptions({"a": "x.py:1"}, {"a": "still here"}) == []
    # And an exemption really does excuse a key from needing a bound.
    assert unbounded({"a": "x.py:1"}, {}, {"a": "reason"}) == {}
    assert unbounded({"a": "x.py:1"}, {}, {}) == {"a": "x.py:1"}


# ------------------------------------------- the start of the drive window
# Rewritten 3 Oct 2026 for the 09:31 start (operator: "Go"). The two tests below
# used to pin a floor of 15 minutes on `opening_drive_start_min`, the arithmetic
# coupling to ASSUMED_DELAY_S. That coupling is not gone; it moved to where the
# book is in hand (`opening_drive.book_refusal`, called by `select_contract`),
# where it can be the point-in-time fact it always stood for. What each test
# protects now is stated in its own docstring.
def test_the_start_of_the_window_is_one_bar_and_the_chain_delay_floor_moved_to_the_book():
    """The settings floor is one bar; the 900 s protection did not disappear.

    Formerly ``test_the_start_of_the_window_is_floored_at_the_chain_delay``,
    which asserted ``lo >= ASSUMED_DELAY_S / 60``. That would refuse the 09:31
    start the operator asked for, so it cannot stand. What it protected -- the
    drive pricing last session's book at open+14 -- is held by the book check,
    and this asserts the *relationship* exactly as the old test did: it reads
    ``ASSUMED_DELAY_S``, so raising the delay without the check following it
    fails the build rather than silently spending the margin.
    """
    import datetime as dt

    from tbot.data.chain import ChainSnapshot
    from tbot.market_calendar import ET, session_for
    from tbot.shadow_learning.compute.opening_drive import DriveReading, book_refusal

    lo, hi = BOUNDS["opening_drive_first_entry_min"]
    assert lo == 1.0, "one bar: the first final one-minute bar closes at 09:31"
    assert lo <= DEFAULTS["opening_drive_first_entry_min"] <= hi, (
        "the shipped default is outside its own bound")

    day = dt.date(2026, 9, 8)
    opened = session_for(day).open
    delay_min = ASSUMED_DELAY_S / 60.0
    # The claim is what varies, as in the early-start test of the floor itself:
    # a book that states exactly the delay is refused by its own arithmetic and
    # never reaches the floor, so alone it leaves `age = max(age,
    # ASSUMED_BOOK_DELAY_S)` deletable (an independent reviewer deleted it on
    # 3 Oct 2026 and this test stayed green). A book that claims NO delay is the
    # one only the floor holds back.
    for claimed in (ASSUMED_DELAY_S, 0.0):
        for minutes_in, refused in ((delay_min - 1.0, True), (delay_min + 1.0, False)):
            at = (opened + dt.timedelta(minutes=minutes_in)).astimezone(ET)
            # a source whose age is only assumed: unstamped, the declared delay
            book = ChainSnapshot(source="nasdaq_chain", snapshot_ts=at, ingest_ts=at,
                                 spot=400.0, publisher_stamped=False,
                                 assumed_delay_s=claimed)
            reading = DriveReading(at=at, fires=True, in_window=True, direction="up",
                                   move=0.004, session_open=400.0, last=401.6, why="x")
            assert (book_refusal(book, reading) is not None) is refused, (
                f"at open+{minutes_in:g}m a book claiming {claimed:g}s, held to "
                f"{ASSUMED_DELAY_S:g}s, {'must' if refused else 'may'} be refused")


def test_a_settings_row_below_one_bar_is_refused_not_clamped():
    """`apply_overlay` obeys an unbounded row in silence; this proves it cannot.

    Formerly ``test_a_settings_row_below_the_chain_delay_is_refused_not_clamped``
    (a row of 5.0 was refused). 5.0 is now legal -- the book check is what
    stands between a start and a stale book -- and the refusal moved to what is
    still meaningless: a start before the first closed bar.

    Refused rather than clamped is the existing house rule: a clamp would let
    the table believe it had set something it had not.
    """
    for bad in (0.0, 0.5, -1.0):
        accepted, complaints = validate_overlay(
            {"opening_drive_first_entry_min": bad}, DEFAULTS)
        assert "opening_drive_first_entry_min" not in accepted, bad
        assert any("opening_drive_first_entry_min" in c for c in complaints), complaints

    for good in (1.0, 5.0, 20.0):
        ok, _ = validate_overlay({"opening_drive_first_entry_min": good}, DEFAULTS)
        assert ok["opening_drive_first_entry_min"] == good, \
            "a value inside the range must still be settable"


# ----------------------------------- a bound that admitted its own exception
def test_the_cost_fraction_ceiling_admitted_the_value_the_invariant_excludes():
    """Rewritten 2026-10-01 for the operator-approved whole-cap budget.

    This used to say the bound's 1.0 ceiling admitted the one value at which
    ``lab_budget(config) < desk`` is false, because ``validate_overlay`` tests
    ``lo <= value <= hi``. The invariant is now "the drive never spends more
    than the desk's cap" (``<=``), the key is ``opening_drive_budget_share``,
    and the bound is made to agree with THAT: 1.0 is the whole cap and is
    allowed, and nothing above it is, because a budget above R2's cap is an
    order the risk engine can only refuse. A bound whose comment appeals to an
    invariant it does not enforce is worse than no bound.
    """
    key = "opening_drive_budget_share"
    lo, hi = BOUNDS[key]
    assert hi == 1.0, f"{key} ceilings at {hi}, not the desk's whole cap"

    ok, _ = validate_overlay({key: 1.0}, DEFAULTS)
    assert ok[key] == 1.0
    for over in (1.0000001, 1.01, 2.0):
        accepted, complaints = validate_overlay({key: over}, DEFAULTS)
        assert key not in accepted, over
        assert any(key in c for c in complaints), complaints

    # Every value the bound admits keeps the invariant: never above the cap.
    desk = min(DEFAULTS["capital"] * DEFAULTS["max_position_fraction"],
               DEFAULTS["max_cost_per_contract"])
    for value in (lo, hi):
        ok, _ = validate_overlay({key: value}, DEFAULTS)
        assert ok[key] == value
        assert lab_budget({**DEFAULTS, key: value}) <= desk, (
            f"at {key}={value} the drive spends more than the desk's cap")


# -------------------------------------- what a scalar range cannot say alone
def test_two_scalar_ranges_cannot_say_the_window_starts_before_it_ends():
    """`opening_drive_end_min`'s floor was commented as if it could.

    It cannot, and this proves the gap in the mechanism rather than trusting
    the comment: both halves of ``{start: 60, end: 17}`` sit inside their own
    ranges. Something other than a range has to refuse it, and `RELATIONS` is
    that something -- checked in `validate_overlay`, whose output is what
    `config_sync.apply_overlay` merges, so a row refused here never reaches the
    running configuration.
    """
    s_lo, s_hi = BOUNDS["opening_drive_first_entry_min"]
    e_lo, e_hi = BOUNDS["opening_drive_end_min"]
    assert s_lo <= 60.0 <= s_hi and e_lo <= 17.0 <= e_hi, (
        "the ranges no longer admit the pair, which would make this test pass "
        "for a reason it is not testing")

    accepted, complaints = validate_overlay(
        {"opening_drive_first_entry_min": 60.0, "opening_drive_end_min": 17.0},
        DEFAULTS)
    assert accepted == {}, (
        "an empty drive window was accepted; it never fires and logs nothing")
    assert any("opening_drive_end_min" in c for c in complaints), complaints


def test_a_row_moving_one_half_of_a_pair_is_judged_against_the_other():
    """The dangerous row sets one key, not two.

    Nothing in the table has to mention ``opening_drive_end_min`` for a start
    of 60 to empty the window; the standing end is what it collides with. So
    the check is against the configuration the row is about to join, and the
    key that is refused is the one the row offered.

    The value is 60.0 and not something wilder on purpose. 60.0 is the top of
    ``opening_drive_first_entry_min``'s own range, so its scalar bound accepts it and
    ONLY the relation can refuse it. A first draft of this test used 300.0,
    which the scalar bound rejects on its own -- so it passed with the relation
    deleted, which is the decoration this repository keeps finding.
    """
    standing = {**DEFAULTS, "opening_drive_end_min": 30.0}
    s_lo, s_hi = BOUNDS["opening_drive_first_entry_min"]
    assert s_lo <= 60.0 <= s_hi, (
        "60.0 must sit inside the start's own range or this test proves "
        "nothing about the relation")

    accepted, complaints = validate_overlay(
        {"opening_drive_first_entry_min": 60.0}, standing)
    assert accepted == {}, (
        "a start after the standing end was accepted, leaving a window the "
        "drive can never be inside")
    assert any("opening_drive_first_entry_min" in c for c in complaints), complaints
    assert any("opening_drive_end_min" in c for c in complaints), (
        "the complaint must name the standing value it collided with, or the "
        "operator cannot tell why a perfectly legal number was refused")

    ok, _ = validate_overlay({"opening_drive_first_entry_min": 20.0}, standing)
    assert ok == {"opening_drive_first_entry_min": 20.0}, \
        "a start still inside the standing window must be settable"


def test_the_complaint_names_whichever_half_was_standing_not_always_the_upper():
    """A row can offer either half, so the message cannot assume which.

    The first draft of this complaint hard-coded the upper key as "the value
    already standing". For a row that sets only ``opening_drive_end_min`` that
    is exactly backwards: it names the row's own value as the one nobody
    offered, and sends the operator to edit a key that is already correct.
    """
    low_only, _ = validate_overlay(
        {"opening_drive_first_entry_min": 60.0},
        {**DEFAULTS, "opening_drive_end_min": 30.0})
    high_only, high_says = validate_overlay(
        {"opening_drive_end_min": 20.0},
        {**DEFAULTS, "opening_drive_first_entry_min": 40.0})
    assert low_only == {} and high_only == {}
    said = " ".join(high_says)
    assert "opening_drive_first_entry_min=40.0 is the value already standing" in said, (
        f"the row offered opening_drive_end_min, so the standing half is "
        f"opening_drive_first_entry_min: {said}")


def test_an_equal_start_and_end_is_an_empty_window_not_a_narrow_one():
    """`read_drive` tests `start <= local < end`, so equality fires never."""
    accepted, _ = validate_overlay(
        {"opening_drive_first_entry_min": 30.0, "opening_drive_end_min": 30.0},
        DEFAULTS)
    assert accepted == {}


def test_a_band_whose_maximum_falls_under_its_minimum_refuses_everything():
    """The same defect wearing three other names.

    R4 (`lo <= |delta| <= hi`), R5 (`lo <= width <= hi`) and the research
    record's own band all read two keys as an interval, and each can be emptied
    by a row that satisfies both of the keys' own ranges.
    """
    for lower, upper in (("single_leg_delta_min", "single_leg_delta_max"),
                         ("spread_width_min", "spread_width_max"),
                         ("option_book_min_abs_delta",
                          "option_book_max_abs_delta")):
        hi_lo, _ = BOUNDS[upper]
        _, lo_hi = BOUNDS[lower]
        assert hi_lo < lo_hi, (
            f"{upper} cannot be put below {lower} by any row inside their own "
            f"ranges, so this pair no longer needs a relation")
        accepted, complaints = validate_overlay(
            {lower: lo_hi, upper: hi_lo}, DEFAULTS)
        assert accepted == {}, f"{lower}={lo_hi} over {upper}={hi_lo} accepted"
        assert any(upper in c for c in complaints), complaints


READ_THROUGH_A_NAMED_CONSTANT = {
    "long_term_profit_floor_arm": ("paper_trading/compute/long_term.py", "_FLOOR_ARM_KEY"),
    "long_term_profit_floor_level": ("paper_trading/compute/long_term.py", "_FLOOR_LEVEL_KEY"),
}
"""Keys a money-path module reads as ``config[NAME]``, where ``NAME = "<key>"`` is a module constant (the walk above sees only
string literals). Each is checked in the source, so a module that stops reading the key fails the test (the profit floor, wave 5,
24 Nov 2026: ``profit_floor_from_config`` reads both keys this way)."""


def _read_through_a_named_constant(key: str) -> bool:
    if key not in READ_THROUGH_A_NAMED_CONSTANT:
        return False
    rel, name = READ_THROUGH_A_NAMED_CONSTANT[key]
    source = (SRC / rel).read_text()
    return f'{name} = "{key}"' in source and f"config[{name}]" in source


def test_every_relation_names_real_keys_that_the_money_path_reads():
    """A relation between keys nothing reads protects nothing.

    The same rule the exemption list is held to, for the same reason: a ledger
    that can go stale stops being read.
    """
    read = numbers_the_money_path_reads()
    for lower, upper, strict, why in RELATIONS:
        for key in (lower, upper):
            assert key in DEFAULTS, f"{key} in RELATIONS is not a setting"
            assert key in read or _read_through_a_named_constant(key), (
                f"{key} in RELATIONS is not read on the money path any more")

            assert key in BOUNDS, f"{key} is in RELATIONS but has no range"
        assert isinstance(strict, bool)
        assert why and len(why) > 20, (
            f"{lower}/{upper} has no stated consequence; a relation nobody can "
            f"justify is one the next reader will delete")


def test_a_key_read_through_a_named_constant_was_not_checked_in_the_source():
    """The allowance above is checked, not trusted: each key is defined as its module's constant and read through it."""
    for key in READ_THROUGH_A_NAMED_CONSTANT:
        assert _read_through_a_named_constant(key), key
    assert not _read_through_a_named_constant("long_term_stop_fraction")


# ------------------------------------------------------- the cost gate (R6)
def test_the_multiple_that_gates_every_trade_was_the_one_left_unbounded():
    """R6 is "cost gates everything", and a row could set it to 1.

    Worse than an ordinary unbounded gate, because R6 cannot catch it. All
    three producers of a profit target set the target from this same key, so
    lowering it lowers the target and the threshold together and the rule goes
    on passing: nothing is refused, the trade just aims at less. At 1.0 the
    target is exactly the round-trip friction, so a position that reaches it
    has broken even.
    """
    assert "target_friction_multiple" in BOUNDS
    lo, hi = BOUNDS["target_friction_multiple"]
    # Updated 2026-10-05 (QUICK-PROFIT): the floor was 10.0, "a tenth of the target". The
    # operator overrode the rule on paper money (multiple 4, a $12 quick-profit tier; CLAUDE.md
    # section 4), so the floor admits 3 -- the line the tier draws is $4.00 of friction there --
    # and no lower. 10.0 stays inside the range: it is the rollback.
    assert lo == 3.0, (
        f"the operator's multiple is 4 and the floor admits 3; a floor of {lo} either refuses "
        f"the shipped value or lets a row buy trades aiming at less than a third of the cost")
    for ok_value in (3.0, 4.0, 10.0):
        taken, none = validate_overlay({"target_friction_multiple": ok_value}, DEFAULTS)
        assert taken == {"target_friction_multiple": ok_value} and not none, ok_value

    accepted, complaints = validate_overlay(
        {"target_friction_multiple": 1.0}, DEFAULTS)
    assert accepted == {}
    assert any("target_friction_multiple" in c for c in complaints), complaints

    ok, _ = validate_overlay({"target_friction_multiple": hi}, DEFAULTS)
    assert ok["target_friction_multiple"] == hi, \
        "a stricter multiple must stay settable"


def test_all_three_producers_of_a_profit_target_read_the_same_key():
    """Which is why lowering it cannot be caught by the rule that reads it.

    Asserted from the source rather than from the claim, because the claim is
    the whole argument for the floor: if one producer ever set a target some
    other way, R6 would start binding again and this floor would deserve
    rewriting instead of trusting.
    """
    producers = [rel for rel in MONEY_PATH
                 if "target_friction_multiple" in config_keys_read(SRC / rel)]
    # R6's own read moved into `risk/cost_gate.py` (QUICK-PROFIT-2), the one function R6 and the
    # pre-ranking sites call, so the consumer of the stated target is named there now.
    assert set(producers) >= {"risk/cost_gate.py", "shadow_learning/compute/signal_desk.py",
                              "app.py"}, producers


# --------------------------------------------- the defaults sit inside them
def test_no_shipped_default_sits_outside_its_own_bound():
    """A bound the default itself violates refuses the configuration the bot
    was built with, which is a worse failure than having no bound at all."""
    outside = [(k, DEFAULTS[k], BOUNDS[k]) for k in BOUNDS
               if k in DEFAULTS
               and isinstance(DEFAULTS[k], (int, float))
               and not isinstance(DEFAULTS[k], bool)
               and not (BOUNDS[k][0] <= DEFAULTS[k] <= BOUNDS[k][1])]
    assert not outside, outside


def test_the_shipped_defaults_satisfy_every_relation_too():
    """Same failure by the other door: a relation the built-in configuration
    breaks would refuse the bot's own settings the first time a row touched
    either half of the pair."""
    broken = []
    for lower, upper, strict, _ in RELATIONS:
        lo, hi = DEFAULTS[lower], DEFAULTS[upper]
        if not ((lo < hi) if strict else (lo <= hi)):
            broken.append((lower, lo, upper, hi, strict))
    assert not broken, broken


def test_every_bound_admits_a_whole_range_and_not_a_single_point():
    """A range whose ends meet is a constant written where a setting goes.

    It would be obeyed, reported as configurable on the dashboard and refuse
    every value but one -- including every value an operator could reasonably
    try -- which is a worse way to say "not configurable" than not offering the
    key at all.
    """
    degenerate = [(k, b) for k, b in BOUNDS.items() if b[0] >= b[1]]
    assert not degenerate, degenerate
