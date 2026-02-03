"""Sybil detection using funding tree analysis and graph clustering.

Uses techniques similar to Arbitrum's airdrop sybil detection:
1. Funding tree analysis - wallets funded by same source
2. Weakly Connected Components (WCC) - direct graph connections
3. Louvain community detection - refine large clusters
4. Behavioral similarity - timing and amount patterns
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

import community as community_louvain  # python-louvain
import networkx as nx
import pandas as pd

from liedetector.config import Chain, get_settings
from liedetector.data.providers import DuneProvider

from .funding_tracer import FundingTracer, FundingTree

logger = logging.getLogger(__name__)


@dataclass
class SybilCluster:
    """A detected sybil cluster."""

    cluster_id: int
    wallets: list[str]
    size: int
    confidence: float  # 0-1, higher = more confident it's sybil
    detection_method: str
    evidence: dict = field(default_factory=dict)


@dataclass
class SybilMetrics:
    """Sybil detection metrics."""

    total_users: int
    unique_users: int  # Estimated real users
    sybil_rate: float  # Percentage of sybil accounts
    sybil_clusters: list[SybilCluster]
    high_confidence_sybils: int
    medium_confidence_sybils: int
    largest_cluster_size: int
    detection_coverage: float  # What % of users were analyzed


class SybilDetector:
    """Detects sybil accounts using multi-method analysis.

    Detection methods:
    1. Funding Tree: Wallets funded by same source = likely sybil
    2. WCC: Weakly connected components in transfer graph
    3. Louvain: Community detection for behavioral clustering
    4. Temporal: Accounts created in tight time windows
    5. Behavioral: Similar transaction patterns

    Thresholds:
    - 10+ wallets from same funder = HIGH confidence sybil
    - Created within 48 hours = additional signal
    - Identical tx patterns = additional signal
    """

    def __init__(
        self,
        chain: Chain = Chain.ETHEREUM,
        cluster_threshold: int = 10,
        time_window_hours: int = 48,
    ):
        """Initialize detector.

        Args:
            chain: Target blockchain
            cluster_threshold: Minimum cluster size for high confidence
            time_window_hours: Time window for creation clustering
        """
        self.chain = chain
        self.settings = get_settings()
        self.cluster_threshold = cluster_threshold
        self.time_window_hours = time_window_hours
        self._dune = DuneProvider()
        self._funding_tracer = FundingTracer(chain)

    def detect(
        self,
        wallets: list[str],
        interactions_df: Optional[pd.DataFrame] = None,
    ) -> SybilMetrics:
        """Run sybil detection on a set of wallets.

        Args:
            wallets: List of wallet addresses to analyze
            interactions_df: Optional pre-loaded interaction data

        Returns:
            SybilMetrics with detection results
        """
        wallets = list(set(w.lower() for w in wallets))

        if len(wallets) < 3:
            return self._empty_metrics(len(wallets))

        all_clusters: list[SybilCluster] = []

        # Method 1: Funding tree analysis
        try:
            funding_clusters = self._detect_by_funding(wallets)
            all_clusters.extend(funding_clusters)
        except Exception as e:
            logger.warning(f"Funding-based detection failed: {e}")

        # Method 2: Transaction graph clustering (WCC + Louvain)
        try:
            if interactions_df is None:
                interactions_df = self._get_interactions(wallets)

            if interactions_df is not None and not interactions_df.empty:
                graph_clusters = self._detect_by_graph(wallets, interactions_df)
                all_clusters.extend(graph_clusters)
        except Exception as e:
            logger.warning(f"Graph-based detection failed: {e}")

        # Method 3: Temporal clustering
        try:
            temporal_clusters = self._detect_by_timing(wallets)
            all_clusters.extend(temporal_clusters)
        except Exception as e:
            logger.warning(f"Temporal detection failed: {e}")

        # Merge overlapping clusters
        merged_clusters = self._merge_clusters(all_clusters)

        # Calculate metrics
        sybil_wallets = set()
        high_confidence = 0
        medium_confidence = 0

        for cluster in merged_clusters:
            if cluster.confidence >= 0.8:
                high_confidence += cluster.size
                sybil_wallets.update(cluster.wallets)
            elif cluster.confidence >= 0.5:
                medium_confidence += cluster.size
                sybil_wallets.update(cluster.wallets)

        # Estimate unique users
        # Assume each cluster represents 1 real user
        cluster_representation = sum(c.size - 1 for c in merged_clusters if c.confidence >= 0.5)
        unique_users = max(1, len(wallets) - cluster_representation)

        sybil_rate = (len(wallets) - unique_users) / len(wallets) * 100 if wallets else 0

        largest_cluster = max((c.size for c in merged_clusters), default=0)

        return SybilMetrics(
            total_users=len(wallets),
            unique_users=unique_users,
            sybil_rate=sybil_rate,
            sybil_clusters=merged_clusters[:20],  # Top 20 clusters
            high_confidence_sybils=high_confidence,
            medium_confidence_sybils=medium_confidence,
            largest_cluster_size=largest_cluster,
            detection_coverage=len(sybil_wallets) / len(wallets) * 100 if wallets else 0,
        )

    def _detect_by_funding(self, wallets: list[str]) -> list[SybilCluster]:
        """Detect sybils by funding source analysis.

        Args:
            wallets: Wallets to analyze

        Returns:
            List of detected clusters
        """
        funding_tree = self._funding_tracer.trace_funding(wallets)
        clusters = self._funding_tracer.get_funding_clusters(funding_tree)

        sybil_clusters = []
        for i, cluster in enumerate(clusters):
            size = cluster["cluster_size"]
            time_span = cluster.get("time_span_hours")

            # Calculate confidence
            confidence = 0.3  # Base confidence

            if size >= self.cluster_threshold:
                confidence += 0.4  # High confidence if many wallets
            elif size >= 5:
                confidence += 0.2

            if time_span is not None and time_span < self.time_window_hours:
                confidence += 0.2  # Tight timing = more suspicious

            sybil_clusters.append(
                SybilCluster(
                    cluster_id=i,
                    wallets=cluster["funded_wallets"],
                    size=size,
                    confidence=min(1.0, confidence),
                    detection_method="funding_tree",
                    evidence={
                        "funder": cluster["funder"],
                        "time_span_hours": time_span,
                    },
                )
            )

        return sybil_clusters

    def _detect_by_graph(
        self, wallets: list[str], interactions_df: pd.DataFrame
    ) -> list[SybilCluster]:
        """Detect sybils using graph clustering.

        Args:
            wallets: Wallets to analyze
            interactions_df: Transaction interactions

        Returns:
            List of detected clusters
        """
        # Build interaction graph
        G = nx.Graph()
        G.add_nodes_from(wallets)

        from_col = "from" if "from" in interactions_df.columns else None
        to_col = "to" if "to" in interactions_df.columns else None

        if from_col is None or to_col is None:
            return []

        for _, row in interactions_df.iterrows():
            sender = row[from_col].lower() if row[from_col] else ""
            receiver = row[to_col].lower() if row[to_col] else ""

            if sender in wallets and receiver in wallets and sender != receiver:
                if G.has_edge(sender, receiver):
                    G[sender][receiver]["weight"] += 1
                else:
                    G.add_edge(sender, receiver, weight=1)

        clusters = []

        # Method A: Weakly Connected Components
        for i, component in enumerate(nx.connected_components(G)):
            if len(component) >= 3:
                clusters.append(
                    SybilCluster(
                        cluster_id=1000 + i,
                        wallets=list(component),
                        size=len(component),
                        confidence=min(0.6, 0.3 + len(component) * 0.02),
                        detection_method="wcc",
                        evidence={"edges": G.subgraph(component).number_of_edges()},
                    )
                )

        # Method B: Louvain community detection for large graphs
        if G.number_of_edges() > 10:
            try:
                partition = community_louvain.best_partition(G)
                communities: dict[int, list[str]] = {}

                for wallet, comm_id in partition.items():
                    communities.setdefault(comm_id, []).append(wallet)

                for comm_id, members in communities.items():
                    if len(members) >= 5:
                        # Calculate modularity contribution
                        confidence = min(0.7, 0.4 + len(members) * 0.01)

                        clusters.append(
                            SybilCluster(
                                cluster_id=2000 + comm_id,
                                wallets=members,
                                size=len(members),
                                confidence=confidence,
                                detection_method="louvain",
                                evidence={"community_id": comm_id},
                            )
                        )
            except Exception as e:
                logger.debug(f"Louvain clustering failed: {e}")

        return clusters

    def _detect_by_timing(self, wallets: list[str]) -> list[SybilCluster]:
        """Detect sybils by account creation timing.

        Accounts created in tight time windows are suspicious.

        Args:
            wallets: Wallets to analyze

        Returns:
            List of detected clusters
        """
        # Get first transaction times
        try:
            funding_data = self._dune.get_wallet_first_funding(
                wallets[:500], chain=self.chain.value
            )
        except Exception:
            return []

        # Group by creation time windows
        time_windows: dict[int, list[str]] = {}
        window_size = timedelta(hours=self.time_window_hours)

        for wallet, data in funding_data.items():
            timestamp = data.get("timestamp")
            if timestamp:
                if isinstance(timestamp, str):
                    try:
                        timestamp = datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
                    except ValueError:
                        continue

                # Create window key (rounded to window size)
                window_key = int(timestamp.timestamp() / window_size.total_seconds())
                time_windows.setdefault(window_key, []).append(wallet)

        clusters = []
        for i, (window, window_wallets) in enumerate(time_windows.items()):
            if len(window_wallets) >= 5:
                clusters.append(
                    SybilCluster(
                        cluster_id=3000 + i,
                        wallets=window_wallets,
                        size=len(window_wallets),
                        confidence=min(0.5, 0.2 + len(window_wallets) * 0.02),
                        detection_method="temporal",
                        evidence={
                            "time_window": window,
                            "window_hours": self.time_window_hours,
                        },
                    )
                )

        return clusters

    def _get_interactions(self, wallets: list[str]) -> Optional[pd.DataFrame]:
        """Get wallet interactions from Dune.

        Args:
            wallets: Wallets to get interactions for

        Returns:
            DataFrame with from/to transactions
        """
        try:
            return self._dune.get_wallet_interactions(
                wallets[:500], chain=self.chain.value
            )
        except Exception as e:
            logger.warning(f"Failed to get wallet interactions: {e}")
            return None

    def _merge_clusters(self, clusters: list[SybilCluster]) -> list[SybilCluster]:
        """Merge overlapping clusters.

        Args:
            clusters: List of detected clusters

        Returns:
            Merged cluster list
        """
        if not clusters:
            return []

        # Sort by confidence descending
        clusters = sorted(clusters, key=lambda c: c.confidence, reverse=True)

        merged = []
        used_wallets: set[str] = set()

        for cluster in clusters:
            # Check overlap with already merged clusters
            cluster_wallets = set(cluster.wallets)
            new_wallets = cluster_wallets - used_wallets

            if len(new_wallets) >= 3:  # Minimum cluster size
                # Create new cluster with unique wallets
                merged.append(
                    SybilCluster(
                        cluster_id=cluster.cluster_id,
                        wallets=list(new_wallets),
                        size=len(new_wallets),
                        confidence=cluster.confidence,
                        detection_method=cluster.detection_method,
                        evidence=cluster.evidence,
                    )
                )
                used_wallets.update(new_wallets)

        return merged

    def _empty_metrics(self, total: int) -> SybilMetrics:
        """Return empty metrics."""
        return SybilMetrics(
            total_users=total,
            unique_users=total,
            sybil_rate=0,
            sybil_clusters=[],
            high_confidence_sybils=0,
            medium_confidence_sybils=0,
            largest_cluster_size=0,
            detection_coverage=0,
        )

    def evaluate_risk(self, metrics: SybilMetrics) -> dict:
        """Evaluate sybil risk level.

        Args:
            metrics: Sybil detection metrics

        Returns:
            Risk assessment dict
        """
        risk_level = "low"
        issues = []

        if metrics.sybil_rate > 30:
            risk_level = "critical"
            issues.append(f"High sybil rate: {metrics.sybil_rate:.1f}% of users appear fake")
        elif metrics.sybil_rate > 15:
            risk_level = "high"
            issues.append(f"Significant sybil rate: {metrics.sybil_rate:.1f}%")
        elif metrics.sybil_rate > 5:
            risk_level = "medium"
            issues.append(f"Moderate sybil rate: {metrics.sybil_rate:.1f}%")

        if metrics.largest_cluster_size > 100:
            if risk_level == "low":
                risk_level = "medium"
            issues.append(f"Large sybil cluster detected: {metrics.largest_cluster_size} addresses")

        if metrics.high_confidence_sybils > metrics.total_users * 0.1:
            if risk_level == "low":
                risk_level = "medium"
            issues.append(
                f"{metrics.high_confidence_sybils} high-confidence sybil accounts"
            )

        return {
            "risk_level": risk_level,
            "issues": issues,
            "sybil_rate": metrics.sybil_rate,
            "unique_user_estimate": metrics.unique_users,
        }
