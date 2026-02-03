"""Unified scoring system for trust reports.

V2 Enhancements:
- Governance-aware scoring (DAO/timelock bonuses)
- Protocol reputation bonuses (blue-chip protocols)
- Category-specific thresholds (lending vs DEX vs bridge)
- API resilience (UNKNOWN status handling)
"""

import logging
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional

from liedetector.modules.base_module import ModuleResult, Severity

logger = logging.getLogger(__name__)


class TrustLevel(str, Enum):
    """Overall trust level classification."""

    HIGH = "high"  # 80-98 (max score is 98)
    MODERATE = "moderate"  # 60-79
    LOW = "low"  # 40-59
    VERY_LOW = "very_low"  # 20-39
    CRITICAL = "critical"  # 0-19


@dataclass
class TrustScore:
    """Comprehensive trust score with breakdown."""

    overall_score: float  # 0-100
    trust_level: TrustLevel
    module_scores: dict[str, float]
    module_weights: dict[str, float]
    key_findings: list[str]
    recommendation: str
    confidence: float  # How confident we are in the score (0-1)
    # V2 additions
    reputation_bonus: int = 0
    governance_modifier: int = 0
    category_context: Optional[dict] = None
    governance_info: Optional[dict] = None
    # V3 additions
    exploit_penalty: int = 0
    exploit_info: Optional[dict] = None

    @property
    def is_trustworthy(self) -> bool:
        """Check if protocol passes minimum trust threshold."""
        return self.overall_score >= 60

    @property
    def has_critical_issues(self) -> bool:
        """Check if any critical issues exist."""
        return self.trust_level == TrustLevel.CRITICAL

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "overall_score": self.overall_score,
            "trust_level": self.trust_level.value,
            "module_scores": self.module_scores,
            "module_weights": self.module_weights,
            "key_findings": self.key_findings,
            "recommendation": self.recommendation,
            "confidence": self.confidence,
            "reputation_bonus": self.reputation_bonus,
            "governance_modifier": self.governance_modifier,
            "category_context": self.category_context,
            "governance_info": self.governance_info,
            "exploit_penalty": self.exploit_penalty,
            "exploit_info": self.exploit_info,
        }


class TrustScorer:
    """Calculates unified trust scores from module results.

    Scoring methodology:
    1. Each module provides a score (0-100)
    2. Modules have weights based on importance
    3. Critical findings apply additional penalties
    4. Final score is weighted average with adjustments

    V2 Enhancements:
    - Reputation bonuses for established protocols
    - Governance modifiers (DAO +20, EOA -20)
    - Category-aware threshold adjustments
    """

    # Maximum possible score (no protocol gets a perfect 100)
    MAX_SCORE = 98

    # Default module weights (importance multipliers)
    DEFAULT_WEIGHTS = {
        "tvl": 1.5,  # TVL authenticity is crucial
        "users": 1.2,  # User quality matters
        "redflags": 1.3,  # Security is important
    }

    # Severity penalties (applied to overall score)
    # V3: Increased penalties for better differentiation
    SEVERITY_PENALTIES = {
        Severity.CRITICAL: 20,  # Was 15
        Severity.HIGH: 10,  # Was 8
        Severity.MEDIUM: 5,  # Was 3
        Severity.LOW: 2,  # Was 1
        Severity.INFO: 0,
    }

    def __init__(self, weights: Optional[dict[str, float]] = None):
        """Initialize scorer.

        Args:
            weights: Optional custom module weights
        """
        self.weights = weights or self.DEFAULT_WEIGHTS
        self._trusted_protocols = None
        self._category_profiles = None

    def calculate_score(
        self,
        results: list[ModuleResult],
        protocol_slug: Optional[str] = None,
        protocol_category: Optional[str] = None,
        governance_info: Optional[dict] = None,
    ) -> TrustScore:
        """Calculate comprehensive trust score from module results.

        Args:
            results: List of module analysis results
            protocol_slug: Protocol identifier for reputation lookup
            protocol_category: Protocol category for threshold adjustment
            governance_info: Governance detection results

        Returns:
            TrustScore with overall assessment
        """
        if not results:
            return self._empty_score()

        # Extract module scores and weights
        module_scores = {}
        module_weights = {}
        all_findings = []

        for result in results:
            module_scores[result.module_name] = result.score
            module_weights[result.module_name] = self.weights.get(
                result.module_name, 1.0
            )
            all_findings.extend(result.findings)

        # Calculate weighted average
        total_weight = sum(module_weights.values())
        weighted_sum = sum(
            module_scores[m] * module_weights[m] for m in module_scores
        )
        base_score = weighted_sum / total_weight if total_weight > 0 else 50

        # Apply global penalties for critical findings
        penalty = self._calculate_global_penalty(all_findings)
        adjusted_score = max(0, min(self.MAX_SCORE, base_score - penalty))

        # V3: Apply exploit penalty (BEFORE reputation bonus)
        exploit_penalty = 0
        exploit_info = None
        if protocol_slug:
            exploit_penalty, exploit_info = self._get_exploit_penalty(protocol_slug)
            adjusted_score = max(0, adjusted_score - exploit_penalty)

        # V2: Apply reputation bonus (AFTER exploit penalty)
        reputation_bonus = 0
        if protocol_slug:
            reputation_bonus = self._get_reputation_bonus(protocol_slug)
            adjusted_score = min(self.MAX_SCORE, adjusted_score + reputation_bonus)

        # V2: Apply governance modifier
        governance_modifier = 0
        governance_dict = None
        if governance_info:
            governance_modifier = governance_info.get("score_modifier", 0)
            adjusted_score = max(0, min(self.MAX_SCORE, adjusted_score + governance_modifier))
            governance_dict = governance_info

        # V2: Get category context
        category_context = None
        if protocol_category:
            category_context = self._get_category_context(
                protocol_category, results
            )

        # Ensure score stays in bounds (0 to MAX_SCORE)
        adjusted_score = max(0, min(self.MAX_SCORE, adjusted_score))

        # Determine trust level
        trust_level = self._classify_trust_level(adjusted_score)

        # Extract key findings (top 5 by severity)
        key_findings = self._extract_key_findings(all_findings)

        # Generate recommendation
        recommendation = self._generate_recommendation(
            adjusted_score, trust_level, key_findings
        )

        # Calculate confidence based on data availability
        confidence = self._calculate_confidence(results)

        return TrustScore(
            overall_score=round(adjusted_score, 1),
            trust_level=trust_level,
            module_scores={k: round(v, 1) for k, v in module_scores.items()},
            module_weights=module_weights,
            key_findings=key_findings,
            recommendation=recommendation,
            confidence=confidence,
            reputation_bonus=reputation_bonus,
            governance_modifier=governance_modifier,
            category_context=category_context,
            governance_info=governance_dict,
            exploit_penalty=exploit_penalty,
            exploit_info=exploit_info,
        )

    def _get_reputation_bonus(self, protocol_slug: str) -> int:
        """Get reputation bonus for a protocol.

        Args:
            protocol_slug: Protocol identifier

        Returns:
            Bonus points (0-15)
        """
        try:
            from liedetector.data.trusted_protocols import get_tier_bonus
            return get_tier_bonus(protocol_slug)
        except ImportError:
            logger.debug("trusted_protocols module not available")
            return 0

    def _get_exploit_penalty(self, protocol_slug: str) -> tuple[int, Optional[dict]]:
        """Get exploit penalty for a protocol based on hack history.

        V3 Feature: Applies penalties for protocols with known exploits/hacks.

        Args:
            protocol_slug: Protocol identifier

        Returns:
            Tuple of (penalty points, exploit summary dict or None)
        """
        try:
            from liedetector.data.exploit_history import (
                calculate_exploit_penalty,
                get_exploit_summary,
            )
            penalty = calculate_exploit_penalty(protocol_slug)
            summary = get_exploit_summary(protocol_slug)
            return penalty, summary
        except ImportError:
            logger.debug("exploit_history module not available")
            return 0, None

    def _get_category_context(
        self, category: str, results: list[ModuleResult]
    ) -> Optional[dict]:
        """Get category context for scoring.

        Args:
            category: Protocol category
            results: Module results

        Returns:
            Category context dict or None
        """
        try:
            from liedetector.scoring.category_profiles import get_category_context

            # Collect metrics from results
            metrics = {}
            for result in results:
                if result.module_name == "tvl":
                    metrics["concentration"] = result.metrics.get("concentration", {})
                elif result.module_name == "users":
                    metrics["engagement"] = result.metrics.get("engagement", {})
                    metrics["sybil"] = result.metrics.get("sybil", {})

            return get_category_context(category, metrics)
        except ImportError:
            logger.debug("category_profiles module not available")
            return None

    def _calculate_global_penalty(self, findings: list) -> float:
        """Calculate additional penalty for severe findings.

        V3: Increased cap to 60, added death spiral for 3+ criticals.

        Args:
            findings: All findings from all modules

        Returns:
            Penalty to subtract from score
        """
        penalty = 0

        # Count findings by severity
        critical_count = sum(1 for f in findings if f.severity == Severity.CRITICAL)
        high_count = sum(1 for f in findings if f.severity == Severity.HIGH)

        # Apply diminishing penalties for multiple findings
        # First critical is full penalty, subsequent are reduced
        for i in range(critical_count):
            penalty += self.SEVERITY_PENALTIES[Severity.CRITICAL] * (0.7 ** i)

        for i in range(high_count):
            penalty += self.SEVERITY_PENALTIES[Severity.HIGH] * (0.8 ** i)

        # V3: Death spiral - flat penalty for 3+ critical findings
        if critical_count >= 3:
            penalty += 20

        return min(60, penalty)  # V3: Increased cap from 50 to 60

    def _classify_trust_level(self, score: float) -> TrustLevel:
        """Classify trust level based on score.

        Args:
            score: Overall score (0-100)

        Returns:
            TrustLevel enum
        """
        if score >= 80:
            return TrustLevel.HIGH
        elif score >= 60:
            return TrustLevel.MODERATE
        elif score >= 40:
            return TrustLevel.LOW
        elif score >= 20:
            return TrustLevel.VERY_LOW
        else:
            return TrustLevel.CRITICAL

    def _extract_key_findings(self, findings: list, max_findings: int = 5) -> list[str]:
        """Extract most important findings.

        Args:
            findings: All findings
            max_findings: Maximum to return

        Returns:
            List of key finding descriptions
        """
        # Sort by severity
        severity_order = {
            Severity.CRITICAL: 0,
            Severity.HIGH: 1,
            Severity.MEDIUM: 2,
            Severity.LOW: 3,
            Severity.INFO: 4,
        }

        sorted_findings = sorted(
            findings,
            key=lambda f: severity_order.get(f.severity, 5),
        )

        key_findings = []
        for f in sorted_findings[:max_findings]:
            prefix = f"[{f.severity.value.upper()}]"
            key_findings.append(f"{prefix} {f.title}: {f.description[:100]}")

        return key_findings

    def _generate_recommendation(
        self,
        score: float,
        trust_level: TrustLevel,
        key_findings: list[str],
    ) -> str:
        """Generate actionable recommendation.

        Args:
            score: Overall score
            trust_level: Trust classification
            key_findings: Top findings

        Returns:
            Recommendation string
        """
        if trust_level == TrustLevel.HIGH:
            return (
                "Protocol appears trustworthy based on analysis. "
                "Proceed with standard due diligence."
            )
        elif trust_level == TrustLevel.MODERATE:
            return (
                "Protocol shows moderate trust signals. "
                "Investigate flagged items before proceeding."
            )
        elif trust_level == TrustLevel.LOW:
            return (
                "Protocol has significant concerns. "
                "Conduct thorough investigation of all red flags before any engagement."
            )
        elif trust_level == TrustLevel.VERY_LOW:
            return (
                "Protocol shows multiple warning signs. "
                "High risk - proceed only with extreme caution and limited exposure."
            )
        else:  # CRITICAL
            return (
                "Protocol has critical red flags. "
                "NOT RECOMMENDED - significant risk of loss. Avoid engagement."
            )

    def _calculate_confidence(self, results: list[ModuleResult]) -> float:
        """Calculate confidence in the score based on data quality.

        Args:
            results: Module results

        Returns:
            Confidence score (0-1)
        """
        if not results:
            return 0

        # Factors affecting confidence:
        # 1. Number of modules that ran successfully
        # 2. Modules with errors reduce confidence
        # 3. Modules with limited data reduce confidence

        successful_modules = sum(1 for r in results if r.error is None)
        total_modules = len(results)

        base_confidence = successful_modules / total_modules

        # Check for "limited data" indicators in metrics
        limited_data_count = 0
        for result in results:
            if result.metrics.get("data_available") is False:
                limited_data_count += 1

        data_penalty = limited_data_count * 0.1

        return max(0.2, min(1.0, base_confidence - data_penalty))

    def _empty_score(self) -> TrustScore:
        """Return empty/default score."""
        return TrustScore(
            overall_score=50,
            trust_level=TrustLevel.MODERATE,
            module_scores={},
            module_weights={},
            key_findings=["Insufficient data for analysis"],
            recommendation="Could not perform complete analysis. Manual review required.",
            confidence=0.1,
            reputation_bonus=0,
            governance_modifier=0,
            category_context=None,
            governance_info=None,
            exploit_penalty=0,
            exploit_info=None,
        )

    def compare_protocols(
        self,
        scores: dict[str, TrustScore],
    ) -> list[dict]:
        """Compare trust scores across protocols.

        Args:
            scores: Dict mapping protocol name to TrustScore

        Returns:
            Sorted list of protocol comparisons
        """
        comparisons = []

        for name, score in scores.items():
            comparisons.append({
                "protocol": name,
                "score": score.overall_score,
                "trust_level": score.trust_level.value,
                "key_concern": score.key_findings[0] if score.key_findings else None,
                "recommendation": "✅ Proceed" if score.is_trustworthy else "⚠️ Caution",
            })

        return sorted(comparisons, key=lambda x: x["score"], reverse=True)
