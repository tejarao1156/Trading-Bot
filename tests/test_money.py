"""tbot.money: the single switch, read once, and its pure helpers.

Design: docs/audit/DESIGN-real-money-switch.md, sections 2 and 4.4. Nothing in
this module is wired into the app yet -- these tests only prove the switch and
its helpers behave correctly in isolation.
"""
import datetime as dt
import os
from collections.abc import MutableMapping
from dataclasses import dataclass
from pathlib import Path

import pytest

from tbot.money import (
    DEFAULT_LIVE_VENUE,
    LIVE_ACCOUNT_ID_ENV,
    LIVE_APP_KEY_ENV,
    LIVE_APP_SECRET_ENV,
    LIVE_CREDENTIALS_FILENAME,
    MONEY_KEY,
    PROD_FIRST_SESSIONS,
    FirstSessionsRefused,
    MoneyMode,
    first_sessions_clamp,
    load_live_credentials,
    money_mode,
    sessions_seen,
)


@dataclass(frozen=True, slots=True)
class _Fill:
    filled_at: dt.datetime
    venue: str = DEFAULT_LIVE_VENUE


def _write_credentials(path, *, mode=0o600, app_key="fake-key",
                        app_secret="fake-secret", account_id="fake-acct",
                        extra_lines=()):
    lines = [
        f"{LIVE_APP_KEY_ENV}={app_key}",
        f"{LIVE_APP_SECRET_ENV}={app_secret}",
        f"{LIVE_ACCOUNT_ID_ENV}={account_id}",
        *extra_lines,
    ]
    path.write_text("\n".join(lines) + "\n")
    os.chmod(path, mode)


# --------------------------------------------------------------- money_mode

def test_money_mode_defaults_to_paper_when_absent():
    assert money_mode({}) is MoneyMode.PAPER


def test_money_mode_defaults_to_paper_when_empty():
    assert money_mode({MONEY_KEY: ""}) is MoneyMode.PAPER


def test_money_mode_reads_real():
    assert money_mode({MONEY_KEY: "real"}) is MoneyMode.REAL


def test_money_mode_reads_paper_explicitly():
    assert money_mode({MONEY_KEY: "paper"}) is MoneyMode.PAPER


def test_money_mode_is_case_and_whitespace_insensitive():
    assert money_mode({MONEY_KEY: "  REAL  "}) is MoneyMode.REAL


def test_an_unrecognised_money_value_armed_no_venue(caplog):
    """Named after the mistake: a typo in TBOT_MONEY must never be read as
    paper (which would be a silent behaviour change on a garbled host) or as
    real (which would arm real money on a typo). It must resolve to no venue
    at all, and be visible in the log."""
    with caplog.at_level("ERROR"):
        result = money_mode({MONEY_KEY: "reel"})
    assert result is None
    assert any("reel" in rec.message for rec in caplog.records)


def test_money_mode_defaults_to_os_environ(monkeypatch):
    monkeypatch.setenv(MONEY_KEY, "real")
    assert money_mode() is MoneyMode.REAL
    monkeypatch.setenv(MONEY_KEY, "")
    assert money_mode() is MoneyMode.PAPER


# ------------------------------------------------------- load_live_credentials

def test_load_live_credentials_is_a_noop_on_paper(tmp_path):
    """Paper's environment is never touched, whatever sits at TBOT_DATA_DIR --
    B1's "the live names appear nowhere else" starts here."""
    _write_credentials(tmp_path / LIVE_CREDENTIALS_FILENAME)
    host_env = {"TBOT_DATA_DIR": str(tmp_path)}
    assert load_live_credentials(host_env, money=MoneyMode.PAPER) is False
    assert LIVE_APP_KEY_ENV not in host_env


def test_the_credentials_loader_read_the_switch_again(tmp_path):
    """Named after the mistake: load_live_credentials must take the mode the
    caller already decided once, at process start, rather than re-deriving it
    itself by calling money_mode(host_env) again -- design section 2.2's "one
    call to money_mode in the whole process". A host_env whose own TBOT_MONEY
    line disagrees with the mode decided at start (paper, here, as it would be
    after some later stage rewrote it, or simply never matched what app.py
    read before load_dotenv ran) proves which one the function actually
    obeyed: obeying the file would keep this a no-op; obeying the caller's
    `money=` loads the file."""
    _write_credentials(tmp_path / LIVE_CREDENTIALS_FILENAME,
                       app_key="k1", app_secret="s1", account_id="a1")
    host_env = {MONEY_KEY: "paper", "TBOT_DATA_DIR": str(tmp_path)}
    assert load_live_credentials(host_env, money=MoneyMode.REAL) is True
    assert host_env[LIVE_APP_KEY_ENV] == "k1"


def test_load_live_credentials_requires_tbot_data_dir(tmp_path, monkeypatch):
    """Named after the mistake: a missing TBOT_DATA_DIR must refuse to load
    even when a well-formed, correctly-permissioned credentials file happens
    to sit at a plausible fallback location -- there is no ~/.trading-bot
    fallback and no cwd fallback, only the path named by TBOT_DATA_DIR
    itself. Without a file at either fallback, removing the guard entirely
    would still fail closed by accident (no file to find), which is exactly
    how this test survived that mutant before: it never gave the guard
    anything to lose against."""
    monkeypatch.chdir(tmp_path)
    _write_credentials(tmp_path / LIVE_CREDENTIALS_FILENAME)  # a cwd fallback
    home = tmp_path / "home"
    (home / ".trading-bot").mkdir(parents=True)
    _write_credentials(home / ".trading-bot" / LIVE_CREDENTIALS_FILENAME)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: home))
    host_env = {}
    assert load_live_credentials(host_env, money=MoneyMode.REAL) is False
    assert LIVE_APP_KEY_ENV not in host_env


def test_load_live_credentials_requires_the_file_to_exist(tmp_path, caplog):
    """Named after the mistake: an absent file must be refused by its own
    existence check, not merely by whatever exception read_text() happens to
    raise afterwards -- the two guards return False for the same reason today,
    which is exactly what let a mutant that dropped the explicit stat() catch
    survive unnoticed (the outer catch-all still returned False, just with a
    different log line). Pinning the log line to "could not stat" is what
    tells the two apart."""
    host_env = {"TBOT_DATA_DIR": str(tmp_path)}
    with caplog.at_level("ERROR"):
        result = load_live_credentials(host_env, money=MoneyMode.REAL)
    assert result is False
    assert LIVE_APP_KEY_ENV not in host_env
    assert any("could not stat" in rec.message for rec in caplog.records)


def test_load_live_credentials_loads_a_well_formed_file(tmp_path):
    _write_credentials(tmp_path / LIVE_CREDENTIALS_FILENAME,
                       app_key="k1", app_secret="s1", account_id="a1")
    host_env = {"TBOT_DATA_DIR": str(tmp_path)}
    assert load_live_credentials(host_env, money=MoneyMode.REAL) is True
    assert host_env[LIVE_APP_KEY_ENV] == "k1"
    assert host_env[LIVE_APP_SECRET_ENV] == "s1"
    assert host_env[LIVE_ACCOUNT_ID_ENV] == "a1"


def test_load_live_credentials_requires_all_three_names(tmp_path):
    path = tmp_path / LIVE_CREDENTIALS_FILENAME
    path.write_text(f"{LIVE_APP_KEY_ENV}=only-one\n")
    os.chmod(path, 0o600)
    host_env = {"TBOT_DATA_DIR": str(tmp_path)}
    assert load_live_credentials(host_env, money=MoneyMode.REAL) is False
    assert LIVE_APP_KEY_ENV not in host_env


def test_the_live_credentials_file_was_world_readable(tmp_path, caplog):
    """Named after the mistake: a credentials file left group- or
    world-readable (mode 0644, the default a plain ``write_text`` leaves) must
    be refused outright, never loaded just because its content parses."""
    path = tmp_path / LIVE_CREDENTIALS_FILENAME
    _write_credentials(path, mode=0o644)
    host_env = {"TBOT_DATA_DIR": str(tmp_path)}
    with caplog.at_level("ERROR"):
        result = load_live_credentials(host_env, money=MoneyMode.REAL)
    assert result is False
    assert LIVE_APP_KEY_ENV not in host_env
    assert LIVE_APP_SECRET_ENV not in host_env
    assert LIVE_ACCOUNT_ID_ENV not in host_env
    assert any("world-readable" in rec.message or "readable" in rec.message
               for rec in caplog.records)


def test_the_live_credentials_file_was_group_readable(tmp_path, caplog):
    """Named after the mistake: the permission check must fail a file that is
    readable by the owning group alone (0640) and not just one that is also
    world-readable (0644). A mode-check mutant that tests only the world bits
    (``mode & 0o007``) sees 0640 as clean -- 0644 alone can never catch that,
    because 0644 sets the world bit too and a world-only check would refuse it
    for the wrong reason."""
    path = tmp_path / LIVE_CREDENTIALS_FILENAME
    _write_credentials(path, mode=0o640)
    host_env = {"TBOT_DATA_DIR": str(tmp_path)}
    with caplog.at_level("ERROR"):
        result = load_live_credentials(host_env, money=MoneyMode.REAL)
    assert result is False
    assert LIVE_APP_KEY_ENV not in host_env
    assert any("readable" in rec.message for rec in caplog.records)


def test_load_live_credentials_refuses_a_file_it_does_not_own(tmp_path, monkeypatch):
    _write_credentials(tmp_path / LIVE_CREDENTIALS_FILENAME)
    host_env = {"TBOT_DATA_DIR": str(tmp_path)}
    # Simulate a file this process does not own without needing a second
    # real user on the machine: the file's own uid is this process's uid, so
    # asserting the check fires means faking `os.getuid` to disagree with it.
    real_getuid = os.getuid
    monkeypatch.setattr(os, "getuid", lambda: real_getuid() + 1)
    assert load_live_credentials(host_env, money=MoneyMode.REAL) is False
    assert LIVE_APP_KEY_ENV not in host_env


def test_the_money_switch_was_read_from_a_file(tmp_path):
    """Named after the mistake: TBOT_MONEY must be read only from the host's
    own process environment, never from a file. A ``venue-live.env`` that
    (wrongly, or by an operator's copy-paste) contains a TBOT_MONEY line must
    not let that line reach anything -- only the three named credential keys
    are ever copied out of the file."""
    _write_credentials(tmp_path / LIVE_CREDENTIALS_FILENAME,
                       extra_lines=[f"{MONEY_KEY}=paper"])
    host_env = {MONEY_KEY: "real", "TBOT_DATA_DIR": str(tmp_path)}
    assert load_live_credentials(host_env, money=MoneyMode.REAL) is True
    # The file's TBOT_MONEY line never overwrote the host's own real value.
    assert host_env[MONEY_KEY] == "real"


def test_load_live_credentials_overwrites_a_stale_ambient_value(tmp_path, caplog):
    _write_credentials(tmp_path / LIVE_CREDENTIALS_FILENAME, app_key="fresh")
    host_env = {
        "TBOT_DATA_DIR": str(tmp_path),
        LIVE_APP_KEY_ENV: "stale",
    }
    with caplog.at_level("WARNING"):
        assert load_live_credentials(host_env, money=MoneyMode.REAL) is True
    assert host_env[LIVE_APP_KEY_ENV] == "fresh"


def test_load_live_credentials_never_raises_on_a_directory_in_place_of_the_file(tmp_path, caplog):
    """Named after the mistake: removing the explicit S_ISREG check must be
    caught on its own, not saved by the fact that a directory's own mode also
    happens to fail the permission check, or by read_text() raising
    IsADirectoryError and being swallowed by a downstream catch either way.
    Chmod-ing the directory to 0700 (owned by this process) lets it pass both
    the permission and the ownership checks, so S_ISREG is the only thing
    standing between it and read_text() -- and the log line it produces is
    pinned, so a mutant that instead falls through to a later catch (with a
    different message) still fails this test even though the boolean result
    is the same False either way."""
    path = tmp_path / LIVE_CREDENTIALS_FILENAME
    path.mkdir(mode=0o700)
    os.chmod(path, 0o700)  # mkdir's mode is filtered by umask; force it.
    host_env = {"TBOT_DATA_DIR": str(tmp_path)}
    with caplog.at_level("ERROR"):
        result = load_live_credentials(host_env, money=MoneyMode.REAL)
    assert result is False
    assert any("not a regular file" in rec.message for rec in caplog.records)


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads a 0o000 file")
def test_an_unreadable_credentials_file_fell_through_to_the_catch_all(tmp_path, caplog):
    """Named after the mistake: a 0o000 file owned by this user passes the
    permission check (no group or world bits) and the ownership check, so it
    is the one case that reaches ``read_text`` and fails there. Its refusal
    must name the file it could not read -- the inner guard's own line --
    rather than fall through to the anonymous outer catch-all."""
    path = tmp_path / LIVE_CREDENTIALS_FILENAME
    _write_credentials(path, mode=0o000)
    host_env = {"TBOT_DATA_DIR": str(tmp_path)}
    try:
        with caplog.at_level("ERROR"):
            result = load_live_credentials(host_env, money=MoneyMode.REAL)
    finally:
        os.chmod(path, 0o600)
    assert result is False
    assert LIVE_APP_KEY_ENV not in host_env
    assert any("could not read" in rec.message and str(path) in rec.message
               for rec in caplog.records)


def test_the_credentials_loader_raised_on_a_hostile_environment():
    """Named after the mistake: the loader raising into boot. A host mapping
    whose own ``get`` raises reaches nothing but the loader's outer guard,
    which must read it as "load nothing" rather than raise."""
    class _Hostile(dict):
        def get(self, key, default=None):
            raise RuntimeError("boom")

    host_env = _Hostile()
    assert load_live_credentials(host_env, money=MoneyMode.REAL) is False
    assert LIVE_APP_KEY_ENV not in dict.keys(host_env)


# ------------------------------------------------------------- sessions_seen

def test_sessions_seen_counts_distinct_market_dates_once():
    fills = [
        _Fill(dt.datetime(2026, 9, 21, 14, 0, tzinfo=dt.UTC)),
        _Fill(dt.datetime(2026, 9, 21, 19, 30, tzinfo=dt.UTC)),
        _Fill(dt.datetime(2026, 9, 22, 14, 0, tzinfo=dt.UTC)),
    ]
    assert sessions_seen(fills) == 2


def test_sessions_seen_ignores_other_venues():
    fills = [
        _Fill(dt.datetime(2026, 9, 21, 14, 0, tzinfo=dt.UTC), venue="webull"),
        _Fill(dt.datetime(2026, 9, 22, 14, 0, tzinfo=dt.UTC), venue="simulator"),
    ]
    assert sessions_seen(fills) == 0


def test_sessions_seen_respects_the_venue_keyword():
    fills = [_Fill(dt.datetime(2026, 9, 21, 14, 0, tzinfo=dt.UTC), venue="webull")]
    assert sessions_seen(fills, venue="webull") == 1
    assert sessions_seen(fills, venue=DEFAULT_LIVE_VENUE) == 0


def test_sessions_seen_empty_is_zero():
    assert sessions_seen([]) == 0


def test_a_naive_fill_timestamp_was_not_read_as_zero_sessions():
    """Named after the mistake: a naive ``filled_at`` must fail loudly, never
    be silently swallowed into an undercount. CLAUDE.md section 1."""
    fills = [_Fill(dt.datetime(2026, 9, 21, 14, 0))]
    with pytest.raises(ValueError):
        sessions_seen(fills)


# --------------------------------------------------------- first_sessions_clamp

def _cfg(**overrides):
    base = {
        "capital": 1000.0,
        "max_position_fraction": 0.25,
        "max_concurrent_positions": 5,
        "max_trades_per_day": 20,
        "daily_trading_budget": 900.0,
        "opening_drive_max_fires_per_day": 8,
    }
    base.update(overrides)
    return base


def test_first_sessions_clamp_is_a_noop_on_paper():
    cfg = _cfg()
    before = dict(cfg)
    result = first_sessions_clamp(cfg, money=MoneyMode.PAPER, sessions_seen=0)
    assert result == before


def test_first_sessions_clamp_applies_ceilings_when_unseasoned():
    cfg = _cfg()
    first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert cfg["max_concurrent_positions"] == 1
    assert cfg["max_trades_per_day"] == 2
    assert cfg["daily_trading_budget"] == pytest.approx(250.0)
    assert cfg["opening_drive_max_fires_per_day"] == 1


def test_first_sessions_clamp_relaxes_once_seasoned():
    cfg = _cfg()
    before = dict(cfg)
    first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=PROD_FIRST_SESSIONS)
    assert cfg == before


def test_the_first_sessions_clamp_loosened_a_value():
    """Named after the mistake: a clamp that applies the ceiling unconditionally,
    instead of only when the asked value is looser, would *raise* an
    already-tighter setting up to the ceiling. A real desk already configured
    for one trade a day must not be widened to two just because the
    first-sessions clamp ran."""
    cfg = _cfg(max_trades_per_day=1, max_concurrent_positions=1,
               opening_drive_max_fires_per_day=1)
    first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert cfg["max_trades_per_day"] == 1
    assert cfg["max_concurrent_positions"] == 1
    assert cfg["opening_drive_max_fires_per_day"] == 1


def test_an_unknown_session_count_relaxed_the_clamp():
    """Named after the mistake: sessions_seen=None (an unreadable ledger) must
    be read as unseasoned and the ceilings applied -- not skipped as though
    the desk were already past its first five sessions. Unknown is not
    room."""
    cfg = _cfg()
    first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=None)
    assert cfg["max_concurrent_positions"] == 1
    assert cfg["max_trades_per_day"] == 2
    assert cfg["daily_trading_budget"] == pytest.approx(250.0)
    assert cfg["opening_drive_max_fires_per_day"] == 1


def test_first_sessions_clamp_daily_budget_uses_capital_and_fraction():
    cfg = _cfg(capital=2000.0, max_position_fraction=0.1)
    first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert cfg["daily_trading_budget"] == pytest.approx(200.0)


def test_first_sessions_clamp_treats_a_missing_key_as_looser_than_any_ceiling():
    cfg = _cfg()
    del cfg["max_concurrent_positions"]
    first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert cfg["max_concurrent_positions"] == 1


def test_first_sessions_clamp_treats_a_non_numeric_value_as_looser():
    cfg = _cfg(max_trades_per_day="a lot")
    first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert cfg["max_trades_per_day"] == 2


def test_first_sessions_clamp_treats_nan_as_looser():
    cfg = _cfg(max_trades_per_day=float("nan"))
    first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert cfg["max_trades_per_day"] == 2


# What "tight" means is taken from each key's own consumer, never from the
# arithmetic alone: R15 (risk/rules.py, `open >= max_open`) and R16
# (`if budget:` / `if max_trades and ...`). These helpers run the real rules,
# so a test here is a statement about what the desk would actually admit.

_D5_CEILINGS = {
    "max_concurrent_positions": 1,
    "max_trades_per_day": 2,
    "daily_trading_budget": 250.0,     # capital 1000 x fraction 0.25, in _cfg()
    "opening_drive_max_fires_per_day": 1,
}
_NO_LIMIT_AT_ZERO = ("max_trades_per_day", "daily_trading_budget")


def _raw(cfg, key):
    """Read past any override a hostile test mapping installs."""
    if isinstance(cfg, dict):
        return dict.get(cfg, key)
    return cfg.data.get(key)


def _assert_tight_or_refused(cfg, result):
    """Every clamped key at or below its D5 ceiling and read by its consumer
    as a limit -- or an explicit refusal, never a success-shaped return."""
    if isinstance(result, FirstSessionsRefused):
        assert result.reason
        if not isinstance(cfg, dict):
            return  # nothing could be written; the refusal is the whole answer
    else:
        assert result is cfg
    for key, ceiling in _D5_CEILINGS.items():
        value = _raw(cfg, key)
        assert isinstance(value, (int, float)) and not isinstance(value, bool), (key, value)
        assert value <= ceiling, (key, value)
        if key in _NO_LIMIT_AT_ZERO:
            assert value != 0, (key, value)
    if isinstance(result, FirstSessionsRefused):
        # A refusal halts entries through R15's own reading.
        assert _raw(cfg, "max_concurrent_positions") <= 0


def _intent(limit_price=1.42):
    from tbot.data.chain import OptionQuote
    from tbot.risk.order import Leg, OrderIntent, Side

    ts = dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC)
    q = OptionQuote(
        occ_symbol="TSLA260918C00405000", root="TSLA", expiry=dt.date(2026, 9, 18),
        right="C", strike=405.0, bid=1.38, ask=1.42, bid_size=50, ask_size=50,
        last=1.40, volume=1000, open_interest=3000, iv=0.45, delta=0.12,
        gamma=0.01, theta=-0.6, vega=0.3)
    return OrderIntent(legs=[Leg(quote=q, side=Side.BUY)], quantity=1,
                       limit_price=limit_price, submitted_at=ts,
                       profit_target=1000.0, quote_age_s=60.0,
                       underlying_age_s=5.0)


def _r16_admits(cfg, *, trades_today=0, spent_today=0.0):
    from tbot.risk.order import AccountState
    from tbot.risk.rules import RuleContext, r16_operator_limits

    account = AccountState(equity=1000.0, cash=1000.0, buying_power=1000.0,
                           trades_today=trades_today, spent_today=spent_today)
    ctx = RuleContext(account=account, config=dict(cfg),
                      now=dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC),
                      asof=dt.date(2026, 9, 3))
    return r16_operator_limits(_intent(), ctx).passed


def _r15_admits(cfg):
    from tbot.risk.order import AccountState
    from tbot.risk.rules import RuleContext, r15_concurrent_exposure

    account = AccountState(equity=1000.0, cash=1000.0, buying_power=1000.0,
                           open_positions=0)
    ctx = RuleContext(account=account, config=dict(cfg),
                      now=dt.datetime(2026, 9, 3, 15, 0, tzinfo=dt.UTC),
                      asof=dt.date(2026, 9, 3))
    return r15_concurrent_exposure(_intent(), ctx).passed


class _RaisingGet(dict):
    """A dict whose `get` raises on one key -- a failure while COMPUTING the
    ceilings, before anything is written."""

    def __init__(self, data, *, on, exc):
        super().__init__(data)
        self._on = on
        self._exc = exc

    def get(self, key, default=None):
        if key == self._on:
            raise self._exc
        return super().get(key, default)


@pytest.mark.parametrize(
    ("make_cfg", "expect_refused", "reason_has"),
    [
        pytest.param(lambda: _RaisingGet(_cfg(), on="max_trades_per_day",
                                         exc=RuntimeError("boom")),
                     True, "RuntimeError", id="get-raises-on-max_trades_per_day"),
        pytest.param(lambda: _RaisingGet(_cfg(), on="capital",
                                         exc=RuntimeError("boom")),
                     True, "RuntimeError", id="get-raises-on-capital"),
        pytest.param(lambda: _RaisingGet(_cfg(), on="max_concurrent_positions",
                                         exc=OverflowError("boom")),
                     True, "OverflowError", id="get-raises-OverflowError-on-the-first-key"),
        # A 401-digit count is a number, just a loose one: the ceiling applies
        # and nothing is refused. math.isfinite() raised OverflowError on it.
        pytest.param(lambda: _cfg(max_concurrent_positions=10**400),
                     False, None, id="401-digit-max_concurrent_positions"),
        # The budget helper caught only TypeError/ValueError, so float(10**400)
        # escaped it. The budget ceiling is then unknown: a refusal that says
        # so, not the catch-all's anonymous one.
        pytest.param(lambda: _cfg(capital=10**400),
                     True, "cannot be known", id="401-digit-capital"),
        pytest.param(lambda: _cfg(max_position_fraction=10**400),
                     True, "cannot be known", id="401-digit-max_position_fraction"),
    ],
)
def test_a_failing_ceiling_computation_left_the_first_sessions_loose(
        make_cfg, expect_refused, reason_has, caplog):
    """Named after the mistake: an exception raised while COMPUTING the
    ceilings -- a `get` that raises, `math.isfinite` on a huge int, the budget
    helper's uncaught OverflowError -- reached the clamp's catch-all, which
    logged "leaving the configuration in hand stands" and returned `cfg` with
    every key loose: 20 trades and a $900 budget in a real desk's first
    sessions, after an ERROR line. Round 2 closed one trigger (a raising
    `__setitem__`); this pins the property for every trigger: afterwards the
    keys are tight, or the function has refused in a way the caller cannot
    mistake for success."""
    cfg = make_cfg()
    with caplog.at_level("ERROR"):
        result = first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    _assert_tight_or_refused(cfg, result)
    assert isinstance(result, FirstSessionsRefused) is expect_refused
    if expect_refused:
        assert reason_has in result.reason
    assert not any("in hand" in rec.message for rec in caplog.records)


class _RaisesOnFirstKeyOnly(dict):
    def __setitem__(self, key, value):
        if key == "max_concurrent_positions":
            raise RuntimeError("boom")
        super().__setitem__(key, value)


class _UnwritableMapping(MutableMapping):
    """Not a dict: its own `__setitem__` is the only way in, and it refuses
    the first key. Nothing the clamp does can land a ceiling atomically."""

    def __init__(self, data):
        self.data = dict(data)

    def __getitem__(self, key):
        return self.data[key]

    def __setitem__(self, key, value):
        if key == "max_concurrent_positions":
            raise RuntimeError("boom")
        self.data[key] = value

    def __delitem__(self, key):
        del self.data[key]

    def __iter__(self):
        return iter(self.data)

    def __len__(self):
        return len(self.data)


@pytest.mark.parametrize(
    ("make_cfg", "expect_refused"),
    [
        pytest.param(lambda: _RaisesOnFirstKeyOnly(_cfg()), False,
                     id="dict-whose-setitem-raises-on-the-first-key"),
        pytest.param(lambda: _UnwritableMapping(_cfg()), True,
                     id="mapping-whose-setitem-raises-on-the-first-key"),
    ],
)
def test_a_failing_clamp_left_the_first_sessions_loose(make_cfg, expect_refused):
    """Named after the mistake: the clamp applied its four ceilings one key at
    a time, each write a plain `cfg[key] = ceiling` inside a loop wrapped by a
    single try/except around the whole function. A `cfg` whose own
    __setitem__ raised on the very first key -- max_concurrent_positions --
    therefore aborted the loop before max_trades_per_day or
    daily_trading_budget were ever touched, leaving them exactly as loose as
    they started (20 and 900) with nothing to show for it but one ERROR line.

    Two shapes. A dict subclass is written in one `dict.update`, which its own
    `__setitem__` cannot interrupt, so every ceiling lands (a per-key write
    loop fails this case, including one that carries on past the failing key).
    A mapping that is not a dict can only be written through its own
    `__setitem__`; when that fails the clamp must REFUSE -- returning `cfg` as
    though it had been clamped is the fail-open catch-all this test exists
    for."""
    cfg = make_cfg()
    result = first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    _assert_tight_or_refused(cfg, result)
    assert isinstance(result, FirstSessionsRefused) is expect_refused
    if not expect_refused:
        assert cfg["max_concurrent_positions"] == 1
        assert cfg["max_trades_per_day"] == 2
        assert cfg["daily_trading_budget"] == pytest.approx(250.0)
        assert cfg["opening_drive_max_fires_per_day"] == 1


def test_first_sessions_clamp_never_raises_when_cfg_is_hostile():
    """Named after the mistake it guards: the clamp raising into `build` at
    boot. Every read on this mapping raises -- `get`, `[]`, `in`, iteration --
    so no ceiling can even be computed, and the only thing between it and the
    caller is the clamp's outer guard. That guard must refuse, and must still
    leave the keys halted (written past the hostile overrides), never raise and
    never return the configuration as it came in."""
    class _Hostile(dict):
        def get(self, key, default=None):
            raise RuntimeError("boom")

        def __getitem__(self, key):
            raise RuntimeError("boom")

        def __contains__(self, key):
            raise RuntimeError("boom")

        def __iter__(self):
            raise RuntimeError("boom")

        def __setitem__(self, key, value):
            raise RuntimeError("boom")

        def update(self, *args, **kwargs):
            raise RuntimeError("boom")

    cfg = _Hostile(_cfg())
    result = first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert isinstance(result, FirstSessionsRefused)
    _assert_tight_or_refused(cfg, result)


@pytest.mark.parametrize("zero", [0, 0.0])
def test_a_zero_trade_cap_meant_no_limit_in_the_first_sessions(zero):
    """Named after the mistake: `asked > ceiling` read 0 as tighter than 2 and
    kept it. R16 asks `if max_trades and ...` (risk/rules.py), so 0 is NO trade
    cap at all -- a real desk in its first sessions with unlimited round trips.
    The consumer is run here, before and after, so the test states what the
    desk would admit, not what the arithmetic says."""
    cfg = _cfg(max_trades_per_day=zero)
    assert _r16_admits(cfg, trades_today=50)       # 0 is no limit to R16
    result = first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert result is cfg
    assert cfg["max_trades_per_day"] == 2
    assert not _r16_admits(cfg, trades_today=2)


@pytest.mark.parametrize("zero", [0, 0.0, -0.0])
def test_a_zero_daily_budget_meant_no_limit_in_the_first_sessions(zero):
    """Named after the mistake: R16 asks `if budget:`, so a 0 budget is no
    budget -- unlimited daily premium in the first sessions, where D5 says
    $250. The clamp kept it as "already tighter"."""
    cfg = _cfg(daily_trading_budget=zero)
    assert _r16_admits(cfg, spent_today=5000.0)     # 0 is no limit to R16
    result = first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert result is cfg
    assert cfg["daily_trading_budget"] == pytest.approx(250.0)
    assert not _r16_admits(cfg, spent_today=200.0)  # 200 + 142 > 250


@pytest.mark.parametrize(
    "overrides",
    [
        pytest.param({"capital": None}, id="capital-None"),
        pytest.param({"capital": "1000"}, id="capital-a-string"),
        pytest.param({"capital": -1000.0}, id="capital-negative"),
        pytest.param({"capital": float("nan")}, id="capital-nan"),
        pytest.param({"capital": 0.0}, id="capital-zero"),
        pytest.param({"max_position_fraction": 0.0}, id="fraction-zero"),
        pytest.param({"capital": -1000.0, "max_position_fraction": -0.25},
                     id="both-negative-multiply-positive"),
    ],
)
def test_an_unknown_capital_set_a_no_limit_first_sessions_budget(overrides):
    """Named after the mistake: the budget helper returned 0.0 for a missing,
    malformed or negative capital and called it "the tightest budget there
    is". R16 reads 0.0 as no budget at all. An unknown ceiling is a refusal,
    never a zero -- and the refusal halts entries through the consumers'
    own readings (R15 at 0 open, R16 against a negative budget)."""
    cfg = _cfg(**overrides)
    if "capital" in overrides and overrides["capital"] is None:
        del cfg["capital"]
    result = first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert isinstance(result, FirstSessionsRefused)
    assert cfg["daily_trading_budget"] != 0
    assert not _r16_admits(cfg)
    assert not _r15_admits(cfg)
    _assert_tight_or_refused(cfg, result)


def test_a_zero_concurrent_cap_was_loosened():
    """Named after the mistake, and the counter-case to the two zero tests
    above: "every zero is loose" is wrong. R15 asks `open >= max_open`, so
    `max_concurrent_positions = 0` refuses every entry -- it is the tightest
    value there is and must stay 0, never be raised to the ceiling of 1. The
    opening drive reads its fire count as `max(1, limit)`, so 0 there is
    already at the ceiling and stays as written."""
    cfg = _cfg(max_concurrent_positions=0, opening_drive_max_fires_per_day=0)
    assert not _r15_admits(cfg)
    result = first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert result is cfg
    assert cfg["max_concurrent_positions"] == 0
    assert cfg["opening_drive_max_fires_per_day"] == 0
    assert not _r15_admits(cfg)


def test_a_negative_first_sessions_limit_was_loosened_to_the_ceiling():
    """Named after the mistake a "<= 0 means no limit" rule would make: R16's
    `if budget:` and `if max_trades` are truthiness tests, and a negative is
    truthy, so a negative budget or trade cap REFUSES every debit and every
    trade (config.py's `_CEILINGS` keeps a negative as written for exactly
    this reason). Only 0 is no limit. Raising -1 to the ceiling of 2 would
    loosen a desk that had refused everything."""
    cfg = _cfg(max_trades_per_day=-1, daily_trading_budget=-5.0)
    assert not _r16_admits(cfg)
    result = first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert result is cfg
    assert cfg["max_trades_per_day"] == -1
    assert cfg["daily_trading_budget"] == -5.0
    assert not _r16_admits(cfg)


def test_first_sessions_clamp_returns_the_same_object_it_mutates():
    cfg = _cfg()
    result = first_sessions_clamp(cfg, money=MoneyMode.REAL, sessions_seen=0)
    assert result is cfg
