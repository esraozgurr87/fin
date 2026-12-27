"""Tests for the in-memory price cache."""

from app.market.cache import PriceCache


def test_update_and_get():
    cache = PriceCache()
    cache.update("AAPL", 150.0)
    entry = cache.get("AAPL")
    assert entry is not None
    assert entry.price == 150.0


def test_first_update_sets_previous_price_to_current():
    cache = PriceCache()
    cache.update("AAPL", 150.0)
    entry = cache.get("AAPL")
    assert entry.previous_price == 150.0


def test_subsequent_update_tracks_previous_price():
    cache = PriceCache()
    cache.update("AAPL", 150.0)
    cache.update("AAPL", 155.0)
    entry = cache.get("AAPL")
    assert entry.price == 155.0
    assert entry.previous_price == 150.0


def test_get_nonexistent_returns_none():
    cache = PriceCache()
    assert cache.get("ZZZZZ") is None


def test_get_all_returns_list():
    cache = PriceCache()
    cache.update("AAPL", 150.0)
    all_prices = cache.get_all()
    assert len(all_prices) == 1
    assert all_prices[0].ticker == "AAPL"


def test_update_stores_timestamp():
    cache = PriceCache()
    cache.update("AAPL", 150.0)
    entry = cache.get("AAPL")
    assert entry.timestamp is not None
    assert len(entry.timestamp) > 0


def test_change_percent_is_measured_from_the_reference():
    cache = PriceCache()
    cache.update("AAPL", 101.0, reference_price=100.0)
    entry = cache.update("AAPL", 110.0, reference_price=100.0)
    assert entry.previous_price == 101.0
    assert entry.change_percent == 10.0


def test_reference_defaults_to_first_price_and_is_kept():
    cache = PriceCache()
    assert cache.update("AAPL", 100.0).change_percent == 0.0
    cache.update("AAPL", 104.0)
    assert cache.update("AAPL", 105.0).change_percent == 5.0


def test_direction_agrees_with_published_prices():
    """A move too small to show in the rounded price is flat."""
    cache = PriceCache()
    cache.update("AAPL", 100.004)
    entry = cache.update("AAPL", 100.0049)
    assert entry.price == entry.previous_price
    assert entry.direction == "flat"


def test_remove():
    cache = PriceCache()
    cache.update("AAPL", 100.0)
    cache.remove("AAPL")
    cache.remove("AAPL")  # already gone
    assert cache.get("AAPL") is None
    assert cache.get_all() == []


def test_change_percent_is_never_negative_zero():
    cache = PriceCache()
    entry = cache.update("AAPL", 99.9999, reference_price=100.0)
    assert str(entry.change_percent) == "0.0"
