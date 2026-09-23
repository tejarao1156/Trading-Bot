"""An XML body declaring an encoding expat cannot read raised out of the parser.

`parse_rss`, `records_in_feed` and `parse_nasdaq_halts` caught only
``ET.ParseError``. ``ET.fromstring`` raises ``ValueError("multi-byte encodings
are not supported")`` for a gb2312, shift_jis or utf-32 declaration and
``LookupError`` for an encoding Python has never heard of. Both escaped to
`fetch_news`'s catch-all, which is the path that wrote nothing against health
(see `test_a_parser_that_raised_left_its_source_reading_healthy.py`), and
`records_in_feed` broke its own contract to "return 0 for a body that will not
parse at all".

Measured by the audit (BLIND-RUN-BCD-W2 DS-8): all three functions raised on
``<?xml version="1.0" encoding="gb2312"?><rss/>`` and on
``encoding="nosuch"``. A body that cannot be decoded is a body with no readable
records, which is the answer each function already gives for a body that is
not XML.
"""
import datetime as dt

import pytest

from tbot.data.sources import (
    parse_ir_tesla,
    parse_nasdaq_halts,
    parse_rss,
    records_in_feed,
)

NOW = dt.datetime(2026, 9, 18, 14, 16, tzinfo=dt.UTC)

UNDECODABLE = [
    b'<?xml version="1.0" encoding="gb2312"?><rss><channel><item>'
    b"<title>TSLA</title></item></channel></rss>",
    b'<?xml version="1.0" encoding="shift_jis"?><rss/>',
    b'<?xml version="1.0" encoding="nosuch"?><rss/>',
]


@pytest.mark.parametrize("body", UNDECODABLE)
def test_a_declared_encoding_the_xml_reader_cannot_decode_escaped_the_parser(body):
    assert parse_rss(body, "cnbc") == []
    assert records_in_feed(body) == 0
    assert parse_nasdaq_halts(body, "nasdaq_halts", now=NOW) == []
    assert parse_ir_tesla(body) == []


def test_an_encoding_expat_can_read_is_still_read():
    """The other direction: a declared single-byte encoding still parses."""
    body = (b'<?xml version="1.0" encoding="iso-8859-1"?><rss><channel><item>'
            b"<title>Tesla caf\xe9 story</title>"
            b"<pubDate>Fri, 18 Sep 2026 13:00:00 GMT</pubDate>"
            b"<guid>g</guid></item></channel></rss>")
    [item] = parse_rss(body, "cnbc")
    assert item.title == "Tesla café story"
    assert records_in_feed(body) == 1
