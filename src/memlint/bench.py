"""Built-in benchmark runner evaluating precision, recall, F1, token savings, and bad cases."""

from __future__ import annotations

import json
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from memlint.config import MemlintConfig
from memlint.engine import audit_entries
from memlint.models import MemoryEntry
from memlint.tokens import estimate_tokens


@dataclass
class BadCase:
    sample_id: str
    kind: str  # "false_negative" | "false_positive"
    rule_id: str
    text: str


@dataclass
class BenchMetrics:
    dataset_path: str
    mode: str
    total_samples: int
    true_positives: int
    false_positives: int
    false_negatives: int
    precision: float
    recall: float
    f1: float
    conflict_recall: float
    false_positive_rate: float
    tokens_before: int
    tokens_after: int
    token_savings_rate: float
    latency_ms: int
    estimated_cost_usd: float
    per_rule: dict[str, dict[str, float]] = field(default_factory=dict)
    bad_cases: list[BadCase] = field(default_factory=list)


def default_dataset_path() -> Path:
    """Locate the bundled evals/golden_dataset.jsonl file."""
    candidates = [
        Path.cwd() / "evals" / "golden_dataset.jsonl",
        Path(__file__).resolve().parents[2] / "evals" / "golden_dataset.jsonl",
    ]
    for path in candidates:
        if path.is_file():
            return path
    return candidates[0]


def load_golden_dataset(path: Path) -> list[dict[str, Any]]:
    """Load labeled golden benchmark records from JSONL."""
    records: list[dict[str, Any]] = []
    for idx, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        stripped = line.strip()
        if not stripped:
            continue
        obj = json.loads(stripped)
        obj.setdefault("target_lines", [idx, idx])
        records.append(obj)
    return records


def run_benchmark(
    dataset_path: Path | None = None,
    config: MemlintConfig | None = None,
    *,
    offline: bool = False,
    mock: bool = True,
) -> BenchMetrics:
    """Execute the audit engine on the golden dataset and compute full IR & hygiene metrics."""
    ds_path = dataset_path or default_dataset_path()
    if not ds_path.is_file():
        raise FileNotFoundError(f"Golden dataset not found: {ds_path}")

    cfg = config or MemlintConfig()
    # Keep total token budget high for benchmark so single-item labels aren't polluted by a global bloat alert.
    cfg = cfg.model_copy(deep=True)
    cfg.budget.max_total_tokens = 100_000

    records = load_golden_dataset(ds_path)
    entries: list[MemoryEntry] = []
    expected_by_id: dict[str, set[str]] = {}
    text_by_id: dict[str, str] = {}

    for idx, rec in enumerate(records, start=1):
        sample_id = str(rec["id"])
        lr = rec.get("target_lines", [idx, idx])
        line_range = (int(lr[0]), int(lr[-1]))
        text = str(rec["text"])
        entries.append(
            MemoryEntry(
                id=sample_id,
                source_file=str(ds_path),
                line_range=line_range,
                text=text,
                timestamp=rec.get("timestamp"),
                origin=rec.get("origin", "unknown"),
                token_count=estimate_tokens(text),
            )
        )
        expected_by_id[sample_id] = set(rec.get("expected_issue_types", []))
        text_by_id[sample_id] = text

    started = time.perf_counter()
    report = audit_entries(
        entries,
        cfg,
        target=str(ds_path),
        files_scanned=1,
        offline=offline,
        mock=mock,
    )
    latency_ms = int((time.perf_counter() - started) * 1000)

    predicted_by_id: dict[str, set[str]] = defaultdict(set)
    for issue in report.issues:
        if issue.entry_ids:
            predicted_by_id[issue.entry_ids[0]].add(issue.rule_id)

    tp = fp = fn = 0
    clean_total = 0
    clean_fp = 0
    per_rule_counts: dict[str, list[int]] = defaultdict(lambda: [0, 0, 0])  # [tp, fp, fn]
    bad_cases: list[BadCase] = []

    for sample_id, exp_rules in expected_by_id.items():
        pred_rules = predicted_by_id.get(sample_id, set())
        if not exp_rules:
            clean_total += 1
            if pred_rules:
                clean_fp += 1

        for r in exp_rules & pred_rules:
            tp += 1
            per_rule_counts[r][0] += 1
        for r in pred_rules - exp_rules:
            fp += 1
            per_rule_counts[r][1] += 1
            bad_cases.append(
                BadCase(
                    sample_id=sample_id,
                    kind="false_positive",
                    rule_id=r,
                    text=text_by_id[sample_id],
                )
            )
        for r in exp_rules - pred_rules:
            fn += 1
            per_rule_counts[r][2] += 1
            bad_cases.append(
                BadCase(
                    sample_id=sample_id,
                    kind="false_negative",
                    rule_id=r,
                    text=text_by_id[sample_id],
                )
            )

    precision = tp / (tp + fp) if (tp + fp) else 1.0
    recall = tp / (tp + fn) if (tp + fn) else 1.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0

    c_tp, _, c_fn = per_rule_counts.get("conflict", [0, 0, 0])
    conflict_recall = c_tp / (c_tp + c_fn) if (c_tp + c_fn) else 1.0
    fpr = clean_fp / clean_total if clean_total else 0.0

    tokens_before = report.summary.total_tokens
    tokens_after = report.summary.estimated_tokens_after_fix
    savings = (tokens_before - tokens_after) / tokens_before if tokens_before > 0 else 0.0

    # Estimate API cost (~$0.15/1M input + $0.60/1M output for gpt-4o-mini) when using live LLM mode.
    estimated_cost = 0.0
    if report.summary.mode == "llm":
        estimated_cost = round(
            (tokens_before * 1.5 / 1_000_000) * 0.15 + (tokens_before * 0.4 / 1_000_000) * 0.60, 6
        )

    per_rule: dict[str, dict[str, float]] = {}
    for rule, (r_tp, r_fp, r_fn) in sorted(per_rule_counts.items()):
        r_p = r_tp / (r_tp + r_fp) if (r_tp + r_fp) else 0.0
        r_r = r_tp / (r_tp + r_fn) if (r_tp + r_fn) else 0.0
        r_f1 = (2 * r_p * r_r / (r_p + r_r)) if (r_p + r_r) else 0.0
        per_rule[rule] = {
            "tp": float(r_tp),
            "fp": float(r_fp),
            "fn": float(r_fn),
            "precision": round(r_p, 4),
            "recall": round(r_r, 4),
            "f1": round(r_f1, 4),
        }

    return BenchMetrics(
        dataset_path=str(ds_path),
        mode=report.summary.mode,
        total_samples=len(records),
        true_positives=tp,
        false_positives=fp,
        false_negatives=fn,
        precision=round(precision, 4),
        recall=round(recall, 4),
        f1=round(f1, 4),
        conflict_recall=round(conflict_recall, 4),
        false_positive_rate=round(fpr, 4),
        tokens_before=tokens_before,
        tokens_after=tokens_after,
        token_savings_rate=round(savings, 4),
        latency_ms=latency_ms,
        estimated_cost_usd=estimated_cost,
        per_rule=per_rule,
        bad_cases=bad_cases,
    )
