"""Tests for the trade service shared by the portfolio API and chat."""

import asyncio

import aiosqlite
import pytest

from app import chat, trades
from app.database import get_db
from app.market.cache import price_cache
from app.trades import TradeError, execute_trade


@pytest.fixture(autouse=True)
def seed_prices():
    price_cache.update("AAPL", 150.0)
    price_cache.update("TSLA", 250.0)
    yield
    price_cache._prices.clear()


@pytest.fixture
async def conn(db):
    connection = await get_db()
    yield connection
    await connection.close()


async def rows(sql):
    """Read through a separate connection, so only committed data is seen."""
    connection = await get_db()
    try:
        cursor = await connection.execute(sql)
        return [tuple(row) for row in await cursor.fetchall()]
    finally:
        await connection.close()


async def state():
    """Everything a trade writes."""
    return {
        "cash": await rows("SELECT cash_balance FROM users_profile"),
        "positions": await rows("SELECT ticker, quantity, avg_cost FROM positions"),
        "trades": await rows("SELECT ticker, side, quantity, price FROM trades"),
        "snapshots": await rows("SELECT total_value FROM portfolio_snapshots"),
    }


UNTOUCHED = {"cash": [(10000.0,)], "positions": [], "trades": [], "snapshots": []}


async def test_trade_writes_cash_position_log_and_snapshot(conn):
    trade = await execute_trade(conn, " aapl ", "BUY", 10)
    assert (trade.ticker, trade.side, trade.quantity, trade.price) == ("AAPL", "buy", 10, 150.0)
    assert await state() == {
        "cash": [(8500.0,)],
        "positions": [("AAPL", 10.0, 150.0)],
        "trades": [("AAPL", "buy", 10.0, 150.0)],
        "snapshots": [(10000.0,)],
    }


async def test_second_buy_averages_cost(conn):
    await execute_trade(conn, "AAPL", "buy", 10)
    price_cache.update("AAPL", 180.0)
    await execute_trade(conn, "AAPL", "buy", 20)
    assert (await state())["positions"] == [("AAPL", 30.0, 170.0)]


async def test_sell_at_a_loss(conn):
    await execute_trade(conn, "AAPL", "buy", 10)
    price_cache.update("AAPL", 100.0)
    await execute_trade(conn, "AAPL", "sell", 4)
    after = await state()
    assert after["cash"] == [(8900.0,)]
    assert after["positions"] == [("AAPL", 6.0, 150.0)]


@pytest.mark.parametrize(
    "ticker, side, quantity, message",
    [
        ("AAPL", "buy", float("nan"), "finite"),
        ("AAPL", "sell", float("nan"), "finite"),
        ("AAPL", "buy", float("inf"), "finite"),
        ("AAPL", "sell", float("-inf"), "finite"),
        ("AAPL", "buy", 0, "positive"),
        ("AAPL", "buy", -5, "positive"),
        ("AAPL", "short", 1, "Side"),
        ("ZZZZ", "buy", 1, "No price available for ZZZZ"),
        ("AAPL", "buy", 1000, "Insufficient cash"),
        ("AAPL", "sell", 1, "Insufficient shares"),
    ],
)
async def test_refused_trade_changes_nothing(conn, ticker, side, quantity, message):
    with pytest.raises(TradeError, match=message):
        await execute_trade(conn, ticker, side, quantity)
    assert await state() == UNTOUCHED


async def test_connection_is_usable_after_a_refusal(conn):
    """Chat runs several trades on one connection; a refusal must release the lock."""
    with pytest.raises(TradeError):
        await execute_trade(conn, "AAPL", "buy", 1000)
    assert not conn.in_transaction
    await execute_trade(conn, "AAPL", "buy", 1)
    assert (await state())["positions"] == [("AAPL", 1.0, 150.0)]


async def test_failure_midway_rolls_everything_back(conn, monkeypatch):
    async def broken_snapshot(db):
        raise RuntimeError("disk full")

    monkeypatch.setattr(trades, "take_snapshot", broken_snapshot)
    with pytest.raises(RuntimeError):
        await execute_trade(conn, "AAPL", "buy", 10)
    assert not conn.in_transaction
    assert await state() == UNTOUCHED


# --- Float residue ------------------------------------------------------------


@pytest.mark.parametrize(
    "buys, sells",
    [
        ([0.1, 0.2], [0.3]),  # holds 0.30000000000000004: residue left over
        ([0.1] * 8, [0.8]),  # holds 0.7999999999999999: just short of the request
        ([0.3], [0.1, 0.1, 0.1]),  # the last sale is just short
    ],
)
async def test_selling_whole_fractional_position_removes_it(conn, buys, sells):
    for quantity in buys:
        await execute_trade(conn, "AAPL", "buy", quantity)
    for quantity in sells:
        await execute_trade(conn, "AAPL", "sell", quantity)
    after = await state()
    assert after["positions"] == []
    assert after["cash"][0][0] == pytest.approx(10000.0)


async def test_small_remainder_is_kept(conn):
    await execute_trade(conn, "AAPL", "buy", 1)
    await execute_trade(conn, "AAPL", "sell", 0.999999)
    [(_, quantity, _)] = (await state())["positions"]
    assert quantity == pytest.approx(0.000001)


async def test_cannot_sell_noticeably_more_than_held(conn):
    await execute_trade(conn, "AAPL", "buy", 0.3)
    with pytest.raises(TradeError, match="Insufficient shares"):
        await execute_trade(conn, "AAPL", "sell", 0.300001)


# --- Concurrency --------------------------------------------------------------


@pytest.fixture
def overlap(monkeypatch):
    """Make trades overlap: yield to the others right after each balance check reads."""
    fetchone = aiosqlite.Cursor.fetchone

    async def slow_fetchone(self):
        row = await fetchone(self)
        await asyncio.sleep(0.01)
        return row

    monkeypatch.setattr(aiosqlite.Cursor, "fetchone", slow_fetchone)


async def trade_all(client, orders):
    responses = await asyncio.gather(
        *(client.post("/api/portfolio/trade", json=order) for order in orders)
    )
    return sorted(r.status_code for r in responses)


async def test_concurrent_buys_cannot_overspend(client, overlap):
    # Each costs $3,000, so $10,000 covers three of the eight.
    order = {"ticker": "AAPL", "quantity": 20, "side": "buy"}
    assert await trade_all(client, [order] * 8) == [200] * 3 + [400] * 5
    after = await state()
    assert after["cash"] == [(1000.0,)]
    assert after["positions"] == [("AAPL", 60.0, 150.0)]
    assert len(after["trades"]) == len(after["snapshots"]) == 3


async def test_concurrent_sells_cannot_oversell(client, conn, overlap):
    await execute_trade(conn, "AAPL", "buy", 10)
    order = {"ticker": "AAPL", "quantity": 4, "side": "sell"}
    assert await trade_all(client, [order] * 6) == [200] * 2 + [400] * 4
    after = await state()
    assert after["cash"] == [(9700.0,)]
    assert after["positions"] == [("AAPL", 2.0, 150.0)]


async def test_chat_and_api_cannot_spend_the_same_cash(client, overlap, monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "true")
    order = {"ticker": "TSLA", "quantity": 40, "side": "buy"}  # all $10,000
    chat_response, api_response = await asyncio.gather(
        client.post("/api/chat", json={"message": "buy some TSLA"}),  # $2,500
        client.post("/api/portfolio/trade", json=order),
    )
    chat_filled = "Insufficient cash" not in chat_response.json()["message"]
    api_filled = api_response.status_code == 200
    assert chat_filled != api_filled  # either may win, never both
    after = await state()
    assert after["cash"] == [(7500.0 if chat_filled else 0.0,)]
    assert len(after["trades"]) == 1


# --- Chat ---------------------------------------------------------------------


async def test_chat_trade_records_snapshot(client, monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "true")
    await client.post("/api/chat", json={"message": "buy some AAPL"})
    history = (await client.get("/api/portfolio/history")).json()
    assert [point["total_value"] for point in history] == [10000.0]


@pytest.mark.parametrize("quantity", [float("nan"), float("inf")])
async def test_chat_refuses_non_finite_quantity(conn, quantity):
    error = await chat._execute_trade(conn, "AAPL", "buy", quantity)
    assert error == "Quantity must be a finite number"
    assert await state() == UNTOUCHED
