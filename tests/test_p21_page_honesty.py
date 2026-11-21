"""Night build 20-21 Nov 2026, group G1 PAGE: the page said something false.

Each test runs the SERVED script in node (tests/page_harness.py) and asserts on
what it drew. None greps the page for a substring (see page_harness.py).
Every payload below is built by hand from the shape the API serves today;
where a text is written by the API, the test imports it from the API.
"""
from tests.page_harness import js, run_page


def _run(tmp_path, body, **kw):
    return run_page(body, tmp_path=tmp_path, **kw)


# ------------------------------------------------------------------ UI-N1
def _lab_book(**kw):
    book = {"book": "b1", "trades": 12, "net": -1683.0, "open_positions": 0,
            "equity": 3317.0, "verdict": "review", "ready": False,
            "signal": "conviction", "why": ""}
    book.update(kw)
    return book


def test_a_losing_lab_book_net_was_shown_without_its_minus_sign(tmp_path):
    payload = {"books": [_lab_book(), _lab_book(book="b2", net=1523.69),
                         _lab_book(book="b3", net=0.0, trades=0)],
               "cycles": 5, "n_trials": 27}
    out = _run(tmp_path, f"""
renderLab({js(payload)}, null, null);
__out=__els['lab'].innerHTML;
""")
    assert "-$1,683.00" in out, "a book that lost $1,683 was drawn as $1,683"
    assert "+$1,523.69" in out, "a gain lost its plus sign"
    assert "+$0.00" not in out, "a flat book was drawn as a gain"
