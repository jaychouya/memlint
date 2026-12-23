"""Dual-layer audit engine orchestrator."""

from __future__ import annotations

import re
import time
from pathlib import Path

from memlint.adapters import load_memories
from memlint.config import MemlintConfig
from memlint.engine.local_rules import run_local_rules
from memlint.engine.mock_semantic import run_mock_semantic
from memlint.engine.semantic import run_llm_semantic
from memlint.models import Issue, MemoryEntry, ScanReport, ScanSummary

_SEVERITY_ORDER = {"error": 0, "warn": 1, "info": 2}
_INLINE_IGNORE_RE = re.compile(r"memlint:ignore(?::([a-z0-9_,]+))?", re.IGNORECASE)


def _inline_ignored_rules(text: str) -> set[str] | None:
    """Return {'*'} if all rules are ignored, a set of rule IDs, or None if not ignored."""
    match = _INLINE_IGNORE_RE.search(text)
    if not match:
        return None
    spec = match.group(1)
    if not spec or not spec.strip():
        return {"*"}
    return {r.strip().lower() for r in spec.split(",") if r.strip()}


def _is_suppressed(issue: Issue, entries_by_id: dict[str, MemoryEntry]) -> bool:
    if not issue.entry_ids:
        return False
    entry = entries_by_id.get(issue.entry_ids[0])
    if entry is None:
        return False
    ignored = _inline_ignored_rules(entry.text)
    if ignored is None:
        return False
    return "*" in ignored or issue.rule_id.lower() in ignored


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
    notice: str | None = None
    semantic_issues: list[Issue] = []
    if mock:
        mode = "mock"
        semantic_issues = run_mock_semantic(entries, config)
    elif not offline and config.llm.resolve_api_key():
        try:
            semantic_issues = run_llm_semantic(entries, config)
            mode = "llm"
        except Exception as exc:
            # Graceful fallback: preserve all deterministic local security/hygiene findings.
            mode = "offline"
            notice = f"Semantic LLM layer failed ({exc}); fell back to local rules."

    # First-principles reconciliation: a semantic conflict between a specific pair (A, B)
    # supersedes a lexical near_duplicate on THAT SAME pair (preventing deletion of the
    # winning rule), without suppressing genuine duplicates of A or B from a third entry C.
    conflict_pairs = {
        frozenset(i.entry_ids[:2])
        for i in semantic_issues
        if i.rule_id == "conflict" and len(i.entry_ids) >= 2
    }
    if conflict_pairs:
        issues = [
            i
            for i in issues
            if not (
                i.rule_id == "near_duplicate"
                and len(i.entry_ids) >= 2
                and frozenset(i.entry_ids[:2]) in conflict_pairs
            )
        ]
    issues.extend(semantic_issues)

    # Respect inline suppression directives: `memlint:ignore` or `memlint:ignore:rule_id`.
    entries_by_id = {e.id: e for e in entries}
    issues = [i for i in issues if not _is_suppressed(i, entries_by_id)]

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
        notice=notice,
    )
    return ScanReport(target=target, entries=entries, issues=issues, summary=summary)


def scan_auto(
    config: MemlintConfig,
    *,
    cwd: Path | None = None,
    offline: bool = False,
    mock: bool = False,
) -> ScanReport:
    """Auto-discover and audit real local AI agent memory files."""
    from memlint.adapters import load_auto_memories

    files, entries = load_auto_memories(config, cwd=cwd)
    return audit_entries(
        entries,
        config,
        target="<auto-discovered>",
        files_scanned=len(files),
        offline=offline,
        mock=mock,
    )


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
