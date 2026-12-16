"""mcp_server.py -- JSON-RPC 2.0 stdio MCP Server for Mimi.

Allows Antigravity, Claude Code, Cursor, Codex, and other agents/IDEs to use
Mimi's personal memory, learned skills, screen sight, overlay drawing, and voice.
"""
from __future__ import annotations

import json
import os
import pathlib
import sys
from typing import Any

import httpx

ROOT = pathlib.Path(os.getenv("MIMI_ROOT") or pathlib.Path(__file__).resolve().parent.parent)
APP_DIR = ROOT / "app"
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

import memory_engine  # noqa: E402
import sema_protocol  # noqa: E402

MEM = memory_engine.MemoryEngine(ROOT)
SEMA = sema_protocol.SemaBridge()
MIMI_API = os.getenv("MIMI_API_URL", "http://127.0.0.1:4731")

TOOLS = [
    {
        "name": "mimi_recall",
        "description": "Search Mimi's layered personal memory, user profile, consolidated summaries, and learned software skills.",
        "inputSchema": {
            "type": "object",
            "properties": {"query": {"type": "string"}, "limit": {"type": "integer", "default": 4}},
            "required": ["query"],
        },
    },
    {
        "name": "mimi_remember",
        "description": "Save a durable fact, preference, or learned software workflow into Mimi's memory.",
        "inputSchema": {
            "type": "object",
            "properties": {"title": {"type": "string"}, "content": {"type": "string"}},
            "required": ["title", "content"],
        },
    },
    {
        "name": "mimi_speak",
        "description": "Speak text aloud on the user's PC via Mimi's local Kokoro voice (requires Mimi desktop running).",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
    {
        "name": "mimi_queue_task",
        "description": "Queue a background task for Mimi to run while idle or on laptop wake.",
        "inputSchema": {
            "type": "object",
            "properties": {"goal": {"type": "string"}, "trigger": {"type": "string", "enum": ["wake", "idle"]}},
            "required": ["goal"],
        },
    },
    {
        "name": "mimi_overlay_note",
        "description": "Float a visual text note or ask Mimi's active agent to highlight/draw on screen.",
        "inputSchema": {
            "type": "object",
            "properties": {"goal": {"type": "string"}},
            "required": ["goal"],
        },
    },
    {
        "name": "mimi_sema_analyze",
        "description": "Run Zamadam Sema System-0 (Rust sidecar/morph) + System-1 Neural Gen (Sema-Sys1 Nano 62.8M) on Swahili/bilingual text.",
        "inputSchema": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
]


def _call_tool(name: str, args: dict[str, Any]) -> str:
    if name == "mimi_recall":
        ctx = MEM.build_context(str(args.get("query", "")), use_rag=True)
        return ctx or "No matching memories yet."
    if name == "mimi_remember":
        title = str(args.get("title", "note")).strip() or "note"
        content = str(args.get("content", "")).strip()
        fname = "".join(c if c.isalnum() or c in "-_." else "_" for c in title)
        if not fname.endswith(".md"):
            fname += ".md"
        p = MEM.sources_dir / fname
        p.write_text(content, encoding="utf-8")
        n = MEM.index_text(fname, content, kind="memory", importance=1.4)
        return f"Remembered in {fname} ({n} chunks)."
    if name == "mimi_speak":
        r = httpx.post(f"{MIMI_API}/api/speak", json={"text": str(args.get("text", ""))}, timeout=5.0)
        return f"Speaking ({r.status_code})."
    if name == "mimi_queue_task":
        t = MEM.add_task(str(args.get("goal", "")), str(args.get("trigger", "wake")))
        return json.dumps(t)
    if name == "mimi_overlay_note":
        r = httpx.post(f"{MIMI_API}/api/agent/run", json={"goal": str(args.get("goal", ""))}, timeout=5.0)
        return r.text
    if name == "mimi_sema_analyze":
        return json.dumps(SEMA.prepare_context(str(args.get("text", ""))), ensure_ascii=False)
    raise ValueError(f"Unknown tool: {name}")


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req_id = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            method = req.get("method", "")
            params = req.get("params") or {}

            if method == "initialize":
                res = {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "mimi-mcp", "version": "1.0.0"},
                    "capabilities": {"tools": {}},
                }
            elif method == "notifications/initialized":
                continue
            elif method == "tools/list":
                res = {"tools": TOOLS}
            elif method == "tools/call":
                txt = _call_tool(params.get("name", ""), params.get("arguments") or {})
                res = {"content": [{"type": "text", "text": txt}]}
            else:
                res = {}

            if req_id is not None:
                sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "result": res}) + "\n")
                sys.stdout.flush()
        except Exception as exc:
            if req_id is not None:
                sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}) + "\n")
                sys.stdout.flush()


if __name__ == "__main__":
    main()
