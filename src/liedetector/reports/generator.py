"""Report generator - creates markdown trust reports."""

import logging
from datetime import datetime
from pathlib import Path
from typing import Optional

from jinja2 import Environment, FileSystemLoader, select_autoescape

from liedetector.orchestrator import AnalysisResult
from liedetector.scoring import TrustLevel

logger = logging.getLogger(__name__)

# Get template directory
TEMPLATE_DIR = Path(__file__).parent / "templates"


class ReportGenerator:
    """Generates markdown trust reports from analysis results."""

    def __init__(self, template_dir: Optional[Path] = None):
        """Initialize report generator.

        Args:
            template_dir: Custom template directory
        """
        self._template_dir = template_dir or TEMPLATE_DIR

        # Initialize Jinja2 environment
        self._env = Environment(
            loader=FileSystemLoader(str(self._template_dir)),
            autoescape=select_autoescape(["html", "xml"]),
            trim_blocks=True,
            lstrip_blocks=True,
        )

        # Add custom filters
        self._env.filters["format_number"] = self._format_number
        self._env.filters["format_percentage"] = self._format_percentage
        self._env.filters["format_eth"] = self._format_eth
        self._env.filters["severity_emoji"] = self._severity_emoji
        self._env.filters["trust_level_emoji"] = self._trust_level_emoji

    def generate(self, result: AnalysisResult) -> str:
        """Generate markdown report from analysis result.

        Args:
            result: Complete analysis result

        Returns:
            Markdown string
        """
        try:
            template = self._env.get_template("trust_report.md.j2")
            return template.render(
                result=result,
                protocol=result.protocol,
                score=result.trust_score,
                modules=result.module_results,
                timestamp=result.timestamp,
                generated_at=datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC"),
            )
        except Exception as e:
            logger.warning(f"Template rendering failed, using fallback: {e}")
            return self._generate_fallback(result)

    def generate_to_file(self, result: AnalysisResult, output_path: Path) -> Path:
        """Generate report and save to file.

        Args:
            result: Analysis result
            output_path: Output file path

        Returns:
            Path to generated file
        """
        content = self.generate(result)

        output_path = Path(output_path)
        output_path.parent.mkdir(parents=True, exist_ok=True)

        with open(output_path, "w") as f:
            f.write(content)

        logger.info(f"Report saved to: {output_path}")
        return output_path

    def generate_summary(self, results: list[AnalysisResult]) -> str:
        """Generate summary report for multiple protocols.

        Args:
            results: List of analysis results

        Returns:
            Markdown summary
        """
        lines = [
            "# Protocol Trust Summary",
            f"\n**Generated:** {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}",
            f"\n**Protocols Analyzed:** {len(results)}",
            "\n---\n",
            "| Protocol | Score | Trust Level | Key Concern |",
            "|----------|-------|-------------|-------------|",
        ]

        # Sort by score descending
        sorted_results = sorted(
            results, key=lambda r: r.trust_score.overall_score, reverse=True
        )

        for r in sorted_results:
            score = r.trust_score
            emoji = self._trust_level_emoji(score.trust_level.value)
            key_finding = score.key_findings[0][:50] + "..." if score.key_findings else "None"

            lines.append(
                f"| {r.protocol.name} | {score.overall_score}/100 | "
                f"{emoji} {score.trust_level.value} | {key_finding} |"
            )

        lines.append("\n---\n")
        lines.append("## Recommendations\n")

        for r in sorted_results:
            emoji = "✅" if r.trust_score.is_trustworthy else "⚠️"
            lines.append(f"- **{r.protocol.name}**: {emoji} {r.trust_score.recommendation}")

        return "\n".join(lines)

    def _generate_fallback(self, result: AnalysisResult) -> str:
        """Generate basic report without templates.

        Args:
            result: Analysis result

        Returns:
            Basic markdown report
        """
        lines = [
            f"# Trust Report: {result.protocol.name}",
            "",
            f"**Generated:** {datetime.utcnow().strftime('%Y-%m-%d %H:%M UTC')}",
            f"**Chain:** {result.chain.value.capitalize()}",
            f"**Overall Score:** {result.trust_score.overall_score}/100",
            f"**Trust Level:** {self._trust_level_emoji(result.trust_score.trust_level.value)} {result.trust_score.trust_level.value.upper()}",
            "",
            "---",
            "",
            "## Executive Summary",
            "",
            result.trust_score.recommendation,
            "",
            "### Key Findings",
            "",
        ]

        for finding in result.trust_score.key_findings:
            lines.append(f"- {finding}")

        lines.extend([
            "",
            "---",
            "",
            "## Module Scores",
            "",
        ])

        for name, module_result in result.module_results.items():
            lines.append(f"### {name.upper()} ({module_result.score}/100)")
            lines.append("")

            if module_result.error:
                lines.append(f"**Error:** {module_result.error}")
            else:
                for finding in module_result.findings[:5]:
                    emoji = self._severity_emoji(finding.severity.value)
                    lines.append(f"- {emoji} **{finding.title}**: {finding.description}")

            lines.append("")

        lines.extend([
            "---",
            "",
            f"*Analysis completed in {result.execution_time_ms}ms*",
        ])

        return "\n".join(lines)

    @staticmethod
    def _format_number(value: float) -> str:
        """Format large numbers with K/M/B suffixes."""
        if value is None:
            return "$0"
        if value >= 1e9:
            return f"${value / 1e9:.2f}B"
        elif value >= 1e6:
            return f"${value / 1e6:.2f}M"
        elif value >= 1e3:
            return f"${value / 1e3:.2f}K"
        return f"${value:.2f}"

    @staticmethod
    def _format_percentage(value: float) -> str:
        """Format percentage value."""
        return f"{value:.1f}%"

    @staticmethod
    def _format_eth(value: float) -> str:
        """Format ETH value."""
        return f"{value:.4f} ETH"

    @staticmethod
    def _severity_emoji(severity: str) -> str:
        """Get emoji for severity level."""
        emojis = {
            "critical": "🔴",
            "high": "🟠",
            "medium": "🟡",
            "low": "🟢",
            "info": "ℹ️",
        }
        return emojis.get(severity.lower(), "•")

    @staticmethod
    def _trust_level_emoji(level: str) -> str:
        """Get emoji for trust level."""
        emojis = {
            "high": "✅",
            "moderate": "🟡",
            "low": "🟠",
            "very_low": "🔴",
            "critical": "⛔",
        }
        return emojis.get(level.lower(), "❓")
