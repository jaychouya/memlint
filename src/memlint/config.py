"""Configuration loading and default .memlint.toml generation."""

from __future__ import annotations

import os
import sys
from pathlib import Path

from pydantic import BaseModel, Field

if sys.version_info >= (3, 11):
    import tomllib
else:
    import tomli as tomllib  # type: ignore[import-not-found]


class BudgetConfig(BaseModel):
    max_entry_tokens: int = 200
    max_total_tokens: int = 4000
    near_duplicate_threshold: float = 0.85
    max_file_size_bytes: int = 5_000_000


class RulesConfig(BaseModel):
    exact_duplicate: bool = True
    near_duplicate: bool = True
    bloat: bool = True
    pii_leak: bool = True
    prompt_injection: bool = True
    missing_metadata: bool = True
    conflict: bool = True
    stale: bool = True
    speculative: bool = True
    ambiguity: bool = True


class LLMConfig(BaseModel):
    api_key_env: str = "OPENAI_API_KEY"
    base_url: str = "https://api.openai.com/v1"
    model: str = "gpt-4o-mini"
    timeout_seconds: float = 45.0
    max_retries: int = 3
    max_concurrency: int = 4
    batch_size: int = 20
    temperature: float = 0.0

    def resolve_api_key(self) -> str | None:
        return os.getenv(self.api_key_env) or os.getenv("OPENAI_API_KEY")

    def resolve_base_url(self) -> str:
        return (os.getenv("OPENAI_BASE_URL") or self.base_url).rstrip("/")

    def resolve_model(self) -> str:
        return os.getenv("OPENAI_MODEL") or self.model


class MemlintConfig(BaseModel):
    ignore: list[str] = Field(
        default_factory=lambda: [
            ".git",
            "node_modules",
            ".venv",
            "venv",
            "__pycache__",
            "dist",
            "build",
            "*.bak",
            "*.bak.*",
            "README*.md",
            "CHANGELOG.md",
            "CONTRIBUTING.md",
            "package.json",
            "package-lock.json",
            "tsconfig.json",
            "memlint-report.*",
        ]
    )
    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    rules: RulesConfig = Field(default_factory=RulesConfig)
    llm: LLMConfig = Field(default_factory=LLMConfig)


DEFAULT_CONFIG_TOML = """# memlint configuration file
# Docs: https://github.com/jaychouya/memlint

ignore = [
  ".git",
  "node_modules",
  ".venv",
  "venv",
  "__pycache__",
  "dist",
  "build",
  "*.bak",
  "*.bak.*",
  "README*.md",
  "CHANGELOG.md",
  "CONTRIBUTING.md",
  "package.json",
  "package-lock.json",
  "tsconfig.json",
  "memlint-report.*",
]

[budget]
max_entry_tokens = 200
max_total_tokens = 4000
near_duplicate_threshold = 0.85
max_file_size_bytes = 5000000

[rules]
exact_duplicate = true
near_duplicate = true
bloat = true
pii_leak = true
prompt_injection = true
missing_metadata = true
conflict = true
stale = true
speculative = true
ambiguity = true

[llm]
api_key_env = "OPENAI_API_KEY"
base_url = "https://api.openai.com/v1"
model = "gpt-4o-mini"
timeout_seconds = 45.0
max_retries = 3
max_concurrency = 4
batch_size = 20
temperature = 0.0
"""


def load_config(path: Path | None = None) -> MemlintConfig:
    """Load .memlint.toml from the given path or nearest parent directory."""
    candidates: list[Path] = []
    if path is not None:
        candidates.append(path)
    else:
        cwd = Path.cwd()
        for parent in [cwd, *cwd.parents]:
            candidates.append(parent / ".memlint.toml")

    for candidate in candidates:
        if candidate.is_file():
            with candidate.open("rb") as f:
                raw = tomllib.load(f)
            return MemlintConfig.model_validate(raw)
    return MemlintConfig()


def write_default_config(target: Path, overwrite: bool = False) -> Path:
    """Write a starter .memlint.toml file."""
    if target.exists() and not overwrite:
        raise FileExistsError(f"Config already exists: {target}")
    target.write_text(DEFAULT_CONFIG_TOML, encoding="utf-8")
    return target
