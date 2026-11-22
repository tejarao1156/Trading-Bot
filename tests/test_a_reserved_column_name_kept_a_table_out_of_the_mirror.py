"""A reserved column name kept ``shadow_arm_session`` out of the Postgres mirror for five days.

The mistake (found 19 Oct 2026 in the live log: 27 times since 14 Oct 17:03 ET, once per
reconnect):

    mirror schema statement failed: syntax error at or near "right"
    mirror schema statement failed: relation "shadow_arm_session" does not exist

``right`` is a reserved word in Postgres. ``to_postgres_schema`` quoted a reserved word in ONE
shape: when a type name or ``IN`` followed it (``right TEXT``, ``right IN (...)``). That is how
``option_contract`` and ``shadow_prediction`` got through. ``shadow_arm_session`` names the same
column in a primary key, ``PRIMARY KEY (market_date, signal, right)``, where a ``)`` follows,
and that shape was never quoted. The CREATE TABLE failed, the CREATE INDEX on it failed next,
and the mirror reported a schema error on every reconnect (``last_error`` was never clean).

Nothing could see it. The fake Postgres in the mirror tests ignores every ``CREATE``, and the
one translator test fed it a single column line. These tests give the fake a parser that
refuses what Postgres refused (``pg_reserved_support``), try each statement form the schema
uses, and read the whole real schema.

Not done here, and why: ``shadow_arm_session`` is not in ``LEDGER_TABLES``. Its key is three
columns and the mirror keys only on a single column ("the mirror never invents a key"), so its
ROWS are not copied by design; this fix creates the table and removes the false alarm.
"""
from __future__ import annotations

import pathlib
import re

import psycopg
import pytest
from pg_reserved_support import (
    DDL_VOCABULARY,
    PG_RESERVED,
    bare_reserved_words,
    syntax_error_for,
)
from test_the_mirror_disagreed_with_the_ledger_it_copies import SqlitePg, _dial

from tbot.storage import postgres as pgmod
from tbot.storage.postgres import PostgresMirror, to_postgres_schema

SCHEMA = pathlib.Path("src/tbot/storage/schema.sql")
UNREACHABLE = "postgresql://u:p@127.0.0.1:1/none?sslmode=disable"


def _real() -> str:
    return to_postgres_schema(SCHEMA.read_text())


# ------------------------------------------------ a Postgres that refuses what Postgres refused
class StrictDdlPg(SqlitePg):
    """``SqlitePg`` plus the part of Postgres that read the schema: a bare reserved word is a
    syntax error, and an index on a table that was not created is "does not exist"."""

    def __init__(self, path):
        super().__init__(path)
        self.created: set[str] = set()
        self.refused: list[str] = []

    def run(self, sql, params):
        if not sql.lstrip().upper().startswith("CREATE"):
            return super().run(sql, params)
        if self.closed:
            raise psycopg.OperationalError("the connection is closed")
        self.statements.append(sql)
        bad = syntax_error_for(sql)
        if bad:
            self.refused.append(bad)
            raise psycopg.errors.SyntaxError(bad)
        made = re.match(r"\s*CREATE TABLE(?: IF NOT EXISTS)? (\w+)", sql, re.IGNORECASE)
        if made:
            self.created.add(made.group(1))
            return None
        on = re.search(r"CREATE (?:UNIQUE )?INDEX .*?\bON\s+(\w+)", sql, re.IGNORECASE | re.S)
        if on and on.group(1) not in self.created:
            self.refused.append(f'relation "{on.group(1)}" does not exist')
            raise psycopg.errors.UndefinedTable(f'relation "{on.group(1)}" does not exist')
        return None


def _reconnect_with_the_real_schema(tmp_path, monkeypatch):
    pg = StrictDdlPg(tmp_path / "pg.sqlite3")
    _dial(monkeypatch, pg)
    mirror = PostgresMirror(dsn=UNREACHABLE, queue_path=tmp_path / "q.db", clock=lambda: 0.0)
    ok = mirror.apply_schema(_real())
    return mirror, pg, ok


def test_a_reserved_column_name_kept_shadow_arm_session_out_of_the_mirror(tmp_path, monkeypatch):
    """The live log, reproduced: on the old translator the primary key was refused and the
    index after it found no table. Every table the schema declares must be created."""
    mirror, pg, ok = _reconnect_with_the_real_schema(tmp_path, monkeypatch)
    declared = set(re.findall(r"^CREATE TABLE IF NOT EXISTS (\w+)", SCHEMA.read_text(),
                              re.MULTILINE))
    # TIER-PROMOTION (5 Nov 2026) added strategy_parameter_version, 40 -> 41.
    # LLM-SHADOW-OVERRIDE (6 Nov 2026) added model_proposed_book, 41 -> 42.
    # TRADE-LEARNING-LOOP (7 Nov 2026) added strategy_parameter_proposal, 42 -> 43.
    # RAW-FEATURE-CAPTURE (7 Nov 2026) added shadow_decision_features, 43 -> 44.
    # TRADE-LEARNING-LOOP candidate framework (8 Nov 2026) added strategy_parameter_candidate.
    # Measured at 46 as of base_tsla 9dbc00fe (includes VOL-SIZING-OVERLAY's
    # shadow_sizing_overlay, already in that tree). S4 VRP-SHADOW (8 Nov 2026) added
    # vrp_shadow_structure, 46 -> 47. SHADOW-AUTO-PROMOTE (9 Nov 2026) added
    # strategy_parameter_auto_promotion, 47 -> 48. OPERATOR-MANUAL-CLOSE (9 Nov 2026) added
    # manual_close_request and post_exit_price_trace, 48 -> 50. LONG-TERM-GIVEBACK-SHADOW
    # (10 Nov 2026) added long_term_giveback_shadow, 50 -> 51. LONG-TERM-TREND-SHADOW
    # (11 Nov 2026) added long_term_trend_shadow, 51 -> 52. SEGREGATION Group E (11 Nov 2026)
    # added long_term_prediction, long_term_decision_features and long_term_sizing_overlay,
    # 52 -> 55. SIGNAL-DESK-MAXIMAL-CAPTURE (13 Nov 2026) added
    # signal_desk_decision_features, 55 -> 56. LLM-CONSOLE (13 Nov 2026) added
    # long_term_proposal_resolution, 56 -> 57. RUN-COUNCIL-NOW (15 Nov 2026) added
    # strategy_parameter_proposal_history and run_now_request, 57 -> 59. W2-SCHEMA (21 Nov 2026,
    # schema v23) added shadow_prediction_also, signal_desk_silence and big_move_record, 59 -> 62, and
    # big_move_coverage (review R2 of W2-RECORDS), 62 -> 63. W3-SCHEMA (21 Nov 2026, schema v24) added
    # long_term_gate_first, 63 -> 64.
    assert len(declared) == 64, "the scan found a different number of tables than the schema has"
    assert pg.refused == [], f"Postgres would refuse: {pg.refused}"
    assert "shadow_arm_session" in pg.created
    # Schema v23's four tables were HELD BACK from the shared database until the operator said yes (21 Nov 2026,
    # 19:00:26 ET) and are created now. Schema v24 (W3-SCHEMA, wave 3) is held again, because his yes named wave 2's
    # list only: `long_term_gate_first` is the one table that may be missing, and only while the constant names it
    # (`tests/test_p21w3_mirror_v24_first_boot.py` pins the constant).
    held = set(pgmod.HELD_BACK_FROM_SHARED_DATABASE.tables)
    assert held == {"long_term_gate_first"}, "a hold changed: this test must say which tables it expects to be missing"
    assert held.isdisjoint(pg.created), f"held back and created anyway: {sorted(held & pg.created)}"
    assert declared - held <= pg.created, f"never created in the mirror: {sorted(declared - held - pg.created)}"
    assert ok is True, "a schema statement failed on the reconnect"
    assert mirror.last_error is None, mirror.last_error


# ------------------------------------------------ each statement form, one reserved word
def test_a_reserved_column_in_a_primary_key_list_was_left_bare():
    out = to_postgres_schema("CREATE TABLE t (a TEXT NOT NULL, right TEXT NOT NULL,\n"
                             "    PRIMARY KEY (a, right));")
    assert 'PRIMARY KEY (a, "right")' in out


def test_a_reserved_column_in_a_unique_list_was_left_bare():
    out = to_postgres_schema("CREATE TABLE t (a TEXT, right TEXT, UNIQUE (right, a));")
    assert 'UNIQUE ("right", a)' in out


def test_a_reserved_column_in_a_foreign_key_and_its_reference_was_left_bare():
    out = to_postgres_schema(
        "CREATE TABLE p (right TEXT PRIMARY KEY);\n"
        "CREATE TABLE c (right TEXT, FOREIGN KEY (right) REFERENCES p(right));")
    assert 'FOREIGN KEY ("right") REFERENCES p("right")' in out
    assert bare_reserved_words(out) == []


def test_a_reserved_column_in_an_inline_reference_was_left_bare():
    out = to_postgres_schema("CREATE TABLE c (right TEXT REFERENCES p(right));")
    assert '"right" TEXT REFERENCES p("right")' in out


def test_a_reserved_column_in_an_index_column_list_was_left_bare():
    out = to_postgres_schema("CREATE TABLE t (a TEXT, left TEXT);\n"
                             "CREATE INDEX IF NOT EXISTS ix\n    ON t(left DESC, a);")
    assert 'ON t("left" DESC, a)' in out


def test_a_reserved_column_in_a_partial_index_condition_was_left_bare():
    out = to_postgres_schema("CREATE TABLE t (a TEXT, right TEXT);\n"
                             "CREATE UNIQUE INDEX ux ON t(a) WHERE right IS NULL;")
    assert 'WHERE "right" IS NULL' in out


def test_a_reserved_column_in_a_check_expression_was_left_bare():
    out = to_postgres_schema("CREATE TABLE t (right TEXT NOT NULL,\n"
                             "    CHECK (right IN ('C','P') AND length(right) = 1));")
    assert 'CHECK ("right" IN (\'C\',\'P\') AND length("right") = 1)' in out


def test_a_reserved_column_with_a_type_the_old_pattern_did_not_list_was_left_bare():
    """The old pattern knew five type names. NUMERIC, BIGINT and VARCHAR(n) were not among them."""
    for kind in ("NUMERIC", "BIGINT", "VARCHAR(1)", "TIMESTAMP", "JSON", "DATE"):
        out = to_postgres_schema(f"CREATE TABLE t (right {kind} NOT NULL);")
        assert f'"right" {kind}' in out, kind


def test_a_word_postgres_reserves_but_the_old_list_lacked_was_left_bare():
    """The old list held six words. Postgres reserves about ninety."""
    for word in ("left", "group", "limit", "offset", "table", "default", "desc", "from", "to",
                 "all", "join", "like", "full", "inner", "outer", "natural", "verbose"):
        out = to_postgres_schema(f"CREATE TABLE t (a TEXT, {word} INTEGER, "
                                 f"PRIMARY KEY (a, {word}));")
        assert f'"{word}" INTEGER' in out, word
        assert f'PRIMARY KEY (a, "{word}")' in out, word


def test_a_reserved_column_written_in_capitals_was_quoted_in_the_case_the_insert_uses():
    """The mirror's INSERT names the column as the local ledger spells it, in quotes and so
    case-sensitive. Quoting `RIGHT` as written would create a column the INSERT cannot find."""
    out = to_postgres_schema("CREATE TABLE t (RIGHT TEXT, PRIMARY KEY (RIGHT));")
    assert '"right" TEXT' in out and 'PRIMARY KEY ("right")' in out
    assert '"RIGHT"' not in out


def test_the_ddl_keywords_a_reserved_column_shares_a_line_with_were_not_quoted():
    out = to_postgres_schema("CREATE TABLE t (a TEXT NOT NULL DEFAULT 'x', right TEXT NOT NULL "
                             "CHECK (right IN ('C','P')),\n PRIMARY KEY (a, right),\n"
                             " FOREIGN KEY (a) REFERENCES p(a));")
    for keyword in ("CREATE TABLE", "NOT NULL", "DEFAULT", "CHECK (", "PRIMARY KEY", "FOREIGN KEY",
                    "REFERENCES"):
        assert keyword in out, keyword
    assert bare_reserved_words(out) == []


def test_an_already_quoted_reserved_column_was_quoted_again():
    out = to_postgres_schema('CREATE TABLE t ("right" TEXT, PRIMARY KEY ("right"));')
    assert out.count('"right"') == 2 and '""right""' not in out


def test_a_reserved_word_in_a_comment_or_a_string_was_changed():
    text = ("CREATE TABLE t (\n"
            "    a TEXT DEFAULT 'right, left',  -- right) or left) in a comment\n"
            "    right TEXT NOT NULL            -- the right TEXT\n"
            ");")
    out = to_postgres_schema(text)
    assert "DEFAULT 'right, left'" in out
    assert "-- right) or left) in a comment" in out
    assert "-- the right TEXT" in out
    assert '"right" TEXT NOT NULL' in out


def test_a_column_that_only_contains_a_reserved_word_was_quoted():
    out = to_postgres_schema("CREATE TABLE t (rightmost TEXT, my_left TEXT, "
                             "PRIMARY KEY (rightmost, my_left));")
    assert '"' not in out


def test_a_function_named_like_a_reserved_word_was_quoted():
    """`right(x, 1)` is a function call, and a column named `right` is not that call."""
    out = to_postgres_schema("CREATE TABLE t (a TEXT, right TEXT, CHECK (right(a, 1) = 'C'));")
    assert 'CHECK (right(a, 1) = \'C\')' in out


def test_a_reserved_column_inside_an_index_expression_was_left_bare():
    out = to_postgres_schema("CREATE TABLE t (a TEXT, right TEXT, left TEXT);\n"
                             "CREATE INDEX ix ON t(lower(right), (left || 'x'), a);")
    assert 'ON t(lower("right"), ("left" || \'x\'), a)' in out


def test_a_qualified_reference_to_a_reserved_column_was_left_bare():
    out = to_postgres_schema("CREATE TABLE c (right TEXT, FOREIGN KEY (right) "
                             "REFERENCES public.p (right));")
    assert 'REFERENCES public.p ("right")' in out


def test_a_named_constraint_was_quoted_as_if_it_were_a_column():
    """`constraint` is reserved, and the first word of a constraint item is not a column name."""
    out = to_postgres_schema("CREATE TABLE t (a TEXT, right TEXT, "
                             "CONSTRAINT pk PRIMARY KEY (a, right));")
    assert 'CONSTRAINT pk PRIMARY KEY (a, "right")' in out
    assert '"constraint"' not in out and '"primary"' not in out


def test_a_reserved_keyword_in_a_check_that_names_no_column_was_quoted():
    """`CURRENT_USER` is reserved and is not a column here. Quoting every reserved word in an
    expression, rather than only the reserved words the script declares as columns, would
    turn it into a column reference."""
    out = to_postgres_schema("CREATE TABLE t (a TEXT, right TEXT, "
                             "CHECK (a <> CURRENT_USER AND right IN ('C','P')));")
    assert "CHECK (a <> CURRENT_USER AND \"right\" IN" in out


def test_a_statement_that_is_not_a_column_list_was_read_as_one():
    """Only DDL is rewritten. A SELECT or an INSERT handed to the translator came back with its
    first word quoted, as if it were the name of a column."""
    text = "SELECT 1 AS right FROM t;\nINSERT INTO t (right) VALUES ('C');"
    assert to_postgres_schema(text) == text


def test_a_column_named_like_an_expression_keyword_was_quoted_inside_the_expression():
    """`end` is reserved and is also the end of a CASE. It is quoted where it is defined, and
    the CASE in the CHECK keeps its own END."""
    out = to_postgres_schema("CREATE TABLE t (end TEXT, "
                             "CHECK (CASE WHEN 1 = 1 THEN 1 ELSE 0 END = 1));")
    assert '"end" TEXT' in out
    assert "ELSE 0 END = 1" in out


def test_a_translated_script_with_no_reserved_column_is_unchanged_apart_from_the_dialect():
    text = ("PRAGMA journal_mode = WAL;\n"
            "CREATE TABLE t (id INTEGER PRIMARY KEY AUTOINCREMENT, x REAL NOT NULL,\n"
            "    UNIQUE (id, x));\nCREATE INDEX ix ON t(x);")
    assert to_postgres_schema(text) == (
        "CREATE TABLE t (id BIGSERIAL PRIMARY KEY, x DOUBLE PRECISION NOT NULL,\n"
        "    UNIQUE (id, x));\nCREATE INDEX ix ON t(x);")


def test_malformed_ddl_never_raised_out_of_the_translator():
    """The boot path calls it; a half statement must come back as text, not as a traceback."""
    for text in ("", "CREATE TABLE t (", "CREATE TABLE t (a TEXT,, right", ")))", "'unterminated",
                 "CREATE INDEX ON", "PRIMARY KEY (", "-- only a comment", 'x "unterminated'):
        assert isinstance(to_postgres_schema(text), str)


# ------------------------------------------------ the real schema, every table
def test_the_real_schema_leaves_no_reserved_word_bare():
    """The guard that fails the build for the next table. Any reserved word outside the DDL
    vocabulary that reaches Postgres bare is an identifier Postgres will refuse."""
    bad = {}
    for statement in pgmod._statements(_real()):
        words = bare_reserved_words(statement)
        if words:
            bad[statement.split("(")[0].strip()[:70]] = words
    assert bad == {}, bad


def test_the_real_schema_declares_no_column_named_like_a_ddl_keyword():
    """The check above cannot see an identifier that is also a keyword the DDL uses (a column
    named `default` or `check`). None exists; a new one needs the translator read first."""
    declared = set()
    for raw in _real().splitlines():
        line = raw.split("--")[0].strip().strip(",")
        match = re.match(r'"?(\w+)"?\s+(?:TEXT|INTEGER|BIGSERIAL|DOUBLE|BOOLEAN)\b', line)
        if match:
            declared.add(match.group(1).lower())
    assert declared, "the scan found no column; it is broken"
    assert declared & DDL_VOCABULARY == set(), declared & DDL_VOCABULARY


def test_every_reserved_column_the_real_schema_declares_is_quoted_where_it_is_defined():
    """Which tables carry a reserved column: option_contract, shadow_prediction and
    shadow_arm_session, all `right`, as of 19 Oct 2026. The assertion is on the property."""
    out = _real()
    tables = {}
    table = None
    for raw in out.splitlines():
        line = raw.split("--")[0].strip()
        opened = re.match(r"CREATE TABLE IF NOT EXISTS (\w+)", line)
        if opened:
            table = opened.group(1)
            continue
        if line.startswith(")"):
            table = None
        elif table and re.match(r'"?(\w+)"?\s+[A-Z]', line):
            name = re.match(r'"?(\w+)"?\s+[A-Z]', line).group(1)
            if name.lower() in PG_RESERVED and name not in ("PRIMARY", "FOREIGN", "UNIQUE",
                                                            "CHECK", "CONSTRAINT"):
                tables.setdefault(table, []).append((name, line.startswith('"')))
    assert set(tables) >= {"option_contract", "shadow_prediction", "shadow_arm_session"}, tables
    for table, columns in tables.items():
        for name, quoted in columns:
            assert quoted, f"{table}.{name} is defined bare"


# ------------------------------------------------ the translator's list against the oracle
def test_the_translators_reserved_list_covers_everything_postgres_reserves():
    """The oracle's list is written apart from the translator's. If the translator's list
    lacks a word the oracle has, a column of that name would pass the translator and fail the
    oracle; this says it in one line."""
    ours = pgmod.POSTGRES_RESERVED
    assert ours >= PG_RESERVED, sorted(PG_RESERVED - ours)


def test_the_reserved_list_has_no_word_that_postgres_does_not_know():
    """A typo in the list would quote a word nobody reserves: harmless, and a sign the list was
    typed rather than copied. Checked against the keyword table that ships with Pygments."""
    pygments = pytest.importorskip("pygments.lexers._postgres_builtins")
    known = {w.upper() for w in pygments.KEYWORDS} | {"SYSTEM_USER"}      # SYSTEM_USER: PG 16
    unknown = sorted(w for w in PG_RESERVED if w.upper() not in known)
    assert unknown == [], unknown
    assert {"right", "left", "order", "user", "window", "end", "check", "group", "limit"} <= PG_RESERVED


def test_a_translator_that_raised_took_the_boot_with_it(monkeypatch, caplog):
    """`app.build` calls it before the loop starts. If the quoting step ever raises, the script
    still comes back (as translated, and logged), and Postgres names the statement it refuses."""
    def boom(_sql):
        raise RuntimeError("quoting broke")

    monkeypatch.setattr(pgmod, "_quote_reserved", boom)
    out = to_postgres_schema("PRAGMA x;\nCREATE TABLE t (x REAL);")
    assert out == "CREATE TABLE t (x DOUBLE PRECISION);"
    assert "quoting reserved column names failed" in caplog.text
