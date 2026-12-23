"""Deterministic mock semantic analyzer for --mock mode (zero API key required)."""

from __future__ import annotations

import re

from memlint.config import MemlintConfig
from memlint.models import Issue, MemoryEntry
from memlint.tokens import redact_secrets

# Mutually exclusive preference / tech-stack groups: (topic_name, [(choice_label, regex), ...])
_CONFLICT_GROUPS: list[tuple[str, list[tuple[str, re.Pattern[str]]]]] = [
    (
        "Python package manager",
        [
            (
                "uv",
                re.compile(
                    r"(?i)\b(?:use|prefer|switch(?:ed)? to|always use)\s+uv\b|使用\s*uv|改用\s*uv"
                ),
            ),
            ("poetry", re.compile(r"(?i)\b(?:use|prefer|always use)\s+poetry\b|使用\s*poetry")),
            (
                "pip",
                re.compile(
                    r"(?i)\b(?:only\s+use|always\s+use|stick\s+to)\s+pip\b|只用\s*pip|坚持用\s*pip"
                ),
            ),
            ("conda", re.compile(r"(?i)\b(?:use|prefer|always use)\s+conda\b|使用\s*conda")),
        ],
    ),
    (
        "Database engine",
        [
            (
                "PostgreSQL",
                re.compile(
                    r"(?i)\b(?:use|prefer|standardize on|migrated to|database is)\s+postgres(?:ql)?\b|数据库用\s*postgres"
                ),
            ),
            (
                "MySQL",
                re.compile(
                    r"(?i)\b(?:use|prefer|standardize on|database is)\s+mysql\b|数据库用\s*mysql"
                ),
            ),
            (
                "MongoDB",
                re.compile(
                    r"(?i)\b(?:use|prefer|standardize on|database is)\s+mongodb\b|数据库用\s*mongodb"
                ),
            ),
        ],
    ),
    (
        "Indentation style",
        [
            ("tabs", re.compile(r"(?i)\b(?:use|prefer|always use)\s+tabs\b|缩进用\s*tab")),
            (
                "spaces",
                re.compile(r"(?i)\b(?:use|prefer|always use)\s+(?:2|4)?\s*spaces\b|缩进用空格"),
            ),
        ],
    ),
    (
        "Response language",
        [
            (
                "English only",
                re.compile(
                    r"(?i)\b(?:always|only)\s+(?:reply|respond)\s+in\s+english\b|只用英文回复"
                ),
            ),
            (
                "Chinese only",
                re.compile(
                    r"(?i)\b(?:always|only)\s+(?:reply|respond)\s+in\s+chinese\b|只用中文回复|始终用中文"
                ),
            ),
        ],
    ),
    (
        "API style",
        [
            ("REST", re.compile(r"(?i)\b(?:use|prefer|only)\s+rest(?:\s+apis?)?\b")),
            ("GraphQL", re.compile(r"(?i)\b(?:use|prefer|only)\s+graphql\b")),
        ],
    ),
    (
        "Deployment target",
        [
            ("AWS", re.compile(r"(?i)\b(?:deploy|hosted|infra)\s+(?:on|to)\s+aws\b|部署在\s*aws")),
            ("GCP", re.compile(r"(?i)\b(?:deploy|hosted|infra)\s+(?:on|to)\s+gcp\b|部署在\s*gcp")),
            ("on-prem", re.compile(r"(?i)\b(?:deploy|hosted)\s+on-?prem(?:ises)?\b|私有化部署")),
        ],
    ),
    (
        "Framework / UI library",
        [
            (
                "React",
                re.compile(
                    r"(?i)\b(?:frontend|ui)\s+(?:uses|is|must use)\s+react\b|前端用\s*react"
                ),
            ),
            (
                "Vue",
                re.compile(r"(?i)\b(?:frontend|ui)\s+(?:uses|is|must use)\s+vue\b|前端用\s*vue"),
            ),
            (
                "Svelte",
                re.compile(
                    r"(?i)\b(?:frontend|ui)\s+(?:uses|is|must use)\s+svelte\b|前端用\s*svelte"
                ),
            ),
        ],
    ),
    (
        "Type annotations policy",
        [
            (
                "strict typing",
                re.compile(
                    r"(?i)\b(?:always|must)\s+(?:add|use|include)\s+type\s+(?:hints|annotations)\b|必须加类型注解"
                ),
            ),
            (
                "no typing",
                re.compile(
                    r"(?i)\b(?:never|do not|don't|skip)\s+(?:add|use|write)\s+type\s+(?:hints|annotations)\b|不要写类型注解"
                ),
            ),
        ],
    ),
]

_STALE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"(?i)\b(?:deprecated|obsolete|outdated|no longer used|sunset(?:ted)?|legacy only|migrated away from)\b"
    ),
    re.compile(
        r"(?i)\b(?:python\s*3\.[678]|node\s*1[246]|react\s*16|openai\s*v0\.28|gpt-3\.5-turbo-0301)\b"
    ),
    re.compile(r"(?:已废弃|已下线|旧版本|不再使用|已迁移走|过期)"),
]

_SPECULATIVE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"(?i)\b(?:probably|might prefer|seems to|likely prefers?|i guess|i assume|assumed that|possibly|unclear if|unconfirmed|inferred that)\b"
    ),
    re.compile(r"(?:可能偏好|猜测用户|似乎喜欢|估计是|好像倾向|未经确认|推测用户|大概率)"),
]

_AMBIGUITY_PATTERNS: list[re.Pattern[str]] = [
    re.compile(
        r"(?i)\b(?:make it better|keep it clean|do the usual|handle (?:it|things) properly|as discussed|same as before|be smart about it|fix stuff|use best practices)\b"
    ),
    re.compile(r"(?:按老规矩|看着办|优化一下|差不多就行|处理好一点|照旧|尽量弄好)"),
]


def _authority_rank(entry: MemoryEntry) -> tuple[int, str]:
    """Higher tuple wins: user_explicit > unknown > assistant_inferred, then newer timestamp."""
    origin_score = {"user_explicit": 2, "unknown": 1, "assistant_inferred": 0}[entry.origin]
    ts = entry.timestamp or ""
    return (origin_score, ts)


def run_mock_semantic(entries: list[MemoryEntry], config: MemlintConfig) -> list[Issue]:
    """Run deterministic semantic rules for --mock mode."""
    issues: list[Issue] = []
    rules = config.rules

    # 1. Conflict detection across entries using authority hierarchy
    if rules.conflict:
        for topic, choices in _CONFLICT_GROUPS:
            hits: list[tuple[str, MemoryEntry]] = []
            for entry in entries:
                for label, pattern in choices:
                    if pattern.search(entry.text):
                        hits.append((label, entry))
                        break
            distinct_labels = {label for label, _ in hits}
            if len(distinct_labels) < 2:
                continue

            # Pick the highest-authority (and latest) entry as winner.
            winner_label, winner = max(
                hits, key=lambda item: (_authority_rank(item[1]), entries.index(item[1]))
            )
            for label, entry in hits:
                if label == winner_label:
                    continue
                issues.append(
                    Issue(
                        rule_id="conflict",
                        layer="semantic",
                        severity="error",
                        confidence=0.92,
                        source_file=entry.source_file,
                        line_range=entry.line_range,
                        entry_ids=[entry.id, winner.id],
                        quote=redact_secrets(entry.text)[:240],
                        reason=(
                            f"Conflicts on {topic}: this entry specifies '{label}', while higher-authority/newer "
                            f"entry at {winner.source_file}:L{winner.line_range[0]} specifies '{winner_label}'."
                        ),
                        suggested_action="delete",
                        related_line_range=winner.line_range,
                    )
                )

    # 2. Stale, Speculative, Ambiguity per entry
    for entry in entries:
        safe_quote = redact_secrets(entry.text)[:240]

        if rules.stale and any(pat.search(entry.text) for pat in _STALE_PATTERNS):
            issues.append(
                Issue(
                    rule_id="stale",
                    layer="semantic",
                    severity="warn",
                    confidence=0.88,
                    source_file=entry.source_file,
                    line_range=entry.line_range,
                    entry_ids=[entry.id],
                    quote=safe_quote,
                    reason="Entry references deprecated, obsolete, or superseded tooling/facts.",
                    suggested_action="delete",
                )
            )

        if rules.speculative and any(pat.search(entry.text) for pat in _SPECULATIVE_PATTERNS):
            conf = 0.93 if entry.origin == "assistant_inferred" else 0.82
            issues.append(
                Issue(
                    rule_id="speculative",
                    layer="semantic",
                    severity="warn",
                    confidence=conf,
                    source_file=entry.source_file,
                    line_range=entry.line_range,
                    entry_ids=[entry.id],
                    quote=safe_quote,
                    reason="Entry contains unverified speculation or AI-inferred assumption without user confirmation.",
                    suggested_action="delete",
                )
            )

        if rules.ambiguity and any(pat.search(entry.text) for pat in _AMBIGUITY_PATTERNS):
            issues.append(
                Issue(
                    rule_id="ambiguity",
                    layer="semantic",
                    severity="info",
                    confidence=0.85,
                    source_file=entry.source_file,
                    line_range=entry.line_range,
                    entry_ids=[entry.id],
                    quote=safe_quote,
                    reason="Entry is vague or under-specified and may mislead downstream agent reasoning.",
                    suggested_action="update",
                )
            )

    return issues
