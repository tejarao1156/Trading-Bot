"""Money without cents, and a fee tag that said "measured" (UI-7, DASH-6).

`money()` had ``maximumFractionDigits: 2`` and no minimum, so it printed "$824.5"
and "$3.5". Five other page sites printed dollars with no cents at all, and so
did five server-authored strings -- so the candidates table showed "Would pay
$211.00" beside "costs $211, over the $197 cap" while the note above said
"$197.26".

Beside it: the Fees tag said "measured" for a rate the server's own note calls
INFERRED; the Account labels wrote markup with ``textContent`` and printed
``<span class="muted">(paper)</span>`` literally; and the candidate note did the
same with ``<b>`` and ``&#39;``. The fake DOM the page tests use returns
``innerHTML || textContent`` raw, so none of the last three was visible to any
test -- ``test_a_label_printed_its_own_markup_as_text`` closes that blind spot.
"""
import ast
import re
import shutil
import subprocess
from pathlib import Path

import pytest

import tbot.web.api as api
from tests.page_harness import js, run_page
from tests.test_dashboard_render import script_code, script_source
from tests.ui7_support import (
    account,
    market,
    position,
    potential,
    potential_row,
    run,
    status,
)

WEB = Path(api.__file__).parent


def _money(expr: str):
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    line = re.search(r"^const money=.*$", script_source(), re.M)
    assert line, "`money` is no longer a one-line top-level const (other tests lift it)"
    proc = subprocess.run([node, "-e", f"{line.group(0)}\nconsole.log(JSON.stringify({expr}));"],
                          capture_output=True, text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    import json
    return json.loads(proc.stdout)


def test_money_always_shows_cents():
    got = _money("[money(1), money(824.5), money(-0.5), money(-0.004), money(0),"
                 " money(1234.5), money(null), money(undefined), money(NaN),"
                 " money(-1234567.891), money(0.005)]")
    assert got[:6] == ["$1.00", "$824.50", "-$0.50", "$0.00", "$0.00", "$1,234.50"]
    # Unknown is not zero: an absent value is a dash, never "$0.00".
    assert got[6:9] == ["—", "—", "—"]
    assert got[9] == "-$1,234,567.89"
    assert got[10] in ("$0.01", "$0.00")            # a half cent rounds either way

    # Lint 1, the page: dollars are printed through money(), not by hand.
    code = script_code()
    bad = [m.group(0) for m in re.finditer(
        r'\$\$\{Math\.round\(|\$\$\{[^}]*\.toFixed\(0\)\}|"\$"\s*\+\s*Math\.round\(', code)]
    assert not bad, f"whole-dollar formatting is back on the page: {bad}"

    # Lint 2, the server: no dollar amount in an f-string is formatted to 0 dp.
    offenders = []
    # ...and long_term's own page reader, moved under tbot.paper_trading.web (segregation F).
    for path in sorted([*WEB.glob("*.py"), *(WEB.parent / "paper_trading" / "web").glob("*.py")]):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, ast.JoinedStr):
                continue
            values = node.values
            for i, part in enumerate(values):
                if not (isinstance(part, ast.FormattedValue) and part.format_spec):
                    continue
                spec = "".join(getattr(v, "value", "") for v in part.format_spec.values)
                before = values[i - 1] if i else None
                if (spec.endswith(".0f") and isinstance(before, ast.Constant)
                        and str(before.value).endswith("$")):
                    offenders.append(f"{path.name}:{node.lineno}")
    assert not offenders, f"server strings print whole dollars: {offenders}"


def test_a_server_string_that_named_a_cap_printed_it_without_cents():
    """The buy-state's own sentences, through the real function."""
    from tbot.web.buystate import buy_state

    kw = dict(occ_symbol="TSLA261009C00360000", dte=11, ask_cost=None,
              friction=1.0, quote=None, signal=None, watch=None, held_quantity=0,
              threshold=0.40, config={}, dry_run=False, may_open=True)
    state = buy_state(cost=211.0, cap=197.26, **kw)
    assert "costs $211.00, over the $197.26 cap" in state.why


def test_fee_tag_says_inferred_when_the_rate_was_inferred(tmp_path, monkeypatch):
    """The API half: the label, in both bases. `measured` stays True -- it is
    pinned by the fee tests -- and the words a reader sees are the honest ones."""
    from tbot.broker import fees

    inferred = api._fee_basis_now()
    assert inferred["label"] == "venue rate, inferred"
    assert inferred["measured"] is True and "INFERRED" in inferred["note"]

    class _Schedule:
        basis = fees.FeeBasis.PUBLISHED_ONLY if hasattr(fees.FeeBasis, "PUBLISHED_ONLY") \
            else next(b for b in fees.FeeBasis if b != fees.FeeBasis.VENUE_MEASURED)
        venue_fee_per_contract = 0.0

    monkeypatch.setattr(fees, "schedule_for", lambda day: _Schedule())
    schedule_only = api._fee_basis_now()
    assert schedule_only["label"] == "published schedule only"
    assert schedule_only["measured"] is False

    # The page half: `#account` prints the label, never a word of its own.
    acct = account(fee_basis={"basis": "venue_measured", "measured": True,
                              "label": "venue rate, inferred", "note": "INFERRED"})
    out = run(tmp_path, {"/api/status": status(), "/api/account": acct},
              "__els['account'].innerHTML")
    assert "venue rate, inferred" in out and "measured" not in out.replace("unmeasured", "")
    acct = account(fee_basis={"basis": "published", "measured": False,
                              "label": "published schedule only", "note": "n"})
    out = run(tmp_path, {"/api/status": status(), "/api/account": acct},
              "__els['account'].innerHTML")
    assert "published schedule only" in out and "inferred" not in out
    # An old process serves no label: the page says so, and does not guess.
    old = account(fee_basis={"basis": "venue_measured", "measured": True, "note": "n"})
    out = run(tmp_path, {"/api/status": status(), "/api/account": old},
              "__els['account'].innerHTML")
    assert "not served by this process yet" in out


def test_the_account_labels_name_what_the_number_counts(tmp_path):
    split = [
        {"venue": "webull", "trips": 36, "net": -35.85, "gross": -32.0, "fees": 3.85,
         "simulated": False, "cross_venue": False, "counted": True},
        {"venue": "simulator", "trips": 1, "net": -65.08, "gross": -65.0,
         "fees": 0.08, "simulated": True, "cross_venue": False, "counted": False},
    ]
    out = run(tmp_path, {"/api/status": status(),
                         "/api/account": account(realised_by_venue=split)},
              "__els['account'].innerHTML")
    assert "Realised at webull, after fees" in out and "-$35.85" in out
    assert "Realised in the simulator, after fees" in out
    assert "simulated, not counted" in out
    assert "(paper)" not in out, "the simulated trip is not paper money"
    assert "Fees paid, every venue" in out
    assert "Open with no price this check" in out and "none" in out


def _record_elements_prelude() -> str:
    return """
const __made=[];
{ const __real=document.createElement;
  document.createElement=(t)=>{ const e=__real(t); __made.push(e); return e; }; }
"""


def test_a_label_printed_its_own_markup_as_text(tmp_path):
    """The blind spot itself. The fake DOM's ``_html()`` is ``innerHTML ||
    textContent``, so markup written through ``textContent`` looks like markup in
    every page test and only a browser shows it literally. This wraps
    ``document.createElement`` to record every element, runs a full ``refresh()``
    with realistic fixtures, and asserts that NO element's ``textContent`` -- the
    channel that is never parsed -- holds a tag or an escaped entity."""
    split = [
        {"venue": "webull", "trips": 3, "net": 1.5, "gross": 2.0, "fees": 0.5,
         "simulated": False, "cross_venue": False, "counted": True},
        {"venue": "webull->simulator", "trips": 1, "net": -4.0, "gross": -3.9,
         "fees": 0.1, "simulated": True, "cross_venue": True, "counted": False},
        {"venue": "simulator", "trips": 1, "net": -65.08, "gross": -65.0,
         "fees": 0.08, "simulated": True, "cross_venue": False, "counted": False},
    ]
    pot = potential([potential_row(state="WAITING")], counts={"WAITING": 1},
                    learned=[{"tag": "opening_drive", "independent": 4, "ready": False,
                              "learned": None, "text": "4 of 30 graded"}],
                    buy_condition="a strategy must read 40% on it")
    routes = {
        "/api/status": status(), "/api/account": account(realised_by_venue=split,
                                                         open_positions=1),
        "/api/market": market(), "/api/positions": [position()],
        "/api/potential": pot,
    }
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not on PATH")
    out = run_page(f"""
{_record_elements_prelude()}
__responses={js(routes)};
await refresh();
const bad=[];
const test=(who, text)=>{{ if(/<[a-z]|&(amp|lt|gt|quot|#39);/.test(String(text||""))) bad.push(who+": "+String(text).slice(0,80)); }};
for(const e of __made) test("created "+e.tagName, e.textContent);
for(const k of Object.keys(__els)) test("#"+k, __els[k].textContent);
__out={{bad:bad, made:__made.length}};
""", tmp_path=tmp_path)
    assert out["made"] > 0, "premise: the account labels are built with createElement"
    assert not out["bad"], f"markup or entities printed as text: {out['bad']}"


def test_a_venue_name_with_markup_renders_as_text(tmp_path):
    split = [{"venue": "we<b>bull", "trips": 1, "net": 1.0, "gross": 1.0, "fees": 0.0,
              "simulated": False, "cross_venue": False, "counted": True}]
    out = run(tmp_path, {"/api/status": status(),
                         "/api/account": account(realised_by_venue=split)},
              "__els['account'].innerHTML")
    assert "we&lt;b&gt;bull" in out and "<b>bull" not in out


def test_the_candidate_note_is_markup_not_a_text_node_full_of_entities(tmp_path):
    """D-A: `#potnote` carried `<b>` and escaped entities but was assigned with
    `textContent`, so live it printed `<b>` and `&#39;`."""
    pot = potential([potential_row()], buy_condition="it's a <buy> condition")
    out = run_page(f"""
renderPotential({js(pot)}, true);
__out={{html:__els['potnote'].innerHTML, text:__els['potnote'].textContent}};
""", tmp_path=tmp_path)
    assert "<b>it&#39;s a &lt;buy&gt; condition</b>" in out["html"]
    assert out["text"] == "", "the note was written through textContent"


def test_a_plural_that_read_strategys_has_a_learned_rate(tmp_path):
    """D-C."""
    pot = potential([], learned=[{"tag": "a", "independent": 30, "ready": True,
                                  "learned": 0.6, "text": "t"},
                                 {"tag": "b", "independent": 31, "ready": True,
                                  "learned": 0.5, "text": "t"}], learned_ready=2)
    out = run_page(f"renderPotential({js(pot)}, true); __out=__els['potlearned'].innerHTML;",
                   tmp_path=tmp_path)
    assert "2 strategies have a learned rate" in out
    assert "strategys" not in out
