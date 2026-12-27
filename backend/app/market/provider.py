"""Environment-driven market data provider selection."""

import os

from app.market.interface import MarketDataProvider


def create_provider(tickers: list[str]) -> MarketDataProvider:
    """Create the appropriate provider based on environment, following these tickers."""
    api_key = os.environ.get("MASSIVE_API_KEY", "").strip()

    if api_key:
        from app.market.massive import MassiveClient

        return MassiveClient(tickers)

    from app.market.simulator import Simulator

    return Simulator(tickers)
