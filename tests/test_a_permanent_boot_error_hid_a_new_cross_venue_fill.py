"""CP1-2: a permanent boot ERROR is how a real new one goes unread.

Every boot of the live ledger logged the same ERROR for three fills and had done
since 22 Sep: the in-process simulator "closed" three Webull positions at
09:32:41 ET after a launchd edit dropped the venue flag, the replay correctly
refuses each one (the book describes the venue that holds the position, and ends
flat on the real Webull sells), and the line said "reconcile by hand" about
something that had been reconciled for weeks. A line nobody can act on teaches
everyone to scroll past ERROR, and the day a REAL new cross-venue fill lands it
arrives in that same sentence, in a log that has been wallpaper for a month.

The fix is reporting only. The set of skipped fills and the book they leave are
what they were. An acknowledged fill -- one a person put in
``src/tbot/storage/cross_venue_baseline.tsv`` with its natural key, its date,
why, and who -- is named once at INFO; any skipped fill not on that list still
logs the ERROR, and says how many of them are new.
"""
from __future__ import annotations

import datetime as dt
import logging
import sqlite3

import pytest

from tbot.broker.base import Fill, OrderStatus, PlacedOrder
from tbot.risk.order import Leg, OrderIntent, Side
from tbot.storage import trades
from tbot.storage.db import connect, migrate
from tbot.storage.trades import (
    load_cross_venue_baseline,
    load_fills,
    rebuild_portfolio,
    record_order,
)
from tests.test_risk_rules import TRADING_TS, quote

OCC = "TSLA260918C00380000"
LEGACY = ("legacy-a", "legacy-b", "legacy-c")
BRAND_NEW = "brand-new-d"
# The live ledger's three phantom sells of 2026-09-22 (fill_id 33-35), as stored.
PHANTOM_SELLS = (
    "exit|2026-09-22|TSLA260925C00402500:sell:1|1|0.62#0:0",
    "exit|2026-09-22|TSLA260925C00400000:sell:1|2|0.80#0:0",
    "exit|2026-09-22|TSLA260925C00397500:sell:1|3|1.01#0:0",
)


def _ledger(tmp_path) -> sqlite3.Connection:
    conn = connect(tmp_path / "tbot.sqlite3")
    migrate(conn)
    return conn


def _order(venue: str, *, key: str, side: Side, qty: int,
           occ: str = OCC, price: float = 1.42) -> PlacedOrder:
    """One filled order that claims a venue, built without a broker."""
    intent = OrderIntent(
        legs=[Leg(quote=quote(), side=side)],
        quantity=abs(qty), limit_price=1.50, submitted_at=TRADING_TS,
        profit_target=1000.0,
    )
    return PlacedOrder(
        order_id=f"{venue}-{key}", idempotency_key=key,
        status=OrderStatus.FILLED, intent=intent, submitted_at=TRADING_TS,
        fills=[Fill(occ_symbol=occ, quantity=qty, price=price, fees=0.05,
                    filled_at=TRADING_TS, spread_at_fill=0.04, venue=venue)],
        venue=venue,
    )


def _stored_key(conn, order_key: str) -> str:
    """The key the ledger actually wrote for this order's one fill."""
    (key,) = [k for _o, k, _f in load_fills(conn, strict=True)
              if k.startswith(order_key + ":")]
    return key


def _baseline_file(tmp_path, keys, *, name="baseline.tsv"):
    path = tmp_path / name
    path.write_text("# a test baseline\n" + "".join(
        f"{k}\t2026-09-22\t2026-10-13\ttest operator\t"
        f"a legacy fill that was reconciled by hand\n" for k in keys))
    return path


def _cross_venue_errors(caplog):
    return [r for r in caplog.records
            if r.levelno == logging.ERROR and "cross-venue" in r.getMessage()]


def _acknowledgement_lines(caplog):
    return [r for r in caplog.records
            if r.levelno == logging.INFO and "acknowledged" in r.getMessage()
            and "cross-venue" in r.getMessage()]


def _ledger_with_three_legacy_and_a_new_one(tmp_path):
    """Webull holds 4; the simulator 'sells' one at a time -- all four refused."""
    conn = _ledger(tmp_path)
    assert record_order(conn, _order("webull", key="w-buy", side=Side.BUY, qty=4))
    for k in (*LEGACY, BRAND_NEW):
        assert record_order(
            conn, _order("simulator", key=k, side=Side.SELL, qty=-1))
    return conn


# ------------------------------------------------------------- the named tests
def test_a_permanent_boot_error_hid_a_new_cross_venue_fill(
        tmp_path, caplog, monkeypatch):
    """Three acknowledged and a fourth that is not: the ERROR fires, counting 1 new.

    The defect this guards is the cure for the wallpaper turned into a blindfold:
    an acknowledgement that quiets the whole line (``if baseline: skip``) would
    have the new fill vanish into the three old ones. It must be named, counted
    and kept at ERROR, and the three old ones must not be re-listed in it.
    """
    conn = _ledger_with_three_legacy_and_a_new_one(tmp_path)
    keys = [_stored_key(conn, k) for k in LEGACY]
    new_key = _stored_key(conn, BRAND_NEW)
    monkeypatch.setattr(trades, "CROSS_VENUE_BASELINE_PATH",
                        _baseline_file(tmp_path, keys))

    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        pf = rebuild_portfolio(conn, 1000.0)

    errors = _cross_venue_errors(caplog)
    assert len(errors) == 1, (
        f"{len(errors)} cross-venue ERROR lines; a new fill beside acknowledged "
        "ones must still produce exactly one")
    said = errors[0].getMessage()
    assert "1 NEW" in said, said
    assert "replay skipped 4 cross-venue fill(s)" in said, said
    assert new_key in said, "the new fill's natural key must be in the line"
    assert OCC in said, "and the contract, so it can be reconciled by hand"
    for old in keys:
        assert old not in said, (
            "an acknowledged fill was listed again in the ERROR: that is the "
            "wallpaper this row exists to remove")
    # ...and the three old ones are still said once, quietly.
    (ack,) = _acknowledgement_lines(caplog)
    assert "3 legacy" in ack.getMessage()
    # Reporting only: the book still describes the venue that holds the lot.
    held = next(p for p in pf.open_positions if p.occ_symbol == OCC)
    assert held.quantity == 4 and held.venue == "webull"


def test_an_acknowledged_legacy_fill_was_logged_as_an_error_at_every_boot(
        tmp_path, caplog, monkeypatch):
    """Three acknowledged fills and nothing else: no ERROR, on any boot.

    The boot is replayed twice because the complaint was that it repeated: the
    line has to be quiet every time, and it has to say it once at INFO so the
    exclusion is still on the record. The book must be the book either way.
    """
    conn = _ledger(tmp_path)
    assert record_order(conn, _order("webull", key="w-buy", side=Side.BUY, qty=3))
    for k in LEGACY:
        assert record_order(
            conn, _order("simulator", key=k, side=Side.SELL, qty=-1))
    keys = [_stored_key(conn, k) for k in LEGACY]

    monkeypatch.setattr(trades, "CROSS_VENUE_BASELINE_PATH",
                        tmp_path / "does-not-exist.tsv")
    unacknowledged = rebuild_portfolio(conn, 1000.0)       # the book as it was

    monkeypatch.setattr(trades, "CROSS_VENUE_BASELINE_PATH",
                        _baseline_file(tmp_path, keys))
    for boot in (1, 2):
        caplog.clear()
        with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
            pf = rebuild_portfolio(conn, 1000.0)
        assert not _cross_venue_errors(caplog), (
            f"boot {boot}: an acknowledged legacy fill was logged as an ERROR")
        (line,) = _acknowledgement_lines(caplog)
        assert "3 legacy" in line.getMessage(), line.getMessage()
        assert "none absorbed" in line.getMessage(), line.getMessage()
        assert "simulator" in line.getMessage(), line.getMessage()

        # Acknowledging changes what is SAID, never what is booked.
        assert pf.cash == unacknowledged.cash
        assert pf.reserve == unacknowledged.reserve
        assert pf.book == unacknowledged.book
        assert (pf.mandate_exclusion.cross_venue_sells
                == unacknowledged.mandate_exclusion.cross_venue_sells == 3)


# ----------------------------------------------- the default, and what it costs
def test_with_no_acknowledgement_the_error_still_fires_for_every_fill(
        tmp_path, caplog, monkeypatch):
    """An empty baseline is today's behaviour: all of them ERROR, all of them new."""
    conn = _ledger_with_three_legacy_and_a_new_one(tmp_path)
    monkeypatch.setattr(trades, "CROSS_VENUE_BASELINE_PATH",
                        tmp_path / "does-not-exist.tsv")

    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        rebuild_portfolio(conn, 1000.0)

    (error,) = _cross_venue_errors(caplog)
    assert "4 cross-venue fill(s)" in error.getMessage()
    assert "4 NEW" in error.getMessage()
    assert not _acknowledgement_lines(caplog)


def test_a_real_venue_refusal_off_the_baseline_is_still_an_error(
        tmp_path, caplog, monkeypatch):
    """The counted book's own refusals reach the same report, with their key.

    A fill from one REAL venue against a lot held at another is refused by the
    counted book (not by the measuring replay), through a second code path.
    """
    conn = _ledger(tmp_path)
    assert record_order(conn, _order("webull", key="w-buy", side=Side.BUY, qty=1))
    assert record_order(
        conn, _order("otherbroker", key="elsewhere", side=Side.SELL, qty=-1))
    monkeypatch.setattr(trades, "CROSS_VENUE_BASELINE_PATH",
                        _baseline_file(tmp_path, ["some-other-key:0"]))

    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        rebuild_portfolio(conn, 1000.0)

    (error,) = _cross_venue_errors(caplog)
    assert "1 NEW" in error.getMessage()
    assert _stored_key(conn, "elsewhere") in error.getMessage()


def test_the_acknowledgement_is_matched_on_the_whole_natural_key(
        tmp_path, caplog, monkeypatch):
    """A prefix, a lower-cased key or a longer key is a different fill.

    Natural keys here are long and similar (`...|1|0.62#0:0` against
    `...|1|0.62#0:0:2`); a matcher that is merely 'close' would let a new fill
    borrow an old one's acknowledgement.
    """
    conn = _ledger(tmp_path)
    assert record_order(conn, _order("webull", key="w-buy", side=Side.BUY, qty=1))
    assert record_order(
        conn, _order("simulator", key="Legacy-Fill", side=Side.SELL, qty=-1))
    stored = _stored_key(conn, "Legacy-Fill")
    near_misses = [stored[:-1], stored.lower(), stored + "2", " " + stored]
    monkeypatch.setattr(trades, "CROSS_VENUE_BASELINE_PATH",
                        _baseline_file(tmp_path, near_misses))

    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        rebuild_portfolio(conn, 1000.0)

    (error,) = _cross_venue_errors(caplog)
    assert "1 NEW" in error.getMessage()
    assert not _acknowledgement_lines(caplog)


# --------------------------------------------------------------- the file itself
def test_a_missing_or_malformed_baseline_acknowledges_nothing_and_never_raises(
        tmp_path, caplog):
    """The failure direction is more noise, never less: an unread list is empty.

    ``build()`` is not inside any ``try``, so a bad line in a hand-edited file
    must not become a process that cannot start; and a line that cannot be read
    must not be guessed at (spaces for tabs, a missing field, a date that is not
    one) -- it is skipped and named.
    """
    assert load_cross_venue_baseline(tmp_path / "absent.tsv") == {}

    good = "k-good\t2026-09-22\t2026-10-13\tsomeone\tbecause\n"
    path = tmp_path / "mixed.tsv"
    path.write_text(
        "# comment\n\n"
        + good
        + "k spaces not tabs 2026-09-22 2026-10-13 someone because\n"
        + "k-four-fields\t2026-09-22\tsomeone\tbecause\n"
        + "k-bad-date\tlast tuesday\t2026-10-13\tsomeone\tbecause\n"
        + "k-no-why\t2026-09-22\t2026-10-13\tsomeone\t\n")
    with caplog.at_level(logging.WARNING, logger="tbot.storage.trades"):
        loaded = load_cross_venue_baseline(path)

    assert list(loaded) == ["k-good"]
    said = " ".join(r.getMessage() for r in caplog.records)
    for bad in ("k spaces", "k-four-fields", "k-bad-date", "k-no-why"):
        assert bad in said, f"the skipped line {bad!r} was not named"


def test_a_report_that_fails_never_stops_a_boot_and_still_says_error(
        tmp_path, caplog, monkeypatch):
    """`build()` is not inside any `try`: a reporter that raised is a boot loop.

    Whatever goes wrong while the list is applied, replay still returns the book
    and every skipped fill is still an ERROR -- the old behaviour, not silence.
    """
    conn = _ledger_with_three_legacy_and_a_new_one(tmp_path)

    def boom(*_a, **_k):
        raise RuntimeError("the baseline reader broke")

    monkeypatch.setattr(trades, "load_cross_venue_baseline", boom)

    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        pf = rebuild_portfolio(conn, 1000.0)          # must not raise

    (error,) = _cross_venue_errors(caplog)
    assert "4 NEW" in error.getMessage()
    held = next(p for p in pf.open_positions if p.occ_symbol == OCC)
    assert held.quantity == 4 and held.venue == "webull"


def test_the_shipped_baseline_lines_are_complete_and_agree_with_their_keys():
    """Every line says what, when, why and who; and the date is the key's date."""
    shipped = load_cross_venue_baseline()
    assert set(PHANTOM_SELLS) <= set(shipped), (
        "the three 2026-09-22 phantom sells are the first entries of the list; "
        "one of them was removed, and the ERROR is back at every boot")
    for key, entry in shipped.items():
        assert entry.key == key
        assert dt.date.fromisoformat(entry.filled_on) <= dt.date.fromisoformat(
            entry.acknowledged_on)
        assert f"|{entry.filled_on}|" in key, (
            f"{key!r}: the filled-on column disagrees with the date inside the key")
        assert entry.acknowledged_by.strip()
        assert len(entry.why) >= 60, f"{key!r}: a reason is a sentence, not a tag"


def test_the_shipped_baseline_quiets_the_three_phantom_sells_of_the_real_ledger(
        caplog):
    """End to end on the recorded 93 fills: the boot line the operator sees.

    The fixture is the ledger as of 2026-10-03 (tests/fixtures), so the keys are
    the live ones, and the cash is the book the live bot booted with. No ERROR;
    one INFO naming three; and the same cash as with the list removed.
    """
    from tests.test_capital_identity import fixture_rows

    rows = fixture_rows()
    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        pf = rebuild_portfolio(None, 1000.0, fills=rows, capital_events=[])

    assert not _cross_venue_errors(caplog), [
        r.getMessage()[:200] for r in _cross_venue_errors(caplog)]
    (line,) = _acknowledgement_lines(caplog)
    assert "3 legacy" in line.getMessage() and "none absorbed" in line.getMessage()
    assert pf.mandate_exclusion.cross_venue_sells == 3


def test_a_fourth_phantom_beside_the_shipped_three_is_the_only_error(caplog):
    """The scenario the row exists for, on the real ledger shape.

    The recorded 93 fills (three acknowledged by the shipped list) and then one
    more simulator sell against a Webull lot, as the next launchd slip would
    write it. Exactly it, and only it, is the ERROR.
    """
    from tests.test_capital_identity import fixture_rows

    rows = fixture_rows()
    last = max(f.filled_at for _o, _k, f in rows)
    occ = "TSLA261016C00400000"
    new_key = "exit|2026-10-14|TSLA261016C00400000:sell:1|1|0.90#0:0"
    rows += [
        ("x-buy", "entry|2026-10-14|TSLA261016C00400000:buy:1|1|1.00#0:0",
         Fill(occ_symbol=occ, quantity=1, price=1.00, fees=0.05,
              filled_at=last + dt.timedelta(hours=1), spread_at_fill=0.04,
              venue="webull")),
        ("x-sell", new_key,
         Fill(occ_symbol=occ, quantity=-1, price=0.90, fees=0.05,
              filled_at=last + dt.timedelta(hours=2), spread_at_fill=0.04,
              venue="simulator")),
    ]

    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        pf = rebuild_portfolio(None, 1000.0, fills=rows, capital_events=[])

    (error,) = _cross_venue_errors(caplog)
    said = error.getMessage()
    assert "replay skipped 4 cross-venue fill(s)" in said and "1 NEW" in said
    assert new_key in said and occ in said
    for old in PHANTOM_SELLS:
        assert old not in said
    (line,) = _acknowledgement_lines(caplog)
    assert "3 legacy" in line.getMessage()
    held = next(p for p in pf.open_positions if p.occ_symbol == occ)
    assert held.quantity == 1 and held.venue == "webull"


@pytest.mark.parametrize("dropped", [0, 1, 2])
def test_removing_one_acknowledgement_brings_exactly_that_fill_back_as_an_error(
        caplog, monkeypatch, tmp_path, dropped):
    """The list is per fill: take one out and that one, and only that one, is new."""
    from tests.test_capital_identity import fixture_rows

    shipped = list(load_cross_venue_baseline())
    kept = [k for i, k in enumerate(shipped) if i != dropped]
    monkeypatch.setattr(trades, "CROSS_VENUE_BASELINE_PATH",
                        _baseline_file(tmp_path, kept))

    with caplog.at_level(logging.INFO, logger="tbot.storage.trades"):
        rebuild_portfolio(None, 1000.0, fills=fixture_rows(), capital_events=[])

    (error,) = _cross_venue_errors(caplog)
    assert "1 NEW" in error.getMessage()
    assert shipped[dropped] in error.getMessage()
    for k in kept:
        assert k not in error.getMessage()
