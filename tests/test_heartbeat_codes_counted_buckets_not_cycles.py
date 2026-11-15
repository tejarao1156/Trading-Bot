"""A risk-rule code that refuses on more than one cycle in a bucket.

``_Bucket.codes`` was a ``set[str]``: :meth:`_Bucket.add` did
``self.codes.update(beat.codes)``, so a code seen on cycle 1 and again on
cycle 2 of the same five-minute bucket collapsed to one membership. Every
other count on the row -- ``cycles``, ``outcomes``, ``why`` -- is a per-cycle
``Counter``, incremented once per :meth:`_Bucket.add` call. Only ``codes``
silently changed units, from "how many cycles hit this code" to "did this
code appear in the bucket at all", while sitting on the same row next to
counts that mean something different.

Measured (this test, before the fix): a book refused by the same risk code on
5 of 5 cycles in one bucket wrote ``outcomes: {"refused": 5}`` beside
``codes: ["budget_exceeded"]`` -- 5 next to what reads as 1. :func:`summarise`
compounds it across buckets: each bucket contributes at most 1 to a code's
total regardless of how many cycles in that bucket hit it, so a code that
fired on every cycle of a whole session is reported as having fired once per
bucket touched, not once per cycle -- exactly the discrepancy this file's own
``why`` counter does not have, because ``why`` is a ``Counter`` already.
"""
import datetime as dt

from tbot.shadow_learning.research.lab_heartbeat import BookBeat, Heartbeat, summarise

T0 = dt.datetime(2026, 9, 8, 14, 30, 5, tzinfo=dt.UTC)  # inside one 5-minute bucket


def _refused(codes: tuple[str, ...]) -> BookBeat:
    b = BookBeat(book_id="A_short", bar=0.6)
    b.record("refused", "the risk rules refused it: " + ", ".join(codes))
    b.codes = codes
    return b


def test_a_code_refusing_on_every_cycle_of_a_bucket_is_counted_once_per_cycle():
    """The row's ``codes`` count must track ``outcomes['refused']``, not the bucket."""
    hb = Heartbeat()
    for i in range(5):
        hb.record(_refused(("budget_exceeded",)), T0 + dt.timedelta(seconds=20 * i))
    (row,) = hb.flush()

    assert row["outcomes"]["refused"] == 5, "sanity: 5 refusing cycles recorded"
    codes = row["codes"]
    assert isinstance(codes, dict), (
        f"codes must carry a per-code count like outcomes/why, got {codes!r}")
    assert codes.get("budget_exceeded") == 5, (
        f"budget_exceeded refused on 5 cycles in this bucket but the row says "
        f"{codes.get('budget_exceeded')!r}: codes was counted per bucket, not "
        f"per cycle")


def test_summarise_sums_code_counts_across_cycles_not_across_buckets():
    """Two buckets, five refusing cycles each: summarise must total 10, not 2."""
    hb = Heartbeat()
    rows: list[dict] = []
    for i in range(5):
        rows += hb.record(_refused(("budget_exceeded",)), T0 + dt.timedelta(seconds=20 * i))
    for i in range(5):
        rows += hb.record(_refused(("budget_exceeded",)),
                          T0 + dt.timedelta(seconds=300 + 20 * i))
    rows += hb.flush()
    assert len(rows) == 2, "sanity: two closed buckets"

    s = summarise(rows)
    assert s["outcomes"]["refused"] == 10, "sanity: 10 refusing cycles total"
    assert s["codes"]["budget_exceeded"] == 10, (
        f"budget_exceeded refused on 10 cycles across two buckets but summarise "
        f"reports {s['codes']['budget_exceeded']!r}: each bucket contributed at "
        f"most 1 instead of its cycle count")


def test_summarise_still_reads_legacy_list_shaped_codes_rows():
    """Rows already on disk from before the fix carry ``codes`` as a list.

    Idempotent, append-only journal: those rows are never rewritten. summarise
    must not crash on them, and must count each legacy row's contribution the
    same way it always did (one per code named), because that is all the old
    row states.
    """
    legacy_row = {
        "event": "beat", "book": "A_short", "bucket": "20260908T1430",
        "cycles": 5, "outcomes": {"refused": 5}, "why": {}, "codes": ["budget_exceeded"],
    }
    s = summarise([legacy_row])
    assert s["codes"]["budget_exceeded"] == 1
