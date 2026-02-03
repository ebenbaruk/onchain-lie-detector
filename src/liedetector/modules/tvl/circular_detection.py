"""Circular TVL detection using graph analysis.

Detects:
- Wash deposits (deposit -> withdraw -> re-deposit)
- Recursive leverage (deposit collateral -> borrow -> re-deposit)
- Strongly connected wallet clusters
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

import networkx as nx
import pandas as pd

from liedetector.config import Chain
from liedetector.data.providers import DuneProvider

logger = logging.getLogger(__name__)


@dataclass
class CircularFlow:
    """A detected circular flow pattern."""

    cycle_wallets: list[str]
    total_value: float
    cycle_count: int
    time_span_hours: float
    pattern_type: str  # "wash_trading", "recursive_leverage", "rapid_cycling"


@dataclass
class CircularTVLMetrics:
    """Metrics from circular TVL analysis."""

    circular_tvl_ratio: float  # Percentage of TVL that's circular
    circular_tvl_value: float
    total_tvl_analyzed: float
    cycles_detected: int
    unique_wallets_in_cycles: int
    circular_flows: list[CircularFlow]
    rapid_cycling_wallets: list[dict]
    strongly_connected_components: int


class CircularTVLDetector:
    """Detects circular/wash TVL using graph cycle detection.

    Uses Johnson's algorithm to find all cycles in the transaction graph.

    Detection patterns:
    1. Rapid cycling: Same wallet deposits and withdraws within short window
    2. Wash patterns: Wallets that repeatedly cycle funds through protocol
    3. Strongly connected components: Clusters of wallets moving funds in circles
    """

    def __init__(
        self,
        chain: Chain = Chain.ETHEREUM,
        cycle_window_days: int = 7,
        min_cycle_value: float = 1000,
    ):
        """Initialize detector.

        Args:
            chain: Target blockchain
            cycle_window_days: Window to detect rapid cycling
            min_cycle_value: Minimum value to flag a cycle (USD)
        """
        self.chain = chain
        self.cycle_window_days = cycle_window_days
        self.min_cycle_value = min_cycle_value
        self._dune = DuneProvider()

    def analyze(
        self,
        contract_addresses: list[str],
        transactions_df: Optional[pd.DataFrame] = None,
        deposits_df: Optional[pd.DataFrame] = None,
    ) -> CircularTVLMetrics:
        """Analyze for circular TVL patterns.

        Args:
            contract_addresses: Protocol contract addresses
            transactions_df: Optional pre-loaded transaction data
            deposits_df: Optional pre-loaded deposit/withdrawal data

        Returns:
            CircularTVLMetrics
        """
        if deposits_df is None:
            # Get deposit/withdrawal events
            deposits_df = self._get_deposit_events(contract_addresses)

        if deposits_df.empty:
            return self._empty_metrics()

        # Build transaction graph
        graph = self._build_flow_graph(deposits_df)

        # Detect cycles using Johnson's algorithm
        cycles = self._find_cycles(graph)

        # Identify rapid cycling wallets
        rapid_cyclers = self._detect_rapid_cycling(deposits_df)

        # Find strongly connected components
        scc_count = nx.number_strongly_connected_components(graph)

        # Calculate circular TVL
        circular_flows = []
        total_circular = 0

        for cycle in cycles:
            cycle_value = self._calculate_cycle_value(cycle, deposits_df)
            if cycle_value >= self.min_cycle_value:
                pattern = self._classify_cycle(cycle, deposits_df)
                circular_flows.append(
                    CircularFlow(
                        cycle_wallets=cycle,
                        total_value=cycle_value,
                        cycle_count=1,
                        time_span_hours=self._cycle_time_span(cycle, deposits_df),
                        pattern_type=pattern,
                    )
                )
                total_circular += cycle_value

        # Add rapid cycler values
        for cycler in rapid_cyclers:
            total_circular += cycler.get("cycled_value", 0)

        total_tvl = deposits_df["amount"].sum() if "amount" in deposits_df else 0

        unique_cycle_wallets = set()
        for flow in circular_flows:
            unique_cycle_wallets.update(flow.cycle_wallets)

        return CircularTVLMetrics(
            circular_tvl_ratio=total_circular / total_tvl * 100 if total_tvl > 0 else 0,
            circular_tvl_value=total_circular,
            total_tvl_analyzed=total_tvl,
            cycles_detected=len(circular_flows),
            unique_wallets_in_cycles=len(unique_cycle_wallets),
            circular_flows=circular_flows[:20],  # Top 20 cycles
            rapid_cycling_wallets=rapid_cyclers[:20],
            strongly_connected_components=scc_count,
        )

    def _get_deposit_events(self, contract_addresses: list[str]) -> pd.DataFrame:
        """Get deposit/withdrawal events for contracts."""
        if not contract_addresses:
            return pd.DataFrame()

        all_events = []
        for addr in contract_addresses[:5]:  # Limit to avoid rate limits
            try:
                events = self._dune.get_deposit_withdrawals(
                    addr, chain=self.chain.value, days=self.cycle_window_days
                )
                if not events.empty:
                    events["contract"] = addr
                    all_events.append(events)
            except Exception as e:
                logger.warning(f"Failed to get events for {addr}: {e}")

        if not all_events:
            return pd.DataFrame()

        return pd.concat(all_events, ignore_index=True)

    def _build_flow_graph(self, df: pd.DataFrame) -> nx.DiGraph:
        """Build directed graph of fund flows.

        Nodes: wallet addresses
        Edges: fund transfers (deposit = in, withdrawal = out)
        """
        G = nx.DiGraph()

        if "user" not in df.columns:
            return G

        # Group by user to find flow patterns
        for user in df["user"].unique():
            user_txs = df[df["user"] == user].sort_values("block_time")

            # Look for deposit -> withdraw patterns
            deposits = user_txs[user_txs["event_type"] == "deposit"]
            withdrawals = user_txs[user_txs["event_type"] == "withdrawal"]

            if not deposits.empty and not withdrawals.empty:
                # This user has both deposits and withdrawals
                for _, dep in deposits.iterrows():
                    # Find withdrawals after this deposit
                    later_withdrawals = withdrawals[
                        withdrawals["block_time"] > dep["block_time"]
                    ]
                    for _, wd in later_withdrawals.iterrows():
                        # Add edge from deposit to withdrawal pattern
                        G.add_edge(
                            f"{user}_deposit",
                            f"{user}_withdraw",
                            value=min(
                                dep.get("amount", 0),
                                wd.get("amount", 0),
                            ),
                        )

        # Also build inter-wallet flow graph from transactions
        if "from" in df.columns and "to" in df.columns:
            for _, row in df.iterrows():
                sender = row.get("from", "")
                receiver = row.get("to", "")
                value = row.get("amount", 0)

                if sender and receiver and sender != receiver:
                    if G.has_edge(sender, receiver):
                        G[sender][receiver]["value"] += value
                    else:
                        G.add_edge(sender, receiver, value=value)

        return G

    def _find_cycles(self, graph: nx.DiGraph, max_cycles: int = 100) -> list[list[str]]:
        """Find cycles in the graph using Johnson's algorithm.

        Args:
            graph: Directed graph
            max_cycles: Maximum cycles to return

        Returns:
            List of cycles (each cycle is a list of node addresses)
        """
        if graph.number_of_nodes() == 0:
            return []

        try:
            # Johnson's algorithm finds all elementary cycles
            all_cycles = list(nx.simple_cycles(graph))

            # Filter and limit
            significant_cycles = []
            for cycle in all_cycles:
                if len(cycle) >= 2:  # At least 2 nodes
                    # Calculate cycle value
                    cycle_value = self._get_cycle_edge_value(cycle, graph)
                    if cycle_value >= self.min_cycle_value:
                        significant_cycles.append(cycle)

                if len(significant_cycles) >= max_cycles:
                    break

            return significant_cycles

        except Exception as e:
            logger.warning(f"Cycle detection failed: {e}")
            return []

    def _get_cycle_edge_value(self, cycle: list[str], graph: nx.DiGraph) -> float:
        """Get total value flowing through a cycle."""
        total = 0
        for i in range(len(cycle)):
            u = cycle[i]
            v = cycle[(i + 1) % len(cycle)]
            if graph.has_edge(u, v):
                total += graph[u][v].get("value", 0)
        return total

    def _detect_rapid_cycling(self, df: pd.DataFrame) -> list[dict]:
        """Detect wallets that rapidly cycle funds.

        A rapid cycler deposits and withdraws multiple times in short window.
        """
        if "user" not in df.columns or "event_type" not in df.columns:
            return []

        rapid_cyclers = []
        window = timedelta(days=self.cycle_window_days)

        for user in df["user"].unique():
            user_txs = df[df["user"] == user].sort_values("block_time")

            deposits = user_txs[user_txs["event_type"] == "deposit"]
            withdrawals = user_txs[user_txs["event_type"] == "withdrawal"]

            if len(deposits) < 2 or len(withdrawals) < 1:
                continue

            # Check for rapid cycling pattern
            deposit_times = pd.to_datetime(deposits["block_time"])
            withdrawal_times = pd.to_datetime(withdrawals["block_time"])

            cycles = 0
            cycled_value = 0

            for dep_time in deposit_times:
                # Find withdrawals within window after this deposit
                matching_wds = withdrawal_times[
                    (withdrawal_times > dep_time)
                    & (withdrawal_times < dep_time + window)
                ]
                if len(matching_wds) > 0:
                    cycles += 1
                    # Estimate cycled value
                    dep_value = deposits[deposits["block_time"] == dep_time]["amount"].sum()
                    cycled_value += dep_value

            if cycles >= 2:  # Multiple rapid cycles
                rapid_cyclers.append({
                    "wallet": user,
                    "cycle_count": cycles,
                    "cycled_value": cycled_value,
                    "pattern": "rapid_cycling",
                })

        return sorted(rapid_cyclers, key=lambda x: x["cycled_value"], reverse=True)

    def _calculate_cycle_value(self, cycle: list[str], df: pd.DataFrame) -> float:
        """Calculate total value involved in a cycle."""
        if "user" not in df.columns:
            return 0

        # Clean cycle addresses
        clean_addrs = [addr.replace("_deposit", "").replace("_withdraw", "") for addr in cycle]
        clean_addrs = list(set(clean_addrs))

        cycle_df = df[df["user"].isin(clean_addrs)]
        return cycle_df["amount"].sum() if "amount" in cycle_df else 0

    def _cycle_time_span(self, cycle: list[str], df: pd.DataFrame) -> float:
        """Calculate time span of a cycle in hours."""
        if "user" not in df.columns or "block_time" not in df.columns:
            return 0

        clean_addrs = [addr.replace("_deposit", "").replace("_withdraw", "") for addr in cycle]
        clean_addrs = list(set(clean_addrs))

        cycle_df = df[df["user"].isin(clean_addrs)]
        if cycle_df.empty:
            return 0

        times = pd.to_datetime(cycle_df["block_time"])
        span = times.max() - times.min()
        return span.total_seconds() / 3600

    def _classify_cycle(self, cycle: list[str], df: pd.DataFrame) -> str:
        """Classify the type of cycle pattern."""
        has_deposit = any("deposit" in addr for addr in cycle)
        has_withdraw = any("withdraw" in addr for addr in cycle)

        if has_deposit and has_withdraw:
            return "wash_trading"

        time_span = self._cycle_time_span(cycle, df)
        if time_span < 24:  # Less than 24 hours
            return "rapid_cycling"

        return "recursive_leverage"

    def _empty_metrics(self) -> CircularTVLMetrics:
        """Return empty metrics."""
        return CircularTVLMetrics(
            circular_tvl_ratio=0,
            circular_tvl_value=0,
            total_tvl_analyzed=0,
            cycles_detected=0,
            unique_wallets_in_cycles=0,
            circular_flows=[],
            rapid_cycling_wallets=[],
            strongly_connected_components=0,
        )

    def evaluate_risk(self, metrics: CircularTVLMetrics) -> dict:
        """Evaluate circular TVL risk.

        Args:
            metrics: Circular TVL metrics

        Returns:
            Risk assessment dict
        """
        risk_level = "low"
        issues = []

        if metrics.circular_tvl_ratio > 20:
            risk_level = "critical"
            issues.append(
                f"High circular TVL: {metrics.circular_tvl_ratio:.1f}% appears circular"
            )
        elif metrics.circular_tvl_ratio > 10:
            risk_level = "high"
            issues.append(
                f"Significant circular TVL: {metrics.circular_tvl_ratio:.1f}%"
            )
        elif metrics.circular_tvl_ratio > 5:
            risk_level = "medium"
            issues.append(f"Some circular TVL detected: {metrics.circular_tvl_ratio:.1f}%")

        if len(metrics.rapid_cycling_wallets) > 10:
            if risk_level == "low":
                risk_level = "medium"
            issues.append(
                f"{len(metrics.rapid_cycling_wallets)} wallets show rapid cycling behavior"
            )

        return {
            "risk_level": risk_level,
            "issues": issues,
            "circular_ratio": metrics.circular_tvl_ratio,
            "cycles_found": metrics.cycles_detected,
        }
