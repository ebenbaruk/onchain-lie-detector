"""Tests for trusted protocols registry."""

import pytest

from liedetector.data.trusted_protocols import (
    TRUSTED_PROTOCOLS,
    TIER_BONUS,
    ProtocolTier,
    TrustedProtocolInfo,
    get_protocol_tier,
    get_protocol_info,
    get_tier_bonus,
    is_trusted_protocol,
    get_expected_governance,
    get_expected_timelock,
)


class TestProtocolTiers:
    """Test protocol tier functionality."""

    def test_blue_chip_protocols(self):
        """Test that blue chip protocols are identified correctly."""
        blue_chip_protocols = ["aave", "uniswap", "compound", "makerdao", "lido"]

        for slug in blue_chip_protocols:
            tier = get_protocol_tier(slug)
            assert tier == ProtocolTier.BLUE_CHIP, f"{slug} should be blue chip"

    def test_unknown_protocol(self):
        """Test that unknown protocols return UNKNOWN tier."""
        tier = get_protocol_tier("totally-fake-protocol-xyz")
        assert tier == ProtocolTier.UNKNOWN

    def test_partial_match(self):
        """Test that partial matches work."""
        # aave-v3 should match aave
        tier = get_protocol_tier("aave-v3")
        assert tier == ProtocolTier.BLUE_CHIP

    def test_case_insensitive(self):
        """Test that lookup is case insensitive."""
        tier = get_protocol_tier("AAVE")
        assert tier == ProtocolTier.BLUE_CHIP

    def test_whitespace_handling(self):
        """Test that whitespace is handled."""
        tier = get_protocol_tier("  aave  ")
        assert tier == ProtocolTier.BLUE_CHIP


class TestTierBonus:
    """Test tier bonus calculation."""

    def test_blue_chip_bonus(self):
        """Test blue chip bonus is correct."""
        bonus = get_tier_bonus("aave")
        assert bonus == 15

    def test_established_bonus(self):
        """Test established tier bonus."""
        bonus = get_tier_bonus("gmx")
        assert bonus == 10

    def test_growing_bonus(self):
        """Test growing tier bonus."""
        bonus = get_tier_bonus("aerodrome")
        assert bonus == 5

    def test_unknown_no_bonus(self):
        """Test unknown protocols get no bonus."""
        bonus = get_tier_bonus("fake-protocol")
        assert bonus == 0

    def test_all_tiers_have_bonuses(self):
        """Test that all tiers have defined bonuses."""
        for tier in ProtocolTier:
            assert tier in TIER_BONUS


class TestProtocolInfo:
    """Test protocol info retrieval."""

    def test_get_protocol_info_aave(self):
        """Test getting Aave protocol info."""
        info = get_protocol_info("aave")

        assert info is not None
        assert info.name == "Aave"
        assert info.tier == ProtocolTier.BLUE_CHIP
        assert info.governance == "dao"
        assert info.timelock_hours == 24
        assert "ethereum" in info.chains

    def test_get_protocol_info_none_for_unknown(self):
        """Test that unknown protocols return None."""
        info = get_protocol_info("fake-protocol")
        assert info is None

    def test_is_trusted_protocol(self):
        """Test trusted protocol check."""
        assert is_trusted_protocol("aave") == True
        assert is_trusted_protocol("fake-protocol") == False


class TestExpectedGovernance:
    """Test expected governance lookup."""

    def test_aave_dao(self):
        """Test that Aave has DAO governance."""
        governance = get_expected_governance("aave")
        assert governance == "dao"

    def test_gmx_multisig(self):
        """Test that GMX has multisig governance."""
        governance = get_expected_governance("gmx")
        assert governance == "multisig"

    def test_unknown_returns_none(self):
        """Test unknown protocols return None."""
        governance = get_expected_governance("fake-protocol")
        assert governance is None


class TestExpectedTimelock:
    """Test expected timelock lookup."""

    def test_aave_timelock(self):
        """Test Aave timelock hours."""
        timelock = get_expected_timelock("aave")
        assert timelock == 24

    def test_uniswap_timelock(self):
        """Test Uniswap timelock hours."""
        timelock = get_expected_timelock("uniswap")
        assert timelock == 48

    def test_unknown_returns_none(self):
        """Test unknown protocols return None."""
        timelock = get_expected_timelock("fake-protocol")
        assert timelock is None


class TestTrustedProtocolsRegistry:
    """Test the registry data quality."""

    def test_all_protocols_have_required_fields(self):
        """Test that all protocols have required fields."""
        for slug, info in TRUSTED_PROTOCOLS.items():
            assert isinstance(info, TrustedProtocolInfo)
            assert info.slug == slug
            assert info.name
            assert isinstance(info.tier, ProtocolTier)
            assert info.governance in ("dao", "multisig", "foundation")
            assert isinstance(info.audits, int)
            assert info.audits >= 0
            assert info.category
            assert isinstance(info.chains, list)
            assert len(info.chains) > 0

    def test_blue_chip_has_dao_or_multisig(self):
        """Test that blue chip protocols have proper governance."""
        for slug, info in TRUSTED_PROTOCOLS.items():
            if info.tier == ProtocolTier.BLUE_CHIP:
                assert info.governance in ("dao", "multisig"), f"{slug} should have proper governance"

    def test_timelock_is_reasonable(self):
        """Test that timelock values are reasonable."""
        for slug, info in TRUSTED_PROTOCOLS.items():
            if info.timelock_hours is not None:
                assert 1 <= info.timelock_hours <= 336, f"{slug} has unreasonable timelock"  # 1h to 2 weeks

    def test_no_duplicate_slugs(self):
        """Test that there are no duplicate slugs."""
        slugs = list(TRUSTED_PROTOCOLS.keys())
        assert len(slugs) == len(set(slugs))
