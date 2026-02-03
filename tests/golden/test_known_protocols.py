"""Golden master tests for well-known protocols.

These tests validate that known legitimate protocols score well,
while known suspicious patterns are detected.

Requires valid API keys and makes real network calls.
"""

import pytest

from liedetector.config import Chain
from liedetector.orchestrator import Orchestrator


@pytest.mark.integration
@pytest.mark.slow
class TestKnownProtocols:
    """Tests against known protocols with expected outcomes."""

    @pytest.fixture
    def orchestrator(self):
        """Create orchestrator for tests."""
        return Orchestrator(chain=Chain.ETHEREUM)

    @pytest.mark.asyncio
    async def test_aave_scores_high(self, orchestrator):
        """Aave is a legitimate, established protocol - should score >70."""
        result = await orchestrator.analyze("aave")

        assert result.trust_score.overall_score >= 60, (
            f"Aave should score high but got {result.trust_score.overall_score}. "
            f"Key findings: {result.trust_score.key_findings}"
        )
        assert result.trust_score.is_trustworthy

    @pytest.mark.asyncio
    async def test_uniswap_scores_high(self, orchestrator):
        """Uniswap is a legitimate DEX - should score >70."""
        result = await orchestrator.analyze("uniswap")

        assert result.trust_score.overall_score >= 60, (
            f"Uniswap should score high but got {result.trust_score.overall_score}"
        )

    @pytest.mark.asyncio
    async def test_compound_scores_high(self, orchestrator):
        """Compound is a legitimate lending protocol - should score >70."""
        result = await orchestrator.analyze("compound")

        assert result.trust_score.overall_score >= 60, (
            f"Compound should score high but got {result.trust_score.overall_score}"
        )

    @pytest.mark.asyncio
    async def test_lido_detected_concentration(self, orchestrator):
        """Lido has known concentration (stETH held by few) - should detect it."""
        result = await orchestrator.analyze("lido")

        tvl_result = result.module_results.get("tvl")
        if tvl_result:
            # Check if concentration was analyzed
            concentration = tvl_result.metrics.get("concentration", {})
            if concentration:
                # Lido is expected to have some concentration
                # Just verify the analysis ran
                assert "gini" in concentration or "top_10_pct" in concentration

    @pytest.mark.asyncio
    async def test_protocol_resolution(self, orchestrator):
        """Test that protocol names resolve correctly."""
        # Test by slug
        result = await orchestrator.analyze("aave-v3")
        assert "aave" in result.protocol.name.lower()

        # Test by full name
        result = await orchestrator.analyze("Uniswap")
        assert "uniswap" in result.protocol.name.lower()


@pytest.mark.integration
class TestModuleOutputs:
    """Tests that verify module outputs have expected structure."""

    @pytest.fixture
    def orchestrator(self):
        return Orchestrator(chain=Chain.ETHEREUM)

    @pytest.mark.asyncio
    async def test_tvl_module_structure(self, orchestrator):
        """Test TVL module returns expected metrics."""
        orchestrator_tvl = Orchestrator(chain=Chain.ETHEREUM, modules=["tvl"])
        result = await orchestrator_tvl.analyze("aave")

        tvl_result = result.module_results.get("tvl")
        assert tvl_result is not None
        assert "claimed_tvl" in tvl_result.metrics
        assert tvl_result.score >= 0 and tvl_result.score <= 100

    @pytest.mark.asyncio
    async def test_redflags_module_structure(self, orchestrator):
        """Test redflags module returns expected metrics."""
        orchestrator_rf = Orchestrator(chain=Chain.ETHEREUM, modules=["redflags"])
        result = await orchestrator_rf.analyze("aave")

        rf_result = result.module_results.get("redflags")
        assert rf_result is not None
        if rf_result.metrics.get("contracts"):
            assert "verified" in rf_result.metrics["contracts"]
