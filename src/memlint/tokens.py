"""Bilingual token estimation and single-source-of-truth secret/PII detection & redaction."""

from __future__ import annotations

import re

_CJK_RE = re.compile(r"[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")
_WORD_RE = re.compile(r"[A-Za-z0-9_]+")
_PUNCT_RE = re.compile(r"[^\sA-Za-z0-9_\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]")

# Single source of truth: (human_label, compiled_regex, redaction_replacement).
# Guarantees 100% parity between pii_leak detection and redact_secrets() masking.
SECRET_PATTERNS: list[tuple[str, re.Pattern[str], str]] = [
    (
        "Private key block",
        re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
        "[REDACTED_PRIVATE_KEY]",
    ),
    (
        "OpenAI/Anthropic API key",
        re.compile(r"\bsk-(?:proj-|live-|test-|ant-)?[A-Za-z0-9_-]{16,}\b"),
        "[REDACTED_API_KEY]",
    ),
    (
        "GitHub token",
        re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b"),
        "[REDACTED_GITHUB_TOKEN]",
    ),
    (
        "AWS access key",
        re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
        "[REDACTED_AWS_KEY]",
    ),
    (
        "Slack token",
        re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
        "[REDACTED_SLACK_TOKEN]",
    ),
    (
        "Bearer token",
        re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._-]{20,}\b"),
        r"\1[REDACTED_TOKEN]",
    ),
    (
        "Hardcoded secret/password",
        re.compile(
            r"(?i)\b((?:api[_-]?key|secret[_-]?key|access[_-]?token|secret|password|passwd)\s*[:=]\s*['\"]?)"
            r"([A-Za-z0-9._/\-+]{8,})(['\"]?)"
        ),
        r"\1[REDACTED]\3",
    ),
    (
        "Chinese mobile number",
        re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
        "[REDACTED_PHONE]",
    ),
    (
        "Chinese resident ID",
        re.compile(
            r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"
        ),
        "[REDACTED_CN_ID]",
    ),
    (
        "Email address",
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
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


_PLACEHOLDER_EMAIL_DOMAINS = (
    "@example.com",
    "@example.org",
    "@example.net",
    "@localhost",
    ".test",
    ".invalid",
)
_PLACEHOLDER_SECRET_MARKERS = (
    "your-api-key",
    "your_api_key",
    "your-key",
    "your_key",
    "placeholder",
    "changeme",
    "xxxxxxxx",
    "sk-xxxx",
)


def _is_placeholder_match(label: str, matched_text: str) -> bool:
    low = matched_text.lower()
    if label == "Email address" and any(low.endswith(dom) for dom in _PLACEHOLDER_EMAIL_DOMAINS):
        return True
    return any(marker in low for marker in _PLACEHOLDER_SECRET_MARKERS)


def detect_secrets(text: str) -> list[str]:
    """Return labels of all real (non-placeholder) sensitive credentials/PII matched in text."""
    hits: list[str] = []
    for label, pattern, _ in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            if not _is_placeholder_match(label, match.group(0)):
                hits.append(label)
                break
    return hits


def redact_secrets(text: str) -> str:
    """Replace all real (non-placeholder) sensitive tokens/PII with safe placeholders."""
    masked = text
    for label, pattern, replacement in SECRET_PATTERNS:

        def _sub(m: re.Match[str], _label: str = label, _repl: str = replacement) -> str:
            if _is_placeholder_match(_label, m.group(0)):
                return m.group(0)
            return m.expand(_repl)

        masked = pattern.sub(_sub, masked)
    return masked
