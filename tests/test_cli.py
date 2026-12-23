"""Tests for the Typer CLI commands."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from memlint.cli import app

runner = CliRunner()


def test_cli_init_and_scan_formats(tmp_path: Path) -> None:
    cfg_path = tmp_path / ".memlint.toml"
    res = runner.invoke(app, ["init", "--path", str(cfg_path)])
    assert res.exit_code == 0
    assert cfg_path.is_file()

    md = tmp_path / "MEMORY.md"
    md.write_text(
        "- [2026-06-01] [user] Key is sk-proj-1234567890abcdef1234567890abcdef.\n",
        encoding="utf-8",
    )

    res_json = runner.invoke(app, ["scan", str(md), "--offline", "--format", "json"])
    assert res_json.exit_code == 0
    payload = json.loads(res_json.stdout)
    assert payload["summary"]["errors"] >= 1

    res_fail = runner.invoke(app, ["scan", str(md), "--offline", "--fail-on", "error"])
    assert res_fail.exit_code == 1

    out_html = tmp_path / "report.html"
    res_html = runner.invoke(
        app, ["scan", str(md), "--offline", "--format", "html", "--output", str(out_html)]
    )
    assert res_html.exit_code == 0
    assert "<html" in out_html.read_text(encoding="utf-8")


def test_cli_diff_and_bench(tmp_path: Path) -> None:
    md = tmp_path / "MEMORY.md"
    md.write_text(
        "- [2026-06-01] [user] Same line.\n- [2026-06-01] [user] Same line.\n", encoding="utf-8"
    )
    res_diff = runner.invoke(app, ["diff", str(md), "--offline"])
    assert res_diff.exit_code == 0
    assert "- " in res_diff.stdout or "@@" in res_diff.stdout

    res_bench = runner.invoke(app, ["bench", "--mock", "--json"])
    assert res_bench.exit_code == 0
    data = json.loads(res_bench.stdout)
    assert data["total_samples"] >= 30
    assert data["f1"] >= 0.85
