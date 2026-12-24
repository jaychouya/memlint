"""Report formatters: terminal (Rich), JSON, Markdown, and standalone HTML."""

from __future__ import annotations

import html
import json

from rich.console import Console
from rich.panel import Panel

from memlint.models import ScanReport

_SEV_STYLE = {
    "error": "bold red",
    "warn": "bold yellow",
    "info": "cyan",
}


def render_terminal(report: ScanReport, console: Console) -> None:
    """Render a responsive, 80-column-safe Rich terminal report (ruff/clippy style)."""
    s = report.summary
    saved = max(0, s.total_tokens - s.estimated_tokens_after_fix)
    pct = (saved / s.total_tokens * 100) if s.total_tokens > 0 else 0.0
    sec_blocks = sum(1 for i in report.issues if i.rule_id in ("pii_leak", "prompt_injection"))

    header = (
        f"[bold]Target:[/bold] {report.target}   "
        f"[bold]Mode:[/bold] {s.mode}   "
        f"[bold]Files:[/bold] {s.files_scanned}   "
        f"[bold]Entries:[/bold] {s.entries_scanned}\n"
        f"[bold]Tokens:[/bold] {s.total_tokens} -> ~{s.estimated_tokens_after_fix} "
        f"([green]-{saved}/turn, {pct:.1f}% | ~{saved * 100:,} tokens saved per 100 turns[/green])\n"
        f"[bold red]Errors: {s.errors}[/bold red]   "
        f"[bold yellow]Warnings: {s.warnings}[/bold yellow]   "
        f"[cyan]Info: {s.infos}[/cyan]   "
        f"[bold]Security blocks:[/bold] {sec_blocks}   "
        f"[dim]{s.duration_ms}ms[/dim]"
    )
    console.print(Panel(header, title="memlint Audit Report", border_style="blue"))
    if s.notice:
        console.print(f"[bold yellow]Notice:[/bold yellow] {s.notice}")

    if s.files_scanned == 0:
        console.print(
            "[yellow]No memory files were found at this location.[/yellow]\n"
            "[dim]Try:[/dim]\n"
            "  • [bold]memlint scan --auto[/bold]  (check your local Claude Code / Cursor / Codex memories)\n"
            "  • [bold]memlint scan MEMORY.md[/bold]  (point directly to a memory file)\n"
            "  • [bold]memlint scan examples/ --mock[/bold]  (try the built-in sample)"
        )
        return

    if not report.issues:
        console.print("[bold green]All clear — no issues found in your memory files.[/bold green]")
        return

    for idx, issue in enumerate(report.issues, start=1):
        sev_style = _SEV_STYLE.get(issue.severity, "white")
        loc = f"{issue.source_file}:L{issue.line_range[0]}"
        if issue.line_range[1] != issue.line_range[0]:
            loc += f"-L{issue.line_range[1]}"
        console.print(
            f"[dim]{idx:>2}.[/dim] [{sev_style}]{issue.severity.upper():<5}[/{sev_style}] "
            f"[bold]{issue.rule_id}[/bold] [dim]({issue.layer}, {issue.confidence:.0%})[/dim]  "
            f"[underline]{loc}[/underline]  -> [yellow]{issue.suggested_action}[/yellow]"
        )
        console.print(f"    {issue.reason}")
        console.print(f"    [dim]> {issue.quote[:160]}[/dim]")

    actionable = sum(
        1 for i in report.issues if i.suggested_action in ("delete", "merge", "redact")
    )
    if actionable > 0:
        target_arg = "" if report.target == "<auto-discovered>" else f" {report.target}"
        mode_flag = " --mock" if s.mode == "mock" else ""
        console.print(
            f"\n[bold]Next step:[/bold] preview changes safely with "
            f"[cyan]memlint diff{target_arg}{mode_flag}[/cyan], or apply with automatic backup via "
            f"[cyan]memlint fix{target_arg}{mode_flag}[/cyan]."
        )


def format_json(report: ScanReport) -> str:
    """Serialize ScanReport to pretty JSON."""
    return json.dumps(report.model_dump(), ensure_ascii=False, indent=2)


def format_sarif(report: ScanReport) -> str:
    """Render ScanReport as SARIF 2.1.0 for GitHub Code Scanning and security pipelines."""
    from memlint import __version__

    level_map = {"error": "error", "warn": "warning", "info": "note"}
    seen_rules: dict[str, dict[str, str]] = {}
    results = []
    for i in report.issues:
        seen_rules.setdefault(
            i.rule_id,
            {"id": i.rule_id, "shortDescription": {"text": f"memlint {i.rule_id} ({i.layer})"}},
        )
        uri = i.source_file.split("::")[0].replace("\\", "/")
        results.append(
            {
                "ruleId": i.rule_id,
                "level": level_map.get(i.severity, "warning"),
                "message": {"text": f"{i.reason} (suggested: {i.suggested_action})"},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": uri},
                            "region": {
                                "startLine": max(1, i.line_range[0]),
                                "endLine": max(1, i.line_range[1]),
                            },
                        }
                    }
                ],
            }
        )

    sarif = {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "memlint",
                        "version": __version__,
                        "informationUri": "https://github.com/jaychouya/memlint",
                        "rules": list(seen_rules.values()),
                    }
                },
                "results": results,
            }
        ],
    }
    return json.dumps(sarif, ensure_ascii=False, indent=2)


def format_markdown(report: ScanReport) -> str:
    """Render ScanReport as GitHub-flavored Markdown."""
    s = report.summary
    saved = max(0, s.total_tokens - s.estimated_tokens_after_fix)
    pct = (saved / s.total_tokens * 100) if s.total_tokens > 0 else 0.0
    sec_blocks = sum(1 for i in report.issues if i.rule_id in ("pii_leak", "prompt_injection"))

    lines = [
        "# memlint Audit Report",
        "",
        f"- **Target**: `{report.target}`",
        f"- **Mode**: `{s.mode}`",
        f"- **Files / Entries**: {s.files_scanned} / {s.entries_scanned}",
        f"- **Tokens**: {s.total_tokens} -> ~{s.estimated_tokens_after_fix} (-{saved}/turn, {pct:.1f}% | ~{saved * 100:,} tokens per 100 turns)",
        f"- **Findings**: {s.errors} errors ({sec_blocks} security), {s.warnings} warnings, {s.infos} info ({s.duration_ms}ms)",
        "",
    ]
    if s.notice:
        lines.extend([f"> **Notice**: {s.notice}", ""])

    if not report.issues:
        lines.append("No issues found.")
        return "\n".join(lines) + "\n"

    lines.extend(
        [
            "| Severity | Rule | Layer | Location | Action | Confidence | Reason |",
            "|---|---|---|---|---|---:|---|",
        ]
    )
    for i in report.issues:
        loc = f"`{i.source_file}:L{i.line_range[0]}`"
        reason = i.reason.replace("|", "\\|")
        lines.append(
            f"| **{i.severity.upper()}** | `{i.rule_id}` | {i.layer} | {loc} | "
            f"`{i.suggested_action}` | {i.confidence:.0%} | {reason} |"
        )
    return "\n".join(lines) + "\n"


def format_html(report: ScanReport) -> str:
    """Render ScanReport as a clean standalone HTML page."""
    s = report.summary
    saved = max(0, s.total_tokens - s.estimated_tokens_after_fix)
    pct = (saved / s.total_tokens * 100) if s.total_tokens > 0 else 0.0

    rows = []
    for i in report.issues:
        loc = f"{i.source_file}:L{i.line_range[0]}-L{i.line_range[1]}"
        rows.append(
            f"<tr class='sev-{html.escape(i.severity)}'>"
            f"<td><span class='badge {html.escape(i.severity)}'>{html.escape(i.severity.upper())}</span></td>"
            f"<td><code>{html.escape(i.rule_id)}</code> <small>({html.escape(i.layer)})</small></td>"
            f"<td><code>{html.escape(loc)}</code></td>"
            f"<td><code>{html.escape(i.suggested_action)}</code></td>"
            f"<td>{i.confidence:.0%}</td>"
            f"<td>{html.escape(i.reason)}<div class='quote'>{html.escape(i.quote[:160])}</div></td>"
            f"</tr>"
        )

    rows_html = "\n".join(rows) if rows else "<tr><td colspan='6'>No issues found.</td></tr>"
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<title>memlint Audit Report</title>
<style>
  body {{ font-family: system-ui, -apple-system, sans-serif; margin: 2rem; color: #1f2937; background: #f9fafb; }}
  h1 {{ margin-bottom: 0.25rem; }}
  .summary {{ display: flex; gap: 1rem; flex-wrap: wrap; margin: 1rem 0 1.5rem; }}
  .card {{ background: #fff; border: 1px solid #e5e7eb; border-radius: 8px; padding: 0.75rem 1rem; min-width: 140px; }}
  .card .label {{ font-size: 0.75rem; color: #6b7280; text-transform: uppercase; }}
  .card .value {{ font-size: 1.25rem; font-weight: 700; }}
  table {{ width: 100%; border-collapse: collapse; background: #fff; border: 1px solid #e5e7eb; }}
  th, td {{ text-align: left; padding: 0.65rem 0.75rem; border-bottom: 1px solid #e5e7eb; vertical-align: top; }}
  th {{ background: #f3f4f6; font-size: 0.8rem; text-transform: uppercase; }}
  .badge {{ padding: 0.15rem 0.45rem; border-radius: 4px; font-size: 0.75rem; font-weight: 700; color: #fff; }}
  .badge.error {{ background: #dc2626; }}
  .badge.warn {{ background: #d97706; }}
  .badge.info {{ background: #2563eb; }}
  .quote {{ color: #6b7280; font-size: 0.85rem; margin-top: 0.25rem; font-family: ui-monospace, monospace; }}
</style>
</head>
<body>
  <h1>memlint Audit Report</h1>
  <p>Target: <code>{html.escape(report.target)}</code> | Mode: <code>{html.escape(s.mode)}</code></p>
  <div class="summary">
    <div class="card"><div class="label">Entries</div><div class="value">{s.entries_scanned}</div></div>
    <div class="card"><div class="label">Errors</div><div class="value">{s.errors}</div></div>
    <div class="card"><div class="label">Warnings</div><div class="value">{s.warnings}</div></div>
    <div class="card"><div class="label">Info</div><div class="value">{s.infos}</div></div>
    <div class="card"><div class="label">Token Savings</div><div class="value">-{saved} ({pct:.1f}%)</div></div>
    <div class="card"><div class="label">Duration</div><div class="value">{s.duration_ms}ms</div></div>
  </div>
  <table>
    <thead><tr><th>Severity</th><th>Rule</th><th>Location</th><th>Action</th><th>Conf</th><th>Reason &amp; Evidence</th></tr></thead>
    <tbody>{rows_html}</tbody>
  </table>
</body>
</html>
"""
