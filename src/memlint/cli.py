"""Typer + Rich CLI for memlint."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import typer
from rich.console import Console
from rich.panel import Panel
from rich.syntax import Syntax
from rich.table import Table

from memlint import __version__
from memlint.bench import run_benchmark
from memlint.config import load_config, write_default_config
from memlint.engine import scan_auto, scan_path
from memlint.fixer import apply_interactive_fix, generate_unified_diff, undo_latest_backups
from memlint.mcp_server import serve_stdio
from memlint.models import Issue
from memlint.reporters import format_html, format_json, format_markdown, render_terminal

app = typer.Typer(
    name="memlint",
    help="The complete linting, hygiene, security, and evaluation suite for AI Agent Memory.",
    no_args_is_help=True,
)
console = Console()
err_console = Console(stderr=True)


def _version_callback(value: bool) -> None:
    if value:
        console.print(f"memlint {__version__}")
        raise typer.Exit(0)


@app.callback()
def main(
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Show memlint version and exit.",
    ),
) -> None:
    """memlint CLI entrypoint."""


@app.command()
def scan(
    path: Path = typer.Argument(
        Path("."), help="Memory file or directory to audit (defaults to current dir)."
    ),
    format: Literal["terminal", "json", "md", "html"] = typer.Option(
        "terminal", "--format", "-f", help="Output report format."
    ),
    fail_on: Literal["error", "warn"] | None = typer.Option(
        None, "--fail-on", help="Exit with code 1 if issues at or above this severity exist."
    ),
    output: Path | None = typer.Option(
        None, "--output", "-o", help="Write report output to a file."
    ),
    offline: bool = typer.Option(
        False, "--offline", help="Run deterministic local rules only (zero API calls)."
    ),
    mock: bool = typer.Option(
        False, "--mock", help="Run deterministic mock semantic layer without an API key."
    ),
    auto: bool = typer.Option(
        False,
        "--auto",
        help="Auto-discover local Claude Code, Codex, Cursor, and project memory files.",
    ),
    config_file: Path | None = typer.Option(None, "--config", "-c", help="Path to .memlint.toml."),
) -> None:
    """Audit AI agent memory files for hygiene, conflicts, bloat, and security issues."""
    cfg = load_config(config_file)
    auto_offline = not offline and not mock and cfg.llm.resolve_api_key() is None
    try:
        report = (
            scan_auto(cfg, offline=offline, mock=mock)
            if auto
            else scan_path(path, cfg, offline=offline, mock=mock)
        )
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(2) from exc

    if auto_offline and format == "terminal" and output is None:
        err_console.print(
            "[dim]Tip: OPENAI_API_KEY not set — ran local rules only. "
            "Set OPENAI_API_KEY for LLM semantic checks, or pass --mock to preview semantic findings.[/dim]"
        )

    if format == "terminal":
        if output is not None:
            file_console = Console(record=True, width=120)
            render_terminal(report, file_console)
            output.write_text(file_console.export_text(), encoding="utf-8")
            console.print(f"Report written to [bold]{output}[/bold]")
        else:
            render_terminal(report, console)
    else:
        rendered = (
            format_json(report)
            if format == "json"
            else format_markdown(report)
            if format == "md"
            else format_html(report)
        )
        if output is not None:
            output.write_text(rendered, encoding="utf-8")
            console.print(f"Report written to [bold]{output}[/bold]")
        else:
            typer.echo(rendered)

    if fail_on == "error" and report.summary.errors > 0:
        raise typer.Exit(1)
    if fail_on == "warn" and (report.summary.errors > 0 or report.summary.warnings > 0):
        raise typer.Exit(1)


@app.command()
def diff(
    path: Path = typer.Argument(
        Path("."), help="Memory file or directory to inspect (defaults to current dir)."
    ),
    offline: bool = typer.Option(False, "--offline", help="Run local rules only."),
    mock: bool = typer.Option(False, "--mock", help="Run deterministic mock semantic layer."),
    config_file: Path | None = typer.Option(None, "--config", "-c", help="Path to .memlint.toml."),
) -> None:
    """Generate a non-destructive unified diff of recommended cleanups and redactions."""
    cfg = load_config(config_file)
    try:
        report = scan_path(path, cfg, offline=offline, mock=mock)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(2) from exc

    unified = generate_unified_diff(report)
    if not unified:
        console.print("[green]No file edits suggested.[/green]")
        return
    console.print(Syntax(unified, "diff", theme="monokai", word_wrap=False))


@app.command()
def fix(
    path: Path = typer.Argument(
        Path("."), help="Memory file or directory to interactively clean (defaults to current dir)."
    ),
    offline: bool = typer.Option(False, "--offline", help="Run local rules only."),
    mock: bool = typer.Option(False, "--mock", help="Run deterministic mock semantic layer."),
    yes: bool = typer.Option(
        False, "--yes", "-y", help="Apply all actionable fixes without prompting."
    ),
    config_file: Path | None = typer.Option(None, "--config", "-c", help="Path to .memlint.toml."),
) -> None:
    """Interactively apply merge/delete/redact fixes (y/n/s/q) with mandatory timestamped .bak backups."""
    cfg = load_config(config_file)
    try:
        report = scan_path(path, cfg, offline=offline, mock=mock)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(2) from exc

    def _prompt(issue: Issue) -> str:
        if yes:
            return "y"
        console.print(
            Panel(
                f"[bold]{issue.rule_id}[/bold] ({issue.severity.upper()}, {issue.confidence:.0%})\n"
                f"File: {issue.source_file}:L{issue.line_range[0]}-L{issue.line_range[1]}\n"
                f"Action: [bold yellow]{issue.suggested_action}[/bold yellow]\n"
                f"Reason: {issue.reason}\n"
                f"Quote: [dim]{issue.quote}[/dim]",
                title="Confirm Fix",
                border_style="yellow",
            )
        )
        return typer.prompt("Apply this fix? [y=yes / n=no / s=skip file / q=quit]", default="n")

    result = apply_interactive_fix(report, _prompt)
    console.print(
        f"[bold green]Done.[/bold green] Applied: {result.applied}, Skipped: {result.skipped}, "
        f"Modified files: {len(result.modified_files)}"
    )
    for bak in result.backups:
        console.print(f"  Backup created: [cyan]{bak}[/cyan]")


@app.command()
def undo(
    path: Path = typer.Argument(
        Path("."), help="File or directory to restore from the latest .bak backup."
    ),
) -> None:
    """Restore memory file(s) from the most recent timestamped .bak backup created by `memlint fix`."""
    try:
        restored = undo_latest_backups(path)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(2) from exc
    if not restored:
        console.print("[yellow]No timestamped .bak backups found to restore.[/yellow]")
        return
    for orig, bak in restored:
        console.print(f"[bold green]Restored[/bold green] {orig} [dim](from {bak.name})[/dim]")


@app.command()
def bench(
    dataset: Path | None = typer.Option(
        None, "--dataset", "-d", help="Path to golden_dataset.jsonl."
    ),
    offline: bool = typer.Option(False, "--offline", help="Benchmark local rules only."),
    mock: bool = typer.Option(
        False, "--mock", help="Benchmark with deterministic mock semantic layer."
    ),
    json_out: bool = typer.Option(False, "--json", help="Print raw JSON benchmark metrics."),
    config_file: Path | None = typer.Option(None, "--config", "-c", help="Path to .memlint.toml."),
) -> None:
    """Run the built-in golden benchmark suite and report precision, recall, F1, and token savings."""
    cfg = load_config(config_file)
    # Default to mock when neither --offline nor an API key is provided so `memlint bench --mock` or `memlint bench` works smoothly.
    use_mock = mock or (not offline and cfg.llm.resolve_api_key() is None)
    try:
        metrics = run_benchmark(dataset, cfg, offline=offline, mock=use_mock)
    except Exception as exc:
        err_console.print(f"[bold red]Error:[/bold red] {exc}")
        raise typer.Exit(2) from exc

    if json_out:
        import json
        from dataclasses import asdict

        typer.echo(json.dumps(asdict(metrics), ensure_ascii=False, indent=2))
        return

    summary_text = (
        f"[bold]Dataset:[/bold] {metrics.dataset_path} ({metrics.total_samples} samples)   "
        f"[bold]Mode:[/bold] {metrics.mode}\n"
        f"[bold]Precision:[/bold] {metrics.precision:.2%}   "
        f"[bold]Recall:[/bold] {metrics.recall:.2%}   "
        f"[bold]F1:[/bold] {metrics.f1:.2%}   "
        f"[bold]Conflict Recall:[/bold] {metrics.conflict_recall:.2%}   "
        f"[bold]FPR:[/bold] {metrics.false_positive_rate:.2%}\n"
        f"[bold]Tokens:[/bold] {metrics.tokens_before} -> {metrics.tokens_after} "
        f"([green]-{metrics.token_savings_rate:.1%}[/green])   "
        f"[bold]Latency:[/bold] {metrics.latency_ms}ms   "
        f"[bold]Est. Cost:[/bold] ${metrics.estimated_cost_usd:.6f}"
    )
    console.print(Panel(summary_text, title="memlint Benchmark Summary", border_style="green"))

    table = Table(title="Per-Rule Breakdown", show_header=True, header_style="bold cyan")
    table.add_column("Rule")
    table.add_column("TP", justify="right")
    table.add_column("FP", justify="right")
    table.add_column("FN", justify="right")
    table.add_column("Precision", justify="right")
    table.add_column("Recall", justify="right")
    table.add_column("F1", justify="right")

    for rule, stats in metrics.per_rule.items():
        table.add_row(
            rule,
            str(int(stats["tp"])),
            str(int(stats["fp"])),
            str(int(stats["fn"])),
            f"{stats['precision']:.1%}",
            f"{stats['recall']:.1%}",
            f"{stats['f1']:.1%}",
        )
    console.print(table)

    if metrics.bad_cases:
        bc_table = Table(
            title=f"Bad Cases ({len(metrics.bad_cases)})", show_header=True, header_style="bold red"
        )
        bc_table.add_column("Sample ID")
        bc_table.add_column("Kind")
        bc_table.add_column("Rule")
        bc_table.add_column("Text")
        for bc in metrics.bad_cases[:20]:
            bc_table.add_row(bc.sample_id, bc.kind, bc.rule_id, bc.text[:80])
        console.print(bc_table)
    else:
        console.print("[bold green]Zero bad cases on golden dataset![/bold green]")


@app.command()
def init(
    path: Path = typer.Option(
        Path(".memlint.toml"), "--path", "-p", help="Target config file path."
    ),
    force: bool = typer.Option(False, "--force", help="Overwrite existing config file."),
) -> None:
    """Generate a default .memlint.toml configuration file."""
    try:
        written = write_default_config(path, overwrite=force)
    except FileExistsError as exc:
        err_console.print(f"[bold yellow]{exc}[/bold yellow] (use --force to overwrite)")
        raise typer.Exit(1) from exc
    console.print(f"[bold green]Created[/bold green] {written}")


@app.command()
def mcp() -> None:
    """Start memlint as a standard MCP Server over stdio (for Claude Code / Codex / OpenClaw)."""
    serve_stdio()


if __name__ == "__main__":
    app()
