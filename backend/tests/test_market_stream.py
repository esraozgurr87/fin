"""Tests for the SSE price stream."""

import json

import pytest

from app.market import stream
from app.market.cache import price_cache


@pytest.fixture(autouse=True)
def fast_clean_stream(monkeypatch):
    real_sleep = stream.asyncio.sleep
    monkeypatch.setattr(stream.asyncio, "sleep", lambda _: real_sleep(0))
    price_cache._prices.clear()
    yield
    price_cache._prices.clear()


async def test_one_object_per_event_with_the_agreed_fields():
    price_cache.update("AAPL", 200.0, reference_price=200.0)
    price_cache.update("AAPL", 210.0, reference_price=200.0)
    price_cache.update("SNAP", 12.0)

    events = stream._price_event_generator()
    first, second = await anext(events), await anext(events)
    await events.aclose()

    assert first["event"] == second["event"] == "price"
    data = json.loads(first["data"])
    assert data.pop("timestamp")
    assert data == {
        "ticker": "AAPL",
        "price": 210.0,
        "previous_price": 200.0,
        "change_percent": 5.0,
        "direction": "up",
    }
    assert json.loads(second["data"])["ticker"] == "SNAP"


async def test_stream_follows_additions_and_removals():
    price_cache.update("AAPL", 200.0)
    events = stream._price_event_generator()
    assert json.loads((await anext(events))["data"])["ticker"] == "AAPL"

    price_cache.remove("AAPL")
    price_cache.update("SNAP", 12.0)
    tickers = [json.loads((await anext(events))["data"])["ticker"] for _ in range(3)]
    await events.aclose()
    assert tickers == ["SNAP", "SNAP", "SNAP"]
