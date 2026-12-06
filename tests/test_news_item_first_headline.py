"""DATA-3 (gap hunt of 20 Nov 2026): the ``news_item`` upsert kept the first-seen ``recorded_at`` but rewrote the title and
``published_ts`` of an item the feed re-sent (cnbc 1,090 of 2,520 rows since 1 Oct carry a ``published_ts`` more than ten
minutes after ``recorded_at``; a live blog's row held the title and stamp of 21:23Z while it was first seen at 06:26Z).
So the stored headline was a LATER headline than the row's time said, and any study that reads ``news_item`` by
``recorded_at`` gets a headline that did not exist at that time.

The row now keeps what the item FIRST said beside the latest (``first_title``, ``first_published_ts``) and the first time
a re-read changed it (``title_changed_at``). The latest title and stamp stay in ``title`` and ``published_ts`` exactly as
before, so the reader of the latest (``llm/jev_inputs.py``) is unchanged. A row written before the columns existed has
NULL there: it never knew its first title, and is not handed the current one as if it were (unknown is not zero).

Every test is named after the mistake it prevents."""
from __future__ import annotations

import datetime as dt

import pytest

from tbot.data.news import NewsItem, TimestampKind
from tbot.storage import news_store
from tbot.storage.db import connect, migrate

T0 = dt.datetime(2026, 11, 20, 6, 26, tzinfo=dt.UTC)
LATER = T0 + dt.timedelta(hours=14, minutes=57)
CLOCK = {"now": T0}


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    """The store stamps ``recorded_at`` with the wall clock (``utcnow_iso``); the tests set the clock a write sees."""
    c = connect(tmp_path / "news.sqlite3")
    migrate(c)
    CLOCK["now"] = T0
    monkeypatch.setattr(news_store, "utcnow_iso", lambda: CLOCK["now"].isoformat())
    yield c
    c.close()


def _item(title: str, published: dt.datetime | None, news_id: str = "cnbc:108556026", **kw) -> NewsItem:
    return NewsItem(news_id=news_id, source="cnbc", title=title, published_ts=published, **kw)


def _row(conn, news_id: str = "cnbc:108556026"):
    return conn.execute("SELECT * FROM news_item WHERE news_id = ?", (news_id,)).fetchone()


def _write(conn, item, *, now):
    CLOCK["now"] = now
    assert news_store.record_cycle(conn, [item], [], now=now).ok


def test_a_restamped_item_kept_its_first_headline(conn):
    """The live-blog case: first seen at 06:26Z, re-sent at 21:23Z with another title and stamp."""
    _write(conn, _item("Tesla stock live: Musk speaks", T0), now=T0)
    _write(conn, _item("Tesla stock live: Cybercab update", LATER), now=LATER)
    row = _row(conn)
    assert row["title"] == "Tesla stock live: Cybercab update", "the latest title is still the latest"
    assert row["published_ts"] == LATER.isoformat()
    assert row["first_title"] == "Tesla stock live: Musk speaks", "the headline the bot first saw was overwritten"
    assert row["first_published_ts"] == T0.isoformat()
    assert row["recorded_at"] == T0.isoformat(), "recorded_at is still the first sighting"


def test_a_restamped_item_lost_its_change_time(conn):
    """``title_changed_at`` is the first time a re-read changed the title or the stamp, and a later change does not
    move it (how long the item stayed as first seen is the figure a study wants)."""
    _write(conn, _item("first", T0), now=T0)
    assert _row(conn)["title_changed_at"] is None
    _write(conn, _item("first", T0), now=T0 + dt.timedelta(minutes=1))
    assert _row(conn)["title_changed_at"] is None, "an unchanged re-read was called a change"
    changed_at = T0 + dt.timedelta(minutes=5)
    _write(conn, _item("second", T0), now=changed_at)
    assert _row(conn)["title_changed_at"] == changed_at.isoformat()
    _write(conn, _item("third", T0 + dt.timedelta(hours=1)), now=changed_at + dt.timedelta(minutes=9))
    row = _row(conn)
    assert row["title_changed_at"] == changed_at.isoformat(), "a later change moved the first change time"
    assert row["first_title"] == "first" and row["title"] == "third"


def test_a_stamp_change_with_the_same_title_left_no_change_time(conn):
    _write(conn, _item("same title", T0), now=T0)
    _write(conn, _item("same title", LATER), now=T0 + dt.timedelta(minutes=1))
    row = _row(conn)
    assert row["published_ts"] == LATER.isoformat() and row["first_published_ts"] == T0.isoformat()
    assert row["title_changed_at"] == (T0 + dt.timedelta(minutes=1)).isoformat(), "a re-stamp is a change of the item"
    _write(conn, _item("other", None, news_id="cnbc:2", ts_kind=TimestampKind.SEEN), now=T0)
    _write(conn, _item("changed", None, news_id="cnbc:2", ts_kind=TimestampKind.SEEN), now=T0 + dt.timedelta(minutes=2))
    two = _row(conn, "cnbc:2")
    assert two["title_changed_at"] == (T0 + dt.timedelta(minutes=2)).isoformat()
    assert two["first_title"] == "other" and two["first_published_ts"] is None


def test_a_feed_that_dropped_the_date_was_called_a_restamp(conn):
    """A re-read with no instant keeps the stored one (existing rule) and is not a re-stamp."""
    _write(conn, _item("same", T0), now=T0)
    _write(conn, _item("same", None, ts_kind=TimestampKind.SEEN), now=T0 + dt.timedelta(minutes=1))
    row = _row(conn)
    assert row["published_ts"] == T0.isoformat() and row["title_changed_at"] is None


def test_an_item_first_seen_without_a_stamp_that_later_got_one_was_a_restamp(conn):
    """No stamp at first sight is stored as NULL, never the clock; a stamp that arrives later fills ``published_ts`` and
    is not a change of an instant the item had, so it does not set ``title_changed_at``."""
    _write(conn, _item("undated", None, ts_kind=TimestampKind.SEEN), now=T0)
    _write(conn, _item("undated", LATER), now=T0 + dt.timedelta(minutes=3))
    row = _row(conn)
    assert row["first_published_ts"] is None, "the first sighting carried no stamp"
    assert row["published_ts"] == LATER.isoformat() and row["title_changed_at"] is None


def test_a_row_written_before_the_columns_existed_was_handed_the_current_title_as_its_first(conn):
    """A pre-v23 row has no first title and never knew it: the re-read that changes the title must not invent one."""
    _write(conn, _item("what it said first", T0), now=T0)
    conn.execute("UPDATE news_item SET first_title = NULL, first_published_ts = NULL WHERE news_id = 'cnbc:108556026'")
    _write(conn, _item("what it says now", LATER), now=LATER)
    row = _row(conn)
    assert row["first_title"] is None and row["first_published_ts"] is None
    assert row["title"] == "what it says now" and row["title_changed_at"] == LATER.isoformat()
    # and an unchanged re-read of such a row changes nothing about it
    _write(conn, _item("what it says now", LATER), now=LATER + dt.timedelta(minutes=1))
    assert _row(conn)["first_title"] is None


def test_a_replayed_cycle_set_a_change_time(conn):
    """The same batch written twice (a retry, a restart) is one sighting."""
    item = _item("a headline", T0)
    for _ in range(3):
        _write(conn, item, now=T0)
    row = _row(conn)
    assert row["title_changed_at"] is None and row["first_title"] == "a headline"
    assert conn.execute("SELECT COUNT(*) FROM news_item").fetchone()[0] == 1


def test_the_first_title_followed_a_rewrite_inside_one_batch(conn):
    """Two items with one id in one batch collapse to one row (``by_id`` keeps the last); the first title is that row's
    first sighting, not an earlier member of the batch the writer never stored."""
    CLOCK["now"] = T0
    news_store.record_cycle(conn, [_item("early", T0), _item("late", T0)], [], now=T0)
    row = _row(conn)
    assert row["title"] == "late" and row["first_title"] == "late" and row["title_changed_at"] is None


def test_the_reader_of_the_latest_headline_still_reads_the_latest(conn):
    """``llm/jev_inputs.py`` selects ``i.title`` and ``i.published_ts`` and drops an item recorded or published after its
    ``as_of``: those columns still hold the latest, so its answer is unchanged."""
    _write(conn, _item("first", T0), now=T0)
    _write(conn, _item("latest", LATER), now=LATER)
    title, published = conn.execute("SELECT i.title, i.published_ts FROM news_item i").fetchone()
    assert (title, published) == ("latest", LATER.isoformat())


def test_a_changed_headline_cost_the_cycle_its_news_write(conn):
    """The upsert writes a ~486-row batch every cycle; a change in one row must not fail the batch."""
    items = [_item(f"headline {n}", T0, news_id=f"cnbc:{n}") for n in range(50)]
    CLOCK["now"] = T0
    assert news_store.record_cycle(conn, items, [], now=T0).ok
    changed = [_item(f"headline {n} v2", LATER, news_id=f"cnbc:{n}") for n in range(50)]
    CLOCK["now"] = LATER
    summary = news_store.record_cycle(conn, changed, [], now=LATER)
    assert summary.ok and summary.failed_rows == 0
    assert conn.execute("SELECT COUNT(*) FROM news_item WHERE title_changed_at IS NOT NULL").fetchone()[0] == 50


def test_title_changed_at_was_read_as_a_headline_change(conn):
    """Wave-2 review R9: the column is named for the title but also moves on a stamp-only change (the 1,090 cnbc rows are
    re-stamps). It is "the item was re-sent changed", not "the headline changed": a real headline change is
    ``first_title IS NOT NULL AND first_title != title``. Both readings are pinned here so the difference cannot be lost."""
    _write(conn, _item("same headline", T0), now=T0)
    _write(conn, _item("same headline", LATER), now=T0 + dt.timedelta(minutes=2))
    row = _row(conn)
    assert row["title_changed_at"] is not None and row["first_title"] == row["title"], "a re-stamp, not a retitle"
    _write(conn, _item("another headline", LATER), now=T0 + dt.timedelta(minutes=9))
    row = _row(conn)
    assert row["first_title"] != row["title"], "the way to ask whether the headline itself changed"
    assert row["title_changed_at"] == (T0 + dt.timedelta(minutes=2)).isoformat(), "the first change, a re-stamp"
