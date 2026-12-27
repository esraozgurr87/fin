"""Tests for the Massive client. No request leaves the process."""

import asyncio
import logging

import httpx
import pytest

from app.market.cache import price_cache
from app.market.massive import MassiveClient, parse_snapshot

API_KEY = "test-key-not-real"


def quote(ticker, price, prev_close=None):
    item = {"ticker": ticker, "lastTrade": {"p": price}}
    if prev_close is not None:
        item["prevDay"] = {"c": prev_close}
    return item


@pytest.fixture(autouse=True)
def clean_cache():
    price_cache._prices.clear()
    yield
    price_cache._prices.clear()


@pytest.fixture
def make_client(monkeypatch):
    """Build a MassiveClient whose requests are answered by the given handler."""
    monkeypatch.setenv("MASSIVE_API_KEY", API_KEY)

    def make(tickers, handler):
        client = MassiveClient(tickers)
        client._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        return client

    return make


def test_parse_snapshot():
    payload = {"tickers": [quote("AAPL", 191.5, 190.0), quote("SNAP", 12)]}
    assert parse_snapshot(payload) == [("AAPL", 191.5, 190.0), ("SNAP", 12.0, None)]


@pytest.mark.parametrize(
    "payload", [None, [], "oops", 3, {}, {"tickers": None}, {"tickers": {"a": 1}}]
)
def test_parse_snapshot_without_a_ticker_list(payload):
    assert parse_snapshot(payload) == []


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "AAPL",
        {},
        {"ticker": "TSLA"},
        {"ticker": "TSLA", "lastTrade": None},
        {"ticker": "TSLA", "lastTrade": [1]},
        {"ticker": ["TSLA"], "lastTrade": {"p": 1}},
        quote(None, 1.0),
        quote("TSLA", None),
        quote("TSLA", "n/a"),
        quote("TSLA", 0),
        quote("TSLA", -5),
        quote("TSLA", float("nan")),
        quote("TSLA", float("inf")),
    ],
)
def test_parse_snapshot_skips_only_the_malformed_item(bad):
    assert parse_snapshot({"tickers": [bad, quote("AAPL", 190.0)]}) == [("AAPL", 190.0, None)]


@pytest.mark.parametrize("prev_day", [None, [], {}, {"c": None}, {"c": 0}, {"c": "x"}])
def test_parse_snapshot_with_unusable_previous_close(prev_day):
    item = {**quote("AAPL", 190.0), "prevDay": prev_day}
    assert parse_snapshot({"tickers": [item]}) == [("AAPL", 190.0, None)]


async def test_poll_requests_tracked_tickers_and_uses_previous_close(make_client):
    requested = []

    def handler(request):
        requested.append(request.url.params["tickers"])
        return httpx.Response(200, json={"tickers": [quote("AAPL", 209.0, 190.0)]})

    client = make_client(["AAPL"], handler)
    client.set_tickers(["AAPL", "SNAP"])
    await client._poll()
    assert requested == ["AAPL,SNAP"]
    update = price_cache.get("AAPL")
    assert update.price == 209.0
    assert update.change_percent == 10.0


async def test_poll_makes_no_request_without_tickers(make_client):
    def handler(request):
        raise AssertionError("unexpected request")

    await make_client([], handler)._poll()


async def test_ticker_dropped_during_a_request_is_not_cached(make_client):
    def handler(request):
        client.set_tickers(["AAPL"])
        return httpx.Response(200, json={"tickers": [quote("AAPL", 1.0), quote("SNAP", 2.0)]})

    client = make_client(["AAPL", "SNAP"], handler)
    await client._poll()
    assert [p.ticker for p in price_cache.get_all()] == ["AAPL"]


async def test_dropped_ticker_leaves_the_cache(make_client):
    client = make_client(["AAPL", "SNAP"], None)
    price_cache.update("AAPL", 1.0)
    price_cache.update("SNAP", 2.0)
    client.set_tickers(["SNAP"])
    assert [p.ticker for p in price_cache.get_all()] == ["SNAP"]


async def test_poll_loop_survives_failures(make_client):
    """Bad responses, and even an unforeseen error, must not end polling."""

    def connect_error(request):
        raise httpx.ConnectError("no route")

    def unforeseen(request):
        raise RuntimeError("bug")

    replies = [
        lambda r: httpx.Response(200, text="<html>not json"),
        lambda r: httpx.Response(200, json=["unexpected"]),
        lambda r: httpx.Response(500),
        connect_error,
        unforeseen,
    ]
    recovered = asyncio.Event()

    def handler(request):
        if replies:
            return replies.pop(0)(request)
        recovered.set()
        return httpx.Response(200, json={"tickers": [quote("AAPL", 190.0)]})

    client = make_client(["AAPL"], handler)
    client._poll_interval = 0
    client._task = asyncio.create_task(client._run())
    try:
        await asyncio.wait_for(recovered.wait(), timeout=5)
        async with asyncio.timeout(5):
            while price_cache.get("AAPL") is None:
                await asyncio.sleep(0)
    finally:
        await client.stop()
    assert price_cache.get("AAPL").price == 190.0


async def test_http_error_log_does_not_contain_the_api_key(make_client, caplog):
    client = make_client(["AAPL"], lambda request: httpx.Response(401))
    with caplog.at_level(logging.WARNING):
        await client._poll()
    assert "401" in caplog.text
    assert API_KEY not in caplog.text
