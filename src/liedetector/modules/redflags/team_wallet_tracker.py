"""Team wallet tracking - monitors deployer and admin wallets for suspicious activity."""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

import pandas as pd

from liedetector.config import Chain
from liedetector.data.providers import DuneProvider, EtherscanProvider

logger = logging.getLogger(__name__)


@dataclass
class LargeTransfer:
    """A large value transfer from a tracked wallet."""

    tx_hash: str
    from_address: str
    to_address: str
    value_eth: float
    timestamp: datetime
    to_label: Optional[str] = None


@dataclass
class TeamWalletActivity:
    """Activity summary for a team wallet."""

    address: str
    role: str  # "deployer", "admin", "treasury"
    current_balance_eth: float
    total_outflow_7d: float
    total_outflow_30d: float
    large_transfers: list[LargeTransfer]
    is_contract: bool
    is_multisig: bool


@dataclass
class TeamWalletMetrics:
    """Metrics from team wallet analysis."""

    deployer_address: Optional[str]
    admin_addresses: list[str]
    treasury_addresses: list[str]
    total_team_balance_eth: float
    total_outflow_7d: float
    large_transfers_7d: list[LargeTransfer]
    suspicious_activity: list[dict]
    wallet_activities: list[TeamWalletActivity]


class TeamWalletTracker:
    """Tracks team wallets for suspicious activity.

    Monitors:
    - Contract deployer
    - Admin/owner addresses
    - Treasury/multisig wallets
    - Large value transfers
    - Unusual patterns (dumps, rug indicators)
    """

    def __init__(
        self,
        chain: Chain = Chain.ETHEREUM,
        large_transfer_threshold_eth: float = 10,
        monitoring_window_days: int = 7,
    ):
        """Initialize tracker.

        Args:
            chain: Target blockchain
            large_transfer_threshold_eth: Minimum ETH for "large" transfer
            monitoring_window_days: Days to look back
        """
        self.chain = chain
        self.large_transfer_threshold = large_transfer_threshold_eth
        self.monitoring_window = monitoring_window_days
        self._dune = DuneProvider()
        self._etherscan = EtherscanProvider(chain)

    def analyze(
        self,
        contract_addresses: list[str],
        known_team_wallets: Optional[list[str]] = None,
    ) -> TeamWalletMetrics:
        """Analyze team wallet activity.

        Args:
            contract_addresses: Protocol contract addresses
            known_team_wallets: Optional list of known team wallets

        Returns:
            TeamWalletMetrics with activity summary
        """
        team_wallets = set(known_team_wallets or [])

        # Find deployer addresses
        deployer = None
        for addr in contract_addresses[:5]:
            try:
                creation_info = self._etherscan.get_contract_creation_info([addr])
                if addr.lower() in creation_info:
                    deployer = creation_info[addr.lower()].get("creator")
                    if deployer:
                        team_wallets.add(deployer.lower())
                        break
            except Exception as e:
                logger.debug(f"Failed to get deployer for {addr}: {e}")

        # Find admin addresses from proxy contracts
        admin_addresses = []
        for addr in contract_addresses[:5]:
            try:
                from liedetector.data.providers import RPCProvider

                rpc = RPCProvider(self.chain)
                admin = rpc.get_proxy_admin(addr)
                if admin:
                    admin_addresses.append(admin.lower())
                    team_wallets.add(admin.lower())
            except Exception as e:
                logger.debug(f"Failed to get admin for {addr}: {e}")

        team_wallets = list(team_wallets)

        if not team_wallets:
            return self._empty_metrics()

        # Analyze each wallet
        wallet_activities = []
        all_large_transfers = []
        total_balance = 0
        total_outflow_7d = 0
        suspicious_activity = []

        for wallet in team_wallets[:10]:  # Limit to avoid rate limits
            activity = self._analyze_wallet(wallet, deployer, admin_addresses)
            wallet_activities.append(activity)

            total_balance += activity.current_balance_eth
            total_outflow_7d += activity.total_outflow_7d
            all_large_transfers.extend(activity.large_transfers)

            # Check for suspicious patterns
            suspicions = self._check_suspicious_patterns(activity)
            suspicious_activity.extend(suspicions)

        # Sort transfers by value
        all_large_transfers.sort(key=lambda t: t.value_eth, reverse=True)

        return TeamWalletMetrics(
            deployer_address=deployer,
            admin_addresses=admin_addresses,
            treasury_addresses=[w for w in team_wallets if w not in admin_addresses and w != deployer],
            total_team_balance_eth=total_balance,
            total_outflow_7d=total_outflow_7d,
            large_transfers_7d=all_large_transfers[:20],
            suspicious_activity=suspicious_activity,
            wallet_activities=wallet_activities,
        )

    def _analyze_wallet(
        self,
        wallet: str,
        deployer: Optional[str],
        admins: list[str],
    ) -> TeamWalletActivity:
        """Analyze a single wallet's activity.

        Args:
            wallet: Wallet address
            deployer: Deployer address for role identification
            admins: Admin addresses for role identification

        Returns:
            TeamWalletActivity
        """
        wallet = wallet.lower()

        # Determine role
        if deployer and wallet == deployer.lower():
            role = "deployer"
        elif wallet in [a.lower() for a in admins]:
            role = "admin"
        else:
            role = "treasury"

        # Get current balance
        try:
            balance_wei = self._etherscan.get_eth_balance(wallet)
            current_balance = balance_wei / 1e18
        except Exception:
            current_balance = 0

        # Check if contract/multisig
        is_contract = False
        is_multisig = False
        try:
            from liedetector.data.providers import RPCProvider

            rpc = RPCProvider(self.chain)
            code = rpc.get_code(wallet)
            is_contract = len(code) > 0

            # Simple heuristic for multisig
            if is_contract:
                contract_info = self._etherscan.get_contract_source(wallet)
                if contract_info and contract_info.name:
                    is_multisig = "multisig" in contract_info.name.lower() or "safe" in contract_info.name.lower()
        except Exception:
            pass

        # Get large transfers
        large_transfers = self._get_large_transfers(wallet)

        # Calculate outflows
        total_7d = sum(t.value_eth for t in large_transfers if self._is_within_days(t.timestamp, 7))
        total_30d = sum(t.value_eth for t in large_transfers if self._is_within_days(t.timestamp, 30))

        return TeamWalletActivity(
            address=wallet,
            role=role,
            current_balance_eth=current_balance,
            total_outflow_7d=total_7d,
            total_outflow_30d=total_30d,
            large_transfers=large_transfers,
            is_contract=is_contract,
            is_multisig=is_multisig,
        )

    def _get_large_transfers(self, wallet: str) -> list[LargeTransfer]:
        """Get large outgoing transfers from wallet.

        Args:
            wallet: Wallet address

        Returns:
            List of large transfers
        """
        transfers = []

        try:
            # Try Dune first
            df = self._dune.get_large_transfers(
                [wallet],
                chain=self.chain.value,
                min_value_eth=self.large_transfer_threshold,
                days=self.monitoring_window,
            )

            if not df.empty:
                for _, row in df.iterrows():
                    transfers.append(
                        LargeTransfer(
                            tx_hash=row.get("tx_hash", ""),
                            from_address=row.get("from", wallet),
                            to_address=row.get("to", ""),
                            value_eth=float(row.get("eth_amount", 0)),
                            timestamp=pd.to_datetime(row.get("block_time")),
                        )
                    )
        except Exception as e:
            logger.debug(f"Dune transfer lookup failed: {e}")

            # Fallback to Etherscan
            try:
                txs = self._etherscan.get_transactions(wallet, page=1, offset=100)
                for tx in txs:
                    if tx.get("from", "").lower() == wallet.lower():
                        value_eth = int(tx.get("value", 0)) / 1e18
                        if value_eth >= self.large_transfer_threshold:
                            timestamp = datetime.fromtimestamp(int(tx.get("timeStamp", 0)))
                            if self._is_within_days(timestamp, self.monitoring_window):
                                transfers.append(
                                    LargeTransfer(
                                        tx_hash=tx.get("hash", ""),
                                        from_address=wallet,
                                        to_address=tx.get("to", ""),
                                        value_eth=value_eth,
                                        timestamp=timestamp,
                                    )
                                )
            except Exception as e2:
                logger.warning(f"Etherscan transfer lookup failed: {e2}")

        return transfers

    def _is_within_days(self, timestamp: datetime, days: int) -> bool:
        """Check if timestamp is within N days of now."""
        if timestamp is None:
            return False
        cutoff = datetime.utcnow() - timedelta(days=days)
        return timestamp > cutoff

    def _check_suspicious_patterns(self, activity: TeamWalletActivity) -> list[dict]:
        """Check for suspicious activity patterns.

        Args:
            activity: Wallet activity

        Returns:
            List of suspicious findings
        """
        suspicions = []

        # Large outflow from deployer
        if activity.role == "deployer" and activity.total_outflow_7d > 100:
            suspicions.append({
                "type": "large_deployer_outflow",
                "wallet": activity.address,
                "value_eth": activity.total_outflow_7d,
                "description": f"Deployer moved {activity.total_outflow_7d:.2f} ETH in 7 days",
            })

        # Admin is EOA (not multisig)
        if activity.role == "admin" and not activity.is_multisig and not activity.is_contract:
            suspicions.append({
                "type": "eoa_admin",
                "wallet": activity.address,
                "description": "Admin is a regular wallet (EOA), not a multisig",
            })

        # Multiple large transfers in short window
        recent_transfers = [
            t for t in activity.large_transfers
            if self._is_within_days(t.timestamp, 1)
        ]
        if len(recent_transfers) >= 3:
            total = sum(t.value_eth for t in recent_transfers)
            suspicions.append({
                "type": "rapid_transfers",
                "wallet": activity.address,
                "count": len(recent_transfers),
                "total_eth": total,
                "description": f"{len(recent_transfers)} large transfers in 24h totaling {total:.2f} ETH",
            })

        # Very low balance after transfers (possible dump)
        if activity.current_balance_eth < 1 and activity.total_outflow_7d > 50:
            suspicions.append({
                "type": "near_empty_after_outflow",
                "wallet": activity.address,
                "balance": activity.current_balance_eth,
                "outflow": activity.total_outflow_7d,
                "description": "Wallet nearly empty after significant outflows",
            })

        return suspicions

    def _empty_metrics(self) -> TeamWalletMetrics:
        """Return empty metrics."""
        return TeamWalletMetrics(
            deployer_address=None,
            admin_addresses=[],
            treasury_addresses=[],
            total_team_balance_eth=0,
            total_outflow_7d=0,
            large_transfers_7d=[],
            suspicious_activity=[],
            wallet_activities=[],
        )

    def evaluate_risk(self, metrics: TeamWalletMetrics) -> dict:
        """Evaluate team wallet risk.

        Args:
            metrics: Team wallet metrics

        Returns:
            Risk assessment dict
        """
        risk_level = "low"
        issues = []

        # Check suspicious activity
        high_risk_types = {"large_deployer_outflow", "rapid_transfers", "near_empty_after_outflow"}
        medium_risk_types = {"eoa_admin"}

        high_risk_count = sum(
            1 for s in metrics.suspicious_activity if s["type"] in high_risk_types
        )
        medium_risk_count = sum(
            1 for s in metrics.suspicious_activity if s["type"] in medium_risk_types
        )

        if high_risk_count >= 2:
            risk_level = "critical"
            issues.append(f"Multiple high-risk team wallet activities detected")
        elif high_risk_count >= 1:
            risk_level = "high"
            issues.append("Suspicious team wallet activity detected")
        elif medium_risk_count >= 1:
            risk_level = "medium"
            issues.append("Team wallet configuration has moderate risks")

        # Large recent outflows
        if metrics.total_outflow_7d > 100:
            if risk_level == "low":
                risk_level = "medium"
            issues.append(f"Team wallets moved {metrics.total_outflow_7d:.1f} ETH in 7 days")

        return {
            "risk_level": risk_level,
            "issues": issues,
            "outflow_7d": metrics.total_outflow_7d,
            "suspicious_count": len(metrics.suspicious_activity),
        }
