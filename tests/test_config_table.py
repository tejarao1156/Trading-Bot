"""Settings as editable rows, and the bounds a row cannot argue with."""
import json

from tbot.config import DEFAULTS
from tbot.storage.config_table import (
    BOUNDS,
    NEVER_SHARED,
    ConfigTable,
    validate_overlay,
)


def test_a_row_cannot_raise_a_risk_limit_past_its_designed_bound():
    """A settings table feeds the risk engine rather than bypassing it, which is
    in one way more dangerous: a bad value there does not look like an order, it
    looks like a policy, and it is obeyed silently on the next cycle."""
    accepted, complaints = validate_overlay(
        {"max_position_fraction": 0.95}, DEFAULTS)
    assert "max_position_fraction" not in accepted
    assert any("outside the safe range" in c for c in complaints)


def test_an_out_of_range_value_is_refused_rather_than_clamped():
    """Clamping would let a request for 95% of the account appear in the log as
    though 50% had been asked for -- the quiet accommodation that makes a limit
    meaningless."""
    accepted, complaints = validate_overlay({"capital": 1}, DEFAULTS)
    assert accepted == {}
    assert "refused rather than clamped" in complaints[0]


def test_a_value_inside_the_range_is_accepted():
    accepted, complaints = validate_overlay(
        {"max_cost_per_contract": 650.0}, DEFAULTS)
    assert accepted == {"max_cost_per_contract": 650.0}
    assert complaints == []


def test_a_threshold_low_enough_to_clear_without_conviction_is_refused():
    """The floor was 0.50, on the reasoning that "at or below a coin flip is not
    a threshold". That conflated two quantities.

    This number is not a win rate. It is the product of five factors each at
    most 1.0 -- conviction, flow, precedent, chart and data quality -- so 0.45 of
    it does not mean a 45% chance of being right; with good data and flow the
    quality terms alone multiply to about 0.80, capping the product well below
    any win-rate reading. The honest floor is the point below which the product
    clears with no conviction at all.
    """
    bad, _ = validate_overlay({"learning_act_threshold": 0.10}, DEFAULTS)
    good, _ = validate_overlay({"learning_act_threshold": 0.44}, DEFAULTS)
    assert bad == {}
    assert good == {"learning_act_threshold": 0.44}


def test_a_string_where_a_number_belongs_is_refused_not_coerced():
    """Coercing "800" quietly would hide the bug in whatever wrote it, until
    something divided by it."""
    accepted, complaints = validate_overlay(
        {"max_cost_per_contract": "800"}, DEFAULTS)
    assert accepted == {}
    assert "expected a number" in complaints[0]


def test_a_boolean_cannot_stand_in_for_a_number():
    """bool is a subclass of int, so True would otherwise pass as 1 and set a
    limit to one contract, one trade, or one second."""
    accepted, _ = validate_overlay({"max_trades_per_day": True}, DEFAULTS)
    assert accepted == {}


def test_a_number_cannot_stand_in_for_a_boolean():
    accepted, _ = validate_overlay({"dry_run": 1}, DEFAULTS)
    assert accepted == {}


def test_an_unknown_key_is_refused_because_nothing_would_read_it():
    """Accepting one creates a table of settings that appear to work and do
    nothing -- the mirror image of the twenty declared keys this project already
    found were read nowhere."""
    accepted, complaints = validate_overlay({"make_money_please": True}, DEFAULTS)
    assert accepted == {}
    assert "no such setting" in complaints[0]


def test_every_bounded_key_actually_exists():
    """A bound on a key nothing declares protects nothing."""
    missing = [k for k in BOUNDS if k not in DEFAULTS]
    assert not missing, f"bounds on keys that do not exist: {missing}"


def test_every_bound_admits_the_shipped_default():
    """A default outside its own bound would be refused at startup, so the bot
    would silently run on something else."""
    for key, (lo, hi) in BOUNDS.items():
        value = DEFAULTS[key]
        assert lo <= value <= hi, f"{key}={value} is outside its own bound {lo}-{hi}"


# ------------------------------------------------------- outage behaviour
def test_an_unreachable_database_yields_the_last_good_settings(tmp_path):
    """Not the built-in defaults. Silently reverting during an outage would
    change position sizing and risk limits at the moment the operator has least
    visibility into why."""
    cache = tmp_path / "config.json"
    cache.write_text(json.dumps({"max_cost_per_contract": 650.0}))
    t = ConfigTable(mirror=None, cache_path=cache)
    assert t.load(DEFAULTS) == {"max_cost_per_contract": 650.0}


def test_with_no_database_and_no_cache_the_built_in_defaults_stand(tmp_path):
    t = ConfigTable(mirror=None, cache_path=tmp_path / "absent.json")
    assert t.load(DEFAULTS) == {}


def test_an_unreadable_cache_does_not_stop_the_bot(tmp_path):
    cache = tmp_path / "config.json"
    cache.write_text("{ not json")
    assert ConfigTable(mirror=None, cache_path=cache).load(DEFAULTS) == {}


def test_one_bad_row_does_not_discard_the_good_ones():
    accepted, complaints = validate_overlay(
        {"max_cost_per_contract": 700.0, "capital": -5, "cycle_seconds": 90},
        DEFAULTS)
    assert accepted == {"max_cost_per_contract": 700.0, "cycle_seconds": 90}
    assert len(complaints) == 1


def test_a_machine_specific_path_never_travels_through_the_table():
    """Not theoretical. Seeding every key meant one process's temporary
    directory was served back to another as policy, so a second run wrote into
    the first one's database. A shared table cannot hold a path coherently."""
    from tbot.storage.config_table import NEVER_SHARED

    accepted, complaints = validate_overlay(
        {"sqlite_path": "/tmp/someone-elses.db", "data_dir": "/tmp/theirs"},
        DEFAULTS)
    assert accepted == {}
    assert len(complaints) == 2
    assert "sqlite_path" in NEVER_SHARED


def test_a_credential_is_never_stored_in_or_read_from_the_table():
    """They belong in .env at mode 600, not in a database anyone with read
    access can select from."""
    accepted, _ = validate_overlay(
        {"openrouter_api_key": "sk-or-v1-leaked"}, DEFAULTS)
    assert accepted == {}


def test_the_mode_flags_cannot_be_flipped_from_a_row():
    """Turning off dry_run, or leaving learning mode, is a larger decision than
    a settings table should make by itself."""
    accepted, _ = validate_overlay(
        {"dry_run": False, "learning_mode": False}, DEFAULTS)
    assert accepted == {}


def test_nothing_excluded_is_also_seeded():
    """Excluding a key from reads while still writing it would leak the value
    into the table, which for a credential is the whole problem."""
    from tbot.storage.config_table import NEVER_SHARED

    class _Spy:
        enabled = True

        def __init__(self):
            self.written: list[str] = []

        def apply_schema(self, sql):
            return True

        def connect(self):
            return False        # nothing to purge from a stub

        def write(self, table, row, conflict_key=None):
            self.written.append(row["key"])
            return True

    spy = _Spy()
    ConfigTable(mirror=spy).seed(DEFAULTS, now="2026-09-08T00:00:00Z")
    assert not (set(spy.written) & NEVER_SHARED)
    assert "max_cost_per_contract" in spy.written


def test_a_setting_that_no_longer_exists_is_removed_not_merely_refused():
    """A renamed or deleted key leaves a row nothing reads, and every start then
    logs it refused -- which trains the reader to ignore a warning that exists to
    be read.

    Seen live: `llm_cycle_budget_s` was refused on every cycle long after the
    key had gone. The project's own config audit already refuses to let a
    *pending* list keep stale entries, for exactly this reason.
    """
    class _Spy:
        enabled = True

        def __init__(self):
            # A key that is genuinely gone. `llm_cycle_budget_s` stood here
            # until the agent layer was wired in and made it real again, at
            # which point this test was asserting that a live setting be
            # deleted -- a test encoding a fact about the config rather than
            # the behaviour it is named for.
            self.rows = ["max_cost_per_contract", "retired_setting_from_2025"]
            self.deleted: list[str] = []
            self.written: list[str] = []

        def apply_schema(self, sql):
            return True

        def connect(self):
            return True

        def write(self, table, row, conflict_key=None):
            self.written.append(row["key"])
            return True

        class _Cur:
            def __init__(self, outer):
                self.o = outer
                self.rowcount = 0

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def execute(self, sql, params=None):
                if sql.strip().upper().startswith("SELECT KEY"):
                    self._rows = [(k,) for k in self.o.rows]
                elif "DELETE" in sql.upper():
                    doomed = set(params[0])
                    self.o.deleted = sorted(doomed & set(self.o.rows))
                    self.rowcount = len(self.o.deleted)

            def fetchall(self):
                return getattr(self, "_rows", [])

        @property
        def _conn(self):
            spy = self

            class _C:
                def cursor(self_inner):
                    return spy._Cur(spy)
            return _C()

    spy = _Spy()
    ConfigTable(mirror=spy).seed(DEFAULTS, now="2026-09-08T00:00:00Z")
    assert "retired_setting_from_2025" in spy.deleted, \
        "a dead key must not survive"
    assert "max_cost_per_contract" not in spy.deleted, "a live key must"


# --------------------------------------------- settings that change nothing
class _SeedSpy:
    """A mirror that only records what `seed` asked it to write."""

    enabled = True

    def __init__(self):
        self.written: list[str] = []

    def apply_schema(self, sql):
        return True

    def connect(self):
        return False            # nothing to purge from a stub

    def write(self, table, row, conflict_key=None):
        self.written.append(row["key"])
        return True


def test_a_key_nothing_reads_is_not_offered_as_an_editable_setting():
    """The module's own docstring gives the reason, for the other direction.

    An unknown key is refused because "nothing reads it, so it would appear to
    work and do nothing" -- and then `seed` wrote eleven keys in exactly that
    state into the table itself, where they appear in the operator's settings
    list beside the ones that matter. `fee_occ_per_contract` and its four
    siblings are named nowhere outside `config.py`; `tests/test_config.py`
    keeps the ledger of them and calls each one "a promise not yet kept".

    Offering a setting the system will ignore is worse than not offering it,
    because a missing key at least fails visibly.
    """
    from tbot.storage.config_table import NOT_YET_READ

    spy = _SeedSpy()
    ConfigTable(mirror=spy).seed(DEFAULTS, now="2026-09-08T00:00:00Z")
    assert not (set(spy.written) & NOT_YET_READ), (
        f"seeded but read by nothing: "
        f"{sorted(set(spy.written) & NOT_YET_READ)}")
    assert "max_cost_per_contract" in spy.written, "a live key is still offered"


def test_a_row_for_a_key_nothing_reads_is_refused_with_the_reason():
    """An older build seeded them, so the rows exist. Accepting one would put a
    value into the overlay that no part of the system will ever consult."""
    accepted, complaints = validate_overlay(
        {"fee_occ_per_contract": 0.05}, DEFAULTS)
    assert accepted == {}
    assert "nothing reads it" in complaints[0]


def test_the_unread_list_only_holds_keys_that_are_really_unread():
    """The list earns its keep by shrinking, and only if it cannot go stale.

    Exact string constants out of the AST, not a grep, and `config.py` and this
    module are skipped: a key named in `BOUNDS`, `NEVER_SHARED` or
    `NOT_YET_READ` is being described, not read. Wiring a key up means deleting
    its line, and this fails until it is deleted.

    ``shadow_learning/research/lab_gates.py`` is skipped on the same ground. Its
    ``NEVER_LOOSENED`` is a prohibition list -- the keys a Strategy Lab gate
    profile may never set, the fee schedule among them -- and a key forbidden
    by name is being described, not read. Counting it would let a key be marked
    wired by banning it, which is backwards.
    """
    import ast
    import pathlib

    import tbot
    from tbot.storage.config_table import NOT_YET_READ

    src = pathlib.Path(tbot.__file__).parent
    named: set[str] = set()
    for path in sorted(src.rglob("*.py")):
        if path.name in {"config.py", "config_table.py", "lab_gates.py"}:
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and node.value in NOT_YET_READ:
                named.add(node.value)
    assert not named, (
        f"{sorted(named)}: now read by the system. Delete from NOT_YET_READ in "
        f"the same change that wired it up.")
    assert set(DEFAULTS) >= NOT_YET_READ, "a key that is gone is not pending"
    assert not (NOT_YET_READ & NEVER_SHARED), "one exclusion is enough"
