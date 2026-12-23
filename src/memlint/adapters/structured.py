"""Structured JSON and JSONL memory adapter."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from memlint.models import MemoryEntry, Origin
from memlint.tokens import estimate_tokens

_TEXT_KEYS = ("text", "content", "memory", "fact", "message", "value", "body", "note")
_TIME_KEYS = ("timestamp", "created_at", "updated_at", "date", "time", "ts")
_ORIGIN_KEYS = ("origin", "role", "source", "author", "creator")
_CONTAINER_KEYS = ("memories", "entries", "messages", "items", "records", "data")


def _normalize_origin(raw: Any) -> Origin:
    if not isinstance(raw, str):
        return "unknown"
    low = raw.strip().lower()
    if low in ("user", "human", "user_explicit", "explicit", "owner"):
        return "user_explicit"
    if low in (
        "assistant",
        "ai",
        "model",
        "system_inferred",
        "inferred",
        "assistant_inferred",
        "auto",
    ):
        return "assistant_inferred"
    return "unknown"


def _extract_text(obj: dict[str, Any]) -> str | None:
    for key in _TEXT_KEYS:
        val = obj.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
        if isinstance(val, list):
            parts = [p.get("text", "") if isinstance(p, dict) else str(p) for p in val if p]
            joined = " ".join(p.strip() for p in parts if p.strip())
            if joined:
                return joined
    return None


def _extract_timestamp(obj: dict[str, Any]) -> str | None:
    for key in _TIME_KEYS:
        val = obj.get(key)
        if val is not None and str(val).strip():
            return str(val).strip()
    return None


def _extract_origin(obj: dict[str, Any]) -> Origin:
    for key in _ORIGIN_KEYS:
        if key in obj:
            origin = _normalize_origin(obj[key])
            if origin != "unknown":
                return origin
    return "unknown"


def _record_to_entry(
    obj: Any,
    source: str,
    line_range: tuple[int, int],
    idx: int,
) -> MemoryEntry | None:
    if isinstance(obj, str) and obj.strip():
        text = obj.strip()
        digest = hashlib.sha1(f"{source}:{idx}:{text}".encode()).hexdigest()[:10]
        return MemoryEntry(
            id=f"json-{digest}",
            source_file=source,
            line_range=line_range,
            text=text,
            timestamp=None,
            origin="unknown",
            token_count=estimate_tokens(text),
        )

    if not isinstance(obj, dict):
        return None

    text = _extract_text(obj)
    if not text:
        return None

    entry_id = str(obj.get("id") or "")
    if not entry_id:
        digest = hashlib.sha1(f"{source}:{idx}:{text}".encode()).hexdigest()[:10]
        entry_id = f"json-{digest}"

    metadata = {
        k: str(v)
        for k, v in obj.items()
        if k not in (*_TEXT_KEYS, *_TIME_KEYS, *_ORIGIN_KEYS, "id")
        and isinstance(v, (str, int, float, bool))
    }

    return MemoryEntry(
        id=entry_id,
        source_file=source,
        line_range=line_range,
        text=text,
        timestamp=_extract_timestamp(obj),
        origin=_extract_origin(obj),
        token_count=estimate_tokens(text),
        metadata=metadata,
    )


def parse_jsonl_file(path: Path) -> list[MemoryEntry]:
    """Parse a JSONL file with exact 1-based line numbers per record."""
    source = str(path)
    entries: list[MemoryEntry] = []
    for idx, raw_line in enumerate(
        path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
    ):
        line = raw_line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
        except json.JSONDecodeError:
            continue
        entry = _record_to_entry(obj, source, (idx, idx), idx)
        if entry is not None:
            entries.append(entry)
    return entries


def parse_json_file(path: Path) -> list[MemoryEntry]:
    """Parse a JSON file containing a list, wrapper object, or single memory object."""
    source = str(path)
    raw = path.read_text(encoding="utf-8", errors="replace")
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        return []

    records: list[Any]
    if isinstance(data, list):
        records = data
    elif isinstance(data, dict):
        # Never self-ingest memlint's own generated JSON audit reports.
        if {"target", "entries", "issues", "summary"}.issubset(data.keys()):
            return []
        records = [data]
        for key in _CONTAINER_KEYS:
            if isinstance(data.get(key), list):
                records = data[key]
                break
    else:
        return []

    lines = raw.splitlines()
    entries: list[MemoryEntry] = []
    for idx, rec in enumerate(records, start=1):
        # Locate approximate line number by searching for a snippet of the text.
        line_no = idx
        if isinstance(rec, dict):
            snippet = _extract_text(rec)
            if snippet:
                probe = snippet[:32]
                for ln, text_line in enumerate(lines, start=1):
                    if probe in text_line:
                        line_no = ln
                        break
        entry = _record_to_entry(rec, source, (line_no, line_no), idx)
        if entry is not None:
            entries.append(entry)
    return entries
