"""Zero-dependency Model Context Protocol (MCP) stdio JSON-RPC server for Tessera."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path
from typing import Dict, List, Optional, TextIO

from os_agent.auth import TokenAuthority
from os_agent.runtime import OSAgentRuntime
from tessera.checker import check_module
from tessera.parser import ParseError, parse_source
from tesserakit.builder import build_image, simulate_image
from tesserakit.graph import diff_capabilities
from tesserakit.manifest import load_image


MCP_TOOLS: List[Dict[str, object]] = [
    {
        "name": "tessera_check",
        "description": "Type, capability, linear, and effect check a .tes file with JSON fixits.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "file": {"type": "string"},
                "profile": {"type": "string"},
            },
            "required": ["file"],
        },
    },
    {
        "name": "tessera_build",
        "description": "Build a TesseraKit image manifest and return timing, size, static analysis, and suggestions.",
        "inputSchema": {
            "type": "object",
            "properties": {"image": {"type": "string"}},
            "required": ["image"],
        },
    },
    {
        "name": "tessera_sim",
        "description": "Build and simulate an image in Virtual HAL / QEMU.",
        "inputSchema": {
            "type": "object",
            "properties": {"image": {"type": "string"}},
            "required": ["image"],
        },
    },
    {
        "name": "tessera_diff_caps",
        "description": "Audit capability and budget deltas between base and candidate image manifests.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "base": {"type": "string"},
                "candidate": {"type": "string"},
            },
            "required": ["base", "candidate"],
        },
    },
    {
        "name": "tessera_agent_query",
        "description": "Send a natural-language job query to the Tessera OS Agent (requires capability token).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "image": {"type": "string"},
                "token": {"type": "string"},
                "query": {"type": "string"},
            },
            "required": ["image", "token", "query"],
        },
    },
]


class TesseraMCPServer:
    """Handles MCP JSON-RPC requests for external AI coding and operations agents."""

    def __init__(self, root_dir: Path, authority: Optional[TokenAuthority] = None) -> None:
        self.root_dir = root_dir
        self.authority = authority if authority is not None else TokenAuthority()

    def handle_request(self, req: Dict[str, object]) -> Optional[Dict[str, object]]:
        req_id = req.get("id")
        method = str(req.get("method", ""))
        params = req.get("params") or {}
        if not isinstance(params, dict):
            params = {}

        if method == "initialize":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "serverInfo": {"name": "tessera-mcp", "version": "0.3.0"},
                    "capabilities": {"tools": {}},
                },
            }

        if method == "notifications/initialized":
            return None

        if method == "tools/list":
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {"tools": MCP_TOOLS},
            }

        if method == "tools/call":
            tool_name = str(params.get("name", ""))
            args = params.get("arguments") or {}
            if not isinstance(args, dict):
                args = {}
            payload = self._call_tool(tool_name, args)
            return {
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(payload, indent=2)}],
                    "isError": not bool(payload.get("ok", True)),
                },
            }

        if req_id is None:
            return None
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    def _call_tool(self, name: str, args: Dict[str, object]) -> Dict[str, object]:
        if name == "tessera_check":
            file_path = self.root_dir / str(args["file"])
            profile = str(args["profile"]) if "profile" in args and args["profile"] else None
            try:
                mod = parse_source(file_path.read_text(encoding="utf-8"), filename=str(file_path))
                return check_module(mod, target_profile=profile).to_dict()
            except ParseError as exc:
                return {"ok": False, "diagnostics": [exc.diagnostic.to_dict()]}

        if name == "tessera_build":
            img_path = self.root_dir / str(args["image"])
            with tempfile.TemporaryDirectory() as tmp:
                return build_image(img_path, root_dir=self.root_dir, out_dir=Path(tmp)).to_dict()

        if name == "tessera_sim":
            img_path = self.root_dir / str(args["image"])
            with tempfile.TemporaryDirectory() as tmp:
                return simulate_image(img_path, root_dir=self.root_dir, out_dir=Path(tmp))

        if name == "tessera_diff_caps":
            base = load_image(self.root_dir / str(args["base"]))
            cand = load_image(self.root_dir / str(args["candidate"]))
            return {"ok": True, "diff": diff_capabilities(base, cand)}

        if name == "tessera_agent_query":
            img_path = self.root_dir / str(args["image"])
            token = str(args["token"])
            query = str(args["query"])
            session = self.authority.verify(token)
            if session is None:
                return {"ok": False, "error_code": "AUTH_REQUIRED"}
            runtime = OSAgentRuntime(img_path, root_dir=self.root_dir)
            return runtime.execute_query(session, query).to_dict()

        return {"ok": False, "error": f"Unknown tool '{name}'"}

    def serve_stdio(
        self, infile: Optional[TextIO] = None, outfile: Optional[TextIO] = None
    ) -> None:
        inp = infile or sys.stdin
        out = outfile or sys.stdout
        for line in inp:
            line = line.strip()
            if not line:
                continue
            req = json.loads(line)
            resp = self.handle_request(req)
            if resp is not None:
                out.write(json.dumps(resp) + "\n")
                out.flush()
