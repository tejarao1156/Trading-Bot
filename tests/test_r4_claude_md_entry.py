"""R4's CLAUDE.md entries and the constants' notes, held to what happened on 17 Nov 2026.

R4 (parallel Webull option-snapshot batches) was built in the afternoon and reviewed that night.
The review found five things in its own text, each a claim that did not match the record or the
code. These tests keep each one from coming back. They read text, so each says what it protects.

Each test is named after the mistake it prevents.
"""
from __future__ import annotations

import pathlib
import re

import tbot.data.webull_chain as wc

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLAUDE = (ROOT / "CLAUDE.md").read_text()
CHAIN_SRC = pathlib.Path(wc.__file__).read_text()
CONFIG_SRC = (pathlib.Path(wc.__file__).parent.parent / "config.py").read_text()


def _flat(text: str) -> str:
    return " ".join(text.split())


RATE_ENTRY = _flat(CLAUDE[CLAUDE.index("*Raised to 240, 17 Nov 2026"):
                          CLAUDE.index("- **Webull chain concurrency (R4), 17 Nov 2026")])
R4_ENTRY = _flat(CLAUDE[CLAUDE.index("- **Webull chain concurrency (R4), 17 Nov 2026"):
                        CLAUDE.index("## 3. The model boundary")])
CHAIN_FLAT = _flat(CHAIN_SRC)


def test_the_premium_words_were_dated_about_1525():
    """The operator wrote them at 15:41 ET, answering a 15:29 ET question; the entries first said
    "about 15:25 ET". Every remaining mention of 15:25 must say it was wrong."""
    for name, text in (("rate entry", RATE_ENTRY), ("R4 entry", R4_ENTRY),
                       ("constants' notes", CHAIN_FLAT)):
        assert "15:41 ET" in text, f"{name} does not give 15:41 ET"
        for hit in re.finditer(r"15:25", text):
            assert "wrong" in text[hit.start():hit.start() + 160], \
                f"{name} still gives 15:25 as the time of his words"


def test_the_rate_limit_page_evidence_was_left_out_of_the_cap_notes():
    """His Webull page (17:04 ET) shows 1,500 requests a minute for option snapshots and for the
    option contract list. The text says so, and says the cap stays 240."""
    for name, text in (("rate entry", RATE_ENTRY), ("constants' notes", CHAIN_FLAT)):
        assert "17:04 ET" in text, name
        assert "1,500 requests a minute for option snapshots and for the option contract list" \
            in text, name
        assert "stays 240" in text, name
    assert "1,500 requests a minute" in R4_ENTRY and "stays 240" in R4_ENTRY
    assert wc.SNAPSHOT_REQUESTS_PER_60S == 240 and wc.LISTING_REQUESTS_PER_60S == 240


def test_r4_was_said_to_be_locked_to_paper_when_the_code_does_not_lock_it():
    """"Paper account only" in the title was read as an enforced pin. The entry says plainly it is
    not locked in code, and this test holds the claim to the code: nothing in ``config.py`` (where
    ``enforce_profile``, ``PROD_PINNED`` and ``PROD_CEILINGS`` live) names the four constants.
    If a lock is ever added, this test fails and the entry must be rewritten."""
    assert "not locked to paper in code" in R4_ENTRY[:260]
    assert "nothing in `enforce_profile`, `PROD_PINNED` or `PROD_CEILINGS` reads them" in R4_ENTRY
    assert "NOT locked to paper in code" in CHAIN_FLAT
    for name in ("CHAIN_CONCURRENCY", "CHAIN_RETRIES", "SNAPSHOT_REQUESTS_PER_60S",
                 "LISTING_REQUESTS_PER_60S"):
        assert name not in CONFIG_SRC, f"config.py now names {name}: the entry's claim is stale"


def test_the_rollback_was_still_set_chain_concurrency_to_one():
    """R4 is removed completely by a fast-forward to the prepared revert branch, then a restart.
    "Set CHAIN_CONCURRENCY = 1" leaves the pool code, the breaker lock, the reader calls, the log
    lines and the caps in the build, and is not the rollback."""
    for name, text in (("R4 entry", R4_ENTRY), ("rate entry", RATE_ENTRY),
                       ("constants' notes", CHAIN_FLAT)):
        assert "ll/r4-rollback" in text, name
        assert "fast-forward" in text, name
    assert "**Rollback:** set `CHAIN_CONCURRENCY = 1`" not in R4_ENTRY
    assert "Rollback.** Set this constant to 1" not in CHAIN_FLAT
    assert "is no longer the rollback" in R4_ENTRY
    assert "NOT \"set this constant to 1\"" in CHAIN_FLAT


def test_the_worker_exception_note_said_it_was_counted_toward_the_breaker():
    """A worker that raises returns no rows and is not counted toward the reader's breaker (code
    and tests agree; ``tests/test_webull_chain_concurrency.py``). The entry and the docstring say
    so, and the old words, "counted as that batch's failure", appear only as the error they were."""
    assert "NOT counted toward the breaker" in R4_ENTRY
    for name, text in (("R4 entry", R4_ENTRY), ("builder", CHAIN_FLAT)):
        for hit in re.finditer(r"counted as that batch's failure", text):
            assert "wrong" in text[hit.start():hit.start() + 200] or \
                "was wrong" in text[max(0, hit.start() - 200):hit.start()], name
    assert "is not counted toward the reader's breaker" in CHAIN_FLAT


def test_the_two_log_lines_were_not_written_in_the_entry():
    """The entry names both lines, in the words the builder writes them."""
    assert "option snapshots at boot: in flight N, retries M, cap K a minute" in R4_ENTRY
    assert "option snapshots this read: in flight N, retries used M, requests R" in R4_ENTRY
    assert "never by `app.py`" in R4_ENTRY
