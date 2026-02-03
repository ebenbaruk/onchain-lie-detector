"""Tests for TVL concentration analysis."""

import numpy as np
import pandas as pd
import pytest

from liedetector.modules.tvl.concentration import ConcentrationAnalyzer


class TestConcentrationAnalyzer:
    """Tests for ConcentrationAnalyzer class."""

    @pytest.fixture
    def analyzer(self):
        """Create analyzer instance."""
        return ConcentrationAnalyzer()

    def test_gini_perfect_equality(self, analyzer):
        """Test Gini coefficient for perfect equality."""
        # All holders have equal balance
        holders = pd.DataFrame({
            "address": [f"0x{i:040x}" for i in range(100)],
            "balance": [1000] * 100,
        })

        metrics = analyzer.analyze(holders_df=holders)

        # Perfect equality = Gini close to 0
        assert metrics.gini_coefficient < 0.1

    def test_gini_high_inequality(self, analyzer):
        """Test Gini coefficient for high inequality."""
        # One holder has almost everything
        balances = [1000000] + [1] * 99
        holders = pd.DataFrame({
            "address": [f"0x{i:040x}" for i in range(100)],
            "balance": balances,
        })

        metrics = analyzer.analyze(holders_df=holders)

        # High inequality = Gini close to 1
        assert metrics.gini_coefficient > 0.9

    def test_top_holder_percentages(self, analyzer):
        """Test top holder percentage calculations."""
        # Create balanced distribution where top 10 hold ~50%
        # Top 10: 50 each = 500 total
        # Rest 90: 5.56 each = 500 total
        # Total = 1000, Top 10 = 50%
        balances = [50] * 10 + [5.56] * 90
        holders = pd.DataFrame({
            "address": [f"0x{i:040x}" for i in range(100)],
            "balance": balances,
        })

        metrics = analyzer.analyze(holders_df=holders)

        # Top 10 should hold ~50%
        assert 45 <= metrics.top_10_percentage <= 55
        assert metrics.top_50_percentage > metrics.top_10_percentage
        assert metrics.top_100_percentage >= metrics.top_50_percentage

    def test_hhi_calculation(self, analyzer):
        """Test HHI (Herfindahl-Hirschman Index) calculation."""
        # Equal distribution: HHI = N * (100/N)^2 = 100^2/N
        holders = pd.DataFrame({
            "address": [f"0x{i:040x}" for i in range(100)],
            "balance": [100] * 100,
        })

        metrics = analyzer.analyze(holders_df=holders)

        # HHI for 100 equal holders = 100
        assert 90 <= metrics.hhi <= 110

    def test_empty_dataframe(self, analyzer):
        """Test handling of empty DataFrame."""
        empty_df = pd.DataFrame(columns=["address", "balance"])

        metrics = analyzer.analyze(holders_df=empty_df)

        assert metrics.gini_coefficient == 0
        assert metrics.total_holders == 0
        assert metrics.total_tvl == 0

    def test_risk_evaluation_critical(self, analyzer):
        """Test risk evaluation returns critical for high concentration."""
        # Top 10 hold 80%
        balances = [800] * 10 + [2.22] * 90
        holders = pd.DataFrame({
            "address": [f"0x{i:040x}" for i in range(100)],
            "balance": balances,
        })

        metrics = analyzer.analyze(holders_df=holders)
        risk = analyzer.evaluate_risk(metrics)

        assert risk["risk_level"] == "critical"
        assert len(risk["issues"]) > 0

    def test_risk_evaluation_warning(self, analyzer):
        """Test risk evaluation returns warning for moderate concentration."""
        # Top 10 hold 55% (between 50% warning and 70% critical)
        # Top 10: 55 each = 550 total
        # Rest 90: 5 each = 450 total
        # Total = 1000, Top 10 = 55%
        balances = [55] * 10 + [5] * 90
        holders = pd.DataFrame({
            "address": [f"0x{i:040x}" for i in range(100)],
            "balance": balances,
        })

        metrics = analyzer.analyze(holders_df=holders)
        risk = analyzer.evaluate_risk(metrics)

        assert risk["risk_level"] == "warning"

    def test_top_holders_list(self, analyzer):
        """Test that top holders list is populated correctly."""
        holders = pd.DataFrame({
            "address": [f"0x{i:040x}" for i in range(50)],
            "balance": list(range(50, 0, -1)),
        })

        metrics = analyzer.analyze(holders_df=holders)

        assert len(metrics.top_holders) > 0
        # First holder should have highest percentage
        assert metrics.top_holders[0]["balance"] == 50
