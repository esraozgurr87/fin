"""Market data models."""

from pydantic import BaseModel, Field


class PriceUpdate(BaseModel):
    """A single price update for a ticker."""

    ticker: str
    price: float
    previous_price: float
    timestamp: str
    direction: str  # "up", "down", or "flat", against previous_price
    change_percent: float  # daily change, against reference_price
    # Session open (simulator) or previous close (Massive). Not sent to clients.
    reference_price: float = Field(exclude=True)
