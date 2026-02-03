"""Funding source tracer for wallet ancestry analysis."""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import networkx as nx
import pandas as pd

from liedetector.config import Chain
from liedetector.data.providers import DuneProvider, EtherscanProvider

logger = logging.getLogger(__name__)


@dataclass
class FundingInfo:
    """Funding information for a wallet."""

    wallet: str
    first_funder: str
    funding_timestamp: Optional[datetime]
    funding_amount_eth: float
    funding_depth: int  # How many levels back the original funder is
    funding_path: list[str]  # Path from original funder to wallet


@dataclass
class FundingTree:
    """Complete funding tree for a set of wallets."""

    wallets: list[str]
    funding_info: dict[str, FundingInfo]
    root_funders: list[str]  # Original funding sources
    tree: nx.DiGraph  # Directed graph of funding relationships
    common_ancestors: dict[str, list[str]]  # Funder -> list of funded wallets


class FundingTracer:
    """Traces funding sources to identify wallet relationships.

    Used for sybil detection - wallets funded by the same source are suspicious.

    Algorithm:
    1. For each wallet, find first incoming ETH transaction
    2. Recursively trace the funder's funding source (up to max_depth)
    3. Build funding ancestry tree
    4. Identify common ancestors (potential sybil funders)
    """

    def __init__(
        self,
        chain: Chain = Chain.ETHEREUM,
        max_depth: int = 3,
        min_funding_eth: float = 0.01,
    ):
        """Initialize tracer.

        Args:
            chain: Target blockchain
            max_depth: Maximum depth to trace funding
            min_funding_eth: Minimum funding amount to consider
        """
        self.chain = chain
        self.max_depth = max_depth
        self.min_funding_eth = min_funding_eth
        self._dune = DuneProvider()
        self._etherscan = EtherscanProvider(chain)
        self._funding_cache: dict[str, FundingInfo] = {}

    def trace_funding(self, wallets: list[str]) -> FundingTree:
        """Trace funding sources for a set of wallets.

        Args:
            wallets: List of wallet addresses to trace

        Returns:
            FundingTree with complete funding ancestry
        """
        wallets = [w.lower() for w in wallets]

        # Build the funding tree
        tree = nx.DiGraph()
        funding_info = {}
        all_funders = set()

        # Get first funding for all wallets in batch
        first_fundings = self._batch_get_first_funding(wallets)

        for wallet in wallets:
            if wallet in first_fundings:
                funding = first_fundings[wallet]
                funder = funding.get("funder", "").lower()

                if funder and funder != wallet:
                    tree.add_edge(funder, wallet, **funding)
                    all_funders.add(funder)

                    info = FundingInfo(
                        wallet=wallet,
                        first_funder=funder,
                        funding_timestamp=funding.get("timestamp"),
                        funding_amount_eth=funding.get("eth_amount", 0),
                        funding_depth=1,
                        funding_path=[funder, wallet],
                    )
                    funding_info[wallet] = info

        # Trace funders recursively
        current_level = list(all_funders)
        for depth in range(2, self.max_depth + 1):
            if not current_level:
                break

            next_level_fundings = self._batch_get_first_funding(current_level)
            next_level = []

            for wallet in current_level:
                if wallet in next_level_fundings:
                    funding = next_level_fundings[wallet]
                    funder = funding.get("funder", "").lower()

                    if funder and funder != wallet and not tree.has_edge(funder, wallet):
                        tree.add_edge(funder, wallet, **funding)
                        next_level.append(funder)

            current_level = list(set(next_level))

        # Find root funders (nodes with no incoming edges)
        root_funders = [n for n in tree.nodes() if tree.in_degree(n) == 0]

        # Build common ancestor map
        common_ancestors = self._find_common_ancestors(tree, wallets)

        # Update funding paths for all wallets
        for wallet in wallets:
            if wallet in funding_info:
                path = self._get_funding_path(tree, wallet)
                funding_info[wallet].funding_path = path
                funding_info[wallet].funding_depth = len(path) - 1

        return FundingTree(
            wallets=wallets,
            funding_info=funding_info,
            root_funders=root_funders,
            tree=tree,
            common_ancestors=common_ancestors,
        )

    def _batch_get_first_funding(self, wallets: list[str]) -> dict[str, dict]:
        """Get first funding transaction for multiple wallets.

        Args:
            wallets: List of wallet addresses

        Returns:
            Dict mapping wallet to funding info
        """
        if not wallets:
            return {}

        # Try Dune first (more efficient for batch)
        try:
            return self._dune.get_wallet_first_funding(
                wallets, chain=self.chain.value
            )
        except Exception as e:
            logger.warning(f"Dune batch funding lookup failed: {e}")

        # Fallback to Etherscan (slower, per-wallet)
        results = {}
        for wallet in wallets[:50]:  # Limit to avoid rate limits
            try:
                funding = self._get_first_funding_etherscan(wallet)
                if funding:
                    results[wallet.lower()] = funding
            except Exception as e:
                logger.debug(f"Etherscan funding lookup failed for {wallet}: {e}")

        return results

    def _get_first_funding_etherscan(self, wallet: str) -> Optional[dict]:
        """Get first funding from Etherscan.

        Args:
            wallet: Wallet address

        Returns:
            Funding info dict or None
        """
        txs = self._etherscan.get_transactions(
            wallet, page=1, offset=100, sort="asc"
        )

        for tx in txs:
            # Find first incoming ETH transaction
            if tx.get("to", "").lower() == wallet.lower():
                value_eth = int(tx.get("value", 0)) / 1e18
                if value_eth >= self.min_funding_eth:
                    return {
                        "funder": tx.get("from", ""),
                        "timestamp": datetime.fromtimestamp(int(tx.get("timeStamp", 0))),
                        "eth_amount": value_eth,
                        "tx_hash": tx.get("hash"),
                    }

        return None

    def _find_common_ancestors(
        self, tree: nx.DiGraph, wallets: list[str]
    ) -> dict[str, list[str]]:
        """Find wallets with common funding ancestors.

        Args:
            tree: Funding tree graph
            wallets: Target wallets

        Returns:
            Dict mapping ancestor to list of funded wallets
        """
        common_ancestors = {}

        for node in tree.nodes():
            if node in wallets:
                continue  # Skip target wallets

            # Find all target wallets reachable from this node
            try:
                descendants = nx.descendants(tree, node)
                funded_wallets = [w for w in wallets if w in descendants]

                if len(funded_wallets) >= 2:  # At least 2 wallets share this ancestor
                    common_ancestors[node] = funded_wallets
            except nx.NetworkXError:
                continue

        return common_ancestors

    def _get_funding_path(self, tree: nx.DiGraph, wallet: str) -> list[str]:
        """Get the funding path from root to wallet.

        Args:
            tree: Funding tree
            wallet: Target wallet

        Returns:
            List of addresses from root funder to wallet
        """
        if wallet not in tree:
            return [wallet]

        # Find root (node with no predecessors that reaches this wallet)
        roots = [n for n in tree.nodes() if tree.in_degree(n) == 0]

        for root in roots:
            try:
                if nx.has_path(tree, root, wallet):
                    return nx.shortest_path(tree, root, wallet)
            except nx.NetworkXError:
                continue

        return [wallet]

    def get_funding_clusters(
        self, funding_tree: FundingTree, min_cluster_size: int = 3
    ) -> list[dict]:
        """Get clusters of wallets with shared funding.

        Args:
            funding_tree: Complete funding tree
            min_cluster_size: Minimum wallets to form a cluster

        Returns:
            List of cluster dicts with funder and funded wallets
        """
        clusters = []

        for ancestor, funded in funding_tree.common_ancestors.items():
            if len(funded) >= min_cluster_size:
                # Get funding timestamps
                timestamps = []
                for wallet in funded:
                    info = funding_tree.funding_info.get(wallet)
                    if info and info.funding_timestamp:
                        timestamps.append(info.funding_timestamp)

                time_span = None
                if len(timestamps) >= 2:
                    time_span = (max(timestamps) - min(timestamps)).total_seconds() / 3600

                clusters.append({
                    "funder": ancestor,
                    "funded_wallets": funded,
                    "cluster_size": len(funded),
                    "time_span_hours": time_span,
                })

        return sorted(clusters, key=lambda x: x["cluster_size"], reverse=True)

    def analyze_funding_patterns(self, funding_tree: FundingTree) -> dict:
        """Analyze funding patterns for suspicious activity.

        Args:
            funding_tree: Complete funding tree

        Returns:
            Analysis results dict
        """
        clusters = self.get_funding_clusters(funding_tree)

        # Count wallets in suspicious clusters
        suspicious_wallets = set()
        for cluster in clusters:
            if cluster["cluster_size"] >= 10:  # High confidence sybil
                suspicious_wallets.update(cluster["funded_wallets"])

        # Analyze timing patterns
        timestamps = []
        for info in funding_tree.funding_info.values():
            if info.funding_timestamp:
                timestamps.append(info.funding_timestamp)

        time_clustering = None
        if len(timestamps) >= 2:
            timestamps_sorted = sorted(timestamps)
            time_diffs = [
                (timestamps_sorted[i + 1] - timestamps_sorted[i]).total_seconds()
                for i in range(len(timestamps_sorted) - 1)
            ]
            if time_diffs:
                avg_diff = sum(time_diffs) / len(time_diffs)
                time_clustering = "tight" if avg_diff < 3600 else "spread"  # < 1 hour

        return {
            "total_wallets": len(funding_tree.wallets),
            "traced_wallets": len(funding_tree.funding_info),
            "root_funders": len(funding_tree.root_funders),
            "funding_clusters": len(clusters),
            "suspicious_wallet_count": len(suspicious_wallets),
            "suspicious_wallet_ratio": len(suspicious_wallets) / len(funding_tree.wallets)
            if funding_tree.wallets
            else 0,
            "time_clustering": time_clustering,
            "largest_cluster": clusters[0] if clusters else None,
        }
