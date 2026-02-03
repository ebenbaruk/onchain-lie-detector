"""Etherscan API provider for contract data and wallet labels.

V2 Enhancements:
- Retry with exponential backoff for rate limit errors
- UNKNOWN status for API failures (don't penalize)
- Better error handling
"""

import logging
import time
from dataclasses import dataclass
from typing import Any, Optional

import requests

from liedetector.config import CacheTTL, Chain, get_settings
from liedetector.data.cache import CacheManager
from liedetector.data.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)

# Retry configuration
MAX_RETRIES = 3
BASE_BACKOFF_SECONDS = 1.0


@dataclass
class ContractInfo:
    """Contract information from Etherscan."""

    address: str
    name: str
    compiler_version: str
    optimization_used: bool
    runs: int
    source_code: str
    abi: list[dict]
    is_verified: bool
    is_proxy: bool
    implementation_address: Optional[str] = None


@dataclass
class WalletLabel:
    """Wallet label/tag from Etherscan."""

    address: str
    label: str
    name_tag: Optional[str] = None


class EtherscanProvider:
    """Provider for Etherscan/Basescan API.

    Free tier: 100k calls/day, 5 calls/sec
    """

    def __init__(self, chain: Chain = Chain.ETHEREUM):
        """Initialize Etherscan provider.

        Args:
            chain: Target blockchain
        """
        self.chain = chain
        self.settings = get_settings()
        self._cache = CacheManager.get_cache(f"etherscan_{chain.value}")
        self._session = requests.Session()

        self._base_url = self.settings.get_etherscan_base_url(chain)
        self._api_key = self.settings.get_etherscan_api_key(chain)

        # Configure rate limiter
        RateLimiter.configure("etherscan", self.settings.rate_limit_etherscan)

        if not self._api_key:
            logger.warning(f"Etherscan API key not configured for {chain}")

    def _request(
        self,
        module: str,
        action: str,
        params: Optional[dict] = None,
        ttl: int = CacheTTL.HOUR,
        retry_count: int = 0,
    ) -> Any:
        """Make a cached request to Etherscan API with retry logic.

        Args:
            module: API module (contract, account, etc.)
            action: API action
            params: Additional parameters
            ttl: Cache TTL
            retry_count: Current retry attempt

        Returns:
            API response result
        """
        params = params or {}
        params.update({
            "module": module,
            "action": action,
            "apikey": self._api_key,
        })

        cache_key = f"{module}:{action}:{str(sorted(params.items()))}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        RateLimiter.acquire("etherscan")

        try:
            response = self._session.get(self._base_url, params=params, timeout=30)
            response.raise_for_status()
            data = response.json()

            if data.get("status") == "0":
                error_msg = data.get("message", "Unknown error")
                result_msg = data.get("result", "")

                # V2: Handle rate limit with retry
                if "rate limit" in error_msg.lower() or "rate limit" in str(result_msg).lower():
                    if retry_count < MAX_RETRIES:
                        backoff = BASE_BACKOFF_SECONDS * (2 ** retry_count)
                        logger.warning(f"Etherscan rate limit hit, retrying in {backoff}s...")
                        time.sleep(backoff)
                        return self._request(module, action, params, ttl, retry_count + 1)
                    logger.warning("Etherscan rate limit exceeded after retries")
                    raise RateLimitError(error_msg)

                if "no" in error_msg.lower() and "found" in error_msg.lower():
                    # Not an error, just no data
                    return None
                if "invalid" in error_msg.lower() and "address" in error_msg.lower():
                    # Invalid address - not an error
                    return None

                logger.warning(f"Etherscan API error: {error_msg}")
                return None

            result = data.get("result")
            if result is not None:
                self._cache.set(cache_key, result, ttl)
            return result

        except requests.Timeout:
            # V2: Retry on timeout
            if retry_count < MAX_RETRIES:
                backoff = BASE_BACKOFF_SECONDS * (2 ** retry_count)
                logger.warning(f"Etherscan timeout, retrying in {backoff}s...")
                time.sleep(backoff)
                return self._request(module, action, params, ttl, retry_count + 1)
            logger.error("Etherscan request timed out after retries")
            raise

        except requests.RequestException as e:
            # V2: Retry on connection errors
            if retry_count < MAX_RETRIES and "connection" in str(e).lower():
                backoff = BASE_BACKOFF_SECONDS * (2 ** retry_count)
                logger.warning(f"Etherscan connection error, retrying in {backoff}s...")
                time.sleep(backoff)
                return self._request(module, action, params, ttl, retry_count + 1)
            logger.error(f"Etherscan request failed: {e}")
            raise

    def get_contract_abi(self, address: str) -> Optional[list[dict]]:
        """Get verified contract ABI.

        Args:
            address: Contract address

        Returns:
            ABI as list of dicts, or None if not verified
        """
        import json

        result = self._request(
            "contract",
            "getabi",
            {"address": address},
            ttl=None,  # ABIs never change
        )

        if result and result != "Contract source code not verified":
            try:
                return json.loads(result)
            except json.JSONDecodeError:
                logger.warning(f"Invalid ABI JSON for {address}")
        return None

    def get_contract_source(self, address: str) -> Optional[ContractInfo]:
        """Get verified contract source code and metadata.

        Args:
            address: Contract address

        Returns:
            ContractInfo or None if not verified
        """
        import json

        result = self._request(
            "contract",
            "getsourcecode",
            {"address": address},
            ttl=None,
        )

        if not result or not isinstance(result, list) or len(result) == 0:
            return None

        data = result[0]

        # Check if verified
        if not data.get("SourceCode"):
            return ContractInfo(
                address=address,
                name="",
                compiler_version="",
                optimization_used=False,
                runs=0,
                source_code="",
                abi=[],
                is_verified=False,
                is_proxy=False,
            )

        # Parse ABI
        abi = []
        try:
            abi = json.loads(data.get("ABI", "[]"))
        except json.JSONDecodeError:
            pass

        # Check if proxy
        is_proxy = bool(data.get("Implementation"))
        impl_address = data.get("Implementation") if is_proxy else None

        return ContractInfo(
            address=address,
            name=data.get("ContractName", ""),
            compiler_version=data.get("CompilerVersion", ""),
            optimization_used=data.get("OptimizationUsed") == "1",
            runs=int(data.get("Runs", 0)),
            source_code=data.get("SourceCode", ""),
            abi=abi,
            is_verified=True,
            is_proxy=is_proxy,
            implementation_address=impl_address,
        )

    def get_transactions(
        self,
        address: str,
        start_block: int = 0,
        end_block: int = 99999999,
        page: int = 1,
        offset: int = 100,
        sort: str = "desc",
    ) -> list[dict]:
        """Get transactions for an address.

        Args:
            address: Wallet or contract address
            start_block: Starting block
            end_block: Ending block
            page: Page number
            offset: Results per page (max 10000)
            sort: Sort order (asc/desc)

        Returns:
            List of transaction dicts
        """
        result = self._request(
            "account",
            "txlist",
            {
                "address": address,
                "startblock": start_block,
                "endblock": end_block,
                "page": page,
                "offset": min(offset, 10000),
                "sort": sort,
            },
            ttl=CacheTTL.HOUR,
        )

        return result if isinstance(result, list) else []

    def get_internal_transactions(
        self,
        address: str,
        start_block: int = 0,
        end_block: int = 99999999,
        page: int = 1,
        offset: int = 100,
    ) -> list[dict]:
        """Get internal transactions for an address.

        Args:
            address: Address to query
            start_block: Starting block
            end_block: Ending block
            page: Page number
            offset: Results per page

        Returns:
            List of internal transaction dicts
        """
        result = self._request(
            "account",
            "txlistinternal",
            {
                "address": address,
                "startblock": start_block,
                "endblock": end_block,
                "page": page,
                "offset": min(offset, 10000),
            },
            ttl=CacheTTL.HOUR,
        )

        return result if isinstance(result, list) else []

    def get_token_transfers(
        self,
        address: str,
        contract_address: Optional[str] = None,
        page: int = 1,
        offset: int = 100,
    ) -> list[dict]:
        """Get ERC20 token transfers for an address.

        Args:
            address: Wallet address
            contract_address: Optional token contract filter
            page: Page number
            offset: Results per page

        Returns:
            List of token transfer dicts
        """
        params = {
            "address": address,
            "page": page,
            "offset": min(offset, 10000),
        }
        if contract_address:
            params["contractaddress"] = contract_address

        result = self._request(
            "account",
            "tokentx",
            params,
            ttl=CacheTTL.HOUR,
        )

        return result if isinstance(result, list) else []

    def get_eth_balance(self, address: str) -> int:
        """Get ETH balance for an address.

        Args:
            address: Wallet address

        Returns:
            Balance in wei
        """
        result = self._request(
            "account",
            "balance",
            {"address": address, "tag": "latest"},
            ttl=CacheTTL.FIVE_MIN,
        )

        return int(result) if result else 0

    def get_eth_balance_multi(self, addresses: list[str]) -> dict[str, int]:
        """Get ETH balances for multiple addresses.

        Args:
            addresses: List of addresses (max 20)

        Returns:
            Dict mapping address to balance in wei
        """
        if not addresses:
            return {}

        # API limit is 20 addresses per call
        addresses = addresses[:20]
        address_str = ",".join(addresses)

        result = self._request(
            "account",
            "balancemulti",
            {"address": address_str, "tag": "latest"},
            ttl=CacheTTL.FIVE_MIN,
        )

        if not result or not isinstance(result, list):
            return {}

        return {
            item["account"].lower(): int(item["balance"])
            for item in result
        }

    def get_token_balance(
        self,
        address: str,
        contract_address: str,
    ) -> int:
        """Get token balance for an address.

        Args:
            address: Wallet address
            contract_address: Token contract address

        Returns:
            Token balance (raw, not adjusted for decimals)
        """
        result = self._request(
            "account",
            "tokenbalance",
            {
                "address": address,
                "contractaddress": contract_address,
                "tag": "latest",
            },
            ttl=CacheTTL.FIVE_MIN,
        )

        return int(result) if result else 0

    def get_contract_creation_info(self, addresses: list[str]) -> dict[str, dict]:
        """Get contract creation info (deployer, tx hash).

        Args:
            addresses: List of contract addresses (max 5)

        Returns:
            Dict mapping address to creation info
        """
        if not addresses:
            return {}

        addresses = addresses[:5]
        address_str = ",".join(addresses)

        result = self._request(
            "contract",
            "getcontractcreation",
            {"contractaddresses": address_str},
            ttl=None,  # Immutable
        )

        if not result or not isinstance(result, list):
            return {}

        return {
            item["contractAddress"].lower(): {
                "creator": item.get("contractCreator"),
                "tx_hash": item.get("txHash"),
            }
            for item in result
        }

    def get_logs(
        self,
        address: str,
        from_block: int,
        to_block: int,
        topic0: Optional[str] = None,
    ) -> list[dict]:
        """Get event logs for a contract.

        Args:
            address: Contract address
            from_block: Start block
            to_block: End block
            topic0: Event signature filter

        Returns:
            List of log entries
        """
        params = {
            "address": address,
            "fromBlock": from_block,
            "toBlock": to_block,
        }
        if topic0:
            params["topic0"] = topic0

        result = self._request(
            "logs",
            "getLogs",
            params,
            ttl=CacheTTL.HOUR,
        )

        return result if isinstance(result, list) else []

    def is_contract_verified(self, address: str) -> bool:
        """Check if a contract is verified.

        Args:
            address: Contract address

        Returns:
            True if verified
        """
        info = self.get_contract_source(address)
        return info is not None and info.is_verified

    def get_wallet_labels(self, addresses: list[str]) -> dict[str, WalletLabel]:
        """Get known labels for addresses.

        Note: This endpoint may not be available on all Etherscan tiers.

        Args:
            addresses: List of addresses

        Returns:
            Dict mapping address to label info
        """
        # Etherscan doesn't have a direct API for labels
        # We can infer some from contract names
        labels = {}

        for addr in addresses[:10]:  # Limit to avoid rate limits
            info = self.get_contract_source(addr)
            if info and info.name:
                labels[addr.lower()] = WalletLabel(
                    address=addr,
                    label=info.name,
                    name_tag=info.name,
                )

        return labels


class RateLimitError(Exception):
    """Raised when API rate limit is hit."""

    pass
