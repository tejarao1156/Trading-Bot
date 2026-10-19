"""The per-contract option book: written, read back, and actually called.

Every test here is named after something that either went wrong in this
repository before or is the specific way this feature would go wrong quietly.
The two that matter most are at the bottom:
``test_the_recorder_is_called_from_the_cycle_not_merely_built`` and
``test_parquet_dir_has_a_writer_now``, because a component that is built,
tested and never called is not a feature -- and ``parquet_dir`` spent the whole
life of this project being derived, stored, handed to the system and read by
nobody.
"""
from __future__ import annotations

import ast
import dataclasses
import datetime as dt
import pathlib
from typing import ClassVar

import pyarrow.parquet as pq
import pytest

import tbot.app as app_mod
from tbot.data.chain import ChainSnapshot, OptionQuote
from tbot.storage.option_book import (
    DEFAULT_MAX_ABS_DELTA,
    DEFAULT_MAX_DTE,
    DEFAULT_MIN_ABS_DELTA,
    DIR_NAME,
    OptionBookRecorder,
    band_rows,
    inventory,
    load_option_book,
)

ASOF = dt.date(2026, 9, 3)


@pytest.fixture
def recorder(tmp_path) -> OptionBookRecorder:
    return OptionBookRecorder(root=tmp_path, compact_every=1000)


def _quote(**over) -> OptionQuote:
    base = dict(
        occ_symbol="TSLA260918C00370000", root="TSLA",
        expiry=dt.date(2026, 9, 18), right="C", strike=370.0,
        bid=8.20, ask=8.40, bid_size=12.0, ask_size=7.0, last=8.31,
        volume=1234.0, open_interest=5678.0,
        iv=0.4231, delta=0.5312, gamma=0.0123, theta=-0.2711, vega=0.3344)
    base.update(over)
    return OptionQuote(**base)


def _snap(quotes, **over) -> ChainSnapshot:
    base = dict(
        source="cboe_delayed",
        snapshot_ts=dt.datetime(2026, 9, 3, 13, 48, 11, tzinfo=dt.UTC),
        ingest_ts=dt.datetime(2026, 9, 3, 13, 50, 0, tzinfo=dt.UTC),
        spot=372.805, quotes=list(quotes), publisher_stamped=False,
        assumed_delay_s=900.0, underlying_last=372.805,
        underlying_realtime=False, greeks_source="vendor")
    base.update(over)
    return ChainSnapshot(**base)


# --------------------------------------------------------------- the round trip
def test_write_then_read_returns_every_value_unchanged(recorder, tmp_path):
    """The whole point: a value written is the value a study reads back.

    Floats are compared exactly, not approximately. They are stored as float64
    and read back as float64, so a tolerance here would be hiding a lossy
    encoding rather than accommodating one -- and a backtest that prices off a
    bid which is a cent away from the bid the vendor sent is a backtest of a
    market that did not happen.
    """
    q = _quote()
    snap = _snap([q])
    assert recorder.record(snap, ASOF) == 1

    frame = load_option_book(tmp_path)
    assert len(frame) == 1
    row = frame.iloc[0]

    assert row["occ_symbol"] == q.occ_symbol
    assert row["root"] == "TSLA"
    assert row["right"] == "C"
    assert row["strike"] == 370.0
    assert row["expiry"] == dt.date(2026, 9, 18)
    assert row["dte"] == 15
    assert row["bid"] == 8.20
    assert row["ask"] == 8.40
    assert row["bid_size"] == 12.0
    assert row["ask_size"] == 7.0
    assert row["mid"] == pytest.approx(8.30)
    assert row["last"] == 8.31
    assert row["volume"] == 1234.0
    assert bool(row["volume_known"]) is True
    assert row["open_interest"] == 5678.0
    assert bool(row["open_interest_known"]) is True
    assert row["iv"] == 0.4231
    assert row["delta"] == 0.5312
    assert row["gamma"] == 0.0123
    assert row["theta"] == -0.2711
    assert row["vega"] == 0.3344
    assert bool(row["vega_known"]) is True
    assert row["spot"] == 372.805
    assert row["source"] == "cboe_delayed"
    assert row["market_date"] == ASOF
    assert row["snapshot_ts"].to_pydatetime() == snap.snapshot_ts
    assert row["ingest_ts"].to_pydatetime() == snap.ingest_ts


def test_the_recorded_band_is_the_one_the_real_book_produces(snapshot):
    """Measured on the captured Cboe book rather than asserted from memory.

    602 of 4,720 contracts at the default band, which is the number the module
    docstring's size table is computed from. If the band or the fixture moves,
    this fails rather than letting a documented measurement quietly become a
    recalled one.
    """
    rows = band_rows(snapshot, ASOF)
    assert len(rows) == 602
    assert len(snapshot.quotes) == 4720
    for row in rows:
        assert DEFAULT_MIN_ABS_DELTA <= abs(row["delta"]) <= DEFAULT_MAX_ABS_DELTA
        assert 0 <= row["dte"] <= DEFAULT_MAX_DTE


def test_a_real_book_round_trips_through_parquet(recorder, tmp_path, snapshot):
    """The fixture is a real vendor response, not a hand-built quote."""
    written = recorder.record(snapshot, ASOF)
    assert written == 602
    frame = load_option_book(tmp_path, ASOF, ASOF)
    assert len(frame) == 602
    assert set(frame["source"]) == {"cboe_delayed"}
    assert frame["delta"].abs().max() <= DEFAULT_MAX_ABS_DELTA
    # Every one of them had a two-sided market, so none may come back NULL.
    assert frame["mid"].notna().all()


# ------------------------------------------------------------------ idempotency
def test_recording_the_same_cycle_twice_does_not_duplicate_a_row(
        recorder, tmp_path, snapshot):
    """(snapshot_key, occ_symbol) is the natural key and re-running honours it.

    The failure this guards is the one `chain_summary` already had: 22 pairs of
    rows written inside one 60-second cycle because the key was `now()` at
    microsecond precision. Here the key names the file, so the second write is
    the same file.
    """
    recorder.record(snapshot, ASOF)
    recorder.record(snapshot, ASOF)
    recorder.record(snapshot, ASOF)

    files = list((tmp_path / DIR_NAME / f"date={ASOF.isoformat()}").glob("*.parquet"))
    assert len(files) == 1, "one snapshot is one file, however often it is written"

    frame = load_option_book(tmp_path)
    assert len(frame) == 602
    assert not frame.duplicated(subset=["snapshot_key", "occ_symbol"]).any()


def test_a_restart_mid_session_does_not_duplicate_the_cycle_it_was_writing(
        tmp_path, snapshot):
    """A second process recording the same snapshot writes the same file.

    Nothing is held in memory that a restart needs to restore, which is the
    property being asserted: the key comes from the snapshot, the filename comes
    from the key, and neither consults any per-process state.
    """
    first = OptionBookRecorder(root=tmp_path, compact_every=1000)
    first.record(snapshot, ASOF)
    del first                                   # the process goes away

    second = OptionBookRecorder(root=tmp_path, compact_every=1000)
    second.record(snapshot, ASOF)

    frame = load_option_book(tmp_path)
    assert len(frame) == 602
    assert not frame.duplicated(subset=["snapshot_key", "occ_symbol"]).any()


def test_two_snapshots_of_one_cycle_from_two_sources_are_two_records(
        recorder, tmp_path):
    """Never mix sources inside one snapshot, and never merge two of them.

    The source is part of `snapshot_key` precisely because a Cboe row and a
    Nasdaq row bearing the same second used to collapse into one, losing one of
    two observations. The same must hold on disk.
    """
    q = _quote()
    recorder.record(_snap([q]), ASOF)
    recorder.record(_snap([q], source="nasdaq_chain", greeks_source="solved"), ASOF)
    frame = load_option_book(tmp_path)
    assert len(frame) == 2
    assert set(frame["source"]) == {"cboe_delayed", "nasdaq_chain"}
    assert frame["snapshot_key"].nunique() == 2


def test_a_half_written_file_is_never_given_its_final_name(recorder, tmp_path,
                                                           monkeypatch):
    """A kill mid-write leaves the previous file intact and no partial one.

    Writing straight to the destination is how a reader ends up parsing a
    footer that was never finished. The temporary name plus `os.replace` is the
    guard; this asserts the guard rather than the intention.
    """
    import tbot.storage.option_book as ob

    recorder.record(_snap([_quote()]), ASOF)
    day = tmp_path / DIR_NAME / f"date={ASOF.isoformat()}"
    before = {p.name: p.read_bytes() for p in day.glob("*.parquet")}

    def explode(table, where, **kw):
        pathlib.Path(where).write_bytes(b"PAR1 truncated")
        raise OSError("disk full")

    monkeypatch.setattr(ob.pq, "write_table", explode)
    # A newer quote for the same snapshot, so a successful write would change
    # the bytes of the same file.
    assert recorder.record(_snap([_quote(bid=9.99)]), ASOF) == 0

    after = {p.name: p.read_bytes() for p in day.glob("*.parquet")}
    assert after == before, "the failed write must not have touched the record"
    assert not list(day.glob(".*tmp")), "the temporary file must be cleaned up"
    assert recorder.failures == 1
    assert "OSError" in (recorder.last_error or "")


# ----------------------------------------------------------- never raises, ever
@pytest.mark.parametrize("blow_up", ["band", "write"])
def test_a_parquet_failure_is_recorded_and_the_cycle_continues(
        recorder, monkeypatch, blow_up):
    """A cycle never raises. A failing stage is recorded and the loop goes on."""
    import tbot.storage.option_book as ob

    if blow_up == "band":
        monkeypatch.setattr(ob, "band_rows",
                            lambda *a, **k: (_ for _ in ()).throw(ValueError("boom")))
    else:
        monkeypatch.setattr(ob.pq, "write_table",
                            lambda *a, **k: (_ for _ in ()).throw(OSError("boom")))

    assert recorder.record(_snap([_quote()]), ASOF) == 0
    assert recorder.failures == 1
    assert recorder.last_error


def test_an_unconfigured_destination_is_a_warning_not_an_exception():
    """`parquet_dir` empty must not take the trading loop down with it."""
    rec = OptionBookRecorder(root=pathlib.Path(""))
    assert rec.record(_snap([_quote()]), ASOF) == 0
    assert rec.failures == 0
    assert "no parquet_dir" in (rec.last_error or "")


def test_the_switch_turns_it_off_without_touching_anything_else(tmp_path):
    rec = OptionBookRecorder(root=tmp_path, enabled=False)
    assert rec.record(_snap([_quote()]), ASOF) == 0
    assert not (tmp_path / DIR_NAME).exists()
    assert "off" in rec.describe()


def test_it_is_on_by_default_because_the_data_is_already_paid_for():
    from tbot.config import DEFAULTS, load_config

    assert DEFAULTS["option_book_enabled"] is True
    rec = OptionBookRecorder.from_config(DEFAULTS)
    assert rec.enabled is True
    assert rec.min_abs_delta == DEFAULT_MIN_ABS_DELTA
    assert rec.max_abs_delta == DEFAULT_MAX_ABS_DELTA
    # The module's own default is the 60 days the recorder always kept (and what a prod profile
    # still records); the shipped PAPER configuration records the traded window of 90 plus the same
    # 15 days of margin since FRIDAY-MODE (19 Oct 2026), so it is the configuration's number the
    # recorder built from it must carry, and the two are asserted separately.
    assert DEFAULT_MAX_DTE == 60
    assert rec.max_dte == DEFAULTS["option_book_max_dte"] == 105
    prod = OptionBookRecorder.from_config(load_config(env={"TBOT_PROFILE": "prod"}))
    assert prod.max_dte == DEFAULT_MAX_DTE


def test_the_recorded_band_contains_the_band_the_engine_can_trade():
    """A record that stops where the rules stop cannot question the rules.

    Driven off the configuration rather than off literals, so widening
    `single_leg_delta_max` past the recorded ceiling fails the build instead of
    silently producing a record that cannot explain the trades in it.
    """
    from tbot.config import DEFAULTS

    assert DEFAULTS["option_book_min_abs_delta"] < DEFAULTS["single_leg_delta_min"]
    assert DEFAULTS["option_book_max_abs_delta"] > DEFAULTS["single_leg_delta_max"]
    assert DEFAULTS["option_book_max_dte"] > DEFAULTS["max_dte"]


# --------------------------------------------------------- unknown is not zero
def test_a_source_with_no_sizes_records_null_and_never_zero(recorder, tmp_path):
    """Yahoo publishes no bid/ask sizes. Reading that as zero made every order
    unfillable, and writing it as zero would put that same lie in the record."""
    recorder.record(_snap([_quote(bid_size=None, ask_size=None)]), ASOF)
    frame = load_option_book(tmp_path)
    assert frame["bid_size"].isna().all()
    assert frame["ask_size"].isna().all()


def test_a_one_sided_quote_records_a_null_mid_rather_than_a_phantom_price(
        recorder, tmp_path):
    recorder.record(_snap([_quote(bid=0.0, ask=8.40)]), ASOF)
    frame = load_option_book(tmp_path)
    assert frame["mid"].isna().all()
    assert frame["ask"].iloc[0] == 8.40, "the quote itself is still recorded"


def test_an_unpublished_volume_is_flagged_rather_than_recorded_as_a_measurement(
        recorder, tmp_path):
    """36.8% of quoted Nasdaq rows carry `--` for volume. The zero is the
    conservative substitute; the flag is what says it is ours."""
    recorder.record(_snap([_quote(volume=0.0, volume_known=False,
                                  open_interest=0.0, open_interest_known=False)]),
                    ASOF)
    frame = load_option_book(tmp_path)
    assert bool(frame["volume_known"].iloc[0]) is False
    assert bool(frame["open_interest_known"].iloc[0]) is False


def test_a_vega_nobody_computed_is_not_recorded_as_a_vega(recorder, tmp_path):
    """`nasdaq_chain` and `yahoo_chain` both write vega=0.0 without computing it.

    On disk and a year later that zero is indistinguishable from a vendor's
    zero, which is the "a modelled number must never read as a recorded one"
    rule applied to the one column that had no flag.
    """
    recorder.record(_snap([_quote(vega=0.0, vega_known=False)],
                          source="nasdaq_chain", greeks_source="solved"), ASOF)
    frame = load_option_book(tmp_path)
    assert bool(frame["vega_known"].iloc[0]) is False
    assert frame["greeks_source"].iloc[0] == "solved"


def test_an_age_that_was_measured_records_no_assumed_delay(recorder, tmp_path):
    """An assumption that was not made is not an assumption of zero."""
    stamped = _snap([_quote()], publisher_stamped=True, assumed_delay_s=900.0)
    recorder.record(stamped, ASOF)
    frame = load_option_book(tmp_path)
    assert bool(frame["age_is_measured"].iloc[0]) is True
    assert frame["assumed_delay_s"].isna().all()


def test_an_assumed_age_records_the_assumption_beside_it(recorder, tmp_path):
    recorder.record(_snap([_quote()]), ASOF)          # publisher_stamped=False
    frame = load_option_book(tmp_path)
    assert bool(frame["age_is_measured"].iloc[0]) is False
    assert frame["assumed_delay_s"].iloc[0] == 900.0
    assert frame["data_age_s"].iloc[0] == pytest.approx(1009.0)


def test_a_contract_whose_delta_nobody_solved_is_not_placed_in_a_delta_band(
        recorder, tmp_path):
    """delta == 0.0 is what both local solvers write when the solve failed.

    Treating it as a measurement would file an unpriceable row under "delta near
    zero", which is a claim nobody made.
    """
    rows = band_rows(_snap([_quote(delta=0.0, iv=0.0)]), ASOF)
    assert rows == []


def test_the_rate_the_greeks_were_solved_at_travels_with_the_row(recorder,
                                                                 tmp_path):
    """Pricing back at a different rate moved value by $1.50 a contract --
    four orders of magnitude larger than the rate difference itself."""
    snap = _snap([_quote()], source="nasdaq_chain", greeks_source="solved",
                 solved_rates={dt.date(2026, 9, 18): 0.0381},
                 solved_rate_source="treasury")
    recorder.record(snap, ASOF)
    frame = load_option_book(tmp_path)
    assert frame["solved_rate"].iloc[0] == 0.0381
    assert frame["solved_rate_source"].iloc[0] == "treasury"


def test_a_vendor_book_records_no_solved_rate_at_all(recorder, tmp_path):
    recorder.record(_snap([_quote()]), ASOF)
    frame = load_option_book(tmp_path)
    assert frame["solved_rate"].isna().all()
    assert frame["solved_rate_source"].isna().all()


# ----------------------------------------------------------- the Eastern date
def test_the_partition_is_the_eastern_market_date_never_the_utc_one(recorder,
                                                                    tmp_path):
    """At 21:34 Eastern the UTC date is already tomorrow.

    A snapshot filed under tomorrow is a snapshot no study of today will find,
    and the partition is the only thing a range query looks at.
    """
    from tbot.compute.timeto import market_date

    evening = dt.datetime(2026, 9, 4, 1, 34, tzinfo=dt.UTC)   # 21:34 ET on the 3rd
    asof = market_date(evening)
    assert asof == dt.date(2026, 9, 3) and evening.date() == dt.date(2026, 9, 4)

    recorder.record(_snap([_quote()], snapshot_ts=evening, ingest_ts=evening), asof)
    assert (tmp_path / DIR_NAME / "date=2026-09-03").is_dir()
    assert not (tmp_path / DIR_NAME / "date=2026-09-04").exists()
    assert load_option_book(tmp_path, dt.date(2026, 9, 3),
                            dt.date(2026, 9, 3)).shape[0] == 1


def test_a_date_range_reads_only_the_sessions_asked_for(recorder, tmp_path):
    for day in (dt.date(2026, 9, 1), dt.date(2026, 9, 2), dt.date(2026, 9, 3)):
        ts = dt.datetime.combine(day, dt.time(17, 0), tzinfo=dt.UTC)
        recorder.record(_snap([_quote()], snapshot_ts=ts, ingest_ts=ts), day)

    assert len(load_option_book(tmp_path)) == 3
    assert len(load_option_book(tmp_path, dt.date(2026, 9, 2))) == 2
    assert len(load_option_book(tmp_path, end=dt.date(2026, 9, 1))) == 1
    both = load_option_book(tmp_path, dt.date(2026, 9, 2), dt.date(2026, 9, 2))
    assert len(both) == 1
    assert both["market_date"].iloc[0] == dt.date(2026, 9, 2)


def test_an_empty_store_reads_back_as_an_empty_frame_not_as_an_error(tmp_path):
    """A researcher must not have to branch on None to ask an empty question."""
    frame = load_option_book(tmp_path)
    assert len(frame) == 0
    assert "occ_symbol" in frame.columns and "delta" in frame.columns


# ------------------------------------------------------------------ compaction
def test_compaction_keeps_every_row_and_leaves_one_file(tmp_path, snapshot):
    rec = OptionBookRecorder(root=tmp_path, compact_every=3)
    day = tmp_path / DIR_NAME / f"date={ASOF.isoformat()}"
    for minute in range(3):
        ts = dt.datetime(2026, 9, 3, 13, 48 + minute, 11, tzinfo=dt.UTC)
        rec.record(dataclasses.replace(snapshot, snapshot_ts=ts), ASOF)

    assert list(day.glob("part-*.parquet")) == []
    assert len(list(day.glob("book-*.parquet"))) == 1
    frame = load_option_book(tmp_path)
    assert len(frame) == 602 * 3
    assert frame["snapshot_key"].nunique() == 3
    assert not frame.duplicated(subset=["snapshot_key", "occ_symbol"]).any()


def test_a_crash_between_merging_and_deleting_still_reads_one_row_per_key(
        tmp_path, snapshot):
    """Compaction writes the merged file before it unlinks the parts, on
    purpose, so an interruption loses nothing. The cost is a window in which
    both copies are on disk, and the reader's de-duplication is what closes it.
    """
    rec = OptionBookRecorder(root=tmp_path, compact_every=2)
    day = tmp_path / DIR_NAME / f"date={ASOF.isoformat()}"
    for minute in range(2):
        ts = dt.datetime(2026, 9, 3, 13, 48 + minute, 11, tzinfo=dt.UTC)
        rec.record(dataclasses.replace(snapshot, snapshot_ts=ts), ASOF)
    merged = next(day.glob("book-*.parquet"))

    # Replay the interruption: the parts are back beside the merged file.
    table = pq.read_table(merged)
    for key in sorted(set(table.column("snapshot_key").to_pylist())):
        sub = table.filter(
            [k == key for k in table.column("snapshot_key").to_pylist()])
        from tbot.storage.option_book import _part_name
        pq.write_table(sub, day / _part_name(key))
    assert len(list(day.glob("*.parquet"))) == 3

    frame = load_option_book(tmp_path)
    assert len(frame) == 602 * 2
    assert not frame.duplicated(subset=["snapshot_key", "occ_symbol"]).any()

    # And the next compaction drops the duplicates rather than merging them in.
    rec.flush()
    assert len(list(day.glob("part-*.parquet"))) == 0
    frame = load_option_book(tmp_path)
    assert len(frame) == 602 * 2


def test_an_unreadable_part_is_set_aside_rather_than_wedging_compaction(
        tmp_path, snapshot, caplog):
    rec = OptionBookRecorder(root=tmp_path, compact_every=2)
    day = tmp_path / DIR_NAME / f"date={ASOF.isoformat()}"
    rec.record(snapshot, ASOF)
    (day / "part-corrupt-0000000000.parquet").write_bytes(b"not a parquet file")

    rec.flush()
    assert len(list(day.glob("part-*.parquet"))) == 0
    assert len(list(day.glob("*.corrupt"))) == 1
    assert len(load_option_book(tmp_path)) == 602


def test_flush_merges_the_last_partial_batch_of_a_session(tmp_path, snapshot):
    """Without this the tail of every session stays one file per cycle."""
    rec = OptionBookRecorder(root=tmp_path, compact_every=1000)
    day = tmp_path / DIR_NAME / f"date={ASOF.isoformat()}"
    for minute in range(3):
        ts = dt.datetime(2026, 9, 3, 13, 48 + minute, 11, tzinfo=dt.UTC)
        rec.record(dataclasses.replace(snapshot, snapshot_ts=ts), ASOF)
    assert len(list(day.glob("part-*.parquet"))) == 3

    assert rec.flush() == 3
    assert len(list(day.glob("part-*.parquet"))) == 0
    assert len(load_option_book(tmp_path)) == 602 * 3


def test_flush_on_an_empty_store_is_a_no_op(tmp_path):
    assert OptionBookRecorder(root=tmp_path).flush() == 0


def test_asking_for_a_file_per_cycle_is_not_undone_at_shutdown(tmp_path, snapshot):
    """`compact_every=1` means never merge, on both paths.

    The periodic path read the switch and `flush` did not, so an operator who
    asked for one file per cycle got 390 of them merged behind their back on
    the way out -- the switch working everywhere except the one place nobody
    watches.
    """
    rec = OptionBookRecorder(root=tmp_path, compact_every=1)
    day = tmp_path / DIR_NAME / f"date={ASOF.isoformat()}"
    for minute in range(3):
        ts = dt.datetime(2026, 9, 3, 13, 48 + minute, 11, tzinfo=dt.UTC)
        rec.record(dataclasses.replace(snapshot, snapshot_ts=ts), ASOF)

    assert len(list(day.glob("part-*.parquet"))) == 3
    assert rec.flush() == 0
    assert len(list(day.glob("part-*.parquet"))) == 3
    assert len(list(day.glob("book-*.parquet"))) == 0
    assert len(load_option_book(tmp_path)) == 602 * 3


def test_two_different_snapshot_keys_never_collide_on_one_filename():
    """The sanitiser replaces both `@` and `~`, which are the one character
    that tells a publisher-stamped key from a cycle-bucketed one. Sanitising
    alone would map two genuinely different snapshots onto one file."""
    from tbot.storage.option_book import _part_name

    stamped = "cboe_delayed@2026-09-03T13:48:11+00:00"
    bucketed = "cboe_delayed~2026-09-03T13:48:11+00:00"
    assert _part_name(stamped) != _part_name(bucketed)
    assert _part_name(stamped) == _part_name(stamped)


# -------------------------------------------------------------- provenance
def test_the_real_cboe_book_is_labelled_as_the_vendors_own_greeks(snapshot):
    assert snapshot.greeks_source == "vendor"
    assert all(q.vega_known for q in snapshot.quotes)


def test_the_cboe_book_carries_a_per_contract_last_trade_time(snapshot):
    """4,216 of 4,720 rows are stamped, in Eastern, and they run weeks old.

    Recording `last` with no idea how old it is is what makes a recorded last
    price useless; this is the field that fixes it.
    """
    stamped = [q for q in snapshot.quotes if q.last_trade_at is not None]
    assert len(stamped) == 4216
    for q in stamped[:50]:
        assert q.last_trade_at.tzinfo is not None
    newest = max(q.last_trade_at for q in stamped)
    assert newest == dt.datetime(2026, 9, 3, 13, 33, 11, tzinfo=dt.UTC)


def test_the_last_trade_stamp_survives_the_round_trip(recorder, tmp_path):
    stamp = dt.datetime(2026, 8, 6, 16, 45, 21, tzinfo=dt.UTC)
    recorder.record(_snap([_quote(last_trade_at=stamp)]), ASOF)
    frame = load_option_book(tmp_path)
    assert frame["last_trade_at"].iloc[0].to_pydatetime() == stamp


def test_a_source_that_stamps_no_contract_records_null_not_the_snapshot_time(
        recorder, tmp_path):
    """The snapshot's time dates the quotes; this dates one trade. Filling the
    second from the first would invent a trade that never happened."""
    recorder.record(_snap([_quote()]), ASOF)
    frame = load_option_book(tmp_path)
    assert frame["last_trade_at"].isna().all()


def test_every_chain_parser_states_whose_greeks_it_is_shipping():
    """`None` is the unattributed case and no in-tree parser may leave it.

    Read out of the AST rather than by calling the parsers, because two of the
    three need a payload this test has no business constructing.
    """
    import tbot.data.chain
    import tbot.data.nasdaq_chain
    import tbot.data.webull_chain

    for module in (tbot.data.chain, tbot.data.nasdaq_chain,
                   tbot.data.webull_chain):
        tree = ast.parse(pathlib.Path(module.__file__).read_text())
        declared = {
            node.value.value
            for node in ast.walk(tree)
            if isinstance(node, ast.keyword) and node.arg == "greeks_source"
            and isinstance(node.value, ast.Constant)
        }
        assert declared, (
            f"{module.__name__} builds a ChainSnapshot without saying whose "
            f"greeks are in it; an unattributed row cannot be told from a "
            f"vendor one once it is on disk")


# ------------------------------------------------------- built AND called
def test_the_recorder_is_called_from_the_cycle_not_merely_built():
    """A component that is built, tested and never called is not a feature.

    `_record_history` runs after `engine.tick` returns, which is what puts it
    outside the 15-second ingest deadline that `tick` enforces internally. Both
    halves are asserted: that the call exists, and that it sits after the tick.
    """
    tree = ast.parse(pathlib.Path(app_mod.__file__).read_text())
    cls = next(n for n in ast.walk(tree)
               if isinstance(n, ast.ClassDef) and n.name == "Application")
    names = {n.name for n in cls.body if isinstance(n, ast.FunctionDef)}
    assert "_record_option_book" in names

    record_history = next(n for n in cls.body
                          if isinstance(n, ast.FunctionDef)
                          and n.name == "_record_history")
    called = {n.func.attr for n in ast.walk(record_history)
              if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
    assert "_record_option_book" in called

    run_once = next(n for n in cls.body
                    if isinstance(n, ast.FunctionDef) and n.name == "run_once")
    lines = {}
    for node in ast.walk(run_once):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            lines.setdefault(node.func.attr, node.lineno)
    assert "_record_history" in lines and "tick" in lines
    assert lines["_record_history"] > lines["tick"], (
        "the per-contract write must run after the cycle has decided, so it "
        "can never spend the ingest budget the decision needs")


def test_parquet_dir_has_a_writer_now():
    """It was derived in `load_config` and read by nothing since the first
    commit -- a destination with no writer, which is the same defect as a
    writer with no reader wearing the other hat."""
    src = pathlib.Path(app_mod.__file__).parent
    named = set()
    for path in sorted(src.rglob("*.py")):
        if path.name in ("config.py", "config_table.py"):
            continue
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Constant) and node.value == "parquet_dir":
                named.add(path.name)
    assert "option_book.py" in named or "app.py" in named


def test_a_recorder_with_no_conn_still_records(tmp_path, snapshot):
    """Local disk is the primary store and this store is not sqlite.

    `_record_history` used to return early when `conn` was None, and hanging
    the parquet write off that guard would have switched the whole record off
    on a host with no database -- for a store that does not use one.
    """
    rec = OptionBookRecorder(root=tmp_path, compact_every=1000)
    app = app_mod.Application.__new__(app_mod.Application)
    app.conn = None
    app.mirror = None
    app.option_book = rec

    class _Engine:
        last_snapshot = snapshot

    app.engine = _Engine()
    app._record_history()
    assert len(load_option_book(tmp_path)) == 602


def test_the_status_page_reads_what_the_cycle_wrote(tmp_path, snapshot):
    """The writer's output has to be visible without a Python session."""
    rec = OptionBookRecorder(root=tmp_path, compact_every=1000)
    assert "nothing recorded yet" in inventory(tmp_path).describe()
    rec.record(snapshot, ASOF)
    inv = inventory(tmp_path)
    assert inv.dates == 1 and inv.files == 1 and inv.bytes > 0
    assert inv.first == ASOF and inv.last == ASOF
    assert "1 file(s)" in inv.describe()


def test_the_status_line_is_actually_printed(capsys, tmp_path, snapshot):
    """`inventory` is reached from `_print_status`, not merely importable."""
    rec = OptionBookRecorder(root=tmp_path, compact_every=1000)
    rec.record(snapshot, ASOF)

    from tbot.config import DEFAULTS

    cfg = {**DEFAULTS, "parquet_dir": str(tmp_path), "sqlite_path": "x.sqlite3"}
    app = app_mod.Application.__new__(app_mod.Application)
    app.config = cfg

    class _Portfolio:
        cash = 500.0
        open_positions: ClassVar[list] = []
        closed_positions: ClassVar[list] = []

    class _Engine:
        portfolio = _Portfolio()
        drawdown_halt = None
        consecutive_loss_halt = None

    app.engine = _Engine()
    app_mod._print_status(app)
    out = capsys.readouterr().out
    assert "option book" in out
    assert str(tmp_path) in out


def test_the_flush_runs_on_shutdown(tmp_path):
    """The last partial batch of a session is merged on the way out.

    Asserted on `build`'s wiring rather than by running a whole process: the
    closer list is what `close()` walks, and a flush that is written but not
    listed there is a flush that never runs.
    """
    tree = ast.parse(pathlib.Path(app_mod.__file__).read_text())
    build = next(n for n in ast.walk(tree)
                 if isinstance(n, ast.FunctionDef) and n.name == "build")
    attrs = {f"{n.value.id}.{n.attr}" for n in ast.walk(build)
             if isinstance(n, ast.Attribute) and isinstance(n.value, ast.Name)}
    assert "option_book.flush" in attrs


def test_inventory_never_raises_on_a_tree_it_cannot_read(tmp_path):
    (tmp_path / DIR_NAME).mkdir()
    (tmp_path / DIR_NAME / "date=not-a-date").mkdir()
    inv = inventory(tmp_path)
    assert inv.dates == 0


def test_the_reader_skips_a_file_it_cannot_parse_rather_than_returning_nothing(
        recorder, tmp_path, snapshot):
    """One bad file must not read as "there is no research data"."""
    recorder.record(snapshot, ASOF)
    day = tmp_path / DIR_NAME / f"date={ASOF.isoformat()}"
    (day / "part-broken-0000000000.parquet").write_bytes(b"junk")
    assert len(load_option_book(tmp_path)) == 602


def test_a_column_added_later_does_not_make_every_older_file_unreadable(
        recorder, tmp_path, snapshot):
    """The mistake: widening the schema and silently orphaning the history.

    ``load_option_book`` reads each file and **skips** anything it cannot
    parse, which is right -- one bad file must not read as "there is no
    research data" -- and it is exactly what turns a new column into a silent
    data loss. ``pq.read_table(path, columns=["quoted_at"])`` on a file written
    before that column existed raises ``ArrowInvalid: No match for
    FieldRef.Name(quoted_at)``; the skip swallows it, and a caller asking for
    the new column gets an empty frame and a warning instead of an error.

    Measured on the live store, read-only on 2026-09-19T19:35Z: **every one**
    of its 174 files is 39 columns and none carries ``quoted_at`` -- 2,955
    snapshots and 1,695,664 rows -- while this reader now has 42. Those totals
    grow every cycle and an earlier draft quoted two of them (2,945 and 2,947)
    that disagreed for no better reason than being counted minutes apart; the
    claim that has to hold is the "every one", not the count. Passing
    ``schema=SCHEMA`` is what makes the older 39 read back as 42 with the three
    new ones null.

    Simulated here by writing a file with the columns removed, because the
    suite has no 39-column fixture and will need this guard again the next time
    the schema grows.
    """
    from tbot.storage.option_book import SCHEMA

    recorder.record(snapshot, ASOF)
    day = tmp_path / DIR_NAME / f"date={ASOF.isoformat()}"
    path = next(iter(day.glob("*.parquet")))
    narrowed = pq.read_table(path).drop_columns(
        ["quoted_at", "quote_age_s", "field_sources"])
    assert "quoted_at" not in narrowed.schema.names
    pq.write_table(narrowed, path)

    whole = load_option_book(tmp_path)
    assert len(whole) == 602, "an older file was skipped as unreadable"
    assert "quoted_at" in whole.columns
    assert whole["quoted_at"].isna().all()

    asked = load_option_book(tmp_path, columns=["delta", "quoted_at"])
    assert len(asked) == 602, (
        "asking for the new column emptied the whole history")
    assert set(SCHEMA.names) >= set(asked.columns)


def test_an_overlaid_greek_is_recorded_with_its_own_source_not_the_books(
        recorder, tmp_path):
    """The mistake: a modelled number read back as a recorded one.

    ``greeks_source`` is one label for the whole snapshot. A row whose greeks
    were filled from a second source is not what that label says, and a year
    later the row is the only place that can say so.
    """
    from tbot.data.quote_overlay import Overlay, apply_overlay

    gap = _quote(occ_symbol="TSLA260918C00380000", strike=380.0,
                 iv=0.0, delta=0.0, gamma=0.0, theta=0.0, vega=0.0,
                 vega_known=False, open_interest=0.0, open_interest_known=False)
    snap = _snap([_quote(), gap], greeks_source="solved")
    stamped = snap.ingest_ts - dt.timedelta(minutes=15)
    out, _ = apply_overlay(snap, {gap.occ_symbol: Overlay(
        source="webull_quotes", quoted_at=stamped, bid=gap.bid, ask=gap.ask,
        iv=0.42, delta=0.31, gamma=0.011, theta=-0.25, vega=0.30,
        open_interest=4100.0)})

    recorder.record(out, ASOF)
    frame = load_option_book(tmp_path).set_index("occ_symbol")
    filled = frame.loc["TSLA260918C00380000"]
    recorded = frame.loc["TSLA260918C00370000"]

    assert filled["greeks_source"] == "solved", (
        "the snapshot's own label must survive; the row says what differs")
    assert "delta=webull_quotes" in filled["field_sources"]
    assert "open_interest=webull_quotes" in filled["field_sources"]
    assert filled["quote_age_s"] == pytest.approx(900.0)
    assert filled["delta"] == pytest.approx(0.31)
    assert recorded["field_sources"] is None or \
        recorded["field_sources"] != recorded["field_sources"], \
        "an untouched row claimed a second source"
