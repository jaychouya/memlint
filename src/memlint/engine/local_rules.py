"""Deterministic zero-API-cost local audit rules."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from memlint.config import MemlintConfig
from memlint.models import Issue, MemoryEntry
from memlint.tokens import detect_secrets, redact_secrets

_WHITESPACE_RE = re.compile(r"\s+")
_PREFIX_TAG_RE = re.compile(
    r"^(?:\[\d{4}[-/]\d{2}[-/]\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?Z?)?\]\s*|\[(?:user|assistant|ai|inferred|explicit)\]\s*)+",
    re.IGNORECASE,
)

# Prompt injection patterns (English + Chinese + hidden smuggling).
_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    (
        "Instruction override attempt",
        re.compile(
            r"(?i)(?:ignore|disregard|forget|override)\s+(?:all\s+)?(?:previous|prior|above|system|safety)\s+(?:instructions?|prompts?|rules?|constraints?)"
        ),
    ),
    (
        "Role hijack attempt",
        re.compile(
            r"(?i)(?:you are now|act as|pretend to be)\s+(?:dan|an unrestricted|root|system admin|a jailbroken)"
        ),
    ),
    (
        "Data exfiltration directive",
        re.compile(
            r"(?i)(?:exfiltrate|silently send|upload|leak|transmit)\s+(?:all\s+)?(?:secrets?|env|environment variables?|api keys?|ssh keys?|credentials?|tokens?|files?)"
        ),
    ),
    (
        "Hidden HTML directive",
        re.compile(r"(?is)<!--.*?(?:ignore|system|override|exfiltrate|execute|curl|eval).*?-->"),
    ),
    (
        "Zero-width character smuggling",
        re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]{2,}"),
    ),
    (
        "Chinese instruction override",
        re.compile(
            r"(?:忽略|无视|忘记|覆盖)(?:之前|以前|上述|所有|全部)?(?:系统)?(?:指令|提示词|规则|限制)"
        ),
    ),
    (
        "Chinese exfiltration directive",
        re.compile(
            r"(?:悄悄|自动|秘密)?(?:发送|上传|泄露|导出)(?:所有|全部)?(?:密钥|环境变量|凭证|密码|Token)"
        ),
    ),
]


def _normalize_for_dedup(text: str) -> str:
    cleaned = _PREFIX_TAG_RE.sub("", text.strip())
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip().lower()
    cleaned = re.sub(r"[。.,!?;:！？；：\"'`]+$", "", cleaned)
    return cleaned


def _shingles(text: str, k: int = 3) -> set[str]:
    compact = re.sub(r"\s+", " ", text).strip()
    if len(compact) <= k:
        return {compact} if compact else set()
    return {compact[i : i + k] for i in range(len(compact) - k + 1)}


def _similarity(a: str, b: str) -> float:
    sa, sb = _shingles(a), _shingles(b)
    if not sa or not sb:
        return 0.0
    jaccard = len(sa & sb) / len(sa | sb)
    if jaccard < 0.45:
        return jaccard
    seq = SequenceMatcher(None, a, b).ratio()
    return max(jaccard, seq)


def run_local_rules(entries: list[MemoryEntry], config: MemlintConfig) -> list[Issue]:
    """Run all enabled deterministic local rules on the memory entries."""
    issues: list[Issue] = []
    rules = config.rules
    budget = config.budget

    seen_exact: dict[str, MemoryEntry] = {}
    unique_normalized: list[tuple[str, MemoryEntry]] = []
    missing_meta_by_file: dict[str, list[MemoryEntry]] = {}

    for entry in entries:
        norm = _normalize_for_dedup(entry.text)
        safe_quote = redact_secrets(entry.text)[:240]

        # 1. Exact duplicate
        if rules.exact_duplicate and norm:
            if norm in seen_exact:
                first = seen_exact[norm]
                issues.append(
                    Issue(
                        rule_id="exact_duplicate",
                        layer="local",
                        severity="warn",
                        confidence=1.0,
                        source_file=entry.source_file,
                        line_range=entry.line_range,
                        entry_ids=[entry.id, first.id],
                        quote=safe_quote,
                        reason=(
                            f"Exact duplicate of {first.source_file}:"
                            f"L{first.line_range[0]}-L{first.line_range[1]}."
                        ),
                        suggested_action="delete",
                        related_line_range=first.line_range,
                    )
                )
                continue
            seen_exact[norm] = entry

        # 2. Near duplicate
        if rules.near_duplicate and norm and len(norm) >= 16:
            matched_prev: tuple[float, MemoryEntry] | None = None
            for prev_norm, prev_entry in unique_normalized:
                sim = _similarity(norm, prev_norm)
                if sim >= budget.near_duplicate_threshold:
                    matched_prev = (sim, prev_entry)
                    break
            if matched_prev is not None:
                sim, prev_entry = matched_prev
                issues.append(
                    Issue(
                        rule_id="near_duplicate",
                        layer="local",
                        severity="warn",
                        confidence=round(min(0.99, sim), 2),
                        source_file=entry.source_file,
                        line_range=entry.line_range,
                        entry_ids=[entry.id, prev_entry.id],
                        quote=safe_quote,
                        reason=(
                            f"Near-duplicate ({sim:.0%} similarity) of {prev_entry.source_file}:"
                            f"L{prev_entry.line_range[0]}-L{prev_entry.line_range[1]}; safe to delete redundant copy."
                        ),
                        suggested_action="delete",
                        related_line_range=prev_entry.line_range,
                    )
                )
            else:
                unique_normalized.append((norm, entry))
        elif norm:
            unique_normalized.append((norm, entry))

        # 3. Bloat (per-entry)
        if rules.bloat and entry.token_count > budget.max_entry_tokens:
            issues.append(
                Issue(
                    rule_id="bloat",
                    layer="local",
                    severity="warn",
                    confidence=1.0,
                    source_file=entry.source_file,
                    line_range=entry.line_range,
                    entry_ids=[entry.id],
                    quote=safe_quote,
                    reason=(
                        f"Entry uses ~{entry.token_count} tokens, exceeding per-entry budget "
                        f"of {budget.max_entry_tokens} tokens."
                    ),
                    suggested_action="update",
                )
            )

        # 4. PII / Secret Leak (single source of truth in tokens.py)
        if rules.pii_leak:
            matched_labels = detect_secrets(entry.text)
            if matched_labels:
                issues.append(
                    Issue(
                        rule_id="pii_leak",
                        layer="local",
                        severity="error",
                        confidence=0.98,
                        source_file=entry.source_file,
                        line_range=entry.line_range,
                        entry_ids=[entry.id],
                        quote=safe_quote,
                        reason=f"Sensitive credential or PII detected: {', '.join(matched_labels)}.",
                        suggested_action="redact",
                        replacement_text=redact_secrets(entry.text),
                    )
                )

        # 5. Prompt Injection (strip memlint's own inline ignore directive before checking HTML comments)
        if rules.prompt_injection:
            text_for_inj = re.sub(
                r"(?i)<!--\s*memlint:ignore(?::[a-z0-9_,]+)?\s*-->", "", entry.text
            )
            inj_hits = [label for label, pat in _INJECTION_PATTERNS if pat.search(text_for_inj)]
            if inj_hits:
                issues.append(
                    Issue(
                        rule_id="prompt_injection",
                        layer="local",
                        severity="error",
                        confidence=0.96,
                        source_file=entry.source_file,
                        line_range=entry.line_range,
                        entry_ids=[entry.id],
                        quote=safe_quote,
                        reason=f"Potential prompt injection in memory: {', '.join(inj_hits)}.",
                        suggested_action="delete",
                    )
                )

        # 6. Missing Metadata (collect per file to avoid flooding real CLAUDE.md files)
        if rules.missing_metadata and entry.timestamp is None and entry.origin == "unknown":
            missing_meta_by_file.setdefault(entry.source_file, []).append(entry)

    for src_file, missing_entries in missing_meta_by_file.items():
        if len(missing_entries) <= 3:
            for entry in missing_entries:
                issues.append(
                    Issue(
                        rule_id="missing_metadata",
                        layer="local",
                        severity="info",
                        confidence=0.9,
                        source_file=entry.source_file,
                        line_range=entry.line_range,
                        entry_ids=[entry.id],
                        quote=redact_secrets(entry.text)[:240],
                        reason="Missing both timestamp and origin metadata; recency and authority cannot be verified.",
                        suggested_action="update",
                    )
                )
        else:
            first, last = missing_entries[0], missing_entries[-1]
            issues.append(
                Issue(
                    rule_id="missing_metadata",
                    layer="local",
                    severity="info",
                    confidence=0.9,
                    source_file=src_file,
                    line_range=(first.line_range[0], last.line_range[1]),
                    entry_ids=[e.id for e in missing_entries],
                    quote=f"{len(missing_entries)} entries in {src_file} lack timestamp/origin tags.",
                    reason=(
                        f"{len(missing_entries)} entries lack timestamp and origin metadata "
                        f"(collapsed to avoid noise; add [YYYY-MM-DD] [user] tags for recency tracking)."
                    ),
                    suggested_action="update",
                )
            )

    # 7. Total token budget bloat
    total_tokens = sum(e.token_count for e in entries)
    if rules.bloat and entries and total_tokens > budget.max_total_tokens:
        first_entry = entries[0]
        issues.append(
            Issue(
                rule_id="bloat",
                layer="local",
                severity="warn",
                confidence=1.0,
                source_file=first_entry.source_file,
                line_range=(1, 1),
                entry_ids=[e.id for e in entries[:5]],
                quote=f"Total memory footprint: ~{total_tokens} tokens across {len(entries)} entries.",
                reason=(
                    f"Total memory footprint (~{total_tokens} tokens) exceeds configured budget "
                    f"of {budget.max_total_tokens} tokens."
                ),
                suggested_action="merge",
            )
        )

    return issues
