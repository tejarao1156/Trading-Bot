"""The dated, sourced event calendar for the historical event study.

**Why this file carries the rows.** The calendars were researched from primary
sources on 3 Oct 2026 and written to five CSV files under
``docs/audit/research/``. That folder is git-ignored and each brief is deleted
once its task merges, so the tracked copy has to live here: frozen rows, a source
URL on every one, and the SHA-256 of the CSV each block was built from. A test
fails the build if a CSV someone still holds no longer matches its hash.

======================================  =========  ================================================================
CSV (``docs/audit/research/``)             rows    SHA-256
======================================  =========  ================================================================
``event-calendar-tesla.csv``                 70    df8cd8cd10398479b0d86baa0780d5295fe82673d59e2080dff7cff7d8831031
``event-calendar-fed.csv``                   73    498d86605a2a457475a93f312f9527c2f2b759468b1759bf452c235c024d91a3
``event-calendar-fed-other.csv``              4    8f733973dc5cddbf7ab6e53601a543dbf7870c3e3418609c26e9213f580d78a6
``event-calendar-bls.csv``                  216    e38386c8a1a9ad479f6f95e92d07adf62f3630a648ebb9cca3e253b45b279301
``event-calendar-bls-reschedules.csv``        8    61c592a553b749a4453c26e696f5d62de9f94a421d138daa5eb2a460ccdd54bb
======================================  =========  ================================================================

**What a row is.** :class:`CalendarEvent`: ``kind`` (deliveries, earnings, fomc,
cpi, jobs), ``label``, ``when`` (a timezone-aware **Eastern** datetime),
``time_known``, ``source_url``, ``source_kind`` and ``note``, plus the flags the
three research briefs agreed on.

* ``time_known`` is ``False`` when no minute was sourced. ``when`` is then the
  release *date* at 00:00 Eastern and nothing else: **no minute is ever
  invented**, and a statistic that needs a minute must read ``time_known`` before
  it reads ``when``. Tesla has a sourced minute on 38 of 70 rows (time classes A
  and B); the 32 others stay date-only.
* ``outside_tape`` is ``True`` before the first cached session and after the last
  (:data:`TAPE_FIRST_DATE`, :data:`TAPE_LAST_DATE`). The rows stay, flagged and
  counted, and no statistic reads them.
* ``status`` is ``HELD`` or ``NOT_YET_HELD``. A future row is never an
  observation.
* ``delayed_from`` is set on the six BLS releases a funding lapse moved: the row
  sits on its **actual** date and remembers the date the market expected. The
  eight expected dates on which nothing arrived are in :data:`ABSENT_EXPECTED`
  (the two October 2025 releases that were never published are among them, as
  :data:`NOT_PUBLISHED`). **They are not events and never ordinary days.**
* ``session_closed``, ``early_close`` and ``first_session`` are **computed** from
  the exchange calendar, never typed. July 3 2026 is a closure, not a half day.
* ``date_verified`` is ``False`` on exactly one row: Tesla's Q3 2026 results on
  Wed 21 Oct 2026. The date is read from a secondary reproduction of Tesla's own
  text; the primary page answered HTTP 403 to the research agent and was not
  worked around. It is also outside the tape, so no statistic reads it.

**Three decisions that belong to the operator are recorded here as defaults.**

1. BLS answers every bot, even ``/robots.txt``, with HTTP 403. The BLS dates were
   read from Internet Archive copies of the BLS calendar pages, never from
   bls.gov. ``source_kind`` says so on every BLS row.
2. The three non-rate FOMC announcements (2020-03-23 08:00, 2020-08-27 09:10,
   2025-08-22 10:00) are **not** events (:data:`OTHER_ANNOUNCEMENTS`). The study
   keeps their dates out of every control pool and out of every kind's statistics.
   The cancelled 17-18 Mar 2020 meeting is not an event at all.
3. Weekend and holiday Tesla deliveries keep their sourced page time with
   ``time_quality`` B, and are day-level for every use (no tape exists at that
   time).

**What the clocks mean.** FOMC and BLS minutes are the schedule: the Fed's "For
release at" line and the BLS calendar's Time column. Tesla's minute is its IR
page's last-modified time (plus or minus two minutes), kept only where three
guards passed (not after the 8-K, not a site-migration stamp, not vetoed by an
earlier spike on the tape). The 8-K acceptance time trails the release by a
median of 6 minutes (deliveries) to 19 (earnings) and is carried in the note as
an upper bound, never as the release time.
"""

from __future__ import annotations

import datetime as dt
import functools
import hashlib
import json
from dataclasses import dataclass
from urllib.parse import urlparse

from tbot.market_calendar import ET, session_for

__all__ = [
    "ABSENT_EXPECTED",
    "EVENTS",
    "HELD",
    "KINDS",
    "NOT_PUBLISHED",
    "NOT_YET_HELD",
    "OTHER_ANNOUNCEMENTS",
    "ROBOTS",
    "SOURCE_FILES",
    "TAPE_FIRST_DATE",
    "TAPE_LAST_DATE",
    "AbsentExpected",
    "CalendarEvent",
    "OtherAnnouncement",
    "calendar_digest",
    "next_session",
    "reacting_session",
    "source_hosts",
]

KINDS = ("deliveries", "earnings", "fomc", "cpi", "jobs")
HELD = "HELD"
NOT_YET_HELD = "NOT_YET_HELD"

TAPE_FIRST_DATE = dt.date(2018, 9, 4)
"""The first Eastern session in the cached ohlcv-1m slices (checked at run time)."""
TAPE_LAST_DATE = dt.date(2026, 9, 16)
"""The last Eastern session in the cached ohlcv-1m slices (checked at run time)."""

SOURCE_FILES = {
    "event-calendar-tesla.csv":
        "df8cd8cd10398479b0d86baa0780d5295fe82673d59e2080dff7cff7d8831031",
    "event-calendar-fed.csv":
        "498d86605a2a457475a93f312f9527c2f2b759468b1759bf452c235c024d91a3",
    "event-calendar-fed-other.csv":
        "8f733973dc5cddbf7ab6e53601a543dbf7870c3e3418609c26e9213f580d78a6",
    "event-calendar-bls.csv":
        "e38386c8a1a9ad479f6f95e92d07adf62f3630a648ebb9cca3e253b45b279301",
    "event-calendar-bls-reschedules.csv":
        "61c592a553b749a4453c26e696f5d62de9f94a421d138daa5eb2a460ccdd54bb",
}
"""File name to SHA-256, the same figures as the docstring's table."""

ROBOTS = {
    "data.sec.gov": "no robots.txt (HTTP 404); submissions JSON read with a neutral agent, "
                    "HTTP 200",
    "ir.tesla.com": "robots.txt HTTP 200 (3 Oct 2026): no rule disallows /sitemap.xml or "
                    "/press-release/; sitemap read, HTML pages answer 403 and were not read",
    "www.sec.gov": "robots.txt request refused HTTP 403 to a neutral agent; host not used",
    "www.federalreserve.gov": "robots.txt HTTP 404, no robots file published (RFC 9309: no "
                              "restrictions); content public domain unless otherwise indicated",
    "www.bls.gov": "HTTP 403 to every bot, even /robots.txt; NOT fetched; facts read from "
                   "web.archive.org copies, which publish no robots rules",
    "www.stocktitan.net": "robots.txt HTTP 200 (3 Oct 2026, checked after the page was read once): "
                          "User-agent * allows / and does not disallow /sec-filings/; a secondary "
                          "page, not a primary source",
}
"""Host to the robots verdict recorded when the row was researched."""

_MIDNIGHT = dt.time(0, 0)


def _stamp(day: str, hhmm: str | None) -> tuple[dt.datetime, bool]:
    """An Eastern datetime for a sourced date and, if there is one, a sourced minute."""
    date = dt.date.fromisoformat(day)
    if hhmm is None:
        return dt.datetime.combine(date, _MIDNIGHT, tzinfo=ET), False
    hh, mm = hhmm.split(":")
    return dt.datetime.combine(date, dt.time(int(hh), int(mm)), tzinfo=ET), True


@dataclass(frozen=True, slots=True)
class CalendarEvent:
    """One dated, sourced event. Frozen, and refused when it is malformed.

    A naive datetime is an error, not a default-to-UTC (CLAUDE.md section 1). A
    row with no sourced minute may not carry one either: ``time_known=False``
    requires ``when`` to be midnight Eastern, so a minute cannot be smuggled in.
    """

    kind: str
    label: str
    when: dt.datetime
    time_known: bool
    source_url: str
    source_kind: str
    note: str = ""
    status: str = HELD
    session_relation: str = ""
    time_quality: str = ""
    delayed_from: dt.date | None = None
    unscheduled: bool = False
    date_verified: bool = True

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"{self.label}: unknown kind {self.kind!r}")
        if self.when.tzinfo is None:
            raise ValueError(
                f"{self.label}: an event time needs a timezone; got a naive "
                f"{self.when.isoformat()}")
        if getattr(self.when.tzinfo, "key", None) != "America/New_York":
            raise ValueError(f"{self.label}: event times are Eastern, got {self.when.tzinfo!r}")
        if not self.time_known and self.when.timetz().replace(tzinfo=None) != _MIDNIGHT:
            raise ValueError(f"{self.label}: no sourced minute, so no minute may be carried")
        if not self.source_url.strip():
            raise ValueError(f"{self.label}: a row without a source is not a row")
        if self.status not in (HELD, NOT_YET_HELD):
            raise ValueError(f"{self.label}: unknown status {self.status!r}")

    @property
    def release_date(self) -> dt.date:
        """The Eastern date of the release. ``when`` is Eastern, so this is the market's date."""
        return self.when.date()

    @property
    def outside_tape(self) -> bool:
        return not (TAPE_FIRST_DATE <= self.release_date <= TAPE_LAST_DATE)

    @property
    def session_closed(self) -> bool:
        """No session at all on the release date (weekend or exchange holiday)."""
        return _session(self.release_date) is None

    @property
    def early_close(self) -> bool:
        session = _session(self.release_date)
        return session is not None and session.is_early_close

    @property
    def first_session(self) -> dt.date | None:
        """The first session that can react to the release; ``None`` when unknowable."""
        return reacting_session(self)

    @property
    def scheduled_not_released(self) -> bool:
        return self.status == NOT_YET_HELD


@dataclass(frozen=True, slots=True)
class AbsentExpected:
    """A date on which the market expected a release and did not get one on time.

    Either the release was never published (``actual_date is None``) or a funding
    lapse moved it to ``actual_date``. Neither is an ordinary day: a control pool
    must not contain it.
    """

    kind: str
    reference_month: str
    expected_date: dt.date
    actual_date: dt.date | None
    reason: str                 # NOT_PUBLISHED | DELAYED


@dataclass(frozen=True, slots=True)
class OtherAnnouncement:
    """A Fed announcement that is not a rate decision. Never an event; never a control day."""

    when: dt.datetime
    label: str
    source_url: str
    note: str


@functools.cache
def _session(day: dt.date):
    return session_for(day)


def next_session(day: dt.date) -> dt.date:
    """The first trading day strictly after ``day``, from the exchange calendar."""
    cursor = day
    for _ in range(14):
        cursor += dt.timedelta(days=1)
        if _session(cursor) is not None:
            return cursor
    raise RuntimeError(f"no trading day within 14 days after {day}")


_NEXT_SESSION_RELATIONS = frozenset({"after_close", "after_close_expected", "non_trading_day"})
_SAME_SESSION_RELATIONS = frozenset({"pre_market", "by_8k_before_16h"})


def reacting_session(event: CalendarEvent) -> dt.date | None:
    """The first session able to react to ``event``, from the exchange calendar.

    A release before the close of a trading day (pre-market or inside the session)
    reacts that day; a release at or after the close, or on a day with no session,
    reacts at the next open. Where no minute is sourced the source's own word
    (``session_relation``) decides; ``unknown_close_relation`` (an 8-K stamped
    after 16:00 whose release may have been before or after the close) is
    ``None``. Sat 2 Oct 2021 reacts on Mon 4 Oct, Good Friday 2 Apr 2021 on Mon
    5 Apr, Mon 2 Jan 2023 on Tue 3 Jan, and the Sunday 15 Mar 2020 cut on Mon
    16 Mar.
    """
    day = event.release_date
    session = _session(day)
    if event.time_known:
        if session is not None and event.when < session.close:
            return day
        return next_session(day)
    relation = event.session_relation
    if relation in _SAME_SESSION_RELATIONS:
        return day if session is not None else next_session(day)
    if relation in _NEXT_SESSION_RELATIONS:
        return next_session(day)
    return None


def calendar_digest() -> str:
    """SHA-256 over every row and side table, so a changed calendar changes the result."""
    payload = {
        "events": [
            [e.kind, e.label, e.when.isoformat(), e.time_known, e.source_url, e.source_kind,
             e.note, e.status, e.session_relation, e.time_quality,
             e.delayed_from.isoformat() if e.delayed_from else None, e.unscheduled,
             e.date_verified]
            for e in EVENTS],
        "absent": [[a.kind, a.reference_month, a.expected_date.isoformat(),
                    a.actual_date.isoformat() if a.actual_date else None, a.reason]
                   for a in ABSENT_EXPECTED],
        "other": [[o.when.isoformat(), o.label] for o in OTHER_ANNOUNCEMENTS],
    }
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def source_hosts(event: CalendarEvent) -> tuple[str, ...]:
    """Every host named in the row's source URL string (``|`` separates several)."""
    hosts: list[str] = []
    for part in event.source_url.replace(";", "|").split("|"):
        for token in part.split():
            if token.startswith("http"):
                host = urlparse(token.strip("()")).netloc
                if host and host not in hosts:
                    hosts.append(host)
    return tuple(hosts)


_SOURCES = (
    'https://data.sec.gov/submissions/CIK0001318605.json (older filings: https://data.sec.gov/submissions/CIK0001318605-submissions-001.json) | https://ir.tesla.com/sitemap.xml',
    'https://data.sec.gov/submissions/CIK0001318605.json | https://ir.tesla.com/sitemap.xml',
    'https://www.stocktitan.net/sec-filings/TSLA/8-k-tesla-inc-reports-material-event-750c0543f755.html (secondary page, read) ; primary pages named by the search tool but NOT opened (HTTP 403): https://ir.tesla.com/press-release/tesla-third-quarter-2026-production-deliveries-and-deployments and https://www.sec.gov/Archives/edgar/data/1318605/000162828026064366/exhibit991111111.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20180131a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20180321a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20180502a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20180613a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20180801a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20180926a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20181108a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20181219a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20190130a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20190320a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20190501a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20190619a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20190731a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20190918a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20191030a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20191211a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20200129a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20200303a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20200315a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20200429a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20200610a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20200729a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20200916a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20201105a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20201216a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20210127a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20210317a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20210428a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20210616a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20210728a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20210922a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20211103a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20211215a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20220126a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20220316a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20220504a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20220615a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20220727a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20220921a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20221102a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20221214a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20230201a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20230322a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20230503a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20230614a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20230726a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20230920a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20231101a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20231213a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20240131a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20240320a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20240501a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20240612a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20240731a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20240918a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20241107a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20241218a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20250129a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20250319a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20250507a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20250618a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20250730a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20250917a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20251029a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20251210a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20260128a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20260318a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20260429a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20260617a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20260729a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20260916a.htm',
    'https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20200323a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20200827a.htm',
    'https://www.federalreserve.gov/newsevents/pressreleases/monetary20250822a.htm',
    'https://www.bls.gov/bls/news-release/cpi.htm | https://www.bls.gov/schedule/2018/home.htm',
    'https://www.bls.gov/bls/news-release/cpi.htm | https://www.bls.gov/schedule/2019/home.htm',
    'https://www.bls.gov/bls/news-release/cpi.htm | https://www.bls.gov/schedule/2020/home.htm',
    'https://www.bls.gov/bls/news-release/cpi.htm | https://www.bls.gov/schedule/2021/home.htm',
    'https://www.bls.gov/bls/news-release/cpi.htm | https://www.bls.gov/schedule/2022/home.htm',
    'https://www.bls.gov/bls/news-release/cpi.htm | https://www.bls.gov/schedule/2023/home.htm',
    'https://www.bls.gov/bls/news-release/cpi.htm | https://www.bls.gov/schedule/2024/home.htm',
    'https://www.bls.gov/bls/news-release/cpi.htm | https://www.bls.gov/schedule/2025/home.htm',
    'https://www.bls.gov/bls/news-release/cpi.htm | https://www.bls.gov/schedule/2025/home.htm | https://www.bls.gov/bls/2025-lapse-revised-release-dates.htm | https://www.bls.gov/bls/092025-cpi-reschedule-notice.htm',
    'https://www.bls.gov/bls/news-release/cpi.htm | https://www.bls.gov/schedule/2025/home.htm | https://www.bls.gov/bls/2025-lapse-revised-release-dates.htm',
    'https://www.bls.gov/bls/news-release/cpi.htm | https://www.bls.gov/schedule/2026/home.htm',
    'https://www.bls.gov/bls/news-release/cpi.htm | https://www.bls.gov/schedule/2026/home.htm | https://www.bls.gov/bls/2025-lapse-revised-release-dates.htm',
    'https://www.bls.gov/schedule/2026/home.htm',
    'https://www.bls.gov/bls/news-release/empsit.htm | https://www.bls.gov/schedule/2018/home.htm',
    'https://www.bls.gov/bls/news-release/empsit.htm | https://www.bls.gov/schedule/2019/home.htm',
    'https://www.bls.gov/bls/news-release/empsit.htm | https://www.bls.gov/schedule/2020/home.htm',
    'https://www.bls.gov/bls/news-release/empsit.htm | https://www.bls.gov/schedule/2021/home.htm',
    'https://www.bls.gov/bls/news-release/empsit.htm | https://www.bls.gov/schedule/2022/home.htm',
    'https://www.bls.gov/bls/news-release/empsit.htm | https://www.bls.gov/schedule/2023/home.htm',
    'https://www.bls.gov/bls/news-release/empsit.htm | https://www.bls.gov/schedule/2024/home.htm',
    'https://www.bls.gov/bls/news-release/empsit.htm | https://www.bls.gov/schedule/2025/home.htm',
    'https://www.bls.gov/bls/news-release/empsit.htm | https://www.bls.gov/schedule/2025/home.htm | https://www.bls.gov/bls/2025-lapse-revised-release-dates.htm',
    'https://www.bls.gov/bls/news-release/empsit.htm | https://www.bls.gov/schedule/2026/home.htm',
    'https://www.bls.gov/bls/news-release/empsit.htm | https://www.bls.gov/schedule/2026/home.htm | https://www.bls.gov/bls/2025-lapse-revised-release-dates.htm',
)

_TESLA_ROWS = (
    # kind, label, date, minute, session_relation, time class, source_kind, source, note,
    # date_verified
    ('deliveries', 'Tesla deliveries Q1 2018', '2018-04-03', None, 'by_8k_before_16h', 'C', 'sec_edgar', 0, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2018-04-03 09:00:33 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q1 2018', '2018-05-02', None, 'after_close_expected', 'C', 'sec_edgar', 0, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2018-05-02 16:12:38 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q2 2018', '2018-07-02', None, 'by_8k_before_16h', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2018-07-02 09:04:06 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q2 2018', '2018-08-01', None, 'after_close_expected', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2018-08-01 16:32:05 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q3 2018', '2018-10-02', None, 'by_8k_before_16h', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2018-10-02 08:35:28 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q3 2018', '2018-10-24', None, 'after_close_expected', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2018-10-24 16:27:39 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q4 2018', '2019-01-02', None, 'by_8k_before_16h', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2019-01-02 08:38:32 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q4 2018', '2019-01-30', None, 'after_close_expected', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2019-01-30 16:17:55 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q1 2019', '2019-04-03', None, 'unknown_close_relation', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2019-04-03 20:22:00 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q1 2019', '2019-04-24', None, 'after_close_expected', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2019-04-24 17:15:37 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q2 2019', '2019-07-02', None, 'unknown_close_relation', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2019-07-02 16:22:57 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q2 2019', '2019-07-24', None, 'after_close_expected', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2019-07-24 16:56:43 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q3 2019', '2019-10-02', None, 'unknown_close_relation', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2019-10-02 17:26:27 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q3 2019', '2019-10-23', None, 'after_close_expected', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2019-10-23 17:25:52 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q4 2019', '2020-01-03', None, 'by_8k_before_16h', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2020-01-03 08:21:52 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q4 2019', '2020-01-29', None, 'after_close_expected', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2020-01-29 17:12:18 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q1 2020', '2020-04-02', None, 'unknown_close_relation', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2020-04-02 16:09:37 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q1 2020', '2020-04-29', None, 'after_close_expected', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2020-04-29 16:56:22 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q2 2020', '2020-07-02', None, 'by_8k_before_16h', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2020-07-02 08:01:54 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q2 2020', '2020-07-22', None, 'after_close_expected', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2020-07-22 16:54:41 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q3 2020', '2020-10-02', None, 'by_8k_before_16h', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2020-10-02 08:00:56 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q3 2020', '2020-10-21', '16:08', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2020-10-21 16:38:49 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q4 2020', '2021-01-02', '09:29', 'non_trading_day', 'B', 'primary_ir', 1, 'time_quality=B_CONSISTENT_NOT_CORROBORATED; SEC 8-K accepted 2021-01-04 06:05:26 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q4 2020', '2021-01-27', None, 'after_close_expected', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2021-01-27 17:11:12 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q1 2021', '2021-04-02', None, 'non_trading_day', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2021-04-02 08:38:07 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q1 2021', '2021-04-26', '16:06', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2021-04-26 16:53:31 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q2 2021', '2021-07-02', None, 'by_8k_before_16h', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2021-07-02 08:32:50 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q2 2021', '2021-07-26', None, 'after_close', 'D', 'sec_edgar', 1, 'time_quality=D_TAPE_EARLIER_THAN_PAGE_TIMESTAMP; SEC 8-K accepted 2021-07-26 16:25:13 ET (an upper bound on the release, never the release time); IR page time vetoed by the tape (a spike earlier), so no minute', True),
    ('deliveries', 'Tesla deliveries Q3 2021', '2021-10-02', '11:29', 'non_trading_day', 'B', 'primary_ir', 1, 'time_quality=B_CONSISTENT_NOT_CORROBORATED; SEC 8-K accepted 2021-10-04 06:09:14 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q3 2021', '2021-10-20', '16:05', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2021-10-20 17:14:23 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q4 2021', '2022-01-02', '10:55', 'non_trading_day', 'B', 'primary_ir', 1, 'time_quality=B_CONSISTENT_NOT_CORROBORATED; SEC 8-K accepted 2022-01-03 06:06:42 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q4 2021', '2022-01-26', '16:05', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2022-01-26 16:26:43 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q1 2022', '2022-04-02', '21:52', 'non_trading_day', 'B', 'primary_ir', 1, 'time_quality=B_CONSISTENT_NOT_CORROBORATED; SEC 8-K accepted 2022-04-04 06:07:24 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q1 2022', '2022-04-20', '16:04', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2022-04-20 16:12:16 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q2 2022', '2022-07-02', '11:57', 'non_trading_day', 'B', 'primary_ir', 1, 'time_quality=B_CONSISTENT_NOT_CORROBORATED; SEC 8-K accepted 2022-07-05 06:16:41 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q2 2022', '2022-07-20', '16:07', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2022-07-20 16:43:32 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q3 2022', '2022-10-02', '11:54', 'non_trading_day', 'B', 'primary_ir', 1, 'time_quality=B_CONSISTENT_NOT_CORROBORATED; SEC 8-K accepted 2022-10-03 06:05:40 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q3 2022', '2022-10-19', '16:07', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2022-10-19 17:15:46 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q4 2022', '2023-01-02', '12:03', 'non_trading_day', 'B', 'primary_ir', 1, 'time_quality=B_CONSISTENT_NOT_CORROBORATED; SEC 8-K accepted 2023-01-03 06:08:47 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q4 2022', '2023-01-25', None, 'after_close', 'D', 'sec_edgar', 1, 'time_quality=D_TAPE_EARLIER_THAN_PAGE_TIMESTAMP; SEC 8-K accepted 2023-01-25 16:41:18 ET (an upper bound on the release, never the release time); IR page time vetoed by the tape (a spike earlier), so no minute', True),
    ('deliveries', 'Tesla deliveries Q1 2023', '2023-04-02', '11:59', 'non_trading_day', 'B', 'primary_ir', 1, 'time_quality=B_CONSISTENT_NOT_CORROBORATED; SEC 8-K accepted 2023-04-03 07:02:44 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q1 2023', '2023-04-19', '16:04', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2023-04-19 17:25:10 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q2 2023', '2023-07-02', '11:59', 'non_trading_day', 'B', 'primary_ir', 1, 'time_quality=B_CONSISTENT_NOT_CORROBORATED; SEC 8-K accepted 2023-07-03 06:05:58 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q2 2023', '2023-07-19', '16:04', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2023-07-19 16:46:20 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q3 2023', '2023-10-02', '08:59', 'pre_market', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2023-10-02 09:05:38 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q3 2023', '2023-10-18', None, 'after_close', 'D', 'sec_edgar', 1, 'time_quality=D_TAPE_EARLIER_THAN_PAGE_TIMESTAMP; SEC 8-K accepted 2023-10-18 16:15:00 ET (an upper bound on the release, never the release time); IR page time vetoed by the tape (a spike earlier), so no minute', True),
    ('deliveries', 'Tesla deliveries Q4 2023', '2024-01-02', None, 'unknown_close_relation', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2024-01-02 16:29:17 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q4 2023', '2024-01-24', None, 'after_close_expected', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2024-01-24 17:24:27 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q1 2024', '2024-04-02', None, 'unknown_close_relation', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2024-04-02 16:47:22 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q1 2024', '2024-04-23', '16:06', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2024-04-23 16:09:55 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q2 2024', '2024-07-02', None, 'by_8k_before_16h', 'C', 'sec_edgar', 1, 'time_quality=C_NO_USABLE_TIMESTAMP; SEC 8-K accepted 2024-07-02 09:24:01 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q2 2024', '2024-07-23', '16:06', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2024-07-23 16:32:27 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q3 2024', '2024-10-02', '09:00', 'pre_market', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2024-10-02 09:06:34 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q3 2024', '2024-10-23', '16:06', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2024-10-23 16:09:26 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q4 2024', '2025-01-02', '09:00', 'pre_market', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2025-01-02 09:06:39 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q4 2024', '2025-01-29', '16:05', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2025-01-29 16:09:13 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q1 2025', '2025-04-02', '09:00', 'pre_market', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2025-04-02 09:05:22 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q1 2025', '2025-04-22', '16:03', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2025-04-22 16:10:12 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q2 2025', '2025-07-02', '09:00', 'pre_market', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2025-07-02 09:05:13 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q2 2025', '2025-07-23', '16:10', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2025-07-23 16:14:09 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q3 2025', '2025-10-02', '09:01', 'pre_market', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2025-10-02 09:04:54 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q3 2025', '2025-10-22', '16:02', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2025-10-22 16:06:36 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q4 2025', '2026-01-02', '09:00', 'pre_market', 'B', 'primary_ir', 1, 'time_quality=B_CONSISTENT_NOT_CORROBORATED; SEC 8-K accepted 2026-01-02 09:20:13 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q4 2025', '2026-01-28', '16:03', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2026-01-28 16:11:04 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q1 2026', '2026-04-02', '08:59', 'pre_market', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2026-04-02 09:07:13 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q1 2026', '2026-04-22', '16:03', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2026-04-22 16:10:44 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q2 2026', '2026-07-02', '09:00', 'pre_market', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2026-07-02 09:01:26 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q2 2026', '2026-07-22', '16:04', 'after_close', 'A', 'primary_ir', 1, 'time_quality=A_TAPE_CORROBORATED; SEC 8-K accepted 2026-07-22 16:35:52 ET (an upper bound on the release, never the release time)', True),
    ('deliveries', 'Tesla deliveries Q3 2026', '2026-10-02', '09:00', 'pre_market', 'B', 'primary_ir', 1, 'time_quality=B_CONSISTENT_NOT_CORROBORATED; SEC 8-K accepted 2026-10-02 09:04:26 ET (an upper bound on the release, never the release time)', True),
    ('earnings', 'Tesla earnings Q3 2026', '2026-10-21', None, 'after_close_expected', 'C', 'secondary', 2, "time_quality=C_NO_USABLE_TIMESTAMP; date NOT verified at a primary source: the research agent got HTTP 403 from ir.tesla.com and www.sec.gov; read from a secondary reproduction of Tesla's own text; no clock time for the release", False),
)

_FED_ROWS = (
    # date, minute, status, unscheduled, source, note
    ('2018-01-31', '14:00', 'HELD', False, 3, 'hold, target range 1.25 to 1.5 percent'),
    ('2018-03-21', '14:00', 'HELD', False, 4, 'raise, target range 1.5 to 1.75 percent'),
    ('2018-05-02', '14:00', 'HELD', False, 5, 'hold, target range 1.5 to 1.75 percent'),
    ('2018-06-13', '14:00', 'HELD', False, 6, 'raise, target range 1.75 to 2.0 percent'),
    ('2018-08-01', '14:00', 'HELD', False, 7, 'hold, target range 1.75 to 2.0 percent'),
    ('2018-09-26', '14:00', 'HELD', False, 8, 'raise, target range 2.0 to 2.25 percent'),
    ('2018-11-08', '14:00', 'HELD', False, 9, 'hold, target range 2.0 to 2.25 percent'),
    ('2018-12-19', '14:00', 'HELD', False, 10, 'raise, target range 2.25 to 2.5 percent'),
    ('2019-01-30', '14:00', 'HELD', False, 11, 'hold, target range 2.25 to 2.5 percent'),
    ('2019-03-20', '14:00', 'HELD', False, 12, 'hold, target range 2.25 to 2.5 percent'),
    ('2019-05-01', '14:00', 'HELD', False, 13, 'hold, target range 2.25 to 2.5 percent'),
    ('2019-06-19', '14:00', 'HELD', False, 14, 'hold, target range 2.25 to 2.5 percent'),
    ('2019-07-31', '14:00', 'HELD', False, 15, 'lower, target range 2.0 to 2.25 percent'),
    ('2019-09-18', '14:00', 'HELD', False, 16, 'lower, target range 1.75 to 2.0 percent'),
    ('2019-10-30', '14:00', 'HELD', False, 17, 'lower, target range 1.5 to 1.75 percent'),
    ('2019-12-11', '14:00', 'HELD', False, 18, 'hold, target range 1.5 to 1.75 percent'),
    ('2020-01-29', '14:00', 'HELD', False, 19, 'hold, target range 1.5 to 1.75 percent'),
    ('2020-03-03', '10:00', 'HELD', True, 20, 'lower, target range 1.0 to 1.25 percent; unscheduled (emergency) action'),
    ('2020-03-15', '17:00', 'HELD', True, 21, 'lower, target range 0.0 to 0.25 percent; unscheduled (emergency) action'),
    ('2020-04-29', '14:00', 'HELD', False, 22, 'hold, target range 0.0 to 0.25 percent'),
    ('2020-06-10', '14:00', 'HELD', False, 23, 'hold, target range 0.0 to 0.25 percent'),
    ('2020-07-29', '14:00', 'HELD', False, 24, 'hold, target range 0.0 to 0.25 percent'),
    ('2020-09-16', '14:00', 'HELD', False, 25, 'hold, target range 0.0 to 0.25 percent'),
    ('2020-11-05', '14:00', 'HELD', False, 26, 'hold, target range 0.0 to 0.25 percent'),
    ('2020-12-16', '14:00', 'HELD', False, 27, 'hold, target range 0.0 to 0.25 percent'),
    ('2021-01-27', '14:00', 'HELD', False, 28, 'hold, target range 0.0 to 0.25 percent'),
    ('2021-03-17', '14:00', 'HELD', False, 29, 'hold, target range 0.0 to 0.25 percent'),
    ('2021-04-28', '14:00', 'HELD', False, 30, 'hold, target range 0.0 to 0.25 percent'),
    ('2021-06-16', '14:00', 'HELD', False, 31, 'hold, target range 0.0 to 0.25 percent'),
    ('2021-07-28', '14:00', 'HELD', False, 32, 'hold, target range 0.0 to 0.25 percent'),
    ('2021-09-22', '14:00', 'HELD', False, 33, 'hold, target range 0.0 to 0.25 percent'),
    ('2021-11-03', '14:00', 'HELD', False, 34, 'hold, target range 0.0 to 0.25 percent'),
    ('2021-12-15', '14:00', 'HELD', False, 35, 'hold, target range 0.0 to 0.25 percent'),
    ('2022-01-26', '14:00', 'HELD', False, 36, 'hold, target range 0.0 to 0.25 percent'),
    ('2022-03-16', '14:00', 'HELD', False, 37, 'raise, target range 0.25 to 0.5 percent'),
    ('2022-05-04', '14:00', 'HELD', False, 38, 'raise, target range 0.75 to 1.0 percent'),
    ('2022-06-15', '14:00', 'HELD', False, 39, 'raise, target range 1.5 to 1.75 percent'),
    ('2022-07-27', '14:00', 'HELD', False, 40, 'raise, target range 2.25 to 2.5 percent'),
    ('2022-09-21', '14:00', 'HELD', False, 41, 'raise, target range 3.0 to 3.25 percent'),
    ('2022-11-02', '14:00', 'HELD', False, 42, 'raise, target range 3.75 to 4.0 percent'),
    ('2022-12-14', '14:00', 'HELD', False, 43, 'raise, target range 4.25 to 4.5 percent'),
    ('2023-02-01', '14:00', 'HELD', False, 44, 'raise, target range 4.5 to 4.75 percent'),
    ('2023-03-22', '14:00', 'HELD', False, 45, 'raise, target range 4.75 to 5.0 percent'),
    ('2023-05-03', '14:00', 'HELD', False, 46, 'raise, target range 5.0 to 5.25 percent'),
    ('2023-06-14', '14:00', 'HELD', False, 47, 'hold, target range 5.0 to 5.25 percent'),
    ('2023-07-26', '14:00', 'HELD', False, 48, 'raise, target range 5.25 to 5.5 percent'),
    ('2023-09-20', '14:00', 'HELD', False, 49, 'hold, target range 5.25 to 5.5 percent'),
    ('2023-11-01', '14:00', 'HELD', False, 50, 'hold, target range 5.25 to 5.5 percent'),
    ('2023-12-13', '14:00', 'HELD', False, 51, 'hold, target range 5.25 to 5.5 percent'),
    ('2024-01-31', '14:00', 'HELD', False, 52, 'hold, target range 5.25 to 5.5 percent'),
    ('2024-03-20', '14:00', 'HELD', False, 53, 'hold, target range 5.25 to 5.5 percent'),
    ('2024-05-01', '14:00', 'HELD', False, 54, 'hold, target range 5.25 to 5.5 percent'),
    ('2024-06-12', '14:00', 'HELD', False, 55, 'hold, target range 5.25 to 5.5 percent'),
    ('2024-07-31', '14:00', 'HELD', False, 56, 'hold, target range 5.25 to 5.5 percent'),
    ('2024-09-18', '14:00', 'HELD', False, 57, 'lower, target range 4.75 to 5.0 percent'),
    ('2024-11-07', '14:00', 'HELD', False, 58, 'lower, target range 4.5 to 4.75 percent'),
    ('2024-12-18', '14:00', 'HELD', False, 59, 'lower, target range 4.25 to 4.5 percent'),
    ('2025-01-29', '14:00', 'HELD', False, 60, 'hold, target range 4.25 to 4.5 percent'),
    ('2025-03-19', '14:00', 'HELD', False, 61, 'hold, target range 4.25 to 4.5 percent'),
    ('2025-05-07', '14:00', 'HELD', False, 62, 'hold, target range 4.25 to 4.5 percent'),
    ('2025-06-18', '14:00', 'HELD', False, 63, 'hold, target range 4.25 to 4.5 percent'),
    ('2025-07-30', '14:00', 'HELD', False, 64, 'hold, target range 4.25 to 4.5 percent'),
    ('2025-09-17', '14:00', 'HELD', False, 65, 'lower, target range 4.0 to 4.25 percent'),
    ('2025-10-29', '14:00', 'HELD', False, 66, 'lower, target range 3.75 to 4.0 percent'),
    ('2025-12-10', '14:00', 'HELD', False, 67, 'lower, target range 3.5 to 3.75 percent'),
    ('2026-01-28', '14:00', 'HELD', False, 68, 'hold, target range 3.5 to 3.75 percent'),
    ('2026-03-18', '14:00', 'HELD', False, 69, 'hold, target range 3.5 to 3.75 percent'),
    ('2026-04-29', '14:00', 'HELD', False, 70, 'hold, target range 3.5 to 3.75 percent'),
    ('2026-06-17', '14:00', 'HELD', False, 71, 'hold, target range 3.5 to 3.75 percent'),
    ('2026-07-29', '14:00', 'HELD', False, 72, 'hold, target range 3.5 to 3.75 percent'),
    ('2026-09-16', '14:00', 'HELD', False, 73, 'raise, target range 3.75 to 4.0 percent'),
    ('2026-10-28', '14:00', 'NOT_YET_HELD', False, 74, "tentative until the Fed confirms; the 14:00 comes from the Fed's month calendar"),
    ('2026-12-09', '14:00', 'NOT_YET_HELD', False, 74, "tentative until the Fed confirms; the 14:00 comes from the Fed's month calendar"),
)

_OTHER_ROWS = (
    # date, minute, announcement_type, source
    ('2020-03-23', '08:00', 'unscheduled_fomc_statement_by_notation_vote', 75),
    ('2020-08-27', '09:10', 'framework_statement_update', 76),
    ('2025-08-22', '10:00', 'framework_statement_update_notation_vote', 77),
)

_BLS_ROWS = (
    # kind, reference month, actual date, delayed_from, not yet released, source
    ('cpi', '2017-12', '2018-01-12', None, False, 78),
    ('cpi', '2018-01', '2018-02-14', None, False, 78),
    ('cpi', '2018-02', '2018-03-13', None, False, 78),
    ('cpi', '2018-03', '2018-04-11', None, False, 78),
    ('cpi', '2018-04', '2018-05-10', None, False, 78),
    ('cpi', '2018-05', '2018-06-12', None, False, 78),
    ('cpi', '2018-06', '2018-07-12', None, False, 78),
    ('cpi', '2018-07', '2018-08-10', None, False, 78),
    ('cpi', '2018-08', '2018-09-13', None, False, 78),
    ('cpi', '2018-09', '2018-10-11', None, False, 78),
    ('cpi', '2018-10', '2018-11-14', None, False, 78),
    ('cpi', '2018-11', '2018-12-12', None, False, 78),
    ('cpi', '2018-12', '2019-01-11', None, False, 79),
    ('cpi', '2019-01', '2019-02-13', None, False, 79),
    ('cpi', '2019-02', '2019-03-12', None, False, 79),
    ('cpi', '2019-03', '2019-04-10', None, False, 79),
    ('cpi', '2019-04', '2019-05-10', None, False, 79),
    ('cpi', '2019-05', '2019-06-12', None, False, 79),
    ('cpi', '2019-06', '2019-07-11', None, False, 79),
    ('cpi', '2019-07', '2019-08-13', None, False, 79),
    ('cpi', '2019-08', '2019-09-12', None, False, 79),
    ('cpi', '2019-09', '2019-10-10', None, False, 79),
    ('cpi', '2019-10', '2019-11-13', None, False, 79),
    ('cpi', '2019-11', '2019-12-11', None, False, 79),
    ('cpi', '2019-12', '2020-01-14', None, False, 80),
    ('cpi', '2020-01', '2020-02-13', None, False, 80),
    ('cpi', '2020-02', '2020-03-11', None, False, 80),
    ('cpi', '2020-03', '2020-04-10', None, False, 80),
    ('cpi', '2020-04', '2020-05-12', None, False, 80),
    ('cpi', '2020-05', '2020-06-10', None, False, 80),
    ('cpi', '2020-06', '2020-07-14', None, False, 80),
    ('cpi', '2020-07', '2020-08-12', None, False, 80),
    ('cpi', '2020-08', '2020-09-11', None, False, 80),
    ('cpi', '2020-09', '2020-10-13', None, False, 80),
    ('cpi', '2020-10', '2020-11-12', None, False, 80),
    ('cpi', '2020-11', '2020-12-10', None, False, 80),
    ('cpi', '2020-12', '2021-01-13', None, False, 81),
    ('cpi', '2021-01', '2021-02-10', None, False, 81),
    ('cpi', '2021-02', '2021-03-10', None, False, 81),
    ('cpi', '2021-03', '2021-04-13', None, False, 81),
    ('cpi', '2021-04', '2021-05-12', None, False, 81),
    ('cpi', '2021-05', '2021-06-10', None, False, 81),
    ('cpi', '2021-06', '2021-07-13', None, False, 81),
    ('cpi', '2021-07', '2021-08-11', None, False, 81),
    ('cpi', '2021-08', '2021-09-14', None, False, 81),
    ('cpi', '2021-09', '2021-10-13', None, False, 81),
    ('cpi', '2021-10', '2021-11-10', None, False, 81),
    ('cpi', '2021-11', '2021-12-10', None, False, 81),
    ('cpi', '2021-12', '2022-01-12', None, False, 82),
    ('cpi', '2022-01', '2022-02-10', None, False, 82),
    ('cpi', '2022-02', '2022-03-10', None, False, 82),
    ('cpi', '2022-03', '2022-04-12', None, False, 82),
    ('cpi', '2022-04', '2022-05-11', None, False, 82),
    ('cpi', '2022-05', '2022-06-10', None, False, 82),
    ('cpi', '2022-06', '2022-07-13', None, False, 82),
    ('cpi', '2022-07', '2022-08-10', None, False, 82),
    ('cpi', '2022-08', '2022-09-13', None, False, 82),
    ('cpi', '2022-09', '2022-10-13', None, False, 82),
    ('cpi', '2022-10', '2022-11-10', None, False, 82),
    ('cpi', '2022-11', '2022-12-13', None, False, 82),
    ('cpi', '2022-12', '2023-01-12', None, False, 83),
    ('cpi', '2023-01', '2023-02-14', None, False, 83),
    ('cpi', '2023-02', '2023-03-14', None, False, 83),
    ('cpi', '2023-03', '2023-04-12', None, False, 83),
    ('cpi', '2023-04', '2023-05-10', None, False, 83),
    ('cpi', '2023-05', '2023-06-13', None, False, 83),
    ('cpi', '2023-06', '2023-07-12', None, False, 83),
    ('cpi', '2023-07', '2023-08-10', None, False, 83),
    ('cpi', '2023-08', '2023-09-13', None, False, 83),
    ('cpi', '2023-09', '2023-10-12', None, False, 83),
    ('cpi', '2023-10', '2023-11-14', None, False, 83),
    ('cpi', '2023-11', '2023-12-12', None, False, 83),
    ('cpi', '2023-12', '2024-01-11', None, False, 84),
    ('cpi', '2024-01', '2024-02-13', None, False, 84),
    ('cpi', '2024-02', '2024-03-12', None, False, 84),
    ('cpi', '2024-03', '2024-04-10', None, False, 84),
    ('cpi', '2024-04', '2024-05-15', None, False, 84),
    ('cpi', '2024-05', '2024-06-12', None, False, 84),
    ('cpi', '2024-06', '2024-07-11', None, False, 84),
    ('cpi', '2024-07', '2024-08-14', None, False, 84),
    ('cpi', '2024-08', '2024-09-11', None, False, 84),
    ('cpi', '2024-09', '2024-10-10', None, False, 84),
    ('cpi', '2024-10', '2024-11-13', None, False, 84),
    ('cpi', '2024-11', '2024-12-11', None, False, 84),
    ('cpi', '2024-12', '2025-01-15', None, False, 85),
    ('cpi', '2025-01', '2025-02-12', None, False, 85),
    ('cpi', '2025-02', '2025-03-12', None, False, 85),
    ('cpi', '2025-03', '2025-04-10', None, False, 85),
    ('cpi', '2025-04', '2025-05-13', None, False, 85),
    ('cpi', '2025-05', '2025-06-11', None, False, 85),
    ('cpi', '2025-06', '2025-07-15', None, False, 85),
    ('cpi', '2025-07', '2025-08-12', None, False, 85),
    ('cpi', '2025-08', '2025-09-11', None, False, 85),
    ('cpi', '2025-09', '2025-10-24', '2025-10-15', False, 86),
    ('cpi', '2025-11', '2025-12-18', '2025-12-10', False, 87),
    ('cpi', '2025-12', '2026-01-13', None, False, 88),
    ('cpi', '2026-01', '2026-02-13', '2026-02-11', False, 89),
    ('cpi', '2026-02', '2026-03-11', None, False, 88),
    ('cpi', '2026-03', '2026-04-10', None, False, 88),
    ('cpi', '2026-04', '2026-05-12', None, False, 88),
    ('cpi', '2026-05', '2026-06-10', None, False, 88),
    ('cpi', '2026-06', '2026-07-14', None, False, 88),
    ('cpi', '2026-07', '2026-08-12', None, False, 88),
    ('cpi', '2026-08', '2026-09-11', None, False, 90),
    ('cpi', '2026-09', '2026-10-14', None, True, 90),
    ('cpi', '2026-10', '2026-11-10', None, True, 90),
    ('cpi', '2026-11', '2026-12-10', None, True, 90),
    ('jobs', '2017-12', '2018-01-05', None, False, 91),
    ('jobs', '2018-01', '2018-02-02', None, False, 91),
    ('jobs', '2018-02', '2018-03-09', None, False, 91),
    ('jobs', '2018-03', '2018-04-06', None, False, 91),
    ('jobs', '2018-04', '2018-05-04', None, False, 91),
    ('jobs', '2018-05', '2018-06-01', None, False, 91),
    ('jobs', '2018-06', '2018-07-06', None, False, 91),
    ('jobs', '2018-07', '2018-08-03', None, False, 91),
    ('jobs', '2018-08', '2018-09-07', None, False, 91),
    ('jobs', '2018-09', '2018-10-05', None, False, 91),
    ('jobs', '2018-10', '2018-11-02', None, False, 91),
    ('jobs', '2018-11', '2018-12-07', None, False, 91),
    ('jobs', '2018-12', '2019-01-04', None, False, 92),
    ('jobs', '2019-01', '2019-02-01', None, False, 92),
    ('jobs', '2019-02', '2019-03-08', None, False, 92),
    ('jobs', '2019-03', '2019-04-05', None, False, 92),
    ('jobs', '2019-04', '2019-05-03', None, False, 92),
    ('jobs', '2019-05', '2019-06-07', None, False, 92),
    ('jobs', '2019-06', '2019-07-05', None, False, 92),
    ('jobs', '2019-07', '2019-08-02', None, False, 92),
    ('jobs', '2019-08', '2019-09-06', None, False, 92),
    ('jobs', '2019-09', '2019-10-04', None, False, 92),
    ('jobs', '2019-10', '2019-11-01', None, False, 92),
    ('jobs', '2019-11', '2019-12-06', None, False, 92),
    ('jobs', '2019-12', '2020-01-10', None, False, 93),
    ('jobs', '2020-01', '2020-02-07', None, False, 93),
    ('jobs', '2020-02', '2020-03-06', None, False, 93),
    ('jobs', '2020-03', '2020-04-03', None, False, 93),
    ('jobs', '2020-04', '2020-05-08', None, False, 93),
    ('jobs', '2020-05', '2020-06-05', None, False, 93),
    ('jobs', '2020-06', '2020-07-02', None, False, 93),
    ('jobs', '2020-07', '2020-08-07', None, False, 93),
    ('jobs', '2020-08', '2020-09-04', None, False, 93),
    ('jobs', '2020-09', '2020-10-02', None, False, 93),
    ('jobs', '2020-10', '2020-11-06', None, False, 93),
    ('jobs', '2020-11', '2020-12-04', None, False, 93),
    ('jobs', '2020-12', '2021-01-08', None, False, 94),
    ('jobs', '2021-01', '2021-02-05', None, False, 94),
    ('jobs', '2021-02', '2021-03-05', None, False, 94),
    ('jobs', '2021-03', '2021-04-02', None, False, 94),
    ('jobs', '2021-04', '2021-05-07', None, False, 94),
    ('jobs', '2021-05', '2021-06-04', None, False, 94),
    ('jobs', '2021-06', '2021-07-02', None, False, 94),
    ('jobs', '2021-07', '2021-08-06', None, False, 94),
    ('jobs', '2021-08', '2021-09-03', None, False, 94),
    ('jobs', '2021-09', '2021-10-08', None, False, 94),
    ('jobs', '2021-10', '2021-11-05', None, False, 94),
    ('jobs', '2021-11', '2021-12-03', None, False, 94),
    ('jobs', '2021-12', '2022-01-07', None, False, 95),
    ('jobs', '2022-01', '2022-02-04', None, False, 95),
    ('jobs', '2022-02', '2022-03-04', None, False, 95),
    ('jobs', '2022-03', '2022-04-01', None, False, 95),
    ('jobs', '2022-04', '2022-05-06', None, False, 95),
    ('jobs', '2022-05', '2022-06-03', None, False, 95),
    ('jobs', '2022-06', '2022-07-08', None, False, 95),
    ('jobs', '2022-07', '2022-08-05', None, False, 95),
    ('jobs', '2022-08', '2022-09-02', None, False, 95),
    ('jobs', '2022-09', '2022-10-07', None, False, 95),
    ('jobs', '2022-10', '2022-11-04', None, False, 95),
    ('jobs', '2022-11', '2022-12-02', None, False, 95),
    ('jobs', '2022-12', '2023-01-06', None, False, 96),
    ('jobs', '2023-01', '2023-02-03', None, False, 96),
    ('jobs', '2023-02', '2023-03-10', None, False, 96),
    ('jobs', '2023-03', '2023-04-07', None, False, 96),
    ('jobs', '2023-04', '2023-05-05', None, False, 96),
    ('jobs', '2023-05', '2023-06-02', None, False, 96),
    ('jobs', '2023-06', '2023-07-07', None, False, 96),
    ('jobs', '2023-07', '2023-08-04', None, False, 96),
    ('jobs', '2023-08', '2023-09-01', None, False, 96),
    ('jobs', '2023-09', '2023-10-06', None, False, 96),
    ('jobs', '2023-10', '2023-11-03', None, False, 96),
    ('jobs', '2023-11', '2023-12-08', None, False, 96),
    ('jobs', '2023-12', '2024-01-05', None, False, 97),
    ('jobs', '2024-01', '2024-02-02', None, False, 97),
    ('jobs', '2024-02', '2024-03-08', None, False, 97),
    ('jobs', '2024-03', '2024-04-05', None, False, 97),
    ('jobs', '2024-04', '2024-05-03', None, False, 97),
    ('jobs', '2024-05', '2024-06-07', None, False, 97),
    ('jobs', '2024-06', '2024-07-05', None, False, 97),
    ('jobs', '2024-07', '2024-08-02', None, False, 97),
    ('jobs', '2024-08', '2024-09-06', None, False, 97),
    ('jobs', '2024-09', '2024-10-04', None, False, 97),
    ('jobs', '2024-10', '2024-11-01', None, False, 97),
    ('jobs', '2024-11', '2024-12-06', None, False, 97),
    ('jobs', '2024-12', '2025-01-10', None, False, 98),
    ('jobs', '2025-01', '2025-02-07', None, False, 98),
    ('jobs', '2025-02', '2025-03-07', None, False, 98),
    ('jobs', '2025-03', '2025-04-04', None, False, 98),
    ('jobs', '2025-04', '2025-05-02', None, False, 98),
    ('jobs', '2025-05', '2025-06-06', None, False, 98),
    ('jobs', '2025-06', '2025-07-03', None, False, 98),
    ('jobs', '2025-07', '2025-08-01', None, False, 98),
    ('jobs', '2025-08', '2025-09-05', None, False, 98),
    ('jobs', '2025-09', '2025-11-20', '2025-10-03', False, 99),
    ('jobs', '2025-11', '2025-12-16', '2025-12-05', False, 99),
    ('jobs', '2025-12', '2026-01-09', None, False, 100),
    ('jobs', '2026-01', '2026-02-11', '2026-02-06', False, 101),
    ('jobs', '2026-02', '2026-03-06', None, False, 100),
    ('jobs', '2026-03', '2026-04-03', None, False, 100),
    ('jobs', '2026-04', '2026-05-08', None, False, 100),
    ('jobs', '2026-05', '2026-06-05', None, False, 100),
    ('jobs', '2026-06', '2026-07-02', None, False, 100),
    ('jobs', '2026-07', '2026-08-07', None, False, 100),
    ('jobs', '2026-08', '2026-09-04', None, False, 100),
    ('jobs', '2026-09', '2026-10-02', None, False, 100),
    ('jobs', '2026-10', '2026-11-06', None, True, 100),
    ('jobs', '2026-11', '2026-12-04', None, True, 100),
)

_ABSENT_ROWS = (
    # kind, reference month, expected date, actual date, status
    ('jobs', '2025-09', '2025-10-03', '2025-11-20', 'DELAYED'),
    ('cpi', '2025-09', '2025-10-15', '2025-10-24', 'DELAYED'),
    ('jobs', '2025-10', '2025-11-07', None, 'NOT_PUBLISHED'),
    ('cpi', '2025-10', '2025-11-13', None, 'NOT_PUBLISHED'),
    ('jobs', '2025-11', '2025-12-05', '2025-12-16', 'DELAYED'),
    ('cpi', '2025-11', '2025-12-10', '2025-12-18', 'DELAYED'),
    ('jobs', '2026-01', '2026-02-06', '2026-02-11', 'DELAYED'),
    ('cpi', '2026-01', '2026-02-11', '2026-02-13', 'DELAYED'),
)


_AS_OF = dt.date(2026, 10, 3)
"""The day the calendar was researched; a later date was still ahead."""


def _build() -> tuple[tuple[CalendarEvent, ...], tuple[AbsentExpected, ...],
                      tuple[OtherAnnouncement, ...]]:
    events: list[CalendarEvent] = []
    for kind, label, day, hhmm, relation, letter, source_kind, s, note, verified in _TESLA_ROWS:
        when, known = _stamp(day, hhmm)
        events.append(CalendarEvent(
            kind, label, when, known, _SOURCES[s], source_kind, note,
            status=NOT_YET_HELD if when.date() > _AS_OF else HELD,
            session_relation=relation, time_quality=letter, date_verified=verified))
    for day, hhmm, status, unscheduled, s, note in _FED_ROWS:
        when, known = _stamp(day, hhmm)
        events.append(CalendarEvent(
            "fomc", f"FOMC statement {day}", when, known, _SOURCES[s],
            "federal_reserve_statement_page" if status == HELD
            else "federal_reserve_calendar_page", note, status=status,
            unscheduled=unscheduled))
    for kind, month, day, delayed, future, s in _BLS_ROWS:
        when, known = _stamp(day, "08:30")
        name = "CPI" if kind == "cpi" else "Employment Situation"
        note = "08:30 from the BLS calendar's Time column (read from an Internet Archive copy)"
        if delayed:
            note += f"; DELAYED by a lapse in appropriations from {delayed}"
        if future:
            note += "; scheduled, not yet released; the date is from the BLS calendar only"
        events.append(CalendarEvent(
            kind, f"BLS {name} for {month}", when, known, _SOURCES[s],
            "bls_calendar_via_internet_archive", note,
            status=NOT_YET_HELD if future else HELD,
            delayed_from=dt.date.fromisoformat(delayed) if delayed else None))
    events.sort(key=lambda e: (e.when, e.kind))
    absent = tuple(AbsentExpected(kind, month, dt.date.fromisoformat(expected),
                                  dt.date.fromisoformat(actual) if actual else None, reason)
                   for kind, month, expected, actual, reason in _ABSENT_ROWS)
    other = []
    for day, hhmm, kind, s in _OTHER_ROWS:
        when, _ = _stamp(day, hhmm)
        other.append(OtherAnnouncement(
            when, f"FOMC {kind.replace('_', ' ')}", _SOURCES[s],
            "not a rate decision; excluded from every statistic and every control pool"))
    return tuple(events), absent, tuple(other)


EVENTS, ABSENT_EXPECTED, OTHER_ANNOUNCEMENTS = _build()
NOT_PUBLISHED = tuple(a for a in ABSENT_EXPECTED if a.reason == "NOT_PUBLISHED")
