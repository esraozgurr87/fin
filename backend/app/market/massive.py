"""Massive (Polygon.io) REST API client for real market data."""

import asyncio
import logging
import math
import os
from typing import Any

import httpx

from app.market.cache import price_cache
from app.market.interface import MarketDataProvider

logger = logging.getLogger(__name__)

POLYGON_BASE_URL = "https://api.polygon.io"
DEFAULT_POLL_INTERVAL = 15  # seconds (free tier: 5 calls/min)


def _positive_number(value: Any) -> float | None:
    """Return value as a float, or None unless it is a finite number above zero."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def parse_snapshot(payload: Any) -> list[tuple[str, float, float | None]]:
    """Extract (ticker, price, previous close) from a snapshot response.

    Entries without a usable ticker and price are skipped. The previous close is
    None when it is missing or unusable.
    """
    items = payload.get("tickers") if isinstance(payload, dict) else None
    if not isinstance(items, list):
        logger.warning("Massive API returned a payload without a ticker list")
        return []

    quotes = []
    for item in items:
        if not isinstance(item, dict):
            continue
        ticker = item.get("ticker")
        last_trade = item.get("lastTrade")
        prev_day = item.get("prevDay")
        price = _positive_number(last_trade.get("p")) if isinstance(last_trade, dict) else None
        prev_close = _positive_number(prev_day.get("c")) if isinstance(prev_day, dict) else None
        if isinstance(ticker, str) and ticker and price is not None:
            quotes.append((ticker, price, prev_close))
    return quotes


class MassiveClient(MarketDataProvider):
    """Polls Polygon.io REST API for live market data."""

    def __init__(self, tickers: list[str]):
        self._api_key = os.environ["MASSIVE_API_KEY"]
        self._tickers = list(tickers)
        self._poll_interval = float(os.environ.get("MASSIVE_POLL_INTERVAL", DEFAULT_POLL_INTERVAL))
        self._task: asyncio.Task | None = None
        self._client: httpx.AsyncClient | None = None

    async def start(self) -> None:
        self._client = httpx.AsyncClient(timeout=10.0)
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        if self._client:
            await self._client.aclose()

    def set_tickers(self, tickers: list[str]) -> None:
        """Follow exactly these tickers. New ones get a price at the next poll.

        Polling at once instead could exceed the free tier's rate limit.
        """
        for ticker in set(self._tickers) - set(tickers):
            price_cache.remove(ticker)
        self._tickers = list(tickers)

    async def _run(self) -> None:
        """Poll loop. Nothing that goes wrong in one poll may end it."""
        while True:
            try:
                await self._poll()
            except Exception:
                logger.exception("Massive API poll failed unexpectedly")
            await asyncio.sleep(self._poll_interval)

    async def _poll(self) -> None:
        """Fetch latest prices for all tickers from Polygon.io snapshot endpoint."""
        if not self._tickers:
            return
        tickers_csv = ",".join(self._tickers)
        url = f"{POLYGON_BASE_URL}/v2/snapshot/locale/us/markets/stocks/tickers"
        params = {"tickers": tickers_csv, "apiKey": self._api_key}

        try:
            resp = await self._client.get(url, params=params)
            resp.raise_for_status()
            payload = resp.json()
        except httpx.HTTPStatusError as e:
            # Not the exception itself: its text has the URL, and so the API key.
            logger.error("Massive API poll failed: HTTP %s", e.response.status_code)
            return
        except httpx.HTTPError as e:
            logger.error("Massive API poll failed: %s", type(e).__name__)
            return
        except ValueError:
            logger.error("Massive API poll failed: response is not valid JSON")
            return

        for ticker, price, prev_close in parse_snapshot(payload):
            # The ticker may have been dropped while the request was in flight.
            if ticker in self._tickers:
                price_cache.update(ticker, price, prev_close)
