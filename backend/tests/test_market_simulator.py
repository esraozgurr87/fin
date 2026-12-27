"""Tests for the GBM market data simulator."""

import math

import numpy as np
import pytest

from app.market.cache import price_cache
from app.market.simulator import (
    TICKER_CONFIG,
    TECH_TICKERS,
    FINANCE_TICKERS,
    _build_correlation_matrix,
    _ticker_config,
    Simulator,
)


def test_ticker_config_has_required_fields():
    for ticker, cfg in TICKER_CONFIG.items():
        assert "seed" in cfg, f"{ticker} missing seed"
        assert "drift" in cfg, f"{ticker} missing drift"
        assert "vol" in cfg, f"{ticker} missing vol"
        assert cfg["seed"] > 0, f"{ticker} seed must be positive"
        assert cfg["vol"] > 0, f"{ticker} volatility must be positive"


def test_correlation_matrix_is_symmetric():
    tickers = list(TICKER_CONFIG.keys())
    corr = _build_correlation_matrix(tickers)
    np.testing.assert_array_almost_equal(corr, corr.T)


def test_correlation_matrix_has_ones_on_diagonal():
    tickers = list(TICKER_CONFIG.keys())
    corr = _build_correlation_matrix(tickers)
    np.testing.assert_array_almost_equal(np.diag(corr), np.ones(len(tickers)))


def test_correlation_matrix_tech_cluster():
    tickers = list(TICKER_CONFIG.keys())
    corr = _build_correlation_matrix(tickers)
    # Find two tech tickers
    i = tickers.index("AAPL")
    j = tickers.index("GOOGL")
    assert corr[i, j] == 0.6


def test_correlation_matrix_finance_cluster():
    tickers = list(TICKER_CONFIG.keys())
    corr = _build_correlation_matrix(tickers)
    i = tickers.index("JPM")
    j = tickers.index("V")
    assert corr[i, j] == 0.5


def test_correlation_matrix_cross_sector():
    tickers = list(TICKER_CONFIG.keys())
    corr = _build_correlation_matrix(tickers)
    i = tickers.index("AAPL")
    j = tickers.index("JPM")
    assert corr[i, j] == 0.2


def test_correlation_matrix_is_positive_definite():
    """A valid correlation matrix must be positive definite for Cholesky."""
    tickers = list(TICKER_CONFIG.keys())
    corr = _build_correlation_matrix(tickers)
    # Cholesky will raise if not positive definite
    np.linalg.cholesky(corr)


def test_simulator_initializes_with_seed_prices():
    sim = Simulator()
    for ticker, cfg in TICKER_CONFIG.items():
        assert sim._prices[ticker] == cfg["seed"]


def test_simulator_step_produces_valid_prices():
    sim = Simulator()
    sim._step()
    for ticker in TICKER_CONFIG:
        assert sim._prices[ticker] >= 0.01, f"{ticker} price below floor"


def test_simulator_step_changes_prices():
    """After stepping, at least some prices should have changed."""
    sim = Simulator()
    before = dict(sim._prices)
    sim._step()
    changed = sum(1 for t in TICKER_CONFIG if sim._prices[t] != before[t])
    assert changed > 0, "No prices changed after step"


def test_simulator_price_floor():
    """Prices should never go below 0.01."""
    sim = Simulator()
    # Force very low prices
    for ticker in sim._prices:
        sim._prices[ticker] = 0.02
    sim._step()
    for ticker in sim._prices:
        assert sim._prices[ticker] >= 0.01


@pytest.fixture
def clean_cache():
    price_cache._prices.clear()
    yield price_cache
    price_cache._prices.clear()


def test_unknown_ticker_gets_plausible_stable_parameters():
    cfg = _ticker_config("SNAP")
    assert 20 <= cfg["seed"] <= 400
    assert 0 < cfg["drift"] < 0.2
    assert 0.1 < cfg["vol"] < 0.6
    assert _ticker_config("SNAP") == cfg
    assert _ticker_config("PYPL") != cfg


def test_correlation_matrix_with_unknown_tickers():
    tickers = [*TICKER_CONFIG, "SNAP", "PYPL"]
    corr = _build_correlation_matrix(tickers)
    assert corr[tickers.index("SNAP"), tickers.index("AAPL")] == 0.2
    np.linalg.cholesky(corr)


def test_added_ticker_is_priced_immediately_and_then_moves(clean_cache):
    sim = Simulator(["AAPL"])
    sim.set_tickers(["AAPL", "SNAP"])
    first = clean_cache.get("SNAP")
    assert first.price == _ticker_config("SNAP")["seed"]
    assert first.change_percent == 0.0

    before = sim._prices["SNAP"]
    sim._step()
    assert sim._prices["SNAP"] != before


def test_dropped_ticker_leaves_the_cache_and_resumes_when_added_again(clean_cache):
    sim = Simulator(["AAPL", "SNAP"])
    sim._prices["SNAP"] = _ticker_config("SNAP")["seed"] * 1.1
    sim.set_tickers(["AAPL"])
    sim._step()
    assert clean_cache.get("SNAP") is None

    sim.set_tickers(["AAPL", "SNAP"])
    assert clean_cache.get("SNAP").change_percent == pytest.approx(10.0, abs=0.01)


def test_daily_change_is_measured_from_the_session_open(clean_cache):
    sim = Simulator(["AAPL"])
    for _ in range(50):
        sim._step()
    update = clean_cache.get("AAPL")
    expected = (sim._prices["AAPL"] / TICKER_CONFIG["AAPL"]["seed"] - 1) * 100
    assert update.change_percent == pytest.approx(expected, abs=0.01)


def test_simulator_can_follow_no_tickers(clean_cache):
    sim = Simulator([])
    sim._step()
    sim.set_tickers(["AAPL"])
    sim.set_tickers([])
    sim._step()
    assert clean_cache.get_all() == []
