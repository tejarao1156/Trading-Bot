"""Settings as editable rows, and the bounds a row cannot argue with."""
import json

from tbot.config import DEFAULTS
from tbot.storage.config_table import BOUNDS, ConfigTable, validate_overlay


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


def test_a_threshold_at_or_below_a_coin_flip_is_refused():
    """Below 0.5 it is not a threshold, it is noise."""
    bad, _ = validate_overlay({"learning_act_threshold": 0.3}, DEFAULTS)
    good, _ = validate_overlay({"learning_act_threshold": 0.62}, DEFAULTS)
    assert bad == {}
    assert good == {"learning_act_threshold": 0.62}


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
