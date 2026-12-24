# Changelog

All notable changes to `memlint` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.3.0] - 2026-12-24

### Added
- **Cursor `.cursor/rules/*.mdc` & YAML frontmatter support**: Markdown adapter now skips `--- ... ---` frontmatter while keeping 1-based line numbers exact, and `memlint scan --auto` discovers `.cursor/rules/*.mdc`.
- **CLI rule filtering**: Added `--select` and `--ignore-rules` to `memlint scan` for fast security-only or noise-muted runs without editing `.memlint.toml`.
- **SARIF 2.1.0 output (`--format sarif`)**: Native GitHub Code Scanning / Security tab integration.

### Fixed
- Updated `.github/workflows/memlint.yml` and README install snippets to use `pip install git+https://github.com/jaychouya/memlint.git` so they work out-of-the-box without waiting for PyPI.

## [0.2.1] - 2026-12-23

### End-User Experience Polish
- **Friendly empty state**: Scanning a directory with 0 memory files now explains what happened and suggests next commands (`--auto`, explicit file path, or `examples/ --mock`) instead of saying "No issues found".
- **Loading feedback**: Added Rich terminal status spinners during `scan`, `diff`, and `fix` (skipped in machine-readable JSON/MD/HTML output).
- **Clear next-step CTAs & undo reminder**: `scan` suggests `diff`/`fix` when actionable issues exist; `fix` explains exact change consequences before confirmation and reminds users of `memlint undo` afterward.
- **Human-friendly error messages**: Missing paths and permission errors now explain what went wrong and what to try next instead of printing raw exceptions.

## [0.2.0] - 2026-12-23

### Product, Trust & UX Milestone (P0 + P1)
- **Hard LLM grounding & graceful fallback**: `parse_semantic_response` now drops hallucinated issues referencing non-existent `entry_ids` and always pins `source_file`/`line_range` from verified anchors; LLM API failures gracefully degrade to deterministic local findings with a visible `notice`.
- **Alert fatigue elimination**: Collapsed `missing_metadata` into a single file-level summary when >3 entries lack tags in a file, and allowlisted RFC 2606 example domains (`@example.com`, `@localhost`) and placeholder secret strings (`sk-your-key-...`).
- **One-shot real memory discovery (`memlint scan --auto`)**: Auto-discovers local Claude Code, Codex, Cursor, and project memory files.
- **One-command rollback (`memlint undo`)**: Restores memory files atomically from the latest timestamped `.bak` backup.
- **Honest `merge` vs `delete`**: Near-duplicate drops are labeled `delete`; `merge` with `replacement_text` replaces lines in-place.
- **Value translation & consistent defaults**: Reports display 100-turn token savings and security block counts; MCP server default mode now matches CLI (`mock=False`).

## [0.1.3] - 2026-12-23

### Critical Correctness & Reliability Fixes
- **Zero silent data loss on conflict pairs**: Suppressed `near_duplicate` on **both** entries involved in a semantic `conflict` (loser and winner), preventing `memlint fix` from deleting the newer winning user preference when two conflicting entries share high lexical overlap.
- **Atomic writes & JSONL integrity check**: `fixer.py` now validates remaining JSONL lines before writing and swaps files atomically via `tempfile` + `os.replace`.
- **Oversized file guard**: Added `budget.max_file_size_bytes` (default 5 MB) so recursive scans never stall on huge dataset JSONs.
- **MCP first-write bootstrap**: `memory_audit_entry` now gracefully handles a non-existent `existing_path` when an agent is creating its first memory file.

## [0.1.2] - 2026-12-23

### User Experience Upgrades
- **Zero-key graceful fallback**: Running `memlint scan` without `OPENAI_API_KEY` now automatically runs local rules with a helpful tip instead of failing with an error.
- **80-column-safe terminal output**: Replaced the wide 6-column table with a crisp `ruff`/`clippy`-style layout so reasons and evidence quotes are never truncated on standard terminals.
- **Default current-directory path**: `memlint scan`, `memlint diff`, and `memlint fix` now default to `.` when no path is given.
- **Inline suppression directives**: Support `memlint:ignore` and `memlint:ignore:<rule_id>` inline comments for intentional exceptions in memory files.

## [0.1.1] - 2026-12-23

### Fixed & Improved (First Principles + Occam's Razor)
- Unified secret/PII detection and redaction into a single source of truth (`tokens.py`), fixing redaction parity for Anthropic `sk-ant-` keys and PEM private key blocks.
- Prevented self-ingestion of `memlint`'s own generated JSON/Markdown reports and ignored common non-memory repo files (`README*.md`, `CHANGELOG.md`, `CONTRIBUTING.md`, `package.json`, `tsconfig.json`) by default.
- Hardened `fixer.py` to allow line-atomic edits only on line-oriented formats (`.md`, `.cursorrules`, `.jsonl`), preventing accidental JSON syntax corruption.
- Upgraded LLM semantic batching to send full memory stores in a single call when under 24k tokens, eliminating missed cross-batch conflicts.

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
