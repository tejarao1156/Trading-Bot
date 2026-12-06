"""StockTwits was polled with no standing to poll it (F-SW1, LF-2, 20 Nov 2026).

CLAUDE.md section 8: "Sources that prohibit automated access are disabled by
default with the reason stated in code." StockTwits' terms bar scraping and
data-mining by automated means unless it authorises that in writing or through an
approved API (`docs/research/data-to-add-for-prediction-2026-11-19.md`, ref. 31),
and no written approval is on record. The spec shipped `enabled=True` with a note
about its rate limit and nothing about its terms, and the bot asked it 472 times
on 20 Nov 2026.
"""
from __future__ import annotations

import datetime as dt

import httpx
import respx

from tbot.data.fetch import Fetcher
from tbot.data.sources import NEWS_SOURCES, fetch_news
from tbot.ops.health import SourceRegistry


def _spec():
    return next(s for s in NEWS_SOURCES if s.name == "stocktwits")


def test_stocktwits_shipped_enabled_with_no_reason():
    spec = _spec()
    assert spec.enabled is False, "StockTwits is polled with no written approval"
    assert spec.note.startswith("DISABLED"), (
        "a disabled source says why in its own note, as yahoo_finance does")
    assert "terms" in spec.note and "written" in spec.note
    assert "CLAUDE.md section 8" in spec.note


def test_stocktwits_kept_its_place_in_the_list():
    """`tests/test_fetch.py` addresses NEWS_SOURCES by index. Disabling must not
    move any row."""
    names = [s.name for s in NEWS_SOURCES]
    assert names.index("stocktwits") == names.index("yahoo_topstories") + 1
    assert NEWS_SOURCES[1].name == "yahoo_finance"


@respx.mock
def test_a_disabled_stocktwits_was_still_asked():
    spec = _spec()
    route = respx.get(spec.url).mock(return_value=httpx.Response(200, content=b"{}"))
    registry = SourceRegistry()
    fetcher = Fetcher(registry=registry, max_retries=0)
    try:
        fetch_news(fetcher, [spec], now=dt.datetime(2026, 11, 23, 15, tzinfo=dt.UTC))
    finally:
        fetcher.close()
    assert route.call_count == 0
