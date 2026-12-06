# config_sync --set: set a settings row

Built 3 Nov 2026 (STRATEGY-SPACE, group G5). The design is `docs/strategy-space.md` section 15.
File: `src/tbot/storage/config_sync.py`. Tests: `tests/test_config_sync_set.py`.

## 1. What it does

The settings table (`bot_config` in Postgres) can change a setting without a deploy. Until now, the
only tool for it could clear a row (`--apply KEY`). It could not set one. On 2 Nov 2026 the operator
asked for the news path to be turned off on paper. There was no tested way to do it.

`--set` sets rows. It checks every value before it writes anything. It writes all the rows in one
transaction, or none.

Which source wins for one setting (this is `apply_overlay`, in the same file):

| Order | Source | Note |
|---|---|---|
| 1 | a `TBOT_*` variable on the host | A row for a key the host sets is dropped and logged. |
| 2 | a settings row | What `--set` writes. |
| 3 | the built-in default in `config.py` | |
| last | a prod profile | It pins, clamps or floors the keys it pins, after all three. |

## 2. Commands

| You want | You run |
|---|---|
| See the plan, write nothing | `python -m tbot.storage.config_sync --set KEY=VALUE [KEY=VALUE ...] --dry-run` |
| Write the rows | `python -m tbot.storage.config_sync --set KEY=VALUE [KEY=VALUE ...] [--note TEXT]` |
| Take a row away | `python -m tbot.storage.config_sync --apply KEY` (unchanged) |

Rules for VALUE:

1. VALUE is JSON: `false`, `10`, `0.25`, `"full"`.
2. Text needs its JSON quotes inside the shell quotes: `earnings_blackout_mode='"full"'`.
3. A VALUE that is not JSON is refused. It is never guessed. `False`, `yes`, `'x'`, `NaN` and
   `Infinity` are not JSON.
4. Write no space around the equals sign.
5. `--set` does not mix with `--apply` or with the names of rows to clear. `--dry-run` and
   `--note` belong to `--set`. Beside anything else they are refused, so `--apply --dry-run`
   cannot delete rows.

## 3. Example: the news path off on paper

The operator's ask of 2 Nov 2026. The key is `news_cluster_enabled`.

1. Plan it:

   ```
   python -m tbot.storage.config_sync --set news_cluster_enabled=false --dry-run
   ```

   ```
   news_cluster_enabled: true (built-in default, no row) -> false
     note: news_cluster_enabled: a prod profile runs true for this key, not false. The pin wins on a prod profile, so this row changes nothing there.
     note: a bare --apply deletes the row for news_cluster_enabled because it differs from the built-in value. Name the rows you mean to clear.
   dry run: nothing was written. Run the same command without --dry-run to write 1 row(s).
   ```

2. Write it:

   ```
   python -m tbot.storage.config_sync --set news_cluster_enabled=false --note "chart only, operator 2 Nov"
   ```

   ```
   news_cluster_enabled: true (built-in default, no row) -> false
     note: news_cluster_enabled: a prod profile runs true for this key, not false. The pin wins on a prod profile, so this row changes nothing there.
     note: a bare --apply deletes the row for news_cluster_enabled because it differs from the built-in value. Name the rows you mean to clear.
   wrote 1 settings row(s) in one transaction and read them back.
   The change takes effect at the next start of the bot. Nothing was restarted.
   ```

3. Check it. Run the tool with no arguments. It lists every row that differs from the built-in
   value, and it exits 1 while one stands. That is expected here.
4. Restart the bot. The tool restarts nothing. Follow the repository's rule: blue-green, and only
   when flat or closed.

A prod profile (or any real-money venue's credentials) runs `news_cluster_enabled` true whatever a
row says (`PROD_PINNED`). The tool says so in step 1.

## 4. What it refuses

One refusal stops all of them. Nothing is written for any pair, and each refusal is printed.
The checks are `validate_overlay`, the same checks the loader runs at every boot, against the
built-in defaults.

| Check | Example that is refused |
|---|---|
| Not JSON | `news_cluster_enabled=False`, `earnings_blackout_mode=full`, `capital=NaN` |
| Argument has no key or no value | `capital`, `=5` |
| Key named twice | `capital=2000 capital=3000` (choosing one would be a guess) |
| Unknown key | `news_cluster_enabld=false` (nothing reads it) |
| Never shared (a path, a credential, a mode flag) | `data_dir`, `openrouter_api_key`, `dry_run`, `symbol` |
| Host only (its reader never sees the table) | `commission_per_contract` (set the `TBOT_` variable) |
| Not yet read (nothing consults it) | `chain_poll_seconds` |
| Wrong type | `news_cluster_enabled=1`, `capital=true`, `max_concurrent_positions=2.5` |
| Wrong format | `exit_trend_mode="ON"` |
| Outside its bound (refused, never clamped) | `max_trades_per_day=0`, `max_position_fraction=0.9` |
| Breaks an order | `single_leg_delta_min=0.9 single_leg_delta_max=0.5` |

Every check in this table runs before the tool connects to Postgres. A refusal needs no database.
With Postgres down, you still read "no such setting" and not "Postgres could not be reached".

The order check runs twice. First it runs on the new rows alone. Then it runs on the whole table as
the loader will see it: the rows already there, with the new ones over them. A row can be fine beside
the default of its partner and still break the order with a row that stands. The bot would refuse
that row at the next boot, so the tool refuses it now.

## 5. What it writes

- One statement per row: `INSERT ... ON CONFLICT (key) DO UPDATE SET value_json, note,
  updated_at`. All of them go inside one transaction (`conn.transaction()`). The mirror connection
  is in autocommit mode, so without it each statement would be its own transaction.
- A repeat of the same command changes nothing but `note` and `updated_at`. `category` keeps its
  value.
- `updated_at`: UTC with an explicit offset (`tbot.storage.db.utcnow_iso`).
- `note`: `--note TEXT`, or `set by config_sync --set`.
- A whole number for a float setting is stored as a float: `quick_profit_fraction=0` is stored
  `0.0`. `standing_rollback_rows` keeps a documented rollback row through a bare `--apply` only
  when the row has the rollback's own type. A stored `0` would be deleted, and the next boot would
  seed `0.04` again.
- After the write it reads the rows back. A row that is missing, or holds another value: exit 1.
- If the local last-known-good cache (`config_cache.json`) exists, it gets the same rows. Without
  this, a Postgres outage at the next start would bring the old value back. No cache file is
  created when none exists.
- The cache is written to a temporary file beside it and moved over it. A write that stops half way
  cannot leave half a file.
- The tool merges `.env` into its environment before it chooses the data directory, as `app.build`
  does. A `TBOT_DATA_DIR` that is only in `.env` is found. So the cache that the bot reads is the
  cache that the tool updates. `--apply` and the check with no arguments have the same order.

## 6. What it tells you

| Line | Meaning |
|---|---|
| `KEY: OLD -> NEW` | OLD is the row if one exists, else the built-in default, and says which. |
| `... (no change in value)` | The row already holds this value, with this type. After a failed write, this line shows that the write landed. A whole number over a float row (`0` and `0.0`) is a change. |
| `note: ... The pin wins on a prod profile ...` | `enforce_profile` changes this value on a prod profile, so the row changes nothing there. The tool asks `enforce_profile`, so it finds a new pin at once. |
| `note: ... a prod profile limits this key ...` | Prod holds the key to something, and this row is inside the limit. Prod runs the row as written. |
| `note: ... this environment sets TBOT_X ...` | The host that sets the variable ignores the row. The tool sees only its own environment and `.env`, not a launchd plist. |
| `note: ... refuses the row at the next start` | The row breaks an order with a partner key. A `TBOT_*` variable that this shell sets moves the partner, or a prod profile does. The loader refuses the row on a host with that environment. |
| `note: a bare --apply deletes the row for ...` | The row differs from the built-in value and is not a documented rollback row. Name rows when you clear them. |
| `note: KEY is a strategy setting and is being set by hand: the rule loop holds no approved promotion ...` or `... could not confirm an approved promotion ...` | The key starts with `long_term_` or is one of the four `<strategy>_mode` keys, and the rule loop's database (`<data_dir>/rule_loop.sqlite3`) does not show an approved promotion for this key and value. The dashboard's Apply refuses such a change (LEARNING-LOOP T3.6); this command does not check the loop and the row is still written. "Holds no approved promotion" is a definite answer: no file, no row, not approved, another value, or an incomplete run. "Could not confirm" means the tool could not tell: the file is locked, cannot be read, or has a schema version the tool does not read. The tool reads the file read-only and never creates the database file (on a write-ahead-log file SQLite may create `-shm` and `-wal` beside it). A failure in this check adds `could not read the rule loop's database` and never stops the write. |
| `note: operator-set row KEY is now VALUE, not the listed VALUE ...` | The key is on `tbot.config.OPERATOR_SET_ROWS` (the operator's own rows), and you set it to another value. The row is now off the list, so a bare `--apply` deletes it and the log warns about it. Edit the list in the same change. |
| `dry run: nothing was written` | `--dry-run`. |
| `wrote N settings row(s) ...` then `takes effect at the next start` | Done. |
| `the write did not complete (CLASS) ...` | The transaction failed. See below. |

The "refuses the row" note is a note and not a refusal. This shell is not necessarily the host.
The tool writes the row and says what a host with this environment will do. It judges against the
built-in values with this shell's environment applied, by the same function the loader uses. A prod
profile caps the end of the opening drive at 28 minutes. On a prod shell, a first entry of 28
minutes or more gets this note, with no variable named.

An example. This shell sets `TBOT_OPENING_DRIVE_END_MIN=40`, and the command sets a first entry
of 50 minutes. The built-in end is 360, so the offline check passes:

```
opening_drive_first_entry_min: 1.0 (built-in default, no row) -> 50.0
  note: this environment sets TBOT_OPENING_DRIVE_END_MIN. A host with the same environment refuses the row at the next start: opening_drive_first_entry_min: refused because opening_drive_first_entry_min=50.0 leaves opening_drive_end_min=40.0 at or below it -- ... Refused rather than clamped; opening_drive_end_min=40.0 is the value already standing, which no row offered
```

The "bare --apply" note uses the same rule as a bare `--apply`. It looks at the whole table and at
this shell's environment. A rollback row is kept while its master switch is off, by a row or by a
variable. The tool does not say a kept row will go.

A bare `--apply` also keeps these rows: the ten shadow rows of `ACKNOWLEDGED_SHADOW_ROWS`, the rows that shadow
auto-promotion or the daily rule review wrote, and (since 24 Nov 2026, OPERATOR-SET-ROWS) the operator's own rows
of `tbot.config.OPERATOR_SET_ROWS`. The last kind is a row he set by hand on purpose, at exactly the listed value
and type. Today it holds two rows: `long_term_stop_fraction` 0.10, his answer of 26 Nov 2026
(LONG-TERM-STOP-10; it replaced the 15% trial of 24 Nov 2026), and `long_term_profit_floor_level` 0.05, the profit floor's sell level (25 Nov 2026). The tool says such a row is his own setting and gives the way back (`--set KEY=VALUE`). It never
prints a command that deletes it. A row at another value is not kept. Naming the key (`--apply KEY`) still
clears it, on purpose. When you `--set` a new trial row, add it to the list in the same change, with his words
and the time.

When the write does not complete, the tool cannot tell where it stopped. A failure before the commit
keeps no row. A failure at the commit can leave every row written: the server commits, and the reply
is lost. Run the same command with `--dry-run`. It shows the rows now in the table, and a row that
already holds your value shows `(no change in value)`. A repeat is safe. It sets the same rows to the
same values. The failed run does not update the local cache. The repeat does.

The tool never prints a credential or a connection string. It names the class of an error, never the
text. A refusal never repeats a database address or the value given for a credential.

## 7. Exit codes

| Code | Meaning |
|---|---|
| 0 | Written (or a dry run that would be accepted). |
| 1 | Refused. Or Postgres is not configured or not answering. Or the write or the read-back failed. Or the cache could not be updated: the rows ARE written then, and the line says so. |
| 2 | Misuse: `--set` with `--apply` or with names, or `--dry-run` or `--note` without `--set`. |

Postgres not reachable: it says so, writes nothing and exits 1. This holds for `--dry-run` too.

## 8. Rollback

1. One row. Set it back (`--set news_cluster_enabled=true`) or clear it
   (`python -m tbot.storage.config_sync --apply news_cluster_enabled`; the built-in value
   stands). Then restart.
2. The tool. Revert the commit. It adds no key, table or column. Rows it wrote stay valid rows.

## 9. Not claimed, not verified

- Not run against a live Postgres. None was available, and the tool must not touch the operator's.
  The tests use an in-memory SQL engine behind psycopg's shape, in autocommit mode, strict about
  parameter types. It runs the real statements.
- What was read, not run: in psycopg 3.3.6 (`psycopg/transaction.py`) a transaction block on an
  idle connection, autocommit included, sends BEGIN. It then sends COMMIT at the end, or ROLLBACK on
  an exception. What nobody has shown: how that behaves on the mirror's pooled connection (port
  6543). The first live use: `--dry-run`, then one row.
- The tool does not claim that turning the news path off helps. That is the operator's decision
  (`docs/strategy-space.md` section 11).
- The environment notes see one process. A host's launchd plist is not visible from here.
- One older test, `tests/test_config_sync.py::test_merging_without_an_overlay_changes_nothing`,
  fails in a shell that sets `TBOT_PROFILE=prod` or a real-money credential name. It fails on the
  commit before this group, and this group did not change it. The tests of this group blank those
  names first.
- The tool accepts what `validate_overlay` accepts. It cannot know whether the reader of a key then
  clamps the value or ignores it. Such a row is reported as written. Check a new key against its
  reader before you set it.
- The opening balance of the ledger (`capital`) gets no caution. `tests/test_config_sync.py` allows
  `config_sync.py` to name `data_dir` and no other setting, so the tool cannot single one out. A row
  for `capital` is accepted like any number in its range. The ledger replay starts from that
  value and adds every recorded capital event on top of it. Money added or taken out goes through
  `python -m tbot.capital`, never through this row. At the next start the bot logs a warning when
  `capital` no longer matches the figure the events were recorded against (`_warn_capital_rebased`
  in `app.py`). A caution inside the tool needs a key list in `config_table.py`, which is outside this
  group.

## 10. Tests

`tests/test_config_sync_set.py` holds 65 test functions (183 cases). Each has the name of the
mistake it catches.

| Group | Mistakes the tests catch |
|---|---|
| Refusals | An invalid pair let the valid ones be written. A value outside its bounds was clamped. A value that was not JSON was guessed at. A row the reader cannot use was written. An ordering was written. A key named twice was resolved by guessing. |
| No database for a refusal | A refusal needed the database. The test covers every kind of refusal in section 4. |
| Refusal text | The refusal count was wrong. A credential was echoed back in a refusal. A connection string was printed. |
| No write | A dry run wrote. `--set` and `--apply` ran together. A dry run beside `--apply` deleted rows. A misuse exited with 1 and not 2. |
| Postgres is not there | An unreachable database looked like success. A host with no database address looked like an outage. A read that failed looked like an empty table. |
| What it writes | A repeated `--set` duplicated a row. A whole number lost the rollback. A row was stamped without a time zone. The note was dropped, or the category was reset. Rows were written outside one transaction. |
| A failed write | A half-written batch survived a failed write. A write that did not land was called done. A commit whose reply was lost was called a write that kept nothing. |
| What it shows | The old value was not shown. An unchanged row was called a change. A whole number over a float row was called unchanged. An unreadable row was called unchanged. |
| The local cache | The local cache kept the old value. The cache was rewritten in place. An unreadable cache looked like success. An error printed its text and not its class. |
| Notes | A prod pin was not mentioned. A bare `--apply` note forgot a master switch in the table, or in the environment. A variable was not named. An ordering that the environment breaks was written without a word. |
| Where the table is | A data directory named only in `.env` was not where the cache went. A clear went to the wrong cache. A check compared the rows with a configuration that left out `.env`. |
| The suite itself | A variable on the machine that runs the tests changed what a test saw. |

The tests were checked by putting defects back, one at a time. The check first ran both test files
with no defect and required them to pass. Then it put one defect in the source, ran both files
again, and required that a test fails. The last check used 86 defects. Some survived the first
review. Some are defects of the first check that could be rebuilt. The rest belong to the fixes
in this pass. A test failed for each of them. Three of the 86 are in the test fixture, and they
run with a variable set in the shell. The check restored the files by hash. The script is not in
the repository.

The table in the tests is a real SQL engine (in-memory SQLite behind psycopg's shape). A plain
`INSERT` on a repeated key, a missing transaction and a parameter that is not text each fail there
the way Postgres fails them.

Run the tests from a path with no colon in it (CLAUDE.md, working practice):

```
PYTHONPATH=<worktree>/src python -m pytest tests/test_config_sync_set.py tests/test_config_sync.py -q -p no:randomly
```
