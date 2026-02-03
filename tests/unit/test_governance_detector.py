"""Tests for governance detector module."""

import pytest
from unittest.mock import MagicMock, patch

from liedetector.config import Chain
from liedetector.modules.redflags.governance_detector import (
    GovernanceDetector,
    GovernanceType,
    GovernanceInfo,
    GOVERNANCE_MODIFIERS,
    KNOWN_GOVERNANCE,
)


class TestGovernanceDetector:
    """Test GovernanceDetector functionality."""

    @pytest.fixture
    def detector(self):
        """Create a governance detector with mocked providers."""
        with patch("liedetector.modules.redflags.governance_detector.EtherscanProvider"):
            with patch("liedetector.modules.redflags.governance_detector.RPCProvider"):
                detector = GovernanceDetector(Chain.ETHEREUM)
                detector._etherscan = MagicMock()
                detector._rpc = MagicMock()
                return detector

    def test_known_governance_aave(self, detector):
        """Test detection of known Aave governance."""
        # Aave Governance V2 address
        aave_gov = "0xec568fffba86c094cf06b22134b23074dfe2252c"

        result = detector.detect(aave_gov)

        assert result.governance_type == GovernanceType.DAO_TIMELOCK
        assert result.score_modifier == 20
        assert "Aave" in result.details.get("name", "")

    def test_eoa_detection(self, detector):
        """Test detection of EOA admin."""
        eoa_address = "0x1234567890123456789012345678901234567890"

        # Mock RPC to return empty code (EOA)
        detector._rpc.get_code.return_value = b""

        result = detector.detect(eoa_address)

        assert result.governance_type == GovernanceType.EOA
        assert result.is_multisig == False
        assert result.score_modifier == -20

    def test_unknown_address(self, detector):
        """Test handling of unknown addresses."""
        result = detector.detect("")

        assert result.governance_type == GovernanceType.UNKNOWN
        assert result.score_modifier == -10

    def test_governance_modifiers(self):
        """Test that all governance types have modifiers."""
        for gov_type in GovernanceType:
            assert gov_type in GOVERNANCE_MODIFIERS

    def test_score_modifiers_range(self):
        """Test that score modifiers are within expected range."""
        for gov_type, modifier in GOVERNANCE_MODIFIERS.items():
            assert -30 <= modifier <= 30

    def test_dao_timelock_has_highest_bonus(self):
        """Test that DAO + Timelock has the highest bonus."""
        max_modifier = max(GOVERNANCE_MODIFIERS.values())
        assert GOVERNANCE_MODIFIERS[GovernanceType.DAO_TIMELOCK] == max_modifier

    def test_eoa_has_penalty(self):
        """Test that EOA has a penalty."""
        assert GOVERNANCE_MODIFIERS[GovernanceType.EOA] < 0

    def test_known_governance_has_all_required_fields(self):
        """Test that known governance entries have required fields."""
        for address, info in KNOWN_GOVERNANCE.items():
            assert "type" in info
            assert "name" in info
            assert isinstance(info["type"], GovernanceType)


class TestGovernanceInfo:
    """Test GovernanceInfo dataclass."""

    def test_governance_info_creation(self):
        """Test creating GovernanceInfo."""
        info = GovernanceInfo(
            governance_type=GovernanceType.DAO_TIMELOCK,
            admin_address="0x1234",
            timelock_address="0x5678",
            governor_address="0x9abc",
            timelock_delay_hours=24.0,
            is_multisig=False,
            multisig_threshold=None,
            score_modifier=20,
            details={"name": "Test DAO"},
        )

        assert info.governance_type == GovernanceType.DAO_TIMELOCK
        assert info.timelock_delay_hours == 24.0
        assert info.score_modifier == 20

    def test_governance_info_defaults(self):
        """Test GovernanceInfo default values."""
        info = GovernanceInfo(
            governance_type=GovernanceType.UNKNOWN,
            admin_address=None,
            timelock_address=None,
            governor_address=None,
            timelock_delay_hours=None,
            is_multisig=False,
            multisig_threshold=None,
            score_modifier=0,
        )

        assert info.details == {}


class TestEvaluateGovernanceRisk:
    """Test governance risk evaluation."""

    @pytest.fixture
    def detector(self):
        """Create detector for testing."""
        with patch("liedetector.modules.redflags.governance_detector.EtherscanProvider"):
            with patch("liedetector.modules.redflags.governance_detector.RPCProvider"):
                return GovernanceDetector(Chain.ETHEREUM)

    def test_eoa_high_risk(self, detector):
        """Test that EOA governance is high risk."""
        info = GovernanceInfo(
            governance_type=GovernanceType.EOA,
            admin_address="0x1234",
            timelock_address=None,
            governor_address=None,
            timelock_delay_hours=None,
            is_multisig=False,
            multisig_threshold=None,
            score_modifier=-20,
        )

        result = detector.evaluate_governance_risk(info)

        assert result["risk_level"] == "high"
        assert len(result["issues"]) > 0

    def test_dao_low_risk(self, detector):
        """Test that DAO governance is low risk."""
        info = GovernanceInfo(
            governance_type=GovernanceType.DAO_TIMELOCK,
            admin_address="0x1234",
            timelock_address="0x5678",
            governor_address="0x9abc",
            timelock_delay_hours=48.0,
            is_multisig=False,
            multisig_threshold=None,
            score_modifier=20,
        )

        result = detector.evaluate_governance_risk(info)

        assert result["risk_level"] == "low"
        assert len(result["positives"]) > 0

    def test_multisig_has_positives(self, detector):
        """Test that multisig has positive notes."""
        info = GovernanceInfo(
            governance_type=GovernanceType.MULTISIG,
            admin_address="0x1234",
            timelock_address=None,
            governor_address=None,
            timelock_delay_hours=None,
            is_multisig=True,
            multisig_threshold="3/5",
            score_modifier=0,
        )

        result = detector.evaluate_governance_risk(info)

        assert result["risk_level"] == "low"
        assert any("3/5" in p for p in result["positives"])
