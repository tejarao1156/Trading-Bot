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

WHAT THIS PINS
    That the gate exists in BOTH places the host can be reached from -- the
    source list, which is policy, and the client, which is the only place a
    socket is opened -- and that the default is off. ``app.py`` constructs
    ``NasdaqChainClient()`` directly and would otherwise walk straight past a
    source-list-only gate.

    It does NOT pin the reading of the recorded parquet book: that data was
    lawfully obtained under the operator's earlier decision, and refusing to
    read it would destroy a record rather than stop a request.
"""

from __future__ import annotations

import datetime as dt
import pathlib

import pytest

from tbot.data.nasdaq_chain import NasdaqChainClient, nasdaq_allowed

MODULE = (pathlib.Path(__file__).resolve().parents[1]
          / "src" / "tbot" / "data" / "nasdaq_chain.py")


class _Refuses:
    """An HTTP client that fails the test if anything reaches the network."""

    def __init__(self):
        self.calls = 0

    def get(self, *a, **kw):
        self.calls += 1
        raise AssertionError(
            "a request went to api.nasdaq.com with TBOT_ALLOW_NASDAQ unset. "
            "robots.txt there is User-agent: * / Disallow: / , so the gate "
            "must refuse BEFORE the socket, not after the response")

    def close(self):
        pass


def test_the_default_is_off():
    """Not clearly permitted means off, without the operator doing anything."""
    assert nasdaq_allowed({}) is False
    assert nasdaq_allowed() is False, (
        "the suite must run with TBOT_ALLOW_NASDAQ unset, and the frozen "
        "import-time value must be False there")


@pytest.mark.parametrize("value", ["1", "true", "TRUE", "yes", " true "])
def test_the_operator_can_still_turn_it_on(value):
    """A disabled source is a decision the operator may reverse knowingly."""
    assert nasdaq_allowed({"TBOT_ALLOW_NASDAQ": value}) is True


@pytest.mark.parametrize("value", ["", "0", "false", "no", "maybe"])
def test_nothing_but_an_explicit_yes_arms_it(value):
    assert nasdaq_allowed({"TBOT_ALLOW_NASDAQ": value}) is False


def test_setting_it_after_import_does_not_arm_it(monkeypatch):
    """THE SPLIT THIS CLOSES, and it was in my own first draft of this gate.

    ``CHAIN_SOURCES`` is built at import and freezes its ``enabled`` flag
    there. ``app.build`` calls ``load_dotenv()`` and only then constructs the
    client. So a client that read ``os.environ`` live would be armed by a
    ``TBOT_ALLOW_NASDAQ`` in ``.env`` while the source list stayed disabled --
    one decision with two answers, and the permissive one winning: the host
    called while the policy said it must not be.

    The same ordering is the stated safety property behind
    ``app._WEBULL_ARMED_AT_START``. One frozen value, read by both.
    """
    monkeypatch.setenv("TBOT_ALLOW_NASDAQ", "true")
    assert nasdaq_allowed() is False, (
        "arming must be a HOST decision taken before import, not a file read "
        "afterwards. Set it in the launchd plist or the shell, not only .env")


def test_the_client_makes_no_request_when_it_is_not_armed(monkeypatch):
    """The gate is on the socket, not on the source list alone.

    ``app.py`` builds ``NasdaqChainClient()`` directly, so a gate that lived
    only in ``CHAIN_SOURCES`` would be a policy nobody enforced.
    """
    monkeypatch.setattr(NasdaqChainClient, "_refusal_logged", False)
    transport = _Refuses()

    client = NasdaqChainClient(client=transport)
    result = client.fetch(spot=370.0, asof=dt.date(2026, 9, 21))

    assert result is None, "an unarmed source answers with None, like a disabled one"
    assert transport.calls == 0


def test_the_source_list_agrees_with_the_client():
    """One decision, not two that can drift apart."""
    from tbot.data.sources import CHAIN_SOURCES

    spec = next(s for s in CHAIN_SOURCES if s.name == "nasdaq_chain")
    assert spec.enabled is False
    assert "TBOT_ALLOW_NASDAQ" in spec.note, (
        "a disabled source must say in its own note how to turn it on and why "
        "it is off, or the next reader finds a dead source and no reason")
    assert "robots.txt" in spec.note
    assert "nasdaq.com/legal" in spec.note, (
        "the source list must carry the stronger prohibition too, or a reader "
        "who only ever sees this list thinks the question is about robots.txt")


def test_arming_it_enables_the_source_list_too():
    """The armed case, measured in a FRESH interpreter.

    Not by reloading ``tbot.data.sources`` in-process: other tests hold its
    ``NewsPoller`` class and its module-level rotation state, and a reload
    swaps the class object out from under them. Reloading a module to test it
    broke five unrelated tests in this suite before this comment existed.
    """
    import os
    import subprocess
    import sys

    env = {**os.environ, "TBOT_ALLOW_NASDAQ": "true"}
    out = subprocess.run(
        [sys.executable, "-c",
         "from tbot.data.sources import CHAIN_SOURCES;"
         "print(next(s.enabled for s in CHAIN_SOURCES "
         "if s.name == 'nasdaq_chain'))"],
        capture_output=True, text=True, env=env,
        cwd=str(pathlib.Path(__file__).resolve().parents[1]))
    assert out.returncode == 0, out.stderr
    assert out.stdout.strip() == "True", (
        "TBOT_ALLOW_NASDAQ=true must arm the source list as well as the "
        f"client, or the two disagree about whether the host may be called. "
        f"Got {out.stdout!r} / {out.stderr!r}")


def test_the_docstring_states_the_decision_and_not_an_open_question():
    """"It is not resolved" is how a blanket Disallow survived seventeen days."""
    doc = MODULE.read_text()
    assert "DISABLED BY DEFAULT" in doc, (
        "the module must state that this source is off by default under the "
        "terms rule -- the reason being in code is not the same as the source "
        "being disabled")
    assert "it is not resolved" not in doc.lower(), (
        "an unresolved terms question beside a live network call IS a "
        "decision, made in the permissive direction")
    assert "Crawl-delay: 30" in doc, (
        "the mitigating citation quoted www.nasdaq.com/robots.txt's permissive "
        "half and omitted its rate limit. Quote the whole file or do not cite "
        "it")
    assert "different host" in doc.lower(), (
        "www.nasdaq.com is not api.nasdaq.com, and that is the reason the "
        "citation cannot be a defence at all")
    assert "TBOT_ALLOW_NASDAQ" in doc
    assert "www.nasdaq.com/legal" in doc, (
        "robots.txt is the weaker of the two prohibitions and the module must "
        "say so. Nasdaq's own Terms forbid 'any process, whether automated or "
        "manual, to capture data or content from the Service', and separately "
        "forbid extraction for 'development of artificial intelligence "
        "systems, machine learning models, or any other form of data analysis "
        "software'. That is not an arguable position and it must not be "
        "reduced back to a robots.txt debate")
    flat = " ".join(doc.split())
    assert "whether automated or manual, to capture data or content" in flat, (
        "quote the operative sentence, not a paraphrase of it")
    assert "machine learning models" in flat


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


def test_the_router_is_told_not_asked_rather_than_failed():
    """A source we chose not to call is not evidence the system is degraded.

    THE BUG THIS AVOIDS, which this repository has already paid for once. When
    ``_yahoo`` returned ``None`` while switched off, the router recorded "no
    data", ``get_chain`` turned it into a health failure, and any impaired
    source caps the capability ladder at L3_REDUCED -- so the bot ran the whole
    project at half size under a 0.75 confidence ceiling, with 21 consecutive
    fake failures on 2026-09-09 and every order in the ledger stamped L3.

    Disabling ``nasdaq_chain`` the same way would have reproduced it exactly.
    ``app._nasdaq`` therefore raises ``SourceNotDue``, which is the "not asked"
    outcome the fetch layer already distinguishes from "asked and did not
    answer".
    """
    app_src = (pathlib.Path(__file__).resolve().parents[1]
               / "src" / "tbot" / "app.py").read_text()
    body = app_src[app_src.index("def _nasdaq("):
                   app_src.index("    # Ordered by expected quality")]
    assert "SourceNotDue" in body, (
        "_nasdaq must raise SourceNotDue when the source is not armed, not "
        "return None. None is recorded as a failure, an impaired source caps "
        "the ladder at L3_REDUCED, and the bot halves its size over a source "
        "nothing asked")
    assert "nasdaq_enabled" in body, (
        "_nasdaq must read the SAME frozen spec the health layer reads, the "
        "way _yahoo does -- not os.environ after load_dotenv has run")
    at_none = body.index("return None")
    at_raise = body.index("raise SourceNotDue")
    assert at_raise < at_none, (
        "the refusal must come before any other return, or an unarmed source "
        "can still reach the router as a failure")
