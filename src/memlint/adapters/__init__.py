"""Multi-source memory discovery and adapter registry."""

from __future__ import annotations

import fnmatch
from pathlib import Path

from memlint.adapters.markdown import parse_markdown_file
from memlint.adapters.sqlite_adapter import parse_sqlite_file
from memlint.adapters.structured import parse_json_file, parse_jsonl_file
from memlint.config import MemlintConfig
from memlint.models import MemoryEntry

MARKDOWN_NAMES = {"MEMORY.md", "CLAUDE.md", "AGENTS.md", ".cursorrules"}
MARKDOWN_SUFFIXES = {".md", ".markdown", ".mdc"}
JSON_SUFFIXES = {".json"}
JSONL_SUFFIXES = {".jsonl", ".ndjson"}
SQLITE_SUFFIXES = {".db", ".sqlite", ".sqlite3"}


def _is_ignored(path: Path, ignore_patterns: list[str]) -> bool:
    parts = path.parts
    name = path.name
    for pattern in ignore_patterns:
        if fnmatch.fnmatch(name, pattern):
            return True
        if any(fnmatch.fnmatch(part, pattern) for part in parts):
            return True
    return False


def is_supported_file(path: Path) -> bool:
    """Return True if memlint has an adapter for this file."""
    if path.name in MARKDOWN_NAMES:
        return True
    suffix = path.suffix.lower()
    return suffix in (MARKDOWN_SUFFIXES | JSON_SUFFIXES | JSONL_SUFFIXES | SQLITE_SUFFIXES)


def discover_memory_files(target: Path, config: MemlintConfig) -> list[Path]:
    """Discover all supported memory files from a single file or directory recursively."""
    if target.is_file():
        return [target] if is_supported_file(target) else []
    if not target.is_dir():
        raise FileNotFoundError(f"Target path does not exist: {target}")

    found: list[Path] = []
    max_bytes = config.budget.max_file_size_bytes
    for item in sorted(target.rglob("*")):
        if not item.is_file():
            continue
        if _is_ignored(item, config.ignore):
            continue
        if not is_supported_file(item):
            continue
        try:
            if item.stat().st_size > max_bytes:
                continue
        except OSError:
            continue
        found.append(item)
    return found


def load_entries_from_file(path: Path) -> list[MemoryEntry]:
    """Load MemoryEntry items from a single file using the appropriate adapter."""
    suffix = path.suffix.lower()
    if path.name in MARKDOWN_NAMES or suffix in MARKDOWN_SUFFIXES:
        return parse_markdown_file(path)
    if suffix in JSONL_SUFFIXES:
        return parse_jsonl_file(path)
    if suffix in JSON_SUFFIXES:
        return parse_json_file(path)
    if suffix in SQLITE_SUFFIXES:
        return parse_sqlite_file(path)
    return []


def load_memories(target: Path, config: MemlintConfig) -> tuple[list[Path], list[MemoryEntry]]:
    """Discover and parse all memory entries under target."""
    files = discover_memory_files(target, config)
    entries: list[MemoryEntry] = []
    for file_path in files:
        entries.extend(load_entries_from_file(file_path))
    return files, entries


def discover_auto_memory_files(config: MemlintConfig, cwd: Path | None = None) -> list[Path]:
    """Auto-discover real local AI agent memory files across cwd and user home directories."""
    base = cwd or Path.cwd()
    home = Path.home()
    candidates: list[Path] = [
        base / "MEMORY.md",
        base / "CLAUDE.md",
        base / "AGENTS.md",
        base / ".cursorrules",
        home / ".claude" / "CLAUDE.md",
        home / ".codex" / "AGENTS.md",
    ]
    claude_projects = home / ".claude" / "projects"
    if claude_projects.is_dir():
        candidates.extend(sorted(claude_projects.glob("*/memory/*.md")))
    cursor_rules_dir = base / ".cursor" / "rules"
    if cursor_rules_dir.is_dir():
        candidates.extend(sorted(cursor_rules_dir.glob("*.mdc")))

    seen: set[Path] = set()
    found: list[Path] = []
    max_bytes = config.budget.max_file_size_bytes
    for path in candidates:
        if not path.is_file():
            continue
        resolved = path.resolve()
        if resolved in seen:
            continue
        if _is_ignored(path, config.ignore):
            continue
        try:
            if path.stat().st_size > max_bytes:
                continue
        except OSError:
            continue
        seen.add(resolved)
        found.append(path)
    return found


def load_auto_memories(
    config: MemlintConfig, cwd: Path | None = None
) -> tuple[list[Path], list[MemoryEntry]]:
    """Discover and parse auto-discovered local AI agent memory files."""
    files = discover_auto_memory_files(config, cwd=cwd)
    entries: list[MemoryEntry] = []
    for file_path in files:
        entries.extend(load_entries_from_file(file_path))
    return files, entries
