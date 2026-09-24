"""Options flow tables.

Two honesty constraints the research forced, both enforced here:

* **Interval premium needs two snapshots.** Cumulative volume times one price is
  not premium traded. Interval flow is ``delta_volume * mid * 100`` between
  consecutive snapshots, and a negative delta (a vendor restating volume) is
  clamped to zero and reported (EC-30).
* **Side classification is unavailable.** Delayed aggregate data cannot say
  whether a trade lifted the offer or hit the bid, so this module never guesses.
"""

from __future__ import annotations

from dataclasses import dataclass

from tbot.compute.timeto import market_date
from tbot.data.chain import ChainSnapshot, OptionQuote

__all__ = ["FlowRow", "FlowTable", "compute_flow", "interval_flow", "is_unusual"]


def is_unusual(q: OptionQuote) -> bool:
    """The public unusual-activity rule: volume > 500, OI > 100, last > $0.10, vol/OI >= 1.25."""
    if q.open_interest <= 100 or q.volume <= 500 or q.last <= 0.10:
        return False
    return q.volume / q.open_interest >= 1.25


@dataclass(frozen=True, slots=True)
class FlowRow:
    quote: OptionQuote
    premium: float           # cumulative-day approximation, or interval if paired
    delta_volume: float
    restated: bool = False   # vendor reported lower cumulative volume than before

    @property
    def vol_oi(self) -> float | None:
        oi = self.quote.open_interest
        return None if oi <= 0 else self.quote.volume / oi

    @property
    def unusual(self) -> bool:
        return is_unusual(self.quote)


@dataclass(frozen=True, slots=True)
class FlowTable:
    rows: list[FlowRow]
    call_volume: float
    put_volume: float
    call_premium: float
    put_premium: float
    side_classification_available: bool = False   # never true on delayed data
    call_volume_unknown: int = 0
    """Rows dropped because the source did not publish a volume for them.

    ``OptionQuote.volume_known=False`` rows carry a stand-in ``0.0``, which
    ``compute_flow``/``interval_flow`` drop like any other zero-volume row.
    Counting them separately is what lets ``put_call_volume_ratio`` and
    ``call_premium_share`` tell "no one traded" apart from "the source did
    not say" (BLIND-RUN-BCD-W3 survivor compute-market#14).
    """
    put_volume_unknown: int = 0

    @property
    def total_premium(self) -> float:
        return self.call_premium + self.put_premium

    @property
    def put_call_volume_ratio(self) -> float | None:
        """``None`` when either side has unpublished volume.

        A source that never published a put's volume is not a source that
        recorded zero puts trading. Reading the stand-in as a real zero once
        reported extreme call dominance that was never measured.

        Upstream/downstream, correcting W3-16's own commit message (BLIND-RUN
        review, MAJOR): this property and ``call_premium_share`` are served on
        every ``/api/market`` response, at ``flow.put_call_ratio`` and
        ``flow.call_premium_share`` (``src/tbot/web/api.py``, the ``market()``
        handler). As of 2026-09-24, grepping the sole frontend file
        (``src/tbot/web/static/index.html``) for both names finds no reader:
        the page's one put/call display, ``renderPutCall(ct.summary)``, reads
        an unrelated field of the same name computed by ``_put_call_summary``
        in ``api.py`` from ``/api/contracts``, not this table. So the honesty
        fix below (unknown volume no longer read as a measured zero) is
        correct and mutation-proven at the unit level, but nothing on the
        dashboard currently renders it -- served, computed, read by nobody,
        the exact pattern CLAUDE.md's working practice warns against. Wiring a
        reader is dashboard work (``index.html``), out of this fix group's
        file scope (``src/tbot/compute/flow.py``, ``tests/test_gex_flow.py``);
        recorded here rather than left as an unstated gap.
        """
        if self.call_volume_unknown or self.put_volume_unknown:
            return None
        return None if self.call_volume == 0 else self.put_volume / self.call_volume

    @property
    def call_premium_share(self) -> float | None:
        """``None`` under the same unknown-volume condition as the ratio above.

        See ``put_call_volume_ratio`` for this field's reader status.
        """
        if self.call_volume_unknown or self.put_volume_unknown:
            return None
        t = self.total_premium
        return None if t == 0 else self.call_premium / t

    def top_by_premium(self, n: int = 10) -> list[FlowRow]:
        return sorted(self.rows, key=lambda r: -r.premium)[:n]

    def unusual_rows(self) -> list[FlowRow]:
        return [r for r in self.rows if r.unusual]


def _price_for_premium(q: OptionQuote) -> float:
    m = q.mid
    return m if m is not None else q.last


def compute_flow(snap: ChainSnapshot, asof, *, max_dte: int = 7) -> FlowTable:
    """Day-cumulative flow for contracts expiring within ``max_dte`` days.

    Premium here is cumulative volume times current mid, which is an
    approximation, not premium actually paid. Use :func:`interval_flow` when two
    snapshots are available.
    """
    rows: list[FlowRow] = []
    cv = pv = cp = pp = 0.0
    cvu = pvu = 0
    for q in snap.quotes:
        dte = (q.expiry - asof).days
        if dte < 0 or dte > max_dte:
            continue
        if not q.volume_known:
            # Unknown is not zero (CLAUDE.md 2). Count it so the ratio and
            # share properties below can refuse to report a floor as a
            # measurement, instead of silently dropping the row like a real
            # zero-volume one.
            if q.right == "C":
                cvu += 1
            else:
                pvu += 1
            continue
        if q.volume <= 0:
            continue
        premium = q.volume * _price_for_premium(q) * 100.0
        rows.append(FlowRow(quote=q, premium=premium, delta_volume=q.volume))
        if q.right == "C":
            cv += q.volume
            cp += premium
        else:
            pv += q.volume
            pp += premium
    return FlowTable(rows=rows, call_volume=cv, put_volume=pv, call_premium=cp, put_premium=pp,
                      call_volume_unknown=cvu, put_volume_unknown=pvu)


def interval_flow(
    prev: ChainSnapshot, curr: ChainSnapshot, asof, *, max_dte: int = 7
) -> FlowTable:
    """True interval flow between two consecutive snapshots of the same source."""
    if prev.source != curr.source:
        raise ValueError(
            f"cannot compare snapshots from different sources: {prev.source} vs {curr.source}"
        )
    if prev.snapshot_ts >= curr.snapshot_ts:
        raise ValueError(
            "cannot difference snapshots that are not in chronological order: "
            f"prev={prev.snapshot_ts.isoformat()} curr={curr.snapshot_ts.isoformat()}"
        )
    if market_date(prev.snapshot_ts) != market_date(curr.snapshot_ts):
        raise ValueError(
            "cannot difference snapshots from different market dates: "
            f"prev={market_date(prev.snapshot_ts)} curr={market_date(curr.snapshot_ts)}"
        )
    before = {q.occ_symbol: q.volume for q in prev.quotes}
    rows: list[FlowRow] = []
    cv = pv = cp = pp = 0.0
    for q in curr.quotes:
        dte = (q.expiry - asof).days
        if dte < 0 or dte > max_dte:
            continue
        if q.occ_symbol not in before:
            # No prior reading for this contract (a partial fetch, a series
            # newly listed between polls). Its cumulative volume is not an
            # interval: there is nothing to subtract it from, so it must not
            # be reported as this interval's flow (unknown is not zero).
            continue
        prior = before[q.occ_symbol]
        raw = q.volume - prior
        restated = raw < 0
        if restated:
            # Clamp to zero AND report it: a row simply missing from the
            # table is indistinguishable from a contract nobody traded.
            rows.append(FlowRow(quote=q, premium=0.0, delta_volume=0.0, restated=True))
            continue
        dv = raw
        if dv <= 0:
            continue
        premium = dv * _price_for_premium(q) * 100.0
        rows.append(FlowRow(quote=q, premium=premium, delta_volume=dv))
        if q.right == "C":
            cv += dv
            cp += premium
        else:
            pv += dv
            pp += premium
    return FlowTable(rows=rows, call_volume=cv, put_volume=pv, call_premium=cp, put_premium=pp)
