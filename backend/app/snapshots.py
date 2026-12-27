"""Portfolio value snapshots: one at startup, one every 30 seconds, one per trade."""

import asyncio
import logging
import uuid
from datetime import datetime, timezone

from app.database import get_db
from app.market.cache import price_cache

log = logging.getLogger(__name__)

SNAPSHOT_INTERVAL = 30  # seconds
PRICE_WAIT = 10  # seconds to wait at startup for prices of held tickers

_task: asyncio.Task | None = None


async def take_snapshot(db):
    """Calculate portfolio value and insert a snapshot row."""
    cursor = await db.execute(
        "SELECT cash_balance FROM users_profile WHERE id = 'default'"
    )
    user = await cursor.fetchone()
    cash = user["cash_balance"]

    cursor = await db.execute(
        "SELECT ticker, quantity, avg_cost FROM positions WHERE user_id = 'default'"
    )
    positions = await cursor.fetchall()

    total = cash
    for pos in positions:
        update = price_cache.get(pos["ticker"])
        price = update.price if update else pos["avg_cost"]
        total += pos["quantity"] * price

    now = datetime.now(timezone.utc).isoformat()
    await db.execute(
        "INSERT INTO portfolio_snapshots (id, user_id, total_value, recorded_at) VALUES (?, 'default', ?, ?)",
        (str(uuid.uuid4()), round(total, 2), now),
    )


async def _record_snapshot():
    """Take one snapshot in its own transaction."""
    db = await get_db()
    try:
        # Lock first, so a trade cannot land between reading cash and positions.
        await db.execute("BEGIN IMMEDIATE")
        await take_snapshot(db)
        await db.commit()
    finally:
        await db.close()


async def _wait_for_held_prices():
    """Wait briefly until every held ticker has a price.

    After a restart with real market data the first poll may still be in flight, and
    a snapshot valued at cost would put a false step in the P&L chart.
    """
    db = await get_db()
    try:
        cursor = await db.execute(
            "SELECT ticker FROM positions WHERE user_id = 'default'"
        )
        held = [row["ticker"] for row in await cursor.fetchall()]
    finally:
        await db.close()

    deadline = asyncio.get_running_loop().time() + PRICE_WAIT
    while any(price_cache.get(ticker) is None for ticker in held):
        if asyncio.get_running_loop().time() >= deadline:
            return
        await asyncio.sleep(0.1)


async def _snapshot_loop():
    """Snapshot portfolio value now, then periodically."""
    try:
        await _wait_for_held_prices()
    except Exception:
        log.exception("Could not check prices before the first snapshot")
    while True:
        try:
            await _record_snapshot()
        except Exception:
            log.exception("Snapshot failed")
        await asyncio.sleep(SNAPSHOT_INTERVAL)


def start_snapshot_recorder():
    """Start the background snapshot task."""
    global _task
    _task = asyncio.create_task(_snapshot_loop())


def stop_snapshot_recorder():
    """Cancel the background snapshot task."""
    global _task
    if _task:
        _task.cancel()
        _task = None
