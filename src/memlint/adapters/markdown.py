"""Markdown adapter for MEMORY.md, CLAUDE.md, AGENTS.md, .cursorrules, and *.md."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from memlint.models import MemoryEntry, Origin
from memlint.tokens import estimate_tokens

_TIMESTAMP_RE = re.compile(
    r"(?:\b|\[)(\d{4}[-/]\d{2}[-/]\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?Z?)?)(?:\b|\])"
)
_USER_ORIGIN_RE = re.compile(
    r"(?i)(?:\[(?:user|user_explicit|explicit|human)\]|^(?:user|human)\s*[:：]|source\s*[:=]\s*user)"
)
_INFERRED_ORIGIN_RE = re.compile(
    r"(?i)(?:\[(?:assistant|ai|inferred|assistant_inferred|auto)\]|^(?:assistant|ai|inferred)\s*[:：]|source\s*[:=]\s*(?:assistant|ai|inferred))"
)
_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")
_HEADING_RE = re.compile(r"^\s*#{1,6}\s+(.*)$")


def _detect_origin(text: str, section: str) -> Origin:
    if _USER_ORIGIN_RE.search(text):
        return "user_explicit"
    if _INFERRED_ORIGIN_RE.search(text):
        return "assistant_inferred"
    sec_lower = section.lower()
    if any(
        k in sec_lower for k in ("inferred", "auto-captured", "assistant notes", "猜测", "推断")
    ):
        return "assistant_inferred"
    if any(k in sec_lower for k in ("user preference", "explicit", "hard rules", "用户明确")):
        return "user_explicit"
    return "unknown"


def _detect_timestamp(text: str, section: str) -> str | None:
    m = _TIMESTAMP_RE.search(text)
    if m:
        return m.group(1)
    m_sec = _TIMESTAMP_RE.search(section)
    if m_sec:
        return m_sec.group(1)
    return None


def _make_id(source: str, start_line: int, text: str) -> str:
    digest = hashlib.sha1(f"{source}:{start_line}:{text}".encode()).hexdigest()[:10]
    return f"md-{digest}"


def parse_markdown_file(path: Path) -> list[MemoryEntry]:
    """Parse a Markdown or rules file into atomic MemoryEntry items with exact line ranges."""
    raw = path.read_text(encoding="utf-8", errors="replace")
    # Never self-ingest memlint's own generated Markdown audit reports.
    if raw.lstrip().startswith("# memlint Audit Report"):
        return []
    lines = raw.splitlines()
    entries: list[MemoryEntry] = []
    source = str(path)

    # Skip YAML frontmatter (--- ... ---) used by Cursor .mdc and Claude memory files,
    # while keeping 1-based line numbers exact for all body entries.
    start_idx = 1
    if lines and lines[0].strip() == "---":
        for i in range(1, len(lines)):
            if lines[i].strip() in ("---", "..."):
                start_idx = i + 2
                break

    section = ""
    in_code_fence = False
    buf_lines: list[str] = []
    buf_start: int | None = None

    def flush(end_line: int) -> None:
        nonlocal buf_lines, buf_start
        if not buf_lines or buf_start is None:
            buf_lines = []
            buf_start = None
            return
        text = "\n".join(buf_lines).strip()
        if text:
            entries.append(
                MemoryEntry(
                    id=_make_id(source, buf_start, text),
                    source_file=source,
                    line_range=(buf_start, end_line),
                    text=text,
                    timestamp=_detect_timestamp(text, section),
                    origin=_detect_origin(text, section),
                    token_count=estimate_tokens(text),
                    metadata={"section": section} if section else {},
                )
            )
        buf_lines = []
        buf_start = None

    for idx, line in enumerate(lines[start_idx - 1 :], start=start_idx):
        stripped = line.strip()

        if stripped.startswith("```"):
            in_code_fence = not in_code_fence
            if buf_start is None:
                buf_start = idx
            buf_lines.append(line)
            continue

        if in_code_fence:
            buf_lines.append(line)
            continue

        heading_match = _HEADING_RE.match(line)
        if heading_match:
            flush(idx - 1)
            section = heading_match.group(1).strip()
            continue

        if not stripped:
            flush(idx - 1)
            continue

        list_match = _LIST_ITEM_RE.match(line)
        if list_match:
            flush(idx - 1)
            buf_start = idx
            buf_lines = [list_match.group(1).strip()]
            continue

        # Continuation line of a list item or a standalone paragraph.
        if buf_start is None:
            buf_start = idx
        buf_lines.append(stripped)

    flush(len(lines))
    return entries
