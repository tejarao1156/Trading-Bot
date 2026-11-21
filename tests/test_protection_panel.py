"""The standing sell, step 5: the panel, and it is INERT.

Steps 1 and 3 built an identity, a five-word state and a transport. Nothing has
ever been placed through any of it. This step adds the one thing an operator
needs before the switch is ever thrown -- a place to look that says, per open
position, whether a sell is actually standing at the venue -- and it adds
**nothing else**.

Two rules from CLAUDE.md meet here and both are enforced by name below.

*Section 7, the dashboard is read-only.* "An interface that can act on the bot
is a second path to trading that bypasses the risk engine." A protective order
is the most tempting button this page could ever grow: it is a SELL, it reduces
risk, and every gate in the system exists to permit exactly that. It is still
forbidden, because a page that can place one can place it twice, and two sells
against one long contract is a naked short the moment the first fills. There is
no route that places, reprices or cancels a protective order, and
``test_the_dashboard_cannot_touch_a_protective_order`` fails the build rather
than asking anyone to remember.

*Section 7 again, stale data is always visibly stale.* A protective reading is
a reading, not a record: it says what the venue reported at ``read_at`` and
nothing about now. A WORKING reading twenty minutes old rendered as "protected"
is precisely the dashboard "that looks fine while the feed is dead" -- worse
here, because what it would be quietly asserting is that the position has an
exit.

And one rule the whole feature exists for: UNKNOWN is never NONE. An unreadable
or skipped read means the question was not answered, and on this page that has
to look like an alarm rather than like a tidy empty cell.
"""
import ast
import datetime as dt
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tbot.broker.base import Protection, ProtectionState
from tbot.broker.webull import PROTECTIVE_ORDERS_KEY
from tbot.market_calendar import ET
from tbot.risk.portfolio import Portfolio, Position
from tbot.web.api import (
    PROTECTION_READING_MAX_AGE_S,
    DashboardState,
    create_app,
)

INDEX = (Path(__file__).resolve().parents[1]
         / "src" / "tbot" / "web" / "static" / "index.html")
API_SRC = Path(__file__).resolve().parents[1] / "src" / "tbot" / "web" / "api.py"
SCRIPT_RE = re.compile(r"<script[^>]*>(.*?)</script>", re.S)

OCC = "TSLA260918C00380000"
OTHER = "TSLA260918C00385000"
NOW = dt.datetime(2026, 9, 15, 15, 0, tzinfo=ET)
OPENED = dt.datetime(2026, 9, 15, 10, 30, tzinfo=ET)
COID = "b" * 32


def script_source() -> str:
    blocks = SCRIPT_RE.findall(INDEX.read_text(encoding="utf-8"))
    assert blocks, "index.html has no <script> block"
    return "\n".join(blocks)


def _position(occ: str = OCC, *, quantity: int = 2,
              venue: str = "webull") -> Position:
    return Position(occ_symbol=occ, quantity=quantity, avg_cost=1.50,
                    opened_at=OPENED, venue=venue)


def _state(*, positions=(), protection=None, armed: bool = False,
           published: bool = True) -> DashboardState:
    pf = Portfolio(starting_cash=1000.0)
    for pos in positions:
        pf.positions[pos.occ_symbol] = pos
    return DashboardState(
        config={"symbol": "TSLA", "capital": 1000.0, "dry_run": True,
                "protective_orders_enabled": armed},
        portfolio=pf,
        protection=(dict(protection or {}) if published else None),
    )


def _client(state: DashboardState) -> TestClient:
    return TestClient(create_app(state))


def _rows(state: DashboardState) -> dict:
    return _client(state).get("/api/protection").json()


def _reading(state: ProtectionState, *, age_s: float = 3.0, **kw) -> Protection:
    now = dt.datetime.now(dt.UTC)
    return Protection(client_order_id=kw.pop("client_order_id", COID),
                      state=state, venue="webull",
                      read_at=now - dt.timedelta(seconds=age_s), **kw)


# ------------------------------------------------------------- read-only
def test_the_dashboard_cannot_touch_a_protective_order():
    """A button here would be a second path into the market, and a worse one.

    The read-only rule has one exception people reach for out loud: "but this
    one only *reduces* risk". A protective sell is exactly that shape -- it is
    the order a halt, a budget and a kill switch all exist to permit -- which
    is why the temptation to put a "place it now" control next to a red row is
    real and why it is refused structurally rather than by intention.

    What it would cost is not an abstraction. ``protect`` is idempotent on the
    client order id, but ``reprice_protection`` and ``release_protection`` are
    not idempotent in their effect: a release the operator fires while the loop
    is mid-cycle leaves the position naked with nobody watching, and a place
    fired against a position whose stop has just filled is short an option the
    account does not own. The engine serialises all of that in one thread. A
    browser tab does not.

    Four locks, all checked here: the API serves nothing but GET; the API
    module never *calls* a protective method on anything; the served page
    issues no request that is not a plain GET; and the panel's own markup has
    no control in it.
    """
    app = create_app(_state())

    # 1. Every route is a GET. FastAPI attaches the verbs to the route itself,
    #    so this enumerates rather than greps: a POST added tomorrow fails here
    #    whatever it is named.
    pinned_write_paths = {"/api/long_term/council_proposals/{key}/apply",
                           "/api/long_term/council_proposals/{key}/dismiss",
                           "/api/manual_close/{occ_symbol}/request",
                           "/api/run_now_request"}
    mutating = []
    for route in app.routes:
        verbs = set(getattr(route, "methods", None) or ())
        path = getattr(route, "path", "")
        if path in pinned_write_paths:
            continue
        if verbs - {"GET", "HEAD"}:
            mutating.append((path, sorted(verbs)))
    assert not mutating, f"the dashboard serves a mutating route: {mutating}"

    # 2. The API module never calls a protective method. Parsed, not grepped:
    #    this file and api.py both *name* these methods in prose, and a
    #    substring check would fail on the paragraph explaining why they are
    #    forbidden.
    forbidden = {"protect", "reprice_protection", "release_protection",
                 "submit", "cancel", "place_order", "replace_order",
                 "cancel_order"}
    called = set()
    for node in ast.walk(ast.parse(API_SRC.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = (func.attr if isinstance(func, ast.Attribute)
                else func.id if isinstance(func, ast.Name) else None)
        if name in forbidden:
            called.add(name)
    assert not called, (
        f"tbot.web.api calls {sorted(called)}; the dashboard observes and "
        f"never acts")

    # 3. The page asks for things and never tells the server anything. `get()`
    #    is the only fetch in the file, and the only init it may pass is the
    #    abort signal that times a hung read out (BLIND-RUN-BCD-W5, survivor
    #    19) -- an object with nothing in it but `signal` has no verb and no
    #    body to change. Anything else in the init fails here.
    script = script_source()
    # LLM-CONSOLE/RUN-COUNCIL-NOW pinned exactly three write-capable fetches (long_term
    # apply/dismiss, manual_close request, run_now_request) elsewhere on the page --
    # nowhere near this protection panel. They are excepted here by their own exact,
    # pinned argument strings so a fourth mutating request anywhere, including in this
    # panel, still fails below.
    from tests.test_no_control_exists_anywhere_on_the_page import (
        LC_FETCH_ARGS,
        MC_FETCH_ARGS,
        RUN_NOW_FETCH_ARGS,
    )
    pinned_fetch_args = {MC_FETCH_ARGS, LC_FETCH_ARGS, RUN_NOW_FETCH_ARGS}
    residual = script
    for args in pinned_fetch_args:
        assert args in residual, f"the pinned write fetch {args!r} is missing"
        residual = residual.replace(args, "", 1)
    assert not re.search(r"method\s*:\s*['\"](POST|PUT|PATCH|DELETE)", residual, re.I), (
        "the page issues a mutating request beyond the three pinned write routes")
    fetches = list(re.finditer(r"fetch\(([^)]*)\)", script))
    assert fetches, "the page has no fetch at all"
    for fetch in fetches:
        args = fetch.group(1).replace(" ", "")
        if args in pinned_fetch_args:
            continue
        assert "," not in args or re.fullmatch(r"p,\{signal\}", args), (
            f"fetch with a request init: {fetch.group(0)!r}; the dashboard "
            f"sends GETs with no body and no verb")
    assert not re.search(r"\b(method|body|headers)\s*:", residual), (
        "a request init with a method, body or headers exists in the page beyond "
        "the three pinned write routes")

    # 4. The panel's markup has no control in it. A disabled button is still a
    #    button one attribute away from working.
    html = INDEX.read_text(encoding="utf-8")
    panel = re.search(r'<section[^>]*>(?:(?!</section>).)*?id="protection'
                      r'(?:(?!</section>).)*?</section>', html, re.S)
    assert panel, "there is no protection section in the page"
    body = panel.group(0)
    for tag in ("<button", "<form", "<input", "<select", "onclick"):
        assert tag not in body.lower(), (
            f"the protection panel contains {tag}; this panel is a window, "
            f"not a console")


# ------------------------------------------------------- unknown is an alarm
def test_an_unknown_protection_state_is_visibly_an_alarm():
    """UNKNOWN rendered as a tidy blank cell is the whole bug, on a screen.

    ``ProtectionState`` has five words rather than a bool because "there is no
    standing sell" and "we could not find out whether there is one" license
    opposite actions. The panel inherits that exactly: an unanswered read must
    not be able to look like a quiet, healthy row, because the operator's next
    move differs -- one says the position is naked and someone should look at
    the venue, the other says ask again.

    Both halves are checked: the endpoint marks the row, and the served
    renderer paints it. A payload that says ``alarm: true`` into a page that
    drops the field is a subsystem nobody looks at, which is this repository's
    most repeated defect.
    """
    state = _state(positions=[_position()], armed=True,
                   protection={OCC: _reading(ProtectionState.UNKNOWN)})
    payload = _rows(state)
    row = payload["rows"][0]

    assert row["state"] == "unknown"
    assert row["alarm"] is True
    assert row["alarm_level"] == "bad", "an unanswered read is not a warning"
    assert row["confirmed"] is False, (
        "an UNKNOWN reading is not a confirmed fact about the venue")
    assert payload["alarms"] == 1
    # Never rendered as a number. An unread stop shown as 0.00 would say this
    # position is to be sold at nothing.
    assert row["stop"] is None and row["limit"] is None
    assert row["quantity"] is None
    assert "unknown" in row["why"].lower()

    # The page paints it, and paints it as the same alarm.
    painted = _node_eval(["protectionRowClass"],
                         f"protectionRowClass({json.dumps(row)})")
    assert painted == "bad", "an UNKNOWN row is not visibly an alarm"
    # And a healthy row is not painted the same way, or the colour means
    # nothing. Red that fires on every row is red the operator stops reading.
    ok = dict(row, state="working", alarm=False, alarm_level=None,
              confirmed=True)
    assert _node_eval(["protectionRowClass"],
                      f"protectionRowClass({json.dumps(ok)})") != "bad"


# ------------------------------------------- a naked position is an alarm too
def test_an_open_position_with_no_standing_sell_is_an_alarm_and_not_an_empty_row():
    """The state this feature exists to make visible, and it is the quiet one.

    A position whose protection reads NONE has no exit at the venue: if this
    process stops, nothing closes it, and the universe this desk trades decays
    9% to 94% a day towards an expiry that is worthless. That is not a blank
    cell. It is the alarm.

    The level differs with the switch and deliberately so. Armed and naked is a
    fault -- the loop should have placed one and something refused. Disarmed and
    naked is the shipped configuration, and painting every row red for a feature
    that is off is how an operator learns to ignore the colour. Both are still
    alarms, because the position is genuinely unprotected either way.
    """
    armed = _rows(_state(positions=[_position()], armed=True,
                         protection={OCC: _reading(ProtectionState.NONE)}))
    assert armed["rows"][0]["alarm"] is True
    assert armed["rows"][0]["alarm_level"] == "bad"

    off = _rows(_state(positions=[_position()], armed=False,
                       protection={OCC: _reading(ProtectionState.NONE)}))
    assert off["rows"][0]["alarm"] is True
    assert off["rows"][0]["alarm_level"] == "warn", (
        "a position naked because the feature is switched off is still naked, "
        "but it is not a fault")
    assert off["armed"] is False
    assert "off" in off["headline"].lower() or "switched" in off["headline"].lower()

    # TERMINAL is the same fact with a worse history: an order was there and is
    # gone without selling anything. It must never read as protected.
    gone = _rows(_state(positions=[_position()], armed=True,
                        protection={OCC: _reading(ProtectionState.TERMINAL)}))
    assert gone["rows"][0]["alarm"] is True
    assert gone["rows"][0]["alarm_level"] == "bad"


def test_the_shipped_configuration_does_not_paint_every_row_red():
    """Found on the first run of this panel against a realistic state.

    ``protective_orders_enabled`` ships **false**, and while it is false nothing
    publishes a protection reading at all -- so every open position took the
    "no reading" branch, every row came back ``bad``, and the entire table
    rendered red on a bot behaving exactly as designed. That is the
    ``NORMAL_CYCLE_NOTES`` mistake ("red that fires on purpose is red the
    operator stops reading") landing on the one panel whose red has to mean
    something, and it would have been the dashboard's permanent appearance from
    the day this merged until somebody threw the switch.

    What must not move is the *state*: it is still UNKNOWN, still an alarm, and
    still never NONE. Only the level differs, because with the switch off the
    reason nothing was read is known and the headline says so in as many words.
    """
    off = _rows(_state(positions=[_position(), _position(OTHER)],
                       armed=False, published=False))
    assert [r["state"] for r in off["rows"]] == ["unknown", "unknown"]
    assert all(r["alarm"] for r in off["rows"]), (
        "a position with no exit at the venue is an alarm however it got there")
    assert not any(r["alarm_level"] == "bad" for r in off["rows"]), (
        "the shipped configuration paints the whole table red")
    assert PROTECTIVE_ORDERS_KEY in off["headline"]

    armed = _rows(_state(positions=[_position()], armed=True, published=False))
    assert armed["rows"][0]["alarm_level"] == "bad", (
        "armed and unread is a genuine fault and must not be softened with it")


def test_an_option_price_is_never_printed_with_its_cents_trimmed_off():
    """The shared ``money()`` trims trailing zeros, so a $1.00 stop read "$1".

    Seen on the first run of the renderer over a real payload. Every price in
    this panel is a tick-rounded option price where the cent is the entire
    point: rounding a limit to the nearest tick once left orders resting for
    ever while the strategy believed it was in the market, and a stop shown a
    cent away from where it rests is the same class of lie about the same kind
    of number.
    """
    row = _rows(_state(positions=[_position()], armed=True,
                       protection={OCC: _reading(
                           ProtectionState.WORKING, stop_price=1.00,
                           limit_price=0.90, quantity=2)}))["rows"][0]
    cells = _node_eval(["protectionCells", "esc", "protectionState", "ago", "occLabel", "occParts", "occExpiry"],
                       f"protectionCells({json.dumps(row)})")
    assert "$1.00" in cells and "$0.90" in cells
    assert ">$1<" not in cells


def test_a_position_nobody_has_read_is_unknown_and_never_none():
    """The empty dict said "no standing sell" for a venue nobody had asked.

    ``reconcile`` had to be made to raise rather than return an empty list,
    because "returning an empty list on a network error would declare the venue
    empty". The panel's version of that mistake is a position with no published
    reading rendering as NONE -- a positive claim that the venue is holding
    nothing, made on no evidence at all.
    """
    # Nothing published at all: the loop has not run this stage, or is gone.
    none_published = _rows(_state(positions=[_position()], armed=True,
                                  published=False))
    row = none_published["rows"][0]
    assert row["state"] == "unknown"
    assert row["confirmed"] is False
    assert row["alarm_level"] == "bad"
    assert none_published["published"] is False

    # Published, but this position is not in it. Same answer: a reading that
    # was never taken is not a reading that came back empty.
    partial = _rows(_state(positions=[_position(), _position(OTHER)],
                           armed=True,
                           protection={OCC: _reading(ProtectionState.WORKING,
                                                     stop_price=1.10,
                                                     limit_price=1.05,
                                                     quantity=2)}))
    by_symbol = {r["symbol"]: r for r in partial["rows"]}
    assert by_symbol[OTHER]["state"] == "unknown"
    assert by_symbol[OTHER]["alarm"] is True


# ----------------------------------------------------------- visibly stale
def test_a_stale_protection_reading_is_not_served_as_a_fact():
    """A WORKING reading from twenty minutes ago is not a protected position.

    ``Protection`` says in its own words that it is "a reading, not a record":
    what the venue reported at ``read_at``, and nothing about what it reports
    now. The loop re-reads every cycle, so a reading older than several missed
    cycles means the loop is not reading -- and the row that says "protected"
    on the strength of it is asserting an exit that may have been cancelled,
    filled or rejected since.
    """
    fresh = _rows(_state(positions=[_position()], armed=True,
                         protection={OCC: _reading(
                             ProtectionState.WORKING, age_s=4.0,
                             stop_price=1.10, limit_price=1.05, quantity=2)}))
    assert fresh["rows"][0]["stale"] is False
    assert fresh["rows"][0]["confirmed"] is True
    assert fresh["rows"][0]["alarm"] is False

    old = _rows(_state(positions=[_position()], armed=True,
                       protection={OCC: _reading(
                           ProtectionState.WORKING,
                           age_s=PROTECTION_READING_MAX_AGE_S + 60.0,
                           stop_price=1.10, limit_price=1.05, quantity=2)}))
    row = old["rows"][0]
    assert row["stale"] is True
    assert row["confirmed"] is False, (
        "a reading past the max age is not confirmation that a sell is "
        "standing right now")
    assert row["alarm"] is True and row["alarm_level"] == "bad"
    assert old["max_age_s"] == PROTECTION_READING_MAX_AGE_S

    # The page must say so too, rather than printing the venue's last word as
    # though it were current.
    label = _node_eval(["protectionState"],
                       f"protectionState({json.dumps(row)})")
    assert "not confirmed" in label.lower()


def test_a_reading_with_no_clock_is_never_treated_as_fresh():
    """`read_at is None` compared against a max age is a comparison with None.

    Worse than the TypeError it would raise: an age that defaults to zero reads
    as a reading taken this instant. ``VenueHealth.checked_at`` carries the same
    rule and for the same reason -- unknown is not fresh.
    """
    row = _rows(_state(positions=[_position()], armed=True,
                       protection={OCC: Protection(
                           client_order_id=COID, state=ProtectionState.WORKING,
                           venue="webull", stop_price=1.10, limit_price=1.05,
                           quantity=2, read_at=None)}))["rows"][0]
    assert row["read_age_s"] is None
    assert row["read_at"] is None
    assert row["confirmed"] is False
    assert row["alarm"] is True


def test_a_standing_sell_that_covers_less_than_the_position_is_not_protected():
    """One contract of a two-contract position is half an exit.

    The adapter already refuses to ratchet a stop when the venue publishes no
    resting quantity, because "a protective order that partially filled rests
    for less". The panel is where that shows up: WORKING is one word and it
    covers both the whole position and the remainder of a partial fill, so the
    size is compared rather than assumed.
    """
    short = _rows(_state(positions=[_position(quantity=2)], armed=True,
                         protection={OCC: _reading(
                             ProtectionState.WORKING, stop_price=1.10,
                             limit_price=1.05, quantity=1)}))["rows"][0]
    assert short["covers_all"] is False
    assert short["alarm"] is True and short["alarm_level"] == "bad"

    unknown_size = _rows(_state(positions=[_position(quantity=2)], armed=True,
                                protection={OCC: _reading(
                                    ProtectionState.WORKING, stop_price=1.10,
                                    limit_price=1.05)}))["rows"][0]
    assert unknown_size["quantity"] is None
    assert unknown_size["covers_all"] is None, "unknown coverage is not full"
    assert unknown_size["alarm"] is True


def test_a_standing_sell_against_a_position_the_book_no_longer_holds_is_reported():
    """A resting sell with nothing behind it is a short waiting to happen.

    Not a hypothetical shape: the protective id is a function of the position,
    so a position closed by the in-process exit rules while its standing sell is
    still at the venue leaves exactly this. If it fills the account is short an
    option it does not own, and no panel that only iterated open positions would
    ever have shown it.
    """
    payload = _rows(_state(positions=[_position()], armed=True,
                           protection={
                               OCC: _reading(ProtectionState.WORKING,
                                             stop_price=1.10, limit_price=1.05,
                                             quantity=2),
                               OTHER: _reading(ProtectionState.WORKING,
                                               stop_price=2.10,
                                               limit_price=2.05, quantity=1,
                                               client_order_id="c" * 32),
                           }))
    assert [r["symbol"] for r in payload["unheld"]] == [OTHER]
    assert payload["unheld"][0]["alarm_level"] == "bad"
    assert payload["alarms"] >= 1


def test_a_reading_from_another_venue_does_not_certify_this_position():
    """The consumer has to know *which* venue is asking, or the word is empty.

    ``protective_client_order_id`` digests the venue name, so an id is only
    meaningful in the book it was computed for. These readings are keyed by OCC
    symbol, which is what the loop has -- and a symbol is not a book. A reading
    taken at one venue, matched to a position held at another and rendered as
    WORKING says this position has an exit that is resting somewhere the
    contract is not.

    Named rather than resolved, the way ``Position.venue`` records
    ``"<first>+<other>"`` when two fills disagree instead of picking one.
    """
    row = _rows(_state(positions=[_position(venue="webull")], armed=True,
                       protection={OCC: Protection(
                           client_order_id=COID,
                           state=ProtectionState.WORKING, venue="simulator",
                           stop_price=1.10, limit_price=1.05, quantity=2,
                           read_at=dt.datetime.now(dt.UTC))}))["rows"][0]
    assert row["venue_disagrees"] is True
    assert row["reading_venue"] == "simulator"
    assert row["confirmed"] is False, "a reading from another book is not proof"
    assert row["alarm"] is True and row["alarm_level"] == "bad"
    # And it reaches the page. A field served and read by nobody is this
    # repository's most repeated defect.
    label = _node_eval(["protectionCells", "esc", "protectionState", "ago", "occLabel", "occParts", "occExpiry"],
                       f"protectionCells({json.dumps(row)})").lower()
    assert "read at simulator" in label and "held at webull" in label

    agrees = _rows(_state(positions=[_position(venue="webull")], armed=True,
                          protection={OCC: _reading(
                              ProtectionState.WORKING, stop_price=1.10,
                              limit_price=1.05, quantity=2)}))["rows"][0]
    assert agrees["venue_disagrees"] is False
    assert agrees["alarm"] is False


def test_the_panel_counts_positions_the_venue_cannot_hold_a_sell_for():
    """A simulated position has no venue to rest an order at, and says so.

    None of the four protective methods is on the ``Broker`` ABC, on the
    precedent ``health()`` sets: "a broker with one is on the far side of a
    socket; a broker without one IS this process". A protective order inside
    the simulator would not survive this process dying and must not pretend to.
    So the row exists -- the count has to match the positions panel or someone
    will wonder which position is missing -- and it is not an alarm, because
    there is no venue for it to be naked at.
    """
    row = _rows(_state(positions=[_position(venue="simulator")],
                       armed=True))["rows"][0]
    assert row["applicable"] is False
    assert row["alarm"] is False
    assert row["state"] == "n/a"
    assert "simulator" in row["why"].lower()


def test_the_protection_panel_has_a_body_to_render_into():
    """A renderer with no tbody writes into null and kills the refresh.

    ``renderWebull`` returns early when its body is absent for exactly this
    reason. The endpoint, the renderer and the element are three things and any
    two of them without the third is a panel nobody sees.
    """
    html = INDEX.read_text(encoding="utf-8")
    assert 'id="protection"' in html, "no tbody for the protection rows"
    script = script_source()
    assert "function renderProtection(" in script
    assert "/api/data/protection" in script
    assert "renderProtection(" in script.split("async function refresh(")[1], \
        "renderProtection is defined and never called from refresh()"


def test_the_panel_serves_the_client_order_id_it_was_given_and_computes_none():
    """Two computers of one identity is two identities.

    ``protective_client_order_id`` is a pure function of (venue, OCC, opened
    at), and the temptation is to call it here so an unread position can still
    show its id. That would put a second implementation of the identity on the
    read path, where a disagreement between the two -- a padded symbol, an
    ``opened_at`` re-read in a different zone -- would render as a mismatch
    nobody could explain. The panel shows the id the reading carries, and
    nothing when there is no reading.
    """
    src = API_SRC.read_text(encoding="utf-8")
    assert "protective_client_order_id(" not in src.replace(
        "``protective_client_order_id``", ""), (
        "api.py computes a protective id of its own")
    row = _rows(_state(positions=[_position()], armed=True,
                       protection={OCC: _reading(
                           ProtectionState.WORKING, stop_price=1.10,
                           limit_price=1.05, quantity=2)}))["rows"][0]
    assert row["client_order_id"] == COID
    unread = _rows(_state(positions=[_position()], armed=True))["rows"][0]
    assert unread["client_order_id"] is None


def test_no_position_no_alarm():
    """An empty book is not a fault, and must not pulse.

    The panel that cries wolf on a flat account is the panel nobody reads on
    the day it matters.
    """
    payload = _rows(_state())
    assert payload["rows"] == []
    assert payload["alarms"] == 0


# --------------------------------------------------------------- JS helpers
def _node_eval(names, expr):
    """Run the served page's own helpers, rather than grepping for them.

    Lifted from ``tests/test_dashboard_render.py``, which explains the
    difference: "the checks below reproduce each defect on the real function
    rather than on a grep of it".
    """
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH; the served helpers cannot be run here")
    src = script_source()
    parts = []
    for name in names:
        m = (re.search(rf"function {name}\(.*?\n\}}", src, re.S)
             or re.search(rf"^const {name}=.*$", src, re.M))
        assert m, f"{name} is not a top-level helper in the dashboard script"
        parts.append(m.group(0))
    prog = "\n".join(parts) + f"\nconsole.log(JSON.stringify({expr}));\n"
    proc = subprocess.run([node, "-e", prog], capture_output=True, text=True,
                          timeout=60)
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


# ------------------------------------------- BLIND-RUN-BCD-W5, survivors 0/46/47/9
def test_a_position_of_unrecorded_venue_was_shown_as_confirmed_and_alarm_free():
    """``_is_webull`` is deliberately False for ``None`` and ``unknown``, and
    the protection branch then read False as *this process*: a position of
    unrecorded provenance -- which may be a Webull holding with no exit --
    rendered ``n/a, confirmed``, with text asserting the bot itself held it.
    ``app._held_away_venues`` counts the same position as held away."""
    for venue in (None, "unknown", "simulator+unknown"):
        row = _rows(_state(positions=[_position(venue=venue)],
                           armed=True))["rows"][0]
        assert row["confirmed"] is False, f"{venue!r} was served as confirmed"
        assert row["alarm"] is True and row["alarm_level"] == "bad", venue
        assert row["state"] == "unknown", venue
        assert "this process" not in row["why"], venue


def test_a_simulator_position_is_still_not_an_alarm():
    """The other direction: a venue that IS this process stays n/a."""
    row = _rows(_state(positions=[_position(venue="simulator")],
                       armed=True))["rows"][0]
    assert row["applicable"] is False and row["alarm"] is False


def test_a_book_held_only_by_the_simulator_is_not_confirmed_resting_at_a_venue():
    """The headline branch took ``rows`` non-empty with nothing exposed as
    "confirmed resting at the venue for every open position" -- about rows
    that have no venue to rest anything at."""
    payload = _rows(_state(positions=[_position(venue="simulator")], armed=True))
    assert "confirmed resting" not in payload["headline"]
    assert "simulator" in payload["headline"] or "this process" in payload["headline"]


def test_an_unknown_venue_position_is_counted_among_the_stranded_in_a_halt():
    """``/api/webull``'s stranded list read only Webull-labelled positions, so a
    position of unrecorded provenance vanished from it during a venue halt."""
    from tbot.web.api import VenueStatus

    st = _state(positions=[_position(venue=None)], armed=True)
    st.venue_status = VenueStatus(venue="webull", connected=False,
                                  checked_at=dt.datetime.now(dt.UTC),
                                  detail="timeout", remote=True)
    body = _client(st).get("/api/webull").json()
    assert body["halted"] is True
    assert [p["symbol"] for p in body["stranded"]] == [OCC], (
        "a position whose venue was never recorded is missing from the "
        "stranded list")
    assert body["stranded"][0].get("venue_unknown") is True


def test_a_sell_resting_against_nothing_held_was_headlined_nothing_is_open(
        tmp_path):
    """The most dangerous state the panel models -- a phantom short waiting to
    fill -- read "Nothing is open, so there is nothing to protect.".

    And on the page (survivor 46): an unheld sell alone made the banner's
    ``bad`` true, so over a flat book it read "0 OPEN POSITIONS ARE NOT
    CONFIRMED PROTECTED" and "nothing closes them" -- about positions that do
    not exist, above the phantom short it was raised for. The payloads drawn
    below are the ones ``/api/protection`` serves, through the served
    renderer."""
    from tests.page_harness import js, run_page

    flat = _rows(_state(armed=True, protection={
        OTHER: _reading(ProtectionState.WORKING, quantity=1)}))
    assert "Nothing is open" not in flat["headline"]
    assert OTHER in flat["headline"] and "short" in flat["headline"]
    held = _rows(_state(positions=[_position()], armed=True, protection={
        OCC: _reading(ProtectionState.WORKING, stop_price=1.10,
                      limit_price=1.05, quantity=2),
        OTHER: _reading(ProtectionState.WORKING, quantity=1)}))
    assert "confirmed resting" not in held["headline"]
    assert OTHER in held["headline"]
    exposed = _rows(_state(positions=[_position()], armed=True, protection={
        OTHER: _reading(ProtectionState.WORKING, quantity=1)}))

    out = run_page(f"""
renderProtection({js(flat)}); const flat=__els['protectionbanner'].innerHTML;
renderProtection({js(exposed)});
__out={{flat, exposed:__els['protectionbanner'].innerHTML}};
""", tmp_path=tmp_path)
    assert "0 OPEN POSITION" not in out["flat"], out["flat"]
    assert "nothing closes" not in out["flat"], (
        "the flat book's banner warned about positions it does not hold")
    assert "DOES NOT HOLD" in out["flat"] and OTHER in out["flat"]
    # The other direction: a held position with no sell keeps the exposure
    # wording, beside the phantom short.
    assert "1 OPEN POSITION IS NOT CONFIRMED PROTECTED" in out["exposed"], \
        out["exposed"]
    assert "nothing closes it" in out["exposed"] and OTHER in out["exposed"]


def test_every_position_protected_still_says_so():
    """The other direction: the confirmed headline survives when it is true."""
    payload = _rows(_state(positions=[_position()], armed=True, protection={
        OCC: _reading(ProtectionState.WORKING, stop_price=1.10,
                      limit_price=1.05, quantity=2)}))
    assert "confirmed resting at the venue for every open position" in payload["headline"]


def test_a_switched_off_standing_sell_does_not_assert_no_order_rests_anywhere():
    """With the switch off nothing reads the venue at all, so "No protective
    order has been placed at any venue" is a claim from configuration: a DAY
    stop placed before the switch was flipped may still be resting."""
    payload = _rows(_state(positions=[_position()], armed=False))
    assert "No protective order has been placed at any venue" not in payload["headline"]
    assert "not checked" in payload["headline"] or "not read" in payload["headline"]


def test_the_protection_reading_age_scales_with_a_slower_cycle():
    """300 seconds is several missed publishes at a 60-second cycle and less
    than one at a 600-second cycle, where every protected row went red between
    two healthy cycles.

    Both kinds of row. The unheld rows -- a sell resting against a contract the
    book no longer holds -- must move to the same scaled bound, or one panel
    judges two readings of one age by two different clocks."""
    st = _state(positions=[_position()], armed=True, protection={
        OCC: _reading(ProtectionState.WORKING, age_s=400.0, stop_price=1.10,
                      limit_price=1.05, quantity=2),
        OTHER: _reading(ProtectionState.WORKING, age_s=400.0, quantity=1)})
    st.config["cycle_seconds"] = 600
    payload = _rows(st)
    assert payload["max_age_s"] >= 3000.0
    assert payload["rows"][0]["stale"] is False
    assert payload["unheld"][0]["stale"] is False, (
        "the unheld row was judged by the fixed 300 s bound")
    assert payload["unheld"][0]["confirmed"] is True
    st.config["cycle_seconds"] = 60
    payload = _rows(st)
    assert payload["max_age_s"] == PROTECTION_READING_MAX_AGE_S
    assert payload["rows"][0]["stale"] is True, "the default cadence lost its bound"
    assert payload["unheld"][0]["stale"] is True
