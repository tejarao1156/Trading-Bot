"""A model's own Strategy Lab book -- shadow only (CLAUDE.md section 3 override, 6 Nov 2026).

The operator's words: "LLM integration, you can rewrite or ignore the claude.md for
this... just implement everything LLM in the shadow learning only", in the same
exchange as "don't mess up paper trading... whatever changes you want to make, just
make in the shadow trading." Read together, this is not "let a model set a price or a
size" -- it is "let a model write a book's declarative rules", which
``tbot.shadow_learning.research.lab.BookSpec`` already exists to hold: its own docstring states "the
model writes rules, the engine computes results, and the two must not blur", a
citation of the same design principle as CLAUDE.md section 3 (PRD.md 1.4, "Taken from
the Arena guide, section 12"). So this module does one thing: turn a model's answer
into a ``BookSpec`` -- the exact type the 24 hand-authored books already are -- or
refuse it, never clamp it into range.

**This module imports no part of the model layer.** ``BookProposal`` below is a plain
dataclass of built-in types (str/int/float) -- not ``tbot.llm.decision.DecisionAnswer``
or anything else sealed to ``tbot.llm``/``tbot.agents``
(``tests/test_model_layer_import_boundary.py``'s ``MODEL_ONLY_NAMES``). Whatever process
actually asks a model (the sidecar, once it exists -- plan item #7, not yet live on this
host) extracts plain values from its own typed answer and calls
:func:`validate_proposal` with them; the extraction happens entirely on the model-layer
side of that boundary, never here.

**Nothing here can reach a real order.** A row this module writes becomes, at most, one
more entry in the tuple Strategy Lab grades alongside its 24 hand-authored books, through
the SAME simulator, with ``lab_gates.NEVER_LOOSENED`` already proven (by
``tests/test_lab_gates_cannot_loosen_the_floor.py`` and friends) to block a book's own
gate profile from touching the fill model, the fee schedule, R6, the live desk's own
threshold/cap, or the sample floor. ``tbot.engine`` and ``tbot.paper_trading.compute.long_term`` do not
import this module, and ``tests/test_model_proposed_books_cannot_reach_the_live_desk.py``
fails the build if that ever changes.

**Wired into the live grading loop (6 Nov 2026).** ``src/tbot/app.py``'s own
``StrategyLab.build(config, specs=BOOKS + active_books(conn), ...)`` call grades a
model-proposed book alongside the 24 hand-authored ones the moment one validates.
``active_books`` re-validates every stored row on every read, so a row written under
looser rules before a tightening restart cannot silently survive. Ships zero live books
today, because the sidecar that would propose one has no credential on this host (see
plan item #7) -- this sentence describes the wiring, not a claim that anything is
currently graded under it.
"""
from __future__ import annotations

import datetime as dt
import logging
import sqlite3
from dataclasses import dataclass

from tbot.shadow_learning.research.lab import BookSpec
from tbot.shadow_learning.research.lab_gates import PROFILES
from tbot.shadow_learning.research.lab_signals import SIGNALS
from tbot.storage.db import write_lock

log = logging.getLogger(__name__)

__all__ = [
    "BOUNDS",
    "BookProposal",
    "RejectedProposal",
    "active_books",
    "proposal_rows",
    "validate_proposal",
]

# The range every hand-authored book in `tbot.shadow_learning.research.lab.BOOKS` already lives inside,
# measured directly from that tuple (6 Nov 2026) rather than invented: a model may
# propose anywhere inside what has actually been explored, never a wider band that
# would be a change to the lab's own scope, not a new book in it.
BOUNDS: dict[str, tuple[float, float]] = {
    "dte_min": (1, 22),
    "dte_max": (7, 45),
    "max_cost_per_contract": (400.0, 1000.0),
    "max_hold_hours": (0.5, 4.0),
    "target_fraction": (0.25, 0.50),
}


@dataclass(frozen=True, slots=True)
class BookProposal:
    """A model's answer, already extracted to plain values by its caller.

    Every field is a built-in type. No field here can hold a price, a size, a
    contract symbol or a fill -- the same closed shape `BookSpec` itself has, for
    the same reason.
    """

    book_id: str
    name: str
    dte_min: int
    dte_max: int
    max_cost_per_contract: float
    max_hold_hours: float
    target_fraction: float
    signal: str
    gates: str
    hypothesis: str


@dataclass(frozen=True, slots=True)
class RejectedProposal:
    """What a proposal was rejected for, kept and stated rather than discarded."""

    book_id: str
    reason: str


def _bounds_reason(proposal: BookProposal) -> str | None:
    for field, (lo, hi) in BOUNDS.items():
        value = getattr(proposal, field)
        if not lo <= value <= hi:
            return (f"{field}={value!r} is outside the explored range "
                    f"[{lo}, {hi}] -- a model may propose inside what this lab "
                    f"has already tried, never a wider one")
    if proposal.dte_min >= proposal.dte_max:
        return f"dte_min={proposal.dte_min} is not below dte_max={proposal.dte_max}"
    return None


def validate_proposal(proposal: BookProposal) -> BookSpec | RejectedProposal:
    """Turn a proposal into a real ``BookSpec``, or refuse it with a stated reason.

    Never clamps a value into range and never guesses a missing one -- CLAUDE.md
    section 3: "a parse failure is never a trade." ``signal`` must be one
    ``tbot.shadow_learning.research.lab_signals.SIGNALS`` already knows and ``gates`` one
    ``tbot.shadow_learning.research.lab_gates.PROFILES`` already knows, so every protection
    `NEVER_LOOSENED` states applies to this book exactly as it does to the 24
    hand-authored ones; `BookSpec.__post_init__` itself refuses an unknown
    ``gates`` name (via `gate_profile`) and an inconsistent `signal`/`schedule`
    pairing, so those checks are not repeated here.
    """
    if proposal.signal not in SIGNALS:
        return RejectedProposal(
            proposal.book_id,
            f"signal {proposal.signal!r} is not one of {sorted(SIGNALS)}")
    if proposal.gates not in PROFILES:
        return RejectedProposal(
            proposal.book_id,
            f"gates {proposal.gates!r} is not one of {sorted(PROFILES)}")
    reason = _bounds_reason(proposal)
    if reason is not None:
        return RejectedProposal(proposal.book_id, reason)
    try:
        return BookSpec(
            book_id=proposal.book_id, name=proposal.name, gates=proposal.gates,
            dte_min=proposal.dte_min, dte_max=proposal.dte_max,
            max_cost_per_contract=proposal.max_cost_per_contract,
            max_hold_hours=proposal.max_hold_hours,
            target_fraction=proposal.target_fraction, signal=proposal.signal,
            hypothesis=proposal.hypothesis, origin="model")
    except ValueError as exc:
        return RejectedProposal(proposal.book_id, str(exc))


def record_proposal(conn: sqlite3.Connection, proposal: BookProposal, *,
                     proposed_at: dt.datetime) -> BookSpec | RejectedProposal:
    """Validate ``proposal`` and write the outcome, idempotent on ``book_id``.

    A resubmission under the same ``book_id`` REPLACES the row (``ON CONFLICT
    ... DO UPDATE``, never ``DO NOTHING``), the same reason
    ``tbot.storage.shadow.record_shadow_candidate`` does: a revised proposal, or
    a retried write after a crash, must be able to land, not be silently
    swallowed because a row with that id already exists (CLAUDE.md section 6).
    """
    if proposed_at.tzinfo is None:
        raise ValueError("proposed_at must be timezone-aware")
    outcome = validate_proposal(proposal)
    now = dt.datetime.now(dt.UTC).isoformat()
    status = "rejected" if isinstance(outcome, RejectedProposal) else "active"
    reason = outcome.reason if isinstance(outcome, RejectedProposal) else None
    with write_lock():
        conn.execute(
            "INSERT INTO model_proposed_book (book_id, name, dte_min, dte_max, "
            "max_cost_per_contract, max_hold_hours, target_fraction, signal, gates, "
            "hypothesis, status, rejection_reason, proposed_at, recorded_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(book_id) DO UPDATE SET "
            "name=excluded.name, dte_min=excluded.dte_min, dte_max=excluded.dte_max, "
            "max_cost_per_contract=excluded.max_cost_per_contract, "
            "max_hold_hours=excluded.max_hold_hours, "
            "target_fraction=excluded.target_fraction, signal=excluded.signal, "
            "gates=excluded.gates, hypothesis=excluded.hypothesis, "
            "status=excluded.status, rejection_reason=excluded.rejection_reason, "
            "proposed_at=excluded.proposed_at, recorded_at=excluded.recorded_at",
            (proposal.book_id, proposal.name, proposal.dte_min, proposal.dte_max,
             proposal.max_cost_per_contract, proposal.max_hold_hours,
             proposal.target_fraction, proposal.signal, proposal.gates,
             proposal.hypothesis, status, reason,
             proposed_at.astimezone(dt.UTC).isoformat(), now))
        conn.commit()
    return outcome


def proposal_rows(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    """Every stored proposal, active and rejected alike -- nothing hidden."""
    conn.row_factory = sqlite3.Row
    return conn.execute(
        "SELECT * FROM model_proposed_book ORDER BY recorded_at DESC").fetchall()


def active_books(conn: sqlite3.Connection) -> tuple[BookSpec, ...]:
    """Every currently-active model-proposed book, as real ``BookSpec`` objects.

    Re-validates on read rather than trusting the stored row was written by code
    that still agrees with today's bounds/signal/gates registries -- those can
    change under a restart; a row's own ``status`` only reflects what validation
    said at write time.
    """
    out = []
    for row in proposal_rows(conn):
        if row["status"] != "active":
            continue
        proposal = BookProposal(
            book_id=row["book_id"], name=row["name"], dte_min=row["dte_min"],
            dte_max=row["dte_max"], max_cost_per_contract=row["max_cost_per_contract"],
            max_hold_hours=row["max_hold_hours"], target_fraction=row["target_fraction"],
            signal=row["signal"], gates=row["gates"], hypothesis=row["hypothesis"])
        outcome = validate_proposal(proposal)
        if isinstance(outcome, BookSpec):
            out.append(outcome)
        else:
            log.warning("model-proposed book %s was active but no longer validates: %s",
                       proposal.book_id, outcome.reason)
    return tuple(out)
