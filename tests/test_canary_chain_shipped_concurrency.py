"""Canary: the option-chain read at the concurrency it SHIPS with (GA-B14 / GA-B25, 20 Nov 2026).

``tests/conftest.py`` builds the chain at ONE request in flight for every test
(``_the_chain_fetch_asks_one_batch_at_a_time_unless_a_test_asks``), so a fake reader that records
calls in a list gives the same order each run. The live bot ships ``CHAIN_CONCURRENCY`` 6 and
``CHAIN_RETRIES`` 2 (R4, 17 Nov 2026). Almost nothing in the suite runs the shipped path; the
tests that do are the concurrency file's, which build the builder with chosen arguments.

This builds ``WebullChainBuilder`` from its module defaults and **no constructor argument**, asks
for ``real_chain_concurrency`` so the constant is read as shipped, and holds six requests inside
the reader at the same moment with real threads. A defect that exists only when six requests are
in flight at once, or a default that quietly became 1, is found here and by nothing else that
runs with the suite's own world. The book it assembles must be the one the serial loop assembles
from the same answers.
"""
from __future__ import annotations

import threading

import tbot.data.webull_chain as wc
from tbot.data.webull_chain import WebullChainBuilder
from tests.test_webull_chain_concurrency import NOW, ScriptReader, _ask, _builder, _syms

SYMBOLS = _syms(240)                 # 12 batches of 20: two full waves of six
SHIPPED_WIDTH = 6


def _shipped(reader, tmp_path):
    """No ``concurrency=``, no ``retries=``, no cap: the module's own defaults."""
    tmp_path.mkdir(parents=True, exist_ok=True)
    return WebullChainBuilder(reader, tmp_path, rate_ledger_dir=tmp_path / "rate",
                              wall_clock=lambda: NOW)


def test_the_shipped_chain_read_held_one_request_at_a_time(real_chain_concurrency, tmp_path):
    barrier = threading.Barrier(SHIPPED_WIDTH, timeout=10)
    lock = threading.Lock()
    state = {"in_flight": 0, "most": 0}

    def script(n, batch):
        with lock:
            state["in_flight"] += 1
            state["most"] = max(state["most"], state["in_flight"])
        try:
            barrier.wait()           # opens only when six requests are inside the reader at once
        finally:
            with lock:
                state["in_flight"] -= 1
        return "ok"

    reader = ScriptReader(script)
    builder = _shipped(reader, tmp_path)
    assert wc.CHAIN_CONCURRENCY == SHIPPED_WIDTH and builder._chain_concurrency == SHIPPED_WIDTH
    assert builder._chain_retries == wc.CHAIN_RETRIES == 2

    out, asked = _ask(builder, SYMBOLS, budget=30.0)

    assert state["most"] == SHIPPED_WIDTH, (
        f"the shipped builder had {state['most']} request(s) in flight, not {SHIPPED_WIDTH}")
    assert asked == SYMBOLS and set(out) == set(SYMBOLS), "the shipped read lost symbols"
    assert len(reader.calls) == 12 and reader.snapshot_calls == [], (
        "the shipped builder ran the one-at-a-time loop")


def test_the_book_from_six_in_flight_was_not_the_book_from_one(real_chain_concurrency, tmp_path):
    """Same answers, same book: only the order they arrive in differs, and the book is assembled
    in batch order. (The suite's own world builds at 1; this builds one at 1 and one shipped.)"""
    answers = {s: f"quote-{s}" for s in SYMBOLS}

    serial_reader = ScriptReader()
    serial = _builder(serial_reader, tmp_path / "serial", concurrency=1)
    serial_out, serial_asked = _ask(serial, SYMBOLS, budget=30.0)

    wide_reader = ScriptReader()
    wide = _shipped(wide_reader, tmp_path / "wide")
    wide_out, wide_asked = _ask(wide, SYMBOLS, budget=30.0)

    assert serial_out == answers and wide_out == answers
    assert list(wide_out) == list(serial_out), "the book was not assembled in batch order"
    assert wide_asked == serial_asked
    assert sorted(s for batch in wide_reader.calls for s in batch) == sorted(SYMBOLS), (
        "a batch was sent twice or not at all")
