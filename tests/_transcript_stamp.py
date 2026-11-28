"""The Eastern clock time of one record of the session transcript, or ``None`` (T-STAMP, 27 Nov 2026).

The session transcript (``~/.claude/projects/.../<session>.jsonl``) is a log of many kinds of record, and most of the kinds the harness writes now carry no ``timestamp``
key at all (``api-request-blob``, ``atis-latch``, ``mode``, ``last-prompt`` and others: 151,341 of 378,953 records on 27 Nov 2026 at about 14:35 ET). An ``api-request-blob`` holds the text
of the dialogs the bot put to him, so a test that looks for a quotation by its words meets such a record before the stamped one. A test that then read
``record["timestamp"]`` raised ``KeyError`` and a CLAUDE.md quotation test was red on every head.

A quotation is a message of his at a stated Eastern time. A record with no usable time can say nothing about when something was said, so it is NEVER a match: this
function gives ``None`` for it and the caller's comparison with the stated time is then false. It never raises. A time that is missing, is not text, does not parse or has no
zone gives ``None`` (section 1: a naive time is an error, not a default to UTC).
"""
from __future__ import annotations

import datetime as dt
from zoneinfo import ZoneInfo

ET = ZoneInfo("America/New_York")


def eastern_stamp(record) -> str | None:
    """``YYYY-MM-DD HH:MM:SS`` in Eastern time for the record's ``timestamp``, or ``None`` when the record has no usable one."""
    if not isinstance(record, dict):
        return None
    when = record.get("timestamp")
    if not isinstance(when, str) or not when:
        return None
    try:
        moment = dt.datetime.fromisoformat(when.replace("Z", "+00:00"))
    except ValueError:
        return None
    if moment.tzinfo is None:
        return None
    return moment.astimezone(ET).strftime("%Y-%m-%d %H:%M:%S")
