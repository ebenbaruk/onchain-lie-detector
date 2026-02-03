"""TVL Analysis Module - Orchestrates all TVL-related checks."""

import logging
import time
from typing import Optional

import pandas as pd

from liedetector.config import Chain, get_settings
from liedetector.data.providers import DefiLlamaProvider, DuneProvider
from liedetector.modules.base_module import BaseModule, Finding, ModuleResult, Severity
from liedetector.resolver import ProtocolInfo

from .circular_detection import CircularTVLDetector
from .concentration import ConcentrationAnalyzer

logger = logging.getLogger(__name__)


class TVLAnalyzer(BaseModule):
    """Analyzes TVL authenticity and quality.

    Checks performed:
    1. TVL Concentration (whale dominance)
    2. Circular TVL (wash deposits, recursive leverage)
    3. TVL Claims vs Reality (DefiLlama cross-reference)
    4. TVL Volatility (suspicious spikes)
    """

    name = "tvl"
    description = "Analyzes TVL authenticity, concentration, and circular patterns"
    weight = 1.5  # Higher weight - TVL is critical

    def __init__(self, chain: Chain = Chain.ETHEREUM):
        """Initialize TVL analyzer.

        Args:
            chain: Target blockchain
        """
        super().__init__(chain)
        self.settings = get_settings()
        self._defillama = DefiLlamaProvider()
        self._dune = DuneProvider()
        self._concentration = ConcentrationAnalyzer(chain)
        self._circular = CircularTVLDetector(chain)

    async def analyze(self, protocol: ProtocolInfo) -> ModuleResult:
        """Run comprehensive TVL analysis.

        Args:
            protocol: Resolved protocol information

        Returns:
            ModuleResult with TVL findings
        """
        start_time = time.time()
        findings = []
        metrics = {}

        try:
            # Get TVL data from DefiLlama
            tvl_data = self._defillama.get_protocol_tvl(protocol.slug)
            metrics["claimed_tvl"] = tvl_data.tvl
            metrics["chain_tvls"] = tvl_data.chain_tvls

            # Check TVL changes for suspicious activity
            tvl_change_findings = self._analyze_tvl_changes(tvl_data)
            findings.extend(tvl_change_findings)

            # Get holder data for concentration analysis
            holders_df = await self._get_holder_data(protocol)

            if not holders_df.empty:
                # Run concentration analysis
                concentration = self._concentration.analyze(holders_df)
                concentration_risk = self._concentration.evaluate_risk(concentration)

                metrics["concentration"] = {
                    "gini": concentration.gini_coefficient,
                    "top_10_pct": concentration.top_10_percentage,
                    "top_50_pct": concentration.top_50_percentage,
                    "hhi": concentration.hhi,
                    "total_holders": concentration.total_holders,
                }
                metrics["top_holders"] = concentration.top_holders[:10]

                # Create findings for concentration
                findings.extend(
                    self._create_concentration_findings(concentration, concentration_risk)
                )

            # Run circular TVL detection
            contracts = self._get_protocol_contracts(protocol)
            if contracts:
                circular_metrics = self._circular.analyze(contracts)
                circular_risk = self._circular.evaluate_risk(circular_metrics)

                metrics["circular"] = {
                    "ratio": circular_metrics.circular_tvl_ratio,
                    "value": circular_metrics.circular_tvl_value,
                    "cycles_detected": circular_metrics.cycles_detected,
                    "rapid_cyclers": len(circular_metrics.rapid_cycling_wallets),
                }

                # Create findings for circular TVL
                findings.extend(
                    self._create_circular_findings(circular_metrics, circular_risk)
                )

            # Calculate overall score
            score = self._calculate_score(findings)

            # Estimate real TVL
            estimated_real_tvl = self._estimate_real_tvl(
                tvl_data.tvl,
                metrics.get("circular", {}).get("ratio", 0),
            )
            metrics["estimated_real_tvl"] = estimated_real_tvl
            metrics["tvl_authenticity_ratio"] = (
                estimated_real_tvl / tvl_data.tvl * 100 if tvl_data.tvl > 0 else 100
            )

            execution_time = int((time.time() - start_time) * 1000)

            return ModuleResult(
                module_name=self.name,
                score=score,
                findings=findings,
                metrics=metrics,
                execution_time_ms=execution_time,
            )

        except Exception as e:
            logger.exception(f"TVL analysis failed: {e}")
            return self._error_result(str(e))

    async def _get_holder_data(self, protocol: ProtocolInfo) -> pd.DataFrame:
        """Get holder data for the protocol.

        Args:
            protocol: Protocol info

        Returns:
            DataFrame with holder balances
        """
        # Try to get holder data from various sources
        contracts = self._get_protocol_contracts(protocol)

        for contract in contracts[:3]:  # Try first 3 contracts
            try:
                holders = self._dune.get_token_holders(
                    contract, chain=self.chain.value
                )
                if not holders.empty:
                    return holders
            except Exception as e:
                logger.debug(f"Failed to get holders for {contract}: {e}")

        # Return empty DataFrame if no data found
        return pd.DataFrame()

    def _get_protocol_contracts(self, protocol: ProtocolInfo) -> list[str]:
        """Get contract addresses for the protocol on current chain."""
        chain_name = self.chain.value.lower()

        # Check protocol contracts
        if chain_name in protocol.contracts:
            return protocol.contracts[chain_name]

        # Try capitalized
        for key, addrs in protocol.contracts.items():
            if key.lower() == chain_name:
                return addrs

        # Return any addresses we have
        all_addrs = []
        for addrs in protocol.contracts.values():
            all_addrs.extend(addrs)
        return all_addrs

    def _analyze_tvl_changes(self, tvl_data) -> list[Finding]:
        """Analyze TVL changes for suspicious patterns.

        Args:
            tvl_data: TVL data from DefiLlama

        Returns:
            List of findings
        """
        findings = []

        # Check 24h change
        if tvl_data.change_1d is not None:
            if tvl_data.change_1d > 50:
                findings.append(
                    self._create_finding(
                        title="Suspicious TVL Spike",
                        description=f"TVL increased by {tvl_data.change_1d:.1f}% in 24 hours",
                        severity=Severity.HIGH,
                        evidence={"change_1d": tvl_data.change_1d},
                        recommendations=[
                            "Investigate source of sudden TVL increase",
                            "Check for large single deposits",
                        ],
                    )
                )
            elif tvl_data.change_1d < -30:
                findings.append(
                    self._create_finding(
                        title="Significant TVL Drop",
                        description=f"TVL decreased by {abs(tvl_data.change_1d):.1f}% in 24 hours",
                        severity=Severity.MEDIUM,
                        evidence={"change_1d": tvl_data.change_1d},
                        recommendations=["Investigate cause of TVL withdrawal"],
                    )
                )

        # Check 7d change
        if tvl_data.change_7d is not None:
            if tvl_data.change_7d > 200:
                findings.append(
                    self._create_finding(
                        title="Extreme TVL Growth",
                        description=f"TVL increased by {tvl_data.change_7d:.1f}% in 7 days",
                        severity=Severity.MEDIUM,
                        evidence={"change_7d": tvl_data.change_7d},
                        recommendations=[
                            "Verify growth is organic",
                            "Check for incentive programs",
                        ],
                    )
                )

        return findings

    def _create_concentration_findings(
        self, concentration, risk: dict
    ) -> list[Finding]:
        """Create findings for concentration analysis.

        Args:
            concentration: ConcentrationMetrics
            risk: Risk evaluation dict

        Returns:
            List of findings
        """
        findings = []

        if risk["risk_level"] == "critical":
            findings.append(
                self._create_finding(
                    title="Critical TVL Concentration",
                    description=f"Top 10 wallets hold {concentration.top_10_percentage:.1f}% of TVL. This indicates extreme whale dominance.",
                    severity=Severity.CRITICAL,
                    evidence={
                        "top_10_pct": concentration.top_10_percentage,
                        "gini": concentration.gini_coefficient,
                        "top_holders": concentration.top_holders[:5],
                    },
                    recommendations=[
                        "TVL is highly fragile - whale exit could cause collapse",
                        "Investigate if top holders are related parties",
                    ],
                )
            )
        elif risk["risk_level"] == "warning":
            findings.append(
                self._create_finding(
                    title="High TVL Concentration",
                    description=f"Top 10 wallets hold {concentration.top_10_percentage:.1f}% of TVL.",
                    severity=Severity.MEDIUM,
                    evidence={
                        "top_10_pct": concentration.top_10_percentage,
                        "gini": concentration.gini_coefficient,
                    },
                    recommendations=["Monitor large holder activity"],
                )
            )

        if concentration.gini_coefficient > 0.9:
            findings.append(
                self._create_finding(
                    title="Extreme Wealth Inequality",
                    description=f"Gini coefficient of {concentration.gini_coefficient:.3f} indicates near-total concentration.",
                    severity=Severity.HIGH,
                    evidence={"gini": concentration.gini_coefficient},
                )
            )

        return findings

    def _create_circular_findings(
        self, circular_metrics, risk: dict
    ) -> list[Finding]:
        """Create findings for circular TVL analysis.

        Args:
            circular_metrics: CircularTVLMetrics
            risk: Risk evaluation dict

        Returns:
            List of findings
        """
        findings = []

        if risk["risk_level"] == "critical":
            findings.append(
                self._create_finding(
                    title="High Circular TVL Detected",
                    description=f"Approximately {circular_metrics.circular_tvl_ratio:.1f}% of TVL appears to be circular (wash deposits or recursive leverage).",
                    severity=Severity.CRITICAL,
                    evidence={
                        "circular_ratio": circular_metrics.circular_tvl_ratio,
                        "circular_value": circular_metrics.circular_tvl_value,
                        "cycles_detected": circular_metrics.cycles_detected,
                    },
                    recommendations=[
                        "Real TVL may be significantly lower than reported",
                        "Investigate deposit/withdrawal patterns",
                    ],
                )
            )
        elif risk["risk_level"] == "high":
            findings.append(
                self._create_finding(
                    title="Significant Circular TVL",
                    description=f"Detected {circular_metrics.circular_tvl_ratio:.1f}% circular TVL.",
                    severity=Severity.HIGH,
                    evidence={
                        "circular_ratio": circular_metrics.circular_tvl_ratio,
                        "cycles_detected": circular_metrics.cycles_detected,
                    },
                )
            )
        elif risk["risk_level"] == "medium":
            findings.append(
                self._create_finding(
                    title="Some Circular Patterns Detected",
                    description=f"Found {circular_metrics.circular_tvl_ratio:.1f}% potential circular TVL.",
                    severity=Severity.MEDIUM,
                    evidence={
                        "circular_ratio": circular_metrics.circular_tvl_ratio,
                    },
                )
            )

        if len(circular_metrics.rapid_cycling_wallets) > 5:
            findings.append(
                self._create_finding(
                    title="Rapid Cycling Wallets Detected",
                    description=f"Found {len(circular_metrics.rapid_cycling_wallets)} wallets with rapid deposit/withdrawal patterns.",
                    severity=Severity.MEDIUM,
                    evidence={
                        "rapid_cyclers": circular_metrics.rapid_cycling_wallets[:5],
                    },
                )
            )

        return findings

    def _estimate_real_tvl(self, claimed_tvl: float, circular_ratio: float) -> float:
        """Estimate real TVL accounting for circular deposits.

        Args:
            claimed_tvl: TVL as claimed/reported
            circular_ratio: Percentage of circular TVL

        Returns:
            Estimated real TVL
        """
        discount = circular_ratio / 100
        return claimed_tvl * (1 - discount)
