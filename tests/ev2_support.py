"""Canned answers for the EV-2 reader (not collected: no ``test_`` prefix).

``/api/event_study`` as the handler serves it when no study has been written, so a
whole-page fixture answers it and the page's panel draws something.
"""
from __future__ import annotations


def event_study_missing() -> dict:
    return {"available": False, "status": "not_produced",
            "note": "no study has been written: scripts/historical_event_study.py writes this "
                    "file (by hand once, then nightly through the nightly runner)",
            "path": "event_study.json", "kinds": None}
