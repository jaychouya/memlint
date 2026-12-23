"""Standalone evaluation script for memlint golden_dataset.jsonl."""

from __future__ import annotations

import json
import sys
from dataclasses import asdict
from pathlib import Path

from memlint.bench import run_benchmark


def main() -> int:
    dataset = Path(__file__).resolve().parent / "golden_dataset.jsonl"
    offline = "--offline" in sys.argv
    mock = "--mock" in sys.argv or not offline
    metrics = run_benchmark(dataset, offline=offline, mock=mock)
    print(json.dumps(asdict(metrics), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
