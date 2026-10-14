# WIRING-A3-GUARD: every table the schema creates has a writer the bot reaches

Added 13 Oct 2026. Test and baseline only; nothing under `src/` changed.

## The mistake

The 13 Oct wiring audit (DEAD item 3) found the `reflection` table in `schema.sql` with no
INSERT, UPDATE or SELECT anywhere in the repository, and eight more tables in the same state.
Nothing in the build noticed. A table that exists, is mirrored to Postgres empty and reads as
"nothing has happened" is the same defect as every other "built, tested and never called"
component, applied to storage.

## What it is

* `tests/test_every_table_the_schema_creates_has_a_writer_the_bot_reaches.py`
* `scripts/dead_tables_baseline.txt`, one line per known-dead table, each with a tagged reason.

## How it decides

1. **Inventory.** Every `CREATE TABLE` in every `*.sql` under `src/` (today only
   `storage/schema.sql`: 34 tables) and every one written in a Python string under `src/` (16
   more: the LLM spend ledger, the quota ledger, the promotion store, the Postgres queue,
   `bot_config`, two migration scratch tables, the JEV store).
2. **Writers.** An AST walk of `src/` finds every `INSERT [OR ...] INTO`, `REPLACE INTO` and
   `UPDATE ... SET` that names a table, with f-strings, `+` and `%` folded first, and every
   `X.write(<table>, <row>)` (the Postgres mirror's one generic writer; `bot_config` has no
   INSERT at all). Docstrings, comments and `if __name__ == "__main__"` blocks are not writers.
   Only INSERT, REPLACE, upsert and `write` can create a row; an UPDATE alone leaves a table
   empty, so it does not make one "written".
3. **Reached.** Each statement is attributed to the function (or module-level SQL constant) that
   holds it, and that symbol must be reachable from `tbot.app:main` / `tbot.app:build`. The
   reachability is `scripts/validate_requirements.py`'s own `CallGraph`; this test carries no
   second copy of it. A symbol reached only because some reachable code used a method of the
   same name ("receiver type not proven") is not reached. Scripts under `scripts/` and tests
   are not entry points: the question is what the bot runs.

## What fails the build

| code | meaning | the way out |
|---|---|---|
| `NEW DEAD TABLE` | no reachable writer, not in the baseline | wire a writer from `tbot.app`, or add a tagged line with the reason it may stay empty |
| `STALE BASELINE` | listed, but a reachable writer now exists | delete the line (the baseline only shrinks) |
| `BASELINE TAG OUT OF DATE` | `no-writer` beside an INSERT that now exists and nothing calls | retag it `writer-not-reached` and say why, or wire it |
| `UNKNOWN TABLE` | listed, but no `CREATE TABLE` defines it | delete the line |
| `VACUOUS SCAN` | fewer than 28 schema tables, 40 tables, 55 statements or 20 wired tables found | the parser or the graph is broken |
| baseline format | a line with no `# no-writer:` / `# writer-not-reached:` reason of 25+ characters | write the reason |

## What it does not prove

That the statement runs every cycle, that anyone reads the rows, or that a value is right.
SQL assembled at run time (a table name in a variable) and a writer reached through `getattr`
are invisible to it; they can only make a table look dead (loud), never wired (silent). The
two dynamic sites today are the Postgres mirror's `INSERT INTO "{table}"`
(`storage/postgres.py` `_insert`, `_insert_many`), which copies rows already in SQLite and is
deliberately attributed to no table.

## The baseline on 13 Oct 2026: 20 tables

`no-writer` (9, the audit's list): `flow_interval`, `heartbeat`, `model_call`, `position`,
`quota_ledger`, `reflection`, `source_reliability`, `strategy`, `strategy_version`.

`writer-not-reached` (11): `capital_event` and `databento_spend` (operator CLIs, on purpose);
`jev_view`, `jev_story_member`, `llm_budget_day`, `llm_call`, `llm_gate_state`,
`llm_refusal_tally` (the LLM sidecar, which nothing starts on this host);
`promotion_verdict`, `reading_prior_verdict`, `signal_reading_hold` (built, never wired).

Of those, `capital_event` is read by the bot every cycle, so it is "not written by the bot",
not "unused".

## Follow-ups this found (not done here: src/ is out of scope)

* `storage/trades.py` `record_protective_event` (`order_events`, `event_type` rows for a
  protective stop's lifecycle) has no caller. The table is wired through `record_order`, so
  the guard is satisfied, but the lifecycle rows it was written to produce are never written.
  It is already in `scripts/dead_symbols_baseline.txt`.
* `reading_prior_verdict` and `signal_reading_hold` are the audit's D2 chain; SIG-2 owns
  "wire or delete". If they are deleted, delete their baseline lines with them.
* A group that starts the LLM sidecar (or merges it into the bot process) turns six
  `writer-not-reached` lines stale at once; this test says so.
