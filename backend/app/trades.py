"""Trade execution, shared by the portfolio API and the chat assistant."""

import math
import uuid
from datetime import datetime, timezone

import aiosqlite
from pydantic import BaseModel

from app.market.cache import price_cache
from app.snapshots import take_snapshot

# Share counts closer than this are the same count. Sums of fractional quantities
# carry float residue: 0.1 + 0.2 - 0.3 leaves 5.5e-17 shares, not zero.
QUANTITY_TOLERANCE = 1e-9


class TradeError(Exception):
    """A trade was refused. The message is suitable for showing to the user."""


class Trade(BaseModel):
    id: str
    ticker: str
    side: str
    quantity: float
    price: float
    executed_at: str


async def execute_trade(
    db: aiosqlite.Connection, ticker: str, side: str, quantity: float
) -> Trade:
    """Fill a market order at the current price and commit it.

    The cash, position, trade log and portfolio snapshot change together or not at
    all. `db` must not have a transaction open. Raises TradeError if refused.
    """
    ticker = ticker.upper().strip()
    side = side.lower().strip()

    if side not in ("buy", "sell"):
        raise TradeError("Side must be 'buy' or 'sell'")
    if not math.isfinite(quantity):
        raise TradeError("Quantity must be a finite number")
    if quantity <= 0:
        raise TradeError("Quantity must be positive")

    try:
        # Take the write lock before reading, so that no other trade can spend the
        # cash or sell the shares between our check and our update.
        await db.execute("BEGIN IMMEDIATE")

        update = price_cache.get(ticker)
        if update is None:
            raise TradeError(f"No price available for {ticker}")

        now = datetime.now(timezone.utc).isoformat()
        if side == "buy":
            await _buy(db, ticker, quantity, update.price, now)
        else:
            quantity = await _sell(db, ticker, quantity, update.price, now)

        trade = Trade(
            id=str(uuid.uuid4()),
            ticker=ticker,
            side=side,
            quantity=quantity,
            price=update.price,
            executed_at=now,
        )
        await db.execute(
            "INSERT INTO trades (id, user_id, ticker, side, quantity, price, executed_at) "
            "VALUES (?, 'default', ?, ?, ?, ?, ?)",
            (trade.id, ticker, side, quantity, trade.price, now),
        )
        await take_snapshot(db)
        await db.commit()
    except BaseException:  # including cancellation: never leave the lock held
        await db.rollback()
        raise
    return trade


async def _get_position(db: aiosqlite.Connection, ticker: str) -> aiosqlite.Row | None:
    cursor = await db.execute(
        "SELECT quantity, avg_cost FROM positions WHERE user_id = 'default' AND ticker = ?",
        (ticker,),
    )
    return await cursor.fetchone()


async def _buy(
    db: aiosqlite.Connection, ticker: str, quantity: float, price: float, now: str
) -> None:
    """Move cash into the position, averaging the cost of any existing shares."""
    cost = quantity * price
    cursor = await db.execute(
        "SELECT cash_balance FROM users_profile WHERE id = 'default'"
    )
    cash = (await cursor.fetchone())["cash_balance"]
    if cost > cash:
        raise TradeError(f"Insufficient cash: need ${cost:,.2f}, have ${cash:,.2f}")

    await db.execute(
        "UPDATE users_profile SET cash_balance = cash_balance - ? WHERE id = 'default'",
        (cost,),
    )

    existing = await _get_position(db, ticker)
    if existing:
        new_qty = existing["quantity"] + quantity
        new_avg = (existing["quantity"] * existing["avg_cost"] + cost) / new_qty
        await db.execute(
            "UPDATE positions SET quantity = ?, avg_cost = ?, updated_at = ? "
            "WHERE user_id = 'default' AND ticker = ?",
            (new_qty, new_avg, now, ticker),
        )
    else:
        await db.execute(
            "INSERT INTO positions (id, user_id, ticker, quantity, avg_cost, updated_at) "
            "VALUES (?, 'default', ?, ?, ?, ?)",
            (str(uuid.uuid4()), ticker, quantity, price, now),
        )


async def _sell(
    db: aiosqlite.Connection, ticker: str, quantity: float, price: float, now: str
) -> float:
    """Move shares into cash. Returns the quantity sold, never more than was held."""
    existing = await _get_position(db, ticker)
    held = existing["quantity"] if existing else 0.0
    if not existing or quantity > held + QUANTITY_TOLERANCE:
        raise TradeError(
            f"Insufficient shares: want to sell {quantity:.10g} {ticker}, hold {held:.10g}"
        )
    quantity = min(quantity, held)

    remaining = held - quantity
    if remaining <= QUANTITY_TOLERANCE:
        await db.execute(
            "DELETE FROM positions WHERE user_id = 'default' AND ticker = ?",
            (ticker,),
        )
    else:
        await db.execute(
            "UPDATE positions SET quantity = ?, updated_at = ? "
            "WHERE user_id = 'default' AND ticker = ?",
            (remaining, now, ticker),
        )

    await db.execute(
        "UPDATE users_profile SET cash_balance = cash_balance + ? WHERE id = 'default'",
        (quantity * price,),
    )
    return quantity
