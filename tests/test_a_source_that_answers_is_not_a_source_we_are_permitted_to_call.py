"""A blanket robots.txt was recorded in a docstring and then called anyway.

THE MISTAKE
    ``api.nasdaq.com/robots.txt`` is, in full::

        # This robots.txt file disallows all web crawlers from indexing any pages
        # in this API application to prevent search engine indexing of API endpoints

        User-agent: *
        Disallow: /

    Re-fetched 2026-09-21: HTTP/2 200, ``last-modified: Wed, 25 Feb 2026
    15:13:26 GMT``. ``src/tbot/data/nasdaq_chain.py`` recorded that accurately,
    called it an "open terms question", said out loud that "the standing rule
    says disable by default" -- and then called the host every cycle for
    seventeen days, with ``enabled=True`` in ``CHAIN_SOURCES``.

    The reason was in code. The disabling was not. Recording an unresolved
    question while continuing to call is not a neutral position: it is the
    decision, made silently and in the permissive direction.

THE TWO MITIGATING ARGUMENTS, AND WHY NEITHER SETTLED IT
    * "The comment says the intent is to stop search-engine indexing." An
      intent in a comment is not the directive. ``User-agent: * / Disallow: /``
      is.
    * "``www.nasdaq.com/robots.txt`` disallows only ``/api/v1/*``." Verified
      true -- line 77. But the module quoted that permissive half and omitted
      that the same file sets ``User-agent: *`` / ``Crawl-delay: 30``; and it
      governs ``www.nasdaq.com``, a DIFFERENT HOST from the one called, so it
      binds ``api.nasdaq.com`` neither way. A citation that only works if you
      read half of it is not a defence.

WHAT THIS PINS NOW
    The gate tests (default off, both places, the docstring's decision) went
    with the client and the source-list row in the Webull-only sweep (WO-B,
    design ``DESIGN-webull-only-2026-09-27.md`` section 6.1): there is nothing
    left to gate, and ``test_removed_chain_sources.py`` (B1) fails the build if
    the host, the client or the switch comes back.

    What stays is the other half of the original rule: it does NOT pin the
    reading of the recorded parquet book. That data was lawfully obtained under
    the operator's earlier decision, and refusing to read it would destroy a
    record rather than stop a request.
"""

from __future__ import annotations

import datetime as dt


def test_reading_the_recorded_book_is_not_gated():
    """Refusing to read what is already on disk destroys a record.

    The gate belongs on the request. ``parse_nasdaq`` and ``quotes_struck_at``
    must keep working with the source disabled, or every backtest and every
    replay over the existing parquet dies with it.
    """
    monkeypatch_free = {"TBOT_ALLOW_NASDAQ": None}
    assert monkeypatch_free  # documents intent; the imports below are the test
    from tbot.data.nasdaq_chain import ASSUMED_DELAY_S, quotes_struck_at

    # A Monday 09:35 ET ingest still clamps to Friday's close with the source
    # off, because this is arithmetic over a recorded instant, not a request.
    from tbot.market_calendar import ET
    monday = dt.datetime(2026, 9, 21, 9, 35, tzinfo=ET)
    struck = quotes_struck_at(monday.astimezone(dt.UTC), delay_s=ASSUMED_DELAY_S)
    assert struck.astimezone(ET).date() == dt.date(2026, 9, 18)
    assert struck.astimezone(ET).hour == 16


# `test_the_router_is_told_not_asked_rather_than_failed` is deleted here:
# design `docs/audit/DESIGN-webull-only-2026-09-27.md` §6.1 (WO-C, operator-
# approved 2026-09-27) removes `app._nasdaq` entirely (it sliced app.py's
# source at `"def _nasdaq("`, which no longer exists). Its "a source we chose
# not to call is not evidence the system is degraded" principle survives for
# news in `test_can_still_trade.py::
# test_a_disabled_source_never_counts_as_a_dead_critical_one`, and design §3.1
# deliberately INVERTS it for the only chain source left: with Webull the
# only option source, "not asked" (unarmed, no reader built) and "have no
# option book at all" are the same fact, so `_webull_chain` must now record a
# failure rather than raise `SourceNotDue` --
# `test_the_chain_switch_armed_without_a_reader_recorded_a_failure`
# (`tests/test_webull_chain_wiring.py`) and C1
# (`tests/test_webull_only_no_book_minute.py`) are its successors.
