"""Hunk H-M12 (text for W2-PAGE or the integrator; RED until ``hunks/H-M12-applied-at-text.patch`` is applied).

Review M12 (21 Nov 2026). Since ``a527f5de`` a Sell request's ``applied_at`` is the instant the resolution
RAN (``Application._applied_instant``: the wall clock, never earlier than the cycle's start or the
request), not the cycle's clock. Three places in W2-PAGE's files still say "the resolving cycle's clock"
(the docstring of ``web/api.py`` ``_manual_close_recent``, two comments of ``web/static/index.html``). Text
only: ``seconds_to_fill`` is ``filled_at`` less ``requested_at`` and does not read ``applied_at``.

The tests read the two files as text and the stale sentence is the one the first build of N16 wrote.
"""
import pathlib

import tbot

WEB = pathlib.Path(tbot.__file__).resolve().parent / "web"
STALE = ("resolving CYCLE's clock", "resolving cycle's clock", "a cycle resolves with its own clock",
         "stamps it with the start of the")


def test_the_page_files_said_applied_at_is_the_cycles_clock():
    said = {name: [s for s in STALE if s in text]
            for name, text in (("api.py", (WEB / "api.py").read_text()),
                               ("index.html", (WEB / "static" / "index.html").read_text()))}
    assert said == {"api.py": [], "index.html": []}, said


def test_the_page_files_now_say_when_the_resolution_ran():
    api = (WEB / "api.py").read_text()
    html = (WEB / "static" / "index.html").read_text()
    assert "the instant the resolution RAN" in api
    assert "when the resolution RAN" in html
