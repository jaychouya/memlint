"""Bilingual token estimation and secret masking utilities."""

from __future__ import annotations

import re

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_WORD_RE = re.compile(r"[A-Za-z0-9_]+")
_PUNCT_RE = re.compile(r"[^\sA-Za-z0-9_\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")

# Patterns masked before sending text to external LLMs or writing reports.
_MASK_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bsk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{16,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"), "[REDACTED_SLACK_TOKEN]"),
    (
        re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._-]{20,}\b"),
        r"\1[REDACTED_TOKEN]",
    ),
    (
        re.compile(
            r"(?i)\b((?:api[_-]?key|secret|password|passwd|token)\s*[:=]\s*['\"]?)"
            r"([A-Za-z0-9._/\-+]{8,})(['\"]?)"
        ),
        r"\1[REDACTED]\3",
    ),
    (re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"), "[REDACTED_PHONE]"),
    (
        re.compile(
            r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
        ),
        "[REDACTED_CN_ID]",
    ),
    (re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"), "[REDACTED_EMAIL]"),
]


def estimate_tokens(text: str) -> int:
    """Estimate LLM token count for mixed English/Chinese/code text.

    shortcut: heuristic estimator (~5-10% of cl100k_base), upgrade to tiktoken if exact billing is needed.
    """
    if not text:
        return 0
    cjk = len(_CJK_RE.findall(text))
    words = len(_WORD_RE.findall(text))
    punct = len(_PUNCT_RE.findall(text))
    return max(1, int(cjk * 1.4 + words * 1.3 + punct * 0.5))


def redact_secrets(text: str) -> str:
    """Replace sensitive tokens/PII with safe placeholders."""
    masked = text
    for pattern, replacement in _MASK_PATTERNS:
        masked = pattern.sub(replacement, masked)
    return masked
