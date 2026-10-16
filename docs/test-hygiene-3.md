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

RESULTS_PLACEHOLDER
