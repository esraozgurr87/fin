"""Tests for the POST /api/chat endpoint in mock mode."""

import os

os.environ["LLM_MOCK"] = "true"

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

from app import chat
from app.main import app
from app.market.cache import price_cache


@pytest.fixture(autouse=True)
def seed_prices():
    """Seed the price cache with test prices."""
    price_cache.update("AAPL", 150.0)
    price_cache.update("TSLA", 250.0)
    yield
    price_cache._prices.clear()


@pytest_asyncio.fixture
async def client(tmp_path):
    """Async test client with a fresh per-test SQLite DB."""
    import app.database as database

    db_file = str(tmp_path / "test.db")
    database.DB_PATH = db_file
    await database.init_db()

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


async def test_health(client):
    resp = await client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


async def test_chat_greeting(client):
    resp = await client.post("/api/chat", json={"message": "hello"})
    assert resp.status_code == 200
    data = resp.json()
    assert "FinAlly" in data["message"]
    assert data["trades"] is None
    assert data["watchlist_changes"] is None


async def test_chat_buy_aapl(client):
    """Mock buy always buys 10 shares of the matched ticker."""
    resp = await client.post("/api/chat", json={"message": "buy some AAPL"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["trades"] is not None
    assert len(data["trades"]) == 1
    trade = data["trades"][0]
    assert trade["ticker"] == "AAPL"
    assert trade["side"] == "buy"
    assert trade["quantity"] == 10
    # No errors appended
    assert "Errors" not in data["message"]


async def test_chat_sell_insufficient(client):
    """Selling without owning shares should report error in message."""
    resp = await client.post("/api/chat", json={"message": "sell some AAPL"})
    assert resp.status_code == 200
    data = resp.json()
    # Upstream appends errors to message
    assert "Insufficient" in data["message"] or "Errors" in data["message"]


async def test_chat_buy_then_sell(client):
    """Buy then sell should succeed."""
    # Buy first (10 shares at $250 = $2500)
    resp = await client.post("/api/chat", json={"message": "buy some TSLA"})
    data = resp.json()
    assert data["trades"][0]["ticker"] == "TSLA"
    assert "Errors" not in data["message"]

    # Sell (10 shares at the current price)
    resp = await client.post("/api/chat", json={"message": "sell some TSLA"})
    data = resp.json()
    assert "Insufficient" not in data["message"]


async def test_chat_trades_at_current_price(client):
    """Buys and sells both use the price in the cache at the time."""
    await client.post("/api/chat", json={"message": "buy some TSLA"})
    portfolio = (await client.get("/api/portfolio")).json()
    assert portfolio["positions"][0]["avg_cost"] == 250.0
    assert portfolio["cash_balance"] == 7500.0

    price_cache.update("TSLA", 300.0)
    await client.post("/api/chat", json={"message": "sell some TSLA"})
    portfolio = (await client.get("/api/portfolio")).json()
    assert portfolio["positions"] == []
    assert portfolio["cash_balance"] == 10500.0


async def test_chat_buy_without_price(client):
    """A ticker with no price can't be traded."""
    resp = await client.post("/api/chat", json={"message": "buy some NVDA"})
    assert "No price available for NVDA" in resp.json()["message"]
    portfolio = (await client.get("/api/portfolio")).json()
    assert portfolio["positions"] == []
    assert portfolio["cash_balance"] == 10000.0


async def test_chat_negative_quantity(client, monkeypatch):
    """A negative quantity is refused and leaves the cash alone."""
    trade = chat.TradeAction(ticker="AAPL", side="buy", quantity=-5)
    response = chat.ChatResponse(message="Buying.", trades=[trade])
    monkeypatch.setattr(chat, "_mock_response", lambda message: response)

    resp = await client.post("/api/chat", json={"message": "buy -5 AAPL"})
    assert "Quantity must be positive" in resp.json()["message"]
    portfolio = (await client.get("/api/portfolio")).json()
    assert portfolio["positions"] == []
    assert portfolio["cash_balance"] == 10000.0


async def test_chat_buy_insufficient_cash(client):
    """Buying more than cash allows should fail. 10 * $150 = $1500, so
    need to exhaust cash first."""
    # Buy 7 times: 7 * 10 * $150 = $10,500 > $10,000
    # First 6 buys: 6 * $1500 = $9000 (leaving $1000)
    for _ in range(6):
        await client.post("/api/chat", json={"message": "buy some AAPL"})

    # 7th buy: $1500 > $1000 remaining
    resp = await client.post("/api/chat", json={"message": "buy some AAPL"})
    data = resp.json()
    assert "Insufficient" in data["message"]


async def test_chat_watchlist_add(client):
    resp = await client.post("/api/chat", json={"message": "add PYPL to watchlist"})
    data = resp.json()
    assert data["watchlist_changes"] is not None
    assert data["watchlist_changes"][0]["ticker"] == "PYPL"
    assert data["watchlist_changes"][0]["action"] == "add"


async def test_chat_watchlist_remove(client):
    resp = await client.post("/api/chat", json={"message": "remove NFLX"})
    data = resp.json()
    assert data["watchlist_changes"] is not None
    assert data["watchlist_changes"][0]["ticker"] == "NFLX"
    assert data["watchlist_changes"][0]["action"] == "remove"


async def test_chat_portfolio_query(client):
    resp = await client.post("/api/chat", json={"message": "show my portfolio"})
    data = resp.json()
    assert "portfolio" in data["message"].lower()
    assert data["trades"] is None


async def test_chat_fallback(client):
    resp = await client.post("/api/chat", json={"message": "random nonsense xyz"})
    data = resp.json()
    assert "trade" in data["message"].lower() or "portfolio" in data["message"].lower()
