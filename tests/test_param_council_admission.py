"""``LiveGate.admit_council_call``: the lighter admission path for a rotating
free-model panel, modeled on ``admit_listing`` rather than on ``admit``.

Uses the real gate rig (``tests/_llm_gate_support.py``) the gate's own tests
already build: a real ``LiveGate`` over a real ``SpendLedger``, with the owner
proof and the kill file each independently controllable. No model is pinned for
this admission at all (unlike ``admit``, which requires one), which is the whole
point of the method.
"""
from __future__ import annotations

from _llm_gate_support import build_rig, et

from tbot.llm.gate import COUNCIL_KEY, Disposition, Refusal, ReleaseWhy, SettleInfo
from tbot.llm.pinned import HOST


def test_admit_council_call_succeeds_with_no_pin_and_no_price(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    admission = rig.gate.admit_council_call()
    assert admission.ok, admission.detail
    assert admission.ticket is not None
    assert admission.ticket.council is True
    assert admission.ticket.listing is False
    assert admission.ticket.model_id == ""
    assert admission.ticket.route is None


def test_admit_council_call_refuses_when_not_the_owner(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False, owner=False)
    admission = rig.gate.admit_council_call()
    assert not admission.ok
    assert admission.refusal is Refusal.NOT_OWNER


def test_admit_council_call_refuses_when_the_kill_file_is_present(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    rig.kill_file.write_text("off")
    admission = rig.gate.admit_council_call()
    assert not admission.ok
    assert admission.refusal is Refusal.KILL_FILE


def test_admit_council_call_refuses_when_shadow_is_off(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False, llm_shadow_enabled=False)
    admission = rig.gate.admit_council_call()
    assert not admission.ok
    assert admission.refusal is Refusal.SHADOW_OFF


def test_admit_council_call_refuses_when_its_own_breaker_is_open(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    key = (HOST, "council")
    assert key == COUNCIL_KEY
    for _ in range(3):
        rig.breaker.record_failure(key)
    admission = rig.gate.admit_council_call()
    assert not admission.ok
    assert admission.refusal is Refusal.BREAKER_OPEN


def test_admit_council_call_does_not_require_a_trading_hours_window(tmp_path, monkeypatch):
    """Unlike ``admit``, this is not gated by the open/close window or by the
    day's plan row -- a council pass is not a trading-hours question."""
    rig = build_rig(tmp_path, monkeypatch, now=et(2, 0), plan=False)  # well before the open
    admission = rig.gate.admit_council_call()
    assert admission.ok, admission.detail


def test_settling_a_council_ticket_never_touches_the_spend_ledger(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    admission = rig.gate.admit_council_call()
    assert admission.ok
    ticket = admission.ticket
    rig.gate.settle(ticket, SettleInfo(Disposition.RELEASED))
    # No llm_call row should exist for this (empty) call key: settle() for a
    # council ticket is breaker bookkeeping only, exactly like a listing ticket.
    assert rig.rows() == []
    rig.gate.release(ticket, ReleaseWhy.NOT_SENT)
    assert rig.rows() == []


def test_council_ticket_breaker_key_is_isolated_from_the_listing_breaker(tmp_path, monkeypatch):
    rig = build_rig(tmp_path, monkeypatch, plan=False)
    admission = rig.gate.admit_council_call()
    assert admission.ticket.breaker_key == (HOST, "council")
    listing = rig.gate.admit_listing()
    assert listing.ticket.breaker_key == (HOST, "listing")
    assert admission.ticket.breaker_key != listing.ticket.breaker_key
