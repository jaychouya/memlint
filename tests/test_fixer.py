"""Tests for non-destructive diff and backup-protected interactive fix."""

from __future__ import annotations

from pathlib import Path

from memlint.config import MemlintConfig
from memlint.engine import scan_path
from memlint.fixer import apply_interactive_fix, generate_unified_diff


def test_diff_is_non_destructive(tmp_path: Path) -> None:
    md = tmp_path / "MEMORY.md"
    original = (
        "- [2026-06-01] [user] Always use uv.\n"
        "- [2026-06-01] [user] Always use uv.\n"
        "- [2026-06-02] [user] Key is sk-proj-1234567890abcdef1234567890abcdef.\n"
    )
    md.write_text(original, encoding="utf-8")

    report = scan_path(md, MemlintConfig(), offline=True)
    diff_text = generate_unified_diff(report)

    assert "--- a/" in diff_text
    assert "[REDACTED_API_KEY]" in diff_text
    # Original file must be completely untouched.
    assert md.read_text(encoding="utf-8") == original


def test_fix_creates_timestamped_backup_and_applies_changes(tmp_path: Path) -> None:
    md = tmp_path / "MEMORY.md"
    original = (
        "- [2026-06-01] [user] Always use uv.\n"
        "- [2026-06-01] [user] Always use uv.\n"
        "- [2026-06-02] [user] Key is sk-proj-1234567890abcdef1234567890abcdef.\n"
    )
    md.write_text(original, encoding="utf-8")

    report = scan_path(md, MemlintConfig(), offline=True)
    result = apply_interactive_fix(report, prompt_fn=lambda _issue: "y")

    assert result.applied == 2
    assert len(result.backups) == 1
    assert result.backups[0].exists()
    assert result.backups[0].name.endswith(".bak")
    assert result.backups[0].read_text(encoding="utf-8") == original

    updated = md.read_text(encoding="utf-8")
    assert "sk-proj-" not in updated
    assert "[REDACTED_API_KEY]" in updated
    assert updated.count("Always use uv.") == 1


def test_fixer_does_not_corrupt_structured_json_files(tmp_path: Path) -> None:
    jfile = tmp_path / "mem.json"
    original = '{\n  "memories": [\n    {"content": "Same"},\n    {"content": "Same"}\n  ]\n}\n'
    jfile.write_text(original, encoding="utf-8")

    report = scan_path(jfile, MemlintConfig(), offline=True)
    assert generate_unified_diff(report) == ""
    result = apply_interactive_fix(report, prompt_fn=lambda _issue: "y")
    assert result.applied == 0
    assert jfile.read_text(encoding="utf-8") == original
