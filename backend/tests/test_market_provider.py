"""Both providers are chosen by environment and honour the same interface."""

import httpx
import pytest

from app.market import massive
from app.market.cache import price_cache
from app.market.interface import MarketDataProvider
from app.market.massive import MassiveClient
from app.market.provider import create_provider
from app.market.simulator import Simulator


@pytest.fixture(autouse=True)
def clean_cache():
    price_cache._prices.clear()
    yield
    price_cache._prices.clear()


@pytest.fixture(params=["simulator", "massive"])
def provider(request, monkeypatch):
    if request.param == "simulator":
        monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
        return create_provider(["AAPL", "SNAP"])

    def handler(req):
        tickers = req.url.params["tickers"].split(",")
        return httpx.Response(
            200, json={"tickers": [{"ticker": t, "lastTrade": {"p": 50.0}} for t in tickers]}
        )

    real_client = httpx.AsyncClient
    monkeypatch.setattr(
        massive.httpx,
        "AsyncClient",
        lambda **kwargs: real_client(transport=httpx.MockTransport(handler), **kwargs),
    )
    monkeypatch.setenv("MASSIVE_API_KEY", "test-key-not-real")
    monkeypatch.setenv("MASSIVE_POLL_INTERVAL", "0.01")
    return create_provider(["AAPL", "SNAP"])


async def cached_tickers(expected):
    """Wait for the cache to hold exactly the expected tickers."""
    for _ in range(200):
        if {p.ticker for p in price_cache.get_all()} == expected:
            break
        await price_cache.wait_for_update(timeout=0.01)
    return {p.ticker for p in price_cache.get_all()}


def test_selection_by_environment(monkeypatch):
    monkeypatch.setenv("MASSIVE_API_KEY", "  ")
    assert isinstance(create_provider([]), Simulator)
    monkeypatch.setenv("MASSIVE_API_KEY", "test-key-not-real")
    assert isinstance(create_provider([]), MassiveClient)


async def test_provider_follows_its_tickers(provider):
    assert isinstance(provider, MarketDataProvider)
    await provider.start()
    try:
        assert await cached_tickers({"AAPL", "SNAP"}) == {"AAPL", "SNAP"}
        provider.set_tickers(["SNAP", "PYPL"])
        assert await cached_tickers({"SNAP", "PYPL"}) == {"SNAP", "PYPL"}
        provider.set_tickers([])
        assert price_cache.get_all() == []
    finally:
        await provider.stop()


async def test_provider_can_stop_without_starting(provider):
    await provider.stop()
