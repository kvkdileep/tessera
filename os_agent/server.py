"""Lightweight HTTP/JSON A2A gateway so external and installed agents connect securely."""

from __future__ import annotations

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Dict, Optional, Tuple

from os_agent.auth import AgentSession, TokenAuthority
from os_agent.runtime import OSAgentRuntime


def make_agent_handler(
    runtime: OSAgentRuntime,
    authority: TokenAuthority,
    agent_manager: Optional[object] = None,
):
    """Create an HTTP handler bound to OSAgentRuntime, TokenAuthority, and AgentManager."""

    class _Handler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: object) -> None:
            return

        def _read_json(self) -> Optional[Dict[str, object]]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            try:
                data = json.loads(raw.decode("utf-8"))
                return data if isinstance(data, dict) else None
            except json.JSONDecodeError:
                return None

        def _send_json(self, status: int, payload: Dict[str, object]) -> None:
            body = json.dumps(payload, indent=2).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _auth_from_header(self) -> Optional[AgentSession]:
            auth_hdr = self.headers.get("Authorization", "")
            if not auth_hdr.startswith("Bearer "):
                return None
            return authority.verify(auth_hdr[7:].strip())

        def do_GET(self) -> None:
            if self.path == "/v1/agent/jobs":
                session = self._auth_from_header()
                if session is None:
                    self._send_json(401, {"ok": False, "error": "AUTH_REQUIRED"})
                    return
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "peer_id": session.peer_id,
                        "jobs": [j.to_dict() for j in runtime.history],
                    },
                )
                return

            if self.path == "/v1/agents/installed":
                session = self._auth_from_header()
                if session is None:
                    self._send_json(401, {"ok": False, "error": "AUTH_REQUIRED"})
                    return
                if agent_manager is None:
                    self._send_json(200, {"ok": True, "count": 0, "agents": {}})
                    return
                self._send_json(200, {"ok": True, **agent_manager.list_installed()})
                return

            self._send_json(404, {"ok": False, "error": "NOT_FOUND"})

        def do_POST(self) -> None:
            if self.path == "/v1/agent/auth":
                body = self._read_json()
                token = str((body or {}).get("token", ""))
                session = authority.verify(token)
                if session is None:
                    self._send_json(401, {"ok": False, "error": "INVALID_TOKEN"})
                    return
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "peer_id": session.peer_id,
                        "caps": sorted(session.caps),
                    },
                )
                return

            if self.path == "/v1/agent/job":
                session = self._auth_from_header()
                if session is None:
                    self._send_json(401, {"ok": False, "error": "AUTH_REQUIRED"})
                    return
                body = self._read_json()
                if body is None or "query" not in body:
                    self._send_json(400, {"ok": False, "error": "MISSING_QUERY"})
                    return
                receipt = runtime.execute_query(session, str(body["query"]))
                code = 200 if receipt.ok else (403 if receipt.error_code == "AUTH_CAP_DENIED" else 400)
                self._send_json(code, receipt.to_dict())
                return

            if self.path == "/v1/agent/attenuate":
                auth_hdr = self.headers.get("Authorization", "")
                parent_token = auth_hdr[7:].strip() if auth_hdr.startswith("Bearer ") else ""
                body = self._read_json() or {}
                sub_peer = str(body.get("sub_peer", ""))
                subset_caps = list(body.get("caps", []))
                ttl = int(body.get("ttl_seconds", 900))
                delegated = authority.attenuate(
                    parent_token=parent_token,
                    sub_peer=sub_peer,
                    subset_caps=subset_caps,
                    ttl_seconds=ttl,
                )
                if delegated is None:
                    self._send_json(403, {"ok": False, "error": "ATTENUATION_DENIED"})
                    return
                self._send_json(200, {"ok": True, "token": delegated, "sub_peer": sub_peer})
                return

            if self.path == "/v1/agent/revoke":
                session = self._auth_from_header()
                if session is None:
                    self._send_json(401, {"ok": False, "error": "AUTH_REQUIRED"})
                    return
                body = self._read_json() or {}
                if "token" in body:
                    authority.revoke_token(str(body["token"]))
                if "peer_id" in body:
                    authority.revoke_peer(str(body["peer_id"]))
                self._send_json(200, {"ok": True, "revoked": True})
                return

            if self.path == "/v1/agents/connect":
                session = self._auth_from_header()
                if session is None:
                    self._send_json(401, {"ok": False, "error": "AUTH_REQUIRED"})
                    return
                installed_info: Dict[str, object] = {}
                if agent_manager is not None:
                    installed_info = agent_manager.list_installed().get("agents", {}).get(session.peer_id, {})
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "connected_agent": session.peer_id,
                        "granted_caps": sorted(session.caps),
                        "exposed_apis": installed_info.get(
                            "exposed_apis",
                            ["POST /v1/agent/job", "GET /v1/agent/jobs", "POST /v1/agent/attenuate"],
                        ),
                        "os_endpoints": {
                            "submit_job": "POST /v1/agent/job",
                            "job_history": "GET /v1/agent/jobs",
                            "attenuate_token": "POST /v1/agent/attenuate",
                            "list_agents": "GET /v1/agents/installed",
                        },
                    },
                )
                return

            self._send_json(404, {"ok": False, "error": "NOT_FOUND"})

    return _Handler


def start_agent_server(
    runtime: OSAgentRuntime,
    authority: TokenAuthority,
    host: str = "127.0.0.1",
    port: int = 7355,
    agent_manager: Optional[object] = None,
) -> Tuple[ThreadingHTTPServer, int]:
    """Start the local A2A OS Agent HTTP server."""
    server = ThreadingHTTPServer(
        (host, port), make_agent_handler(runtime, authority, agent_manager=agent_manager)
    )
    return server, server.server_address[1]
