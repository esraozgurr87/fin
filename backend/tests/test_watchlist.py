"""Watchlist routes and ticker tracking, against the running simulator."""

import asyncio

import pytest
import pytest_asyncio

from app.database import get_db
from app.main import app
from app.market import tickers
from app.market.cache import price_cache
from app.market.simulator import Simulator


@pytest_asyncio.fixture
async def live(client, monkeypatch):
    """The client, with the app's lifespan (and so the simulator) running."""
    monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
    price_cache._prices.clear()
    async with app.router.lifespan_context(app):
        yield client
    price_cache._prices.clear()


def streamed():
    return {p.ticker for p in price_cache.get_all()}


async def execute(sql, *params):
    db = await get_db()
    try:
        await db.execute(sql, params)
        await db.commit()
    finally:
        await db.close()


async def hold(ticker):
    await execute(
        "INSERT INTO positions (id, ticker, quantity, avg_cost) VALUES (?, ?, 1, 10)",
        ticker,
        ticker,
    )


@pytest.mark.parametrize(
    "raw, expected", [("aapl", "AAPL"), (" v ", "V"), ("brk.b", "BRK.B"), ("BF-B", "BF-B")]
)
def test_normalize_ticker(raw, expected):
    assert tickers.normalize_ticker(raw) == expected


@pytest.mark.parametrize(
    "raw", ["", "  ", "TOOLONG", "A B", "A,B", "123", "BRK.", ".B", "AAPL\nX", "ÄÖ", "<b>"]
)
async def test_invalid_ticker_is_refused(client, raw):
    before = (await client.get("/api/watchlist")).json()
    resp = await client.post("/api/watchlist", json={"ticker": raw})
    assert resp.status_code == 400
    assert (await client.get("/api/watchlist")).json() == before


async def test_added_ticker_is_priced_and_tradable_at_once(live):
    resp = await live.post("/api/watchlist", json={"ticker": "snap"})
    assert resp.status_code == 200
    item = resp.json()
    assert item["ticker"] == "SNAP"
    assert item["price"] > 0
    assert item["previous_price"] > 0
    assert item["change_percent"] is not None

    trade = {"ticker": "SNAP", "quantity": 1, "side": "buy"}
    assert (await live.post("/api/portfolio/trade", json=trade)).status_code == 200


async def test_removed_ticker_is_no_longer_streamed(live):
    assert "NFLX" in streamed()
    assert (await live.delete("/api/watchlist/NFLX")).status_code == 200
    assert "NFLX" not in streamed()


async def test_held_ticker_stays_priced_until_it_is_sold(live):
    trade = {"ticker": "NFLX", "quantity": 1, "side": "buy"}
    assert (await live.post("/api/portfolio/trade", json=trade)).status_code == 200
    await live.delete("/api/watchlist/NFLX")
    assert "NFLX" in streamed()

    trade["side"] = "sell"
    assert (await live.post("/api/portfolio/trade", json=trade)).status_code == 200
    await tickers.sync_tickers()
    assert "NFLX" not in streamed()


async def test_periodic_sync_picks_up_changes_made_elsewhere(client, monkeypatch):
    monkeypatch.setattr(tickers, "SYNC_INTERVAL", 0.01)
    price_cache._prices.clear()
    tickers.start_ticker_sync(Simulator([]))
    try:
        await hold("SNAP")
        async with asyncio.timeout(5):
            while "SNAP" not in streamed():
                await asyncio.sleep(0.01)
    finally:
        await tickers.stop_ticker_sync()
        price_cache._prices.clear()


async def test_periodic_sync_survives_a_failure(client, monkeypatch):
    calls = 0

    async def flaky():
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("database is locked")
        return ["SNAP"]

    monkeypatch.setattr(tickers, "SYNC_INTERVAL", 0.01)
    monkeypatch.setattr(tickers, "load_tracked_tickers", flaky)
    price_cache._prices.clear()
    tickers.start_ticker_sync(Simulator([]))
    try:
        async with asyncio.timeout(5):
            while "SNAP" not in streamed():
                await asyncio.sleep(0.01)
    finally:
        await tickers.stop_ticker_sync()
        price_cache._prices.clear()


async def test_startup_tracks_watchlist_and_positions(client):
    await execute("DELETE FROM watchlist WHERE ticker != 'AAPL'")
    await execute("INSERT INTO watchlist (id, ticker) VALUES ('bad', 'not a ticker')")
    await hold("SNAP")
    assert await tickers.load_tracked_tickers() == ["AAPL", "SNAP"]

    price_cache._prices.clear()
    async with app.router.lifespan_context(app):
        assert streamed() == {"AAPL", "SNAP"}
    price_cache._prices.clear()


async def test_watchlist_reports_daily_change(client):
    price_cache.update("AAPL", 200.0, reference_price=200.0)
    price_cache.update("AAPL", 219.0, reference_price=200.0)
    price_cache.update("AAPL", 220.0, reference_price=200.0)
    try:
        items = {i["ticker"]: i for i in (await client.get("/api/watchlist")).json()}
    finally:
        price_cache._prices.clear()
    assert items["AAPL"] == {
        "ticker": "AAPL",
        "price": 220.0,
        "previous_price": 219.0,
        "change_percent": 10.0,
    }
    assert items["V"]["price"] is None


async def test_duplicate_and_missing_tickers(client):
    assert (await client.post("/api/watchlist", json={"ticker": "AAPL"})).status_code == 409
    assert (await client.delete("/api/watchlist/ZZZZ")).status_code == 404
