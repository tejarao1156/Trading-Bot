"""Reproduce, using the project's own fixture, what /api/blockers showed live."""
import dataclasses
import datetime as dt

from tbot.data.chain_router import ChainRouter, SourceNotDue


def fresh(snap, at, delay=0.0):
    return dataclasses.replace(snap, snapshot_ts=at - dt.timedelta(seconds=delay),
                               ingest_ts=at, publisher_stamped=True, assumed_delay_s=0.0)


def test_agreement_can_name_the_chosen_source_as_its_own_validator(snapshot):
    t0 = dt.datetime(2026, 9, 8, 14, 0, tzinfo=dt.UTC)
    state = {"cboe_due": True}

    def cboe(now):
        if not state["cboe_due"]:
            raise SourceNotDue()
        return fresh(snapshot, now, delay=900)          # 15-min delayed

    def nasdaq(now):
        # same book, presented fresh, as Nasdaq is
        return dataclasses.replace(fresh(snapshot, now), source="nasdaq_chain")

    r = ChainRouter(fetchers=[("cboe_delayed", cboe), ("nasdaq_chain", nasdaq)])

    sel = r.fetch(t0)
    print("\ncycle 1 chosen:", sel.chosen, "agreement against:",
          sel.agreement.against if sel.agreement else None)
    assert sel.chosen == "cboe_delayed"
    assert sel.agreement.against == "nasdaq_chain"

    # 60s later Cboe's rate limiter says not due, so Nasdaq wins.
    state["cboe_due"] = False
    sel2 = r.fetch(t0 + dt.timedelta(seconds=60))
    print("cycle 2 chosen:", sel2.chosen, "agreement against:", sel2.agreement.against,
          "error:", sel2.agreement.error, "sources_agreeing:", sel2.sources_agreeing)
    print("operator summary:", sel2.summary())

    assert sel2.chosen == "nasdaq_chain"
    # The chosen source is reported as its own independent cross-check.
    assert sel2.agreement.against == sel2.chosen
    assert sel2.sources_agreeing == 2
