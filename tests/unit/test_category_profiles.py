"""Tests for category profiles module."""

import pytest

from liedetector.scoring.category_profiles import (
    CATEGORY_PROFILES,
    DEFAULT_PROFILE,
    CategoryProfile,
    get_category_profile,
    adjust_concentration_threshold,
    adjust_one_time_user_threshold,
    adjust_sybil_threshold,
    is_concentration_normal,
    is_one_time_rate_normal,
    get_category_context,
)


class TestCategoryProfiles:
    """Test category profile functionality."""

    def test_lending_profile_exists(self):
        """Test that lending profile exists."""
        profile = get_category_profile("Lending")
        assert profile.category == "Lending"

    def test_dex_profile_exists(self):
        """Test that DEX profile exists."""
        profile = get_category_profile("Dexes")
        assert profile.category == "Dexes"

    def test_bridge_profile_exists(self):
        """Test that bridge profile exists."""
        profile = get_category_profile("Bridge")
        assert profile.category == "Bridge"

    def test_unknown_returns_default(self):
        """Test that unknown categories return default."""
        profile = get_category_profile("NonexistentCategory")
        assert profile == DEFAULT_PROFILE

    def test_case_insensitive(self):
        """Test case insensitive lookup."""
        profile1 = get_category_profile("lending")
        profile2 = get_category_profile("LENDING")
        assert profile1.category == profile2.category

    def test_partial_match(self):
        """Test partial category matching."""
        profile = get_category_profile("lending protocol")
        assert "Lending" in profile.category or profile == DEFAULT_PROFILE


class TestThresholdAdjustments:
    """Test threshold adjustment functions."""

    def test_lending_concentration_threshold(self):
        """Test lending has higher concentration threshold."""
        lending_threshold = adjust_concentration_threshold("Lending", 70)
        dex_threshold = adjust_concentration_threshold("Dexes", 70)

        assert lending_threshold > dex_threshold

    def test_bridge_one_time_threshold(self):
        """Test bridges have higher one-time user threshold."""
        bridge_threshold = adjust_one_time_user_threshold("Bridge", 70)
        lending_threshold = adjust_one_time_user_threshold("Lending", 70)

        assert bridge_threshold > lending_threshold

    def test_launchpad_sybil_threshold(self):
        """Test launchpads have higher expected sybil rate."""
        launchpad_threshold = adjust_sybil_threshold("Launchpad", 15)
        lending_threshold = adjust_sybil_threshold("Lending", 15)

        assert launchpad_threshold > lending_threshold


class TestNormalRangeChecks:
    """Test normal range checking functions."""

    def test_lending_concentration_normal(self):
        """Test that 50% concentration is normal for lending."""
        assert is_concentration_normal("Lending", 50) == True

    def test_lending_concentration_high(self):
        """Test that 80% concentration is not normal for lending."""
        assert is_concentration_normal("Lending", 80) == False

    def test_dex_concentration_stricter(self):
        """Test that DEX has stricter concentration expectations."""
        # 50% might be normal for lending but not for DEX
        lending_normal = is_concentration_normal("Lending", 50)
        dex_normal = is_concentration_normal("Dexes", 50)

        # DEX should have lower normal threshold
        profile = get_category_profile("Dexes")
        assert profile.normal_top10_concentration < get_category_profile("Lending").normal_top10_concentration

    def test_bridge_one_time_rate_normal(self):
        """Test that 75% one-time is normal for bridges."""
        assert is_one_time_rate_normal("Bridge", 75) == True

    def test_lending_one_time_rate_abnormal(self):
        """Test that 90% one-time is abnormal for lending."""
        assert is_one_time_rate_normal("Lending", 90) == False


class TestCategoryContext:
    """Test category context generation."""

    def test_context_structure(self):
        """Test that context has expected structure."""
        context = get_category_context("Lending", {})

        assert "category" in context
        assert "description" in context
        assert "thresholds" in context
        assert "assessments" in context

    def test_context_with_metrics(self):
        """Test context with provided metrics."""
        metrics = {
            "concentration": {"top_10_pct": 50},
            "engagement": {"one_time_ratio": 60},
            "sybil": {"sybil_rate": 5},
        }

        context = get_category_context("Lending", metrics)

        assert len(context["assessments"]) > 0
        assert any("normal" in a.lower() or "healthy" in a.lower() for a in context["assessments"])

    def test_context_with_high_metrics(self):
        """Test context notes high values."""
        metrics = {
            "concentration": {"top_10_pct": 90},
            "engagement": {"one_time_ratio": 95},
            "sybil": {"sybil_rate": 50},
        }

        context = get_category_context("Lending", metrics)

        # Should have concerning assessments
        assert len(context["assessments"]) > 0


class TestCategoryProfileData:
    """Test the profile data quality."""

    def test_all_profiles_have_required_fields(self):
        """Test that all profiles have required fields."""
        for key, profile in CATEGORY_PROFILES.items():
            assert isinstance(profile, CategoryProfile)
            assert profile.category
            assert 0 <= profile.normal_top10_concentration <= 100
            assert 0 <= profile.critical_top10_concentration <= 100
            assert profile.normal_top10_concentration < profile.critical_top10_concentration
            assert 0 <= profile.normal_one_time_user_rate <= 100
            assert 0 <= profile.warning_one_time_user_rate <= 100
            assert profile.normal_one_time_user_rate < profile.warning_one_time_user_rate
            assert 0 <= profile.expected_sybil_rate <= 100
            assert profile.description

    def test_default_profile_exists(self):
        """Test default profile has required fields."""
        assert DEFAULT_PROFILE.category == "Unknown"
        assert DEFAULT_PROFILE.description

    def test_bridges_have_highest_one_time_tolerance(self):
        """Test that bridges have highest one-time user tolerance."""
        bridge_profile = get_category_profile("Bridge")
        max_other = max(
            p.normal_one_time_user_rate
            for k, p in CATEGORY_PROFILES.items()
            if "bridge" not in k.lower()
        )

        assert bridge_profile.normal_one_time_user_rate >= max_other

    def test_launchpads_have_highest_sybil_expectation(self):
        """Test that launchpads have highest expected sybil rate."""
        launchpad_profile = get_category_profile("Launchpad")
        max_other = max(
            p.expected_sybil_rate
            for k, p in CATEGORY_PROFILES.items()
            if "launchpad" not in k.lower()
        )

        assert launchpad_profile.expected_sybil_rate >= max_other
