"""The agent layer: the model/code boundary, the REVIEW sentinel, and degradation."""
import ast
import dataclasses
import datetime as dt
import pathlib
import time

import pytest

from tbot.agents import schemas
from tbot.agents.panel import (
    DIRECTIONAL_PRIOR,
    AgentPanel,
    deterministic_view,
)
from tbot.agents.schemas import (
    Conviction,
    Direction,
    parse_news_view,
    parse_panel_view,
)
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


@pytest.fixture()
def router(tmp_path):
    led = QuotaLedger(tmp_path / "q.sqlite3",
                      quotas={"openrouter": ProviderQuota("openrouter", 20, 50)})
    yield FreeFirstRouter(ledger=led)
    led.close()


def responder(payloads):
    """A fake model returning the given JSON strings in order."""
    seq = list(payloads)

    def call(model, prompt):
        return (200, seq.pop(0) if seq else "{}", 100, 20)
    return call


# ------------------------------------------------------- the model boundary
def _schema_dataclasses():
    """Every dataclass the schema module exposes, found rather than listed.

    The previous version of this test named ``NewsView`` and ``PanelView``, so a
    third schema with a ``strike`` field on it would have been added, tested,
    merged and never noticed. Enumerating the module closes that: a new schema
    is covered the moment it exists.
    """
    found = [obj for obj in vars(schemas).values()
             if dataclasses.is_dataclass(obj) and isinstance(obj, type)]
    assert {c.__name__ for c in found} >= {"NewsView", "PanelView"}
    return found


def test_a_model_cannot_express_a_price_or_a_size():
    """The most important boundary in the system.

    Read through ``dataclasses.fields`` rather than ``__slots__``: slots list
    only what a class declares itself, so a field inherited from a base class
    was invisible to the old check.
    """
    forbidden = ("price", "limit", "quantity", "qty", "size", "strike",
                 "contract", "target", "occ", "symbol", "notional", "shares",
                 "amount", "usd", "dollar", "cost", "premium", "delta",
                 "expiry", "strikes", "leg", "order")
    for cls in _schema_dataclasses():
        names = {f.name for f in dataclasses.fields(cls)}
        for word in forbidden:
            offenders = [n for n in names if word in n]
            assert not offenders, f"{cls.__name__}: {offenders}"


def test_no_schema_field_can_hold_a_number_at_all():
    """The structural form of the rule, and the one a rename cannot evade.

    A field called ``magnitude`` passes every name check and is a price with a
    different label. So no schema field may be numeric: the only types allowed
    are the closed enums, free text, and a boolean flag. ``bool`` is admitted
    explicitly -- it subclasses ``int`` in Python, and a flag is not a quantity.
    ``Subject`` joined the list when the shadow views arrived: a closed enum
    (tesla, third_party, unclear, review), and the widening is to closed enums
    ONLY. ``tests/test_llm_parse_strict.py`` pins this set by equality, so it
    cannot be loosened to a numeric type without failing there.
    """
    allowed = {"str", "bool", "Direction", "Conviction", "Subject"}
    for cls in _schema_dataclasses():
        for f in dataclasses.fields(cls):
            annotation = f.type if isinstance(f.type, str) else f.type.__name__
            assert annotation in allowed, f"{cls.__name__}.{f.name}: {annotation}"


def test_the_parsers_never_coerce_anything_to_a_number():
    """No number a model emits is ever treated as a measurement.

    Checked in the source rather than by example, because an example only
    proves the inputs it was given. A single ``float(payload["x"])`` anywhere in
    this module would turn model text into arithmetic, and a test that calls
    the parser with two payloads would not see it.
    """
    source = pathlib.Path(schemas.__file__).read_text()
    tree = ast.parse(source)
    numeric = {"int", "float", "complex", "Decimal", "eval", "literal_eval"}
    called = {node.func.id for node in ast.walk(tree)
              if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)}
    assert not (called & numeric), sorted(called & numeric)


def test_a_numeric_string_from_a_model_stays_a_string():
    """The behavioural companion: a model answering with a price gets nowhere."""
    view = parse_news_view({"direction": "up", "conviction": "high",
                            "event_class": 362.5,
                            "rationale": {"limit_price": 3.15}})
    assert isinstance(view.event_class, str)
    assert isinstance(view.rationale, str)
    assert not any(isinstance(getattr(view, f.name), (int, float))
                   and not isinstance(getattr(view, f.name), bool)
                   for f in dataclasses.fields(view))


def test_the_triage_prompt_forbids_prices():
    from tbot.agents.panel import PANEL_PROMPT, TRIAGE_PROMPT

    for prompt in (TRIAGE_PROMPT, PANEL_PROMPT):
        assert "position sizes" in prompt
        assert "Do not mention prices" in prompt or "Never mention prices" in prompt


# --------------------------------------------------------- REVIEW sentinel
def test_an_unparseable_response_becomes_review_not_a_default():
    """A parse failure must be visible, never silently neutral."""
    view = parse_news_view(None, raw="I think it goes up!")
    assert view.direction is Direction.REVIEW
    assert view.needs_review
    assert not view.is_tradeable


def test_an_unknown_direction_becomes_review():
    view = parse_news_view({"direction": "sideways", "conviction": "high"})
    assert view.direction is Direction.REVIEW


def test_a_missing_conviction_is_none_not_high():
    view = parse_news_view({"direction": "up"})
    assert view.conviction is Conviction.NONE
    assert not view.is_tradeable


def test_only_a_convicted_directional_view_is_tradeable():
    assert parse_news_view({"direction": "up", "conviction": "high"}).is_tradeable
    assert parse_news_view({"direction": "up", "conviction": "medium"}).is_tradeable
    assert not parse_news_view({"direction": "up", "conviction": "low"}).is_tradeable
    assert not parse_news_view({"direction": "unclear", "conviction": "high"}).is_tradeable


def test_panel_dissent_blocks_a_trade():
    """Balanced bull and bear cases are a reason not to act."""
    panel = parse_panel_view({"direction": "up", "conviction": "high", "dissent": True})
    assert not panel.is_tradeable


def test_panel_requires_high_conviction():
    medium = {"direction": "up", "conviction": "medium", "dissent": False}
    high = {"direction": "up", "conviction": "high", "dissent": False}
    assert not parse_panel_view(medium).is_tradeable
    assert parse_panel_view(high).is_tradeable


def test_free_text_fields_are_truncated_not_trusted():
    view = parse_news_view({"direction": "up", "conviction": "high",
                            "rationale": "x" * 5000})
    assert len(view.rationale) <= 500


# ------------------------------------------------------------ deterministic
def test_a_recall_has_a_downward_prior():
    assert DIRECTIONAL_PRIOR[EventClass.RECALL] is Direction.DOWN


def test_an_unknown_class_stays_unclear_rather_than_guessing():
    view = deterministic_view(cluster(event=EventClass.UNCLASSIFIED), 0.9)
    assert view.direction is Direction.UNCLEAR
    assert not view.is_tradeable


def test_the_deterministic_view_is_capped_at_medium_conviction():
    """A keyword prior is weaker evidence than a reasoned read."""
    view = deterministic_view(cluster(), 0.99)
    assert view.conviction is not Conviction.HIGH


# ------------------------------------------------------------------ budget
def test_a_weak_cluster_costs_no_model_call(router):
    panel = AgentPanel(router=router, call=responder([]))
    weak = cluster(source="stocktwits", n=1)
    result = panel.evaluate(weak, T0)
    assert result.model_calls == 0
    assert "below triage threshold" in result.notes[0]


def test_a_strong_cluster_spends_one_call_for_triage(router):
    panel = AgentPanel(router=router, call=responder(
        ['{"direction":"down","conviction":"medium","rationale":"recall"}']))
    result = panel.evaluate(cluster(), T0)
    assert result.model_calls == 1
    assert result.panel is None


def test_the_panel_convenes_only_on_a_high_conviction_strong_cluster(router):
    panel = AgentPanel(router=router, call=responder([
        '{"direction":"down","conviction":"high","rationale":"recall"}',
        '{"direction":"down","conviction":"high","dissent":false,"rationale":"agreed"}',
    ]))
    result = panel.evaluate(cluster(), T0)
    assert result.model_calls == 2
    assert result.panel is not None
    assert result.is_actionable


def test_a_medium_conviction_view_does_not_convene_the_panel(router):
    panel = AgentPanel(router=router, call=responder([
        '{"direction":"down","conviction":"medium","rationale":"recall"}']))
    result = panel.evaluate(cluster(), T0)
    assert result.model_calls == 1
    assert "panel not convened" in result.notes[-1]


def test_the_daily_call_budget_is_respected(router):
    panel = AgentPanel(router=router, call=responder(
        ['{"direction":"down","conviction":"medium"}'] * 100),
        max_calls_per_day=2)
    for _ in range(5):
        panel.evaluate(cluster(), T0)
    assert panel.calls_today <= 2


def test_the_budget_resets_on_a_new_day(router):
    panel = AgentPanel(router=router, call=responder(
        ['{"direction":"down","conviction":"medium"}'] * 100),
        max_calls_per_day=1)
    panel.evaluate(cluster(), T0)
    assert panel.calls_today == 1
    panel.evaluate(cluster(), T0 + dt.timedelta(days=1))
    assert panel.calls_today == 1


# -------------------------------------------------------------- degradation
def test_no_router_still_produces_a_view():
    """The floor the system never drops below."""
    panel = AgentPanel(router=None, call=None)
    result = panel.evaluate(cluster(), T0)
    assert result.degraded
    assert result.view.direction is Direction.DOWN
    assert "no model available" in " ".join(result.notes)


def test_an_exhausted_router_degrades_rather_than_blocking(router, tmp_path):
    for _ in range(50):
        router.ledger.record("openrouter", T0)
    panel = AgentPanel(router=router, call=responder(['{"direction":"up"}']))
    result = panel.evaluate(cluster(), T0)
    assert result.degraded
    assert result.view is not None, "a view is still produced"


def test_an_unparseable_triage_response_stops_short_of_the_panel(router):
    panel = AgentPanel(router=router, call=responder(["I reckon it goes down"]))
    result = panel.evaluate(cluster(), T0)
    assert result.view.needs_review
    assert result.panel is None
    assert not result.is_actionable


def test_json_embedded_in_prose_is_still_accepted(router):
    """Free models frequently ignore a structured-output request."""
    panel = AgentPanel(router=router, call=responder([
        'Sure!\n{"direction":"down","conviction":"medium"}\nHope that helps.']))
    result = panel.evaluate(cluster(), T0)
    assert result.view.direction is Direction.DOWN


def test_a_fenced_json_block_is_accepted(router):
    """Measured 2026-09-08: three of the four free models that answered wrapped
    the object in a ```json fence."""
    panel = AgentPanel(router=router, call=responder([
        '```json\n{"direction": "down", "conviction": "medium", '
        '"event_class": "recall", "rationale": "a safety defect"}\n```']))
    result = panel.evaluate(cluster(), T0)
    assert result.view.direction is Direction.DOWN
    assert result.view.conviction is Conviction.MEDIUM


# ----------------------------------------------------------- the wall clock
def test_the_stage_stops_at_its_budget(router):
    """The trading loop never waits on a model. One free model took 167s."""
    def slow(model, prompt):
        time.sleep(0.05)
        return (500, "overloaded", 0, 0)

    panel = AgentPanel(router=router, call=slow, budget_s=0.06)
    started = time.monotonic()
    result = panel.evaluate(cluster(), T0)
    assert time.monotonic() - started < 1.0
    assert result.degraded
    assert result.view.direction is Direction.DOWN, "the deterministic view stands"


def test_an_exhausted_budget_spends_no_call(router):
    calls = []

    def counted(model, prompt):
        calls.append(model.model_id)
        return (200, '{"direction":"down","conviction":"medium"}', 10, 5)

    panel = AgentPanel(router=router, call=counted, budget_s=0.0)
    result = panel.evaluate(cluster(), T0)
    assert calls == []
    assert result.degraded


# ----------------------------------------------------------- prompt hygiene
def test_a_prompt_carrying_account_state_never_reaches_the_router(router):
    """Every prompt is public. The check runs before the router because the
    router books a request against the daily quota whether or not it succeeds."""
    calls = []

    def counted(model, prompt):
        calls.append(prompt)
        return (200, '{"direction":"up","conviction":"high"}', 10, 5)

    panel = AgentPanel(router=router, call=counted)
    leaky = cluster(title="buying power 1200 and a recall")
    result = panel.evaluate(leaky, T0)
    assert calls == [], "nothing left the process"
    assert panel.refusals == 1
    assert result.degraded
    assert router.ledger.usage("openrouter", T0)[0] == 0, "no quota was spent"


def test_the_status_is_readable_and_holds_no_control(router):
    panel = AgentPanel(router=router, call=responder([]))
    status = panel.status(T0)
    assert status["enabled"] is True
    assert status["router"]["paid_enabled"] is False
    assert not any(callable(v) for v in status.values())
