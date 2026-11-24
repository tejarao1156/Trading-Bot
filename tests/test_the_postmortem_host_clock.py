"""The post-mortem judged a book row against a fill stamp from ANOTHER clock (HOST-CLOCK, 24 Nov 2026).

On 23 Nov 2026 the host clock ran about 7.9 s FAST (sntp, 17:05 ET). The fill stamp is the vendor's
clock (``broker/webull.py`` ``_filled_at``, field ``filled_time_at``); two of a book row's three stamps
(``snapshot_ts`` and ``ingest_ts``) are the HOST's clock. ``usable_at`` compared all three with the
fill stamp, so the row the bot priced the order from (ingested 2 to 7 s BEFORE the send, on the host's
scale) looked "later than the fill" and was refused. Three of the four closed lots of that day came out
``unavailable`` for a reason that was the clock and not the market (day review 23 Nov, G7 and R2;
research brief ``docs/audit/research/postmortem-fast-host-clock-2026-11-24.md``).

The rule now: each stamp is compared with a stamp of its OWN clock. The host stamps of the row against
the order's host SEND time (``order_events`` payload ``timing.sent_at``); the vendor quote stamp against
the vendor fill stamp; a host stamp against a vendor stamp NEVER. Every test below is named after a way
this goes wrong, and each fails when the defect it names is put back.

The numbers are the shape of 23 Nov, not an invention: the cycle's own row was ingested 1.5 s (entry) and
4.6 s (exit) after the vendor fill stamp and 4.6 s and 1.1 s before the send; the send was 5.4 to 7.1 s
after the fill stamp on the host's scale.
"""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.learning import postmortem as pm
from tests.postmortem_support import baseline, book_row, when

SEC = dt.timedelta(seconds=1)


def _at(fill_at: dt.datetime, seconds: float) -> dt.datetime:
    return fill_at + dt.timedelta(seconds=seconds)


def _stamps(fill_at, *, ingest_after: float, quote_before: float = 7.4, snapshot_before: float = 1.5):
    """A book row's stamps around one fill. ``ingest_after`` is the HOST ingest stamp minus the VENDOR
    fill stamp: positive on a host clock that runs fast, which is the 23 Nov shape."""
    return {"snapshot_ts": _at(fill_at, -snapshot_before).isoformat(),
            "quoted_at": _at(fill_at, -quote_before).isoformat(),
            "ingest_ts": _at(fill_at, ingest_after).isoformat()}


def fast_host_case(*, entry_ingest_after=1.5, exit_ingest_after=4.6):
    """Trade #1 with its rows moved to the 23 Nov shape. Returns (case, entry fill stamp, exit fill stamp)."""
    case = baseline()
    entry_at, exit_at = when(case["entry_fill"]["at"]), when(case["exit_fill"]["at"])
    case["entry_row"].update(_stamps(entry_at, ingest_after=entry_ingest_after))
    case["exit_row"].update(_stamps(exit_at, ingest_after=exit_ingest_after))
    return case, entry_at, exit_at


def explain_case(case, *, entry_sent_after=None, exit_sent_after=None, **kw):
    """``explain`` with the order's host send time ``..._sent_after`` seconds after each fill stamp."""
    entry_at, exit_at = when(case["entry_fill"]["at"]), when(case["exit_fill"]["at"])
    entry = pm.Fill(case["entry_fill"]["price"], case["entry_fill"]["fees"], entry_at,
                    host_sent_at=None if entry_sent_after is None else _at(entry_at, entry_sent_after))
    exit_ = pm.Fill(case["exit_fill"]["price"], case["exit_fill"]["fees"], exit_at,
                    host_sent_at=None if exit_sent_after is None else _at(exit_at, exit_sent_after))
    return pm.explain(quantity=case.get("quantity", 1), entry=entry, exit=exit_,
                      e=book_row(case["entry_row"]), x=book_row(case["exit_row"]), **kw)


# ------------------------------------------------------------ the 23 Nov defect
def test_a_fast_host_clock_refused_the_book_row_the_order_was_priced_from():
    """The row was ingested 4.6 s before the send and 1.5 s after the VENDOR fill stamp. With the send
    time it is the row the order was priced from; without it (the old rule) it is 'later than the fill'."""
    case, entry_at, _ = fast_host_case()
    row = book_row(case["entry_row"])
    sent = _at(entry_at, 6.1)

    assert (sent - row.ingest_ts).total_seconds() == pytest.approx(4.6)    # ingested before the send
    assert (row.ingest_ts - entry_at).total_seconds() == pytest.approx(1.5)  # and after the fill stamp
    assert pm.usable_at(row, entry_at, sent) is True, "the row the order was priced from was refused"
    assert pm.usable_at(row, entry_at) is False, "no send time: the old rule, unchanged"
    assert pm.pick_snapshot([row], row.occ_symbol, entry_at, sent) is row
    assert pm.pick_snapshot([row], row.occ_symbol, entry_at) is None


def test_the_four_lot_shape_of_23_nov_was_unavailable_for_the_clock_alone():
    """The same trip, explained twice on the same book: once with the send times (complete, the legs
    add to the ledger to the cent) and once the old way (unavailable)."""
    case, _, _ = fast_host_case()

    old = explain_case(case)
    new = explain_case(case, entry_sent_after=6.1, exit_sent_after=5.7)

    assert old.status == pm.UNAVAILABLE and "later than the entry fill" in old.why[0], old.why
    assert new.status == pm.COMPLETE, new.why
    assert new.identity_error == pytest.approx(0.0, abs=1e-9)
    assert new.net == pytest.approx(old.net) and new.gross == pytest.approx(old.gross)


# ------------------------------------------------------------ the fence is not lowered
def test_a_row_ingested_after_the_order_was_sent_priced_the_fill():
    """Look-ahead. The send time is the earliest host instant the fill can have, so a row ingested a
    tenth of a second after it was not in the bot's hands when it sent the order: refused, even when
    its vendor quote stamp precedes the fill by a minute."""
    case, entry_at, _ = fast_host_case()
    sent_after = 6.1
    sent = _at(entry_at, sent_after)
    row = book_row(case["entry_row"])
    on_the_line = book_row({**case["entry_row"], "ingest_ts": sent.isoformat()})
    just_after = book_row({**case["entry_row"], "ingest_ts": (sent + SEC / 10).isoformat()})
    snapshot_after = book_row({**case["entry_row"], "snapshot_ts": (sent + SEC / 10).isoformat()})
    unknown_ingest = book_row({**case["entry_row"], "ingest_ts": None})

    assert pm.usable_at(row, entry_at, sent) is True
    assert pm.usable_at(on_the_line, entry_at, sent) is True, "'at or before the send' is inclusive"
    assert pm.usable_at(just_after, entry_at, sent) is False, "a row ingested after the send priced the fill"
    assert pm.usable_at(snapshot_after, entry_at, sent) is False, "a snapshot taken after the send priced the fill"
    assert pm.usable_at(unknown_ingest, entry_at, sent) is True, "no ingest stamp passes, as before"

    out = explain_case({**case, "entry_row": {**case["entry_row"], "ingest_ts": (sent + SEC / 10).isoformat()}},
                       entry_sent_after=sent_after, exit_sent_after=5.7)
    assert out.status == pm.UNAVAILABLE and "after the entry order was sent" in out.why[0], out.why


def test_a_quote_the_vendor_stamped_after_the_fill_priced_it_because_the_host_clock_said_early():
    """``quoted_at`` is the only fence on the quote itself and it needs no host clock: a quote the
    vendor stamped after the vendor's fill is refused WHATEVER the send time says, even a send time
    an hour away."""
    case, entry_at, _ = fast_host_case()
    # the host stamps are early (before every send time below); only the vendor quote stamp is late
    late_quote = book_row({**case["entry_row"], "quoted_at": _at(entry_at, 0.001).isoformat(),
                           "snapshot_ts": _at(entry_at, -3.0).isoformat(),
                           "ingest_ts": _at(entry_at, -1.0).isoformat()})

    for sent_after in (0.0, 6.1, 3_600.0):
        assert pm.usable_at(late_quote, entry_at, _at(entry_at, sent_after)) is False, sent_after
    case["entry_row"]["quoted_at"] = _at(entry_at, 0.001).isoformat()
    out = explain_case(case, entry_sent_after=6.1, exit_sent_after=5.7)
    assert out.status == pm.UNAVAILABLE and "quote is stamped after the entry fill" in out.why[0], out.why
    on_the_line = book_row({**case["entry_row"], "quoted_at": entry_at.isoformat()})
    assert pm.usable_at(on_the_line, entry_at, _at(entry_at, 6.1)) is True


def test_the_picker_accepted_a_row_that_explain_refused_again():
    """``explain`` asks ``usable_at`` a SECOND time (the entry and the exit row). A fix in the picker
    alone passes the row on, and the second call refuses it as 'later than the fill'."""
    case, entry_at, exit_at = fast_host_case()
    e, x = book_row(case["entry_row"]), book_row(case["exit_row"])
    entry_sent, exit_sent = _at(entry_at, 6.1), _at(exit_at, 5.7)
    assert pm.pick_snapshot([e], e.occ_symbol, entry_at, entry_sent) is e
    assert pm.pick_snapshot([x], x.occ_symbol, exit_at, exit_sent) is x

    out = explain_case(case, entry_sent_after=6.1, exit_sent_after=5.7)
    assert out.status != pm.UNAVAILABLE, out.why
    # one side with a send time and the other without: the side without one is judged by the old rule
    # and refused (both rows were ingested after their VENDOR fill stamps, the 23 Nov shape)
    only_entry = explain_case(case, entry_sent_after=6.1)
    only_exit = explain_case(case, exit_sent_after=5.7)
    assert only_entry.status == pm.UNAVAILABLE and "exit row is later than the exit fill" in only_entry.why[0]
    assert only_exit.status == pm.UNAVAILABLE and "entry row is later than the entry fill" in only_exit.why[0]


def test_a_slow_host_clock_let_a_later_row_price_the_fill():
    """The old rule also fails the OTHER way. A host 8 s SLOW stamps a row that was ingested 3 s AFTER
    the vendor's fill as 5 s BEFORE it, so ``ingest_ts <= fill`` admitted a row from the future. The
    send time (host, also 8 s slow) fences it, because the row's host stamp is after the send's."""
    case, entry_at, _ = fast_host_case()
    slow = -8.0                       # host stamp minus vendor stamp for the SAME instant
    sent = _at(entry_at, 1.0 + slow)  # sent 1 s before the fill (vendor), stamped 8 s lower
    row = book_row({**case["entry_row"],
                    "snapshot_ts": _at(entry_at, 1.0 + slow).isoformat(),   # taken at the send, host stamp
                    "ingest_ts": _at(entry_at, 3.0 + slow).isoformat()})    # ingested 3 s AFTER the fill

    assert row.ingest_ts < entry_at, "the premise: the host stamp reads earlier than the fill"
    assert pm.usable_at(row, entry_at) is True, "the old rule admitted a row ingested after the fill"
    assert pm.usable_at(row, entry_at, sent) is False, "the send time must refuse it"


# ------------------------------------------------------------ the second clock is never mixed in
def test_the_gap_ceiling_was_measured_across_two_clocks():
    """The 120 s ceiling and the entry/exit gaps are vendor against vendor (``quoted_at`` and the vendor
    fill stamp). A send time 30 s from the fill must not move them, and a quote 130 s before the fill
    is over the ceiling however fresh the row was when the order went out."""
    case, entry_at, _ = fast_host_case()
    plain = explain_case(case, entry_sent_after=6.1, exit_sent_after=5.7)
    far = explain_case(case, entry_sent_after=30.0, exit_sent_after=30.0)

    assert plain.entry_gap_s == pytest.approx(7.4) and plain.exit_gap_s == pytest.approx(7.4)
    assert (far.entry_gap_s, far.exit_gap_s) == (plain.entry_gap_s, plain.exit_gap_s)

    case["entry_row"]["quoted_at"] = _at(entry_at, -130.0).isoformat()
    case["entry_row"]["snapshot_ts"] = _at(entry_at, -129.0).isoformat()
    case["entry_row"]["ingest_ts"] = _at(entry_at, -128.0).isoformat()
    old = explain_case(case, entry_sent_after=6.1, exit_sent_after=5.7)
    assert old.status == pm.UNAVAILABLE and "over the 120s ceiling" in old.why[0], old.why
    assert "130s before the fill" in old.why[0]


def test_a_host_stamp_was_compared_with_a_vendor_stamp_when_a_send_time_was_given():
    """With a send time the row's HOST stamps are not compared with the fill stamp at all: a row whose
    ingest and snapshot stamps are a minute after the vendor fill is usable if the send time is later
    still (a host clock a minute fast)."""
    case, entry_at, _ = fast_host_case()
    row = book_row({**case["entry_row"], "snapshot_ts": _at(entry_at, 60.0).isoformat(),
                    "ingest_ts": _at(entry_at, 61.0).isoformat()})
    sent = _at(entry_at, 65.0)

    assert pm.usable_at(row, entry_at, sent) is True
    assert pm.usable_at(row, entry_at, _at(entry_at, 60.5)) is False


# ------------------------------------------------------------ the old rule is still the default
def test_the_old_rule_changed_for_a_caller_with_no_send_time():
    """No send time (the simulator, a discovered order, every caller before this change): the old
    body, to the byte. ``tests/test_a_trade_was_explained_from_a_book_that_did_not_exist_yet.py`` is
    the full guard; this pins the new default arguments."""
    case = baseline()
    row = book_row(case["exit_row"])
    fill_at = when(case["exit_fill"]["at"])

    assert pm.Fill(1.0, 0.0, fill_at).host_sent_at is None
    assert pm.usable_at(row, fill_at) is pm.usable_at(row, fill_at, None) is True
    for stamp in ("snapshot_ts", "quoted_at", "ingest_ts"):
        late = book_row({**case["exit_row"], stamp: (fill_at + SEC).isoformat()})
        assert pm.usable_at(late, fill_at) is False, stamp
        assert pm.pick_snapshot([late], late.occ_symbol, fill_at) is None, stamp


def test_the_rollback_constant_did_not_restore_the_old_rule(monkeypatch):
    """``USE_HOST_SEND_TIME`` False is the one-edit rollback: a send time that is handed in is ignored
    and the old rule runs, in the picker and in ``explain`` alike."""
    assert pm.USE_HOST_SEND_TIME is True
    case, entry_at, _ = fast_host_case()
    row = book_row(case["entry_row"])
    sent = _at(entry_at, 6.1)
    assert pm.usable_at(row, entry_at, sent) is True

    monkeypatch.setattr(pm, "USE_HOST_SEND_TIME", False)

    assert pm.usable_at(row, entry_at, sent) is False
    assert pm.pick_snapshot([row], row.occ_symbol, entry_at, sent) is None
    out = explain_case(case, entry_sent_after=6.1, exit_sent_after=5.7)
    assert out.status == pm.UNAVAILABLE and "later than the entry fill" in out.why[0], out.why


def test_a_naive_send_time_was_compared_with_an_aware_stamp():
    """A naive datetime is an error, not a default-to-UTC (CLAUDE.md section 1): the pure module raises
    ``ValueError`` as it does for every other stamp, rather than guess a zone."""
    case, entry_at, _ = fast_host_case()
    row = book_row(case["entry_row"])

    with pytest.raises(ValueError, match="host_sent_at is a naive datetime"):
        pm.usable_at(row, entry_at, dt.datetime(2026, 11, 23, 9, 40))


def test_a_row_ingested_after_the_send_was_picked_over_the_one_before_it():
    """The picker still takes the LATEST usable row; the send time only removes rows. The cycle's own row
    (ingested before the send) wins over the cycle before it, and the next minute's row (ingested after
    the send, quote stamped before the fill by a lagging vendor clock) is not taken over either."""
    case, entry_at, _ = fast_host_case()
    sent = _at(entry_at, 6.1)
    previous = book_row({**case["entry_row"], **_stamps(_at(entry_at, -60.0), ingest_after=1.5)})
    own = book_row(case["entry_row"])
    next_minute = book_row({**case["entry_row"], "snapshot_ts": _at(entry_at, 7.0).isoformat(),
                            "ingest_ts": _at(entry_at, 9.0).isoformat()})
    occ = own.occ_symbol

    assert pm.pick_snapshot([previous, own, next_minute], occ, entry_at, sent) is own
    assert pm.pick_snapshot([previous, next_minute], occ, entry_at, sent) is previous
    assert pm.pick_snapshot([next_minute], occ, entry_at, sent) is None
