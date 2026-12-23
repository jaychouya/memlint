"""OpenAI-compatible LLM semantic audit layer with retries, concurrency, and structured JSON output."""

from __future__ import annotations

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import httpx

from memlint.config import MemlintConfig
from memlint.models import Issue, MemoryEntry
from memlint.tokens import redact_secrets

_PROMPTS_DIR = Path(__file__).resolve().parent.parent / "prompts"
_ALLOWED_SEMANTIC_RULES = {"conflict", "stale", "speculative", "ambiguity"}


def load_prompt(name: str) -> str:
    """Load a prompt template from src/memlint/prompts/."""
    path = _PROMPTS_DIR / name
    return path.read_text(encoding="utf-8")


def _extract_json_object(raw_content: str) -> dict[str, Any]:
    """Parse JSON object from LLM response, stripping markdown code fences if present."""
    text = raw_content.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    match = re.search(r"\{.*\}", text, re.DOTALL)
    if match:
        parsed = json.loads(match.group(0))
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("LLM response did not contain a valid JSON object.")


def parse_semantic_response(
    raw_content: str,
    entries_by_id: dict[str, MemoryEntry],
    enabled_rules: set[str],
) -> list[Issue]:
    """Validate and convert raw LLM JSON output into typed Issue objects."""
    payload = _extract_json_object(raw_content)
    raw_issues = payload.get("issues", [])
    if not isinstance(raw_issues, list):
        return []

    validated: list[Issue] = []
    for item in raw_issues:
        if not isinstance(item, dict):
            continue
        rule_id = str(item.get("rule_id", "")).strip()
        if rule_id not in _ALLOWED_SEMANTIC_RULES or rule_id not in enabled_rules:
            continue

        entry_ids = [str(eid) for eid in item.get("entry_ids", []) if str(eid) in entries_by_id]
        anchor = entries_by_id.get(entry_ids[0]) if entry_ids else None

        source_file = str(item.get("source_file") or (anchor.source_file if anchor else ""))
        raw_lr = item.get("line_range")
        if (
            isinstance(raw_lr, list)
            and len(raw_lr) == 2
            and all(isinstance(x, int) for x in raw_lr)
        ):
            line_range = (raw_lr[0], raw_lr[1])
        elif anchor is not None:
            line_range = anchor.line_range
        else:
            line_range = (1, 1)

        raw_rel = item.get("related_line_range")
        related_line_range = (
            (raw_rel[0], raw_rel[1])
            if isinstance(raw_rel, list)
            and len(raw_rel) == 2
            and all(isinstance(x, int) for x in raw_rel)
            else None
        )

        severity = str(item.get("severity", "warn"))
        if severity not in ("error", "warn", "info"):
            severity = "warn"

        action = str(item.get("suggested_action", "update"))
        if action not in ("keep", "merge", "update", "delete", "redact"):
            action = "update"

        try:
            confidence = float(item.get("confidence", 0.8))
        except (TypeError, ValueError):
            confidence = 0.8
        confidence = max(0.0, min(1.0, confidence))

        quote = redact_secrets(str(item.get("quote") or (anchor.text if anchor else "")))[:240]
        reason = str(item.get("reason") or "Semantic issue detected.").strip()
        replacement = item.get("replacement_text")
        if replacement is not None:
            replacement = str(replacement)

        validated.append(
            Issue(
                rule_id=rule_id,
                layer="semantic",
                severity=severity,  # type: ignore[arg-type]
                confidence=confidence,
                source_file=source_file,
                line_range=line_range,
                entry_ids=entry_ids,
                quote=quote,
                reason=reason,
                suggested_action=action,  # type: ignore[arg-type]
                replacement_text=replacement,
                related_line_range=related_line_range,
            )
        )
    return validated


def _serialize_entries_for_llm(entries: list[MemoryEntry]) -> str:
    """Serialize entries with secrets redacted before leaving the local machine."""
    compact = [
        {
            "id": e.id,
            "source_file": e.source_file,
            "line_range": list(e.line_range),
            "timestamp": e.timestamp,
            "origin": e.origin,
            "text": redact_secrets(e.text),
        }
        for e in entries
    ]
    return json.dumps({"entries": compact}, ensure_ascii=False, indent=2)


def _call_chat_completion(
    batch: list[MemoryEntry],
    system_prompt: str,
    config: MemlintConfig,
    api_key: str,
    client: httpx.Client,
) -> str:
    url = f"{config.llm.resolve_base_url()}/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }
    body: dict[str, Any] = {
        "model": config.llm.resolve_model(),
        "temperature": config.llm.temperature,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": _serialize_entries_for_llm(batch)},
        ],
    }

    last_err: Exception | None = None
    for attempt in range(config.llm.max_retries):
        try:
            resp = client.post(url, headers=headers, json=body, timeout=config.llm.timeout_seconds)
            if resp.status_code == 400 and "response_format" in resp.text:
                # Fallback for OpenAI-compatible servers that do not support json_object mode.
                body.pop("response_format", None)
                resp = client.post(
                    url, headers=headers, json=body, timeout=config.llm.timeout_seconds
                )
            resp.raise_for_status()
            data = resp.json()
            return str(data["choices"][0]["message"]["content"])
        except Exception as exc:
            last_err = exc
            if attempt + 1 < config.llm.max_retries:
                time.sleep(min(2.0**attempt, 8.0))
    raise RuntimeError(
        f"LLM semantic audit failed after {config.llm.max_retries} retries: {last_err}"
    )


def run_llm_semantic(entries: list[MemoryEntry], config: MemlintConfig) -> list[Issue]:
    """Run LLM semantic audit across batches using OpenAI-compatible HTTP API."""
    if not entries:
        return []

    api_key = config.llm.resolve_api_key()
    if not api_key:
        raise RuntimeError(
            "No API key found for LLM semantic layer. Set OPENAI_API_KEY, or pass --offline or --mock."
        )

    enabled_rules = {r for r in _ALLOWED_SEMANTIC_RULES if getattr(config.rules, r, False)}
    if not enabled_rules:
        return []

    system_prompt = load_prompt("audit.md")
    total_tokens = sum(e.token_count for e in entries)
    # First-principles batching: keep all entries in one call when within context budget so
    # cross-entry conflicts are never split across blind batch boundaries.
    if total_tokens <= 24_000:
        batches = [entries]
    else:
        batch_size = max(1, config.llm.batch_size)
        batches = [entries[i : i + batch_size] for i in range(0, len(entries), batch_size)]
    entries_by_id = {e.id: e for e in entries}

    issues: list[Issue] = []
    with httpx.Client() as client:
        if len(batches) == 1 or config.llm.max_concurrency <= 1:
            for batch in batches:
                raw = _call_chat_completion(batch, system_prompt, config, api_key, client)
                issues.extend(parse_semantic_response(raw, entries_by_id, enabled_rules))
        else:
            with ThreadPoolExecutor(max_workers=config.llm.max_concurrency) as pool:
                futures = [
                    pool.submit(
                        _call_chat_completion, batch, system_prompt, config, api_key, client
                    )
                    for batch in batches
                ]
                for fut in as_completed(futures):
                    raw = fut.result()
                    issues.extend(parse_semantic_response(raw, entries_by_id, enabled_rules))

    return issues
