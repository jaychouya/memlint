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


def test_zero_key_graceful_fallback_and_inline_ignore(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    md = tmp_path / "MEMORY.md"
    md.write_text(
        "- [2026-06-01] [user] Example email ops@example.com <!-- memlint:ignore:pii_leak -->\n"
        "- [2026-06-02] [user] Real key sk-proj-1234567890abcdef1234567890abcdef.\n",
        encoding="utf-8",
    )
    # No --offline and no --mock and no OPENAI_API_KEY: should gracefully fall back to local rules.
    res = runner.invoke(app, ["scan", str(md), "--format", "json"])
    assert res.exit_code == 0
    payload = json.loads(res.stdout)
    assert payload["summary"]["mode"] == "offline"
    assert len(payload["issues"]) == 1
    assert payload["issues"][0]["line_range"] == [2, 2]

    # 80-col terminal rendering must show full reason and quote text without truncating to empty.
    res_term = runner.invoke(app, ["scan", str(md)])
    assert res_term.exit_code == 0
    assert "Sensitive credential or PII detected" in res_term.stdout
    assert "[REDACTED_API_KEY]" in res_term.stdout


def test_cli_scan_auto_and_undo(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    md = tmp_path / "MEMORY.md"
    original = "- [2026-06-01] [user] Same.\n- [2026-06-01] [user] Same.\n"
    md.write_text(original, encoding="utf-8")

    res_auto = runner.invoke(app, ["scan", "--auto", "--offline", "--format", "json"])
    assert res_auto.exit_code == 0
    payload = json.loads(res_auto.stdout)
    assert payload["summary"]["files_scanned"] >= 1

    res_fix = runner.invoke(app, ["fix", str(md), "--offline", "--yes"])
    assert res_fix.exit_code == 0
    assert md.read_text(encoding="utf-8") != original

    res_undo = runner.invoke(app, ["undo", str(md)])
    assert res_undo.exit_code == 0
    assert md.read_text(encoding="utf-8") == original


def test_empty_directory_and_missing_path_friendly_guidance(tmp_path: Path) -> None:
    empty_dir = tmp_path / "empty_folder"
    empty_dir.mkdir()
    res_empty = runner.invoke(app, ["scan", str(empty_dir), "--offline"])
    assert res_empty.exit_code == 0
    assert "No memory files were found" in res_empty.stdout
    assert "memlint scan --auto" in res_empty.stdout

    res_missing = runner.invoke(app, ["scan", str(tmp_path / "nope.md"), "--offline"])
    assert res_missing.exit_code == 2
    assert "Could not find that file or folder" in res_missing.output


def test_cli_select_ignore_rules_and_sarif_output(tmp_path: Path) -> None:
    md = tmp_path / "MEMORY.md"
    md.write_text(
        "- Plain rule without metadata.\n"
        "- [2026-06-01] [user] Key sk-proj-1234567890abcdef1234567890abcdef.\n",
        encoding="utf-8",
    )
    res_sec = runner.invoke(
        app, ["scan", str(md), "--offline", "--select", "pii_leak", "--format", "json"]
    )
    assert res_sec.exit_code == 0
    sec_payload = json.loads(res_sec.stdout)
    assert [i["rule_id"] for i in sec_payload["issues"]] == ["pii_leak"]

    res_sarif = runner.invoke(app, ["scan", str(md), "--offline", "--format", "sarif"])
    assert res_sarif.exit_code == 0
    sarif = json.loads(res_sarif.stdout)
    assert sarif["version"] == "2.1.0"
    assert sarif["runs"][0]["tool"]["driver"]["name"] == "memlint"
    assert len(sarif["runs"][0]["results"]) >= 1
