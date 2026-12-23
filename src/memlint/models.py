"""Core data models for memlint."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

Origin = Literal["user_explicit", "assistant_inferred", "unknown"]
Severity = Literal["error", "warn", "info"]
SuggestedAction = Literal["keep", "merge", "update", "delete", "redact"]
IssueLayer = Literal["local", "semantic"]

ISSUE_TYPES = (
    "exact_duplicate",
    "near_duplicate",
    "bloat",
    "pii_leak",
    "prompt_injection",
    "missing_metadata",
    "conflict",
    "stale",
    "speculative",
    "ambiguity",
)


class MemoryEntry(BaseModel):
    """Unified representation of a single memory unit from any source."""

    id: str
    source_file: str
    line_range: tuple[int, int]
    text: str
    timestamp: str | None = None
    origin: Origin = "unknown"
    token_count: int = 0
    metadata: dict[str, str] = Field(default_factory=dict)


class Issue(BaseModel):
    """A single audit finding with evidence and remediation guidance."""

    rule_id: str
    layer: IssueLayer
    severity: Severity
    confidence: float = Field(ge=0.0, le=1.0)
    source_file: str
    line_range: tuple[int, int]
    entry_ids: list[str] = Field(default_factory=list)
    quote: str
    reason: str
    suggested_action: SuggestedAction
    replacement_text: str | None = None
    related_line_range: tuple[int, int] | None = None


class ScanSummary(BaseModel):
    """Aggregate statistics for a scan run."""

    files_scanned: int = 0
    entries_scanned: int = 0
    total_tokens: int = 0
    estimated_tokens_after_fix: int = 0
    errors: int = 0
    warnings: int = 0
    infos: int = 0
    duration_ms: int = 0
    mode: Literal["offline", "mock", "llm"] = "offline"
    notice: str | None = None


class ScanReport(BaseModel):
    """Complete output of a memlint scan."""

    target: str
    entries: list[MemoryEntry] = Field(default_factory=list)
    issues: list[Issue] = Field(default_factory=list)
    summary: ScanSummary = Field(default_factory=ScanSummary)
