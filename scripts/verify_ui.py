"""Point-by-point UI verification in a real browser.

Endpoint tests returning 200 did not catch a duplicate `const` that left every
panel blank for four days. Only a real browser executing the real script does.
This drives Chromium against the live dashboard, asserts each panel actually
rendered content, and reports any JavaScript error the page raised.

Run: .venv/bin/python scripts/verify_ui.py [url]
"""
from __future__ import annotations

import sys

from playwright.sync_api import sync_playwright

URL = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8787/"

# (heading shown to the operator, element id it fills, may be legitimately empty)
PANELS = [
    ("header chips",        "c-live",       False),
    ("market level",        "c-level",      False),
    ("session",             "c-session",    False),
    ("Breaking news",       "news-unsched", True),
    ("Put/call balance",    "pcboxes",      False),
    ("Busiest contracts",   "week",         False),
    ("Account",             "account",      False),
    ("By expiry date",      "forward",      False),
    ("Every traded contract", "fwdcontracts", False),
    ("Gamma by strike",     "gex",          False),
    ("Confidence bands",    "bands",        False),
    ("Chart read",          "regime",       True),
    ("Data accuracy",       "accuracy",     False),
    ("What it has learned", "learning",     True),
    ("Potential buys",      "watchlist",    False),
    ("What is stopping a trade", "blockers", False),
    ("Staying online",      "resilience",   False),
    ("Source health",       "health",       False),
    ("Open positions",      "positions",    False),
    ("Pair caption",        "pairasof",     False),
    ("Standing sell",       "protection",   False),
    ("Signal block",        "deskline",     False),
    ("Top picks, graded",   "shadow",       False),
    ("Refusals it recorded", "refusals",    False),
    # Empty is legitimate here: nothing may be scheduled inside the horizon.
    ("Known ahead",         "upcoming",     True),
    ("Cycle log",           "cycles",       False),
    ("Feature status",      "features",     True),
    # Added 2026-09-08 with the panels themselves. A panel this script does not
    # know about is a panel that can go blank without anyone finding out, which
    # is the exact failure this script exists to catch.
    ("What it is looking at", "potential",  False),
    ("Unplaceable news",    "news-unknown", True),
    ("Strategy lab",        "lab",          False),
    ("Trading days",        "days",         True),
    ("Every trade",         "trades",       True),
    # The Webull box. None of these may be empty even when nothing has traded
    # there: the mandate always has figures, the balance box always states what
    # it is and is not, and both tables carry an explicit "nothing has traded at
    # this venue yet" row. A blank one of these is the panel failing, not the
    # account being quiet -- which is the distinction the operator has to be
    # able to make at a glance.
    ("Webull mandate",      "webullmandate", False),
    ("Webull balance box",  "webullbroker", False),
    ("Webull positions",    "webullpos",    False),
    ("Webull trades",       "webulltrades", False),
    # The float, the reserve and the drawdown halt. The numbers and the note may
    # never be empty -- a halt this operator cannot see is a halt that stops the
    # desk in silence, and "no reading" is itself something the panel has to
    # say. The banner is empty exactly when nothing is halted, which is the one
    # of these four that is legitimately blank most of the time.
    ("Float split",         "ddkv",         False),
    ("Drawdown note",       "ddnote",       False),
    ("Drawdown banner",     "ddhalt",       True),
]


def main() -> int:
    errors: list[str] = []
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        page.on("console", lambda m: errors.append(f"console.{m.type}: {m.text}")
                if m.type == "error" else None)
        # NOT `networkidle`: the page polls every five seconds, so the network
        # may never go idle (a probe timed out at 60s). Wait instead for the
        # header's own "updated" chip to show an Eastern time, which is drawn
        # only once a refresh has landed.
        page.goto(URL, wait_until="domcontentloaded", timeout=45_000)
        page.wait_for_function(
            "() => /ET$/.test((document.getElementById('c-updated')"
            " || {}).textContent || '')", timeout=90_000)
        page.wait_for_timeout(2_000)          # let the rest of that refresh land

        print(f"{URL}\n")
        print(f"{'panel':<22}{'id':<15}{'chars':>7}  state")
        print("-" * 62)
        filled = empty_ok = missing = 0
        for label, eid, may_be_empty in PANELS:
            el = page.query_selector(f"#{eid}")
            if el is None:
                print(f"{label:<22}{eid:<15}{'--':>7}  ** ELEMENT MISSING **")
                missing += 1
                continue
            text = (el.inner_text() or "").strip()
            n = len(text)
            if n > 0:
                print(f"{label:<22}{eid:<15}{n:>7}  ok")
                filled += 1
            elif may_be_empty:
                print(f"{label:<22}{eid:<15}{n:>7}  empty (allowed)")
                empty_ok += 1
            else:
                print(f"{label:<22}{eid:<15}{n:>7}  ** BLANK **")
                missing += 1

        title = page.title()
        browser.close()

    print("-" * 62)
    print(f"title: {title!r}")
    print(f"{filled} rendered, {empty_ok} legitimately empty, {missing} broken")
    if errors:
        print(f"\n{len(errors)} JavaScript error(s):")
        for e in errors[:10]:
            print(f"  {e[:160]}")
    else:
        print("\nno JavaScript errors")
    return 1 if (missing or errors) else 0


if __name__ == "__main__":
    raise SystemExit(main())
