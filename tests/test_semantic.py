"""Tests for semantic JSON parsing, prompt templates, and mock semantic rules."""

from __future__ import annotations

import json

from memlint.config import MemlintConfig
from memlint.engine.mock_semantic import run_mock_semantic
from memlint.engine.semantic import load_prompt, parse_semantic_response
from memlint.models import MemoryEntry
from memlint.tokens import estimate_tokens


def test_prompts_exist_and_encode_authority_hierarchy() -> None:
    for name in ("audit.md", "merge.md", "judge.md"):
        content = load_prompt(name)
        assert "user_explicit" in content
        assert "assistant_inferred" in content


def test_parse_semantic_response_handles_fenced_json() -> None:
    entry = MemoryEntry(
        id="e1",
        source_file="MEMORY.md",
        line_range=(4, 4),
        text="Always use poetry.",
        timestamp="2025-01-01",
        origin="user_explicit",
        token_count=estimate_tokens("Always use poetry."),
    )
    raw = (
        "```json\n"
        + json.dumps(
            {
                "issues": [
                    {
                        "rule_id": "conflict",
                        "severity": "error",
                        "confidence": 0.95,
                        "entry_ids": ["e1"],
                        "source_file": "MEMORY.md",
                        "line_range": [4, 4],
                        "quote": "Always use poetry.",
                        "reason": "Superseded by newer uv rule.",
                        "suggested_action": "delete",
                    }
                ]
            }
        )
        + "\n```"
    )

    issues = parse_semantic_response(
        raw, {"e1": entry}, {"conflict", "stale", "speculative", "ambiguity"}
    )
    assert len(issues) == 1
    assert issues[0].rule_id == "conflict"
    assert issues[0].layer == "semantic"
    assert issues[0].line_range == (4, 4)


def test_mock_semantic_detects_all_four_categories() -> None:
    entries = [
        MemoryEntry(
            id="1",
            source_file="M.md",
            line_range=(1, 1),
            text="Always use uv.",
            timestamp="2026-06-01",
            origin="user_explicit",
            token_count=5,
        ),
        MemoryEntry(
            id="2",
            source_file="M.md",
            line_range=(2, 2),
            text="Always use poetry.",
            timestamp="2025-01-01",
            origin="user_explicit",
            token_count=5,
        ),
        MemoryEntry(
            id="3",
            source_file="M.md",
            line_range=(3, 3),
            text="Runs on Python 3.7 (deprecated).",
            timestamp="2024-01-01",
            origin="user_explicit",
            token_count=8,
        ),
        MemoryEntry(
            id="4",
            source_file="M.md",
            line_range=(4, 4),
            text="User probably prefers verbose logs.",
            timestamp="2026-06-01",
            origin="assistant_inferred",
            token_count=8,
        ),
        MemoryEntry(
            id="5",
            source_file="M.md",
            line_range=(5, 5),
            text="Make it better as discussed.",
            timestamp="2026-06-01",
            origin="user_explicit",
            token_count=6,
        ),
    ]
    issues = run_mock_semantic(entries, MemlintConfig())
    found = {i.rule_id for i in issues}
    assert {"conflict", "stale", "speculative", "ambiguity"}.issubset(found)


def test_parse_semantic_response_drops_hallucinated_ids_and_pins_anchor_lines() -> None:
    entry = MemoryEntry(
        id="real-1",
        source_file="CLAUDE.md",
        line_range=(12, 12),
        text="Always use poetry.",
        timestamp="2025-01-01",
        origin="user_explicit",
        token_count=4,
    )
    raw = json.dumps(
        {
            "issues": [
                {
                    "rule_id": "conflict",
                    "severity": "error",
                    "confidence": 0.9,
                    "entry_ids": ["hallucinated-999"],
                    "source_file": "FAKE.md",
                    "line_range": [1, 1],
                    "quote": "Made up",
                    "reason": "Hallucinated entry.",
                    "suggested_action": "delete",
                },
                {
                    "rule_id": "conflict",
                    "severity": "error",
                    "confidence": 0.95,
                    "entry_ids": ["real-1"],
                    "source_file": "WRONG.md",
                    "line_range": [999, 999],
                    "quote": "Always use poetry.",
                    "reason": "Superseded by uv.",
                    "suggested_action": "delete",
                },
            ]
        }
    )
    issues = parse_semantic_response(raw, {"real-1": entry}, {"conflict"})
    assert len(issues) == 1
    assert issues[0].source_file == "CLAUDE.md"
    assert issues[0].line_range == (12, 12)


def test_llm_failure_gracefully_falls_back_to_local_rules(monkeypatch) -> None:
    from memlint.engine import audit_entries

    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-fake-key-for-fallback")

    def _boom(_entries, _cfg):
        raise RuntimeError("HTTP 429 Too Many Requests")

    monkeypatch.setattr("memlint.engine.run_llm_semantic", _boom)
    entries = [
        MemoryEntry(
            id="e1",
            source_file="MEMORY.md",
            line_range=(1, 1),
            text="Prod token is ghp_1234567890abcdefghij1234567890abcd.",
            timestamp="2026-06-01",
            origin="user_explicit",
            token_count=10,
        )
    ]
    report = audit_entries(entries, MemlintConfig(), offline=False, mock=False)
    assert report.summary.mode == "offline"
    assert report.summary.notice is not None and "429" in report.summary.notice
    assert any(i.rule_id == "pii_leak" for i in report.issues)
