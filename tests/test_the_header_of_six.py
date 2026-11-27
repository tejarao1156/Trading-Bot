"""Dashboard layout C, group 1 (26 Nov 2026), step 7: the header of six plain items.

His answers, Thu 26 Nov 2026, 13:40:02 ET: "4. Header of 6 plain items: yes", "7. Plain words on the main view: yes" and "8. Colour: grey,
amber, red; red and green for money: yes". The header shows six items on a normal day (status, market, TSLA, held now, today, updated) and
the grey chip of N1 ("extended hours: closed, not asked") when the extended session is not asked. Every other chip is hidden while its
reading is normal and SHOWN, with its reason, when it is not: CLAUDE.md section 7 says stale data is always visibly stale, and a chip that
hides must be proved to show. Grey is normal, amber is look, red is act; green and red otherwise mean money and nothing else.

Real-browser tests on the repository's fixture (``tests/test_the_tabbed_page_in_a_real_browser.py`` serves the page from disk); each is
named after the mistake it prevents.
"""
from __future__ import annotations

import re

import pytest

from tests import ui3_support as S
from tests.test_dashboard_render import INDEX
from tests.test_the_tabbed_page_in_a_real_browser import open_page, routes_for_the_tabs
from tests.ui7_support import market, status

sync_api = pytest.importorskip("playwright.sync_api")

HTML = INDEX.read_text(encoding="utf-8")
SIX = ("c-live", "c-session", "c-spot", "c-open", "c-pnl-day", "c-updated")
HEADER_ALWAYS = (*SIX, "c-ext")
HIDDEN_WHILE_NORMAL = ("c-mode", "c-profile", "c-chain", "c-acc")


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch()
        except Exception as exc:                          # Chromium cannot launch here
            pytest.skip(f"Chromium cannot launch: {str(exc)[:120]}")
        yield b
        b.close()


def normal(**over) -> dict:
    """The fixture's session with nothing abnormal: the price data scores 0.9, the calendar has no warning."""
    r = routes_for_the_tabs()
    da = {**r["/api/confidence"]["data_accuracy"], "score": 0.9, "label": "good", "past_staleness_bound": False}
    r["/api/confidence"] = {**r["/api/confidence"], "data_accuracy": da}
    r["/api/news"] = {**r["/api/news"], "calendar": []}
    r.update(over)
    return r


def shown(page) -> dict:
    return page.evaluate("""() => Object.fromEntries([...document.querySelectorAll('header .chip')].filter(c => !c.hidden)
        .map(c => [c.id, {text: c.textContent, cls: c.className, title: c.title}]))""")


@pytest.mark.parametrize("width,height", [(1440, 900), (390, 844)])
def test_the_header_had_more_than_six_items_on_a_normal_day(browser, width, height):
    """On a normal day the header shows the six items, and N1's chip when it has something to say, and nothing else: the chips for
    the order venue, the profile, the option prices and the price data are hidden while normal."""
    page, errors, _ = open_page(browser, width, height, routes=normal())
    now = shown(page)
    assert set(SIX) <= set(now), f"a plain item is missing from the header: {sorted(set(SIX) - set(now))}"
    assert set(now) <= set(HEADER_ALWAYS), f"the header shows more than the six on a normal day: {sorted(set(now) - set(HEADER_ALWAYS))}"
    page.close()
    assert not errors, errors
    header = HTML[HTML.index("<header>"):HTML.index("</header>")]
    for cid in HIDDEN_WHILE_NORMAL:
        assert re.search(rf'<span class="chip" id="{cid}" hidden>', header), f"#{cid} is not hidden in the markup"


def test_the_header_wrapped_to_three_rows_on_a_laptop(browser):
    """Six plain items are two rows at 1440 (77 px). More chips than that wrapped the header over the first screen."""
    page, errors, _ = open_page(browser, 1440, 900, routes=normal())
    height = page.evaluate("() => Math.round(document.querySelector('header').getBoundingClientRect().height)")
    assert height <= 80, f"the header is {height}px tall at 1440"
    page.close()
    assert not errors, errors


CASES = [
    ("the chain is stale while the market is open", "c-chain",
     {"/api/market": market(chain_age_s=900.0, stale=True)}, "dead", "option prices:"),
    ("the chain's age is assumed, not measured", "c-chain",
     {"/api/market": market(chain_age_s=40.0, measured=False)}, "warn", "option prices:"),
    ("the price data scores under 0.85", "c-acc", None, "warn", "price data:"),
    ("the price data scores under 0.6", "c-acc", None, "dead", "price data:"),
    ("the bot runs dry", "c-mode", {"/api/status": status(level="L4", profile="paper", dry_run=True)}, "", "dry run"),
    ("the order venue is not Webull", "c-mode", {"/api/webull": S.webull_ok(venue="simulator", is_webull=False)}, "dead", "NOT WEBULL"),
    ("Webull is unavailable", "c-mode", {"/api/webull": S.webull_ok(halted=True, halt_reason="x")}, "dead", "NOT TRADING"),
    ("the profile is prod", "c-profile", {"/api/status": status(level="L4", profile="prod", capital=1000.0, symbol="TSLA",
                                                                 drawdown_halt_fraction=0.3, kill_switch_daily_loss_fraction=0.3)},
     "warn", "prod"),
]


@pytest.mark.parametrize("why,chip,over,cls,words", CASES, ids=[c[0] for c in CASES])
def test_a_not_normal_state_hid_its_chip(browser, why, chip, over, cls, words):
    """Each chip that hides while normal shows when its reading is not normal, in amber or red and with its words."""
    routes = normal()
    if over is None:                                    # the price data scores
        score = 0.7 if cls == "warn" else 0.4
        da = {**routes["/api/confidence"]["data_accuracy"], "score": score, "label": "poor"}
        routes["/api/confidence"] = {**routes["/api/confidence"], "data_accuracy": da}
    else:
        routes.update(over)
    page, errors, _ = open_page(browser, routes=routes)
    now = shown(page)
    assert chip in now, f"{why}: #{chip} is hidden ({sorted(now)})"
    assert words in now[chip]["text"], now[chip]
    assert now[chip]["cls"].replace("chip", "").strip() == cls, f"{why}: the class is {now[chip]['cls']!r}, not {cls!r}"
    page.close()
    assert not errors, errors


@pytest.mark.parametrize("level,market_open,words,cls", [
    ("L4", True, "trading: normal", ""), ("L3", True, "trading: smaller", "warn"), ("L2", True, "trading: exits only", "warn"),
    ("L1", True, "trading: no new risk", "warn"), ("L0", True, "trading: stopped", "dead"),
    ("L0", False, "trading: stopped (market closed)", ""),
])
def test_the_level_code_was_shown_without_its_words(browser, level, market_open, words, cls):
    """The status chip says in words whether the bot runs and what it may do; the code L0 to L4 is in its title. L0 with the market
    shut is the normal evening and is grey, not red; L2 and L1 with the market open are amber, L0 with it open is red."""
    st = status(level=level, profile="paper", capital=1000.0, symbol="TSLA", market_open=market_open)
    page, errors, _ = open_page(browser, routes=normal(**{"/api/status": st}))
    live = shown(page)["c-live"]
    assert words in live["text"] and not re.search(r"\bL[0-4]\b", live["text"]), live
    assert live["text"].startswith("running · paper money"), live
    assert f"level {level}" in live["title"], live
    assert live["cls"].replace("chip", "").strip() == cls, live
    assert "c-level" not in shown(page), "the level chip is back"
    page.close()
    assert not errors, errors


def test_green_or_red_marked_something_that_is_not_money(browser):
    """Green and red mean money and nothing else: in the header only today's net carries `pos` or `neg`, and no chip carries `live`
    (the green that used to mean "open", "running" or "held")."""
    for net, want in ((-25.36, "neg"), (40.0, "pos"), (0.0, "")):
        pnl = S.pnl(today=S.window(3, 1, net, 0.36))
        page, errors, _ = open_page(browser, routes=normal(**{"/api/pnl": pnl}))
        now = shown(page)
        classes = {cid: c["cls"].split() for cid, c in now.items()}
        assert not [cid for cid, c in classes.items() if "live" in c], f"a chip is green for a state that is not money: {classes}"
        money = [cid for cid, c in classes.items() if "pos" in c or "neg" in c]
        assert money == ([] if not want else ["c-pnl-day"]), f"net {net}: {classes}"
        if want:
            assert want in classes["c-pnl-day"], classes["c-pnl-day"]
        page.close()
        assert not errors, errors


def test_the_header_called_a_state_live_that_nobody_measured(browser):
    """"live" is not a measured word on the TSLA chip (one source is not cross-checked) and not the market's: the TSLA chip says the
    number of sources, and nothing in the header is called "live"."""
    page, errors, _ = open_page(browser, routes=normal())
    now = shown(page)
    assert "live" not in now["c-spot"]["text"].lower().split("·")[0] and " live" not in now["c-spot"]["text"], now["c-spot"]
    assert not [cid for cid, c in now.items() if re.search(r"\blive\b", c["text"])], {cid: c["text"] for cid, c in now.items()}
    page.close()
    assert not errors, errors


def test_the_week_and_all_time_figures_lost_their_se_when_they_left_the_header(browser):
    """The week and all-time chips left the header; the money line holds both, with the words their titles carried: the n, the standard
    error, the bound with its method, and "every strategy that closed a lot" for the pool of all time."""
    many = {"mean": 3.06, "se": 10.77, "lower": -14.7, "sessions": 12, "se_sessions": 16.3, "lower_sessions": -25.9, "se_why": None}
    pnl = S.pnl(week={**S.window(10, 4, -39.96, 1.2), **many}, all_time={**S.window(106, 40, 324.26, 9.0), **many})
    page, errors, _ = open_page(browser, routes=normal(**{"/api/pnl": pnl}))
    assert page.evaluate("() => !document.getElementById('c-pnl-week') && !document.getElementById('c-pnl-all')")
    cells = page.evaluate("""() => [...document.querySelectorAll('#home-today .hfig')].map(e => ({text: e.innerText.toLowerCase(),
        titles: [...e.querySelectorAll('[title]')].map(t => t.title).join(' | ')}))""")
    by = {("week" if "this week" in c["text"] else "all" if "all time" in c["text"] else "other"): c for c in cells}
    for key in ("week", "all"):
        c = by[key]
        assert "se ±$10.77" in c["text"] and "by session ±$16.30" in c["text"] and "12 sessions" in c["text"], c["text"]
        assert "one-sided 95%, t" in c["titles"] and "a reading, not a finding" in c["titles"], c["titles"]
    assert "every strategy that closed a lot" in by["all"]["text"]
    assert "all strategies" in page.evaluate("() => document.getElementById('daysnote').textContent")
    page.close()
    assert not errors, errors


def test_the_header_drew_a_chip_the_page_has_no_reader_for():
    """Every chip id the page draws is in the header markup and every id of the header is drawn: the six, N1's, the four hidden while
    normal, and the three the page already hid (shock, calendar, torn read). No `c-level`, `c-pnl-week` or `c-pnl-all`."""
    header = HTML[HTML.index("<header>"):HTML.index("</header>")]
    ids = re.findall(r'<span class="chip" id="(c-[a-z-]+)"', header)
    assert ids == ["c-live", "c-session", "c-spot", "c-ext", "c-open", "c-pnl-day", "c-updated", "c-mode", "c-profile",
                   "c-chain", "c-acc", "c-shock", "c-cal", "c-view"], ids
    for cid in ids:
        assert f'$("{cid}")' in HTML or f'"{cid}"' in HTML, f"nothing draws #{cid}"
    for gone in ("c-level", "c-pnl-week", "c-pnl-all"):
        assert f'id="{gone}"' not in HTML and f'$("{gone}")' not in HTML and f'"{gone}"' not in HTML, f"#{gone} is still on the page"
