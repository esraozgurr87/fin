"""Tests for the background snapshot recorder."""

import asyncio
import threading

import pytest

from app import snapshots
from app.database import get_db
from app.main import app
from app.market.cache import price_cache


@pytest.fixture(autouse=True)
def clean_prices():
    price_cache._prices.clear()
    yield
    price_cache._prices.clear()


@pytest.fixture
async def recorder(db):
    """Start the recorder on demand, and always stop it.

    Stopping may interrupt a database call. Its worker thread still reports back to
    the event loop, so let it finish before pytest closes the loop.
    """
    yield snapshots.start_snapshot_recorder
    snapshots.stop_snapshot_recorder()
    async with asyncio.timeout(3):
        while any("_connection_worker" in t.name for t in threading.enumerate()):
            await asyncio.sleep(0.005)


async def hold_aapl():
    db = await get_db()
    try:
        await db.execute(
            "INSERT INTO positions (id, ticker, quantity, avg_cost) VALUES ('p', 'AAPL', 10, 150.0)"
        )
        await db.commit()
    finally:
        await db.close()


async def recorded():
    db = await get_db()
    try:
        cursor = await db.execute("SELECT total_value FROM portfolio_snapshots")
        return [row["total_value"] for row in await cursor.fetchall()]
    finally:
        await db.close()


async def wait_for_snapshot():
    async with asyncio.timeout(3):
        while not (values := await recorded()):
            await asyncio.sleep(0.01)
    return values


async def test_app_startup_records_initial_snapshot(recorder, monkeypatch):
    monkeypatch.delenv("MASSIVE_API_KEY", raising=False)
    async with app.router.lifespan_context(app):
        assert await wait_for_snapshot() == [10000.0]


async def test_initial_snapshot_waits_for_prices_of_held_tickers(recorder):
    await hold_aapl()
    recorder()
    await asyncio.sleep(0.2)
    assert await recorded() == []

    price_cache.update("AAPL", 200.0)
    assert await wait_for_snapshot() == [12000.0]


async def test_initial_snapshot_does_not_wait_forever(recorder, monkeypatch):
    monkeypatch.setattr(snapshots, "PRICE_WAIT", 0.1)
    await hold_aapl()
    recorder()
    assert await wait_for_snapshot() == [11500.0]  # valued at cost


async def test_recorder_repeats_and_survives_a_failure(recorder, monkeypatch):
    take_snapshot = snapshots.take_snapshot
    calls = 0

    async def fails_once(db):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise RuntimeError("boom")
        await take_snapshot(db)

    monkeypatch.setattr(snapshots, "take_snapshot", fails_once)
    monkeypatch.setattr(snapshots, "SNAPSHOT_INTERVAL", 0.01)
    recorder()
    async with asyncio.timeout(3):
        while len(await recorded()) < 2:
            await asyncio.sleep(0.01)
