"""Red Flag Scanner Module - Orchestrates security and risk checks."""

import logging
import time

from liedetector.config import Chain
from liedetector.modules.base_module import BaseModule, Finding, ModuleResult, Severity
from liedetector.resolver import ProtocolInfo

from .contract_risk import ContractRiskAnalyzer
from .team_wallet_tracker import TeamWalletTracker

logger = logging.getLogger(__name__)


class RedFlagScanner(BaseModule):
    """Scans for red flags and security concerns.

    Checks performed:
    1. Contract verification and risk analysis
    2. Team wallet activity monitoring
    3. Proxy/upgrade patterns
    4. Admin key centralization
    """

    name = "redflags"
    description = "Scans for security red flags and rug risk indicators"
    weight = 1.3

    def __init__(self, chain: Chain = Chain.ETHEREUM):
        """Initialize red flag scanner.

        Args:
            chain: Target blockchain
        """
        super().__init__(chain)
        self._contract_analyzer = ContractRiskAnalyzer(chain)
        self._wallet_tracker = TeamWalletTracker(chain)

    async def analyze(self, protocol: ProtocolInfo) -> ModuleResult:
        """Run red flag analysis.

        Args:
            protocol: Resolved protocol information

        Returns:
            ModuleResult with red flag findings
        """
        start_time = time.time()
        findings = []
        metrics = {}

        try:
            # Get contract addresses
            contracts = self._get_protocol_contracts(protocol)

            if not contracts:
                return ModuleResult(
                    module_name=self.name,
                    score=50,
                    findings=[
                        self._create_finding(
                            title="No Contracts Found",
                            description="Could not identify protocol contracts for analysis",
                            severity=Severity.INFO,
                        )
                    ],
                    metrics={"contracts_found": 0},
                    execution_time_ms=int((time.time() - start_time) * 1000),
                )

            metrics["contracts_found"] = len(contracts)

            # Contract risk analysis
            contract_metrics = self._contract_analyzer.analyze(contracts)
            contract_risk = self._contract_analyzer.evaluate_risk(contract_metrics)

            metrics["contracts"] = {
                "analyzed": contract_metrics.contracts_analyzed,
                "verified": contract_metrics.verified_count,
                "unverified": contract_metrics.unverified_count,
                "proxies": contract_metrics.proxy_count,
                "eoa_admins": contract_metrics.eoa_admin_count,
                "overall_risk": contract_metrics.overall_risk_level,
            }

            # Create contract findings
            findings.extend(
                self._create_contract_findings(contract_metrics, contract_risk)
            )

            # Team wallet analysis
            team_metrics = self._wallet_tracker.analyze(
                contracts, known_team_wallets=protocol.team_wallets
            )
            team_risk = self._wallet_tracker.evaluate_risk(team_metrics)

            metrics["team_wallets"] = {
                "deployer": team_metrics.deployer_address,
                "admins": team_metrics.admin_addresses,
                "total_balance_eth": team_metrics.total_team_balance_eth,
                "outflow_7d": team_metrics.total_outflow_7d,
                "suspicious_activities": len(team_metrics.suspicious_activity),
            }

            # Create team wallet findings
            findings.extend(self._create_team_findings(team_metrics, team_risk))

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
            logger.exception(f"Red flag analysis failed: {e}")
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

    def _create_contract_findings(self, metrics, risk: dict) -> list[Finding]:
        """Create findings for contract analysis.

        Args:
            metrics: ContractRiskMetrics
            risk: Risk evaluation dict

        Returns:
            List of findings
        """
        findings = []

        # Unverified contracts
        if metrics.unverified_count > 0:
            severity = Severity.CRITICAL if metrics.unverified_count > 1 else Severity.HIGH
            findings.append(
                self._create_finding(
                    title="Unverified Contract(s)",
                    description=f"{metrics.unverified_count} contract(s) have unverified source code. Cannot audit for vulnerabilities.",
                    severity=severity,
                    evidence={
                        "unverified_count": metrics.unverified_count,
                        "contracts": [c.address for c in metrics.high_risk_contracts if not c.is_verified],
                    },
                    recommendations=[
                        "Request team to verify contract source",
                        "Exercise extreme caution with unverified contracts",
                    ],
                )
            )

        # EOA admins
        if metrics.eoa_admin_count > 0:
            findings.append(
                self._create_finding(
                    title="Centralized Admin Control",
                    description=f"{metrics.eoa_admin_count} contract(s) have an EOA (regular wallet) as admin instead of a multisig.",
                    severity=Severity.MEDIUM,
                    evidence={"eoa_admin_count": metrics.eoa_admin_count},
                    recommendations=[
                        "Single point of failure - admin key compromise = protocol compromise",
                        "Best practice: Use multisig for admin functions",
                    ],
                )
            )

        # Proxy contracts
        if metrics.proxy_count > 0:
            severity = Severity.MEDIUM
            # Higher severity if proxies have EOA admins
            if any(c.is_proxy and c.admin_is_eoa for c in metrics.high_risk_contracts):
                severity = Severity.HIGH

            findings.append(
                self._create_finding(
                    title="Upgradeable Proxy Contracts",
                    description=f"{metrics.proxy_count} contract(s) use upgradeable proxy pattern. Admin can change contract behavior.",
                    severity=severity,
                    evidence={
                        "proxy_count": metrics.proxy_count,
                        "proxies_with_eoa": sum(1 for c in metrics.high_risk_contracts if c.is_proxy and c.admin_is_eoa),
                    },
                    recommendations=[
                        "Upgrades can change contract behavior at any time",
                        "Check timelock and governance process for upgrades",
                    ],
                )
            )

        # High-risk contracts with dangerous functions
        dangerous_contracts = [
            c for c in metrics.high_risk_contracts if c.has_dangerous_functions
        ]
        if dangerous_contracts:
            all_functions = []
            for c in dangerous_contracts:
                all_functions.extend(c.dangerous_functions)
            unique_functions = list(set(all_functions))

            findings.append(
                self._create_finding(
                    title="Potentially Dangerous Functions",
                    description=f"Contracts contain functions that could be used maliciously: {', '.join(unique_functions[:5])}",
                    severity=Severity.MEDIUM,
                    evidence={
                        "dangerous_functions": unique_functions,
                        "affected_contracts": len(dangerous_contracts),
                    },
                )
            )

        return findings

    def _create_team_findings(self, metrics, risk: dict) -> list[Finding]:
        """Create findings for team wallet analysis.

        Args:
            metrics: TeamWalletMetrics
            risk: Risk evaluation dict

        Returns:
            List of findings
        """
        findings = []

        # Large recent outflows
        if metrics.total_outflow_7d > 50:
            severity = Severity.HIGH if metrics.total_outflow_7d > 100 else Severity.MEDIUM
            findings.append(
                self._create_finding(
                    title="Significant Team Wallet Movement",
                    description=f"Team wallets moved {metrics.total_outflow_7d:.1f} ETH in the last 7 days.",
                    severity=severity,
                    evidence={
                        "outflow_7d_eth": metrics.total_outflow_7d,
                        "large_transfers": [
                            {
                                "from": t.from_address[:10] + "...",
                                "to": t.to_address[:10] + "...",
                                "value": t.value_eth,
                            }
                            for t in metrics.large_transfers_7d[:5]
                        ],
                    },
                    recommendations=["Investigate purpose of large transfers"],
                )
            )

        # Suspicious activities
        for activity in metrics.suspicious_activity[:5]:
            activity_type = activity.get("type", "unknown")
            description = activity.get("description", "Suspicious activity detected")

            if activity_type == "large_deployer_outflow":
                findings.append(
                    self._create_finding(
                        title="Deployer Wallet Activity",
                        description=description,
                        severity=Severity.HIGH,
                        evidence=activity,
                        recommendations=["Could indicate insider selling or exit preparation"],
                    )
                )
            elif activity_type == "rapid_transfers":
                findings.append(
                    self._create_finding(
                        title="Rapid Transfer Pattern",
                        description=description,
                        severity=Severity.MEDIUM,
                        evidence=activity,
                    )
                )
            elif activity_type == "near_empty_after_outflow":
                findings.append(
                    self._create_finding(
                        title="Wallet Drained",
                        description=description,
                        severity=Severity.HIGH,
                        evidence=activity,
                        recommendations=["Potential rug indicator - wallet emptied"],
                    )
                )
            elif activity_type == "eoa_admin":
                # Already covered in contract findings
                pass

        # No multisig protection
        has_multisig = any(
            w.is_multisig for w in metrics.wallet_activities
        )
        if not has_multisig and metrics.admin_addresses:
            findings.append(
                self._create_finding(
                    title="No Multisig Protection",
                    description="Protocol admin functions are not protected by a multisig wallet.",
                    severity=Severity.MEDIUM,
                    recommendations=[
                        "Single admin key = single point of failure",
                        "Multisig recommended for admin operations",
                    ],
                )
            )

        return findings
