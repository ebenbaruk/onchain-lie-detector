"""Dune Analytics API provider for indexed blockchain data."""

import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

import pandas as pd
from dune_client.client import DuneClient
from dune_client.query import QueryBase
from dune_client.types import QueryParameter

from liedetector.config import CacheTTL, get_settings
from liedetector.data.cache import CacheManager
from liedetector.data.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)


@dataclass
class DuneQueryResult:
    """Result from a Dune query."""

    data: list[dict]
    columns: list[str]
    row_count: int
    execution_time_ms: int
    query_id: int


class DuneProvider:
    """Provider for Dune Analytics API.

    Free tier: 55 requests/min, 2500 datapoints/result
    """

    # Predefined queries for common operations
    QUERIES = {
        # Get token holders for a contract
        "token_holders": 3521868,  # Example query ID - replace with actual
        # Get wallet transactions
        "wallet_transactions": 3521869,
        # Get protocol users
        "protocol_users": 3521870,
        # Get funding sources
        "funding_sources": 3521871,
    }

    def __init__(self):
        """Initialize Dune provider."""
        self.settings = get_settings()
        self._cache = CacheManager.get_cache("dune")

        if not self.settings.dune_api_key:
            logger.warning("Dune API key not configured - Dune queries will fail")
            self._client = None
        else:
            self._client = DuneClient(self.settings.dune_api_key)

        # Configure rate limiter (55 req/min = ~0.9/sec)
        RateLimiter.configure("dune", 0.9, capacity=10)

    def _execute_query(
        self,
        query_id: int,
        parameters: Optional[list[QueryParameter]] = None,
        ttl: int = CacheTTL.HOUR,
    ) -> DuneQueryResult:
        """Execute a Dune query with caching.

        Args:
            query_id: Dune query ID
            parameters: Query parameters
            ttl: Cache TTL

        Returns:
            Query result
        """
        if self._client is None:
            raise ValueError("Dune API key not configured")

        # Build cache key
        param_str = str(sorted([(p.name, p.value) for p in (parameters or [])]))
        cache_key = f"query:{query_id}:{param_str}"

        cached = self._cache.get(cache_key)
        if cached is not None:
            return DuneQueryResult(**cached)

        # Rate limit
        RateLimiter.acquire("dune")

        query = QueryBase(query_id=query_id, params=parameters)

        start_time = time.time()
        result = self._client.run_query(query)
        execution_time = int((time.time() - start_time) * 1000)

        if result.result is None or result.result.rows is None:
            return DuneQueryResult(
                data=[],
                columns=[],
                row_count=0,
                execution_time_ms=execution_time,
                query_id=query_id,
            )

        rows = result.result.rows
        columns = list(rows[0].keys()) if rows else []

        query_result = DuneQueryResult(
            data=rows,
            columns=columns,
            row_count=len(rows),
            execution_time_ms=execution_time,
            query_id=query_id,
        )

        # Cache the result
        self._cache.set(
            cache_key,
            {
                "data": query_result.data,
                "columns": query_result.columns,
                "row_count": query_result.row_count,
                "execution_time_ms": query_result.execution_time_ms,
                "query_id": query_result.query_id,
            },
            ttl,
        )

        return query_result

    def execute_sql(
        self,
        sql: str,
        ttl: int = CacheTTL.HOUR,
    ) -> DuneQueryResult:
        """Execute raw SQL query.

        Note: This creates a new query each time, which counts against quotas.
        Prefer using predefined query IDs.

        Args:
            sql: SQL query string
            ttl: Cache TTL

        Returns:
            Query result
        """
        if self._client is None:
            raise ValueError("Dune API key not configured")

        cache_key = f"sql:{hash(sql)}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return DuneQueryResult(**cached)

        RateLimiter.acquire("dune")

        start_time = time.time()
        result = self._client.run_sql(sql)
        execution_time = int((time.time() - start_time) * 1000)

        if result.result is None or result.result.rows is None:
            return DuneQueryResult(
                data=[],
                columns=[],
                row_count=0,
                execution_time_ms=execution_time,
                query_id=0,
            )

        rows = result.result.rows
        columns = list(rows[0].keys()) if rows else []

        query_result = DuneQueryResult(
            data=rows,
            columns=columns,
            row_count=len(rows),
            execution_time_ms=execution_time,
            query_id=0,
        )

        self._cache.set(
            cache_key,
            {
                "data": query_result.data,
                "columns": query_result.columns,
                "row_count": query_result.row_count,
                "execution_time_ms": query_result.execution_time_ms,
                "query_id": query_result.query_id,
            },
            ttl,
        )

        return query_result

    def get_token_holders(
        self,
        token_address: str,
        chain: str = "ethereum",
        limit: int = 1000,
    ) -> pd.DataFrame:
        """Get top token holders.

        Args:
            token_address: Token contract address
            chain: Chain name
            limit: Maximum holders to return

        Returns:
            DataFrame with holder addresses and balances
        """
        # Format address for varbinary comparison
        addr_hex = token_address.lower().replace("0x", "")
        sql = f"""
        SELECT
            address,
            balance,
            balance_usd,
            pct_supply
        FROM tokens_{chain}.balances
        WHERE token_address = 0x{addr_hex}
        AND balance > 0
        ORDER BY balance DESC
        LIMIT {limit}
        """

        try:
            result = self.execute_sql(sql, ttl=CacheTTL.HOUR)
            return pd.DataFrame(result.data)
        except Exception as e:
            logger.warning(f"Dune query failed: {e}")
            return pd.DataFrame()

    def get_wallet_first_funding(
        self,
        addresses: list[str],
        chain: str = "ethereum",
    ) -> dict[str, dict]:
        """Get first funding transaction for wallets.

        Used for sybil detection - tracing funding source.

        Args:
            addresses: List of wallet addresses
            chain: Chain name

        Returns:
            Dict mapping address to funding info
        """
        if not addresses:
            return {}

        try:
            # Build address list for SQL (varbinary format)
            addr_list = ",".join([f"0x{a.lower().replace('0x', '')}" for a in addresses[:500]])

            sql = f"""
            WITH first_tx AS (
                SELECT
                    "to" as address,
                    "from" as funder,
                    block_time,
                    value / 1e18 as eth_amount,
                    ROW_NUMBER() OVER (PARTITION BY "to" ORDER BY block_time) as rn
                FROM {chain}.transactions
                WHERE "to" IN ({addr_list})
                AND value > 0
            )
            SELECT address, funder, block_time, eth_amount
            FROM first_tx
            WHERE rn = 1
            """

            result = self.execute_sql(sql, ttl=CacheTTL.DAY)

            funding = {}
            for row in result.data:
                addr = row.get("address", "")
                if hasattr(addr, "hex"):  # varbinary type
                    addr = "0x" + addr.hex()
                funding[addr.lower()] = {
                    "funder": row.get("funder"),
                    "timestamp": row.get("block_time"),
                    "eth_amount": row.get("eth_amount", 0),
                }

            return funding
        except Exception as e:
            logger.warning(f"Dune funding lookup failed: {e}")
            return {}

    def get_protocol_users(
        self,
        contract_addresses: list[str],
        chain: str = "ethereum",
        days: int = 30,
    ) -> pd.DataFrame:
        """Get unique users who interacted with protocol contracts.

        Args:
            contract_addresses: Protocol contract addresses
            chain: Chain name
            days: Lookback period

        Returns:
            DataFrame with user addresses and interaction counts
        """
        try:
            addr_list = ",".join([f"0x{a.lower().replace('0x', '')}" for a in contract_addresses[:20]])

            sql = f"""
            SELECT
                "from" as user_address,
                COUNT(*) as tx_count,
                MIN(block_time) as first_interaction,
                MAX(block_time) as last_interaction
            FROM {chain}.transactions
            WHERE "to" IN ({addr_list})
            AND block_time > NOW() - INTERVAL '{days}' DAY
            GROUP BY "from"
            ORDER BY tx_count DESC
            LIMIT 10000
            """

            result = self.execute_sql(sql, ttl=CacheTTL.HOUR)
            return pd.DataFrame(result.data)
        except Exception as e:
            logger.warning(f"Dune protocol users query failed: {e}")
            return pd.DataFrame()

    def get_wallet_interactions(
        self,
        addresses: list[str],
        chain: str = "ethereum",
        days: int = 90,
    ) -> pd.DataFrame:
        """Get interactions between a set of wallets.

        Used for sybil clustering - finding connected wallets.

        Args:
            addresses: List of wallet addresses
            chain: Chain name
            days: Lookback period

        Returns:
            DataFrame with from/to addresses and transfer amounts
        """
        try:
            addr_list = ",".join([f"0x{a.lower().replace('0x', '')}" for a in addresses[:500]])

            sql = f"""
            SELECT
                "from",
                "to",
                COUNT(*) as tx_count,
                SUM(value / 1e18) as total_eth
            FROM {chain}.transactions
            WHERE ("from" IN ({addr_list}) OR "to" IN ({addr_list}))
            AND block_time > NOW() - INTERVAL '{days}' DAY
            AND value > 0
            GROUP BY "from", "to"
            HAVING COUNT(*) > 1
            ORDER BY tx_count DESC
            LIMIT 5000
            """

            result = self.execute_sql(sql, ttl=CacheTTL.HOUR)
            return pd.DataFrame(result.data)
        except Exception as e:
            logger.warning(f"Dune wallet interactions query failed: {e}")
            return pd.DataFrame()

    def get_deposit_withdrawals(
        self,
        contract_address: str,
        chain: str = "ethereum",
        days: int = 30,
    ) -> pd.DataFrame:
        """Get deposit/withdrawal events for circular TVL detection.

        Args:
            contract_address: Protocol contract address
            chain: Chain name
            days: Lookback period

        Returns:
            DataFrame with deposit/withdrawal events
        """
        # This query assumes common DeFi event signatures
        # Deposit: 0xe1fffcc4... (varies by protocol)
        # Withdraw: 0x884edad9... (varies by protocol)

        try:
            addr_hex = contract_address.lower().replace("0x", "")
            sql = f"""
            SELECT
                tx_hash,
                block_time,
                "from" as user,
                CASE
                    WHEN topic0 IN (
                        0xe1fffcc4923d04b559f4d29a8bfc6cda04eb5b0d3c460751c2402c5c5cc9109c,
                        0xdcbc1c05240f31ff3ad067ef1ee35ce4997762752e3a095284754544f4c709d7
                    ) THEN 'deposit'
                    WHEN topic0 IN (
                        0x884edad9ce6fa2440d8a54cc123490eb96d2768479d49ff9c7366125a9424364,
                        0x7fcf532c15f0a6db0bd6d0e038bea71d30d808c7d98cb3bf7268a95bf5081b65
                    ) THEN 'withdrawal'
                    ELSE 'other'
                END as event_type,
                bytearray_to_uint256(data) / 1e18 as amount
            FROM {chain}.logs
            WHERE contract_address = 0x{addr_hex}
            AND block_time > NOW() - INTERVAL '{days}' DAY
            ORDER BY block_time
            LIMIT 10000
            """

            result = self.execute_sql(sql, ttl=CacheTTL.HOUR)
            return pd.DataFrame(result.data)
        except Exception as e:
            logger.warning(f"Dune deposit/withdrawal query failed: {e}")
            return pd.DataFrame()

    def get_large_transfers(
        self,
        addresses: list[str],
        chain: str = "ethereum",
        min_value_eth: float = 10,
        days: int = 7,
    ) -> pd.DataFrame:
        """Get large value transfers for team wallet monitoring.

        Args:
            addresses: Addresses to monitor
            chain: Chain name
            min_value_eth: Minimum transfer value
            days: Lookback period

        Returns:
            DataFrame with large transfers
        """
        try:
            addr_list = ",".join([f"0x{a.lower().replace('0x', '')}" for a in addresses[:50]])

            sql = f"""
            SELECT
                tx_hash,
                block_time,
                "from",
                "to",
                value / 1e18 as eth_amount
            FROM {chain}.transactions
            WHERE "from" IN ({addr_list})
            AND value / 1e18 >= {min_value_eth}
            AND block_time > NOW() - INTERVAL '{days}' DAY
            ORDER BY value DESC
            LIMIT 500
            """

            result = self.execute_sql(sql, ttl=CacheTTL.HOUR)
            return pd.DataFrame(result.data)
        except Exception as e:
            logger.warning(f"Dune large transfers query failed: {e}")
            return pd.DataFrame()

    def to_dataframe(self, result: DuneQueryResult) -> pd.DataFrame:
        """Convert query result to DataFrame.

        Args:
            result: Dune query result

        Returns:
            Pandas DataFrame
        """
        return pd.DataFrame(result.data, columns=result.columns)
