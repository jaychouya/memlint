"""Dual-layer audit engine orchestrator."""

from __future__ import annotations

import time
from pathlib import Path

from memlint.adapters import load_memories
from memlint.config import MemlintConfig
from memlint.engine.local_rules import run_local_rules
from memlint.engine.mock_semantic import run_mock_semantic
from memlint.engine.semantic import run_llm_semantic
from memlint.models import Issue, MemoryEntry, ScanReport, ScanSummary

_SEVERITY_ORDER = {"error": 0, "warn": 1, "info": 2}


def _estimate_tokens_after_fix(entries: list[MemoryEntry], issues: list[Issue]) -> int:
    total = sum(e.token_count for e in entries)
    entries_by_id = {e.id: e for e in entries}
    removed_ids: set[str] = set()
    for issue in issues:
        if issue.suggested_action in ("delete", "merge") and issue.entry_ids:
            primary_id = issue.entry_ids[0]
            if primary_id in entries_by_id and primary_id not in removed_ids:
                removed_ids.add(primary_id)
                total -= entries_by_id[primary_id].token_count
    return max(0, total)


def audit_entries(
    entries: list[MemoryEntry],
    config: MemlintConfig,
    *,
    target: str = "<memory>",
    files_scanned: int = 1,
    offline: bool = False,
    mock: bool = False,
) -> ScanReport:
    """Run local + optional semantic audit on already-parsed MemoryEntry objects."""
    started = time.perf_counter()
    issues = run_local_rules(entries, config)

    mode: str = "offline"
    semantic_issues: list[Issue] = []
    if mock:
        mode = "mock"
        semantic_issues = run_mock_semantic(entries, config)
    elif not offline:
        mode = "llm"
        semantic_issues = run_llm_semantic(entries, config)

    # First-principles reconciliation: a semantic conflict supersedes a lexical near_duplicate
    # on the same entry (e.g., "Database is PostgreSQL" vs "Database is MySQL").
    conflict_primary_ids = {
        i.entry_ids[0] for i in semantic_issues if i.rule_id == "conflict" and i.entry_ids
    }
    if conflict_primary_ids:
        issues = [
            i
            for i in issues
            if not (
                i.rule_id == "near_duplicate"
                and i.entry_ids
                and i.entry_ids[0] in conflict_primary_ids
            )
        ]
    issues.extend(semantic_issues)

    issues.sort(
        key=lambda i: (_SEVERITY_ORDER[i.severity], i.source_file, i.line_range[0], i.rule_id)
    )

    duration_ms = int((time.perf_counter() - started) * 1000)
    summary = ScanSummary(
        files_scanned=files_scanned,
        entries_scanned=len(entries),
        total_tokens=sum(e.token_count for e in entries),
        estimated_tokens_after_fix=_estimate_tokens_after_fix(entries, issues),
        errors=sum(1 for i in issues if i.severity == "error"),
        warnings=sum(1 for i in issues if i.severity == "warn"),
        infos=sum(1 for i in issues if i.severity == "info"),
        duration_ms=duration_ms,
        mode=mode,  # type: ignore[arg-type]
    )
    return ScanReport(target=target, entries=entries, issues=issues, summary=summary)


def scan_path(
    target: Path,
    config: MemlintConfig,
    *,
    offline: bool = False,
    mock: bool = False,
) -> ScanReport:
    """Discover, parse, and audit all memory files at target."""
    files, entries = load_memories(target, config)
    return audit_entries(
        entries,
        config,
        target=str(target),
        files_scanned=len(files),
        offline=offline,
        mock=mock,
    )
