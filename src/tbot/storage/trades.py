"""The trade ledger: the event log the portfolio is rebuilt from.

`Portfolio`'s own docstring promises *"Account state derived from fills…
everything else is replayed, so two portfolios fed the same fills are
identical."* Nothing replayed them. `Portfolio(starting_cash=…)` was constructed
fresh on every start, no fill was ever written to disk, `Portfolio.replay` had no
caller, and the simulator's `reconcile()` returned its own in-memory dict — empty
after a process restart, and discarded by the engine anyway.

So **every restart silently reset the book to its starting cash and zero
positions.** The service log shows six real process restarts across four days
while `checkpoint.json` reported `"restarts": 0`, because the checkpoint stored a
*count* of open positions rather than the positions. For a run whose product is
the collected data, one crash erased the evidence.

This module closes that. Every fill is written as an event, and the portfolio is
replayed from those events at startup. Two properties make it safe:

**Idempotent on a natural key.** Each fill carries `"{order idempotency key}:{leg
index}"`, so a retried cycle, a duplicate submit, or a replay running twice
cannot produce a second position. This is the same discipline `storage/history.py`
already uses for chain snapshots.

**Replay is pure.** Rebuilding state re-applies fills to a `Portfolio` and does
nothing else — it submits no order and calls no model. That is a standing rule
here, and it is what makes restart recovery safe to run unconditionally at boot.

Writes never raise. A ledger failure is recorded and the cycle continues, because
a cycle that dies on a bookkeeping error is worse than one that trades with an
incomplete log — but note the asymmetry deliberately: the write is best-effort,
while the *read* at startup is authoritative.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import sqlite3

from tbot.broker.base import VENUE_UNKNOWN, Fill, PlacedOrder
from tbot.storage.db import (
    NO_CANDIDATE,
    REJECTION_KEY,
    STAGE_ERROR,
    has_column,
    looks_like_a_raised_stage,
    utcnow_iso,
    write_lock,
)

log = logging.getLogger(__name__)

__all__ = [
    "account_curve",
    "load_fills",
    "order_key_for",
    "rebuild_portfolio",
    "record_account_snapshot",
    "record_decision",
    "record_order",
    "record_rejection",
]


def _parse_occ(occ: str) -> tuple[str, dt.date, str, float]:
    """Split an OCC symbol into root, expiry, right and strike.

    The layout is fixed width from the right: 8 digits of strike in thousandths,
    one character for the right, six for the date. Parsing from the right rather
    than the left is what makes it safe for roots of differing length.
    """
    body = occ[-15:]
    root = occ[: len(occ) - 15] or "TSLA"
    expiry = dt.datetime.strptime(body[:6], "%y%m%d").date()
    right = body[6]
    strike = int(body[7:]) / 1000.0
    return root, expiry, right, strike


def _contract_id(conn: sqlite3.Connection, occ: str, underlying: str,
                 now: str) -> int | None:
    """Upsert the contract dimension row and return its id.

    The `fill` table references `option_contract`, so the dimension has to exist
    before a fill can be written. `last_seen` is refreshed on every touch, which
    makes the table double as a record of which contracts the bot has actually
    dealt in.
    """
    try:
        root, expiry, right, strike = _parse_occ(occ)
    except (ValueError, IndexError):
        log.warning("unparseable OCC symbol, fill not recorded: %s", occ)
        return None
    conn.execute(
        """INSERT INTO option_contract
             (occ_symbol, underlying, expiry, strike, right, multiplier,
              root_symbol, first_seen, last_seen)
           VALUES (?,?,?,?,?,?,?,?,?)
           ON CONFLICT(occ_symbol) DO UPDATE SET last_seen=excluded.last_seen""",
        (occ, underlying, expiry.isoformat(), strike, right, 100, root, now, now),
    )
    row = conn.execute(
        "SELECT contract_id FROM option_contract WHERE occ_symbol = ?", (occ,)
    ).fetchone()
    return int(row["contract_id"]) if row else None


def record_order(conn: sqlite3.Connection, order: PlacedOrder, *,
                 underlying: str = "TSLA") -> bool:
    """Write one order and its fills. Idempotent; never raises.

    The order event and every fill go in under a single lock so a reader can
    never see fills belonging to an order that is not there yet.

    **The venue goes on both tables.** On the order because that is what was
    submitted where, and on each fill because that is what actually executed --
    and a partial filled at one venue and cancelled while another is being
    stood up must not have to be inferred from its parent. The venue's own order
    id rides on the event payload: it is the identifier a venue cancels and
    queries by, and holding it only in process memory loses it at exactly the
    restart that makes `reconcile` necessary.
    """
    now = utcnow_iso()
    try:
        with write_lock():
            conn.execute(
                """INSERT INTO order_events
                     (order_id, seq, event_type, payload_json, occurred_at,
                      recorded_at, idempotency_key, venue)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(idempotency_key) DO NOTHING""",
                (order.order_id, 0, _event_type(order),
                 json.dumps({
                     "quantity": order.intent.quantity,
                     "limit_price": order.intent.limit_price,
                     "reject_reason": order.reject_reason,
                     "venue": order.venue,
                     "venue_order_id": order.venue_order_id,
                     "meta": order.intent.meta,
                 }, default=str),
                 order.submitted_at.isoformat(), now, order.idempotency_key,
                 order.venue),
            )
            for i, fill in enumerate(order.fills):
                cid = _contract_id(conn, fill.occ_symbol, underlying, now)
                if cid is None:
                    continue
                conn.execute(
                    """INSERT INTO fill
                         (order_id, contract_id, qty, price, fees, spread_at_fill,
                          repriced_estimate, filled_at, idempotency_key, venue,
                          spread_estimated)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)
                       ON CONFLICT(idempotency_key) DO NOTHING""",
                    (order.order_id, cid, fill.quantity, fill.price, fill.fees,
                     fill.spread_at_fill, fill.repriced_estimate,
                     fill.filled_at.isoformat(),
                     f"{order.idempotency_key}:{i}", fill.venue,
                     # Stored so a replay cannot launder an estimate into a
                     # measurement. The column may not exist on an archived
                     # ledger opened by a script that never migrated, which is
                     # why the read side asks for it rather than assuming it.
                     int(bool(fill.spread_estimated))),
                )
        return True
    except sqlite3.Error as exc:
        log.warning("order not recorded: %s", exc)
        return False


def order_key_for(conn: sqlite3.Connection, order_id: str) -> str | None:
    """The idempotency key this ledger already filed a venue order under.

    **The join that stops a discovered fill double-counting across a restart.**

    A fill the engine submits is booked under ``"{engine key}:{leg}"`` -- the
    key that names the *decision*, ``entry|2026-09-14|TSLA…|1|1.22#0``. The same
    fill discovered at the venue on a later cycle cannot reconstruct that: the
    venue knows only its client order id, which is a one-way SHA-256 digest of
    the engine key (``webull.client_order_id``), and after a restart the
    adapter's in-memory map is gone.

    What survives the restart is this ledger. ``record_order`` writes the
    venue's client order id into ``order_events.order_id`` -- that is what
    ``PlacedOrder.order_id`` is for a Webull order -- alongside the key the
    fills were filed under. So the venue's own identifier resolves back to our
    key here, the discovered fill lands on ``"{that key}:{leg}"``, and
    ``Portfolio.apply_fill`` and the ``ON CONFLICT DO NOTHING`` on
    ``fill.idempotency_key`` both refuse it as already present.

    ``None`` means this ledger has never heard of the order, which is a real
    answer: the fill is genuinely new and gets a venue-anchored key of its own.

    **Raises on a failed read**, and that asymmetry is the whole point. A clean
    miss and an unreadable ledger are opposite facts, and answering "not known"
    to both would mint a fresh key for a fill the book already holds and book
    the position twice. The caller refuses to book rather than guess.
    """
    row = conn.execute(
        "SELECT idempotency_key FROM order_events WHERE order_id = ? "
        "ORDER BY seq LIMIT 1",
        (order_id,),
    ).fetchone()
    if row is None:
        return None
    key = row["idempotency_key"] if not isinstance(row, tuple) else row[0]
    return str(key) if key else None


def _event_type(order: PlacedOrder) -> str:
    status = str(order.status).lower()
    if "partial" in status:
        return "partially_filled"
    if "fill" in status:
        return "filled"
    if "reject" in status:
        return "rejected"
    if "cancel" in status:
        return "cancelled"
    return "accepted"


def record_decision(conn: sqlite3.Connection, *, decision_id: str,
                    as_of: dt.datetime, action: str, capability_level: str,
                    occ_symbol: str | None = None, qty: int | None = None,
                    limit_price: float | None = None,
                    confidence: float | None = None,
                    rationale: str = "", underlying: str = "TSLA") -> bool:
    """Record what was decided and why, whether or not it became an order.

    The refusals matter as much as the trades. A dry run's most informative
    artefact is the record of what it *would* have done and what stopped it, and
    that record has been living in a 200-deep in-memory ring that dies with the
    process — six times so far.
    """
    now = utcnow_iso()
    try:
        with write_lock():
            cid = (_contract_id(conn, occ_symbol, underlying, now)
                   if occ_symbol else None)
            conn.execute(
                """INSERT INTO decision
                     (decision_id, as_of, action, contract_id, qty, limit_price,
                      confidence, capability_level, rationale, recorded_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)
                   ON CONFLICT(decision_id) DO NOTHING""",
                (decision_id, as_of.isoformat(), action, cid, qty, limit_price,
                 confidence, capability_level, rationale, now),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("decision not recorded: %s", exc)
        return False


def record_rejection(conn: sqlite3.Connection, *, as_of: dt.datetime,
                     rule_code: str, detail: str = "",
                     occ_symbol: str | None = None,
                     underlying: str = "TSLA") -> bool:
    """One rule refusal. Cheap to write and the densest signal a dry run has.

    **Idempotent on ``(as_of, rule_code, detail, contract_id)``**, which is the
    natural key this table went without while every other durable write here had
    one. Measured on the live ledger 2026-09-09: rule R15 held 102 rows for 14
    distinct refusals, because one portfolio-level verdict is emitted once per
    candidate and each emission was a new autoincrement row. Two processes
    against one ledger multiply that again and nothing would ever say so. The
    multiplicity is not recoverable information as long as the caller passes no
    contract: fifteen identical rows and one row written fifteen times are the
    same bytes. Passing ``occ_symbol`` restores per-contract granularity.

    **A crash is not a refusal.** ``NO_CANDIDATE`` is the code for "the cycle
    produced nothing", and a stage that raised was landing under it: 128 of the
    308 live ``NO_CANDIDATE`` rows were ``propose: AttributeError:
    'DashboardState' object has no attribute 'intraday'`` — a bug that ran for a
    session — sitting beside 162 considered refusals in the only durable record
    of why the bot did not trade. A parser failure must never be
    indistinguishable from a decision, so a raised stage is recorded as
    ``STAGE_ERROR`` with its detail intact. Only ``NO_CANDIDATE`` is
    reclassified: a named rule's own verdict keeps its rule code whatever it
    says, because the code is the finding there.
    """
    if rule_code == NO_CANDIDATE and looks_like_a_raised_stage(detail):
        rule_code = STAGE_ERROR
    now = utcnow_iso()
    try:
        with write_lock():
            cid = (_contract_id(conn, occ_symbol, underlying, now)
                   if occ_symbol else None)
            conn.execute(
                f"""INSERT INTO rejection (as_of, rule_code, detail, contract_id,
                                           recorded_at)
                    VALUES (?,?,?,?,?)
                    ON CONFLICT({REJECTION_KEY}) DO NOTHING""",
                (as_of.isoformat(), rule_code, detail, cid, now),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("rejection not recorded: %s", exc)
        return False


def record_account_snapshot(conn: sqlite3.Connection, *, as_of: dt.datetime,
                            cash: float, equity: float, buying_power: float,
                            realized_pnl: float, unrealized_pnl: float,
                            friction_spent_today: float = 0.0) -> bool:
    """One durable reading of account state. Idempotent on ``as_of``.

    ``account_snapshot`` had a schema from the first commit and no writer: 0
    rows on the live ledger beside 3,057 chain snapshots on 2026-09-09. So the
    equity curve, the realised total and the day's friction lived only inside a
    process that has already died six times, and after a restart there was
    nothing to plot the run against — the fills can be replayed, but what the
    account was worth at 10:31 on a given morning cannot be.

    Re-recording the same instant overwrites rather than appends, so a retried
    cycle cannot put two different equities on one timestamp.
    """
    now = utcnow_iso()
    try:
        with write_lock():
            conn.execute(
                """INSERT INTO account_snapshot
                     (as_of, cash, equity, buying_power, realized_pnl,
                      unrealized_pnl, friction_spent_today, recorded_at)
                   VALUES (?,?,?,?,?,?,?,?)
                   ON CONFLICT(as_of) DO UPDATE SET
                     cash=excluded.cash, equity=excluded.equity,
                     buying_power=excluded.buying_power,
                     realized_pnl=excluded.realized_pnl,
                     unrealized_pnl=excluded.unrealized_pnl,
                     friction_spent_today=excluded.friction_spent_today,
                     recorded_at=excluded.recorded_at""",
                (as_of.isoformat(), float(cash), float(equity),
                 float(buying_power), float(realized_pnl),
                 float(unrealized_pnl), float(friction_spent_today), now),
            )
        return True
    except sqlite3.Error as exc:
        log.warning("account snapshot not recorded: %s", exc)
        return False


def account_curve(conn: sqlite3.Connection) -> tuple[int, dict | None, dict | None]:
    """Every recorded account reading, as ``(count, first, last)``.

    The reader half of :func:`record_account_snapshot`. A writer whose output
    can only be seen by opening a Python session is most of the way to a writer
    nobody reads -- the defect this table spent the whole project in -- so
    ``tbot --status`` prints the last reading and the span, and this is what it
    reads.

    **The ordering is done in Python, on purpose.** ``as_of`` is an ISO
    timestamp stored as TEXT, and this repository has been bitten three times
    by comparing those as text in SQL: ``'T'`` is 0x54 and ``' '`` is 0x20, so
    a floor written one way never matches a row written the other. It happens
    that every row here is written by one writer in one format, so an
    ``ORDER BY`` would in fact be chronological today -- and that is exactly
    the reasoning that was wrong the previous three times. Parsing the value
    costs nothing on a table this size and cannot be wrong.

    Never raises. A status print must never be the thing that fails.
    """
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT as_of, cash, equity, buying_power, realized_pnl, "
            "unrealized_pnl, friction_spent_today FROM account_snapshot")]
    except sqlite3.Error as exc:
        log.warning("could not read the account curve: %s", exc)
        return 0, None, None
    if not rows:
        return 0, None, None
    parsed = []
    for row in rows:
        try:
            parsed.append((dt.datetime.fromisoformat(row["as_of"]), row))
        except (TypeError, ValueError):
            # A row whose stamp cannot be read is reported as unorderable
            # rather than sorted to one end, where it would silently become
            # the "latest" reading.
            log.warning("account snapshot with an unreadable as_of: %r",
                        row.get("as_of"))
    if not parsed:
        return len(rows), None, None
    parsed.sort(key=lambda pair: pair[0])
    return len(rows), parsed[0][1], parsed[-1][1]


def load_fills(conn: sqlite3.Connection) -> list[tuple[str, str, Fill]]:
    """Every recorded fill, oldest first, with its order id and leg index.

    Ordered by `filled_at` then `fill_id`, so a replay is deterministic even when
    several fills share a timestamp — which they do, because the engine stamps
    one submission time across a cycle.

    **The venue is read back.** `record_order` writes it, and a reader that
    dropped it left every fill coming off disk on `Fill.venue`'s default -- so a
    Webull execution replayed as a positive claim that the paper simulator had
    filled it, which is worse than no label at all. A restart is the only thing
    between a trade and that claim, and a restart happens on every deploy.

    A row whose venue is NULL, written before the column existed, reads as
    `VENUE_UNKNOWN`. Unknown provenance is not the simulator either.

    The column is *asked for* rather than assumed. An archived ledger opened by
    a script that never migrated would otherwise raise `sqlite3.Error` here, be
    caught below, and report a book of thousands of fills as a flat account --
    in silence, because a bookkeeping failure is logged and the cycle continues.
    """
    venue_col = "f.venue" if has_column(conn, "fill", "venue") else "NULL AS venue"
    est_col = ("f.spread_estimated" if has_column(conn, "fill", "spread_estimated")
               else "NULL AS spread_estimated")
    try:
        rows = conn.execute(
            f"""SELECT f.order_id, f.qty, f.price, f.fees, f.spread_at_fill,
                      f.repriced_estimate, f.filled_at, f.idempotency_key,
                      {venue_col}, {est_col}, c.occ_symbol
                 FROM fill f
                 JOIN option_contract c ON c.contract_id = f.contract_id
             ORDER BY f.filled_at, f.fill_id"""
        ).fetchall()
    except sqlite3.Error as exc:
        log.warning("could not read the trade ledger: %s", exc)
        return []

    out: list[tuple[str, int, Fill]] = []
    for r in rows:
        key = r["idempotency_key"]
        out.append((
            r["order_id"], key,
            Fill(
                occ_symbol=r["occ_symbol"], quantity=int(r["qty"]),
                price=float(r["price"]), fees=float(r["fees"]),
                filled_at=dt.datetime.fromisoformat(r["filled_at"]),
                spread_at_fill=r["spread_at_fill"],
                repriced_estimate=r["repriced_estimate"],
                venue=r["venue"] or VENUE_UNKNOWN,
                # NULL reads as False, and that is a proof rather than a
                # default: nothing could write an estimated spread before the
                # column existed. See `db._migrate_v5`.
                spread_estimated=bool(r["spread_estimated"]),
            ),
        ))
    return out


def rebuild_portfolio(conn: sqlite3.Connection, starting_cash: float):
    """Replay the ledger into a fresh Portfolio.

    Pure: it applies fills and does nothing else — no order is submitted, no
    model is called. That is what makes it safe to run unconditionally at boot.

    Fill keys are the same `"{order}:{leg}"` the live path uses, so replaying a
    ledger that already contains a fill the portfolio has seen is a no-op rather
    than a double count.
    """
    from tbot.risk.portfolio import Portfolio

    pf = Portfolio(starting_cash=starting_cash)
    applied = 0
    for _order_id, key, fill in load_fills(conn):
        # The stored key itself, which is already "{idempotency_key}:{leg}".
        # Rebuilding it from the order id would reintroduce the per-process
        # counter the live path no longer uses, and the two sides would then
        # disagree about what has already been applied.
        if pf.apply_fill(fill, fill_key=key):
            applied += 1
    if applied:
        log.info("replayed %d fills from the ledger: cash $%.2f, %d open",
                 applied, pf.cash, len(pf.open_positions))
    return pf
