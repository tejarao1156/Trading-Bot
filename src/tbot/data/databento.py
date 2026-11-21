"""Databento historical data, behind a hard spend ceiling.

The operator's account carries a **$125 grant and no live data licence**. Both
halves were measured rather than assumed, on 2026-09-17:

* Every live gateway refuses. ``opra-pillar.lsg.databento.com`` accepts the
  CRAM digest -- so the key is valid -- and answers ``A live data license is
  required to access OPRA.PILLAR``. The same for ``XNAS.BASIC``,
  ``XNAS.ITCH``, ``DBEQ.BASIC``, ``EQUS.MINI`` and ``EQUS.SUMMARY``.
* ``metadata.get_dataset_range`` for ``OPRA.PILLAR`` ended at
  ``2026-09-17T13:30Z`` while the clock read ``16:43Z``: historical runs
  **194 minutes** behind, against the 900s staleness the live chain already
  assumes.

So nothing in this module can serve the trading loop, and nothing here should
ever be wired into a cycle. It exists for the *learning* path, where the
measured defect is a backfill that grades a daily-bar proxy firing on 89.7% of
sessions instead of the twelve-minute rule that actually trades.

**The spend guard is the point of this module.** Everything else is a means of
reaching it. Four properties, each from a rule this repository has already paid
for:

*One door.* :func:`_request` is the only function that opens a socket to a
billable endpoint, and the ceiling is checked inside it. A guard the caller has
to remember to call is a guard that is one forgotten call from a bill; this one
cannot be bypassed without editing this file.

*Unknown is not zero.* A reservation is written **before** the request and is
counted as spent from that moment. If the process dies mid-download the row
stays ``RESERVED`` and keeps counting at its reservation, because an
interrupted request has already cost whatever the vendor delivered and we no
longer have any way to learn what that was.

*Settling is not measuring.* The vendor returns no per-request charge, so a
completed request settles at what it **reserved**, and a ``SETTLED`` row counts
at the larger of the two columns. Copying the estimate into ``settled_usd``
used to hand the margin back the moment a request finished -- the headroom
existed precisely because the estimate might be low -- and made the summary
print "estimates ran 1.00x" off a ratio of a number to itself.

*The estimate is not the charge.* ``metadata.get_cost`` prices a query from its
expected byte count, and the bill follows the bytes actually delivered. The
reservation therefore holds ``estimate * DEFAULT_MARGIN``, so an underestimate
eats headroom rather than breaching the ceiling.

*The total is never cached.* :func:`spent_usd` reads the ledger on every call.
A total held in memory is wrong the moment a second process spends, and this
one is designed to be run from a CLI beside a live service.

*Disk is a budget too.* The cache sits on the disk the bot writes its database
and logs to. :meth:`DatabentoClient.billable` refuses a download that would leave
less than :data:`DISK_FLOOR_BYTES` free, sized from the request's window and a
stated bytes-a-day figure for its schema (:data:`SCHEMA_BYTES_PER_DAY`; a schema
with no figure is refused as "cannot size"), and writes the refusal to the ledger
as a ``REFUSED`` row beside the ones the money ceiling writes. It runs after the
free price check and before the reservation, so a refused download holds no
budget. It does not account for requests in flight: two fetches started together
can both pass.

*A cached query is never bought again, in either stored form.* New downloads are
kept as ``NAME.bin.gz`` (the vendor's bytes, compressed with the standard
library); the three sessions bought before that are plain ``NAME.bin``. The
lookup tries both. The file name comes from :func:`_fingerprint` and that
function must never change for a query already bought, so nothing about the
cache, and no request parameter, is part of it. A cache file that cannot be
read is an error, not a miss: a miss spends money.

Free endpoints -- ``metadata.list_datasets``, ``metadata.get_cost``,
``metadata.get_dataset_range``, ``metadata.get_dataset_condition`` -- do not
reserve, because they deliver no data to be billed for. They still go through
the same session so that a failure looks the same everywhere.

Arming is a host action, exactly as it is for the venue adapter
(``broker/webull.py``): ``TBOT_ALLOW_DATABENTO`` is read from the environment
**as it was before** ``load_dotenv`` ran, so a key sitting in ``.env`` can never
by itself start spending the operator's money on an unattended restart.
``databento_cli._open`` reads it as the first thing it does, before its own
``load_dotenv()`` call, so the verdict cannot depend on what order the rest of
that function is written in. And unlike the ceiling, that verdict used to stop
at the CLI: :meth:`DatabentoClient.billable` never checked it, so a caller
that built this class directly -- skipping the CLI's check entirely, not just
reordering it -- spent regardless of the host's answer. ``billable`` now
refuses whenever it was constructed with ``armed=False``, so the property
holds at the one door, not only at the one script that happens to check first.
"""

from __future__ import annotations

import datetime as dt
import gzip
import hashlib
import json
import logging
import math
import os
import shutil
import sqlite3
import zlib
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from tbot.storage.db import utcnow_iso, write_lock

log = logging.getLogger(__name__)

__all__ = [
    "COMPRESSED_SUFFIX",
    "DISK_FLOOR_BYTES",
    "SCHEMA_BYTES_PER_DAY",
    "BudgetExceeded",
    "CacheUnreadable",
    "DatabentoClient",
    "DatabentoUnavailable",
    "DiskFloorRefused",
    "Reservation",
    "SpendSummary",
    "allow_databento",
    "api_key",
    "spent_usd",
    "summarise_spend",
]

HIST_BASE = "https://hist.databento.com/v0"

DEFAULT_MARGIN = 1.25
"""How much more than the estimate a reservation holds.

``get_cost`` prices the *expected* byte count and the invoice follows the bytes
actually delivered, so the two can disagree. A quarter is not a measurement --
no drift has been observed yet, because nothing has been downloaded yet -- it
is deliberate slack in the conservative direction. It can be replaced only
by a ratio measured against the invoice, and nothing reads the invoice yet, so
:func:`summarise_spend` reports that ratio as ``None`` rather than inventing one.
"""

COMPRESSED_SUFFIX = ".gz"
"""Appended to ``NAME.bin`` to name a download's compressed twin.

:mod:`tbot.research.opra_cache` reads the same string. The two may not import
each other (the reader must not be one import from the spend guard), so
``test_the_vendor_cache_and_the_reader_agree_on_the_compressed_name`` pins both.
"""

GZIP_LEVEL = 6
"""zlib level for a stored download. Level 9 costs time for little size."""

DISK_FLOOR_BYTES = 15 * 1024**3
"""The least free space a purchase may leave behind: 15 GiB.

GiB, the larger reading of "15 GB", so a refusal errs on the safe side. The
cache is on the same disk as the bot's database and logs.
"""

SIZE_MARGIN = 1.25
"""Applied to every measured bytes-a-day figure below. The same 1.25 the money
reservation uses (:data:`DEFAULT_MARGIN`), kept as its own number so a change to
the money margin does not silently change the disk estimate."""

_LEDGER_BYTES_PER_DAY = {
    "cbbo-1m": 376_600_000,
    "definition": 4_900_000,
    "ohlcv-1m": max(40_700_000 / 730, 110_800_000 / 2208),
}
"""Bytes of plain CSV a request received, per calendar day, as the ledger
recorded them (``databento_spend.bytes_received``, read read-only by the
reviewer on 17 Nov 2026). The largest seen for each schema:

* ``cbbo-1m``: 44 single-day pulls, mean 232 MB, largest 376.6 MB.
* ``definition``: mean 3.0 MB, largest 4.9 MB.
* ``ohlcv-1m``: only two pulls, of 730 and 2,208 calendar days, 40.7 MB and
  110.8 MB. Bytes a calendar day from each; the larger is kept. A calendar-day
  average undercounts one trading day by about 7/5, which is kilobytes against a
  15 GiB floor.

These are what was measured on this account, on these symbols, in this period.
They are not a property of the vendor.
"""

SCHEMA_BYTES_PER_DAY = {schema: math.ceil(per_day * SIZE_MARGIN)
                        for schema, per_day in _LEDGER_BYTES_PER_DAY.items()}
"""Stated size of one calendar day of one request, by schema, in bytes.

The ledger maxima above times :data:`SIZE_MARGIN`. A schema not in this table
has no stated size, and a request for one is refused as "cannot size" rather
than charged a figure borrowed from another schema: the first version of this
guard charged every schema 300 MB a day, which called a 40.7 MB bar pull 219 GB
and let 11 of 44 quote days through under-sized. The figures assume no gain from
compression, since no ratio has been measured on a real session.
"""

DISK_REFUSAL_PREFIX = "refused for disk: "
"""Starts the ``detail`` of every ledger row the disk floor writes, so the summary
can count those apart from refusals at the money ceiling."""

FREE_ENDPOINTS = frozenset({
    "metadata.list_datasets",
    "metadata.list_publishers",
    "metadata.list_schemas",
    "metadata.get_cost",
    "metadata.get_dataset_range",
    "metadata.get_dataset_condition",
})
"""Endpoints that deliver no market data and are therefore not billed.

Listed rather than inferred. An endpoint absent from this set is treated as
billable, so a new one added carelessly reserves budget instead of spending it
silently -- the failure that costs nothing.
"""


class DatabentoUnavailable(RuntimeError):
    """No key, or not armed on this host. Never carries the key's value."""


class BudgetExceeded(RuntimeError):
    """The ceiling would be passed. Raised *before* the request is issued."""


class DiskFloorRefused(BudgetExceeded):
    """The download would leave less than :data:`DISK_FLOOR_BYTES` free.

    A subclass of :class:`BudgetExceeded` on purpose: the operator CLI already
    catches that, prints "refused: <reason>" and exits 4, so a disk refusal
    reads as the refusal it is and not as a traceback.
    """


class CacheUnreadable(DatabentoUnavailable):
    """A cache file exists and cannot be read. Nothing was bought.

    A subclass of :class:`DatabentoUnavailable`, which the CLI already catches.
    Reading the file as a miss would buy the same query again.
    """


# --------------------------------------------------------------- credentials
def allow_databento(env: Mapping[str, str]) -> bool:
    """Is this host armed to spend money at Databento?

    ``env`` is the process environment *before* ``load_dotenv`` merged the
    operator's file into it, for the reason spelled out in
    :func:`tbot.broker.webull.webull_enabled`: credentials may come from a
    file, but the switch that lets them spend may not. One spelling of "on"
    across this system.
    """
    return env.get("TBOT_ALLOW_DATABENTO", "").strip().lower() in (
        "1", "true", "yes")


def api_key(env: Mapping[str, str] | None = None) -> str | None:
    """The key, or ``None``. Its value is never logged or rendered.

    Both spellings are accepted because the operator's file used the bare
    ``DATABENTO`` before the conventional name existed, and a key that is
    present under the wrong name is not a reason to behave as though there is
    none.
    """
    source = os.environ if env is None else env
    for name in ("DATABENTO_API_KEY", "DATABENTO"):
        value = (source.get(name) or "").strip()
        if value:
            return value
    return None


# -------------------------------------------------------------- the ledger
@dataclass(frozen=True, slots=True)
class Reservation:
    """A row held open while a billable request is in flight."""

    row_id: int
    estimate_usd: float
    reserved_usd: float
    fingerprint: str


@dataclass(frozen=True, slots=True)
class SpendSummary:
    """What has been spent, and how well the estimates held up."""

    budget_usd: float
    settled_usd: float
    reserved_usd: float
    """Reservations that never settled. Counted as spent, never as zero."""
    requests: int
    refused: int
    """Refusals at the money ceiling."""
    margin_realised: float | None
    """Charged over estimated, where a charge was *measured*.

    Always ``None`` today: the vendor returns no per-request charge and nothing
    reads the invoice, so there is no measured charge to divide. It used to be
    ``settled / estimate`` with ``settled`` copied from ``estimate``, which
    printed "estimates ran 1.00x" as though that had been observed.
    """
    refused_disk: int = 0
    """Refusals by the disk floor. Not counted in :attr:`refused`: nothing here
    says the ceiling was reached."""

    @property
    def spent_usd(self) -> float:
        return self.settled_usd + self.reserved_usd

    @property
    def remaining_usd(self) -> float:
        return max(0.0, self.budget_usd - self.spent_usd)

    def describe(self) -> str:
        parts = [f"${self.spent_usd:.4f} of ${self.budget_usd:.2f} spent",
                 f"${self.remaining_usd:.4f} left",
                 f"{self.requests} request(s)"]
        if self.reserved_usd:
            parts.append(f"${self.reserved_usd:.4f} unsettled (counted as spent)")
        if self.refused:
            parts.append(f"{self.refused} refused at the ceiling")
        if self.refused_disk:
            parts.append(f"{self.refused_disk} refused for disk")
        if self.margin_realised is not None:
            parts.append(f"estimates ran {self.margin_realised:.2f}x")
        return "; ".join(parts)


def spent_usd(conn: sqlite3.Connection) -> float:
    """Everything committed so far, read from disk, never cached.

    A ``RESERVED`` row counts at what it reserved. That is the whole point: a
    request whose outcome we never learned has still been served, and reading
    it as zero is how a ceiling gets passed while the ledger looks healthy.

    A ``SETTLED`` row counts at the larger of what it reserved and what it
    settled at, because no settlement here is a measured charge (see
    :meth:`DatabentoClient.billable`). The six rows on the live ledger on
    2026-09-23 were settled at the estimate by the old code: $1.9564 counted
    against the $2.4455 they had reserved.
    """
    row = conn.execute(
        "SELECT COALESCE(SUM(CASE "
        "  WHEN state = 'SETTLED' "
        "    THEN MAX(COALESCE(settled_usd, 0.0), reserved_usd) "
        "  WHEN state = 'RESERVED' THEN reserved_usd "
        "  ELSE 0 END), 0.0) FROM databento_spend"
    ).fetchone()
    return float(row[0] or 0.0)


def summarise_spend(conn: sqlite3.Connection, budget_usd: float) -> SpendSummary:
    """The ledger, totalled by state, for the CLI and the dashboard.

    Totals exactly what :func:`spent_usd` enforces. A summary that showed more
    headroom than the guard grants would be the guard lying to its operator.
    """
    settled, reserved, requests, refused, refused_disk = 0.0, 0.0, 0, 0, 0
    for state, res, act, detail in conn.execute(
            "SELECT state, reserved_usd, settled_usd, detail "
            "FROM databento_spend").fetchall():
        if state == "SETTLED":
            settled += max(float(act or 0.0), float(res or 0.0))
            requests += 1
        elif state == "RESERVED":
            reserved += float(res or 0.0)
            requests += 1
        elif state == "REFUSED":
            if str(detail or "").startswith(DISK_REFUSAL_PREFIX):
                refused_disk += 1
            else:
                refused += 1
    return SpendSummary(
        budget_usd=float(budget_usd), settled_usd=settled, reserved_usd=reserved,
        requests=requests, refused=refused, refused_disk=refused_disk,
        # No charge is measured anywhere (see `billable`), so no ratio exists.
        margin_realised=None)


def _fingerprint(endpoint: str, params: Mapping[str, Any]) -> str:
    """A stable hash of one request, for the cache and for reading the ledger.

    Not a uniqueness constraint. Two identical requests are two real charges.
    """
    blob = json.dumps({"endpoint": endpoint, "params": dict(sorted(params.items()))},
                      sort_keys=True, default=str)
    return hashlib.sha256(blob.encode()).hexdigest()[:32]


# --------------------------------------------------------------- the client
class DatabentoClient:
    """Historical Databento, with the ceiling wired into the only door out.

    ``conn`` is the bot's SQLite store; the ledger lives there so that a
    dashboard reading the same file sees the same total the guard enforced.
    ``cache_dir`` makes a repeated query free -- which matters more than it
    sounds, because developing a backfill means running it more than once and
    the vendor bills every time.

    ``armed`` decides whether :meth:`billable` may spend. ``None`` (the
    default, and the value every caller passed before this parameter existed)
    leaves the door unguarded: ``_status`` and ``_price`` build a client only
    to read the ledger or call the free ``estimate_usd``, never ``billable``,
    so they have no arming verdict to report, and a caller that stubs
    ``_get`` to test the ceiling has no host to speak for either. ``False``
    refuses every ``billable`` call with :class:`DatabentoUnavailable`, at
    the one door itself, rather than trusting every present and future caller
    to check ``allow_databento`` before reaching it -- see the "one door"
    paragraph above, which this makes true of arming as well as the ceiling.
    ``databento_cli._open`` computes it once, from the environment as it
    stood before ``load_dotenv`` ran, and passes it here.
    """

    def __init__(self, conn: sqlite3.Connection, *, budget_usd: float,
                 key: str | None = None, cache_dir: str | Path | None = None,
                 env: Mapping[str, str] | None = None,
                 margin: float = DEFAULT_MARGIN,
                 timeout_s: float = 120.0,
                 armed: bool | None = None) -> None:
        self._conn = conn
        self._budget = float(budget_usd)
        self._margin = float(margin)
        self._timeout = float(timeout_s)
        self._key = key if key is not None else api_key(env)
        self._cache = Path(cache_dir) if cache_dir else None
        if self._cache is not None:
            self._cache.mkdir(parents=True, exist_ok=True)
        self._armed = armed

    # ---------------------------------------------------------- reporting
    def summary(self) -> SpendSummary:
        return summarise_spend(self._conn, self._budget)

    # ------------------------------------------------------------- guard
    def _require_key(self) -> str:
        if not self._key:
            raise DatabentoUnavailable(
                "no Databento key: set DATABENTO_API_KEY in .env")
        return self._key

    def _ledger_row(self, endpoint: str, params: Mapping[str, Any],
                    estimate: float) -> tuple[Any, ...]:
        """The columns every ledger row for one request shares.

        The window is written as aware UTC text (:func:`_ledger_stamp`). What is SENT is not
        touched: the request's fingerprint names the cache file, and a different parameter
        spelling would re-buy a download already held.
        """
        return (endpoint, _fingerprint(endpoint, params), params.get("dataset"),
                params.get("schema"), str(params.get("symbols", ""))[:200],
                _ledger_stamp(params.get("start", "")), _ledger_stamp(params.get("end", "")),
                estimate, estimate * self._margin)

    def _insert_refused(self, row: tuple[Any, ...], detail: str) -> None:
        """Write one ``REFUSED`` row. The caller owns the transaction, if any."""
        self._conn.execute(
            "INSERT INTO databento_spend (requested_at, endpoint, "
            "fingerprint, dataset, schema_name, symbols, start_at, "
            "end_at, estimate_usd, reserved_usd, state, detail) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,'REFUSED',?)",
            (utcnow_iso(), *row, detail))

    def _check_disk_floor(self, endpoint: str, params: Mapping[str, Any],
                          estimate: float) -> None:
        """Refuse a download that would leave under :data:`DISK_FLOOR_BYTES` free.

        Runs before the reservation, so a refused download holds no budget, and
        writes the reason to the ledger beside the ceiling's own refusals.

        The size is the request's window in calendar days times the stated bytes
        a day for its schema (:data:`SCHEMA_BYTES_PER_DAY`). Two things are
        refused as "cannot size", not guessed: a schema with no stated size and
        a window that cannot be read. A client with no cache directory stores
        nothing, so there is nothing to protect; the CLI always sets one.

        **No accounting for requests in flight.** The free space is read once,
        here, and nothing reserves it. Two fetches started together each see the
        same free space and can both pass. The floor is a guard against one
        careless purchase, not a lock.
        """
        if self._cache is None:
            return
        schema = params.get("schema")
        per_day = SCHEMA_BYTES_PER_DAY.get(schema) if isinstance(schema, str) else None
        days = _window_days(params)
        if per_day is None:
            reason = (f"cannot size this request: schema {schema!r} has no stated "
                      f"size (stated for: {', '.join(sorted(SCHEMA_BYTES_PER_DAY))}), "
                      f"so no estimate of the disk it needs exists")
        elif days is None:
            reason = (f"cannot size this request: start={params.get('start')!r} "
                      f"and end={params.get('end')!r} are not a readable window, "
                      f"so no estimate of the disk it needs exists")
        else:
            free = _free_bytes(self._cache)
            need = math.ceil(days * per_day)
            left = free - need
            if left >= DISK_FLOOR_BYTES:
                return
            reason = (f"would leave {_human(left)} free on the disk holding "
                      f"{self._cache}, under the {_human(DISK_FLOOR_BYTES)} floor "
                      f"({_human(free)} free now; {days} day(s) of {schema} sized "
                      f"at {_human(need)}, with no gain from compression assumed)")
        with write_lock():
            self._insert_refused(self._ledger_row(endpoint, params, estimate),
                                 f"{DISK_REFUSAL_PREFIX}{reason}")
        raise DiskFloorRefused(f"refusing {endpoint}: {reason}. Nothing was requested.")

    def _reserve(self, endpoint: str, params: Mapping[str, Any],
                 estimate: float) -> Reservation:
        """Hold budget for a request, or refuse before it is issued.

        The refusal is written to the ledger too. An operator who finds the
        backfill stopped should be able to read *why* out of the same table
        that stopped it, rather than out of a log that may have rotated.
        """
        reserved = estimate * self._margin
        fp = _fingerprint(endpoint, params)
        row = self._ledger_row(endpoint, params, estimate)
        # The read and the write are one transaction, or the ceiling is two
        # spenders wide. Found by the blind audit (REST survivor 30): the total
        # was read, then the row inserted, as two autocommit statements, and
        # `write_lock` is a *process-local* RLock -- two CLI fetches both read
        # $0, both fitted, and $1.50 committed against a $1.00 ceiling.
        # `BEGIN IMMEDIATE` takes SQLite's write lock on the file before the
        # read, so a second process waits (busy_timeout) and then reads a
        # total that includes this row. The RLock still serialises threads
        # sharing this connection, which one transaction cannot do alone.
        with write_lock():
            # Outside the `try`: if this fails nothing here began a
            # transaction, so there is nothing of ours to roll back.
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                already = spent_usd(self._conn)
                if already + reserved > self._budget:
                    self._insert_refused(
                        row,
                        f"would take the total to ${already + reserved:.4f} "
                        f"against a ceiling of ${self._budget:.2f}")
                    cur = None
                else:
                    cur = self._conn.execute(
                        "INSERT INTO databento_spend (requested_at, endpoint, "
                        "fingerprint, dataset, schema_name, symbols, start_at, "
                        "end_at, estimate_usd, reserved_usd, state) "
                        "VALUES (?,?,?,?,?,?,?,?,?,?,'RESERVED')",
                        (utcnow_iso(), *row))
                self._conn.execute("COMMIT")
            except BaseException:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise
        if cur is None:
            raise BudgetExceeded(
                f"refusing {endpoint}: ${already:.4f} already committed, this "
                f"would reserve ${reserved:.4f}, ceiling is ${self._budget:.2f}. "
                f"Nothing was requested.")
        log.info("databento: reserved $%.4f for %s (committed $%.4f of $%.2f)",
                 reserved, endpoint, already + reserved, self._budget)
        return Reservation(int(cur.lastrowid or 0), estimate, reserved, fp)

    def _settle(self, res: Reservation, *, cost: float, nbytes: int,
                state: str = "SETTLED", detail: str | None = None) -> None:
        with write_lock():
            self._conn.execute(
                "UPDATE databento_spend SET state = ?, settled_usd = ?, "
                "bytes_received = ?, settled_at = ?, detail = ? WHERE id = ?",
                (state, cost, nbytes, utcnow_iso(), detail, res.row_id))

    # -------------------------------------------------------------- HTTP
    def _get(self, endpoint: str, params: Mapping[str, Any]) -> httpx.Response:
        """The only socket in this module. Nothing reaches Databento but here."""
        key = self._require_key()
        with httpx.Client(timeout=self._timeout) as client:
            return client.get(f"{HIST_BASE}/{endpoint}", params=params,
                              auth=(key, ""))

    def free(self, endpoint: str, **params: Any) -> Any:
        """Call a metadata endpoint that delivers no billable data."""
        if endpoint not in FREE_ENDPOINTS:
            raise ValueError(
                f"{endpoint} is not in FREE_ENDPOINTS; route it through "
                f"`billable` so it is reserved against the ceiling")
        r = self._get(endpoint, params)
        r.raise_for_status()
        return r.json()

    def estimate_usd(self, **params: Any) -> float:
        """What ``get_cost`` says this query costs. Free, and always exact-ish.

        Called before every billable request, which is what lets the ceiling be
        enforced ahead of the spend rather than discovered after it.
        """
        return float(self.free("metadata.get_cost", **params))

    def billable(self, endpoint: str, **params: Any) -> bytes:
        """Issue a billable request, or refuse. Returns the raw body.

        Order matters and is the whole guarantee: price it (free), reserve it,
        *then* open the socket. A crash at any point after the reservation
        leaves a row that counts against the ceiling until something proves it
        cost less.
        """
        if endpoint in FREE_ENDPOINTS:
            raise ValueError(f"{endpoint} is free; call `free` instead")
        if self._armed is False:
            raise DatabentoUnavailable(
                "not armed on this host: TBOT_ALLOW_DATABENTO must be truthy "
                "in the real process environment, not merely in .env -- see "
                "`allow_databento`. Refused before touching the cache, the "
                "ledger or the vendor.")

        cached = self._cached(endpoint, params)
        if cached is not None:
            log.info("databento: %s served from cache, $0.00", endpoint)
            return cached

        estimate = self.estimate_usd(
            **{k: v for k, v in params.items() if k != "encoding"})
        self._check_disk_floor(endpoint, params, estimate)
        res = self._reserve(endpoint, params, estimate)
        try:
            r = self._get(endpoint, params)
            r.raise_for_status()
            body = r.content
        except Exception as exc:
            # The request may or may not have been served. Unknown is not zero:
            # the reservation stands, and the row records why it never settled.
            self._settle(res, cost=res.reserved_usd, nbytes=0, state="RESERVED",
                         detail=f"{type(exc).__name__}: request did not complete")
            raise
        # Settled at the *reservation*, not the estimate. Nothing here learns
        # what the vendor charged, and the margin is the allowance for the
        # estimate being low; releasing it on completion (as this did until
        # the blind audit's REST survivor 31) counted estimates as charges.
        self._settle(res, cost=res.reserved_usd, nbytes=len(body),
                     detail="held at the reservation: the vendor returns no "
                            "per-request charge to read, so none was measured")
        self._store(endpoint, params, body)
        return body

    # ------------------------------------------------------------- cache
    def _path(self, endpoint: str, params: Mapping[str, Any]) -> Path | None:
        """The plain name: ``<endpoint>.<fingerprint>.bin``.

        The only name the first three downloads carry. The compressed twin is
        this plus :data:`COMPRESSED_SUFFIX`; see :meth:`_compressed_path`.
        """
        if self._cache is None:
            return None
        return self._cache / f"{endpoint}.{_fingerprint(endpoint, params)}.bin"

    def _compressed_path(self, endpoint: str,
                         params: Mapping[str, Any]) -> Path | None:
        p = self._path(endpoint, params)
        return None if p is None else p.with_name(p.name + COMPRESSED_SUFFIX)

    def _cached(self, endpoint: str, params: Mapping[str, Any]) -> bytes | None:
        """The stored body in either form, or ``None`` when the query is new.

        Plain first, then compressed. A file that is there and cannot be read
        raises :class:`CacheUnreadable`: returning ``None`` would buy the query
        again to paper over a fault.
        """
        p = self._path(endpoint, params)
        if p is not None and p.exists() and p.stat().st_size > 0:
            return p.read_bytes()
        z = self._compressed_path(endpoint, params)
        if z is not None and z.exists() and z.stat().st_size > 0:
            try:
                body = gzip.decompress(z.read_bytes())
            except (OSError, EOFError, zlib.error) as exc:
                raise CacheUnreadable(
                    f"cache file {z.name} exists and cannot be read "
                    f"({type(exc).__name__}: {exc}); the query was NOT bought "
                    f"again. Inspect or remove the file by hand.") from exc
            return body or None
        return None

    def _store(self, endpoint: str, params: Mapping[str, Any],
               body: bytes) -> None:
        """Keep the body, compressed, under the compressed name.

        Written to a ``.tmp`` and renamed, so a reader never sees half a file.
        No plain copy is written: a plain 225 MB file beside its own
        compressed one is the disk use this exists to avoid.
        """
        target = self._compressed_path(endpoint, params)
        if target is None:
            return
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_bytes(gzip.compress(body, compresslevel=GZIP_LEVEL, mtime=0))
        tmp.replace(target)


def _free_bytes(path: Path) -> int:
    """Free space on the disk holding ``path``, as the floor reads it.

    One function so the test suite can replace the floor's reader by name
    (``tests/conftest.py``) and leave ``shutil.disk_usage`` alone.
    """
    return shutil.disk_usage(path).free


def _human(nbytes: float) -> str:
    """GiB from one up, MB below it, so a 50 MB estimate does not read "0.0 GiB"."""
    if abs(nbytes) >= 1024**3:
        return f"{nbytes / 1024**3:.1f} GiB"
    return f"{nbytes / 1e6:.1f} MB"


def _ledger_stamp(value: Any) -> str:
    """One end of a request window as the ledger records it: aware UTC text, as the vendor read it.

    DATA-9 (20 Nov 2026): 24 of 125 windows in ``databento_spend`` had no zone. Ids 1-6 are
    ``2026-09-16T13:30`` (a time with no offset, bought before ``timeseries_params`` refused one),
    ids 44-61 are ``2018-09-04`` (a bare calendar day, which ``timeseries_params`` still sends as
    typed). Every NEW row now carries an offset. The vendor reads an unmarked time as UTC (its
    documentation: "Assumes UTC as timezone unless otherwise specified"), so a time with no offset
    is recorded as that time in UTC and a bare day as that day's UTC midnight. That records how the
    vendor read the request; it does not decide a zone for whoever typed it (CLAUDE.md section 1: a
    naive datetime is an error, and ``timeseries_params`` still refuses one). Text that is not a time
    at all is kept as it came and not turned into a date: unknown is not zero. **The 24 old rows are
    not rewritten** -- the ledger is the record of what was bought. The vendor's documented reading
    applies to what they were sent as, but what each was TYPED as was not verified.
    """
    if isinstance(value, dt.datetime):
        when = value
    else:
        text = str(value).strip()
        try:
            when = dt.datetime.fromisoformat(text)
        except ValueError:
            return str(value)
    if when.tzinfo is None or when.utcoffset() is None:
        when = when.replace(tzinfo=dt.UTC)
    return when.astimezone(dt.UTC).isoformat()


def _parse_stamp(value: Any) -> dt.datetime | None:
    """A window end as a datetime, or ``None``. A zone-less time reads as UTC.

    Only the length of the window matters here, so a zone-less stamp (the form
    the six purchases on the ledger used) is taken as UTC rather than refused.
    """
    if isinstance(value, dt.datetime):
        when = value
    elif isinstance(value, str):
        try:
            when = dt.datetime.fromisoformat(value.strip())
        except ValueError:
            return None
    else:
        return None
    return when if when.tzinfo is not None else when.replace(tzinfo=dt.UTC)


def _window_days(params: Mapping[str, Any]) -> int | None:
    """Whole days a request spans, rounded up, at least one. ``None`` if unreadable.

    Calendar days, so a weekend inside the window is counted: the estimate errs
    large, which is the safe side for a floor.
    """
    start, end = _parse_stamp(params.get("start")), _parse_stamp(params.get("end"))
    if start is None or end is None or end <= start:
        return None
    return max(1, math.ceil((end - start) / dt.timedelta(days=1)))


def timeseries_params(dataset: str, symbols: str, schema: str,
                      start: dt.datetime | str, end: dt.datetime | str, *,
                      stype_in: str = "raw_symbol",
                      encoding: str = "csv") -> dict[str, Any]:
    """The parameter set both ``get_cost`` and ``timeseries.get_range`` take.

    One builder for both so an estimate can never be priced against a different
    query than the one that is issued -- which would make the ceiling advisory.

    ``start`` and ``end`` must say which zone they are in. A naive datetime, or
    a string carrying a time but no offset, raises ``ValueError`` before
    anything is priced: ``2026-09-21T09:30`` is a session open to whoever
    typed it and 05:30 Eastern to a vendor reading it as UTC, and paying for
    the wrong four hours is how that disagreement would surface. Aware values
    are sent as the same instant in UTC, with its offset written out. A bare
    date (``2026-09-11``) names a calendar day rather than an instant, has no
    hour to misplace, and passes through as typed.
    """
    return {"dataset": dataset, "symbols": symbols, "schema": schema,
            "start": _utc_stamp(start, "start"),
            "end": _utc_stamp(end, "end"),
            "stype_in": stype_in, "encoding": encoding}


def _utc_stamp(value: dt.datetime | str, name: str) -> str:
    """One end of a query window as an explicit UTC stamp, or ``ValueError``.

    Found by the blind audit (REST survivor 33): strings were passed through
    untouched and naive datetimes ``isoformat``-ed without an offset, so every
    purchase on the live ledger (six, read 2026-09-23) went out as, e.g.,
    ``2026-09-16T13:30`` with the zone left to the vendor.
    """
    if isinstance(value, str):
        text = value.strip()
        try:
            dt.date.fromisoformat(text)
        except ValueError:
            pass
        else:
            return text                     # a calendar day, not an instant
        try:
            when = dt.datetime.fromisoformat(text)
        except ValueError as exc:
            raise ValueError(
                f"{name}={value!r} is not an ISO date or timestamp") from exc
    else:
        when = value
    if when.tzinfo is None or when.utcoffset() is None:
        raise ValueError(
            f"{name}={value!r} has no time zone. Write the offset -- "
            f"'2026-09-17T13:30:00Z' or '2026-09-17T09:30:00-04:00' -- "
            f"rather than let the vendor choose which hours are bought.")
    return when.astimezone(dt.UTC).isoformat()
