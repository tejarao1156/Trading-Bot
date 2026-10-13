"""A gate for tests that need a model client and not a model gate.

``OpenRouterClient`` and ``DecisionClient`` take a gate as a required argument
with no default, so that no caller can send a prompt without hours, plan, pin,
breaker, reservation and kill-file checks in front of it. A test that exercises a
client's request or parse logic, and not the gate, hands it this one.

It lives in ``tests/`` and cannot be imported from ``src`` (a test fails the build
if a module under ``src`` imports ``tests`` or defines a class named like this).
It admits every request, reserves nothing, books nothing and settles nothing; it
only remembers what it was asked, so a test can look.
"""
from __future__ import annotations

import datetime as dt

from tbot.compute.timeto import market_date
from tbot.llm import hours
from tbot.llm.gate import Admission, EgressRequest, ReleaseWhy, SettleInfo, Ticket


class PermissiveTestGate:
    """Admits everything. Settles nothing."""

    def __init__(self) -> None:
        self.admitted: list[EgressRequest] = []
        self.rechecked: list[Ticket] = []
        self.settled: list[tuple[Ticket, SettleInfo]] = []
        self.released: list[tuple[Ticket, ReleaseWhy]] = []
        self.server_dates: list[str | None] = []

    def _ticket(self, req: EgressRequest | None = None) -> Ticket:
        now = hours.wall_now()
        return Ticket(
            call_key=req.call_key if req else "", market_date=market_date(now),
            model_id=req.model_id if req else "", route=req.route if req else None,
            use=req.use if req else None, sent_at_utc=now)

    def admit(self, req: EgressRequest) -> Admission:
        self.admitted.append(req)
        return Admission(True, ticket=self._ticket(req))

    def recheck(self, ticket: Ticket) -> Admission:
        self.rechecked.append(ticket)
        return Admission(True, ticket=ticket)

    def settle(self, ticket: Ticket, info: SettleInfo) -> None:
        self.settled.append((ticket, info))

    def release(self, ticket: Ticket, why: ReleaseWhy) -> None:
        self.released.append((ticket, why))

    def admit_listing(self) -> Admission:
        now = hours.wall_now()
        return Admission(True, ticket=Ticket(
            call_key="", market_date=market_date(now), model_id="", route=None, use=None,
            sent_at_utc=now, listing=True))

    def observe_server_date(self, header: str | None, local: dt.datetime) -> None:
        self.server_dates.append(header)

    def status(self) -> dict:
        return {"gate": "PermissiveTestGate"}
