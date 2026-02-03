"""CLI interface for Onchain Lie Detector."""

import asyncio
import logging
import sys
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.logging import RichHandler
from rich.panel import Panel
from rich.progress import Progress, SpinnerColumn, TextColumn
from rich.table import Table

from liedetector import __version__
from liedetector.config import Chain, get_settings
from liedetector.data.cache import CacheManager
from liedetector.orchestrator import AnalysisResult, Orchestrator
from liedetector.reports import ReportGenerator

# Initialize Typer app
app = typer.Typer(
    name="liedetector",
    help="Onchain Lie Detector - Trust Reports for Crypto Protocols",
    add_completion=False,
)

# Rich console for output
console = Console()

# Configure logging
def setup_logging(verbose: bool = False):
    """Configure logging with Rich handler."""
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(
        level=level,
        format="%(message)s",
        datefmt="[%X]",
        handlers=[RichHandler(console=console, show_path=False)],
    )


def print_banner():
    """Print the application banner."""
    banner = """
 ██▓     ██▓▓█████    ▓█████▄ ▓█████▄▄▄█████▓▓█████  ▄████▄  ▄▄▄█████▓ ▒█████   ██▀███
▓██▒    ▓██▒▓█   ▀    ▒██▀ ██▌▓█   ▀▓  ██▒ ▓▒▓█   ▀ ▒██▀ ▀█  ▓  ██▒ ▓▒▒██▒  ██▒▓██ ▒ ██▒
▒██░    ▒██▒▒███      ░██   █▌▒███  ▒ ▓██░ ▒░▒███   ▒▓█    ▄ ▒ ▓██░ ▒░▒██░  ██▒▓██ ░▄█ ▒
▒██░    ░██░▒▓█  ▄    ░▓█▄   ▌▒▓█  ▄░ ▓██▓ ░ ▒▓█  ▄ ▒▓▓▄ ▄██▒░ ▓██▓ ░ ▒██   ██░▒██▀▀█▄
░██████▒░██░░▒████▒   ░▒████▓ ░▒████▒ ▒██▒ ░ ░▒████▒▒ ▓███▀ ░  ▒██▒ ░ ░ ████▓▒░░██▓ ▒██▒
░ ▒░▓  ░░▓  ░░ ▒░ ░    ▒▒▓  ▒ ░░ ▒░ ░ ▒ ░░   ░░ ▒░ ░░ ░▒ ▒  ░  ▒ ░░   ░ ▒░▒░▒░ ░ ▒▓ ░▒▓░
    """
    console.print(banner, style="bold cyan")
    console.print(f"[dim]v{__version__} - Trust Reports for Crypto Protocols[/dim]\n")


def print_result(result: AnalysisResult):
    """Print analysis result to console."""
    score = result.trust_score

    # Determine color based on trust level
    colors = {
        "high": "green",
        "moderate": "yellow",
        "low": "orange3",
        "very_low": "red",
        "critical": "red bold",
    }
    color = colors.get(score.trust_level.value, "white")

    # Create summary panel
    summary = f"""
[bold]{result.protocol.name}[/bold]
Category: {result.protocol.category}
Chain: {result.chain.value.capitalize()}
Claimed TVL: ${result.protocol.tvl:,.0f}

[bold]Trust Score: [{color}]{score.overall_score}/100[/{color}][/bold]
Trust Level: [{color}]{score.trust_level.value.upper()}[/{color}]

{score.recommendation}
"""

    console.print(Panel(summary, title="Analysis Result", border_style=color))

    # Key findings table
    if score.key_findings:
        table = Table(title="Key Findings", show_header=True, header_style="bold")
        table.add_column("Finding", style="dim")

        for finding in score.key_findings:
            table.add_row(finding)

        console.print(table)

    # Module scores table
    table = Table(title="Module Scores", show_header=True, header_style="bold")
    table.add_column("Module")
    table.add_column("Score", justify="right")
    table.add_column("Findings", justify="right")

    for name, module_result in result.module_results.items():
        finding_count = len(module_result.findings)
        table.add_row(
            name.capitalize(),
            f"{module_result.score}/100",
            str(finding_count),
        )

    console.print(table)

    # Execution info
    console.print(
        f"\n[dim]Analysis completed in {result.execution_time_ms}ms "
        f"(confidence: {score.confidence * 100:.0f}%)[/dim]"
    )


@app.command()
def analyze(
    protocol: str = typer.Argument(..., help="Protocol name, slug, or contract address"),
    chain: str = typer.Option("ethereum", "--chain", "-c", help="Blockchain (ethereum, base)"),
    output: Optional[Path] = typer.Option(None, "--output", "-o", help="Save report to file"),
    modules: Optional[str] = typer.Option(None, "--modules", "-m", help="Modules to run (comma-separated)"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose output"),
    json_output: bool = typer.Option(False, "--json", help="Output as JSON"),
):
    """Analyze a protocol and generate a trust report."""
    setup_logging(verbose)

    if not json_output:
        print_banner()

    # Parse chain
    try:
        target_chain = Chain(chain.lower())
    except ValueError:
        console.print(f"[red]Invalid chain: {chain}. Use 'ethereum' or 'base'.[/red]")
        raise typer.Exit(1)

    # Parse modules
    module_list = None
    if modules:
        module_list = [m.strip() for m in modules.split(",")]

    # Run analysis
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
        transient=True,
    ) as progress:
        task = progress.add_task(f"Analyzing {protocol}...", total=None)

        try:
            orchestrator = Orchestrator(chain=target_chain, modules=module_list)
            result = asyncio.run(orchestrator.analyze(protocol))
        except ValueError as e:
            console.print(f"[red]Error: {e}[/red]")
            raise typer.Exit(1)
        except Exception as e:
            console.print(f"[red]Analysis failed: {e}[/red]")
            if verbose:
                console.print_exception()
            raise typer.Exit(1)

    # Output results
    if json_output:
        import json
        print(json.dumps(result.to_dict(), indent=2, default=str))
    else:
        print_result(result)

        # Save report if requested
        if output:
            generator = ReportGenerator()
            generator.generate_to_file(result, output)
            console.print(f"\n[green]Report saved to: {output}[/green]")


@app.command()
def batch(
    protocols_file: Path = typer.Argument(..., help="File with protocol names (one per line)"),
    chain: str = typer.Option("ethereum", "--chain", "-c", help="Blockchain"),
    output_dir: Optional[Path] = typer.Option(None, "--output", "-o", help="Output directory for reports"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose output"),
):
    """Analyze multiple protocols from a file."""
    setup_logging(verbose)
    print_banner()

    # Read protocols from file
    if not protocols_file.exists():
        console.print(f"[red]File not found: {protocols_file}[/red]")
        raise typer.Exit(1)

    with open(protocols_file) as f:
        protocols = [line.strip() for line in f if line.strip() and not line.startswith("#")]

    if not protocols:
        console.print("[red]No protocols found in file[/red]")
        raise typer.Exit(1)

    console.print(f"[bold]Analyzing {len(protocols)} protocols...[/bold]\n")

    # Parse chain
    try:
        target_chain = Chain(chain.lower())
    except ValueError:
        console.print(f"[red]Invalid chain: {chain}[/red]")
        raise typer.Exit(1)

    # Run batch analysis
    orchestrator = Orchestrator(chain=target_chain)
    results = asyncio.run(orchestrator.analyze_batch(protocols))

    # Create output directory if needed
    if output_dir:
        output_dir.mkdir(parents=True, exist_ok=True)
        generator = ReportGenerator()

        for result in results:
            filename = f"{result.protocol.slug}_trust_report.md"
            generator.generate_to_file(result, output_dir / filename)

    # Print summary table
    table = Table(title="Analysis Results", show_header=True, header_style="bold")
    table.add_column("Protocol")
    table.add_column("Score", justify="right")
    table.add_column("Trust Level")
    table.add_column("Key Concern")

    for result in sorted(results, key=lambda r: r.trust_score.overall_score, reverse=True):
        score = result.trust_score
        color = "green" if score.is_trustworthy else "red"
        concern = score.key_findings[0][:40] + "..." if score.key_findings else "None"

        table.add_row(
            result.protocol.name,
            f"[{color}]{score.overall_score}/100[/{color}]",
            score.trust_level.value,
            concern,
        )

    console.print(table)

    if output_dir:
        console.print(f"\n[green]Reports saved to: {output_dir}[/green]")

    # Print summary
    generator = ReportGenerator()
    summary = generator.generate_summary(results)

    if output_dir:
        summary_path = output_dir / "SUMMARY.md"
        with open(summary_path, "w") as f:
            f.write(summary)
        console.print(f"[green]Summary saved to: {summary_path}[/green]")


@app.command()
def search(
    query: str = typer.Argument(..., help="Search query"),
    limit: int = typer.Option(10, "--limit", "-l", help="Maximum results"),
):
    """Search for protocols by name."""
    setup_logging(False)

    from liedetector.data.providers import DefiLlamaProvider

    provider = DefiLlamaProvider()
    results = provider.search_protocol(query)[:limit]

    if not results:
        console.print(f"[yellow]No protocols found matching '{query}'[/yellow]")
        raise typer.Exit(0)

    table = Table(title=f"Search Results for '{query}'", show_header=True)
    table.add_column("Name")
    table.add_column("Slug")
    table.add_column("TVL", justify="right")
    table.add_column("Category")

    for p in results:
        tvl = p.get("tvl") or 0  # Handle explicit None
        tvl_str = f"${tvl / 1e6:.1f}M" if tvl >= 1e6 else f"${tvl / 1e3:.1f}K" if tvl >= 1e3 else f"${tvl:.0f}"

        table.add_row(
            p.get("name", ""),
            p.get("slug", ""),
            tvl_str,
            p.get("category", ""),
        )

    console.print(table)


@app.command()
def cache(
    action: str = typer.Argument("stats", help="Action: stats, clear"),
):
    """Manage the analysis cache."""
    setup_logging(False)

    if action == "stats":
        # Initialize caches to get stats
        from liedetector.data.cache import Cache

        namespaces = ["defillama", "dune", "etherscan_ethereum", "etherscan_base", "rpc"]
        total_size = 0
        total_entries = 0

        table = Table(title="Cache Statistics", show_header=True)
        table.add_column("Namespace")
        table.add_column("Entries", justify="right")
        table.add_column("Size (MB)", justify="right")

        for ns in namespaces:
            try:
                c = Cache(ns)
                stats = c.stats()
                table.add_row(ns, str(stats["entries"]), f"{stats['size_mb']:.2f}")
                total_size += stats["size_mb"]
                total_entries += stats["entries"]
                c.close()
            except Exception:
                table.add_row(ns, "N/A", "N/A")

        table.add_row("[bold]Total[/bold]", f"[bold]{total_entries}[/bold]", f"[bold]{total_size:.2f}[/bold]")
        console.print(table)

    elif action == "clear":
        if typer.confirm("Are you sure you want to clear all caches?"):
            results = CacheManager.clear_all()
            total = sum(results.values())
            console.print(f"[green]Cleared {total} cache entries[/green]")
        else:
            console.print("[yellow]Cancelled[/yellow]")

    else:
        console.print(f"[red]Unknown action: {action}. Use 'stats' or 'clear'.[/red]")
        raise typer.Exit(1)


@app.command()
def version():
    """Show version information."""
    console.print(f"Onchain Lie Detector v{__version__}")
    console.print("Trust Reports for Crypto Protocols")


@app.callback()
def main():
    """Onchain Lie Detector - Generate Trust Reports for Crypto Protocols."""
    pass


if __name__ == "__main__":
    app()
