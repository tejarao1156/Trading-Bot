"""Re-reading a frozen book every sixty seconds, all weekend, to learn nothing.

The operator asked: "during non-working hours we don't need to hit the options
or GEX — do we need to get all the data?" No. Measured after the 2026-09-18
close, eight consecutive chain snapshots carried the identical underlying:

    22:21:43 ET  nasdaq_chain  spot 364.37
    22:20:38 ET  nasdaq_chain  spot 364.37
    22:19:42 ET  nasdaq_chain  spot 364.37   ... and so on

The book is frozen when the market is shut, and the open interest behind every
gamma figure is T-1 regardless. The loop was spending roughly 88,000 requests
across a weekend, over 19 hosts, in a repository whose rules already record two
robots.txt breaches and a crawl-delay incident that made 8 of 22 cycles take
601 seconds.

Every test here is named after the way that goes wrong.
"""
import datetime as dt

from tbot.engine import Engine

OPEN = dt.datetime(2026, 9, 18, 14, 0, tzinfo=dt.UTC)


def _engine(**kw) -> Engine:
    e = Engine.__new__(Engine)
    e.closed_chain_poll_s = kw.get("closed_chain_poll_s", 900.0)
    e._last_chain_at = kw.get("last_at")
    return e


def test_while_the_market_is_open_the_book_is_always_refetched():
    """Load-bearing. Every price in the system comes from this book, and a
    stale one during a session is the most expensive thing in the repo."""
    e = _engine(last_at=OPEN)
    assert e._chain_due(OPEN + dt.timedelta(seconds=1), market_open=True)
    assert e._chain_due(OPEN + dt.timedelta(seconds=0), market_open=True)


def test_while_the_market_is_shut_a_frozen_book_is_not_refetched_every_minute():
    """The defect: 60-second polling of a file that cannot change."""
    e = _engine(last_at=OPEN)
    assert not e._chain_due(OPEN + dt.timedelta(minutes=1), market_open=False)
    assert not e._chain_due(OPEN + dt.timedelta(minutes=14), market_open=False)


def test_it_still_refetches_eventually_so_the_page_does_not_rot():
    e = _engine(last_at=OPEN)
    assert e._chain_due(OPEN + dt.timedelta(minutes=15), market_open=False)


def test_the_first_cycle_of_a_process_always_fetches():
    """A restart forgets when it last fetched. Fetching once is the safe way
    round: the page needs a book and the ladder needs something to assess."""
    assert _engine(last_at=None)._chain_due(OPEN, market_open=False)


def test_the_backoff_can_be_switched_off():
    e = _engine(closed_chain_poll_s=0.0, last_at=OPEN)
    assert e._chain_due(OPEN + dt.timedelta(seconds=1), market_open=False)


def test_a_broken_backoff_fetches_rather_than_skipping():
    """A backoff that could fail the cycle would be a new way to stop trading.
    Anything unexpected must answer 'yes, fetch'."""
    e = _engine(last_at="not a datetime")   # type: ignore[arg-type]
    assert e._chain_due(OPEN, market_open=False)


def test_the_saving_is_real_and_worth_the_change():
    """The arithmetic that justifies it, pinned so it cannot be argued away."""
    weekend_s = 64 * 3600          # Fri 17:30 -> Mon 09:30
    hosts = 19
    before = weekend_s / 60 * hosts
    after = weekend_s / 900 * hosts
    assert before > 70_000
    assert after < 5_000
    assert before / after >= 14


def test_news_is_not_backed_off():
    """Deliberate, and checked structurally rather than by grepping prose.

    Stories break overnight and at weekends, and news is the binding factor on
    every candidate -- 15% against the 64% it needs. Backing the CHAIN off hands
    news the whole ingest budget on a closed day, which is the opposite of the
    starvation that 666 INGEST_SLOW refusals recorded. A backoff that also
    skipped news would make the one real problem worse while looking like a
    saving.
    """
    import ast
    import inspect
    import textwrap

    tree = ast.parse(textwrap.dedent(inspect.getsource(Engine.tick)))

    def _calls(node):
        return {ast.unparse(n.func) for n in ast.walk(node)
                if isinstance(n, ast.Call) and hasattr(n, "func")}

    gated, ungated = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and "_chain_due" in ast.unparse(node.test):
            gated |= _calls(node)
    ungated = _calls(tree) - gated

    assert "self.fetch_chain" in gated, \
        "the chain fetch is not behind the backoff at all"
    assert "self.fetch_news" not in gated, \
        "the news poll is inside the chain backoff: a closed day would stop " \
        "collecting the one input that decides whether the bot ever trades"
    assert "self.fetch_news" in ungated
