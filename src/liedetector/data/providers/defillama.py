"""DefiLlama API provider for TVL and protocol data."""

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Optional

import requests

from liedetector.config import CacheTTL
from liedetector.data.cache import CacheManager

logger = logging.getLogger(__name__)

BASE_URL = "https://api.llama.fi"
COINS_URL = "https://coins.llama.fi"


@dataclass
class ProtocolTVL:
    """Protocol TVL data."""

    name: str
    slug: str
    tvl: float
    tvl_usd: float
    chain_tvls: dict[str, float]
    tokens: list[dict]
    change_1d: Optional[float] = None
    change_7d: Optional[float] = None
    change_1m: Optional[float] = None


@dataclass
class HistoricalTVL:
    """Historical TVL data point."""

    timestamp: int
    date: datetime
    tvl: float


class DefiLlamaProvider:
    """Provider for DefiLlama API data.

    DefiLlama is free and requires no API key.
    https://defillama.com/docs/api
    """

    def __init__(self):
        """Initialize the DefiLlama provider."""
        self._cache = CacheManager.get_cache("defillama")
        self._session = requests.Session()
        self._session.headers.update({
            "Accept": "application/json",
            "User-Agent": "LieDetector/0.1.0",
        })

    def _request(
        self,
        endpoint: str,
        base_url: str = BASE_URL,
        params: Optional[dict] = None,
        ttl: int = CacheTTL.FIVE_MIN,
    ) -> Any:
        """Make a cached request to DefiLlama API.

        Args:
            endpoint: API endpoint
            base_url: Base URL to use
            params: Query parameters
            ttl: Cache TTL in seconds

        Returns:
            JSON response data
        """
        cache_key = f"{endpoint}:{str(params or {})}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        url = f"{base_url}{endpoint}"
        try:
            response = self._session.get(url, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()
            self._cache.set(cache_key, data, ttl)
            return data
        except requests.RequestException as e:
            logger.error(f"DefiLlama API error: {e}")
            raise

    def get_protocols(self) -> list[dict]:
        """Get list of all protocols.

        Returns:
            List of protocol info dicts
        """
        return self._request("/protocols", ttl=CacheTTL.HOUR)

    def get_protocol(self, slug: str) -> dict:
        """Get detailed protocol information.

        Args:
            slug: Protocol slug (e.g., "aave", "uniswap")

        Returns:
            Protocol details including TVL breakdown
        """
        return self._request(f"/protocol/{slug}", ttl=CacheTTL.FIVE_MIN)

    def get_protocol_tvl(self, slug: str) -> ProtocolTVL:
        """Get structured TVL data for a protocol.

        Args:
            slug: Protocol slug

        Returns:
            ProtocolTVL dataclass
        """
        data = self.get_protocol(slug)

        chain_tvls = {}
        if "chainTvls" in data:
            for chain, chain_data in data["chainTvls"].items():
                if isinstance(chain_data, dict) and "tvl" in chain_data:
                    # Get latest TVL from the array
                    tvl_history = chain_data.get("tvl", [])
                    if tvl_history:
                        chain_tvls[chain] = tvl_history[-1].get("totalLiquidityUSD", 0)
                elif isinstance(chain_data, (int, float)):
                    chain_tvls[chain] = chain_data

        # Get token breakdown if available
        tokens = []
        if "tokens" in data:
            tokens = data["tokens"]
        elif "tokensInUsd" in data:
            tokens = data["tokensInUsd"]

        # Extract current TVL (might be list of historical values or a number)
        tvl_data = data.get("tvl", 0)
        if isinstance(tvl_data, list) and tvl_data:
            current_tvl = tvl_data[-1].get("totalLiquidityUSD", 0)
        elif isinstance(tvl_data, (int, float)):
            current_tvl = tvl_data
        else:
            current_tvl = 0

        return ProtocolTVL(
            name=data.get("name", slug),
            slug=slug,
            tvl=current_tvl,
            tvl_usd=current_tvl,
            chain_tvls=chain_tvls,
            tokens=tokens,
            change_1d=data.get("change_1d"),
            change_7d=data.get("change_7d"),
            change_1m=data.get("change_1m"),
        )

    def get_tvl_history(self, slug: str) -> list[HistoricalTVL]:
        """Get historical TVL for a protocol.

        Args:
            slug: Protocol slug

        Returns:
            List of historical TVL points
        """
        data = self.get_protocol(slug)
        history = []

        if "tvl" in data and isinstance(data["tvl"], list):
            for point in data["tvl"]:
                history.append(
                    HistoricalTVL(
                        timestamp=point["date"],
                        date=datetime.fromtimestamp(point["date"]),
                        tvl=point.get("totalLiquidityUSD", 0),
                    )
                )

        return history

    def get_chain_tvl(self, chain: str) -> float:
        """Get total TVL for a chain.

        Args:
            chain: Chain name (e.g., "Ethereum", "Base")

        Returns:
            Total TVL in USD
        """
        data = self._request(f"/v2/chains", ttl=CacheTTL.FIVE_MIN)
        for chain_data in data:
            if chain_data.get("name", "").lower() == chain.lower():
                return chain_data.get("tvl", 0)
        return 0

    def get_protocol_contracts(self, slug: str) -> dict[str, list[str]]:
        """Get contract addresses for a protocol.

        Args:
            slug: Protocol slug

        Returns:
            Dict mapping chain to list of contract addresses
        """
        data = self.get_protocol(slug)
        contracts = {}

        # Try different fields where addresses might be stored
        for field in ["address", "addresses", "gecko_id"]:
            if field in data:
                addr_data = data[field]
                if isinstance(addr_data, str):
                    contracts["unknown"] = [addr_data]
                elif isinstance(addr_data, dict):
                    for chain, addrs in addr_data.items():
                        if isinstance(addrs, str):
                            contracts[chain] = [addrs]
                        elif isinstance(addrs, list):
                            contracts[chain] = addrs

        return contracts

    def search_protocol(self, query: str) -> list[dict]:
        """Search for protocols by name.

        Args:
            query: Search query

        Returns:
            List of matching protocols
        """
        protocols = self.get_protocols()
        query_lower = query.lower()

        matches = []
        for protocol in protocols:
            name = protocol.get("name", "").lower()
            slug = protocol.get("slug", "").lower()

            if query_lower in name or query_lower in slug:
                matches.append(protocol)

        return sorted(matches, key=lambda p: p.get("tvl") or 0, reverse=True)

    def get_token_prices(self, tokens: list[str]) -> dict[str, float]:
        """Get current prices for tokens.

        Args:
            tokens: List of token identifiers (e.g., "ethereum:0x...")

        Returns:
            Dict mapping token to price in USD
        """
        if not tokens:
            return {}

        # Batch tokens (API limit)
        batch_size = 100
        prices = {}

        for i in range(0, len(tokens), batch_size):
            batch = tokens[i : i + batch_size]
            coins_param = ",".join(batch)

            data = self._request(
                f"/prices/current/{coins_param}",
                base_url=COINS_URL,
                ttl=CacheTTL.FIVE_MIN,
            )

            if "coins" in data:
                for token_id, token_data in data["coins"].items():
                    prices[token_id] = token_data.get("price", 0)

        return prices

    def get_stablecoins(self) -> list[dict]:
        """Get list of all stablecoins.

        Returns:
            List of stablecoin info
        """
        return self._request("/stablecoins", ttl=CacheTTL.HOUR)

    def get_yields(self, protocol: Optional[str] = None) -> list[dict]:
        """Get yield/APY data.

        Args:
            protocol: Optional protocol filter

        Returns:
            List of yield pools
        """
        data = self._request("/pools", ttl=CacheTTL.FIVE_MIN)

        if protocol:
            return [p for p in data.get("data", []) if p.get("project") == protocol]
        return data.get("data", [])
