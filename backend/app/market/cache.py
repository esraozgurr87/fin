"""Shared in-memory price cache."""

import asyncio
from datetime import datetime, timezone

from app.market.models import PriceUpdate


class PriceCache:
    """Thread-safe in-memory cache of latest prices per ticker."""

    def __init__(self):
        self._prices: dict[str, PriceUpdate] = {}
        self._event = asyncio.Event()

    def update(
        self, ticker: str, price: float, reference_price: float | None = None
    ) -> PriceUpdate:
        """Update price for a ticker and return the PriceUpdate.

        The daily change is measured against reference_price. Without one, the
        ticker keeps the reference it had, or starts from this first price.
        """
        prev = self._prices.get(ticker)
        if reference_price is None:
            reference_price = prev.reference_price if prev else price
        change_percent = (price - reference_price) / reference_price * 100

        # Compare prices as published, so direction always agrees with them.
        price = round(price, 2)
        previous_price = prev.price if prev else price

        if price > previous_price:
            direction = "up"
        elif price < previous_price:
            direction = "down"
        else:
            direction = "flat"

        update = PriceUpdate(
            ticker=ticker,
            price=price,
            previous_price=previous_price,
            timestamp=datetime.now(timezone.utc).isoformat(),
            direction=direction,
            change_percent=round(change_percent, 2) + 0.0,  # + 0.0 turns -0.0 into 0.0
            reference_price=reference_price,
        )
        self._prices[ticker] = update
        self._event.set()
        self._event.clear()
        return update

    def remove(self, ticker: str) -> None:
        """Forget a ticker. Does nothing if it is not cached."""
        self._prices.pop(ticker, None)

    def get_all(self) -> list[PriceUpdate]:
        """Return latest prices for all tickers."""
        return list(self._prices.values())

    def get(self, ticker: str) -> PriceUpdate | None:
        """Return latest price for a single ticker."""
        return self._prices.get(ticker)

    async def wait_for_update(self, timeout: float = 1.0) -> bool:
        """Wait for any price update. Returns True if update received."""
        try:
            await asyncio.wait_for(self._event.wait(), timeout=timeout)
            return True
        except asyncio.TimeoutError:
            return False


# Singleton cache instance
price_cache = PriceCache()
