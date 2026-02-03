"""Protocol resolver - identifies protocols and gathers metadata."""

import logging
from dataclasses import dataclass, field
from typing import Optional

from liedetector.config import Chain
from liedetector.data.providers import DefiLlamaProvider, EtherscanProvider

logger = logging.getLogger(__name__)


@dataclass
class ProtocolInfo:
    """Resolved protocol information."""

    name: str
    slug: str
    chain: Chain
    category: str
    description: str
    website: Optional[str]
    twitter: Optional[str]
    contracts: dict[str, list[str]]  # chain -> addresses
    tvl: float
    tvl_by_chain: dict[str, float]
    tokens: list[dict]
    parent_protocol: Optional[str] = None
    is_fork: bool = False
    forked_from: Optional[str] = None
    audit_links: list[str] = field(default_factory=list)
    team_wallets: list[str] = field(default_factory=list)


class ProtocolResolver:
    """Resolves protocol identifiers to detailed information."""

    def __init__(self, chain: Chain = Chain.ETHEREUM):
        """Initialize resolver.

        Args:
            chain: Default chain for resolution
        """
        self.chain = chain
        self._defillama = DefiLlamaProvider()
        self._etherscan = EtherscanProvider(chain)
        self._protocol_cache: dict[str, ProtocolInfo] = {}

    def resolve(self, identifier: str) -> ProtocolInfo:
        """Resolve a protocol identifier to detailed info.

        Args:
            identifier: Protocol name, slug, or contract address

        Returns:
            ProtocolInfo with all available metadata
        """
        identifier = identifier.lower().strip()

        # Check cache
        if identifier in self._protocol_cache:
            return self._protocol_cache[identifier]

        # Try to resolve as address first
        if identifier.startswith("0x") and len(identifier) == 42:
            return self._resolve_by_address(identifier)

        # Try as DefiLlama slug
        return self._resolve_by_slug(identifier)

    def _resolve_by_slug(self, slug: str) -> ProtocolInfo:
        """Resolve protocol by DefiLlama slug.

        Args:
            slug: Protocol slug (e.g., "aave", "uniswap")

        Returns:
            ProtocolInfo
        """
        # Search for protocol
        matches = self._defillama.search_protocol(slug)

        if not matches:
            raise ProtocolNotFoundError(f"Protocol not found: {slug}")

        # Take best match (highest TVL among matches)
        protocol_data = None
        for match in matches:
            if match.get("slug", "").lower() == slug:
                protocol_data = match
                break

        if not protocol_data:
            protocol_data = matches[0]

        # Get detailed data
        detail = self._defillama.get_protocol(protocol_data["slug"])

        # Extract contracts
        contracts = self._extract_contracts(detail)

        # Map chain TVLs
        chain_tvls = {}
        if "chainTvls" in detail:
            for chain_name, tvl_data in detail["chainTvls"].items():
                if "-" not in chain_name:  # Exclude borrowed/staking variants
                    if isinstance(tvl_data, dict):
                        tvl_history = tvl_data.get("tvl", [])
                        if tvl_history:
                            chain_tvls[chain_name] = tvl_history[-1].get(
                                "totalLiquidityUSD", 0
                            )
                    elif isinstance(tvl_data, (int, float)):
                        chain_tvls[chain_name] = tvl_data

        # Determine category
        category = detail.get("category", "Unknown")

        # Extract current TVL (might be a list of historical values or a number)
        tvl_data = detail.get("tvl", 0)
        if isinstance(tvl_data, list) and tvl_data:
            # Get latest TVL from historical data
            current_tvl = tvl_data[-1].get("totalLiquidityUSD", 0)
        elif isinstance(tvl_data, (int, float)):
            current_tvl = tvl_data
        else:
            current_tvl = 0

        # Extract audit links (might be a string count or list)
        audits = detail.get("audits", [])
        if isinstance(audits, str):
            audits = []  # It's a count like "2", not a list
        elif not isinstance(audits, list):
            audits = []

        info = ProtocolInfo(
            name=detail.get("name", slug),
            slug=detail.get("slug", slug),
            chain=self.chain,
            category=category,
            description=detail.get("description", ""),
            website=detail.get("url"),
            twitter=detail.get("twitter"),
            contracts=contracts,
            tvl=current_tvl,
            tvl_by_chain=chain_tvls,
            tokens=detail.get("tokens", []),
            parent_protocol=detail.get("parentProtocol"),
            is_fork=bool(detail.get("forkedFrom")),
            forked_from=detail.get("forkedFrom"),
            audit_links=audits,
        )

        # Cache by both slug and name
        self._protocol_cache[slug] = info
        self._protocol_cache[info.name.lower()] = info

        return info

    def _resolve_by_address(self, address: str) -> ProtocolInfo:
        """Resolve protocol by contract address.

        Args:
            address: Contract address

        Returns:
            ProtocolInfo
        """
        # Get contract info
        contract_info = self._etherscan.get_contract_source(address)

        # Search DefiLlama for protocols using this address
        protocols = self._defillama.get_protocols()

        for protocol in protocols:
            # Check if address matches any known contract
            if "address" in protocol:
                proto_addrs = protocol["address"]
                if isinstance(proto_addrs, str) and proto_addrs.lower() == address:
                    return self._resolve_by_slug(protocol["slug"])
                elif isinstance(proto_addrs, dict):
                    for chain_addrs in proto_addrs.values():
                        if isinstance(chain_addrs, str) and chain_addrs.lower() == address:
                            return self._resolve_by_slug(protocol["slug"])
                        elif isinstance(chain_addrs, list):
                            if address in [a.lower() for a in chain_addrs]:
                                return self._resolve_by_slug(protocol["slug"])

        # If not found in DefiLlama, create basic info from contract
        if contract_info and contract_info.is_verified:
            return ProtocolInfo(
                name=contract_info.name or f"Contract {address[:10]}",
                slug=address,
                chain=self.chain,
                category="Unknown",
                description="",
                website=None,
                twitter=None,
                contracts={self.chain.value: [address]},
                tvl=0,
                tvl_by_chain={},
                tokens=[],
            )

        raise ProtocolNotFoundError(f"Could not resolve address: {address}")

    def _extract_contracts(self, protocol_data: dict) -> dict[str, list[str]]:
        """Extract contract addresses from protocol data.

        Args:
            protocol_data: Raw protocol data from DefiLlama

        Returns:
            Dict mapping chain name to list of addresses
        """
        contracts: dict[str, list[str]] = {}

        # Check various fields where addresses might be stored
        for field in ["address", "addresses"]:
            if field in protocol_data:
                addr_data = protocol_data[field]

                if isinstance(addr_data, str):
                    # Single address, guess chain
                    chain = self._guess_chain(addr_data)
                    contracts.setdefault(chain, []).append(addr_data.lower())

                elif isinstance(addr_data, dict):
                    for chain, addrs in addr_data.items():
                        chain = chain.lower()
                        if isinstance(addrs, str):
                            contracts.setdefault(chain, []).append(addrs.lower())
                        elif isinstance(addrs, list):
                            contracts.setdefault(chain, []).extend(
                                [a.lower() for a in addrs if isinstance(a, str)]
                            )

        return contracts

    def _guess_chain(self, address: str) -> str:
        """Guess chain from address format.

        Args:
            address: Contract address

        Returns:
            Chain name guess
        """
        # Most addresses are Ethereum-compatible
        if address.startswith("0x"):
            return "ethereum"
        return "unknown"

    def get_contracts_for_chain(
        self,
        protocol_info: ProtocolInfo,
        chain: Optional[Chain] = None,
    ) -> list[str]:
        """Get contract addresses for a specific chain.

        Args:
            protocol_info: Resolved protocol info
            chain: Target chain (uses default if None)

        Returns:
            List of contract addresses
        """
        chain = chain or self.chain
        chain_name = chain.value.lower()

        # Try exact match
        if chain_name in protocol_info.contracts:
            return protocol_info.contracts[chain_name]

        # Try capitalized
        for key, addrs in protocol_info.contracts.items():
            if key.lower() == chain_name:
                return addrs

        return []

    def list_protocols(self, category: Optional[str] = None) -> list[dict]:
        """List available protocols.

        Args:
            category: Optional category filter

        Returns:
            List of protocol summaries
        """
        protocols = self._defillama.get_protocols()

        if category:
            category_lower = category.lower()
            protocols = [
                p for p in protocols
                if p.get("category", "").lower() == category_lower
            ]

        return [
            {
                "name": p.get("name"),
                "slug": p.get("slug"),
                "tvl": p.get("tvl", 0),
                "category": p.get("category"),
                "chains": p.get("chains", []),
            }
            for p in sorted(protocols, key=lambda x: x.get("tvl", 0), reverse=True)
        ]

    def search(self, query: str) -> list[dict]:
        """Search for protocols.

        Args:
            query: Search query

        Returns:
            List of matching protocols
        """
        return self._defillama.search_protocol(query)


class ProtocolNotFoundError(Exception):
    """Raised when a protocol cannot be resolved."""

    pass
