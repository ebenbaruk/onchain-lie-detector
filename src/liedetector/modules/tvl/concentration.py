"""TVL concentration analysis - whale dominance detection."""

import logging
from dataclasses import dataclass
from typing import Optional

import numpy as np
import pandas as pd

from liedetector.config import Chain, get_settings
from liedetector.data.providers import DuneProvider

logger = logging.getLogger(__name__)


@dataclass
class ConcentrationMetrics:
    """TVL concentration metrics."""

    gini_coefficient: float
    top_10_percentage: float
    top_50_percentage: float
    top_100_percentage: float
    hhi: float  # Herfindahl-Hirschman Index
    total_holders: int
    total_tvl: float
    top_holders: list[dict]  # Top holder details


class ConcentrationAnalyzer:
    """Analyzes TVL concentration and whale dominance.

    Metrics:
    - Gini coefficient: 0 = perfect equality, 1 = one holder owns everything
    - Top-N holder percentages
    - HHI: Sum of squared market shares (higher = more concentrated)

    Thresholds:
    - Top 10 > 70% TVL = CRITICAL
    - Top 10 > 50% TVL = WARNING
    - Gini > 0.8 = Additional penalty
    """

    def __init__(self, chain: Chain = Chain.ETHEREUM):
        """Initialize analyzer.

        Args:
            chain: Target blockchain
        """
        self.chain = chain
        self.settings = get_settings()
        self._dune = DuneProvider()

    def analyze(
        self,
        holders_df: Optional[pd.DataFrame] = None,
        token_address: Optional[str] = None,
    ) -> ConcentrationMetrics:
        """Analyze holder concentration.

        Args:
            holders_df: DataFrame with 'address' and 'balance' columns
            token_address: Token address to query if holders_df not provided

        Returns:
            ConcentrationMetrics
        """
        if holders_df is None and token_address is None:
            raise ValueError("Either holders_df or token_address required")

        if holders_df is None:
            holders_df = self._dune.get_token_holders(
                token_address, chain=self.chain.value
            )

        if holders_df.empty:
            return ConcentrationMetrics(
                gini_coefficient=0,
                top_10_percentage=0,
                top_50_percentage=0,
                top_100_percentage=0,
                hhi=0,
                total_holders=0,
                total_tvl=0,
                top_holders=[],
            )

        # Ensure we have the right columns
        balance_col = self._find_balance_column(holders_df)
        address_col = self._find_address_column(holders_df)

        if balance_col is None or address_col is None:
            logger.warning("Could not find balance/address columns in holder data")
            return self._empty_metrics()

        # Clean data
        df = holders_df[[address_col, balance_col]].copy()
        df.columns = ["address", "balance"]
        df["balance"] = pd.to_numeric(df["balance"], errors="coerce").fillna(0)
        df = df[df["balance"] > 0].sort_values("balance", ascending=False)

        if df.empty:
            return self._empty_metrics()

        total_tvl = df["balance"].sum()
        balances = df["balance"].values

        # Calculate metrics
        gini = self._calculate_gini(balances)
        hhi = self._calculate_hhi(balances, total_tvl)

        # Top holder percentages
        top_10 = self._top_n_percentage(balances, 10, total_tvl)
        top_50 = self._top_n_percentage(balances, 50, total_tvl)
        top_100 = self._top_n_percentage(balances, 100, total_tvl)

        # Get top holder details
        top_holders = []
        for _, row in df.head(20).iterrows():
            top_holders.append({
                "address": row["address"],
                "balance": float(row["balance"]),
                "percentage": float(row["balance"] / total_tvl * 100),
            })

        return ConcentrationMetrics(
            gini_coefficient=round(gini, 4),
            top_10_percentage=round(top_10, 2),
            top_50_percentage=round(top_50, 2),
            top_100_percentage=round(top_100, 2),
            hhi=round(hhi, 4),
            total_holders=len(df),
            total_tvl=float(total_tvl),
            top_holders=top_holders,
        )

    def _calculate_gini(self, values: np.ndarray) -> float:
        """Calculate Gini coefficient.

        Args:
            values: Array of values (balances)

        Returns:
            Gini coefficient (0-1)
        """
        if len(values) == 0:
            return 0

        values = np.sort(values)
        n = len(values)
        cumsum = np.cumsum(values)
        total = cumsum[-1]

        if total == 0:
            return 0

        # Gini = (2 * sum(i * x_i)) / (n * sum(x_i)) - (n + 1) / n
        gini = (2 * np.sum(np.arange(1, n + 1) * values)) / (n * total) - (n + 1) / n
        return max(0, min(1, gini))

    def _calculate_hhi(self, values: np.ndarray, total: float) -> float:
        """Calculate Herfindahl-Hirschman Index.

        Args:
            values: Array of values
            total: Total sum

        Returns:
            HHI (0-10000)
        """
        if total == 0:
            return 0

        market_shares = values / total * 100
        return float(np.sum(market_shares ** 2))

    def _top_n_percentage(self, values: np.ndarray, n: int, total: float) -> float:
        """Calculate percentage held by top N holders.

        Args:
            values: Sorted array (descending)
            n: Number of top holders
            total: Total sum

        Returns:
            Percentage (0-100)
        """
        if total == 0 or len(values) == 0:
            return 0

        top_n = values[:n]
        return float(np.sum(top_n) / total * 100)

    def _find_balance_column(self, df: pd.DataFrame) -> Optional[str]:
        """Find the balance column in DataFrame."""
        candidates = ["balance", "balance_usd", "amount", "value", "tvl"]
        for col in candidates:
            if col in df.columns:
                return col
        return None

    def _find_address_column(self, df: pd.DataFrame) -> Optional[str]:
        """Find the address column in DataFrame."""
        candidates = ["address", "holder", "wallet", "account", "user"]
        for col in candidates:
            if col in df.columns:
                return col
        return None

    def _empty_metrics(self) -> ConcentrationMetrics:
        """Return empty metrics."""
        return ConcentrationMetrics(
            gini_coefficient=0,
            top_10_percentage=0,
            top_50_percentage=0,
            top_100_percentage=0,
            hhi=0,
            total_holders=0,
            total_tvl=0,
            top_holders=[],
        )

    def evaluate_risk(self, metrics: ConcentrationMetrics) -> dict:
        """Evaluate concentration risk level.

        Args:
            metrics: Concentration metrics

        Returns:
            Dict with risk level and explanation
        """
        risk_level = "low"
        issues = []

        # Check top 10 concentration
        if metrics.top_10_percentage > self.settings.tvl_concentration_critical * 100:
            risk_level = "critical"
            issues.append(
                f"Top 10 holders control {metrics.top_10_percentage:.1f}% of TVL"
            )
        elif metrics.top_10_percentage > self.settings.tvl_concentration_warning * 100:
            risk_level = "warning"
            issues.append(
                f"Top 10 holders control {metrics.top_10_percentage:.1f}% of TVL"
            )

        # Check Gini coefficient
        if metrics.gini_coefficient > self.settings.gini_penalty_threshold:
            if risk_level == "low":
                risk_level = "warning"
            issues.append(f"High Gini coefficient: {metrics.gini_coefficient:.3f}")

        # Check HHI
        if metrics.hhi > 2500:  # Highly concentrated market
            if risk_level == "low":
                risk_level = "warning"
            issues.append(f"High HHI: {metrics.hhi:.0f} (highly concentrated)")

        return {
            "risk_level": risk_level,
            "issues": issues,
            "metrics": {
                "gini": metrics.gini_coefficient,
                "top_10_pct": metrics.top_10_percentage,
                "hhi": metrics.hhi,
            },
        }
