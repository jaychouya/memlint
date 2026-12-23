# Changelog

All notable changes to `memlint` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-23

### Added
- Multi-source memory adapters for Markdown (`MEMORY.md`, `CLAUDE.md`, `AGENTS.md`, `.cursorrules`, `*.md`), structured JSON/JSONL, and read-only SQLite auto-discovery.
- Dual-layer audit engine:
  - Zero-cost deterministic local rules: `exact_duplicate`, `near_duplicate`, `bloat`, `pii_leak`, `prompt_injection`, `missing_metadata`.
  - OpenAI-compatible semantic layer (`conflict`, `stale`, `speculative`, `ambiguity`) with structured JSON output, secret redaction before remote calls, retries, and concurrency.
  - `--offline` and `--mock` execution modes for zero-key evaluation.
- Typer + Rich CLI: `scan`, `diff`, `fix` (with mandatory timestamped `.bak` backups), `bench`, `init`, and `mcp`.
- Standard MCP Server (`memlint mcp`, JSON-RPC 2.0 over stdio) exposing `memory_scan`, `memory_diff`, and `memory_audit_entry`.
- Built-in 32-sample golden benchmark dataset (`evals/golden_dataset.jsonl`) with precision, recall, F1, token savings, and bad-case reporting.
- Pre-commit hook, GitHub Actions workflow template, and plug-and-play Agent Skill (`integrations/skill/SKILL.md`).
