"""Orchestrator - coordinates all analysis modules and generates reports.

V2 Enhancements:
- Passes governance info to scorer
- Passes protocol reputation/category context
- Integrates governance detection from redflags module
"""

import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from liedetector.config import Chain
from liedetector.modules.base_module import ModuleResult
from liedetector.modules.redflags import RedFlagScanner
from liedetector.modules.tvl import TVLAnalyzer
from liedetector.modules.users import UserAnalyzer
from liedetector.resolver import ProtocolInfo, ProtocolResolver
from liedetector.scoring import TrustScore, TrustScorer

logger = logging.getLogger(__name__)


@dataclass
class AnalysisResult:
    """Complete analysis result for a protocol."""

    protocol: ProtocolInfo
    trust_score: TrustScore
    module_results: dict[str, ModuleResult]
    timestamp: datetime
    execution_time_ms: int
    chain: Chain
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """Convert to dictionary."""
        return {
            "protocol": {
                "name": self.protocol.name,
                "slug": self.protocol.slug,
                "category": self.protocol.category,
                "tvl": self.protocol.tvl,
            },
            "trust_score": self.trust_score.to_dict(),
            "module_results": {
                name: result.to_dict() for name, result in self.module_results.items()
            },
            "timestamp": self.timestamp.isoformat(),
            "execution_time_ms": self.execution_time_ms,
            "chain": self.chain.value,
            "errors": self.errors,
        }


class Orchestrator:
    """Orchestrates protocol analysis across all modules.

    Coordinates:
    - Protocol resolution
    - Parallel module execution
    - Score aggregation
    - Report generation
    """

    def __init__(
        self,
        chain: Chain = Chain.ETHEREUM,
        modules: Optional[list[str]] = None,
    ):
        """Initialize orchestrator.

        Args:
            chain: Target blockchain
            modules: List of modules to run (default: all)
        """
        self.chain = chain
        self._resolver = ProtocolResolver(chain)
        self._scorer = TrustScorer()

        # Available modules
        self._all_modules = {
            "tvl": TVLAnalyzer(chain),
            "users": UserAnalyzer(chain),
            "redflags": RedFlagScanner(chain),
        }

        # Select modules to run
        if modules:
            self._modules = {
                name: mod
                for name, mod in self._all_modules.items()
                if name in modules
            }
        else:
            self._modules = self._all_modules

        logger.info(f"Initialized orchestrator with modules: {list(self._modules.keys())}")

    async def analyze(self, identifier: str) -> AnalysisResult:
        """Run complete analysis on a protocol.

        Args:
            identifier: Protocol name, slug, or contract address

        Returns:
            AnalysisResult with all findings and scores
        """
        start_time = time.time()
        errors = []

        # Resolve protocol
        logger.info(f"Resolving protocol: {identifier}")
        try:
            protocol = self._resolver.resolve(identifier)
            logger.info(f"Resolved to: {protocol.name} (TVL: ${protocol.tvl:,.0f})")
        except Exception as e:
            logger.error(f"Failed to resolve protocol: {e}")
            raise ValueError(f"Could not resolve protocol: {identifier}") from e

        # Run all modules in parallel
        logger.info(f"Running {len(self._modules)} analysis modules...")
        module_results = await self._run_modules(protocol)

        # Collect errors
        for name, result in module_results.items():
            if result.error:
                errors.append(f"{name}: {result.error}")

        # V2: Extract governance info from redflags module
        governance_info = self._extract_governance_info(module_results)

        # Calculate overall trust score with V2 context
        results_list = list(module_results.values())
        trust_score = self._scorer.calculate_score(
            results_list,
            protocol_slug=protocol.slug,
            protocol_category=protocol.category,
            governance_info=governance_info,
        )

        execution_time = int((time.time() - start_time) * 1000)

        logger.info(
            f"Analysis complete. Score: {trust_score.overall_score}/100 "
            f"({trust_score.trust_level.value}) in {execution_time}ms"
        )
        if trust_score.reputation_bonus > 0:
            logger.info(f"  Reputation bonus: +{trust_score.reputation_bonus}")
        if trust_score.governance_modifier != 0:
            logger.info(f"  Governance modifier: {trust_score.governance_modifier:+d}")

        return AnalysisResult(
            protocol=protocol,
            trust_score=trust_score,
            module_results=module_results,
            timestamp=datetime.utcnow(),
            execution_time_ms=execution_time,
            chain=self.chain,
            errors=errors,
        )

    async def _run_modules(
        self, protocol: ProtocolInfo
    ) -> dict[str, ModuleResult]:
        """Run all modules in parallel.

        Args:
            protocol: Resolved protocol info

        Returns:
            Dict mapping module name to result
        """
        tasks = {}
        for name, module in self._modules.items():
            tasks[name] = asyncio.create_task(
                self._run_module_safe(name, module, protocol)
            )

        results = {}
        for name, task in tasks.items():
            results[name] = await task

        return results

    async def _run_module_safe(
        self,
        name: str,
        module,
        protocol: ProtocolInfo,
    ) -> ModuleResult:
        """Run a module with error handling.

        Args:
            name: Module name
            module: Module instance
            protocol: Protocol info

        Returns:
            ModuleResult (or error result)
        """
        try:
            logger.debug(f"Starting module: {name}")
            result = await module.analyze(protocol)
            logger.debug(f"Completed module: {name} (score: {result.score})")
            return result
        except Exception as e:
            logger.exception(f"Module {name} failed: {e}")
            return ModuleResult(
                module_name=name,
                score=0,
                findings=[],
                metrics={},
                error=str(e),
            )

    async def analyze_batch(
        self,
        identifiers: list[str],
        max_concurrent: int = 3,
    ) -> list[AnalysisResult]:
        """Analyze multiple protocols.

        Args:
            identifiers: List of protocol identifiers
            max_concurrent: Maximum concurrent analyses

        Returns:
            List of analysis results
        """
        semaphore = asyncio.Semaphore(max_concurrent)

        async def analyze_with_semaphore(identifier: str) -> Optional[AnalysisResult]:
            async with semaphore:
                try:
                    return await self.analyze(identifier)
                except Exception as e:
                    logger.error(f"Failed to analyze {identifier}: {e}")
                    return None

        tasks = [analyze_with_semaphore(id) for id in identifiers]
        results = await asyncio.gather(*tasks)

        return [r for r in results if r is not None]

    def compare(self, results: list[AnalysisResult]) -> list[dict]:
        """Compare analysis results across protocols.

        Args:
            results: List of analysis results

        Returns:
            Sorted comparison list
        """
        scores = {r.protocol.name: r.trust_score for r in results}
        return self._scorer.compare_protocols(scores)

    def get_available_modules(self) -> list[dict]:
        """Get list of available analysis modules.

        Returns:
            List of module info dicts
        """
        return [
            {
                "name": name,
                "description": module.description,
                "weight": module.weight,
            }
            for name, module in self._all_modules.items()
        ]

    def _extract_governance_info(
        self, module_results: dict[str, ModuleResult]
    ) -> Optional[dict]:
        """Extract governance info from redflags module results.

        Args:
            module_results: All module results

        Returns:
            Governance info dict or None
        """
        redflags = module_results.get("redflags")
        if not redflags or redflags.error:
            return None

        metrics = redflags.metrics
        contracts_metrics = metrics.get("contracts", {})

        # Check if governance info is available
        governance_info = contracts_metrics.get("governance_info")
        if governance_info:
            return governance_info

        # Fallback: construct from available data
        has_dao = contracts_metrics.get("has_dao_governance", False)
        has_timelock = contracts_metrics.get("has_timelock", False)

        if has_dao:
            return {
                "type": "dao_timelock" if has_timelock else "governor",
                "score_modifier": 20 if has_timelock else 15,
                "is_multisig": False,
                "timelock_hours": None,
            }
        elif has_timelock:
            return {
                "type": "timelock",
                "score_modifier": 5,
                "is_multisig": False,
                "timelock_hours": None,
            }
        elif contracts_metrics.get("eoa_admins", 0) > 0:
            return {
                "type": "eoa",
                "score_modifier": -20,
                "is_multisig": False,
                "timelock_hours": None,
            }

        return None


async def quick_analyze(identifier: str, chain: Chain = Chain.ETHEREUM) -> AnalysisResult:
    """Convenience function for quick protocol analysis.

    Args:
        identifier: Protocol name, slug, or address
        chain: Target chain

    Returns:
        AnalysisResult
    """
    orchestrator = Orchestrator(chain)
    return await orchestrator.analyze(identifier)
