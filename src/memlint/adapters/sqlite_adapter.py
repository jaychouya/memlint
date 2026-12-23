"""Read-only SQLite memory database adapter with automatic schema discovery."""

from __future__ import annotations

import hashlib
import sqlite3
from pathlib import Path
from urllib.parse import quote

from memlint.models import MemoryEntry, Origin
from memlint.tokens import estimate_tokens

_TEXT_CANDIDATES = ("text", "content", "memory", "fact", "message", "value", "body", "note")
_TIME_CANDIDATES = ("timestamp", "created_at", "updated_at", "date", "time", "ts")
_ORIGIN_CANDIDATES = ("origin", "role", "source", "author")
_ID_CANDIDATES = ("id", "uuid", "memory_id", "rowid")


def _normalize_origin(val: object) -> Origin:
    if not isinstance(val, str):
        return "unknown"
    low = val.strip().lower()
    if low in ("user", "human", "user_explicit", "explicit"):
        return "user_explicit"
    if low in ("assistant", "ai", "model", "inferred", "assistant_inferred", "auto"):
        return "assistant_inferred"
    return "unknown"


def _pick_column(columns: list[str], candidates: tuple[str, ...]) -> str | None:
    lower_map = {c.lower(): c for c in columns}
    for cand in candidates:
        if cand in lower_map:
            return lower_map[cand]
    return None


def parse_sqlite_file(path: Path) -> list[MemoryEntry]:
    """Inspect a SQLite database in strict read-only mode and export memory rows."""
    resolved = path.resolve()
    uri = f"file:{quote(str(resolved).replace(chr(92), '/'))}?mode=ro"
    source = str(path)
    entries: list[MemoryEntry] = []

    try:
        conn = sqlite3.connect(uri, uri=True)
    except sqlite3.Error:
        return []

    try:
        cur = conn.cursor()
        tables = [
            row[0]
            for row in cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        ]

        for table in tables:
            safe_table = table.replace('"', '""')
            col_info = cur.execute(f'PRAGMA table_info("{safe_table}")').fetchall()
            columns = [row[1] for row in col_info]
            text_col = _pick_column(columns, _TEXT_CANDIDATES)
            if not text_col:
                continue

            id_col = _pick_column(columns, _ID_CANDIDATES)
            time_col = _pick_column(columns, _TIME_CANDIDATES)
            origin_col = _pick_column(columns, _ORIGIN_CANDIDATES)

            select_cols = [f'"{text_col}"']
            select_cols.append(f'"{id_col}"' if id_col else "rowid")
            select_cols.append(f'"{time_col}"' if time_col else "NULL")
            select_cols.append(f'"{origin_col}"' if origin_col else "NULL")

            query = f'SELECT {", ".join(select_cols)} FROM "{safe_table}"'
            for row_idx, (text_val, raw_id, ts_val, orig_val) in enumerate(
                cur.execute(query), start=1
            ):
                if not isinstance(text_val, str) or not text_val.strip():
                    continue
                text = text_val.strip()
                digest = hashlib.sha1(f"{source}:{table}:{raw_id}:{text}".encode()).hexdigest()[:10]
                entry_id = f"sql-{table}-{raw_id}" if raw_id is not None else f"sql-{digest}"
                entries.append(
                    MemoryEntry(
                        id=entry_id,
                        source_file=f"{source}::{table}",
                        line_range=(row_idx, row_idx),
                        text=text,
                        timestamp=str(ts_val).strip()
                        if ts_val is not None and str(ts_val).strip()
                        else None,
                        origin=_normalize_origin(orig_val),
                        token_count=estimate_tokens(text),
                        metadata={"table": table, "storage": "sqlite"},
                    )
                )
    finally:
        conn.close()

    return entries
