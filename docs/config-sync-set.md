# config_sync --set: set a settings row

Built 3 Nov 2026 (STRATEGY-SPACE, group G5; the design is `docs/strategy-space.md` section 15).
File: `src/tbot/storage/config_sync.py`. Tests: `tests/test_config_sync_set.py`.

## 1. What it does

The settings table (`bot_config` in Postgres) can change a setting without a deploy. Until now the
only tool for it could clear a row (`--apply KEY`). It could not set one. On 2 Nov 2026 the
operator asked for the news path to be turned off on paper, and there was no tested way to do it.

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
   `--note` belong to `--set`; beside anything else they are refused, so `--apply --dry-run`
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

One refusal stops all of them: nothing is written for any pair, and each refusal is printed.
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

The order check runs twice. First on the new rows alone. Then on the whole table as the loader
will see it (the rows already there, with the new ones over them). A row can be fine beside the
default of its partner and still break the order with a row that stands. The bot would refuse
that row at the next boot, so the tool refuses it now.

## 5. What it writes

- One statement per row: `INSERT ... ON CONFLICT (key) DO UPDATE SET value_json, note,
  updated_at`. All of them inside one transaction (`conn.transaction()`; the mirror connection is
  in autocommit mode, so without it each statement would be its own transaction). A repeat of the
  same command changes nothing but `note` and `updated_at`. `category` keeps its value.
- `updated_at`: UTC with an explicit offset (`tbot.storage.db.utcnow_iso`).
- `note`: `--note TEXT`, or `set by config_sync --set`.
- A whole number for a float setting is stored as a float: `quick_profit_fraction=0` is stored
  `0.0`. `standing_rollback_rows` keeps a documented rollback row through a bare `--apply` only
  when the row has the rollback's own type. A stored `0` would be deleted and the next boot would
  seed `0.04` again.
- After the write it reads the rows back. A row that is missing, or holds another value: exit 1.
- If the local last-known-good cache (`config_cache.json`) exists, it gets the same rows. Without
  this, a Postgres outage at the next start would bring the old value back. No cache file is
  created when none exists.

## 6. What it tells you

| Line | Meaning |
|---|---|
| `KEY: OLD -> NEW` | OLD is the row if one exists, else the built-in default, and says which. |
| `note: ... The pin wins on a prod profile ...` | `enforce_profile` changes this value on a prod profile, so the row changes nothing there. It is asked, not copied, so a new pin is found at once. |
| `note: ... a prod profile limits this key ...` | Prod holds the key to something, and this row is inside the limit. Prod runs the row as written. |
| `note: ... this environment sets TBOT_X ...` | The host that sets the variable ignores the row. The tool sees only its own environment and `.env`, not a launchd plist. |
| `note: a bare --apply deletes the row for ...` | The row differs from the built-in value and is not a documented rollback row. Name rows when you clear them. |
| `dry run: nothing was written` | `--dry-run`. |
| `wrote N settings row(s) ...` then `takes effect at the next start` | Done. |

It never prints a credential or a connection string. It names the class of an error, never the
text. A refusal never repeats a database address or the value given for a credential.

## 7. Exit codes

| Code | Meaning |
|---|---|
| 0 | Written (or a dry run that would be accepted). |
| 1 | Refused, or Postgres is not configured or not answering, or the write or the read-back failed, or the cache could not be updated (the rows ARE written then; the line says so). |
| 2 | Misuse: `--set` with `--apply` or with names, or `--dry-run` or `--note` without `--set`. |

Postgres not reachable: it says so, writes nothing and exits 1. This holds for `--dry-run` too.

## 8. Rollback

1. One row. Set it back (`--set news_cluster_enabled=true`) or clear it
   (`python -m tbot.storage.config_sync --apply news_cluster_enabled`; the built-in value
   stands). Then restart.
2. The tool. Revert the commit. It adds no key, table or column. Rows it wrote stay valid rows.

## 9. Not claimed, not verified

- Not run against a live Postgres (none was available, and the tool must not touch the
  operator's). The tests use an in-memory SQL engine behind psycopg's shape, in autocommit mode,
  strict about parameter types. It runs the real statements. What was read, not run: in psycopg
  3.3.6 (`psycopg/transaction.py`) a transaction block on an idle connection, autocommit included,
  sends BEGIN, then COMMIT at the end or ROLLBACK on an exception. What nobody has shown: how that
  behaves on the mirror's pooled connection (port 6543). The first live use: `--dry-run`, then
  one row.
- The tool does not claim that turning the news path off helps. That is the operator's decision
  (`docs/strategy-space.md` section 11).
- The environment note sees one process. A host's launchd plist is not visible from here.

## 10. Tests

47 test functions (117 cases) in `tests/test_config_sync_set.py`, each named after the mistake it
catches: an invalid pair let the valid ones be written; a value outside its bounds was clamped; a
non-JSON value was guessed at; a never-shared key was written; a dry run wrote; `--set` and
`--apply` ran together; an unreachable database looked like success; a repeated `--set`
duplicated a row; the old value was not shown; a whole number lost the rollback; a half-written
batch survived; a write that did not land was called done; a connection string or a credential
was printed; and the rest of the table in section 4.

The tests were checked by putting the defect back: 56 defects, one at a time, each failed at
least one test, and the source was restored by hash after the run. The table is a real SQL engine
(in-memory SQLite behind psycopg's shape), so a plain `INSERT` on a repeated key, a missing
transaction and a parameter that is not text each fail the way Postgres fails them.

Run them from a path with no colon in it (CLAUDE.md, working practice):

```
PYTHONPATH=<worktree>/src python -m pytest tests/test_config_sync_set.py tests/test_config_sync.py -q -p no:randomly
```
