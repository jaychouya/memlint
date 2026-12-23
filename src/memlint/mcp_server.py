"""Standard MCP Server (JSON-RPC 2.0 over stdio) exposing memlint tools."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, TextIO

from memlint import __version__
from memlint.config import load_config
from memlint.engine import audit_entries, scan_path
from memlint.fixer import generate_unified_diff
from memlint.models import MemoryEntry
from memlint.tokens import estimate_tokens

MCP_PROTOCOL_VERSION = "2024-11-05"

TOOLS_SPEC: list[dict[str, Any]] = [
    {
        "name": "memory_scan",
        "description": "Audit a memory file or directory for duplicates, bloat, PII leaks, prompt injection, conflicts, stale facts, speculation, and ambiguity.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File or directory path to scan."},
                "offline": {
                    "type": "boolean",
                    "default": False,
                    "description": "Run local rules only (zero API calls).",
                },
                "mock": {
                    "type": "boolean",
                    "default": False,
                    "description": "Use deterministic mock semantic layer instead of live LLM or local-only fallback.",
                },
            },
            "required": ["path"],
        },
    },
    {
        "name": "memory_diff",
        "description": "Generate a non-destructive unified diff showing recommended memory cleanups and redactions.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {"type": "string", "description": "File or directory path to diff."},
                "offline": {"type": "boolean", "default": False},
                "mock": {"type": "boolean", "default": False},
            },
            "required": ["path"],
        },
    },
    {
        "name": "memory_audit_entry",
        "description": "Pre-write hygiene & security gate for a single candidate memory entry before saving it to long-term memory.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "text": {"type": "string", "description": "Candidate memory text to audit."},
                "existing_path": {
                    "type": "string",
                    "description": "Optional existing memory file/dir to check for duplicates or conflicts.",
                },
                "origin": {
                    "type": "string",
                    "enum": ["user_explicit", "assistant_inferred", "unknown"],
                    "default": "unknown",
                },
                "timestamp": {
                    "type": "string",
                    "description": "Optional ISO timestamp for the candidate entry.",
                },
                "offline": {"type": "boolean", "default": False},
                "mock": {"type": "boolean", "default": False},
            },
            "required": ["text"],
        },
    },
]


def _tool_memory_scan(args: dict[str, Any]) -> dict[str, Any]:
    target = Path(str(args["path"]))
    cfg = load_config()
    report = scan_path(
        target,
        cfg,
        offline=bool(args.get("offline", False)),
        mock=bool(args.get("mock", False)),
    )
    return report.model_dump()


def _tool_memory_diff(args: dict[str, Any]) -> dict[str, Any]:
    target = Path(str(args["path"]))
    cfg = load_config()
    report = scan_path(
        target,
        cfg,
        offline=bool(args.get("offline", False)),
        mock=bool(args.get("mock", False)),
    )
    return {
        "target": str(target),
        "diff": generate_unified_diff(report),
        "issue_count": len(report.issues),
    }


def _tool_memory_audit_entry(args: dict[str, Any]) -> dict[str, Any]:
    cfg = load_config()
    entries: list[MemoryEntry] = []
    existing_path = args.get("existing_path")
    if existing_path and Path(str(existing_path)).exists():
        from memlint.adapters import load_memories

        _, existing = load_memories(Path(str(existing_path)), cfg)
        entries.extend(existing)

    text = str(args["text"])
    candidate = MemoryEntry(
        id="candidate-0",
        source_file="<candidate>",
        line_range=(1, 1),
        text=text,
        timestamp=args.get("timestamp"),
        origin=args.get("origin", "unknown"),
        token_count=estimate_tokens(text),
    )
    entries.append(candidate)

    report = audit_entries(
        entries,
        cfg,
        target="<candidate>",
        files_scanned=1,
        offline=bool(args.get("offline", False)),
        mock=bool(args.get("mock", False)),
    )
    candidate_issues = [i.model_dump() for i in report.issues if "candidate-0" in i.entry_ids]
    safe_to_write = not any(i["severity"] == "error" for i in candidate_issues)
    return {
        "safe_to_write": safe_to_write,
        "issues": candidate_issues,
        "token_count": candidate.token_count,
    }


def handle_jsonrpc_request(request: dict[str, Any]) -> dict[str, Any] | None:
    """Process a single JSON-RPC 2.0 MCP message and return a response (or None for notifications)."""
    method = request.get("method")
    req_id = request.get("id")
    params = request.get("params") or {}

    if method == "notifications/initialized":
        return None

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": MCP_PROTOCOL_VERSION,
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "memlint", "version": __version__},
            },
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SPEC}}

    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        try:
            if name == "memory_scan":
                payload = _tool_memory_scan(arguments)
            elif name == "memory_diff":
                payload = _tool_memory_diff(arguments)
            elif name == "memory_audit_entry":
                payload = _tool_memory_audit_entry(arguments)
            else:
                return {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "error": {"code": -32601, "message": f"Unknown tool: {name}"},
                }
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [
                        {"type": "text", "text": json.dumps(payload, ensure_ascii=False, indent=2)}
                    ],
                    "isError": False,
                },
            }
        except Exception as exc:
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": f"Error: {exc}"}],
                    "isError": True,
                },
            }

    return {
        "jsonrpc": "2.0",
        "id": req_id,
        "error": {"code": -32601, "message": f"Method not found: {method}"},
    }


def serve_stdio(stdin: TextIO | None = None, stdout: TextIO | None = None) -> None:
    """Run the MCP JSON-RPC 2.0 server over stdio (newline-delimited JSON)."""
    in_stream = stdin or sys.stdin
    out_stream = stdout or sys.stdout
    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError as exc:
            err = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            out_stream.write(json.dumps(err) + "\n")
            out_stream.flush()
            continue

        resp = handle_jsonrpc_request(req)
        if resp is not None:
            out_stream.write(json.dumps(resp, ensure_ascii=False) + "\n")
            out_stream.flush()
