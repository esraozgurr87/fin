"""Which tickers the market data provider follows: the watchlist plus open positions."""

import asyncio
import logging
import re

from app.database import get_db
from app.market.interface import MarketDataProvider

logger = logging.getLogger(__name__)

# One to five letters, optionally with a share class: AAPL, V, BRK.B
_TICKER_RE = re.compile(r"[A-Z]{1,5}([.-][A-Z]{1,2})?")

# Routes call sync_tickers() themselves; this only bounds how long a change made
# elsewhere (a position sold off, for example) can go unnoticed.
SYNC_INTERVAL = 5.0  # seconds

_provider: MarketDataProvider | None = None
_lock: asyncio.Lock | None = None
_task: asyncio.Task | None = None


def normalize_ticker(raw: str) -> str:
    """Return the ticker trimmed and in upper case. Raises ValueError if malformed."""
    ticker = raw.strip().upper()
    if not _TICKER_RE.fullmatch(ticker):
        raise ValueError(f"Invalid ticker: {raw!r}")
    return ticker


async def load_tracked_tickers() -> list[str]:
    """Read the union of watched and held tickers from the database."""
    db = await get_db()
    try:
        cursor = await db.execute(
            "SELECT ticker FROM watchlist WHERE user_id = 'default' "
            "UNION SELECT ticker FROM positions WHERE user_id = 'default' "
            "ORDER BY ticker"
        )
        rows = await cursor.fetchall()
    finally:
        await db.close()
    # A malformed row must not reach the provider, where it could spoil a request.
    return [row["ticker"] for row in rows if _TICKER_RE.fullmatch(row["ticker"] or "")]


async def sync_tickers() -> None:
    """Make the running provider follow the tickers now in the database.

    Call this after committing any change to the watchlist or positions. It does
    nothing when no provider is running.
    """
    if _provider is None:
        return
    # Reading and applying under one lock stops an older read overwriting a newer one.
    async with _lock:
        _provider.set_tickers(await load_tracked_tickers())


async def _sync_loop() -> None:
    while True:
        await asyncio.sleep(SYNC_INTERVAL)
        try:
            await sync_tickers()
        except Exception:
            logger.exception("Ticker sync failed")


def start_ticker_sync(provider: MarketDataProvider) -> None:
    """Direct sync_tickers() at this provider and start the periodic sync."""
    global _provider, _lock, _task
    _provider = provider
    _lock = asyncio.Lock()
    _task = asyncio.create_task(_sync_loop())


async def stop_ticker_sync() -> None:
    """Stop the periodic sync and detach the provider."""
    global _provider, _task
    _provider = None
    if _task:
        _task.cancel()
        try:
            await _task
        except asyncio.CancelledError:
            pass
        _task = None
