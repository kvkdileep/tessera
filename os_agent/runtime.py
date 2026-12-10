"""Intent router and capability-enforced job executor for Tessera OS Agent."""

from __future__ import annotations

import json
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from init.manager import ServiceSupervisor
from os_agent.auth import AgentSession
from os_agent.ocp_subagents import OCP_SUBAGENTS, OcpSubAgentCoordinator
from telemetry.analyzer import analyze_friction
from telemetry.collector import load_events
from tesserakit.builder import simulate_image
from tesserakit.manifest import BoardSpec, ImageSpec, load_board, load_image
from userland.coreutils import parse_coreutil_req_caps, run_coreutil


@dataclass(frozen=True)
class JobReceipt:
    job_id: str
    ok: bool
    peer_id: str
    intent: str
    required_caps: List[str]
    summary: str
    data: Dict[str, object]
    duration_ms: float
    error_code: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


class OSAgentRuntime:
    """Single-prompt OS Agent that routes human or authenticated external agent jobs."""

    def __init__(
        self,
        image_path: Path,
        root_dir: Path,
        audit_log_path: Optional[Path] = None,
    ) -> None:
        self.image_path = image_path
        self.root_dir = root_dir
        self.audit_log_path = audit_log_path
        self.image: ImageSpec = load_image(image_path)
        self.board: BoardSpec = load_board(root_dir / self.image.board)
        self.ocp = OcpSubAgentCoordinator(self.board, self.image)
        self.supervisor = ServiceSupervisor(root_dir / "services")
        self.supervisor.boot_all()
        self._job_counter = 0
        self.history: List[JobReceipt] = []
        self.power_mode: str = "balanced"
        self.network_isolated: bool = False

    def _record_receipt(self, receipt: JobReceipt) -> None:
        self.history.append(receipt)
        if self.audit_log_path is not None:
            self.audit_log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.audit_log_path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(receipt.to_dict(), sort_keys=True) + "\n")

    def local_operator_session(self) -> AgentSession:
        return AgentSession(
            peer_id="local-operator",
            caps=frozenset({"*"}),
            authenticated=True,
            local_console=True,
        )

    def execute_query(self, session: AgentSession, query: str) -> JobReceipt:
        """Resolve a natural-language search query or structured command into an authorized OS job."""
        t0 = time.monotonic()
        self._job_counter += 1
        job_id = f"job-{self._job_counter:04d}"

        if not session.authenticated:
            receipt = JobReceipt(
                job_id=job_id,
                ok=False,
                peer_id=session.peer_id,
                intent="unauthenticated",
                required_caps=[],
                summary="Authentication required before dispatching OS Agent jobs.",
                data={},
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
                error_code="AUTH_REQUIRED",
            )
            self._record_receipt(receipt)
            return receipt

        intent, req_caps, params = self._route_intent(query)
        if not session.has_caps(req_caps):
            receipt = JobReceipt(
                job_id=job_id,
                ok=False,
                peer_id=session.peer_id,
                intent=intent,
                required_caps=req_caps,
                summary=(
                    f"Permission denied for peer '{session.peer_id}': "
                    f"requires {req_caps}, holds {sorted(session.caps)}"
                ),
                data={},
                duration_ms=round((time.monotonic() - t0) * 1000, 2),
                error_code="AUTH_CAP_DENIED",
            )
            self._record_receipt(receipt)
            return receipt

        ok, summary, data, err = self._dispatch(intent, params, session)
        receipt = JobReceipt(
            job_id=job_id,
            ok=ok,
            peer_id=session.peer_id,
            intent=intent,
            required_caps=req_caps,
            summary=summary,
            data=data,
            duration_ms=round((time.monotonic() - t0) * 1000, 2),
            error_code=err,
        )
        self._record_receipt(receipt)
        return receipt

    def _route_intent(self, query: str) -> Tuple[str, List[str], Dict[str, str]]:
        core = parse_coreutil_req_caps(query)
        if core is not None:
            cmd, args, caps = core
            return (f"coreutil:{cmd}", caps, {"args": " ".join(args)})
        q = query.strip().lower()
        if not q or q in ("help", "?", "commands"):
            return ("help", ["sys.inspect"], {})
        if any(k in q for k in ("fpga", "hpm", "ltpi", "rail")):
            return ("ocp_hpm_fpga", OCP_SUBAGENTS["hpm-fpga-agent"].required_caps, {})
        if any(k in q for k in ("spdm", "attest")):
            return ("ocp_spdm_attest", OCP_SUBAGENTS["attestation-agent"].required_caps, {})
        if any(k in q for k in ("bbmc", "bmc", "pldm", "redfish", "thermal", "fru")):
            return ("ocp_bbmc", OCP_SUBAGENTS["bbmc-agent"].required_caps, {})
        if any(k in q for k in ("ras", "mca", "smca", "ecc")):
            return ("ocp_ras", OCP_SUBAGENTS["ras-telemetry-agent"].required_caps, {})
        if any(k in q for k in ("driver", "irq", "mmio", "hardware", "board")):
            return ("list_drivers", ["drv.list"], {})
        if any(k in q for k in ("build", "sim", "verify", "boot image", "compile")):
            target = self._detect_target_image(q)
            return ("build_sim", ["drv.build"], {"image": target})
        if any(k in q for k in ("lockdown", "isolate net", "block net")):
            return ("net_lockdown", ["net.policy"], {"isolate": "true"})
        if any(k in q for k in ("net", "eth", "nic", "wifi", "ip")):
            return ("net_status", ["net.status"], {})
        if any(k in q for k in ("disk", "nvme", "flash", "spi", "storage")):
            return ("storage_status", ["disk.inspect"], {})
        if any(k in q for k in ("telemetry", "improve", "friction", "evolve")):
            return ("telemetry_status", ["telemetry.analyze"], {})
        if any(k in q for k in ("power", "sleep", "low power", "turbo", "pmu")):
            mode = "low_power" if ("low" in q or "sleep" in q or "save" in q) else "performance"
            return ("set_power", ["sys.power"], {"mode": mode})
        if any(k in q for k in ("health", "status", "system", "info", "profile")):
            return ("system_health", ["sys.inspect"], {})
        return ("system_health", ["sys.inspect"], {"raw_query": query.strip()})

    def _detect_target_image(self, q: str) -> str:
        if "rtos" in q or "iot" in q or "esp32" in q:
            return "images/iot_rtos.image.json"
        if "bare" in q or "firmware" in q or "cortex" in q:
            return "images/firmware_bare.image.json"
        if "mobile" in q or "phone" in q:
            return "images/mobile_os.image.json"
        if "server" in q or "x86" in q:
            return "images/server_os.image.json"
        if "laptop" in q:
            return "images/laptop_os.image.json"
        return str(self.image_path.relative_to(self.root_dir)) if self.image_path.is_absolute() and str(self.image_path).startswith(str(self.root_dir)) else str(self.image_path)

    def _dispatch(
        self, intent: str, params: Dict[str, str], session: AgentSession
    ) -> Tuple[bool, str, Dict[str, object], Optional[str]]:
        if intent.startswith("coreutil:"):
            cmd = intent.split(":", 1)[1]
            args = [a for a in params.get("args", "").split(" ") if a]
            return run_coreutil(
                cmd=cmd,
                args=args,
                session=session,
                root_dir=self.root_dir,
                board=self.board,
                image=self.image,
                supervisor=self.supervisor,
            )
        if intent in ("ocp_bbmc", "ocp_hpm_fpga", "ocp_spdm_attest", "ocp_ras"):
            return self.ocp.execute_subagent_intent(session, intent)

        if intent == "help":
            return (
                True,
                "Ask naturally in plain English (Google-search style) or run an agent job.",
                {
                    "examples": [
                        "check system health",
                        "list all drivers and irq allocations",
                        "build and verify rtos on esp32",
                        "inspect nvme storage",
                        "network status / lockdown network",
                        "set power save mode",
                        "analyze agent telemetry",
                    ]
                },
                None,
            )

        if intent == "system_health":
            est_flash = sum(d.estimated_flash_kb for d in self.image.drivers) + (
                8 if self.image.profile in ("bare", "rtos") else 64
            )
            est_ram = sum(d.estimated_ram_kb for d in self.image.drivers) + (
                4 if self.image.profile in ("bare", "rtos") else 32
            )
            return (
                True,
                f"{self.image.name} [{self.image.profile}/{self.board.arch}] healthy; {len(self.image.drivers)} cap-isolated drivers active.",
                {
                    "image": self.image.name,
                    "profile": self.image.profile,
                    "board": self.board.name,
                    "arch": self.board.arch,
                    "power_mode": self.power_mode,
                    "network_isolated": self.network_isolated,
                    "flash_used_kb": est_flash,
                    "flash_budget_kb": self.image.max_flash_kb,
                    "ram_used_kb": est_ram,
                    "ram_budget_kb": self.image.max_ram_kb,
                    "jobs_executed": len(self.history),
                },
                None,
            )

        if intent == "list_drivers":
            drv_rows = [
                {"name": d.name, "source": d.source, "caps": d.caps}
                for d in self.image.drivers
            ]
            return (
                True,
                f"{len(drv_rows)} capability-scoped drivers loaded on {self.board.name}.",
                {"board": self.board.name, "drivers": drv_rows},
                None,
            )

        if intent == "build_sim":
            rel = params.get("image", "")
            target_path = Path(rel)
            if not target_path.is_absolute():
                target_path = self.root_dir / rel
            if not target_path.exists():
                return (False, f"Image not found: {target_path}", {}, "IMAGE_NOT_FOUND")
            with tempfile.TemporaryDirectory() as tmp:
                sim = simulate_image(target_path, root_dir=self.root_dir, out_dir=Path(tmp))
            return (
                bool(sim["ok"]),
                f"Verified & simulated {sim['build']['image_name']} ({sim['build']['profile']}/{sim['build']['arch']}).",
                sim,
                None if sim["ok"] else "SIM_FAILED",
            )

        if intent == "net_status":
            has_nic = any("net" in d.source or "nic" in d.source for d in self.image.drivers)
            return (
                True,
                f"NIC driver {'present' if has_nic else 'not loaded'}; isolated={self.network_isolated}.",
                {"nic_driver_present": has_nic, "isolated": self.network_isolated},
                None,
            )

        if intent == "net_lockdown":
            self.network_isolated = True
            return (
                True,
                "Network capability revoked for untrusted peers (lockdown active).",
                {"isolated": self.network_isolated},
                None,
            )

        if intent == "storage_status":
            storage_drivers = [
                d.name
                for d in self.image.drivers
                if "nvme" in d.source or "spi_flash" in d.source
            ]
            return (
                True,
                f"Storage controllers active: {storage_drivers or ['none']}.",
                {"storage_drivers": storage_drivers},
                None,
            )

        if intent == "set_power":
            self.power_mode = params.get("mode", "balanced")
            return (
                True,
                f"PMU domain policy switched to '{self.power_mode}'.",
                {"power_mode": self.power_mode},
                None,
            )

        if intent == "telemetry_status":
            log_file = self.root_dir / ".tessera-cache" / "friction.jsonl"
            report = analyze_friction(load_events(log_file))
            return (
                True,
                f"Telemetry analyzed: {report['total_events']} events, pass@1={report['pass_at_1_rate']}.",
                report,
                None,
            )

        return (False, f"Unhandled intent '{intent}'", {}, "UNKNOWN_INTENT")
