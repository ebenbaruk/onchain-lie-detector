"""Contract risk analysis - checks for rug risk indicators in smart contracts.

V2 Enhancements:
- Integrated governance detection (DAO/timelock reduces risk)
- UNKNOWN verification status (don't penalize API failures)
- Better admin type classification
"""

import logging
import re
from dataclasses import dataclass, field
from typing import Optional

from liedetector.config import Chain
from liedetector.data.providers import EtherscanProvider, RPCProvider

logger = logging.getLogger(__name__)


class VerificationStatus:
    """Contract verification status."""

    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    UNKNOWN = "unknown"  # API error, don't penalize


@dataclass
class ContractRisk:
    """Risk assessment for a single contract."""

    address: str
    name: str
    is_verified: bool
    is_proxy: bool
    implementation_address: Optional[str]
    admin_address: Optional[str]
    admin_is_eoa: bool
    admin_is_multisig: bool
    has_dangerous_functions: bool
    dangerous_functions: list[str]
    risk_level: str  # "low", "medium", "high", "critical"
    risk_factors: list[str]
    # V2 additions
    verification_status: str = VerificationStatus.UNKNOWN  # verified, unverified, unknown
    governance_type: Optional[str] = None  # From governance detector
    governance_details: Optional[dict] = None


@dataclass
class ContractRiskMetrics:
    """Metrics from contract risk analysis."""

    contracts_analyzed: int
    verified_count: int
    unverified_count: int
    proxy_count: int
    eoa_admin_count: int
    high_risk_contracts: list[ContractRisk]
    overall_risk_level: str
    risk_summary: list[str]
    # V2 additions
    unknown_verification_count: int = 0  # API failures
    governance_info: Optional[dict] = None  # Primary admin governance
    has_dao_governance: bool = False
    has_timelock: bool = False


class ContractRiskAnalyzer:
    """Analyzes smart contracts for rug risk indicators.

    Checks:
    - Verification status (unverified = high risk)
    - Proxy pattern (upgradeable contracts)
    - Admin key risks (EOA vs multisig)
    - Dangerous function signatures
    - Known rug patterns

    V2 Enhancements:
    - Governance detection integration
    - UNKNOWN verification status for API failures
    - Reduced penalties for DAO-governed protocols
    """

    # Dangerous function signatures that could indicate rug risk
    DANGEROUS_FUNCTIONS = {
        "selfdestruct": "Contract can be destroyed",
        "delegatecall": "Can execute arbitrary code",
        "setOwner": "Ownership can be transferred",
        "transferOwnership": "Ownership can be transferred",
        "pause": "Contract can be paused",
        "unpause": "Contract can be unpaused",
        "blacklist": "Users can be blacklisted",
        "setFee": "Fees can be changed",
        "mint": "New tokens can be minted",
        "burn": "Tokens can be burned",
        "upgradeTo": "Contract can be upgraded",
        "setImplementation": "Implementation can be changed",
        "withdraw": "Funds can be withdrawn",
        "emergencyWithdraw": "Emergency fund withdrawal",
        "drain": "Funds can be drained",
    }

    def __init__(self, chain: Chain = Chain.ETHEREUM):
        """Initialize analyzer.

        Args:
            chain: Target blockchain
        """
        self.chain = chain
        self._etherscan = EtherscanProvider(chain)
        self._rpc = RPCProvider(chain)
        self._governance_detector = None

    def _get_governance_detector(self):
        """Lazy load governance detector."""
        if self._governance_detector is None:
            try:
                from .governance_detector import GovernanceDetector
                self._governance_detector = GovernanceDetector(self.chain)
            except ImportError:
                logger.debug("GovernanceDetector not available")
        return self._governance_detector

    def analyze(self, contract_addresses: list[str]) -> ContractRiskMetrics:
        """Analyze contracts for risk indicators.

        Args:
            contract_addresses: List of contract addresses

        Returns:
            ContractRiskMetrics with risk assessment
        """
        contract_risks = []
        verified_count = 0
        unknown_count = 0
        proxy_count = 0
        eoa_admin_count = 0
        primary_governance_info = None
        has_dao = False
        has_timelock = False

        for addr in contract_addresses[:10]:  # Limit to avoid rate limits
            try:
                risk = self._analyze_contract(addr)
                contract_risks.append(risk)

                if risk.verification_status == VerificationStatus.VERIFIED:
                    verified_count += 1
                elif risk.verification_status == VerificationStatus.UNKNOWN:
                    unknown_count += 1
                if risk.is_proxy:
                    proxy_count += 1
                if risk.admin_is_eoa and risk.governance_type == "eoa":
                    eoa_admin_count += 1

                # Track governance info from first admin found
                if risk.governance_details and primary_governance_info is None:
                    primary_governance_info = risk.governance_details
                    gov_type = risk.governance_type or ""
                    has_dao = "governor" in gov_type or "dao" in gov_type
                    has_timelock = "timelock" in gov_type
            except Exception as e:
                logger.warning(f"Failed to analyze contract {addr}: {e}")

        # Sort by risk level
        risk_order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
        contract_risks.sort(key=lambda r: risk_order.get(r.risk_level, 4))

        # Get high risk contracts
        high_risk = [r for r in contract_risks if r.risk_level in ("critical", "high")]

        # Determine overall risk
        overall_risk = "low"
        risk_summary = []

        # V2: Only count truly unverified, not unknown
        unverified = len(contract_addresses) - verified_count - unknown_count
        if unverified > 0:
            risk_summary.append(f"{unverified} unverified contract(s)")
            overall_risk = "high" if unverified > 1 else "medium"

        if unknown_count > 0:
            risk_summary.append(f"{unknown_count} contract(s) could not be verified (API issue)")

        # V2: Only flag EOA admin if no DAO/timelock governance
        if eoa_admin_count > 0 and not has_dao and not has_timelock:
            risk_summary.append(f"{eoa_admin_count} contract(s) with EOA admin (no DAO/timelock)")
            if overall_risk == "low":
                overall_risk = "medium"
        elif eoa_admin_count > 0 and (has_dao or has_timelock):
            # Governance mitigates EOA admin risk
            risk_summary.append(f"Admin controlled by {'DAO' if has_dao else 'timelock'}")

        if any(r.has_dangerous_functions for r in contract_risks):
            risk_summary.append("Contracts contain potentially dangerous functions")
            if overall_risk == "low":
                overall_risk = "medium"

        if any(r.risk_level == "critical" for r in contract_risks):
            overall_risk = "critical"

        return ContractRiskMetrics(
            contracts_analyzed=len(contract_risks),
            verified_count=verified_count,
            unverified_count=unverified,
            proxy_count=proxy_count,
            eoa_admin_count=eoa_admin_count,
            high_risk_contracts=high_risk,
            overall_risk_level=overall_risk,
            risk_summary=risk_summary,
            unknown_verification_count=unknown_count,
            governance_info=primary_governance_info,
            has_dao_governance=has_dao,
            has_timelock=has_timelock,
        )

    def _analyze_contract(self, address: str) -> ContractRisk:
        """Analyze a single contract.

        Args:
            address: Contract address

        Returns:
            ContractRisk assessment
        """
        address = address.lower()
        risk_factors = []
        risk_level = "low"
        verification_status = VerificationStatus.UNKNOWN

        # Get contract info from Etherscan
        try:
            contract_info = self._etherscan.get_contract_source(address)
            if contract_info is not None:
                if contract_info.is_verified:
                    verification_status = VerificationStatus.VERIFIED
                else:
                    verification_status = VerificationStatus.UNVERIFIED
        except Exception as e:
            logger.debug(f"Etherscan lookup failed for {address}: {e}")
            contract_info = None
            verification_status = VerificationStatus.UNKNOWN

        is_verified = verification_status == VerificationStatus.VERIFIED

        # V2: Only penalize truly unverified, not unknown
        if verification_status == VerificationStatus.UNVERIFIED:
            risk_factors.append("Contract source code not verified")
            risk_level = "high"
        elif verification_status == VerificationStatus.UNKNOWN:
            risk_factors.append("Could not verify contract (API unavailable)")
            # Don't increase risk level for API failures

        contract_name = contract_info.name if contract_info else "Unknown"

        # Check for proxy pattern
        is_proxy = False
        implementation = None
        admin = None

        try:
            implementation = self._rpc.get_proxy_implementation(address)
            if implementation:
                is_proxy = True
                risk_factors.append("Uses upgradeable proxy pattern")

            admin = self._rpc.get_proxy_admin(address)
        except Exception:
            pass

        # Check admin type and governance
        admin_is_eoa = False
        admin_is_multisig = False
        governance_type = None
        governance_details = None

        if admin:
            # V2: Use governance detector for better admin classification
            gov_detector = self._get_governance_detector()
            if gov_detector:
                try:
                    gov_info = gov_detector.detect(admin)
                    governance_type = gov_info.governance_type.value
                    governance_details = {
                        "type": governance_type,
                        "timelock_hours": gov_info.timelock_delay_hours,
                        "is_multisig": gov_info.is_multisig,
                        "score_modifier": gov_info.score_modifier,
                    }
                    admin_is_eoa = governance_type == "eoa"
                    admin_is_multisig = gov_info.is_multisig

                    if admin_is_eoa:
                        risk_factors.append("Proxy admin is EOA (not multisig/DAO)")
                        if risk_level == "low":
                            risk_level = "medium"
                    elif governance_type in ("dao_timelock", "governor"):
                        risk_factors.append(f"Admin is DAO-governed ({governance_type})")
                    elif governance_type == "timelock":
                        risk_factors.append(f"Admin has timelock ({gov_info.timelock_delay_hours}h delay)")
                    elif admin_is_multisig:
                        risk_factors.append(f"Admin is multisig ({gov_info.multisig_threshold or 'unknown threshold'})")

                except Exception as e:
                    logger.debug(f"Governance detection failed for {admin}: {e}")

            # Fallback to simple check if governance detector unavailable
            if governance_type is None:
                try:
                    code = self._rpc.get_code(admin)
                    admin_is_eoa = len(code) == 0

                    if admin_is_eoa:
                        governance_type = "eoa"
                        risk_factors.append("Proxy admin is EOA (not multisig)")
                        if risk_level == "low":
                            risk_level = "medium"
                    else:
                        # Check if multisig by name
                        admin_info = self._etherscan.get_contract_source(admin)
                        if admin_info and admin_info.name:
                            name_lower = admin_info.name.lower()
                            admin_is_multisig = "multisig" in name_lower or "safe" in name_lower
                            if admin_is_multisig:
                                governance_type = "multisig"
                except Exception:
                    pass

        # Analyze source code for dangerous functions
        dangerous_functions = []
        if is_verified and contract_info and contract_info.source_code:
            dangerous_functions = self._find_dangerous_functions(contract_info.source_code)

            if dangerous_functions:
                risk_factors.append(
                    f"Contains potentially dangerous functions: {', '.join(dangerous_functions[:3])}"
                )
                if risk_level == "low":
                    risk_level = "medium"

        # Check ABI for admin functions
        if is_verified and contract_info and contract_info.abi:
            admin_functions = self._find_admin_functions(contract_info.abi)
            if admin_functions:
                risk_factors.append(f"Has admin functions: {', '.join(admin_functions[:3])}")

        # Escalate risk for unverified proxies
        if is_proxy and verification_status == VerificationStatus.UNVERIFIED:
            risk_level = "critical"
            risk_factors.append("Unverified upgradeable proxy - maximum risk")

        return ContractRisk(
            address=address,
            name=contract_name,
            is_verified=is_verified,
            is_proxy=is_proxy,
            implementation_address=implementation,
            admin_address=admin,
            admin_is_eoa=admin_is_eoa,
            admin_is_multisig=admin_is_multisig,
            has_dangerous_functions=len(dangerous_functions) > 0,
            dangerous_functions=dangerous_functions,
            risk_level=risk_level,
            risk_factors=risk_factors,
            verification_status=verification_status,
            governance_type=governance_type,
            governance_details=governance_details,
        )

    def _find_dangerous_functions(self, source_code: str) -> list[str]:
        """Find dangerous functions in source code.

        Args:
            source_code: Solidity source code

        Returns:
            List of dangerous function names found
        """
        found = []
        source_lower = source_code.lower()

        for func_name, description in self.DANGEROUS_FUNCTIONS.items():
            # Look for function definition pattern
            pattern = rf"function\s+{func_name}\s*\("
            if re.search(pattern, source_lower):
                found.append(func_name)

        return found

    def _find_admin_functions(self, abi: list[dict]) -> list[str]:
        """Find admin/owner functions in ABI.

        Args:
            abi: Contract ABI

        Returns:
            List of admin function names
        """
        admin_keywords = ["owner", "admin", "governance", "operator", "manager"]
        admin_functions = []

        for item in abi:
            if item.get("type") != "function":
                continue

            name = item.get("name", "").lower()
            for keyword in admin_keywords:
                if keyword in name:
                    admin_functions.append(item.get("name"))
                    break

        return admin_functions

    def evaluate_risk(self, metrics: ContractRiskMetrics) -> dict:
        """Evaluate overall contract risk.

        Args:
            metrics: Contract risk metrics

        Returns:
            Risk assessment dict
        """
        return {
            "risk_level": metrics.overall_risk_level,
            "issues": metrics.risk_summary,
            "unverified": metrics.unverified_count,
            "proxy_count": metrics.proxy_count,
            "eoa_admins": metrics.eoa_admin_count,
        }
