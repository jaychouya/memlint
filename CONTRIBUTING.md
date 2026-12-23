# Contributing to memlint

Thank you for your interest in contributing to `memlint`!

## Development Setup

```bash
git clone https://github.com/jaychouya/memlint.git
cd memlint
pip install -e ".[dev]"
```

## Quality Checks

Before opening a pull request, make sure all checks pass:

```bash
ruff check .
pytest -q
memlint scan examples/ --mock --format terminal
memlint bench --mock
```

## Design Principles

1. **Evidence-Only Auditing**: Every finding must cite exact source file, line range, and verbatim quote.
2. **Authority Hierarchy**: `user_explicit` (latest) > historical records > `assistant_inferred`.
3. **Never Leak Secrets**: Mask credentials and PII before writing reports or sending prompts to remote LLMs.
4. **Safe Mutations**: `diff` is strictly read-only; `fix` always creates a timestamped `.bak` backup before modifying any file; SQLite adapters open databases in read-only URI mode.

## Submitting Pull Requests

- Keep PRs focused on a single feature, rule, adapter, or bug fix.
- Add unit tests under `tests/` and update `evals/golden_dataset.jsonl` when introducing or tuning detection rules.
- Update `CHANGELOG.md` under `[Unreleased]`.
