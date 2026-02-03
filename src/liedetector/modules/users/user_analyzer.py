"""User Quality Analysis Module - Orchestrates user/sybil analysis."""

import logging
import time
from typing import Optional

import pandas as pd

from liedetector.config import Chain, get_settings
from liedetector.data.providers import DuneProvider
from liedetector.modules.base_module import BaseModule, Finding, ModuleResult, Severity
from liedetector.resolver import ProtocolInfo

from .funding_tracer import FundingTracer
from .sybil_detector import SybilDetector

logger = logging.getLogger(__name__)


class UserAnalyzer(BaseModule):
    """Analyzes user quality and sybil prevalence.

    Checks performed:
    1. Sybil detection (funding tree + graph clustering)
    2. User growth patterns (organic vs artificial)
    3. User retention and engagement
    4. Airdrop farmer indicators
    """

    name = "users"
    description = "Analyzes user authenticity and sybil prevalence"
    weight = 1.2

    def __init__(self, chain: Chain = Chain.ETHEREUM):
        """Initialize user analyzer.

        Args:
            chain: Target blockchain
        """
        super().__init__(chain)
        self.settings = get_settings()
        self._dune = DuneProvider()
        self._sybil_detector = SybilDetector(chain)
        self._funding_tracer = FundingTracer(chain)

    async def analyze(self, protocol: ProtocolInfo) -> ModuleResult:
        """Run comprehensive user analysis.

        Args:
            protocol: Resolved protocol information

        Returns:
            ModuleResult with user quality findings
        """
        start_time = time.time()
        findings = []
        metrics = {}

        try:
            # Get protocol users
            contracts = self._get_protocol_contracts(protocol)
            users_df = await self._get_protocol_users(contracts)

            if users_df.empty:
                return ModuleResult(
                    module_name=self.name,
                    score=50,  # Neutral score when no data
                    findings=[
                        self._create_finding(
                            title="Limited User Data",
                            description="Could not retrieve sufficient user data for analysis",
                            severity=Severity.INFO,
                        )
                    ],
                    metrics={"data_available": False},
                    execution_time_ms=int((time.time() - start_time) * 1000),
                )

            # Extract user addresses
            user_col = self._find_user_column(users_df)
            if user_col is None:
                return self._error_result("Could not identify user column in data")

            users = users_df[user_col].unique().tolist()
            metrics["claimed_users"] = len(users)

            # Run sybil detection
            sybil_metrics = self._sybil_detector.detect(users)
            sybil_risk = self._sybil_detector.evaluate_risk(sybil_metrics)

            metrics["sybil"] = {
                "total_users": sybil_metrics.total_users,
                "unique_users": sybil_metrics.unique_users,
                "sybil_rate": sybil_metrics.sybil_rate,
                "high_confidence_sybils": sybil_metrics.high_confidence_sybils,
                "clusters_detected": len(sybil_metrics.sybil_clusters),
                "largest_cluster": sybil_metrics.largest_cluster_size,
            }

            # Create sybil findings
            findings.extend(self._create_sybil_findings(sybil_metrics, sybil_risk))

            # Analyze user engagement
            engagement = self._analyze_engagement(users_df)
            metrics["engagement"] = engagement

            findings.extend(self._create_engagement_findings(engagement))

            # Analyze user growth patterns
            growth = self._analyze_growth_patterns(users_df)
            metrics["growth"] = growth

            findings.extend(self._create_growth_findings(growth))

            # Calculate score
            score = self._calculate_score(findings)

            execution_time = int((time.time() - start_time) * 1000)

            return ModuleResult(
                module_name=self.name,
                score=score,
                findings=findings,
                metrics=metrics,
                execution_time_ms=execution_time,
            )

        except Exception as e:
            logger.exception(f"User analysis failed: {e}")
            return self._error_result(str(e))

    def _get_protocol_contracts(self, protocol: ProtocolInfo) -> list[str]:
        """Get contract addresses for the protocol."""
        chain_name = self.chain.value.lower()

        if chain_name in protocol.contracts:
            return protocol.contracts[chain_name]

        for key, addrs in protocol.contracts.items():
            if key.lower() == chain_name:
                return addrs

        all_addrs = []
        for addrs in protocol.contracts.values():
            all_addrs.extend(addrs)
        return all_addrs

    async def _get_protocol_users(self, contracts: list[str]) -> pd.DataFrame:
        """Get users who interacted with protocol.

        Args:
            contracts: Protocol contract addresses

        Returns:
            DataFrame with user data
        """
        if not contracts:
            return pd.DataFrame()

        try:
            return self._dune.get_protocol_users(
                contracts, chain=self.chain.value, days=30
            )
        except Exception as e:
            logger.warning(f"Failed to get protocol users: {e}")
            return pd.DataFrame()

    def _find_user_column(self, df: pd.DataFrame) -> Optional[str]:
        """Find the user address column."""
        candidates = ["user_address", "user", "from", "address", "wallet", "account"]
        for col in candidates:
            if col in df.columns:
                return col
        return None

    def _analyze_engagement(self, users_df: pd.DataFrame) -> dict:
        """Analyze user engagement metrics.

        Args:
            users_df: User data with transaction counts

        Returns:
            Engagement metrics dict
        """
        tx_col = None
        for col in ["tx_count", "transactions", "count"]:
            if col in users_df.columns:
                tx_col = col
                break

        if tx_col is None:
            return {"data_available": False}

        tx_counts = users_df[tx_col].astype(int)

        return {
            "data_available": True,
            "total_transactions": int(tx_counts.sum()),
            "avg_tx_per_user": float(tx_counts.mean()),
            "median_tx_per_user": float(tx_counts.median()),
            "one_time_users": int((tx_counts == 1).sum()),
            "one_time_ratio": float((tx_counts == 1).sum() / len(tx_counts) * 100),
            "power_users": int((tx_counts >= 10).sum()),
            "power_user_ratio": float((tx_counts >= 10).sum() / len(tx_counts) * 100),
        }

    def _analyze_growth_patterns(self, users_df: pd.DataFrame) -> dict:
        """Analyze user growth patterns.

        Args:
            users_df: User data with timestamps

        Returns:
            Growth pattern metrics
        """
        time_col = None
        for col in ["first_interaction", "created_at", "timestamp", "block_time"]:
            if col in users_df.columns:
                time_col = col
                break

        if time_col is None:
            return {"data_available": False}

        try:
            timestamps = pd.to_datetime(users_df[time_col])

            # Group by day
            daily_counts = timestamps.dt.date.value_counts().sort_index()

            if len(daily_counts) < 2:
                return {"data_available": False}

            # Calculate growth metrics
            avg_daily = daily_counts.mean()
            max_daily = daily_counts.max()
            max_date = daily_counts.idxmax()

            # Check for suspicious spikes
            spike_ratio = max_daily / avg_daily if avg_daily > 0 else 0

            return {
                "data_available": True,
                "days_active": len(daily_counts),
                "avg_daily_users": float(avg_daily),
                "max_daily_users": int(max_daily),
                "max_date": str(max_date),
                "spike_ratio": float(spike_ratio),
                "organic_pattern": spike_ratio < 5,  # Organic if no >5x spikes
            }
        except Exception as e:
            logger.debug(f"Growth analysis failed: {e}")
            return {"data_available": False}

    def _create_sybil_findings(self, metrics, risk: dict) -> list[Finding]:
        """Create findings for sybil detection.

        Args:
            metrics: SybilMetrics
            risk: Risk evaluation dict

        Returns:
            List of findings
        """
        findings = []

        if risk["risk_level"] == "critical":
            findings.append(
                self._create_finding(
                    title="Critical Sybil Activity Detected",
                    description=f"Estimated {metrics.sybil_rate:.1f}% of users are sybil accounts. Only ~{metrics.unique_users:,} of {metrics.total_users:,} users appear genuine.",
                    severity=Severity.CRITICAL,
                    evidence={
                        "sybil_rate": metrics.sybil_rate,
                        "unique_users": metrics.unique_users,
                        "total_users": metrics.total_users,
                        "largest_cluster": metrics.largest_cluster_size,
                    },
                    recommendations=[
                        "User metrics are significantly inflated",
                        "Verify if protocol relies on user count for valuation",
                    ],
                )
            )
        elif risk["risk_level"] == "high":
            findings.append(
                self._create_finding(
                    title="Significant Sybil Activity",
                    description=f"Detected {metrics.sybil_rate:.1f}% potential sybil rate with {len(metrics.sybil_clusters)} suspicious clusters.",
                    severity=Severity.HIGH,
                    evidence={
                        "sybil_rate": metrics.sybil_rate,
                        "clusters": len(metrics.sybil_clusters),
                    },
                )
            )
        elif risk["risk_level"] == "medium":
            findings.append(
                self._create_finding(
                    title="Moderate Sybil Indicators",
                    description=f"Found {metrics.sybil_rate:.1f}% potential sybil accounts.",
                    severity=Severity.MEDIUM,
                    evidence={"sybil_rate": metrics.sybil_rate},
                )
            )

        if metrics.largest_cluster_size > 50:
            findings.append(
                self._create_finding(
                    title="Large Sybil Cluster",
                    description=f"Detected a cluster of {metrics.largest_cluster_size} related addresses, likely controlled by single entity.",
                    severity=Severity.HIGH if metrics.largest_cluster_size > 100 else Severity.MEDIUM,
                    evidence={
                        "cluster_size": metrics.largest_cluster_size,
                        "top_clusters": [
                            {"size": c.size, "method": c.detection_method}
                            for c in metrics.sybil_clusters[:5]
                        ],
                    },
                )
            )

        return findings

    def _create_engagement_findings(self, engagement: dict) -> list[Finding]:
        """Create findings for engagement analysis.

        Args:
            engagement: Engagement metrics

        Returns:
            List of findings
        """
        findings = []

        if not engagement.get("data_available"):
            return findings

        one_time_ratio = engagement.get("one_time_ratio", 0)
        if one_time_ratio > 70:
            findings.append(
                self._create_finding(
                    title="Low User Retention",
                    description=f"{one_time_ratio:.1f}% of users only interacted once, indicating poor retention or airdrop farming.",
                    severity=Severity.MEDIUM,
                    evidence={
                        "one_time_ratio": one_time_ratio,
                        "avg_tx_per_user": engagement.get("avg_tx_per_user"),
                    },
                )
            )
        elif one_time_ratio > 50:
            findings.append(
                self._create_finding(
                    title="Moderate User Retention",
                    description=f"{one_time_ratio:.1f}% of users only interacted once.",
                    severity=Severity.LOW,
                    evidence={"one_time_ratio": one_time_ratio},
                )
            )

        power_user_ratio = engagement.get("power_user_ratio", 0)
        if power_user_ratio < 5:
            findings.append(
                self._create_finding(
                    title="Few Power Users",
                    description=f"Only {power_user_ratio:.1f}% of users have 10+ transactions, suggesting shallow engagement.",
                    severity=Severity.LOW,
                    evidence={"power_user_ratio": power_user_ratio},
                )
            )

        return findings

    def _create_growth_findings(self, growth: dict) -> list[Finding]:
        """Create findings for growth pattern analysis.

        Args:
            growth: Growth metrics

        Returns:
            List of findings
        """
        findings = []

        if not growth.get("data_available"):
            return findings

        spike_ratio = growth.get("spike_ratio", 0)
        if spike_ratio > 10:
            findings.append(
                self._create_finding(
                    title="Suspicious User Spike",
                    description=f"Peak daily users was {spike_ratio:.1f}x the average, suggesting artificial user inflation or coordinated activity.",
                    severity=Severity.HIGH,
                    evidence={
                        "spike_ratio": spike_ratio,
                        "max_daily": growth.get("max_daily_users"),
                        "max_date": growth.get("max_date"),
                    },
                    recommendations=["Investigate what happened on peak date"],
                )
            )
        elif spike_ratio > 5:
            findings.append(
                self._create_finding(
                    title="Notable User Spike",
                    description=f"Peak daily users was {spike_ratio:.1f}x average.",
                    severity=Severity.MEDIUM,
                    evidence={"spike_ratio": spike_ratio},
                )
            )

        if not growth.get("organic_pattern"):
            findings.append(
                self._create_finding(
                    title="Inorganic Growth Pattern",
                    description="User growth shows signs of artificial inflation or coordinated onboarding.",
                    severity=Severity.MEDIUM,
                )
            )

        return findings
