"""Multi-endpoint RPC provider with fallback support."""

import logging
from typing import Any, Optional

from web3 import Web3
from web3.exceptions import Web3Exception

# Handle different web3.py versions
try:
    from web3.middleware import ExtraDataToPOAMiddleware as geth_poa_middleware
except ImportError:
    try:
        from web3.middleware import geth_poa_middleware
    except ImportError:
        geth_poa_middleware = None

from liedetector.config import Chain, get_settings
from liedetector.data.cache import CacheManager
from liedetector.data.rate_limiter import RateLimiter

logger = logging.getLogger(__name__)


class RPCProvider:
    """RPC provider with automatic fallback and caching."""

    def __init__(self, chain: Chain = Chain.ETHEREUM):
        """Initialize RPC provider for a specific chain.

        Args:
            chain: Target blockchain network
        """
        self.chain = chain
        self.settings = get_settings()
        self._endpoints = self.settings.get_rpc_endpoints(chain)
        self._current_endpoint_idx = 0
        self._web3: Optional[Web3] = None
        self._cache = CacheManager.get_cache("rpc")

        # Configure rate limiter
        RateLimiter.configure("rpc", self.settings.rate_limit_rpc)

        if not self._endpoints:
            raise ValueError(f"No RPC endpoints configured for {chain}")

        self._connect()

    def _connect(self) -> None:
        """Connect to the current endpoint."""
        endpoint = self._endpoints[self._current_endpoint_idx]
        logger.info(f"Connecting to RPC endpoint: {endpoint[:50]}...")

        self._web3 = Web3(Web3.HTTPProvider(endpoint))

        # Add PoA middleware for chains like Base
        if self.chain == Chain.BASE and geth_poa_middleware is not None:
            self._web3.middleware_onion.inject(geth_poa_middleware, layer=0)

        if not self._web3.is_connected():
            logger.warning(f"Failed to connect to {endpoint}")
            self._failover()

    def _failover(self) -> None:
        """Switch to next available endpoint."""
        original_idx = self._current_endpoint_idx

        while True:
            self._current_endpoint_idx = (self._current_endpoint_idx + 1) % len(self._endpoints)

            if self._current_endpoint_idx == original_idx:
                raise ConnectionError(f"All RPC endpoints failed for {self.chain}")

            endpoint = self._endpoints[self._current_endpoint_idx]
            logger.info(f"Failing over to: {endpoint[:50]}...")

            self._web3 = Web3(Web3.HTTPProvider(endpoint))
            if self.chain == Chain.BASE and geth_poa_middleware is not None:
                self._web3.middleware_onion.inject(geth_poa_middleware, layer=0)

            if self._web3.is_connected():
                logger.info("Failover successful")
                return

    def _execute_with_retry(self, func: callable, *args, **kwargs) -> Any:
        """Execute a function with automatic retry and failover.

        Args:
            func: Function to execute
            *args: Positional arguments
            **kwargs: Keyword arguments

        Returns:
            Function result
        """
        RateLimiter.acquire("rpc")

        max_retries = len(self._endpoints)
        last_error = None

        for attempt in range(max_retries):
            try:
                return func(*args, **kwargs)
            except Web3Exception as e:
                last_error = e
                logger.warning(f"RPC call failed (attempt {attempt + 1}): {e}")
                self._failover()

        raise last_error or ConnectionError("RPC call failed after all retries")

    @property
    def web3(self) -> Web3:
        """Get the Web3 instance."""
        if self._web3 is None or not self._web3.is_connected():
            self._connect()
        return self._web3

    def get_block_number(self) -> int:
        """Get the current block number."""
        return self._execute_with_retry(lambda: self.web3.eth.block_number)

    def get_balance(self, address: str) -> int:
        """Get ETH balance for an address.

        Args:
            address: Ethereum address

        Returns:
            Balance in wei
        """
        address = Web3.to_checksum_address(address)
        return self._execute_with_retry(lambda: self.web3.eth.get_balance(address))

    def get_code(self, address: str) -> bytes:
        """Get contract bytecode.

        Args:
            address: Contract address

        Returns:
            Contract bytecode
        """
        cache_key = f"code:{self.chain.value}:{address.lower()}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return bytes.fromhex(cached)

        address = Web3.to_checksum_address(address)
        code = self._execute_with_retry(lambda: self.web3.eth.get_code(address))

        # Cache forever (contract code is immutable)
        self._cache.set(cache_key, code.hex(), ttl=None)
        return code

    def is_contract(self, address: str) -> bool:
        """Check if an address is a contract.

        Args:
            address: Address to check

        Returns:
            True if contract, False if EOA
        """
        code = self.get_code(address)
        return len(code) > 0

    def get_transaction(self, tx_hash: str) -> Optional[dict]:
        """Get transaction by hash.

        Args:
            tx_hash: Transaction hash

        Returns:
            Transaction dict or None
        """
        cache_key = f"tx:{self.chain.value}:{tx_hash.lower()}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        try:
            tx = self._execute_with_retry(
                lambda: self.web3.eth.get_transaction(tx_hash)
            )
            if tx:
                tx_dict = dict(tx)
                # Convert bytes and AttributeDict to serializable types
                tx_dict = self._serialize_tx(tx_dict)
                self._cache.set(cache_key, tx_dict, ttl=7 * 24 * 60 * 60)  # 7 days
                return tx_dict
        except Exception as e:
            logger.warning(f"Failed to get transaction {tx_hash}: {e}")

        return None

    def get_transaction_receipt(self, tx_hash: str) -> Optional[dict]:
        """Get transaction receipt.

        Args:
            tx_hash: Transaction hash

        Returns:
            Receipt dict or None
        """
        cache_key = f"receipt:{self.chain.value}:{tx_hash.lower()}"
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        try:
            receipt = self._execute_with_retry(
                lambda: self.web3.eth.get_transaction_receipt(tx_hash)
            )
            if receipt:
                receipt_dict = self._serialize_tx(dict(receipt))
                self._cache.set(cache_key, receipt_dict, ttl=7 * 24 * 60 * 60)
                return receipt_dict
        except Exception as e:
            logger.warning(f"Failed to get receipt {tx_hash}: {e}")

        return None

    def get_logs(
        self,
        address: str,
        from_block: int,
        to_block: int,
        topics: Optional[list] = None,
    ) -> list[dict]:
        """Get event logs for a contract.

        Args:
            address: Contract address
            from_block: Start block
            to_block: End block
            topics: Event topics filter

        Returns:
            List of log entries
        """
        address = Web3.to_checksum_address(address)
        filter_params = {
            "address": address,
            "fromBlock": from_block,
            "toBlock": to_block,
        }
        if topics:
            filter_params["topics"] = topics

        logs = self._execute_with_retry(lambda: self.web3.eth.get_logs(filter_params))
        return [self._serialize_tx(dict(log)) for log in logs]

    def call_contract(
        self,
        address: str,
        abi: list,
        function_name: str,
        *args,
        block_identifier: str = "latest",
    ) -> Any:
        """Call a contract function.

        Args:
            address: Contract address
            abi: Contract ABI
            function_name: Function to call
            *args: Function arguments
            block_identifier: Block to query

        Returns:
            Function return value
        """
        address = Web3.to_checksum_address(address)
        contract = self.web3.eth.contract(address=address, abi=abi)
        func = getattr(contract.functions, function_name)

        return self._execute_with_retry(
            lambda: func(*args).call(block_identifier=block_identifier)
        )

    def _serialize_tx(self, data: dict) -> dict:
        """Serialize transaction data for caching.

        Args:
            data: Transaction or receipt dict

        Returns:
            JSON-serializable dict
        """
        result = {}
        for key, value in data.items():
            if isinstance(value, bytes):
                result[key] = value.hex()
            elif isinstance(value, (list, tuple)):
                result[key] = [
                    self._serialize_tx(dict(v)) if hasattr(v, "items") else v
                    for v in value
                ]
            elif hasattr(value, "items"):
                result[key] = self._serialize_tx(dict(value))
            else:
                result[key] = value
        return result

    def get_storage_at(self, address: str, slot: int) -> bytes:
        """Get storage at a specific slot.

        Args:
            address: Contract address
            slot: Storage slot

        Returns:
            Storage value (32 bytes)
        """
        address = Web3.to_checksum_address(address)
        return self._execute_with_retry(
            lambda: self.web3.eth.get_storage_at(address, slot)
        )

    def get_proxy_implementation(self, address: str) -> Optional[str]:
        """Get implementation address for EIP-1967 proxy.

        Args:
            address: Proxy contract address

        Returns:
            Implementation address or None
        """
        # EIP-1967 implementation slot
        impl_slot = int(
            "0x360894a13ba1a3210667c828492db98dca3e2076cc3735a920a3ca505d382bbc",
            16,
        )

        try:
            storage = self.get_storage_at(address, impl_slot)
            impl_address = "0x" + storage.hex()[-40:]

            # Check if it's a valid address (not zero)
            if impl_address != "0x" + "0" * 40:
                return Web3.to_checksum_address(impl_address)
        except Exception as e:
            logger.debug(f"Failed to get proxy implementation: {e}")

        return None

    def get_proxy_admin(self, address: str) -> Optional[str]:
        """Get admin address for EIP-1967 proxy.

        Args:
            address: Proxy contract address

        Returns:
            Admin address or None
        """
        # EIP-1967 admin slot
        admin_slot = int(
            "0xb53127684a568b3173ae13b9f8a6016e243e63b6e8ee1178d6a717850b5d6103",
            16,
        )

        try:
            storage = self.get_storage_at(address, admin_slot)
            admin_address = "0x" + storage.hex()[-40:]

            if admin_address != "0x" + "0" * 40:
                return Web3.to_checksum_address(admin_address)
        except Exception as e:
            logger.debug(f"Failed to get proxy admin: {e}")

        return None
