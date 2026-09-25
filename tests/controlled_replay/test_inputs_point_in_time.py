"""Point-in-time tests for research/controlled_replay/inputs.py (§8, G1).

Every test here is named after the mistake it guards and is mutation-proven:
the defect it names was reinstated, the test was confirmed to fail, and the
fix restored (see the group's report for the record of each run). Fixtures
are small and built inline -- no live ledger, live log or
~/.trading-bot/replay_captures is ever read here, per the group's charter.
"""

from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

from research.controlled_replay import inputs as m

ET = ZoneInfo("America/New_York")


def _at(hour: int, minute: int, second: int = 0, day: int = 18) -> dt.datetime:
    return dt.datetime(2026, 9, day, hour, minute, second, tzinfo=ET)


# ---------------------------------------------------------------------------
# §3.2 the option book
# ---------------------------------------------------------------------------


def test_a_snapshot_was_served_before_its_ingest_ts():
    """The mistake: visibility stops being gated on the row's own recorded
    `ingest_ts <= at` (e.g. the check is loosened, inverted, or dropped),
    letting a cycle see a key that had not actually been ingested yet."""
    future_row = m.BookRow(
        key="k1",
        source="cboe_delayed",
        ingest_ts=_at(10, 5, 0),
        data_age_s=930.0,
        assumed_delay_s=900.0,
        snapshot_ts=_at(9, 50, 0),
        fields={"spot": 370.0},
    )
    outcome = m.serve_book_at([future_row], _at(10, 0, 0))
    assert outcome.served is None
    assert outcome.reason == "no_visible_key"


def test_a_first_read_was_inferred_from_a_later_read():
    """The mistake: the reader notices two keys carry identical content
    and treats the earlier key's ingest_ts as if it also covered the
    later key ("this must really have been available since the first
    read"). F2 measured that inferring first-reads this way can serve a
    document stamped after the cycle (min -41s) -- pure lookahead. Each
    key's visibility must depend ONLY on that key's own ingest_ts, content
    notwithstanding.
    """
    identical_fields = {"spot": 370.0, "bid": 1.10, "ask": 1.15}
    early_key = m.BookRow(
        key="k-early",
        source="cboe_delayed",
        ingest_ts=_at(9, 0, 0),
        data_age_s=900.0,
        assumed_delay_s=900.0,
        snapshot_ts=_at(8, 45, 0),
        fields=identical_fields,
    )
    later_key_same_content = m.BookRow(
        key="k-late",
        source="cboe_delayed",
        ingest_ts=_at(10, 10, 0),
        data_age_s=900.0,
        assumed_delay_s=900.0,
        snapshot_ts=_at(9, 55, 0),
        fields=identical_fields,
    )
    outcome = m.serve_book_at([early_key, later_key_same_content], _at(10, 5, 0))
    assert outcome.served is not None
    # the not-yet-visible key must never be served, content-identical or not
    assert outcome.served.key == "k-early"
    assert outcome.served.ingest_ts == _at(9, 0, 0)


def test_two_sources_were_blended_into_one_served_snapshot():
    """The mistake: the real F4/§3.2 ambiguity is not one key carrying rows
    from two sources (the real schema makes that impossible: `snapshot_key`
    embeds the source in the key itself, `storage/db.py:259-262`). It is
    two DIFFERENT, each single-source, keys -- one nasdaq_chain, one
    cboe_delayed -- both freshly recorded in the SAME live cycle ("Two RTH
    cycles recorded both sources", F4). Picking either one (by recency,
    list position, or any other tiebreak) instead of refusing the whole
    cycle is exactly the mistake F4 measured, one level up: blending two
    sources into one served DECISION rather than one served row. §3.2's
    rule is explicit: such a cycle is "served none, counted, and excluded
    from V3 and V5" -- never served one of the two arbitrarily.
    """
    nasdaq_key = m.BookRow(
        key="nasdaq_chain@2026-09-18T14:00:05+00:00",
        source="nasdaq_chain",
        ingest_ts=_at(10, 0, 5),
        data_age_s=900.0,
        assumed_delay_s=900.0,
        snapshot_ts=_at(9, 45, 0),
        fields={"volume": 100},
    )
    cboe_key = m.BookRow(
        key="cboe_delayed@2026-09-18T14:00:05+00:00",
        source="cboe_delayed",
        ingest_ts=_at(10, 0, 5),  # same cycle: identical ingest_ts, different key
        data_age_s=930.0,
        assumed_delay_s=900.0,
        snapshot_ts=_at(9, 45, 30),
        fields={"volume": 300},
    )
    clean_older = m.BookRow(
        key="cboe_delayed@2026-09-18T13:30:00+00:00",
        source="cboe_delayed",
        ingest_ts=_at(9, 30, 0),
        data_age_s=900.0,
        assumed_delay_s=900.0,
        snapshot_ts=_at(9, 15, 0),
        fields={"volume": 150},
    )
    outcome = m.serve_book_at([nasdaq_key, cboe_key, clean_older], _at(10, 5, 0))
    assert outcome.served is None
    assert outcome.reason == "two_keys_recorded_in_one_cycle"


def test_a_key_whose_own_rows_disputed_their_source_was_served_anyway():
    """Defensive fallback, kept even though the real schema makes it
    unreachable (see the test above): if rows sharing one literal `key`
    somehow disagree on `source` -- a malformed feed, not anything the
    real recorder can produce -- that key must still be refused, falling
    back to the next-newest single-source key, rather than served with
    one source's rows chosen arbitrarily."""
    malformed_a = m.BookRow(
        key="k-malformed",
        source="nasdaq_chain",
        ingest_ts=_at(10, 0, 5),
        data_age_s=900.0,
        assumed_delay_s=900.0,
        snapshot_ts=_at(9, 45, 0),
        fields={"volume": 100},
    )
    malformed_b = m.BookRow(
        key="k-malformed",
        source="cboe_delayed",
        ingest_ts=_at(10, 0, 6),
        data_age_s=930.0,
        assumed_delay_s=900.0,
        snapshot_ts=_at(9, 45, 30),
        fields={"volume": 300},
    )
    clean_older = m.BookRow(
        key="k-clean",
        source="cboe_delayed",
        ingest_ts=_at(9, 30, 0),
        data_age_s=900.0,
        assumed_delay_s=900.0,
        snapshot_ts=_at(9, 15, 0),
        fields={"volume": 150},
    )
    outcome = m.serve_book_at([malformed_a, malformed_b, clean_older], _at(10, 5, 0))
    assert outcome.served is not None
    assert outcome.served.key == "k-clean"
    assert outcome.served.source == "cboe_delayed"


def test_two_single_source_keys_close_but_not_tied_pick_the_newest():
    """Two distinct single-source keys from different sources that are NOT
    both fresh for this cycle (one is well outside `cycle_tolerance_s` of
    the other) is the ordinary alternating-source case (F4: 161 switches
    across the day), not the two-keys-in-one-cycle ambiguity -- the newer
    one is served normally."""
    older_other_source = m.BookRow(
        key="nasdaq_chain@older",
        source="nasdaq_chain",
        ingest_ts=_at(9, 58, 0),
        data_age_s=900.0,
        assumed_delay_s=900.0,
        snapshot_ts=_at(9, 43, 0),
        fields={"volume": 100},
    )
    newer = m.BookRow(
        key="cboe_delayed@newer",
        source="cboe_delayed",
        ingest_ts=_at(10, 0, 0),
        data_age_s=900.0,
        assumed_delay_s=900.0,
        snapshot_ts=_at(9, 45, 0),
        fields={"volume": 300},
    )
    outcome = m.serve_book_at([older_other_source, newer], _at(10, 5, 0))
    assert outcome.served is not None
    assert outcome.served.key == "cboe_delayed@newer"


def test_the_served_book_lost_its_recorded_data_age():
    """The mistake: the served snapshot recomputes `data_age_s` /
    `assumed_delay_s` / `snapshot_ts` from `at` instead of carrying the
    row's own recorded values through exactly, so R9's `quote_age_for`
    stops seeing the age live actually saw."""
    row = m.BookRow(
        key="k1",
        source="cboe_delayed",
        ingest_ts=_at(10, 0, 0),
        data_age_s=971.0,
        assumed_delay_s=900.0,
        snapshot_ts=_at(9, 44, 0),
        fields={"spot": 370.0},
    )
    outcome = m.serve_book_at([row], _at(10, 30, 0))
    assert outcome.served is not None
    assert outcome.served.data_age_s == 971.0
    assert outcome.served.assumed_delay_s == 900.0
    assert outcome.served.snapshot_ts == _at(9, 44, 0)
    assert outcome.served.ingest_ts == _at(10, 0, 0)


# ---------------------------------------------------------------------------
# §3.3 bars
# ---------------------------------------------------------------------------


def test_a_bar_was_served_before_it_closed():
    """The mistake: the visibility check becomes `start <= at` (or is
    dropped), so the still-forming bar -- whose true high/low/close live
    never actually saw -- is served as if it had already closed."""
    forming = m.Bar(
        start=_at(10, 0, 0), end=_at(10, 5, 0), open=370, high=371, low=369, close=370.5
    )
    closed = m.Bar(start=_at(9, 55, 0), end=_at(10, 0, 0), open=369, high=370, low=368, close=369.5)
    outcome = m.serve_bars_at(_at(10, 2, 0), captured_5d=[closed, forming])
    assert outcome.bars == (closed,)
    assert outcome.tier == "backfilled_same_vendor"


# ---------------------------------------------------------------------------
# §3.4 quote
# ---------------------------------------------------------------------------


def test_the_replay_served_a_quote_fresher_than_live_saw():
    """The mistake: the quote reader serves the newest reading available
    at all, regardless of its own stamp, instead of only readings visible
    at `at` -- handing the deciding code a price live had not printed yet
    (the same lookahead F2 measured for the option book, on spot)."""
    stale = m.SpotReading(at=_at(9, 59, 0), price=370.00)
    future = m.SpotReading(at=_at(10, 1, 0), price=371.50)
    served = m.serve_quote_at([stale, future], _at(10, 0, 0))
    assert served is not None
    assert served.price == 370.00
    assert served.reading_at == _at(9, 59, 0)
    assert served.fetched_at == _at(10, 0, 0)


# ---------------------------------------------------------------------------
# §3.5 news
# ---------------------------------------------------------------------------


def test_a_news_item_was_served_before_it_was_first_seen():
    """The mistake: news is filtered on `recorded_at <= at` instead of
    `recorded_at <= at - cycle_seconds`. `news_item.recorded_at` is
    written AFTER the tick that first saw the item (F8), so the bare
    `<= at` test would show a cycle an item it had not actually
    first-seen by that instant."""
    item = m.NewsItem(item_id="n1", recorded_at=_at(10, 0, 30), published_ts=_at(9, 55, 0))

    too_early = m.serve_news_at([item], _at(10, 1, 0), cycle_seconds=60.0)
    assert too_early == []  # recorded_at (10:00:30) is after at - cycle (10:00:00)

    now_visible = m.serve_news_at([item], _at(10, 1, 31), cycle_seconds=60.0)
    assert now_visible == [item]  # at - cycle (10:00:31) is now >= recorded_at


# ---------------------------------------------------------------------------
# §3.9 operator config
# ---------------------------------------------------------------------------


def test_the_operator_config_differed_between_arms():
    """The mistake: the builder keeps state across calls (a shared mutable
    default argument, a module-level cache keyed by call order) so a key
    set only by ONE session's call leaks into a later, unrelated call --
    and the two arms, which must be handed byte-identical configs for the
    same session, silently start from different ones."""
    changes = [m.ConfigChange(key="TBOT_DRY_RUN", value="false", effective_at=_at(6, 0, 0))]
    settings = [m.SettingsRow(key="max_positions", value=4, updated_at=_at(5, 0, 0))]

    first = m.build_operator_config(
        tbot_key_changes=changes, settings_rows=settings, session_start=_at(9, 30, 0)
    )

    # an unrelated call, for a *different* session, sets a key this
    # session never touches. That key must never leak into this
    # session's own config, in either call order.
    other_changes = [
        m.ConfigChange(key="TBOT_UNRELATED_FLAG", value="true", effective_at=_at(6, 0, 0))
    ]
    m.build_operator_config(
        tbot_key_changes=other_changes, settings_rows=[], session_start=_at(9, 30, 0)
    )

    second = m.build_operator_config(
        tbot_key_changes=changes, settings_rows=settings, session_start=_at(9, 30, 0)
    )
    assert first == second
    assert "TBOT_UNRELATED_FLAG" not in second.env
    assert first.env["TBOT_DRY_RUN"] == "false"


# ---------------------------------------------------------------------------
# §3.10 seed ledger
# ---------------------------------------------------------------------------


def test_the_starting_ledger_carried_an_outcome_resolved_after_the_open():
    """The mistake: a signal_reading/shadow_prediction row's resolution
    fields are seeded as recorded even though they resolved AFTER T0,
    leaking a future outcome into the pre-boot seed -- "lessons are
    point-in-time gated" (CLAUDE.md §5), broken."""
    t0 = _at(9, 30, 0)
    row = m.LedgerRow(
        table="signal_reading",
        at=_at(9, 0, 0),
        fields={
            "id": "sig-1",
            "resolved_at": _at(10, 15, 0),  # resolved AFTER t0
            "resolution": "win",
            "resolution_reason": "target hit",
        },
    )
    seed = m.build_seed_ledger(rows=[row], t0=t0)
    assert len(seed.rows) == 1
    fields = seed.rows[0].fields
    assert fields["resolved_at"] is None
    assert fields["resolution"] is None
    assert fields["resolution_reason"] is None
    assert fields["id"] == "sig-1"  # the row itself is kept, only the outcome is blanked


def test_a_phantom_simulator_fill_was_seeded_as_real():
    """The mistake: a fill booked on the simulator venue during the known
    9/22 wiring fault (F14, F18) is seeded into the starting ledger as if
    it were a real fill, instead of being dropped and counted."""
    t0 = _at(12, 0, 0)
    phantom = m.LedgerRow(
        table="fill",
        at=_at(9, 32, 41),
        fields={"id": "fill-phantom", "venue": "simulator", "qty": 1},
    )
    real = m.LedgerRow(
        table="fill",
        at=_at(9, 40, 0),
        fields={"id": "fill-real", "venue": "webull", "qty": 2},
    )
    seed = m.build_seed_ledger(rows=[phantom, real], t0=t0)
    ids = {row.fields["id"] for row in seed.rows}
    assert "fill-phantom" not in ids
    assert seed.dropped_phantom_fills == 1
    kept = next(row for row in seed.rows if row.fields["id"] == "fill-real")
    assert kept.fields["venue"] == "replay"  # relabelled, never the real venue's name


def test_the_two_arms_started_from_different_books():
    """The mistake: the seed hash is computed AFTER each arm's own column
    projection, so two arms with different schemas but IDENTICAL
    underlying facts report different hashes (a false "different book"),
    or a projection that drops a real difference makes two genuinely
    different seeds hash the same (a false "same book")."""
    t0 = _at(12, 0, 0)
    rows = [
        m.LedgerRow(
            table="fill",
            at=_at(9, 40, 0),
            fields={
                "id": "fill-real",
                "venue": "webull",
                "qty": 2,
                "occ": "TSLA260101C00370000",
            },
        )
    ]
    arm_a_columns = {"fill": ("id", "venue", "qty")}
    arm_b_columns = {"fill": ("id", "venue", "qty", "occ")}

    seed_a = m.build_seed_ledger(rows=rows, t0=t0, arm_columns=arm_a_columns)
    seed_b = m.build_seed_ledger(rows=rows, t0=t0, arm_columns=arm_b_columns)

    # identical underlying facts -> identical hash, regardless of each
    # arm's own column schema
    assert seed_a.seed_hash == seed_b.seed_hash
    assert "occ" not in seed_a.rows[0].fields  # each arm still sees only its own schema
    assert "occ" in seed_b.rows[0].fields

    # a genuinely different book must still be caught
    rows_diff = [
        *rows,
        m.LedgerRow(
            table="fill",
            at=_at(9, 41, 0),
            fields={"id": "fill-real-2", "venue": "webull", "qty": 1},
        ),
    ]
    seed_c = m.build_seed_ledger(rows=rows_diff, t0=t0, arm_columns=arm_a_columns)
    assert seed_c.seed_hash != seed_a.seed_hash
