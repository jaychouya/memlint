"""Tests for multi-source memory adapters (Markdown, JSON, JSONL, SQLite, discovery)."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path

from memlint.adapters import load_memories
from memlint.config import MemlintConfig


def test_markdown_adapter_extracts_lines_origin_and_timestamp(tmp_path: Path) -> None:
    md = tmp_path / "MEMORY.md"
    md.write_text(
        "# Rules\n"
        "- [2026-06-01] [user] Always use uv.\n"
        "- [2026-06-02] [inferred] User might like dark mode.\n"
        "- Plain rule without metadata.\n",
        encoding="utf-8",
    )
    files, entries = load_memories(md, MemlintConfig())
    assert len(files) == 1
    assert len(entries) == 3
    assert entries[0].line_range == (2, 2)
    assert entries[0].origin == "user_explicit"
    assert entries[0].timestamp == "2026-06-01"
    assert entries[1].origin == "assistant_inferred"
    assert entries[2].origin == "unknown"
    assert entries[2].timestamp is None
    assert all(e.token_count > 0 for e in entries)


def test_structured_json_and_jsonl_adapters(tmp_path: Path) -> None:
    jfile = tmp_path / "mem.json"
    jfile.write_text(
        json.dumps(
            {
                "memories": [
                    {
                        "id": "a1",
                        "role": "user",
                        "timestamp": "2026-05-01",
                        "content": "Use PostgreSQL.",
                    },
                    {"id": "a2", "role": "assistant", "text": "Probably prefers REST."},
                ]
            }
        ),
        encoding="utf-8",
    )
    jlfile = tmp_path / "mem.jsonl"
    jlfile.write_text(
        '{"role":"user","timestamp":"2026-05-02","memory":"Use ruff."}\n'
        '{"content":"No metadata line"}\n',
        encoding="utf-8",
    )

    files, entries = load_memories(tmp_path, MemlintConfig())
    assert len(files) == 2
    assert len(entries) == 4
    ids = {e.id for e in entries}
    assert {"a1", "a2"}.issubset(ids)


def test_sqlite_adapter_readonly_discovery(tmp_path: Path) -> None:
    db = tmp_path / "agent.sqlite3"
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE agent_memories (id INTEGER PRIMARY KEY, content TEXT, created_at TEXT, role TEXT)"
    )
    conn.execute(
        "INSERT INTO agent_memories (content, created_at, role) VALUES (?, ?, ?)",
        ("Always run pytest before commit.", "2026-05-10", "user"),
    )
    conn.commit()
    conn.close()

    files, entries = load_memories(db, MemlintConfig())
    assert len(files) == 1
    assert len(entries) == 1
    assert entries[0].origin == "user_explicit"
    assert entries[0].timestamp == "2026-05-10"
    assert "::agent_memories" in entries[0].source_file


def test_recursive_discovery_respects_ignore(tmp_path: Path) -> None:
    (tmp_path / ".cursorrules").write_text("- Always use strict types.\n", encoding="utf-8")
    ignored = tmp_path / "node_modules"
    ignored.mkdir()
    (ignored / "MEMORY.md").write_text("- Should be ignored.\n", encoding="utf-8")

    files, entries = load_memories(tmp_path, MemlintConfig())
    assert len(files) == 1
    assert files[0].name == ".cursorrules"
    assert len(entries) == 1


def test_adapters_never_self_ingest_memlint_reports(tmp_path: Path) -> None:
    (tmp_path / "report.md").write_text("# memlint Audit Report\n\n- Fake row\n", encoding="utf-8")
    (tmp_path / "report.json").write_text(
        json.dumps({"target": ".", "entries": [], "issues": [], "summary": {}}),
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text("# Repo Docs\n- Not memory\n", encoding="utf-8")
    (tmp_path / "MEMORY.md").write_text("- [2026-06-01] [user] Real memory.\n", encoding="utf-8")

    _, entries = load_memories(tmp_path, MemlintConfig())
    assert len(entries) == 1
    assert entries[0].text == "[2026-06-01] [user] Real memory."


def test_discovery_skips_oversized_files(tmp_path: Path) -> None:
    cfg = MemlintConfig()
    cfg.budget.max_file_size_bytes = 100
    (tmp_path / "huge.md").write_text("- " + ("x" * 200) + "\n", encoding="utf-8")
    (tmp_path / "small.md").write_text("- [2026-06-01] [user] Small.\n", encoding="utf-8")

    files, entries = load_memories(tmp_path, cfg)
    assert [f.name for f in files] == ["small.md"]
    assert len(entries) == 1


def test_cursor_mdc_skips_yaml_frontmatter_with_exact_line_numbers(tmp_path: Path) -> None:
    rules_dir = tmp_path / ".cursor" / "rules"
    rules_dir.mkdir(parents=True)
    mdc = rules_dir / "python.mdc"
    mdc.write_text(
        "---\n"
        "description: Python coding rules\n"
        "globs: *.py\n"
        "---\n"
        "- [2026-06-01] [user] Always use uv.\n",
        encoding="utf-8",
    )
    files, entries = load_memories(mdc, MemlintConfig())
    assert len(files) == 1
    assert len(entries) == 1
    assert entries[0].line_range == (5, 5)
    assert "Always use uv." in entries[0].text
