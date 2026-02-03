"""Tests for scoring module."""

import pytest

from liedetector.modules.base_module import Finding, ModuleResult, Severity
from liedetector.scoring import TrustLevel, TrustScore, TrustScorer


class TestTrustScorer:
    """Tests for TrustScorer class."""

    @pytest.fixture
    def scorer(self):
        """Create scorer instance."""
        return TrustScorer()

    def test_high_score_all_modules_clean(self, scorer):
        """Test high score when all modules report clean."""
        results = [
            ModuleResult(module_name="tvl", score=85, findings=[], metrics={}),
            ModuleResult(module_name="users", score=90, findings=[], metrics={}),
            ModuleResult(module_name="redflags", score=88, findings=[], metrics={}),
        ]

        score = scorer.calculate_score(results)

        assert score.overall_score >= 80
        assert score.trust_level == TrustLevel.HIGH
        assert score.is_trustworthy is True

    def test_low_score_critical_findings(self, scorer):
        """Test low score when critical findings exist."""
        critical_finding = Finding(
            title="Critical Issue",
            description="Something very bad",
            severity=Severity.CRITICAL,
            category="tvl",
        )

        results = [
            ModuleResult(
                module_name="tvl",
                score=30,
                findings=[critical_finding],
                metrics={},
            ),
            ModuleResult(module_name="users", score=50, findings=[], metrics={}),
            ModuleResult(module_name="redflags", score=50, findings=[], metrics={}),
        ]

        score = scorer.calculate_score(results)

        assert score.overall_score < 60
        assert score.is_trustworthy is False
        assert score.has_critical_issues or score.trust_level in (TrustLevel.VERY_LOW, TrustLevel.CRITICAL)

    def test_weighted_scoring(self, scorer):
        """Test that module weights affect final score."""
        # TVL has weight 1.5, should have more impact
        results_tvl_high = [
            ModuleResult(module_name="tvl", score=100, findings=[], metrics={}),
            ModuleResult(module_name="users", score=50, findings=[], metrics={}),
        ]

        results_users_high = [
            ModuleResult(module_name="tvl", score=50, findings=[], metrics={}),
            ModuleResult(module_name="users", score=100, findings=[], metrics={}),
        ]

        score_tvl = scorer.calculate_score(results_tvl_high)
        score_users = scorer.calculate_score(results_users_high)

        # TVL high should result in higher overall score due to higher weight
        assert score_tvl.overall_score > score_users.overall_score

    def test_key_findings_extraction(self, scorer):
        """Test that key findings are extracted correctly."""
        findings = [
            Finding(title="Info", description="Info desc", severity=Severity.INFO, category="test"),
            Finding(title="Critical", description="Critical desc", severity=Severity.CRITICAL, category="test"),
            Finding(title="High", description="High desc", severity=Severity.HIGH, category="test"),
        ]

        results = [
            ModuleResult(module_name="test", score=50, findings=findings, metrics={}),
        ]

        score = scorer.calculate_score(results)

        # Critical should be first in key findings
        assert "CRITICAL" in score.key_findings[0]
        assert len(score.key_findings) <= 5

    def test_confidence_calculation(self, scorer):
        """Test confidence is calculated from data availability."""
        results_with_errors = [
            ModuleResult(module_name="tvl", score=50, findings=[], metrics={}, error="API failed"),
            ModuleResult(module_name="users", score=50, findings=[], metrics={}),
        ]

        results_clean = [
            ModuleResult(module_name="tvl", score=50, findings=[], metrics={}),
            ModuleResult(module_name="users", score=50, findings=[], metrics={}),
        ]

        score_with_errors = scorer.calculate_score(results_with_errors)
        score_clean = scorer.calculate_score(results_clean)

        assert score_clean.confidence > score_with_errors.confidence

    def test_empty_results(self, scorer):
        """Test handling of empty results."""
        score = scorer.calculate_score([])

        assert score.overall_score == 50
        assert score.confidence < 0.5
        assert "Insufficient data" in score.key_findings[0]

    def test_trust_level_boundaries(self, scorer):
        """Test trust level classification boundaries."""
        # Create results that produce specific scores
        def make_results(target_score):
            return [
                ModuleResult(module_name="tvl", score=target_score, findings=[], metrics={}),
            ]

        # Test each boundary
        assert scorer.calculate_score(make_results(85)).trust_level == TrustLevel.HIGH
        assert scorer.calculate_score(make_results(70)).trust_level == TrustLevel.MODERATE
        assert scorer.calculate_score(make_results(50)).trust_level == TrustLevel.LOW
        assert scorer.calculate_score(make_results(30)).trust_level == TrustLevel.VERY_LOW
        assert scorer.calculate_score(make_results(10)).trust_level == TrustLevel.CRITICAL

    def test_compare_protocols(self, scorer):
        """Test protocol comparison."""
        scores = {
            "Protocol A": TrustScore(
                overall_score=85,
                trust_level=TrustLevel.HIGH,
                module_scores={},
                module_weights={},
                key_findings=[],
                recommendation="Proceed",
                confidence=0.9,
            ),
            "Protocol B": TrustScore(
                overall_score=45,
                trust_level=TrustLevel.LOW,
                module_scores={},
                module_weights={},
                key_findings=["Issue found"],
                recommendation="Caution",
                confidence=0.8,
            ),
        }

        comparison = scorer.compare_protocols(scores)

        # Should be sorted by score descending
        assert comparison[0]["protocol"] == "Protocol A"
        assert comparison[1]["protocol"] == "Protocol B"
        assert "✅" in comparison[0]["recommendation"]
        assert "⚠️" in comparison[1]["recommendation"]

    def test_exploit_penalty_applied(self, scorer):
        """Test that hacked protocols score lower than clean ones."""
        results = [
            ModuleResult(module_name="tvl", score=85, findings=[], metrics={}),
            ModuleResult(module_name="users", score=85, findings=[], metrics={}),
            ModuleResult(module_name="redflags", score=85, findings=[], metrics={}),
        ]

        # Clean protocol (Aave)
        clean_score = scorer.calculate_score(results, protocol_slug="aave")

        # Hacked protocol (Euler)
        hacked_score = scorer.calculate_score(results, protocol_slug="euler")

        # Hacked should score lower due to exploit penalty
        assert hacked_score.overall_score < clean_score.overall_score
        assert hacked_score.exploit_penalty > 0
        assert clean_score.exploit_penalty == 0

    def test_hacked_protocol_scores_low(self, scorer):
        """Test that severely hacked protocols score in LOW range."""
        results = [
            ModuleResult(module_name="tvl", score=80, findings=[], metrics={}),
            ModuleResult(module_name="users", score=80, findings=[], metrics={}),
            ModuleResult(module_name="redflags", score=80, findings=[], metrics={}),
        ]

        # Ronin had a massive unrecovered hack
        ronin_score = scorer.calculate_score(results, protocol_slug="ronin")

        # Should not be HIGH trust level despite good module scores
        assert ronin_score.trust_level != TrustLevel.HIGH
        assert ronin_score.exploit_info is not None
        assert ronin_score.exploit_info["total_lost_usd"] > 0

    def test_recovered_exploit_lower_penalty(self, scorer):
        """Test that recovered exploits have lower penalty than unrecovered."""
        results = [
            ModuleResult(module_name="tvl", score=80, findings=[], metrics={}),
        ]

        # Euler was fully recovered
        euler_score = scorer.calculate_score(results, protocol_slug="euler")

        # Ronin was not recovered
        ronin_score = scorer.calculate_score(results, protocol_slug="ronin")

        # Euler should have lower penalty since funds were recovered
        assert euler_score.exploit_penalty < ronin_score.exploit_penalty

    def test_exploit_info_in_score(self, scorer):
        """Test that exploit info is included in score for hacked protocols."""
        results = [
            ModuleResult(module_name="tvl", score=80, findings=[], metrics={}),
        ]

        score = scorer.calculate_score(results, protocol_slug="euler")

        assert score.exploit_info is not None
        assert score.exploit_info["total_exploits"] >= 1
        assert score.exploit_info["total_lost_usd"] > 0
        assert "exploits" in score.exploit_info
