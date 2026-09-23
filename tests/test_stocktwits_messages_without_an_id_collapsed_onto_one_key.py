"""Every StockTwits message without an id was keyed ``stocktwits:None``.

``news_id=f"{source}:{msg.get('id')}"`` formats a missing id as the literal
text ``None``, so every id-less message in a body shared one natural key.
`_one_row_per_story` then kept the first and silently dropped the rest, and the
store's ``ON CONFLICT(news_id)`` upsert would have rewritten one row with each
of them in turn -- distinct messages, one row, whichever came last.

Measured by the audit (BLIND-RUN-BCD-W2 DS-18): two id-less messages parsed to
``['stocktwits:None', 'stocktwits:None']`` and the stage kept one. Latent: 0 of
the live store's ``news_item`` rows end in ``:None``, and a live pass on
2026-09-23 found 30 of 30 messages carrying an integer id.

A message with no id has no natural key, and inventing one is inventing data;
it is skipped and counted in the log. ``0`` is a real id, not a missing one.
"""
import json

from tbot.data.sources import _one_row_per_story, parse_stocktwits


def _body(*messages) -> bytes:
    return json.dumps({"messages": list(messages)}).encode()


def test_stocktwits_messages_without_an_id_collapsed_onto_one_key():
    items = parse_stocktwits(_body(
        {"body": "TSLA to the moon", "created_at": "2026-09-22T10:00:00Z"},
        {"body": "TSLA puts printing", "created_at": "2026-09-22T10:01:00Z"},
        {"id": None, "body": "TSLA flat", "created_at": "2026-09-22T10:02:00Z"},
    ))
    assert [i.news_id for i in items] == [], (
        f"id-less messages were keyed {[i.news_id for i in items]}")


def test_a_message_with_an_id_keeps_its_own_key():
    """The other direction: every message with an id survives, one row each."""
    items = parse_stocktwits(_body(
        {"id": 700, "body": "TSLA a", "created_at": "2026-09-22T10:00:00Z"},
        {"body": "TSLA b", "created_at": "2026-09-22T10:00:00Z"},
        {"id": 0, "body": "TSLA c", "created_at": "2026-09-22T10:00:00Z"},
        {"id": 701, "body": "TSLA d", "created_at": "2026-09-22T10:00:00Z"},
    ))
    ids = [str(i.news_id) for i in _one_row_per_story(items)]
    assert ids == ["stocktwits:700", "stocktwits:0", "stocktwits:701"]
