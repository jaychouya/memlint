# memlint

> **AI Agent 记忆的完整静态检查、清洗、安全审计与评测套件。**
> *The complete linting, hygiene, security, and evaluation suite for AI Agent Memory.*

[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![CI](https://img.shields.io/badge/CI-ruff%20%2B%20pytest-brightgreen.svg)](.github/workflows/ci.yml)
[![MCP Ready](https://img.shields.io/badge/MCP-stdio%20server-purple.svg)](#mcp-server-与-agent-skill-接入)

[English](README.md) | [中文文档](README_zh.md)

---

## 为什么需要 memlint？

随着 Coding Agent 与个人助手长期运行，`MEMORY.md`、`CLAUDE.md`、`AGENTS.md`、`.cursorrules`、JSONL 日志与 SQLite 记忆库会不断积累“脏记忆”，悄悄拖垮推理质量与 Token 账单：

| 没有 `memlint` | 使用 `memlint` |
|---|---|
| 前后矛盾的偏好（`用 poetry` vs `用 uv`）每轮都在误导 Agent | 语义层精准识别 `conflict`，严格遵循 **用户最新明确表达 > 历史记录 > AI 推断** |
| 重复条目与超长流水账每轮注入 Prompt（`O(N × 轮数)` Token 浪费） | 零成本检出 `exact_duplicate`、`near_duplicate`、`bloat` 并量化节省率 |
| API Key、Token、手机号、邮箱、身份证误入记忆文件并提交到 Git | 毫秒级 `pii_leak` 检出，报告与远程 LLM 请求前强制脱敏 |
| 抓取网页内容把提示词注入藏进长期记忆 | 拦截中英文越权指令、隐藏 HTML 注释与零宽字符走私（`prompt_injection`） |
| AI 自己脑补的猜测（“用户可能喜欢…”）污染硬约束 | 检出 `speculative`、`stale`、`ambiguity`，每条附带证据行号与原文引用 |
| 直接改写记忆文件容易误删重要约束 | `diff` 严格只读预览，`fix` 逐条确认（`y/n/s/q`）并强制生成带时间戳 `.bak` 备份 |

---

## 一行安装与快速体验

```bash
# 直接从 GitHub 安装（始终获取最新版）：
pip install git+https://github.com/jaychouya/memlint.git
# 或从 GitHub Releases 下载预编译 wheel 安装：
pip install https://github.com/jaychouya/memlint/releases/latest/download/memlint-0.3.0-py3-none-any.whl

# 1. 一键自动发现并体检你本机真实的 Claude Code / Cursor / Codex 记忆（无需 API Key）
memlint scan --auto

# 2. 或用内置脏记忆样例体验双层审计
memlint scan examples/ --mock

# 3. 只读 diff 预览 -> 带 .bak 备份安全修复 -> 随时一键回滚
memlint diff examples/ --mock
memlint fix examples/ --mock
memlint undo examples/

# 4. 运行内置 32 条黄金评测基准
memlint bench --mock
```

### 终端输出示例（80 列安全排版）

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
```

> **行内豁免**：在刻意保留的示例行末尾添加 `<!-- memlint:ignore -->` 或 `<!-- memlint:ignore:pii_leak -->` 即可单行跳过检查。

---

## 系统架构

```mermaid
flowchart LR
    A["多源记忆文件<br/>MEMORY.md / CLAUDE.md / .cursorrules<br/>JSON / JSONL / SQLite (只读)"] --> B["适配器层<br/>统一 MemoryEntry<br/>(id, 行号, 来源, 时间戳, Token)"]
    B --> C["第一层：本地快速规则（零成本）<br/>完全/近似重复、膨胀、敏感泄露、<br/>提示词注入、元数据缺失"]
    B --> D["第二层：语义审计层（LLM / --mock）<br/>冲突、过期、AI 脑补、表述含糊"]
    C --> E["结构化报告<br/>Terminal / JSON / MD / HTML"]
    D --> E
    E --> F["安全修复<br/>memlint diff（只读）<br/>memlint fix（强制 .bak 备份）"]
    E --> G["生态集成<br/>MCP Server / Agent Skill / CI"]
```

---

## 完整命令表

| 命令 | 说明 |
|---|---|
| `memlint scan [path]` | 扫描单个文件、目录（默认 `.`）或 `--auto` 自动发现本机 Claude/Cursor(`.mdc`)/Codex 记忆。支持 `--format terminal\|json\|md\|html\|sarif`、`--select`、`--ignore-rules`、`--fail-on error\|warn`、`--output <file>`、`--offline`、`--mock`。 |
| `memlint diff [path]` | 生成建议清理/合并/脱敏后的 unified diff，绝不改写原文件。 |
| `memlint fix [path]` | 交互式逐条确认（`y/n/s/q`）应用 `delete`/`merge`/`redact`，写入前强制生成带时间戳 `.bak` 备份并原子替换。 |
| `memlint undo [path]` | 一键从最近一次 `memlint fix` 生成的 `.bak` 备份中恢复原文件。 |
| `memlint bench` | 运行 `evals/golden_dataset.jsonl` 黄金基准，输出精确率、召回率、F1、冲突召回率、误报率、Token 节省率、延迟、成本与 Bad Case。 |
| `memlint init` | 生成默认 `.memlint.toml` 配置文件（Token 预算、规则开关、忽略路径、模型参数）。 |
| `memlint mcp` | 以标准 MCP Server（stdio）模式启动，暴露 `memory_scan`、`memory_diff`、`memory_audit_entry` 工具。 |

### 接入 OpenAI 兼容大模型

```bash
export OPENAI_API_KEY="sk-..."
export OPENAI_BASE_URL="https://api.openai.com/v1"   # 支持 OpenAI / DeepSeek / Ollama / OpenRouter
export OPENAI_MODEL="gpt-4o-mini"

memlint scan ./MEMORY.md
```

> **安全边界保障**：在将记忆条目发送给任何远程大模型之前，`memlint` 会先自动对 API Key、Token、手机号、身份证号和邮箱做本地脱敏。

---

## 内置评测基准（`evals/golden_dataset.jsonl`）

运行 `memlint bench --mock` 可一键复现 32 条中英双语黄金样本的确定性基线结果（配置 `OPENAI_API_KEY` 且不加 `--mock` 可评测真实大模型）：

| 指标 | 确定性基线（`--mock`） |
|---|---:|
| 样本总数 | 32 |
| Precision（精确率） | **100.0%** |
| Recall（召回率） | **100.0%** |
| F1 Score | **100.0%** |
| Conflict Recall（冲突召回率） | **100.0%** |
| False Positive Rate（误报率） | **0.0%** |
| Token 节省率 | **35.5%**（684 -> 441 tokens） |

---

## MCP Server 与 Agent Skill 接入

### 接入 Claude Code / Codex / Cursor / OpenClaw

在 MCP 客户端配置文件中加入：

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

提供三个标准工具：
- `memory_scan`：对文件或目录执行完整记忆体检。
- `memory_diff`：只读预览清理 diff。
- `memory_audit_entry`：写入长期记忆前的单条安全与冲突闸门检查。

### Agent Skill / Pre-commit / GitHub Actions

- **Agent Skill**：将 [`integrations/skill/SKILL.md`](integrations/skill/SKILL.md) 放入 Agent 的 Skill 目录，让 Coding Agent 在写入记忆前自动自检。
- **Pre-commit Hook**：参考 [`integrations/pre-commit-config.yaml`](integrations/pre-commit-config.yaml)。
- **GitHub Action**：参考 [`.github/workflows/memlint.yml`](.github/workflows/memlint.yml)。

---

## Roadmap

- [ ] 面向万级记忆库的向量聚类与跨文件去重
- [ ] 原生适配 Mem0、Zep、LangGraph Checkpoint 存储
- [ ] 大模型自动合成合并模式（`memlint fix --synthesize`）
- [x] 输出 SARIF 2.1.0 报告接入 GitHub Code Scanning（`--format sarif`）

## License

MIT © [memlint contributors](LICENSE)
