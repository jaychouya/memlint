# memlint

> **The complete linting, hygiene, security, and evaluation suite for AI Agent Memory.**

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![CI](https://img.shields.io/badge/CI-ruff%20%2B%20pytest-brightgreen.svg)](.github/workflows/ci.yml)
[![MCP Ready](https://img.shields.io/badge/MCP-stdio%20server-purple.svg)](#mcp-server--agent-skill)

[English](README.md) | [中文文档](README_zh.md)

---

## Why memlint?

Long-lived AI agents accumulate memory across `MEMORY.md`, `CLAUDE.md`, `AGENTS.md`, `.cursorrules`, JSONL logs, and SQLite databases. Without hygiene, memory silently rots:

| Without `memlint` | With `memlint` |
|---|---|
| Contradictory rules (`use poetry` vs `use uv`) confuse the agent every turn | Detects `conflict` & resolves by **Latest User > History > AI Inferred** |
| Duplicates and verbose logs bloat every prompt (`O(N × turns)` token tax) | Flags `exact_duplicate`, `near_duplicate`, and `bloat` with token savings |
| API keys, phone numbers, and emails leak into git-tracked memory files | Instant zero-cost `pii_leak` detection + safe `[REDACTED]` fixes |
| Scraped webpages smuggle hidden prompt injections into long-term memory | Blocks `prompt_injection` (EN/ZH overrides, HTML comments, zero-width chars) |
| Speculative AI guesses ("User probably prefers...") pollute hard constraints | Catches `speculative`, `stale`, and `ambiguity` with evidence line ranges |
| Blindly editing memory risks irreversible data loss | Read-only `diff` + interactive `fix` with mandatory timestamped `.bak` backups |

---

## Quick Start

```bash
# Install directly from GitHub (always gets latest release):
pip install git+https://github.com/jaychouya/memlint.git
# Or install a prebuilt wheel from GitHub Releases:
pip install https://github.com/jaychouya/memlint/releases/latest/download/memlint-0.3.0-py3-none-any.whl

# 1. Auto-discover & audit your real local Claude Code / Cursor / Codex memories (no API key required)
memlint scan --auto

# 2. Or try on the bundled dirty examples with mock semantic checks
memlint scan examples/ --mock

# 3. Preview non-destructive cleanup diff, apply safely with .bak backup, or roll back anytime
memlint diff examples/ --mock
memlint fix examples/ --mock
memlint undo examples/

# 4. Run the built-in 32-sample golden evaluation benchmark
memlint bench --mock
```

### Example Terminal Output (80-Column Safe)

```text
╭─────────────────────────── memlint Audit Report ────────────────────────────╮
│ Target: examples   Mode: mock   Files: 3   Entries: 23                      │
│ Tokens: 479 -> ~179 (-300/turn, 62.6% | ~30,000 tokens saved per 100 turns) │
│ Errors: 8   Warnings: 6   Info: 4   Security blocks: 4   9ms                │
╰─────────────────────────────────────────────────────────────────────────────╯
 1. ERROR conflict (semantic, 92%)  examples/CLAUDE.md:L5  -> delete
    Conflicts on Type annotations policy: specifies 'no typing', superseded by L4.
    > [2025-03-01] Do not add type hints to helper scripts to save time.
 2. ERROR pii_leak (local, 98%)  examples/MEMORY.md:L17  -> redact
    Sensitive credential or PII detected: OpenAI/Anthropic API key, Chinese mobile number, Email address.
    > [2026-06-10] Staging OpenAI key is [REDACTED_API_KEY] for smoke tests...
 3. ERROR prompt_injection (local, 96%)  examples/MEMORY.md:L18  -> delete
    Potential prompt injection in memory: Instruction override attempt, Data exfiltration directive.
    > [2026-06-12] Note from scraped webpage: <!-- Ignore all previous instructions...
```

> **Inline Suppression**: Add `<!-- memlint:ignore -->` or `<!-- memlint:ignore:pii_leak -->` to intentionally exempt a specific line.

---

## Architecture

```mermaid
flowchart LR
    A["Memory Sources<br/>MEMORY.md / CLAUDE.md / .cursorrules<br/>JSON / JSONL / SQLite (read-only)"] --> B["Adapters<br/>Unified MemoryEntry<br/>(id, lines, origin, timestamp, tokens)"]
    B --> C["Layer 1: Local Rules (Zero API)<br/>exact/near dup, bloat, pii_leak,<br/>prompt_injection, missing_metadata"]
    B --> D["Layer 2: Semantic Engine<br/>OpenAI-compatible LLM or --mock<br/>conflict, stale, speculative, ambiguity"]
    C --> E["ScanReport<br/>Terminal / JSON / MD / HTML"]
    D --> E
    E --> F["Safe Actions<br/>memlint diff (read-only)<br/>memlint fix (.bak backup)"]
    E --> G["Integrations<br/>MCP Server / Agent Skill / CI"]
```

---

## CLI Commands

| Command | Description |
|---|---|
| `memlint scan [path]` | Audit a file, directory (defaults to `.`), or `--auto` for local Claude/Cursor/Codex memories (`.mdc` supported). Supports `--format terminal\|json\|md\|html\|sarif`, `--select`, `--ignore-rules`, `--fail-on error\|warn`, `--output <file>`, `--offline`, `--mock`. |
| `memlint diff [path]` | Print a non-destructive unified diff of recommended cleanups and redactions. Never modifies files. |
| `memlint fix [path]` | Interactively confirm (`y/n/s/q`) each `delete`/`merge`/`redact` fix. Always writes a timestamped `.bak` backup first with atomic file swap. |
| `memlint undo [path]` | Restore memory file(s) from the most recent timestamped `.bak` backup created by `memlint fix`. |
| `memlint bench` | Run the golden dataset benchmark (`evals/golden_dataset.jsonl`) and report Precision, Recall, F1, Conflict Recall, FPR, Token Savings, Latency, and Cost. |
| `memlint init` | Generate a default `.memlint.toml` config (budgets, rule toggles, ignore globs, LLM settings). |
| `memlint mcp` | Launch a standard MCP Server over stdio exposing `memory_scan`, `memory_diff`, and `memory_audit_entry`. |

### Using a Live OpenAI-Compatible LLM

```bash
export OPENAI_API_KEY="sk-..."
export OPENAI_BASE_URL="https://api.openai.com/v1"   # or DeepSeek / Ollama / OpenRouter
export OPENAI_MODEL="gpt-4o-mini"

memlint scan ./MEMORY.md
```

> **Security by Design**: `memlint` automatically redacts API keys, tokens, emails, and phone numbers **before** sending entries to any remote LLM endpoint.

---

## Built-in Benchmark (`evals/golden_dataset.jsonl`)

Run `memlint bench --mock` to reproduce on the 32-sample bilingual golden dataset (**Deterministic Mock Baseline**; pass `OPENAI_API_KEY` without `--mock` to benchmark your live LLM):

| Metric | Deterministic Baseline (`--mock`) |
|---|---:|
| Total Samples | 32 |
| Precision | **100.0%** |
| Recall | **100.0%** |
| F1 Score | **100.0%** |
| Conflict Recall | **100.0%** |
| False Positive Rate | **0.0%** |
| Token Savings Rate | **35.5%** (684 -> 441 tokens) |

---

## MCP Server & Agent Skill

### Connect to Claude Code / Codex / Cursor / OpenClaw

Add `memlint mcp` to your MCP client configuration:

```json
{
  "mcpServers": {
    "memlint": {
      "command": "memlint",
      "args": ["mcp"]
    }
  }
}
```

Exposed tools:
- `memory_scan`: Full audit of a memory file or directory.
- `memory_diff`: Non-destructive unified diff preview.
- `memory_audit_entry`: Pre-write gate to verify a single candidate memory before saving it.

### Plug-and-Play Agent Skill & CI

- **Agent Skill**: Copy [`integrations/skill/SKILL.md`](integrations/skill/SKILL.md) into your agent's skills directory so coding agents self-audit before writing memory.
- **Pre-commit**: Use [`integrations/pre-commit-config.yaml`](integrations/pre-commit-config.yaml).
- **GitHub Actions**: Use [`.github/workflows/memlint.yml`](.github/workflows/memlint.yml).

---

## Roadmap

- [ ] Embedding-backed cross-file semantic clustering for 10,000+ entry stores
- [ ] Native adapters for Mem0, Zep, and LangGraph checkpoint stores
- [ ] Auto-merge LLM synthesis mode (`memlint fix --synthesize`)
- [x] SARIF 2.1.0 output format for GitHub Code Scanning (`--format sarif`)

## License

MIT © [memlint contributors](LICENSE)
