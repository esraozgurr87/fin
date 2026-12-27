"""Watchlist API routes."""

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.database import get_db
from app.market.cache import price_cache
from app.market.tickers import normalize_ticker, sync_tickers

router = APIRouter(prefix="/api/watchlist", tags=["watchlist"])


class AddTickerRequest(BaseModel):
    ticker: str


class WatchlistItem(BaseModel):
    ticker: str
    price: float | None = None
    previous_price: float | None = None
    change_percent: float | None = None  # daily change


def _watchlist_item(ticker: str) -> WatchlistItem:
    """Combine a ticker with its cached price, if there is one yet."""
    update = price_cache.get(ticker)
    if update is None:
        return WatchlistItem(ticker=ticker)
    return WatchlistItem(
        ticker=ticker,
        price=update.price,
        previous_price=update.previous_price,
        change_percent=update.change_percent,
    )


@router.get("", response_model=list[WatchlistItem])
async def get_watchlist():
    """Return watchlist tickers with latest prices from price cache."""
    db = await get_db()
    try:
        cursor = await db.execute(
            "SELECT ticker FROM watchlist WHERE user_id = 'default' ORDER BY added_at"
        )
        rows = await cursor.fetchall()
        return [_watchlist_item(row["ticker"]) for row in rows]
    finally:
        await db.close()


@router.post("", response_model=WatchlistItem)
async def add_ticker(body: AddTickerRequest):
    """Add a ticker to the watchlist."""
    try:
        ticker = normalize_ticker(body.ticker)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    db = await get_db()
    try:
        cursor = await db.execute(
            "SELECT id FROM watchlist WHERE user_id = 'default' AND ticker = ?",
            (ticker,),
        )
        if await cursor.fetchone():
            raise HTTPException(status_code=409, detail=f"{ticker} already in watchlist")

        now = datetime.now(timezone.utc).isoformat()
        await db.execute(
            "INSERT INTO watchlist (id, user_id, ticker, added_at) VALUES (?, 'default', ?, ?)",
            (str(uuid.uuid4()), ticker, now),
        )
        await db.commit()
    finally:
        await db.close()

    await sync_tickers()
    return _watchlist_item(ticker)


@router.delete("/{ticker}")
async def remove_ticker(ticker: str):
    """Remove a ticker from the watchlist."""
    ticker = ticker.upper().strip()
    db = await get_db()
    try:
        cursor = await db.execute(
            "DELETE FROM watchlist WHERE user_id = 'default' AND ticker = ?",
            (ticker,),
        )
        await db.commit()
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail=f"{ticker} not in watchlist")
    finally:
        await db.close()

    await sync_tickers()
    return {"ok": True}
