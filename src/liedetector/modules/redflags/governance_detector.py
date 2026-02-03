"""Governance detection for DAO, timelock, and multisig patterns.

Detects governance patterns and provides scoring modifiers:
- EOA admin: -20 points (high risk)
- Multisig: +0 points (baseline)
- Timelock + Multisig: +10 points (better)
- DAO Governor: +15 points (good)
- DAO + Timelock: +20 points (best)
"""

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from liedetector.config import Chain
from liedetector.data.providers import EtherscanProvider, RPCProvider

logger = logging.getLogger(__name__)


class GovernanceType(str, Enum):
    """Types of governance patterns."""

    EOA = "eoa"  # Single externally owned account
    MULTISIG = "multisig"  # Multi-signature wallet
    TIMELOCK = "timelock"  # Timelock contract
    GOVERNOR = "governor"  # DAO Governor contract
    TIMELOCK_MULTISIG = "timelock_multisig"  # Timelock with multisig
    DAO_TIMELOCK = "dao_timelock"  # Full DAO with timelock
    UNKNOWN = "unknown"


@dataclass
class GovernanceInfo:
    """Governance information for a protocol."""

    governance_type: GovernanceType
    admin_address: Optional[str]
    timelock_address: Optional[str]
    governor_address: Optional[str]
    timelock_delay_hours: Optional[float]
    is_multisig: bool
    multisig_threshold: Optional[str]  # e.g., "3/5"
    score_modifier: int
    details: dict = field(default_factory=dict)


# Known governance contract signatures
TIMELOCK_SIGNATURES = [
    "queue(address,uint256,string,bytes,uint256)",  # Compound Timelock
    "execute(address,uint256,string,bytes,uint256)",
    "MINIMUM_DELAY()",
    "MAXIMUM_DELAY()",
    "delay()",
    "queuedTransactions(bytes32)",
    "schedule(",  # OZ TimelockController
    "executeBatch(",
    "getMinDelay()",
]

GOVERNOR_SIGNATURES = [
    "propose(address[],uint256[],bytes[],string)",  # Governor
    "castVote(uint256,uint8)",
    "castVoteWithReason(uint256,uint8,string)",
    "BALLOT_TYPEHASH()",
    "proposalThreshold()",
    "quorum(uint256)",
    "votingDelay()",
    "votingPeriod()",
    "state(uint256)",  # ProposalState
]

MULTISIG_SIGNATURES = [
    "getOwners()",  # Gnosis Safe
    "getThreshold()",
    "nonce()",
    "execTransaction(",
    "approveHash(",
    "signedMessages(",
    "isOwner(address)",
]

# Known governance contracts for major protocols
KNOWN_GOVERNANCE = {
    # Aave
    "0xec568fffba86c094cf06b22134b23074dfe2252c": {
        "type": GovernanceType.DAO_TIMELOCK,
        "name": "Aave Governance V2",
        "timelock_hours": 24,
    },
    "0x8315177ab297ba92a06054ce80a67ed4dbd7ed3a": {
        "type": GovernanceType.DAO_TIMELOCK,
        "name": "Aave Short Executor",
        "timelock_hours": 24,
    },
    # Uniswap
    "0x408ed6354d4973f66138c91495f2f2fcbd8724c3": {
        "type": GovernanceType.DAO_TIMELOCK,
        "name": "Uniswap Governor Bravo",
        "timelock_hours": 48,
    },
    "0x1a9c8182c09f50c8318d769245bea52c32be35bc": {
        "type": GovernanceType.TIMELOCK,
        "name": "Uniswap Timelock",
        "timelock_hours": 48,
    },
    # Compound
    "0xc0da02939e1441f497fd74f78ce7decb17b66529": {
        "type": GovernanceType.DAO_TIMELOCK,
        "name": "Compound Governor Bravo",
        "timelock_hours": 48,
    },
    "0x6d903f6003cca6255d85cca4d3b5e5146dc33925": {
        "type": GovernanceType.TIMELOCK,
        "name": "Compound Timelock",
        "timelock_hours": 48,
    },
    # MakerDAO
    "0x0a3f6849f78076aefadf113f5bed87720274ddc0": {
        "type": GovernanceType.DAO_TIMELOCK,
        "name": "MakerDAO Pause Proxy",
        "timelock_hours": 48,
    },
}

# Scoring modifiers for governance types
GOVERNANCE_MODIFIERS = {
    GovernanceType.EOA: -20,
    GovernanceType.MULTISIG: 0,
    GovernanceType.TIMELOCK: 5,
    GovernanceType.GOVERNOR: 15,
    GovernanceType.TIMELOCK_MULTISIG: 10,
    GovernanceType.DAO_TIMELOCK: 20,
    GovernanceType.UNKNOWN: -10,
}


class GovernanceDetector:
    """Detects governance patterns for protocols.

    Identifies:
    1. Timelock contracts (delayed execution)
    2. Governor contracts (DAO voting)
    3. Multisig wallets (Gnosis Safe, etc.)
    4. EOA admins (single key risk)
    """

    def __init__(self, chain: Chain = Chain.ETHEREUM):
        """Initialize governance detector.

        Args:
            chain: Target blockchain
        """
        self.chain = chain
        self._etherscan = EtherscanProvider(chain)
        self._rpc = RPCProvider(chain)

    def detect(self, admin_address: str) -> GovernanceInfo:
        """Detect governance type for an admin address.

        Args:
            admin_address: The admin/owner address to analyze

        Returns:
            GovernanceInfo with governance details
        """
        if not admin_address:
            return self._unknown_governance()

        admin_address = admin_address.lower()

        # Check known governance contracts first
        if admin_address in KNOWN_GOVERNANCE:
            known = KNOWN_GOVERNANCE[admin_address]
            return GovernanceInfo(
                governance_type=known["type"],
                admin_address=admin_address,
                timelock_address=admin_address if "timelock" in known["type"].value else None,
                governor_address=admin_address if "governor" in known["type"].value or "dao" in known["type"].value else None,
                timelock_delay_hours=known.get("timelock_hours"),
                is_multisig=False,
                multisig_threshold=None,
                score_modifier=GOVERNANCE_MODIFIERS[known["type"]],
                details={"name": known["name"], "source": "known_registry"},
            )

        # Check if it's an EOA
        try:
            code = self._rpc.get_code(admin_address)
            if len(code) == 0:
                return GovernanceInfo(
                    governance_type=GovernanceType.EOA,
                    admin_address=admin_address,
                    timelock_address=None,
                    governor_address=None,
                    timelock_delay_hours=None,
                    is_multisig=False,
                    multisig_threshold=None,
                    score_modifier=GOVERNANCE_MODIFIERS[GovernanceType.EOA],
                    details={"reason": "Admin is EOA (no contract code)"},
                )
        except Exception as e:
            logger.debug(f"Failed to get code for {admin_address}: {e}")

        # It's a contract - analyze what type
        return self._analyze_contract(admin_address)

    def _analyze_contract(self, address: str) -> GovernanceInfo:
        """Analyze a contract to determine governance type.

        Args:
            address: Contract address

        Returns:
            GovernanceInfo
        """
        # Get contract source code
        contract_info = self._etherscan.get_contract_source(address)

        is_timelock = False
        is_governor = False
        is_multisig = False
        timelock_delay = None
        contract_name = ""
        multisig_threshold = None

        if contract_info and contract_info.is_verified:
            contract_name = contract_info.name or ""
            source_code = contract_info.source_code or ""
            abi = contract_info.abi or []

            # Check for timelock signatures
            is_timelock = self._has_signatures(source_code, abi, TIMELOCK_SIGNATURES)
            if is_timelock:
                timelock_delay = self._get_timelock_delay(address, abi)

            # Check for governor signatures
            is_governor = self._has_signatures(source_code, abi, GOVERNOR_SIGNATURES)

            # Check for multisig signatures
            is_multisig = self._has_signatures(source_code, abi, MULTISIG_SIGNATURES)
            if is_multisig:
                multisig_threshold = self._get_multisig_threshold(address, abi)

            # Also check name-based heuristics
            name_lower = contract_name.lower()
            if "timelock" in name_lower:
                is_timelock = True
            if "governor" in name_lower or "governance" in name_lower:
                is_governor = True
            if "safe" in name_lower or "multisig" in name_lower or "gnosis" in name_lower:
                is_multisig = True

        else:
            # Contract not verified - try to detect from storage/calls
            is_multisig = self._detect_multisig_from_calls(address)
            is_timelock = self._detect_timelock_from_calls(address)

        # Determine governance type
        gov_type = self._classify_governance(is_timelock, is_governor, is_multisig)

        return GovernanceInfo(
            governance_type=gov_type,
            admin_address=address,
            timelock_address=address if is_timelock else None,
            governor_address=address if is_governor else None,
            timelock_delay_hours=timelock_delay,
            is_multisig=is_multisig,
            multisig_threshold=multisig_threshold,
            score_modifier=GOVERNANCE_MODIFIERS[gov_type],
            details={
                "contract_name": contract_name,
                "is_verified": contract_info.is_verified if contract_info else False,
            },
        )

    def _has_signatures(
        self, source_code: str, abi: list[dict], signatures: list[str]
    ) -> bool:
        """Check if contract has any of the given signatures.

        Args:
            source_code: Contract source code
            abi: Contract ABI
            signatures: List of function signatures to check

        Returns:
            True if any signature found
        """
        # Check ABI
        abi_names = {item.get("name", "").lower() for item in abi if item.get("type") == "function"}

        for sig in signatures:
            # Extract function name from signature
            func_name = sig.split("(")[0].lower()
            if func_name in abi_names:
                return True

            # Check source code
            if sig.lower() in source_code.lower():
                return True

        return False

    def _get_timelock_delay(self, address: str, abi: list[dict]) -> Optional[float]:
        """Get timelock delay in hours.

        Args:
            address: Timelock contract address
            abi: Contract ABI

        Returns:
            Delay in hours or None
        """
        # Try different delay function names
        delay_functions = ["delay", "getMinDelay", "MINIMUM_DELAY"]

        for func_name in delay_functions:
            # Check if function exists in ABI
            has_func = any(
                item.get("name") == func_name and item.get("type") == "function"
                for item in abi
            )

            if has_func:
                try:
                    delay_seconds = self._rpc.call_contract(address, abi, func_name)
                    return float(delay_seconds) / 3600  # Convert to hours
                except Exception as e:
                    logger.debug(f"Failed to get delay from {func_name}: {e}")

        return None

    def _get_multisig_threshold(self, address: str, abi: list[dict]) -> Optional[str]:
        """Get multisig threshold (e.g., "3/5").

        Args:
            address: Multisig contract address
            abi: Contract ABI

        Returns:
            Threshold string or None
        """
        try:
            # Get threshold
            threshold = self._rpc.call_contract(address, abi, "getThreshold")

            # Get owners
            owners = self._rpc.call_contract(address, abi, "getOwners")
            num_owners = len(owners) if isinstance(owners, list) else 0

            if threshold and num_owners:
                return f"{threshold}/{num_owners}"
        except Exception as e:
            logger.debug(f"Failed to get multisig threshold: {e}")

        return None

    def _detect_multisig_from_calls(self, address: str) -> bool:
        """Detect multisig without verified source code.

        Args:
            address: Contract address

        Returns:
            True if likely multisig
        """
        # Try calling common multisig functions
        # This uses raw function selectors
        try:
            # getThreshold() selector: 0xe75235b8
            result = self._rpc.web3.eth.call({
                "to": self._rpc.web3.to_checksum_address(address),
                "data": "0xe75235b8",
            })
            if result and len(result) > 0:
                return True
        except Exception:
            pass

        return False

    def _detect_timelock_from_calls(self, address: str) -> bool:
        """Detect timelock without verified source code.

        Args:
            address: Contract address

        Returns:
            True if likely timelock
        """
        # Try calling common timelock functions
        try:
            # delay() selector: 0x6a42b8f8
            result = self._rpc.web3.eth.call({
                "to": self._rpc.web3.to_checksum_address(address),
                "data": "0x6a42b8f8",
            })
            if result and len(result) > 0:
                return True
        except Exception:
            pass

        try:
            # getMinDelay() selector: 0xf27a0c92
            result = self._rpc.web3.eth.call({
                "to": self._rpc.web3.to_checksum_address(address),
                "data": "0xf27a0c92",
            })
            if result and len(result) > 0:
                return True
        except Exception:
            pass

        return False

    def _classify_governance(
        self, is_timelock: bool, is_governor: bool, is_multisig: bool
    ) -> GovernanceType:
        """Classify governance type from detected features.

        Args:
            is_timelock: Has timelock features
            is_governor: Has governor features
            is_multisig: Has multisig features

        Returns:
            GovernanceType
        """
        if is_governor and is_timelock:
            return GovernanceType.DAO_TIMELOCK
        elif is_governor:
            return GovernanceType.GOVERNOR
        elif is_timelock and is_multisig:
            return GovernanceType.TIMELOCK_MULTISIG
        elif is_timelock:
            return GovernanceType.TIMELOCK
        elif is_multisig:
            return GovernanceType.MULTISIG
        else:
            return GovernanceType.UNKNOWN

    def _unknown_governance(self) -> GovernanceInfo:
        """Return unknown governance info."""
        return GovernanceInfo(
            governance_type=GovernanceType.UNKNOWN,
            admin_address=None,
            timelock_address=None,
            governor_address=None,
            timelock_delay_hours=None,
            is_multisig=False,
            multisig_threshold=None,
            score_modifier=GOVERNANCE_MODIFIERS[GovernanceType.UNKNOWN],
            details={},
        )

    def evaluate_governance_risk(self, governance: GovernanceInfo) -> dict:
        """Evaluate governance risk level.

        Args:
            governance: Governance information

        Returns:
            Risk assessment dict
        """
        gov_type = governance.governance_type
        risk_level = "low"
        issues = []
        positives = []

        if gov_type == GovernanceType.EOA:
            risk_level = "high"
            issues.append("Admin is single EOA - no multisig or timelock protection")
        elif gov_type == GovernanceType.UNKNOWN:
            risk_level = "medium"
            issues.append("Could not determine governance type")
        elif gov_type == GovernanceType.MULTISIG:
            risk_level = "low"
            if governance.multisig_threshold:
                positives.append(f"Multisig with {governance.multisig_threshold} threshold")
            else:
                positives.append("Protected by multisig wallet")
        elif gov_type in (GovernanceType.TIMELOCK, GovernanceType.TIMELOCK_MULTISIG):
            risk_level = "low"
            if governance.timelock_delay_hours:
                positives.append(f"Timelock with {governance.timelock_delay_hours:.0f}h delay")
            else:
                positives.append("Protected by timelock")
        elif gov_type in (GovernanceType.GOVERNOR, GovernanceType.DAO_TIMELOCK):
            risk_level = "low"
            positives.append("Full DAO governance")
            if governance.timelock_delay_hours:
                positives.append(f"{governance.timelock_delay_hours:.0f}h timelock on upgrades")

        return {
            "risk_level": risk_level,
            "governance_type": gov_type.value,
            "score_modifier": governance.score_modifier,
            "issues": issues,
            "positives": positives,
        }
