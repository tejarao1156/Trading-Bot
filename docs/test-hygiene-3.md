# TEST-HYGIENE-3

Tests only. No file under `src/` or `scripts/` changed (`git diff --stat ac71dd1..HEAD -- src scripts` is
empty), and the only existing files touched are `tests/conftest.py` and four test files, each edit
**additive or stricter** (listed under "Existing tests edited" below). Base: `base_tsla` at `ac71dd1`.

Every item comes from an independent verifier's finding of 14 Oct 2026 (FINAL-INTEGRATION sections 2, 6 and 11,
FINAL-DELTA section 5 and 3, LEARN-RICH-SHADOW sections 3 and 10). Nothing here is a claim about trading.

## 1. Order dependence of the quote-reader key-leak test

**The mistake.** `tests/test_the_observability_tables_had_no_writer.py::test_the_account_reading_is_visible_to_an_operator`
calls `app.build` under `capsys`. `build` runs `configure_logging()` = `logging.basicConfig(force=True)`, which binds a
ROOT `StreamHandler` to that test's `CaptureIO` stderr; the stream is closed at teardown and the handler stays on the root
logger. The next test to log a record meets a handler that raises on a closed stream and `Handler.handleError` prints the
traceback with its chained exception. In
`tests/test_the_quote_reader_leaked_its_key_and_redialled_a_dead_host.py::test_every_failed_quote_request_wrote_the_data_app_key_to_stdout`
the quote reader logs its already-redacted WARNING from inside an `except` block, and the exception being handled is the
one text the TEST injected its sentinel key into. The test about a key leak fails because of a handler left in another file.

**Reproduced first** (this worktree, base `ac71dd1`, the exact pair in this order):
`pytest <polluter node> <victim node>` -> the victim FAILED with
`AssertionError: the data App Key reached the process's stdout/stderr` and `'APPKEY-SENTINEL-7Q2' is contained here: ...
During handling of the above exception, another exception occurred` in its captured stderr. After the fix the same two
nodes in the same order pass.

**The fix, at the root.** `tests/conftest.py`: an AUTOUSE fixture `_a_test_leaves_the_root_logger_as_it_found_it`, built on a
helper `root_logger_restored()` (a context manager, importable so a test can hold it to account). It snapshots the root
logger's handlers, level and `propagate`, and `logging.raiseExceptions`, and puts them back after every test: handlers added
inside are removed and closed, handlers that `force=True` took off come back. pytest's own capture handlers (judged by the
class's module, `_pytest...`, the way `test_webull_stream_probe.py` judges the SDK loggers') are never snapshotted, never
removed and never re-added: pytest attaches and removes them itself at each phase, and putting back the setup phase's
handler at teardown would leave it on the root logger for every later test. The fixture's name sorts before every other
autouse fixture so it is entered first and left last.

**The polluter.** `tests/test_a_configured_endpoint_is_not_a_dialled_endpoint.py::test_a_clean_endpoint_is_dialled_exactly_as_it_was_configured`
leaves the `webull` logger at CRITICAL with `propagate = False` (the reader's `_silence_sdk_logging`; the FINAL-INTEGRATION
verifier's section 12). Added to that file, assertions of existing tests unchanged: an autouse fixture that puts every SDK
logger's level, propagation, `disabled` and non-pytest handlers back after each test, and a witness test defined last
(`test_the_clean_endpoint_test_left_the_webull_logger_silenced_for_every_later_test`) that compares the SDK loggers with
what they were when the file's first test began.

**The restore half of `sdk_loggers_restored()`** in `tests/test_webull_stream_probe.py` (FINAL-DELTA T03 survived): a direct
test, `test_the_sdk_logger_restore_did_not_restore_anything`, enters the helper, changes level, propagation, `disabled`,
removes an SDK handler, adds a handler of a test's and creates a logger inside the block, leaves, and compares.

**The fixture is held to account** by `tests/test_the_root_logger_leaked_between_tests.py` (3 tests): an end-to-end nested
pytest run on a copy of the real `conftest.py` (polluter that does what `build` does; the victim that logs from inside an
`except` block; a second polluter that changes the other knobs; a victim that checks each), run a second time with the
fixture overridden by one that does nothing, where the victims FAIL; and two direct tests of the helper, including that a
pytest handler is never re-added or removed.

## 2. The unbounded loop

`tests/test_drive_next_best.py::test_a_held_contract_on_another_strike_excluded_the_top_candidate` ended in
`while (got := _pick(book, cfg, held=held)) is not None`, which never ends when the held exclusion is reinstated as a defect
(the FINAL-INTEGRATION verifier's H1: one core at 100% for over ten minutes). It is now
`for _ in range(len(book.quotes)):` with a `break` on `None`, and a closing assertion that the ranking is exhausted.
(`book.quotes`, the list the snapshot holds: the snapshot has no `__len__`.)

## 3. `CoolOff.free_at`: three claims, pinned

`tests/test_cooloff_free_at.py` (7 tests, a real `Engine` and a real `Portfolio`, no decision touched; the windows are written
into the config so the arithmetic is the test's own):

* capped at the session's close: a 15:50 profit sale and a 15:00 loss close are both free at 16:00, not 16:05 / 17:00; and the
  cap is the CALENDAR's close, not a constant (Black Friday 2026-11-27, 13:00); the converse (a window ending before the bell keeps
  its own end);
* a contract on both windows is free when the LATER ends, both ways round (loss later; profit later);
* the loss window counts HOURS (`reentry_cooldown_hours`), the profit window MINUTES; both exact.

## 4. The four surviving mutants of the arm recorder

New tests in `tests/test_learn_arms_shadow.py`:

| mutant | test that kills it |
|---|---|
| A04 re-buy cool-off lifted for the arms | `test_an_arm_took_a_contract_the_engine_would_have_refused_for_its_cool_off` (the pure function and the stager) |
| A06 budget-at-the-ask lifted | `test_an_arm_took_a_contract_whose_ask_was_over_the_budget_because_the_offer_was_under_it` |
| A20 stager's session day from the UTC date | `test_the_arm_stager_keyed_the_session_on_the_utc_date` (cycle at 21:34 ET, UTC date is tomorrow) |
| B10 `arm_picks` fire guard removed | `test_arm_picks_looked_at_a_book_on_a_cycle_the_drive_did_not_fire` |

**A06 is equivalent through the real pricing step and observable only through a stub.** The drive offers the WORSE (higher) of
the recorded and the corrected ask (`entry_limit`), so its offered limit is never under the recorded ask and the check on the
offered price (`fits_at_offer`) subsumes the check on the ask (`fits_at_ask`). With `priced=` a function that undercuts the ask
the two checks differ, and the test pins what the stage states: every pick fits the budget at its ASK, and the picks equal the
ones a pricing step that offers the ask itself gives. Said plainly: in production this stage cannot change a pick; the test
holds the stated contract, not an observed decision.

## 5. `unpriced` counts what it claims

`test_the_unpriced_counter_counted_more_than_the_contracts_the_drive_could_not_price` and
`test_the_arm_recorder_counted_unpriced_for_a_batch_it_did_not_record` (arms),
`test_the_rich_unpriced_counter_counted_more_than_the_contracts_it_examined` and
`test_the_rich_recorder_counted_unpriced_for_a_batch_it_did_not_record` (rich-lifted). Pinned semantics, characterised from
the code and the verifier's section 3 observations:

* arms: the pricing step is asked about EXACTLY the contracts that passed every kept stage; `unpriced` + `candidates` equals
  that population; `None`, NaN, +-inf, 0, a negative and a bool are unusable; a pricing step that raises is `unreadable`,
  not `unpriced`; a usable price over the budget is dropped by the budget and is not counted at this layer. (At the app seam the
  pricing closure maps an over-budget offer to `None` itself, so the recorder's stat DOES include it: the verifier's
  observation (b), pinned by the existing `test_an_arm_limit_was_over_the_budget_the_drive_would_have_refused_it_at`,
  unchanged.)
* rich-lifted: the walk stops once `top_n` rows are priced, so contracts after the last row are neither examined nor counted;
  every unusable price and a pricing step that raises are counted; `candidates` stays the whole ranked list.
* both recorders' stats add the batch's count once per recorded batch and nothing when the recorder is switched off.

## Mutation proof (each defect reinstated by a minimal edit, the named tests run, the file restored)

Method: a minimal edit of the file in the worktree, the named test nodes run in one pytest process at `nice 10` (HOME and
`TBOT_CHAIN_RATE_DIR` in scratch), `git checkout -- <file>`, sha256 compared before and after. Every restore matched. The
edit is written as `old -> new`; test names are abbreviated by their first words.

**Test-side (item 1).** Killer = the tests that failed.

| mutant | edit | killed by |
|---|---|---|
| C1 the autouse fixture removed | `with root_logger_restored():\n        yield` -> `yield` | **the pair fails again** (the victim `test_every_failed_quote_request_wrote_the_data_app_key_to_stdout`) and `test_the_root_logger_a_test_configured_reached_the_next_test` |
| C2 added handler left on the root | drop `root.removeHandler(handler)` | the victim of the pair, the end-to-end test, `test_the_restore_did_not_put_back_what_a_test_changed` |
| C3 a handler `force=True` took off is not put back | drop `root.addHandler(handler)` | `test_the_restore_did_not_put_back_what_a_test_changed` |
| C4 level not restored | drop `root.setLevel(level)` | the end-to-end test, `..._did_not_put_back_what_a_test_changed` |
| C5 propagate not restored | drop `root.propagate = propagate` | the same two |
| C6 `raiseExceptions` not restored | drop `logging.raiseExceptions = raise_exceptions` | the same two |
| C7 pytest's own handlers restored too | `_is_pytests_own_handler` returns `False` | `test_the_restore_re_added_a_capture_handler_pytest_had_already_removed` |
| P1 the polluter file's restore does nothing | `for name in _sdk_logger_names():` -> `for name in []:` (teardown) | the witness `test_the_clean_endpoint_test_left_the_webull_logger_silenced_for_every_later_test` |
| T03 `sdk_loggers_restored`: restore loop does nothing | `for name, state in saved.items():` -> `{}.items()` | `test_the_sdk_logger_restore_did_not_restore_anything` |
| T04 level / T05 propagate / T06 `disabled` not restored | drop the one line | the same test, each |
| T07 a handler added inside left on / T08 an SDK handler taken off not put back | the `removeHandler` / `addHandler` made `pass` | the same test, each |
| T09 / T10 a logger created inside keeps its level / stays non-propagating | drop the reset line | the same test, each |

C1 was run twice. The first run's `git checkout -- tests/conftest.py` of an UNCOMMITTED edit restored the committed (base)
file and so removed this group's own conftest edits (its sha256 check reported `false`, which is how it was seen). The edits
were re-applied from the same text and committed before any further mutant ran, and C1 was re-run on the committed file:
KILLED by the same two tests, restore sha256 equal. Every mutant after the first C1 restored to the committed bytes. The same
trap applies to anyone repeating these runs on uncommitted edits.

**Item 2.** H1: `DriveFilter.not_held` returns `True` (`return q.occ_symbol not in self.held` -> `return True`).
`test_a_held_contract_on_another_strike_excluded_the_top_candidate` now **FAILS** (order `[top, top, top, top, top]`), in a
normal test run's time; with the unbounded `while` it never returned.

**Item 3** (`src/tbot/engine.py`, `tests/test_cooloff_free_at.py`):

| mutant | edit | killed by |
|---|---|---|
| R12 `free_at` not capped at the close | `return min(now + dt.timedelta(minutes=max(minutes, 0.0)), session.close)` -> `return now + dt.timedelta(minutes=max(minutes, 0.0))` | `test_the_cool_off_free_at_ran_past_the_closing_bell`, `..._capped_at_a_hard_coded_four_oclock` |
| R13 both windows: the earlier end governs | `prior.free_at >= until` -> `prior.free_at < until` | `test_a_contract_on_both_cool_offs_was_free_when_the_earlier_one_ended`, `..._kept_the_loss_window_when_the_profit_one_ran_longer` |
| R19 loss `free_at` in the wrong unit | `max(window_h - held_h, 0.0) * 60.0` -> `max(window_h - held_h, 0.0)` | five of the seven, among them `test_the_loss_cool_off_free_at_counted_hours_as_minutes` |
| cap at a hard-coded 16:00 | `session.close` -> `now.replace(hour=16, ...)` | `..._capped_at_a_hard_coded_four_oclock` (the 13:00 early close) |
| cap always answers the close | `return session.close` | five of the seven |
| profit window remaining counted /60 | `max(window_m - minutes, 0.0) / 60.0` | five of the seven |
| the loss window always wins when both | `if prior is not None:` | `..._kept_the_loss_window_when_the_profit_one_ran_longer` |

**Items 4 and 5** (`src/tbot/compute/opening_drive.py`, `src/tbot/app.py`, `src/tbot/learning/shadow.py`):

| mutant | edit | killed by |
|---|---|---|
| A04 re-buy cool-off lifted for the arms | drop `and flt.not_cooled_off(q)` | `test_an_arm_took_a_contract_the_engine_would_have_refused_for_its_cool_off` |
| A06 budget at the ask lifted | drop `and flt.fits_at_ask(q)` | `test_an_arm_took_a_contract_whose_ask_was_over_the_budget_because_the_offer_was_under_it`, and the `unpriced` test |
| A20 stager's session day from the UTC date | `day = market_date(result.at)` -> `day = result.at.astimezone(dt.UTC).date()` | `test_the_arm_stager_keyed_the_session_on_the_utc_date` |
| B10 `arm_picks` fire guard removed | delete the first two lines of `arm_picks` (`if not reading.fires or ...: return None`) | `test_arm_picks_looked_at_a_book_on_a_cycle_the_drive_did_not_fire` |
| U1 a contract that failed a kept stage counted `unpriced` | `unpriced += 1` before the kept-stage `continue` | the cool-off test, the arm `unpriced` test |
| U2 a usable price over the budget counted `unpriced` | `unpriced += 1` before the `fits_at_offer` `continue` | the arm `unpriced` test |
| U3 a raising pricing step counted `unpriced` as well | `unpriced += 1` in the `except` | the arm `unpriced` test |
| U4 a bool price accepted | drop `isinstance(price, bool) or` | the arm `unpriced` test |
| U5 a non-finite price not counted | drop `or not math.isfinite(price)` | the arm `unpriced` test |
| U6 a zero price accepted | `price <= 0.0` -> `price < 0.0` | the arm `unpriced` test |
| U7 arm stats counted with the recorder off | the `stats.unpriced +=` moved above the switch | `test_the_arm_recorder_counted_unpriced_for_a_batch_it_did_not_record` |
| V1 zero price accepted (rich) | `price <= 0.0` -> `price < 0.0` | `test_the_rich_unpriced_counter_counted_more_than_the_contracts_it_examined` |
| V2 a raising pricing step not caught (rich) | `except Exception:` -> `except ZeroDivisionError:` | the same |
| V3 the walk does not stop at `top_n` | `len(rows) >= n` -> `len(rows) >= n + 3` | the same |
| V4 `candidates` = rows, not the ranked list | `candidates=len(ranked)` -> `candidates=len(rows)` | the same |
| V5 rich stats counted with the recorder off | the `stats.unpriced +=` moved above the switch | `test_the_rich_recorder_counted_unpriced_for_a_batch_it_did_not_record` |
| V6 a priced contract counted unpriced as well | `unpriced += 1` before `rows.append(` | the rich `unpriced` test |

**0 decorative tests among those added** by this method: each of the 20 new tests (and the strengthened loop) failed under at
least one reinstated defect. Survivors of this group's own mutants: none. **Not mutated:** the two end-to-end checks'
parametrisation (the "overridden fixture" run inside `test_the_root_logger_a_test_configured_reached_the_next_test` is
itself the mutation of the fixture), and `ArmStats` / `RichLiftedStats` fields other than `unpriced`.

## Existing tests edited (each only made stricter)

* `tests/test_drive_next_best.py::test_a_held_contract_on_another_strike_excluded_the_top_candidate`: the open-ended `while`
  became a loop bounded by the book's size, plus one closing assertion (`_pick(...) is None` once the ranking is exhausted).
  The asserted order is unchanged.
* `tests/test_a_configured_endpoint_is_not_a_dialled_endpoint.py`: an autouse fixture and a module-scoped fixture ADDED, a
  witness test ADDED at the end. No existing assertion changed.
* `tests/test_webull_stream_probe.py`: one test ADDED before `test_a_debug_variable_made_the_sdk_print_the_headers`.
* `tests/conftest.py`: `contextlib` and `logging` imported; one helper and one autouse fixture ADDED at the end.

## Not claimed

* That the full suite passes in the gate's order: the gate runs it. What was run is in `HANDOFF-REPORT.md`.
* That no other test pollutes the root logger or the SDK loggers: the root logger is now put back after EVERY test, but the
  SDK loggers (`webull*`) are restored only in the files that carry their own fixture (the quote-reader file, the stream-probe
  file, and now the polluter's). Another file that builds the reader or the broker still leaves `webull` silenced, and
  nothing here finds it.
* That a record logged from inside an `except` block cannot print a chained exception in PRODUCTION: that is the verifier's
  latent gap B (`logging.raiseExceptions = False` in `configure_logging()`), a `src` change, not made here.
* Anything about trading.
