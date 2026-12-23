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
pip install memlint
# Or from source:
pip install -e ".[dev]"

# Audit a memory directory immediately (zero API key required in --mock or --offline mode)
memlint scan examples/ --mock --format terminal

# Preview non-destructive cleanup diff
memlint diff examples/ --mock

# Run the built-in 32-sample golden evaluation benchmark
memlint bench --mock
```

### Example Terminal Output

```text
╭─────────────────────────── memlint Audit Report ────────────────────────────╮
│ Target: examples/   Mode: mock   Files: 3   Entries: 23                     │
│ Tokens: 452 -> ~259 (-193 / 42.7%)   Errors: 8   Warnings: 7   Info: 3      │
╰─────────────────────────────────────────────────────────────────────────────╯
Sev    Rule               Location                    Action   Conf  Reason & Evidence
ERROR  pii_leak           examples/MEMORY.md:L16      redact    98%  Sensitive credential or PII detected...
ERROR  prompt_injection   examples/MEMORY.md:L17      delete    96%  Potential prompt injection in memory...
ERROR  conflict           examples/MEMORY.md:L4       delete    92%  Conflicts on Python package manager...
WARN   exact_duplicate    examples/MEMORY.md:L6       delete   100%  Exact duplicate of examples/MEMORY.md:L5
WARN   speculative        examples/MEMORY.md:L11      delete    93%  Entry contains unverified speculation...
```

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
| `memlint scan <path>` | Audit a file or directory. Supports `--format terminal\|json\|md\|html`, `--fail-on error\|warn`, `--output <file>`, `--offline`, `--mock`. |
| `memlint diff <path>` | Print a non-destructive unified diff of recommended cleanups and redactions. Never modifies files. |
| `memlint fix <path>` | Interactively confirm (`y/n/s/q`) each `merge`/`delete`/`redact` fix. Always writes a timestamped `.bak` backup first. |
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

Run `memlint bench --mock` to reproduce on the 32-sample bilingual golden dataset:

| Metric | Value (`--mock`) |
|---|---:|
| Total Samples | 32 |
| Precision | **100.0%** |
| Recall | **100.0%** |
| F1 Score | **100.0%** |
| Conflict Recall | **100.0%** |
| False Positive Rate | **0.0%** |
| Token Savings Rate | **>40%** |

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
- [ ] SARIF output format for GitHub Code Scanning

## License

MIT © [memlint contributors](LICENSE)
