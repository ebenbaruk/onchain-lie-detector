"""Pytest configuration and fixtures."""

import os
from pathlib import Path
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from liedetector.config import Chain
from liedetector.resolver import ProtocolInfo


@pytest.fixture
def temp_cache_dir(tmp_path):
    """Create a temporary cache directory."""
    cache_dir = tmp_path / "cache"
    cache_dir.mkdir()
    return cache_dir


@pytest.fixture
def mock_settings(temp_cache_dir):
    """Mock settings with test values."""
    with patch("liedetector.config.get_settings") as mock:
        settings = MagicMock()
        settings.alchemy_api_key = "test_key"
        settings.dune_api_key = "test_dune_key"
        settings.etherscan_api_key = "test_etherscan_key"
        settings.cache_dir = temp_cache_dir
        settings.cache_size_limit_gb = 1
        settings.rate_limit_etherscan = 5
        settings.rate_limit_dune = 55
        settings.rate_limit_rpc = 50
        settings.tvl_concentration_critical = 0.70
        settings.tvl_concentration_warning = 0.50
        settings.gini_penalty_threshold = 0.80
        settings.sybil_cluster_threshold = 10
        settings.sybil_time_window_hours = 48
        settings.get_rpc_endpoints = MagicMock(return_value=["https://eth.llamarpc.com"])
        settings.get_etherscan_base_url = MagicMock(return_value="https://api.etherscan.io/api")
        settings.get_etherscan_api_key = MagicMock(return_value="test_key")
        mock.return_value = settings
        yield settings


@pytest.fixture
def sample_protocol_info():
    """Sample protocol info for testing."""
    return ProtocolInfo(
        name="Test Protocol",
        slug="test-protocol",
        chain=Chain.ETHEREUM,
        category="Lending",
        description="A test protocol",
        website="https://test.protocol",
        twitter="testprotocol",
        contracts={
            "ethereum": [
                "0x7fc66500c84a76ad7e9c93437bfc5ac33e2ddae9",
                "0x398ec7346dcd622edc5ae82352f02be94c62d119",
            ]
        },
        tvl=1_000_000_000,
        tvl_by_chain={"ethereum": 800_000_000, "polygon": 200_000_000},
        tokens=[],
    )


@pytest.fixture
def sample_holders_df():
    """Sample holder data for testing."""
    return pd.DataFrame({
        "address": [f"0x{i:040x}" for i in range(100)],
        "balance": [1000000 - i * 5000 for i in range(100)],  # Descending balances
    })


@pytest.fixture
def sample_transactions_df():
    """Sample transaction data for testing."""
    return pd.DataFrame({
        "tx_hash": [f"0x{i:064x}" for i in range(50)],
        "from": [f"0x{i % 10:040x}" for i in range(50)],
        "to": [f"0x{(i + 1) % 10:040x}" for i in range(50)],
        "value": [i * 1e18 for i in range(50)],
        "block_time": pd.date_range("2026-01-01", periods=50, freq="h"),
    })


@pytest.fixture
def sample_users_df():
    """Sample user data for testing."""
    return pd.DataFrame({
        "user_address": [f"0x{i:040x}" for i in range(200)],
        "tx_count": [max(1, 10 - i // 20) for i in range(200)],
        "first_interaction": pd.date_range("2026-01-01", periods=200, freq="h"),
    })


@pytest.fixture
def mock_defillama_response():
    """Mock DefiLlama API response."""
    return {
        "name": "Test Protocol",
        "slug": "test-protocol",
        "tvl": 1_000_000_000,
        "category": "Lending",
        "chains": ["Ethereum", "Polygon"],
        "chainTvls": {
            "Ethereum": {"tvl": [{"date": 1704067200, "totalLiquidityUSD": 800000000}]},
            "Polygon": {"tvl": [{"date": 1704067200, "totalLiquidityUSD": 200000000}]},
        },
        "change_1d": 2.5,
        "change_7d": 10.0,
        "address": {
            "ethereum": "0x7fc66500c84a76ad7e9c93437bfc5ac33e2ddae9",
        },
    }


@pytest.fixture
def mock_etherscan_contract_response():
    """Mock Etherscan contract source response."""
    return [{
        "SourceCode": "contract Test {}",
        "ContractName": "TestContract",
        "CompilerVersion": "v0.8.19",
        "OptimizationUsed": "1",
        "Runs": "200",
        "ABI": "[]",
    }]
