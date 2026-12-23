"""Tests for the golden dataset and benchmark metrics."""

from __future__ import annotations

from memlint.bench import default_dataset_path, run_benchmark


def test_golden_benchmark_meets_quality_bar() -> None:
    ds = default_dataset_path()
    assert ds.is_file()
    metrics = run_benchmark(ds, mock=True)
    assert metrics.total_samples >= 30
    assert metrics.precision >= 0.90
    assert metrics.recall >= 0.90
    assert metrics.f1 >= 0.90
    assert metrics.conflict_recall >= 0.90
    assert metrics.false_positive_rate <= 0.10
    assert metrics.token_savings_rate > 0.0
