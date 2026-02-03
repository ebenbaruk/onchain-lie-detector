"""Base module for all analysis modules."""

import logging
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any, Optional

from liedetector.config import Chain
from liedetector.resolver import ProtocolInfo


class Severity(str, Enum):
    """Finding severity levels."""

    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"
    INFO = "info"


@dataclass
class Finding:
    """A single finding from analysis."""

    title: str
    description: str
    severity: Severity
    category: str
    evidence: dict[str, Any] = field(default_factory=dict)
    recommendations: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "title": self.title,
            "description": self.description,
            "severity": self.severity.value,
            "category": self.category,
            "evidence": self.evidence,
            "recommendations": self.recommendations,
            "links": self.links,
        }


@dataclass
class ModuleResult:
    """Result from a module analysis."""

    module_name: str
    score: float  # 0-100
    findings: list[Finding]
    metrics: dict[str, Any]
    raw_data: dict[str, Any] = field(default_factory=dict)
    execution_time_ms: int = 0
    error: Optional[str] = None
    timestamp: datetime = field(default_factory=datetime.utcnow)

    @property
    def has_critical(self) -> bool:
        """Check if any critical findings exist."""
        return any(f.severity == Severity.CRITICAL for f in self.findings)

    @property
    def has_high(self) -> bool:
        """Check if any high severity findings exist."""
        return any(f.severity == Severity.HIGH for f in self.findings)

    @property
    def finding_counts(self) -> dict[str, int]:
        """Get counts by severity."""
        counts = {s.value: 0 for s in Severity}
        for finding in self.findings:
            counts[finding.severity.value] += 1
        return counts

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "module_name": self.module_name,
            "score": self.score,
            "findings": [f.to_dict() for f in self.findings],
            "metrics": self.metrics,
            "execution_time_ms": self.execution_time_ms,
            "error": self.error,
            "timestamp": self.timestamp.isoformat(),
            "finding_counts": self.finding_counts,
        }


class BaseModule(ABC):
    """Base class for all analysis modules."""

    name: str = "base"
    description: str = "Base analysis module"
    weight: float = 1.0  # Weight for overall score calculation

    def __init__(self, chain: Chain = Chain.ETHEREUM):
        """Initialize module.

        Args:
            chain: Target blockchain
        """
        self.chain = chain
        self.logger = logging.getLogger(f"liedetector.modules.{self.name}")

    @abstractmethod
    async def analyze(self, protocol: ProtocolInfo) -> ModuleResult:
        """Run analysis on a protocol.

        Args:
            protocol: Resolved protocol information

        Returns:
            ModuleResult with findings and score
        """
        pass

    def _calculate_score(self, findings: list[Finding], base_score: float = 100) -> float:
        """Calculate module score based on findings.

        Args:
            findings: List of findings
            base_score: Starting score

        Returns:
            Score from 0-100
        """
        penalties = {
            Severity.CRITICAL: 30,
            Severity.HIGH: 15,
            Severity.MEDIUM: 8,
            Severity.LOW: 3,
            Severity.INFO: 0,
        }

        score = base_score
        for finding in findings:
            score -= penalties.get(finding.severity, 0)

        return max(0, min(100, score))

    def _create_finding(
        self,
        title: str,
        description: str,
        severity: Severity,
        category: Optional[str] = None,
        evidence: Optional[dict] = None,
        recommendations: Optional[list[str]] = None,
        links: Optional[list[str]] = None,
    ) -> Finding:
        """Helper to create a finding.

        Args:
            title: Finding title
            description: Detailed description
            severity: Severity level
            category: Category (defaults to module name)
            evidence: Supporting evidence
            recommendations: Suggested actions
            links: Related URLs

        Returns:
            Finding instance
        """
        return Finding(
            title=title,
            description=description,
            severity=severity,
            category=category or self.name,
            evidence=evidence or {},
            recommendations=recommendations or [],
            links=links or [],
        )

    def _error_result(self, error: str) -> ModuleResult:
        """Create an error result.

        Args:
            error: Error message

        Returns:
            ModuleResult with error
        """
        return ModuleResult(
            module_name=self.name,
            score=0,
            findings=[],
            metrics={},
            error=error,
        )
