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


def test_fix_preserves_winning_conflict_entry_with_high_lexical_overlap(tmp_path: Path) -> None:
    jl = tmp_path / "agent.jsonl"
    jl.write_text(
        '{"id":"m1","role":"user","timestamp":"2026-06-01","content":"Always reply in Chinese when summarizing architecture decisions."}\n'
        '{"id":"m2","role":"user","timestamp":"2026-06-02","content":"Always reply in English when summarizing architecture decisions."}\n',
        encoding="utf-8",
    )
    report = scan_path(jl, MemlintConfig(), mock=True)
    # Conflict loser (m1) is flagged; winner (m2) must NOT be flagged as near_duplicate.
    assert not any(i.rule_id == "near_duplicate" for i in report.issues)
    result = apply_interactive_fix(report, prompt_fn=lambda _issue: "y")
    assert result.applied == 1
    remaining = jl.read_text(encoding="utf-8")
    assert "Always reply in English" in remaining
    assert "Always reply in Chinese" not in remaining


def test_undo_latest_backups_restores_original_file(tmp_path: Path) -> None:
    from memlint.fixer import undo_latest_backups

    md = tmp_path / "MEMORY.md"
    original = "- [2026-06-01] [user] Always use uv.\n- [2026-06-01] [user] Always use uv.\n"
    md.write_text(original, encoding="utf-8")

    report = scan_path(md, MemlintConfig(), offline=True)
    fix_res = apply_interactive_fix(report, prompt_fn=lambda _issue: "y")
    assert fix_res.applied == 1
    assert md.read_text(encoding="utf-8") != original

    restored = undo_latest_backups(md)
    assert len(restored) == 1
    assert md.read_text(encoding="utf-8") == original
    assert not fix_res.backups[0].exists()
