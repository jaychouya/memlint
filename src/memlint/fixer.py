"""Read-only unified diff generator and safe interactive fixer with mandatory .bak backups."""

from __future__ import annotations

import difflib
import json
import os
import re
import shutil
import tempfile
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from memlint.models import Issue, ScanReport
from memlint.tokens import redact_secrets

ACTIONABLE_ACTIONS = {"delete", "merge", "redact"}


@dataclass
class FixResult:
    applied: int = 0
    skipped: int = 0
    backups: list[Path] = field(default_factory=list)
    modified_files: list[Path] = field(default_factory=list)


_LINE_EDITABLE_SUFFIXES = {".md", ".markdown", ".mdc", ".jsonl", ".ndjson"}
_LINE_EDITABLE_NAMES = {"MEMORY.md", "CLAUDE.md", "AGENTS.md", ".cursorrules"}


def _is_editable_file(source_file: str) -> bool:
    """Allow line-atomic edits only on line-oriented formats (never corrupt .json or SQLite)."""
    if "::" in source_file:
        return False
    p = Path(source_file)
    return p.is_file() and (
        p.name in _LINE_EDITABLE_NAMES or p.suffix.lower() in _LINE_EDITABLE_SUFFIXES
    )


def _apply_issues_to_lines(
    original_lines: list[str], issues: list[Issue], is_jsonl: bool
) -> list[str]:
    """Apply a list of actionable issues to file lines without mutating the input list."""
    lines = list(original_lines)
    # Process bottom-up so deletions do not shift earlier line numbers.
    ordered = sorted(issues, key=lambda i: (i.line_range[0], i.line_range[1]), reverse=True)
    handled_ranges: set[tuple[int, int]] = set()

    for issue in ordered:
        start, end = issue.line_range
        if start < 1 or end > len(lines) or start > end:
            continue
        if (start, end) in handled_ranges:
            continue

        if issue.suggested_action == "delete":
            del lines[start - 1 : end]
            handled_ranges.add((start, end))
        elif issue.suggested_action == "merge":
            if issue.replacement_text and not is_jsonl:
                m_prefix = re.match(r"^(\s*(?:[-*+]|\d+[.)])\s+)", lines[start - 1])
                prefix = m_prefix.group(1) if m_prefix else ""
                lines[start - 1 : end] = [f"{prefix}{issue.replacement_text.strip()}"]
            else:
                del lines[start - 1 : end]
            handled_ranges.add((start, end))
        elif issue.suggested_action == "redact":
            for idx in range(start - 1, end):
                raw_line = lines[idx]
                if is_jsonl:
                    try:
                        obj = json.loads(raw_line)
                        if isinstance(obj, dict):
                            for k, v in obj.items():
                                if isinstance(v, str):
                                    obj[k] = redact_secrets(v)
                            lines[idx] = json.dumps(obj, ensure_ascii=False)
                            continue
                    except json.JSONDecodeError:
                        pass
                lines[idx] = redact_secrets(raw_line)
            handled_ranges.add((start, end))

    return lines


def generate_unified_diff(report: ScanReport) -> str:
    """Generate a unified diff for all actionable issues without modifying any files."""
    by_file: dict[str, list[Issue]] = defaultdict(list)
    for issue in report.issues:
        if issue.suggested_action in ACTIONABLE_ACTIONS and _is_editable_file(issue.source_file):
            by_file[issue.source_file].append(issue)

    diffs: list[str] = []
    for source_file, file_issues in sorted(by_file.items()):
        path = Path(source_file)
        original_text = path.read_text(encoding="utf-8", errors="replace")
        original_lines = original_text.splitlines()
        updated_lines = _apply_issues_to_lines(
            original_lines,
            file_issues,
            is_jsonl=path.suffix.lower() in {".jsonl", ".ndjson"},
        )
        if original_lines == updated_lines:
            continue
        diff_lines = list(
            difflib.unified_diff(
                original_lines,
                updated_lines,
                fromfile=f"a/{source_file}",
                tofile=f"b/{source_file}",
                lineterm="",
            )
        )
        diffs.append("\n".join(diff_lines))

    return "\n\n".join(diffs)


def create_timestamped_backup(path: Path) -> Path:
    """Create a timestamped .bak backup next to the target file before any write."""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    backup = path.with_name(f"{path.name}.{stamp}.bak")
    counter = 1
    while backup.exists():
        backup = path.with_name(f"{path.name}.{stamp}_{counter}.bak")
        counter += 1
    shutil.copy2(path, backup)
    return backup


def apply_interactive_fix(
    report: ScanReport,
    prompt_fn: Callable[[Issue], str],
) -> FixResult:
    """Interactively confirm (y/n/s/q) and apply actionable fixes with mandatory .bak backups."""
    by_file: dict[str, list[Issue]] = defaultdict(list)
    for issue in report.issues:
        if issue.suggested_action in ACTIONABLE_ACTIONS and _is_editable_file(issue.source_file):
            by_file[issue.source_file].append(issue)

    result = FixResult()
    quit_requested = False

    for source_file, file_issues in sorted(by_file.items()):
        if quit_requested:
            break

        approved: list[Issue] = []
        skip_file = False
        for issue in file_issues:
            if skip_file:
                result.skipped += 1
                continue
            choice = prompt_fn(issue).strip().lower()
            if choice == "y":
                approved.append(issue)
            elif choice == "s":
                skip_file = True
                result.skipped += 1
            elif choice == "q":
                quit_requested = True
                result.skipped += 1
                break
            else:
                result.skipped += 1

        if not approved:
            continue

        path = Path(source_file)
        original_text = path.read_text(encoding="utf-8", errors="replace")
        has_trailing_newline = original_text.endswith("\n")
        original_lines = original_text.splitlines()
        is_jsonl = path.suffix.lower() in {".jsonl", ".ndjson"}
        updated_lines = _apply_issues_to_lines(
            original_lines,
            approved,
            is_jsonl=is_jsonl,
        )
        if updated_lines == original_lines:
            continue

        # Pre-write structural integrity check for JSONL files.
        if is_jsonl:
            for line in updated_lines:
                if line.strip():
                    json.loads(line)

        # Mandatory backup before writing, then atomic temp-file swap.
        backup_path = create_timestamped_backup(path)
        result.backups.append(backup_path)

        new_content = "\n".join(updated_lines) + (
            "\n" if has_trailing_newline and updated_lines else ""
        )
        fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as tmp_file:
                tmp_file.write(new_content)
            os.replace(tmp_name, path)
        except Exception:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise
        result.applied += len(approved)
        result.modified_files.append(path)

    return result


_BAK_NAME_RE = re.compile(r"^(?P<orig>.+)\.(?P<stamp>\d{8}_\d{6}(?:_\d+)?)\.bak$")


def undo_latest_backups(target: Path) -> list[tuple[Path, Path]]:
    """Restore the most recent timestamped .bak backup(s) for a file or directory."""
    if not target.exists():
        raise FileNotFoundError(f"Target path does not exist: {target}")

    latest_by_orig: dict[Path, tuple[str, Path]] = {}
    if target.is_file():
        candidates = sorted(target.parent.glob(f"{target.name}.*.bak"))
    else:
        candidates = sorted(target.rglob("*.bak"))

    for bak in candidates:
        match = _BAK_NAME_RE.match(bak.name)
        if not match:
            continue
        orig = bak.with_name(match.group("orig"))
        if target.is_file() and orig.resolve() != target.resolve():
            continue
        stamp = match.group("stamp")
        prev = latest_by_orig.get(orig)
        if prev is None or stamp > prev[0]:
            latest_by_orig[orig] = (stamp, bak)

    restored: list[tuple[Path, Path]] = []
    for orig, (_, bak) in sorted(latest_by_orig.items()):
        os.replace(bak, orig)
        restored.append((orig, bak))
    return restored
