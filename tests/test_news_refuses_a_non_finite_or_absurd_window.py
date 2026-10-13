"""``/api/news?max_age_h=`` was an unbounded float and answered 500.

``max_age_h: float = 24.0`` went straight into ``dt.timedelta(hours=max_age_h)``
and ``now - ...``: ``inf`` and ``1e400`` (which parses to ``inf``) raise
``OverflowError`` and ``nan`` raises ``ValueError``, so the page's own news panel
could be taken to an HTTP 500 by one query string. Every other parameter this API
takes is bounded (``Limit``); a request outside the bound is a 422, not a
surprising answer.

The TestClient is built with ``raise_server_exceptions=False`` so that the status
the server really answers is what is asserted, not the exception a test client
would re-raise.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from tbot.web.api import DashboardState, create_app


@pytest.fixture()
def client():
    state = DashboardState(config={"symbol": "TSLA", "capital": 1000.0})
    return TestClient(create_app(state), raise_server_exceptions=False)


@pytest.mark.parametrize("value", [
    "inf", "-inf", "nan", "1e400", "-1e400",     # non-finite, or parsed to it
    "0", "-1", "-0.5",                           # a window that looks into the future
    "8760.01", "1e9", "1e18",                    # more than a year of news
])
def test_news_refuses_a_non_finite_or_absurd_window(client, value):
    response = client.get("/api/news", params={"max_age_h": value})
    assert response.status_code == 422, (value, response.status_code, response.text[:200])


@pytest.mark.parametrize("value", ["0.5", "1", "24", "168", "8760"])
def test_news_still_answers_every_window_the_page_can_ask_for(client, value):
    response = client.get("/api/news", params={"max_age_h": value})
    assert response.status_code == 200, (value, response.text[:200])
    assert response.json()["window_hours"] == float(value)


def test_news_default_window_is_unchanged(client):
    response = client.get("/api/news")
    assert response.status_code == 200
    assert response.json()["window_hours"] == 24.0
