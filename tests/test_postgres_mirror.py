"""The Postgres mirror, and the promise that it can never stop the bot trading."""
import datetime as dt

from tbot.storage.postgres import (
    PostgresMirror,
    load_dotenv,
    to_postgres_schema,
)

UNREACHABLE = "postgresql://u:p@127.0.0.1:1/none?sslmode=disable"
NOW = dt.datetime(2026, 9, 8, 13, 0, tzinfo=dt.UTC).isoformat()


def _row(i=0):
    return {"as_of": NOW, "rule_code": f"R{i}", "detail": "t", "recorded_at": NOW}


# ------------------------------------------------------- schema translation
def test_pragmas_do_not_reach_postgres():
    """`PRAGMA` is not SQL to Postgres and stops the entire script at line 10."""
    out = to_postgres_schema("PRAGMA journal_mode = WAL;\nCREATE TABLE a (b TEXT);")
    assert "PRAGMA" not in out
    assert "CREATE TABLE" in out


def test_the_sqlite_rowid_alias_becomes_a_real_sequence():
    out = to_postgres_schema("id INTEGER PRIMARY KEY AUTOINCREMENT,")
    assert "BIGSERIAL PRIMARY KEY" in out
    assert "AUTOINCREMENT" not in out


def test_real_is_widened_because_the_two_dialects_disagree_about_it():
    """REAL exists in both and means different things -- 4 bytes in Postgres
    against 8 in SQLite. Left alone it silently halves the precision of every
    price, greek and gamma level in the mirror, and shows up months later as a
    reconciliation that nearly matches."""
    out = to_postgres_schema("strike REAL NOT NULL,")
    assert "DOUBLE PRECISION" in out
    assert " REAL" not in out


def test_a_column_whose_name_merely_contains_real_is_left_alone():
    out = to_postgres_schema("realised_pnl DOUBLE PRECISION,")
    assert "realised_pnl" in out


def test_the_option_right_is_quoted_because_postgres_reserves_it():
    """`right` is an ordinary identifier in SQLite and the RIGHT join keyword in
    Postgres."""
    out = to_postgres_schema("right TEXT NOT NULL CHECK (right IN ('C','P')),")
    assert '"right" TEXT' in out
    assert '"right" IN' in out


def test_iso_timestamps_stay_text():
    """They hold strings written by the local store. Converting them here would
    make the mirror disagree with its source about what was recorded."""
    out = to_postgres_schema("recorded_at TEXT NOT NULL")
    assert "TEXT" in out and "TIMESTAMPTZ" not in out


def test_the_real_schema_translates_without_leftovers():
    import pathlib
    src = pathlib.Path("src/tbot/storage/schema.sql")
    out = to_postgres_schema(src.read_text())
    # Eighteen tables with an `INTEGER PRIMARY KEY AUTOINCREMENT` id: eleven,
    # plus `signal_reading` (tbot.storage.signal_reading), which holds the
    # graded directional claims that let a bot making three round trips a day
    # still gather hundreds of independent observations from one session,
    # `exit_shadow` (DESIGN-exits-v2.md §3.5), which holds what the trend exit
    # would have sold before it is ever allowed to act on it, and
    # `signal_reading_hold`/`reading_prior_verdict`
    # (DESIGN-learning-speedup-2026-09-27.md §4.1), the hold-horizon grade of a
    # signal reading and its refute-only prior, and `premarket_call`
    # (DESIGN-premarket-predictor-2026-09-28.md §6), the watch-only pre-market
    # call: one row per market date, graded in place, mirrored like `exit_shadow`,
    # and `trade_postmortem` (PM-1), why each closed Webull trade made or lost
    # money: written once, final, append-only on the mirror, and `capital_event`
    # (CAPITAL-CORE), the operator's deposits, withdrawals and reserve releases:
    # append-only, keyed on the mirror by `event_key`, and `position_price_snapshot`,
    # the record-only per-cycle bid/ask/mark of every held position -- never mirrored
    # (not in LEDGER_TABLES), but its own CREATE TABLE still translates like every
    # other table's, and `strategy_parameter_candidate` (TRADE-LEARNING-LOOP candidate
    # framework, 8 Nov 2026), a parallel, zero-risk test of a parameter-tuner proposal --
    # local disk only, never mirrored, but its own CREATE TABLE still translates too, and
    # `strategy_parameter_auto_promotion` (SHADOW-AUTO-PROMOTE, 9 Nov 2026), the audit trail
    # of the one mechanism that may write a live settings row with no human approval step --
    # local disk only, never mirrored, but its own CREATE TABLE still translates too, and
    # `manual_close_request` (OPERATOR-MANUAL-CLOSE, 9 Nov 2026) -- local disk only, never
    # mirrored, its own CREATE TABLE still translates too. `post_exit_price_trace`, its sibling
    # from the same change, has a composite primary key and adds no BIGSERIAL. And
    # `long_term_prediction` (SEGREGATION Group E, 11 Nov 2026), long_term's own copy of
    # shadow_prediction -- local disk only, never mirrored; its two siblings from the same
    # change have composite primary keys and add no BIGSERIAL. And `long_term_proposal_resolution`
    # (LLM-CONSOLE, 13 Nov 2026), the record of every Apply/Reject click on a long_term council
    # proposal -- local disk only, never mirrored, but its own CREATE TABLE still translates too.
    # And `strategy_parameter_proposal_history` and `run_now_request` (RUN-COUNCIL-NOW,
    # 15 Nov 2026) -- both local disk only, never mirrored, both their own CREATE TABLE still
    # translates too. Twenty-six in all.
    assert out.count("BIGSERIAL") == 26
    assert "PRAGMA" not in out and "AUTOINCREMENT" not in out
    assert not [ln for ln in out.splitlines()
                if " REAL " in ln or ln.rstrip().endswith(" REAL")]


# ------------------------------------------------------------ never blocking
def test_an_outage_queues_locally_and_raises_nothing(tmp_path):
    """The whole promise. A mirror that can take down the loop it mirrors is
    worse than no mirror."""
    m = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db")
    for i in range(5):
        assert m.write("rejection", _row(i)) is True, (
            "a queued row is safe, and the caller should not be told otherwise"
        )
    assert m.pending() == 5


def test_a_missing_connection_string_disables_the_mirror_quietly(monkeypatch):
    """Running with no Supabase at all is a supported configuration, not an
    error: the bot runs indefinitely on local disk."""
    monkeypatch.delenv("SUPABASE_DB_URL", raising=False)
    m = PostgresMirror()
    assert m.enabled is False
    assert m.write("rejection", _row()) is False


def test_the_queue_is_bounded_and_says_what_it_dropped(tmp_path, monkeypatch):
    """An unbounded queue turns a Supabase outage into a disk-space failure on
    this machine -- a second outage caused by handling the first."""
    monkeypatch.setattr("tbot.storage.postgres.MAX_QUEUE_ROWS", 10)
    m = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db")
    for i in range(25):
        m.write("rejection", _row(i))
    assert m.pending() <= 10
    assert m.dropped > 0, "a silent drop is the failure this counter exists for"
    assert m.status()["dropped"] == m.dropped


def test_the_queue_survives_a_restart(tmp_path):
    """Queued rows that die with the process are rows lost to a restart, which
    is the event most likely to coincide with an outage."""
    q = tmp_path / "q.db"
    first = PostgresMirror(dsn=UNREACHABLE, queue_path=q)
    for i in range(4):
        first.write("rejection", _row(i))
    assert PostgresMirror(dsn=UNREACHABLE, queue_path=q).pending() == 4


def test_draining_while_still_down_loses_nothing(tmp_path):
    """A row leaves the queue only once Postgres has accepted it."""
    m = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db")
    for i in range(3):
        m.write("rejection", _row(i))
    assert m.drain() == 0
    assert m.pending() == 3


def test_status_reports_the_mirror_honestly(tmp_path):
    m = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db")
    m.write("rejection", _row())
    s = m.status()
    assert s["enabled"] is True
    assert s["connected"] is False
    assert s["pending"] == 1


# ------------------------------------------------------------------ dotenv
def test_the_environment_wins_over_the_file(tmp_path, monkeypatch):
    """A value exported for one run must not be replaced by a stale file."""
    f = tmp_path / ".env"
    f.write_text("SUPABASE_DB_URL=from-file\nOTHER_KEY=from-file\n")
    monkeypatch.setenv("SUPABASE_DB_URL", "from-environment")
    load_dotenv(f)
    import os
    assert os.environ["SUPABASE_DB_URL"] == "from-environment"
    assert os.environ["OTHER_KEY"] == "from-file"


def test_comments_and_blank_lines_are_ignored(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text("# a comment\n\nTBOT_TEST_KEY=value\n")
    monkeypatch.delenv("TBOT_TEST_KEY", raising=False)
    assert load_dotenv(f) == 1


def test_the_percent_encoded_password_round_trips_to_the_right_value():
    """Supabase's own note warns about an unencoded '@' in a connection URI.

    Python's `urlsplit` happens to be forgiving -- it splits userinfo at the
    *last* '@', so the naive form parses correctly here. Other URI parsers split
    at the first, and then the driver reads part of the password as the host and
    reports what looks like a wrong password. Encoding removes the ambiguity
    rather than relying on which parser is in the path, so what this pins is
    that the encoded form decodes back to the intended secret.
    """
    from urllib.parse import unquote, urlsplit

    encoded = "postgresql://user:Pass%40123@host.example:6543/postgres"
    parts = urlsplit(encoded)
    assert parts.hostname == "host.example"
    assert parts.port == 6543
    assert unquote(parts.password) == "Pass@123"
    assert "%40" in encoded, "the '@' must not be sent raw"


# ------------------------------------------- an outage inside a 60s cycle
def _dead_connect(monkeypatch, attempts, *, delay=0.0, clock=None):
    """psycopg.connect against a host that does not answer until it times out."""
    import psycopg

    def refuse(*_a, **kw):
        attempts.append(kw)
        if clock is not None:
            clock["t"] += min(delay, kw.get("connect_timeout", delay))
        raise psycopg.OperationalError("connection timeout expired")

    monkeypatch.setattr(psycopg, "connect", refuse)


def test_an_outage_is_not_dialled_again_on_every_write(tmp_path, monkeypatch):
    """A dead Supabase was redialled from scratch by every call that touched it.

    `connect()` returns False without remembering, so `write` dialled, failed,
    queued -- and `_mirror_snapshot` then called `drain`, which dialled again.
    Two connects per cycle, each bounded only by `connect_timeout=10`, is 10-20
    seconds of a 60-second budget spent on a database the loop is explicitly
    allowed to run without. The standing rule is that every network call has a
    timeout *and* a breaker, and this one had only the timeout.
    """
    attempts: list[dict] = []
    clock = {"t": 0.0}
    _dead_connect(monkeypatch, attempts)
    m = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db",
                       clock=lambda: clock["t"])
    for i in range(10):                      # ten cycles of a dead endpoint
        m.write("rejection", _row(i))
        m.drain()
        clock["t"] += 60.0
    assert m.pending() == 10, "every row is still safe on local disk"
    assert len(attempts) <= 10, (
        f"{len(attempts)} dials for 10 cycles: an outage must be dialled at "
        f"most once a cycle, not twice")


def test_a_dead_endpoint_costs_a_bounded_slice_of_the_cycle(tmp_path, monkeypatch):
    """What the breaker is worth, in seconds of a 60-second cycle."""
    attempts: list[dict] = []
    clock = {"t": 0.0}
    _dead_connect(monkeypatch, attempts, delay=30.0, clock=clock)
    m = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db",
                       clock=lambda: clock["t"])
    spent_start = clock["t"]
    for i in range(10):
        m.write("rejection", _row(i))
        m.drain()
        clock["t"] += 60.0
    hung_s = clock["t"] - spent_start - 600.0
    assert hung_s <= 60.0, (
        f"{hung_s:.0f}s waiting on a dead mirror across ten cycles")


def test_the_connect_timeout_is_a_small_fraction_of_the_cycle(tmp_path,
                                                              monkeypatch):
    """Measured from this machine, a live Supabase session opens in 0.59s.

    Ten seconds is sixteen times that and a sixth of the whole cycle budget,
    spent on the store the design says the bot runs indefinitely without.
    """
    attempts: list[dict] = []
    _dead_connect(monkeypatch, attempts)
    PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db").write(
        "rejection", _row())
    assert attempts[0]["connect_timeout"] <= 5


def test_the_breaker_reopens_so_a_recovery_is_noticed(tmp_path, monkeypatch):
    """A mirror that stops dialling for ever is a mirror that never comes back."""
    attempts: list[dict] = []
    clock = {"t": 0.0}
    _dead_connect(monkeypatch, attempts)
    m = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db",
                       clock=lambda: clock["t"])
    m.write("rejection", _row())
    assert len(attempts) == 1
    clock["t"] += 24 * 3600.0
    m.write("rejection", _row(1))
    assert len(attempts) == 2


def test_the_status_says_it_is_holding_off_rather_than_looking_healthy(
        tmp_path, monkeypatch):
    """Stale is always visibly stale, including the mirror's own connection."""
    attempts: list[dict] = []
    clock = {"t": 0.0}
    _dead_connect(monkeypatch, attempts)
    m = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db",
                       clock=lambda: clock["t"])
    m.write("rejection", _row())
    s = m.status()
    assert s["connected"] is False
    assert s["retry_in_s"] > 0
    assert s["failed_connects"] == 1
