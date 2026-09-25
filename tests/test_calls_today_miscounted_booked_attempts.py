"""Regression tests for llm-agents#7 (BLIND-RUN-REST3.json survivors[80]).

``AgentPanel.calls_today`` is an in-process pacer for ``_budget_ok`` only: it
adds 1 on a successful ``_ask`` and 0 on a caught ``RouterError``, however many
models a rotation actually tried, and it is zeroed by every process restart.
``status()`` published that same number under the ``calls_today`` key, so the
dashboard read "calls today 0 of 45" (or an undercount) while
``FreeFirstRouter.ledger`` -- durable, booked once per attempt whether it
succeeded or not -- already knew the true, higher figure. Three ways that
mismatch showed up, each reproduced below:

1. A rotation that raises ``RouterError`` after booking one or more failed
   attempts credits status() with 0.
2. A rotation that succeeds only after retrying a failed model credits
   status() with 1, however many attempts were actually booked.
3. A process restart zeroes the in-memory counter while the ledger (on disk)
   still holds the day's real total, so a fresh ``AgentPanel`` understates a
   day that is not fresh at all.
"""
import datetime as dt

import pytest

from tbot.agents.panel import AgentPanel
from tbot.data.news import EventClass, NewsCluster, NewsItem
from tbot.llm.quota import ProviderQuota, QuotaLedger
from tbot.llm.router import FreeFirstRouter

T0 = dt.datetime(2026, 9, 4, 14, 0, tzinfo=dt.UTC)


def cluster(*, source="sec_edgar", title="Tesla recalls 12,000 vehicles",
            event=EventClass.RECALL, n=1) -> NewsCluster:
    return NewsCluster(
        cluster_id="c1",
        items=[NewsItem(news_id=f"{source}:{i}", source=source, title=title,
                        published_ts=T0, origin_domain=f"origin{i}.com")
               for i in range(n)],
        event_class=event,
    )


def responder(payloads):
    seq = list(payloads)

    def call(model, prompt):
        return (200, seq.pop(0) if seq else "{}", 100, 20)
    return call


@pytest.fixture()
def router(tmp_path):
    led = QuotaLedger(tmp_path / "q.sqlite3",
                      quotas={"openrouter": ProviderQuota("openrouter", 20, 50)})
    yield FreeFirstRouter(ledger=led)
    led.close()


# --------------------------------------------------------------- RouterError
def test_a_router_error_still_shows_in_calls_today_after_it_books_requests(router):
    """A rotation that fails after booking attempts must still be visible:
    the ledger already spent real quota even though ``_ask`` returned None.
    """
    def always_fails(model, prompt):
        return (500, "upstream overloaded", 0, 0)

    panel = AgentPanel(router=router, call=always_fails)
    payload, _raw, degraded = panel._ask("prompt", T0, remaining_s=15.0)

    assert payload is None
    assert degraded is True
    booked = router.ledger.usage("openrouter", T0)[0]
    assert booked > 0, "the rotation must have booked at least one attempt"
    assert panel.status(T0)["calls_today"] == booked


# ------------------------------------------------------------ multi-attempt
def test_a_multi_attempt_success_credits_every_attempt_it_booked(router):
    """One failed model followed by one that answers still books two ledger
    requests; status() must not flatten that to one call.
    """
    calls = {"n": 0}

    def flaky(model, prompt):
        calls["n"] += 1
        if calls["n"] == 1:
            return (500, "overloaded", 0, 0)
        return (200, '{"direction":"down","conviction":"medium"}', 10, 5)

    panel = AgentPanel(router=router, call=flaky)
    payload, _raw, degraded = panel._ask("prompt", T0, remaining_s=15.0)

    assert degraded is False
    assert payload is not None
    booked = router.ledger.usage("openrouter", T0)[0]
    assert booked == 2, "one failed attempt plus the one that answered"
    assert panel.status(T0)["calls_today"] == booked


# -------------------------------------------------------------------- restart
def test_a_restart_does_not_zero_out_what_status_reports(router):
    """A restart clears the in-memory ``calls_today`` field on a fresh
    ``AgentPanel``, but the ledger it shares with the router lives on disk
    and does not reset, so status() must read the ledger, not the field.
    """
    first = AgentPanel(router=router, call=responder(
        ['{"direction":"down","conviction":"medium"}']))
    first.evaluate(cluster(), T0)
    assert first.calls_today == 1
    booked_before_restart = router.ledger.usage("openrouter", T0)[0]
    assert booked_before_restart >= 1

    # Simulate a process restart: a brand-new AgentPanel over the same
    # router/ledger, exactly as app.py rebuilds one at startup.
    restarted = AgentPanel(router=router, call=responder([]))
    assert restarted.calls_today == 0, "the in-memory pacer does reset"
    assert restarted.status(T0)["calls_today"] == booked_before_restart, (
        "status() must not report a fresh-looking 0 for a day that already "
        "spent real quota"
    )
