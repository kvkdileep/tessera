"""Comprehensive sanity test suite for Tessera language, drivers, TesseraKit, OS Agent, and telemetry."""

from __future__ import annotations

import io
import json
import lzma
import shutil
import subprocess
import tempfile
import unittest
from email.message import Message
from pathlib import Path
from typing import Dict, Optional, Tuple

from init.manager import ServiceSupervisor, ServiceUnit, resolve_boot_order
from os_agent.auth import AgentSession, TokenAuthority
from os_agent.mcp import TesseraMCPServer
from os_agent.ocp_subagents import OcpSubAgentCoordinator
from os_agent.runtime import OSAgentRuntime
from os_agent.server import make_agent_handler
from telemetry.analyzer import analyze_friction
from telemetry.collector import FrictionEvent, append_event, load_events
from telemetry.evolver import synthesize_evolution
from tessera.checker import check_module
from tessera.codegen_c import generate_c
from tessera.formatter import format_module
from tessera.parser import parse_source
from tesserakit.agent_mgr import AgentManager
from tesserakit.builder import build_image, simulate_image
from tesserakit.cap_pack import resolve_full_capabilities
from tesserakit.distro import build_distro_image, ota_switch_and_verify
from tesserakit.distro_loop import run_distro_iteration_loop
from tesserakit.fleet import build_all_targets
from tesserakit.graph import diff_capabilities, validate_hardware_graph
from tesserakit.maintainers import route_changed_files
from tesserakit.manifest import BoardSpec, DriverDecl, ImageSpec, load_board, load_image
from tesserakit.packager import check_toolchain_doctor, package_target_image
from tesserakit.pkg_mgr import PackageEntry, PackageManager
from tesserakit.qemu_runner import build_qemu_command, run_qemu_serial_expect
from tesserakit.reporter import format_build_report
from tesserakit.rpi_flash import package_rpi_image
from tesserakit.scale_bench import run_scale_benchmark, scaffold_driver


ROOT = Path(__file__).resolve().parent.parent


class TesseraLanguageSanityTests(unittest.TestCase):
    def test_all_drivers_and_kernel_modules_verify_and_format_idempotently(self) -> None:
        tes_files = (
            sorted((ROOT / "drivers").glob("*.tes"))
            + sorted((ROOT / "kernel").glob("*.tes"))
            + sorted((ROOT / "net").glob("*.tes"))
            + sorted((ROOT / "ocp").glob("*.tes"))
            + sorted((ROOT / "compat").glob("*.tes"))
        )
        self.assertGreaterEqual(len(tes_files), 27)
        for path in tes_files:
            src = path.read_text(encoding="utf-8")
            mod = parse_source(src, filename=str(path))
            for profile in mod.profiles:
                res = check_module(mod, target_profile=profile)
                self.assertTrue(
                    res.ok,
                    f"{path.name} failed for profile {profile}: {[d.to_dict() for d in res.diagnostics]}",
                )
            fmt1 = format_module(mod)
            fmt2 = format_module(parse_source(fmt1, filename=str(path)))
            self.assertEqual(fmt1, fmt2, f"Formatter not idempotent for {path.name}")

    def test_irq_safe_cannot_call_allocating_fn_and_emits_fixit(self) -> None:
        src = """
module bad_irq
profiles [rtos]

fn heap_alloc() -> u32 effect(allocates) {
    return 1
}

fn isr_handler() effect(irq_safe, no_alloc) {
    let x: u32 = heap_alloc()
    return
}
"""
        mod = parse_source(src, filename="bad_irq.tes")
        res = check_module(mod, target_profile="rtos")
        self.assertFalse(res.ok)
        codes = {d.code for d in res.diagnostics}
        self.assertIn("E3001", codes)
        self.assertIn("E3002", codes)
        e3002 = next(d for d in res.diagnostics if d.code == "E3002")
        self.assertTrue(len(e3002.fixits) >= 1)

    def test_wcet_budget_violation_detected(self) -> None:
        src = """
module bad_wcet
profiles [rtos]

fn slow_step() effect(irq_safe, no_alloc, wcet <= 300) {
    return
}

fn fast_isr() effect(irq_safe, no_alloc, wcet <= 200) {
    slow_step()
}
"""
        mod = parse_source(src, filename="bad_wcet.tes")
        res = check_module(mod, target_profile="rtos")
        self.assertFalse(res.ok)
        self.assertIn("E3005", {d.code for d in res.diagnostics})

    def test_ambient_hardware_access_and_missing_invariant_rejected(self) -> None:
        src = """
module unsafe_drv
profiles [bare, rtos]

cap_decl uart_cap: MMIO(uart0)

fn sneaky_write(undeclared: cap<MMIO(spi0)>) {
    uart.write_reg(0x00, 1)
    trusted_hw {
        let a: u32 = 1
    }
}
"""
        mod = parse_source(src, filename="unsafe_drv.tes")
        res = check_module(mod, target_profile="rtos")
        self.assertFalse(res.ok)
        codes = {d.code for d in res.diagnostics}
        self.assertIn("E2001", codes)
        self.assertIn("E2002", codes)
        self.assertIn("E4001", codes)

    def test_codegen_compiles_and_executes_kernel_and_os_agent_with_clang(self) -> None:
        clang = shutil.which("clang")
        self.assertIsNotNone(clang, "clang must be available for C99 backend sanity test")

        sched_mod = parse_source(
            (ROOT / "kernel" / "core_scheduler.tes").read_text(encoding="utf-8")
        )
        timer_mod = parse_source(
            (ROOT / "drivers" / "timer_clint.tes").read_text(encoding="utf-8")
        )
        agent_mod = parse_source(
            (ROOT / "kernel" / "os_agent.tes").read_text(encoding="utf-8")
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sched_c = tmp_path / "sched.c"
            timer_c = tmp_path / "timer.c"
            agent_c = tmp_path / "os_agent.c"
            harness_c = tmp_path / "main.c"
            bin_out = tmp_path / "sanity_bin"

            sched_c.write_text(generate_c(sched_mod, profile="server"), encoding="utf-8")
            timer_c.write_text(generate_c(timer_mod, profile="server"), encoding="utf-8")
            agent_c.write_text(generate_c(agent_mod, profile="server"), encoding="utf-8")
            harness_c.write_text(
                """
#include <stdint.h>
#include <assert.h>

typedef struct {
    uintptr_t base;
    uint32_t size;
    uint32_t irq;
} tess_cap_t;

uint32_t select_next_priority(uint32_t current_prio, uint32_t runnable_prio);
uint64_t handle_timer_irq(tess_cap_t clint, uint64_t ticks);
uint64_t authenticate_peer(tess_cap_t auth, uint64_t token_hash, uint64_t requested_caps);
uint32_t authorize_agent_job(tess_cap_t bus, uint64_t session_caps, uint64_t req_cap_mask);

int main(void) {
    assert(select_next_priority(10, 42) == 42);
    assert(select_next_priority(50, 20) == 50);
    assert(select_next_priority(300, 10) == 0);

    tess_cap_t clint = {0x02000000u, 0x10000u, 7u};
    assert(handle_timer_irq(clint, 99) == 99);

    tess_cap_t auth = {0x1000u, 0x100u, 0u};
    tess_cap_t bus = {0x2000u, 0x100u, 0u};
    assert(authenticate_peer(auth, 0, 0x0f) == 0);
    uint64_t granted = authenticate_peer(auth, 0xdeadbeefULL, 0x03);
    assert(granted == 0x03);
    assert(authorize_agent_job(bus, granted, 0x01) == 1);
    assert(authorize_agent_job(bus, granted, 0x08) == 0);
    return 0;
}
""",
                encoding="utf-8",
            )
            proc = subprocess.run(
                [
                    clang,
                    "-std=c99",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    str(sched_c),
                    str(timer_c),
                    str(agent_c),
                    str(harness_c),
                    "-o",
                    str(bin_out),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"clang compile failed: {proc.stderr}")
            run_proc = subprocess.run([str(bin_out)], capture_output=True, text=True, check=False)
            self.assertEqual(run_proc.returncode, 0, f"compiled binary failed: {run_proc.stderr}")


class TesseraKitAndTelemetrySanityTests(unittest.TestCase):
    def test_all_form_factor_images_build_and_simulate(self) -> None:
        all_images = [
            "firmware_bare.image.json",
            "iot_rtos.image.json",
            "mobile_os.image.json",
            "laptop_os.image.json",
            "server_os.image.json",
            "server_intel_ocp.image.json",
            "server_amd_ocp.image.json",
            "server_arm_ocp.image.json",
            "rpi4_os.image.json",
            "rpi5_os.image.json",
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            for img_name in all_images:
                sim = simulate_image(
                    ROOT / "images" / img_name, root_dir=ROOT, out_dir=out_dir / img_name
                )
                self.assertTrue(sim["ok"], f"{img_name} sim failed: {sim}")
                self.assertTrue(sim["build"]["clang_compiled"], f"{img_name} clang compile failed")
                self.assertTrue(sim["boot_checks"]["cap_audit_passed"])

    def test_hardware_irq_conflict_caught_at_graph_time(self) -> None:
        board = BoardSpec(
            name="test_board",
            arch="riscv32",
            flash_kb=512,
            ram_kb=128,
            mmio_regions={"uart0": {}, "clint0": {}},
            irqs={"timer0": 7},
        )
        image = ImageSpec(
            name="conflict_img",
            profile="rtos",
            board="boards/riscv32_virt.board.json",
            max_flash_kb=128,
            max_ram_kb=32,
            max_irq_ns=800,
            modules=[],
            drivers=[
                DriverDecl("drv_a", "drivers/timer_clint.tes", caps=['IRQ("timer0")']),
                DriverDecl("drv_b", "drivers/uart_16550.tes", caps=['IRQ("timer0")']),
            ],
        )
        conflicts = validate_hardware_graph(board, image)
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0].code, "G1003")

    def test_diff_caps_detects_privilege_escalation(self) -> None:
        base = load_image(ROOT / "images" / "iot_rtos.image.json")
        escalated = ImageSpec(
            name=base.name,
            profile=base.profile,
            board=base.board,
            max_flash_kb=base.max_flash_kb,
            max_ram_kb=base.max_ram_kb,
            max_irq_ns=base.max_irq_ns,
            modules=base.modules,
            drivers=[
                DriverDecl(
                    name=base.drivers[0].name,
                    source=base.drivers[0].source,
                    caps=base.drivers[0].caps + ['MMIO("spi0")'],
                ),
            ]
            + base.drivers[1:],
        )
        delta = diff_capabilities(base, escalated)
        self.assertTrue(delta["privilege_escalated"])
        self.assertIn("uart-console", delta["added_privileges"])

    def test_telemetry_self_improvement_respects_tcb_guardrail(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            log_path = Path(tmp) / "friction.jsonl"
            append_event(
                log_path,
                FrictionEvent("agent-1", "driver", "E4001", 3, True, False, True),
            )
            append_event(
                log_path,
                FrictionEvent("agent-2", "driver", "E3002", 1, False, True, True),
            )
            append_event(
                log_path,
                FrictionEvent("agent-3", "driver", "E3002", 0, False, True, True),
            )
            report = analyze_friction(load_events(log_path))
            self.assertEqual(report["total_events"], 3)
            by_code = {p["diagnostic_code"]: p for p in report["proposals"]}
            self.assertTrue(by_code["E4001"]["requires_human_tcb_signoff"])
            self.assertFalse(by_code["E4001"]["auto_merge_eligible"])
            self.assertFalse(by_code["E3002"]["requires_human_tcb_signoff"])
            self.assertTrue(by_code["E3002"]["auto_merge_eligible"])

    def test_cli_json_diagnostics_and_boot_query(self) -> None:
        proc = subprocess.run(
            [
                "python3",
                str(ROOT / "tessera_cli.py"),
                "check",
                "--diag=json",
                str(ROOT / "drivers" / "uart_16550.tes"),
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(json.loads(proc.stdout)["ok"])

        boot_proc = subprocess.run(
            [
                "python3",
                str(ROOT / "tessera_cli.py"),
                "boot",
                str(ROOT / "images" / "laptop_os.image.json"),
                "--root",
                str(ROOT),
                "--query",
                "list all drivers and irq allocations",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(boot_proc.returncode, 0, boot_proc.stderr)
        receipt = json.loads(boot_proc.stdout)
        self.assertTrue(receipt["ok"])
        self.assertEqual(receipt["intent"], "list_drivers")
        self.assertEqual(len(receipt["data"]["drivers"]), 8)

    def test_rpi4_and_rpi5_flashable_image_packaging_and_size_comparison(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            for img_name, min_objs in (("rpi4_os.image.json", 13), ("rpi5_os.image.json", 15)):
                rep = package_rpi_image(
                    ROOT / "images" / img_name, root_dir=ROOT, out_dir=tmp_path / img_name
                )
                self.assertTrue(rep.ok)
                self.assertGreaterEqual(rep.aarch64_objects_compiled, min_objs)

                raw = Path(rep.raw_img_path).read_bytes()
                xz = Path(rep.xz_img_path).read_bytes()
                self.assertEqual(raw[510:512], b"\x55\xaa")  # Valid MBR signature
                vbr_off = 2048 * 512
                self.assertEqual(raw[vbr_off + 54 : vbr_off + 62], b"FAT16   ")
                self.assertEqual(lzma.decompress(xz), raw)

                cmp_data = rep.size_comparison
                self.assertFalse(cmp_data["greater_than_official_lite"])
                self.assertFalse(cmp_data["greater_than_official_desktop"])
                self.assertIn("static_analysis", rep.build_report)
                self.assertIn("timing", rep.build_report)

    def test_build_report_includes_timing_size_static_analysis_and_suggestions(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp) / "rtos_out"
            rep = build_image(
                ROOT / "images" / "iot_rtos.image.json", root_dir=ROOT, out_dir=out_dir
            )
            self.assertTrue(rep.ok)
            self.assertGreater(rep.timing["total_ms"], 0.0)
            self.assertGreater(rep.size["total_c_bytes"], 0)
            self.assertGreater(rep.size["total_obj_bytes"], 0)
            self.assertGreaterEqual(rep.static_analysis["modules_analyzed"], 18)
            self.assertGreater(rep.static_analysis["quality_score"], 0)
            self.assertTrue(len(rep.suggestions) >= 1)
            self.assertTrue(Path(rep.report_path).exists())

            rendered = format_build_report(rep)
            self.assertIn("1. Build Time", rendered)
            self.assertIn("2. Build Size", rendered)
            self.assertIn("3. Static Code Analysis", rendered)
            self.assertIn("4. Suggestions & Improvements", rendered)

            cli_proc = subprocess.run(
                [
                    "python3",
                    str(ROOT / "tessera_cli.py"),
                    "build",
                    str(ROOT / "images" / "iot_rtos.image.json"),
                    "--root",
                    str(ROOT),
                    "--out",
                    str(Path(tmp) / "cli_out"),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(cli_proc.returncode, 0, cli_proc.stderr)
            self.assertIn("TesseraKit Build Report", cli_proc.stdout)
            self.assertIn("Suggestions & Improvements", cli_proc.stdout)


class OSAgentSearchAndA2ATests(unittest.TestCase):
    def test_local_search_terminal_and_token_capability_enforcement(self) -> None:
        runtime = OSAgentRuntime(ROOT / "images" / "server_os.image.json", root_dir=ROOT)
        op = runtime.local_operator_session()

        r1 = runtime.execute_query(op, "check system health")
        self.assertTrue(r1.ok)
        self.assertEqual(r1.intent, "system_health")

        r2 = runtime.execute_query(op, "inspect nvme storage")
        self.assertTrue(r2.ok)
        self.assertIn("nvme-raid", r2.data["storage_drivers"])

        r3 = runtime.execute_query(op, "set power save mode")
        self.assertTrue(r3.ok)
        self.assertEqual(runtime.power_mode, "low_power")

        # Unauthenticated session must be denied
        unauth = AgentSession(peer_id="rogue", caps=frozenset({"*"}), authenticated=False)
        r_unauth = runtime.execute_query(unauth, "check system health")
        self.assertFalse(r_unauth.ok)
        self.assertEqual(r_unauth.error_code, "AUTH_REQUIRED")

        # Scoped external agent token
        authority = TokenAuthority(secret=b"unit-test-secret")
        tok = authority.mint("ci-observer", ["sys.inspect", "drv.list"])
        session = authority.verify(tok)
        self.assertIsNotNone(session)
        assert session is not None

        self.assertTrue(runtime.execute_query(session, "list drivers").ok)
        denied = runtime.execute_query(session, "lockdown network")
        self.assertFalse(denied.ok)
        self.assertEqual(denied.error_code, "AUTH_CAP_DENIED")

        # Tampered or expired tokens are rejected
        self.assertIsNone(authority.verify(tok[:-4] + "0000"))
        expired = authority.mint("old-bot", ["sys.inspect"], ttl_seconds=-10)
        self.assertIsNone(authority.verify(expired))

    def _invoke_handler(
        self,
        handler_cls,
        method: str,
        path: str,
        body: Optional[Dict[str, object]] = None,
        headers: Optional[Dict[str, str]] = None,
    ) -> Tuple[int, Dict[str, object]]:
        payload = json.dumps(body).encode("utf-8") if body is not None else b""
        hdrs = Message()
        if body is not None:
            hdrs["Content-Type"] = "application/json"
            hdrs["Content-Length"] = str(len(payload))
        for k, v in (headers or {}).items():
            hdrs[k] = v

        captured: Dict[str, object] = {}
        out_buf = io.BytesIO()
        handler = handler_cls.__new__(handler_cls)
        handler.path = path
        handler.headers = hdrs
        handler.rfile = io.BytesIO(payload)
        handler.wfile = out_buf
        handler.send_response = lambda code: captured.__setitem__("status", code)
        handler.send_header = lambda k, v: None
        handler.end_headers = lambda: None
        getattr(handler, f"do_{method}")()
        return int(captured["status"]), json.loads(out_buf.getvalue().decode("utf-8"))

    def test_a2a_http_gateway_authentication_and_job_execution(self) -> None:
        runtime = OSAgentRuntime(ROOT / "images" / "laptop_os.image.json", root_dir=ROOT)
        authority = TokenAuthority(secret=b"http-test-secret")
        token = authority.mint("fleet-agent", ["sys.inspect", "drv.list", "net.status"])
        handler_cls = make_agent_handler(runtime, authority)

        # 1. Authenticate token
        status, auth_body = self._invoke_handler(
            handler_cls, "POST", "/v1/agent/auth", body={"token": token}
        )
        self.assertEqual(status, 200)
        self.assertEqual(auth_body["peer_id"], "fleet-agent")

        # 2. Unauthenticated job rejected with 401
        status, _ = self._invoke_handler(
            handler_cls, "POST", "/v1/agent/job", body={"query": "network status"}
        )
        self.assertEqual(status, 401)

        # 3. Dispatch allowed job -> 200
        status, job_body = self._invoke_handler(
            handler_cls,
            "POST",
            "/v1/agent/job",
            body={"query": "network status"},
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(status, 200)
        self.assertTrue(job_body["ok"])
        self.assertEqual(job_body["intent"], "net_status")

        # 4. Dispatch job exceeding token capabilities -> 403
        status, denied_body = self._invoke_handler(
            handler_cls,
            "POST",
            "/v1/agent/job",
            body={"query": "lockdown network"},
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(status, 403)
        self.assertEqual(denied_body["error_code"], "AUTH_CAP_DENIED")

        # 5. Fetch audited job history -> 200
        status, history_body = self._invoke_handler(
            handler_cls,
            "GET",
            "/v1/agent/jobs",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(status, 200)
        self.assertEqual(len(history_body["jobs"]), 2)


class V03MilestoneTests(unittest.TestCase):
    def test_typed_expressions_linear_resources_and_static_pre_checks(self) -> None:
        bad_types = """
module bad_types
profiles [rtos]

fn broken(x: u32) -> u32 {
    let flag: u32 = true
    if x {
        return missing_var
    }
    return flag
}
"""
        res_types = check_module(parse_source(bad_types, filename="bad_types.tes"), target_profile="rtos")
        self.assertFalse(res_types.ok)
        codes = {d.code for d in res_types.diagnostics}
        self.assertIn("E1010", codes)
        self.assertIn("E1011", codes)

        bad_linear = """
module bad_linear
profiles [rtos]

linear struct DmaDesc {
    addr: u32,
}

fn leak_and_double(d1: DmaDesc, d2: DmaDesc, cond: bool) {
    consume(d1)
    consume(d1)
    if cond {
        consume(d2)
    }
}
"""
        res_lin = check_module(parse_source(bad_linear, filename="bad_linear.tes"), target_profile="rtos")
        self.assertFalse(res_lin.ok)
        lin_codes = {d.code for d in res_lin.diagnostics}
        self.assertIn("E5002", lin_codes)
        self.assertIn("E5003", lin_codes)

        bad_pre = """
module bad_pre
profiles [rtos]

cap_decl uart_mmio: MMIO(uart0)

@pre(byte <= 255)
fn put_byte(uart: cap<MMIO(uart0)>, byte: u32) -> u32 effect(no_alloc, no_panic) {
    uart.write_reg(0x00, byte)
    return 1
}

fn caller(uart: cap<MMIO(uart0)>) -> u32 effect(no_alloc, no_panic) {
    return put_byte(uart, 300)
}
"""
        res_pre = check_module(parse_source(bad_pre, filename="bad_pre.tes"), target_profile="rtos")
        self.assertFalse(res_pre.ok)
        self.assertIn("E6001", {d.code for d in res_pre.diagnostics})

        good_linear = """
module good_linear
profiles [rtos]

linear struct DmaDesc {
    addr: u32,
}

fn send_dma(desc: DmaDesc) effect(no_alloc, no_panic) {
    consume(desc)
}
"""
        mod_good = parse_source(good_linear, filename="good_linear.tes")
        self.assertTrue(check_module(mod_good, target_profile="rtos").ok)
        self.assertIn("linear struct DmaDesc", format_module(mod_good))

    def test_bare_metal_runtime_links_and_executes_with_kernel(self) -> None:
        clang = shutil.which("clang")
        self.assertIsNotNone(clang)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            c_files = []
            for rel in (
                "kernel/core_scheduler.tes",
                "kernel/os_agent.tes",
                "kernel/mmu_pmp.tes",
                "kernel/percpu_smp.tes",
                "kernel/slab_region.tes",
                "kernel/vfs_cap.tes",
                "net/pkt_pool.tes",
                "ocp/mctp.tes",
                "ocp/spdm.tes",
            ):
                p = ROOT / rel
                c_out = tmp_path / f"{p.stem}.c"
                c_out.write_text(
                    generate_c(parse_source(p.read_text(encoding="utf-8")), profile="laptop"),
                    encoding="utf-8",
                )
                c_files.append(str(c_out))
            entry_c = tmp_path / "entry.c"
            bin_out = tmp_path / "rt_bin"
            entry_c.write_text("void tessera_kernel_main(void);\nint main(void) { tessera_kernel_main(); return 0; }\n", encoding="utf-8")

            proc = subprocess.run(
                [
                    clang,
                    "-std=c99",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                ]
                + c_files
                + [
                    str(ROOT / "arch" / "common" / "tessera_runtime.c"),
                    str(entry_c),
                    "-o",
                    str(bin_out),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            run = subprocess.run([str(bin_out)], capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0)

    def test_token_attenuation_revocation_audit_log_and_mcp_server(self) -> None:
        authority = TokenAuthority(secret=b"v03-mcp-secret")
        parent = authority.mint("lead-agent", ["sys.inspect", "drv.list", "net.status"], ttl_seconds=600)

        self.assertIsNone(authority.attenuate(parent, "sub-agent", ["net.policy"]))

        sub = authority.attenuate(parent, "sub-agent", ["drv.list"], ttl_seconds=120)
        self.assertIsNotNone(sub)
        assert sub is not None
        sub_session = authority.verify(sub)
        self.assertIsNotNone(sub_session)
        assert sub_session is not None
        self.assertEqual(sub_session.caps, frozenset({"drv.list"}))

        authority.revoke_token(sub)
        self.assertIsNone(authority.verify(sub))

        with tempfile.TemporaryDirectory() as tmp:
            audit_file = Path(tmp) / "jobs.jsonl"
            rt = OSAgentRuntime(ROOT / "images" / "laptop_os.image.json", root_dir=ROOT, audit_log_path=audit_file)
            rt.execute_query(rt.local_operator_session(), "list drivers")
            self.assertTrue(audit_file.exists())
            self.assertIn("list_drivers", audit_file.read_text(encoding="utf-8"))

        mcp = TesseraMCPServer(root_dir=ROOT, authority=authority)
        init_resp = mcp.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "tessera-mcp")

        tools_resp = mcp.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool_names = {t["name"] for t in tools_resp["result"]["tools"]}
        self.assertIn("tessera_agent_query", tool_names)

        query_resp = mcp.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "tessera_agent_query",
                    "arguments": {
                        "image": "images/laptop_os.image.json",
                        "token": parent,
                        "query": "check system health",
                    },
                },
            }
        )
        self.assertFalse(query_resp["result"]["isError"])

    def test_evolve_engine_guards_tcb_and_applies_safe_budget_tightening(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "images").mkdir()
            img_copy = tmp_root / "images" / "laptop_os.image.json"
            img_copy.write_text((ROOT / "images" / "laptop_os.image.json").read_text(encoding="utf-8"), encoding="utf-8")

            log_path = tmp_root / "friction.jsonl"
            append_event(log_path, FrictionEvent("agent-1", "driver", "E4001", 2, True, False, True))

            rep_path = tmp_root / "build_report.json"
            rep_path.write_text(
                json.dumps(
                    {
                        "image_name": "workstation-laptop",
                        "size": {"estimated_flash_kb": 184, "max_flash_kb": 4096},
                    }
                ),
                encoding="utf-8",
            )

            evo = synthesize_evolution(
                root_dir=tmp_root,
                friction_log=log_path,
                build_report_path=rep_path,
                apply_safe=True,
                run_canary=False,
            )
            by_target = {p["target_file"]: p for p in evo["patches"]}
            self.assertFalse(by_target["tessera/checker.py"]["auto_apply_allowed"])
            self.assertTrue(by_target["tessera/checker.py"]["requires_human_tcb_signoff"])
            self.assertTrue(by_target["images/laptop_os.image.json"]["applied"])
            updated = json.loads(img_copy.read_text(encoding="utf-8"))
            self.assertEqual(updated["budgets"]["max_flash_kb"], 368)


class V04MilestoneTests(unittest.TestCase):
    def test_v04_interrupt_vectors_and_mmu_pmp_ipc(self) -> None:
        clang = shutil.which("clang")
        self.assertIsNotNone(clang)
        with tempfile.TemporaryDirectory() as tmp:
            vec_o = Path(tmp) / "vectors.o"
            boot_o = Path(tmp) / "boot.o"
            for asm, out in (
                (ROOT / "arch" / "aarch64" / "vectors.S", vec_o),
                (ROOT / "arch" / "aarch64" / "boot.S", boot_o),
            ):
                proc = subprocess.run(
                    [clang, "--target=aarch64-none-elf", "-c", str(asm), "-o", str(out)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_v04_zero_alloc_net_pool_mini_http_and_c_bridge(self) -> None:
        clang = shutil.which("clang")
        self.assertIsNotNone(clang)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            http_c = tmp_path / "mini_http.c"
            agent_c = tmp_path / "os_agent.c"
            harness_c = tmp_path / "net_main.c"
            bin_out = tmp_path / "net_bin"

            http_c.write_text(
                generate_c(parse_source((ROOT / "net" / "mini_http.tes").read_text(encoding="utf-8")), profile="rtos"),
                encoding="utf-8",
            )
            agent_c.write_text(
                generate_c(parse_source((ROOT / "kernel" / "os_agent.tes").read_text(encoding="utf-8")), profile="rtos"),
                encoding="utf-8",
            )
            harness_c.write_text(
                """
#include <stdint.h>
#include <assert.h>
#include <string.h>

typedef struct {
    uintptr_t base;
    uint32_t size;
    uint32_t irq;
} tess_cap_t;

uint32_t tess_net_process_frame(
    tess_cap_t net,
    tess_cap_t bus,
    const uint8_t *frame,
    uint32_t frame_len,
    uint64_t session_caps,
    uint64_t req_mask
);

int main(void) {
    tess_cap_t net = {0x40010000u, 0x4000u, 33u};
    tess_cap_t bus = {0x2000u, 0x100u, 0u};

    uint8_t arp_frame[32] = {0};
    arp_frame[12] = 0x08;
    arp_frame[13] = 0x06;
    assert(tess_net_process_frame(net, bus, arp_frame, 32, 0x01, 0x01) == 202);

    uint8_t http_frame[64] = {0};
    http_frame[12] = 0x08;
    http_frame[13] = 0x00;
    const char *req = "POST /v1/agent/job HTTP/1.1";
    memcpy(http_frame + 14, req, strlen(req));
    uint32_t flen = (uint32_t)(14 + strlen(req));

    assert(tess_net_process_frame(net, bus, http_frame, flen, 0x03, 0x01) == 200);
    assert(tess_net_process_frame(net, bus, http_frame, flen, 0x01, 0x08) == 403);
    return 0;
}
""",
                encoding="utf-8",
            )

            proc = subprocess.run(
                [
                    clang,
                    "-std=c99",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    str(http_c),
                    str(agent_c),
                    str(ROOT / "arch" / "common" / "net_agent_bridge.c"),
                    str(harness_c),
                    "-o",
                    str(bin_out),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            run = subprocess.run([str(bin_out)], capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0)

    def test_v04_qemu_runner_command_builder_and_fallback(self) -> None:
        cmd_a64 = build_qemu_command("aarch64", Path("kernel.elf"))
        self.assertEqual(cmd_a64[0], "qemu-system-aarch64")
        cmd_rv64 = build_qemu_command("riscv64", Path("kernel.elf"))
        self.assertEqual(cmd_rv64[0], "qemu-system-riscv64")
        res = run_qemu_serial_expect("aarch64", kernel_path=None)
        self.assertTrue(res.ok)
        self.assertEqual(res.mode, "virtual-hal-fallback")

    def test_v04_smt_prove_contracts_and_evolve_branch_canary(self) -> None:
        proved_src = """
module smt_ok
profiles [rtos]

@prove((idx & 31) <= 31)
fn mask_idx(idx: u32) -> u32 effect(irq_safe, no_alloc, no_panic) {
    return idx & 31
}
"""
        res_ok = check_module(parse_source(proved_src, filename="smt_ok.tes"), target_profile="rtos")
        self.assertTrue(res_ok.ok)
        self.assertEqual(res_ok.smt_results[0].status, "proved_builtin")
        self.assertIn("(set-logic QF_BV)", res_ok.smt_results[0].smtlib2)

        bad_prove = """
module smt_bad
profiles [rtos]

@prove(false)
fn bad_fn() -> u32 effect(no_alloc, no_panic) {
    return 0
}
"""
        res_bad = check_module(parse_source(bad_prove, filename="smt_bad.tes"), target_profile="rtos")
        self.assertFalse(res_bad.ok)
        self.assertIn("E6002", {d.code for d in res_bad.diagnostics})

        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "images").mkdir()
            img_copy = tmp_root / "images" / "laptop_os.image.json"
            img_copy.write_text((ROOT / "images" / "laptop_os.image.json").read_text(encoding="utf-8"), encoding="utf-8")

            subprocess.run(["git", "-C", str(tmp_root), "init", "-b", "main"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(tmp_root), "config", "user.name", "Tessera Test"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(tmp_root), "config", "user.email", "test@tessera.local"], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(tmp_root), "add", "."], check=True, capture_output=True)
            subprocess.run(["git", "-C", str(tmp_root), "commit", "-m", "base"], check=True, capture_output=True)

            log_path = tmp_root / "friction.jsonl"
            append_event(log_path, FrictionEvent("agent-1", "driver", "E3002", 1, False, True, True))
            rep_path = tmp_root / "build_report.json"
            rep_path.write_text(
                json.dumps({"image_name": "workstation-laptop", "size": {"estimated_flash_kb": 184, "max_flash_kb": 4096}}),
                encoding="utf-8",
            )

            evo = synthesize_evolution(
                root_dir=tmp_root,
                friction_log=log_path,
                build_report_path=rep_path,
                apply_safe=True,
                run_canary=False,
                branch_mode=True,
            )
            self.assertIsNotNone(evo["pr_envelope"])
            assert evo["pr_envelope"] is not None
            self.assertTrue(evo["pr_envelope"]["branch"].startswith("evolve/auto-"))
            self.assertFalse(evo["pr_envelope"]["tcb_touched"])


class V05LinuxScaleTests(unittest.TestCase):
    def test_v05_maintainers_routing_distinguishes_tcb_vs_drivers(self) -> None:
        drv_route = route_changed_files(ROOT / "MAINTAINERS.json", ["drivers/uart_16550.tes"])
        self.assertFalse(drv_route["tcb_critical"])
        self.assertIn("driver-subsystem-agents", drv_route["maintainers"])

        tcb_route = route_changed_files(ROOT / "MAINTAINERS.json", ["tessera/checker.py", "drivers/uart_16550.tes"])
        self.assertTrue(tcb_route["tcb_critical"])
        self.assertTrue(tcb_route["requires_human_tcb_signoff"])

    def test_v05_smp_slab_vfs_compile_and_execute_with_clang(self) -> None:
        clang = shutil.which("clang")
        self.assertIsNotNone(clang)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            smp_c = tmp_path / "percpu_smp.c"
            slab_c = tmp_path / "slab_region.c"
            vfs_c = tmp_path / "vfs_cap.c"
            main_c = tmp_path / "scale_main.c"
            bin_out = tmp_path / "scale_bin"

            smp_c.write_text(
                generate_c(parse_source((ROOT / "kernel" / "percpu_smp.tes").read_text(encoding="utf-8")), profile="server"),
                encoding="utf-8",
            )
            slab_c.write_text(
                generate_c(parse_source((ROOT / "kernel" / "slab_region.tes").read_text(encoding="utf-8")), profile="server"),
                encoding="utf-8",
            )
            vfs_c.write_text(
                generate_c(parse_source((ROOT / "kernel" / "vfs_cap.tes").read_text(encoding="utf-8")), profile="server"),
                encoding="utf-8",
            )
            main_c.write_text(
                """
#include <stdint.h>
#include <assert.h>

typedef struct { uintptr_t base; uint32_t size; uint32_t irq; } tess_cap_t;
typedef struct { uintptr_t base; uint32_t capacity; uint32_t used; } tess_pool_t;

uint32_t percpu_slot_index(uint32_t cpu_id);
uint32_t slab_next_free(tess_pool_t p, uint32_t head);
uint32_t vfs_read_checked(tess_cap_t bus, uint32_t rights_mask, uint32_t read_len);

int main(void) {
    assert(percpu_slot_index(7) == 7);
    tess_pool_t p = {0x1000u, 64u, 0u};
    assert(slab_next_free(p, 63) == 0);
    tess_cap_t vfs = {0x2000u, 0x100u, 0u};
    assert(vfs_read_checked(vfs, 0x01, 512) == 512);
    assert(vfs_read_checked(vfs, 0x00, 512) == 0);
    return 0;
}
""",
                encoding="utf-8",
            )
            proc = subprocess.run(
                [clang, "-std=c99", "-Wall", "-Wextra", "-Werror", str(smp_c), str(slab_c), str(vfs_c), str(main_c), "-o", str(bin_out)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            run = subprocess.run([str(bin_out)], capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0)

    def test_v05_cas_incremental_cache_and_scale_benchmark(self) -> None:
        res = run_scale_benchmark(root_dir=ROOT, num_drivers=20, compile_c=True)
        self.assertTrue(res["ok"], res)
        self.assertEqual(res["cold_cache"]["misses"], 20)
        self.assertEqual(res["warm_cache"]["hits"], 19)
        self.assertEqual(res["warm_cache"]["misses"], 1)
        self.assertGreater(res["incremental_speedup_x"], 1.5)

    def test_v05_scaffold_driver_passes_check_and_fmt(self) -> None:
        src = scaffold_driver("can_bus", "can0")
        mod = parse_source(src, filename="can_bus.tes")
        self.assertTrue(check_module(mod, target_profile="rtos").ok)
        self.assertEqual(format_module(mod), src)


class OcpServerTests(unittest.TestCase):
    def test_x86_64_startup_assembly_compiles_with_clang(self) -> None:
        clang = shutil.which("clang")
        self.assertIsNotNone(clang)
        with tempfile.TemporaryDirectory() as tmp:
            for asm in (
                ROOT / "arch" / "x86_64" / "boot.S",
                ROOT / "arch" / "x86_64" / "trap.S",
            ):
                out_o = Path(tmp) / f"{asm.stem}.o"
                proc = subprocess.run(
                    [clang, "--target=x86_64-none-elf", "-c", str(asm), "-o", str(out_o)],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_ocp_protocol_c_bridge_strict_spdm_attestation_and_clang(self) -> None:
        clang = shutil.which("clang")
        self.assertIsNotNone(clang)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            c_sources = []
            for rel in (
                "ocp/mctp.tes",
                "ocp/pldm.tes",
                "ocp/spdm.tes",
                "ocp/redfish_bridge.tes",
                "drivers/espi_kcs_bmc.tes",
                "drivers/hpm_fpga_ltpi.tes",
            ):
                src = ROOT / rel
                c_out = tmp_path / f"{src.stem}.c"
                c_out.write_text(
                    generate_c(parse_source(src.read_text(encoding="utf-8")), profile="server"),
                    encoding="utf-8",
                )
                c_sources.append(str(c_out))

            harness = tmp_path / "ocp_main.c"
            harness.write_text(
                """
#include <stdint.h>
#include <assert.h>

typedef struct { uintptr_t base; uint32_t size; uint32_t irq; } tess_cap_t;

uint32_t tess_ocp_attest_and_bind(
    tess_cap_t rot,
    tess_cap_t mctp,
    tess_cap_t espi,
    uint32_t target_eid,
    uint32_t slot_id,
    uint32_t observed_digest,
    uint32_t expected_digest
);
uint32_t fpga_read_ltpi_rail(tess_cap_t fpga, uint32_t rail_id);

int main(void) {
    tess_cap_t rot = {0x1000u, 0x100u, 0u};
    tess_cap_t mctp = {0x2000u, 0x100u, 0u};
    tess_cap_t espi = {0xfe010000u, 0x1000u, 46u};
    tess_cap_t fpga = {0xfe100000u, 0x10000u, 48u};

    assert(tess_ocp_attest_and_bind(rot, mctp, espi, 10u, 0u, 0xCAFEBABEu, 0xCAFEBABEu) == 1u);
    assert(tess_ocp_attest_and_bind(rot, mctp, espi, 10u, 0u, 0xDEAD0000u, 0xCAFEBABEu) == 0u);
    assert(tess_ocp_attest_and_bind(rot, mctp, espi, 10u, 0u, 0u, 0xCAFEBABEu) == 0u);
    assert(fpga_read_ltpi_rail(fpga, 2u) == 0u);
    return 0;
}
""",
                encoding="utf-8",
            )
            bin_out = tmp_path / "ocp_bin"
            proc = subprocess.run(
                [clang, "-std=c99", "-Wall", "-Wextra", "-Werror"]
                + c_sources
                + [str(ROOT / "arch" / "common" / "ocp_transport_bridge.c"), str(harness), "-o", str(bin_out)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            run = subprocess.run([str(bin_out)], capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0)

    def test_ocp_subagent_attenuation_and_plane_isolation(self) -> None:
        authority = TokenAuthority(secret=b"ocp-server-secret")
        root_tok = authority.mint(
            "server-orchestrator",
            ["ocp.mctp", "ocp.pldm", "ocp.redfish", "ocp.fpga", "ocp.ltpi", "ocp.spdm", "ocp.ras"],
        )

        for img_name, expected_ras in (
            ("server_intel_ocp.image.json", "Intel MCA"),
            ("server_amd_ocp.image.json", "AMD SMCA"),
            ("server_arm_ocp.image.json", "ARM SBSA RAS"),
        ):
            rt = OSAgentRuntime(ROOT / "images" / img_name, root_dir=ROOT)
            coord = OcpSubAgentCoordinator(rt.board, rt.image)

            bbmc_tok = coord.mint_subagent_token(authority, root_tok, "bbmc-agent")
            fpga_tok = coord.mint_subagent_token(authority, root_tok, "hpm-fpga-agent")
            spdm_tok = coord.mint_subagent_token(authority, root_tok, "attestation-agent")
            ras_tok = coord.mint_subagent_token(authority, root_tok, "ras-telemetry-agent")
            self.assertIsNotNone(bbmc_tok)
            self.assertIsNotNone(fpga_tok)
            self.assertIsNotNone(spdm_tok)
            self.assertIsNotNone(ras_tok)

            bbmc_s = authority.verify(bbmc_tok or "")
            fpga_s = authority.verify(fpga_tok or "")
            spdm_s = authority.verify(spdm_tok or "")
            ras_s = authority.verify(ras_tok or "")
            assert bbmc_s and fpga_s and spdm_s and ras_s

            self.assertTrue(rt.execute_query(bbmc_s, "query bbmc thermal sensors").ok)
            self.assertTrue(rt.execute_query(fpga_s, "check hpm fpga rails").ok)
            self.assertTrue(rt.execute_query(spdm_s, "attest pcie peripherals via spdm").ok)
            r_ras = rt.execute_query(ras_s, "inspect ras mca counters")
            self.assertTrue(r_ras.ok)
            self.assertEqual(r_ras.data["ras_backend"], expected_ras)

            # Strict cross-plane isolation: bbmc-agent cannot query HPM FPGA or SPDM
            denied = rt.execute_query(bbmc_s, "check hpm fpga rails")
            self.assertFalse(denied.ok)
            self.assertEqual(denied.error_code, "AUTH_CAP_DENIED")

    def test_maintainers_routes_ocp_subsystem(self) -> None:
        route = route_changed_files(ROOT / "MAINTAINERS.json", ["ocp/spdm.tes"])
        self.assertIn("ocp-protocol-agents", route["maintainers"])
        self.assertFalse(route["tcb_critical"])


class V07FullCapabilitiesTests(unittest.TestCase):
    def test_v07_full_capability_pack_expands_all_targets(self) -> None:
        for img_file in sorted((ROOT / "images").glob("*.image.json")):
            img = load_image(img_file)
            board = load_board(ROOT / img.board)
            full = resolve_full_capabilities(img, board, ROOT)
            self.assertEqual(full.capability_pack, "full")
            self.assertIn("kernel/mmu_pmp.tes", full.modules)
            self.assertIn("kernel/percpu_smp.tes", full.modules)
            self.assertIn("net/pkt_pool.tes", full.modules)
            self.assertIn("ocp/spdm.tes", full.modules)
            self.assertGreaterEqual(len(full.drivers), len(img.drivers))

    def test_v07_quick_incremental_build_stays_under_300ms(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cas_dir = Path(tmp) / "cas"
            cold = build_image(
                ROOT / "images" / "server_intel_ocp.image.json",
                root_dir=ROOT,
                out_dir=Path(tmp) / "cold",
                cache_dir=cas_dir,
            )
            self.assertTrue(cold.ok)
            warm = build_image(
                ROOT / "images" / "server_intel_ocp.image.json",
                root_dir=ROOT,
                out_dir=Path(tmp) / "warm",
                cache_dir=cas_dir,
            )
            self.assertTrue(warm.ok)
            self.assertGreater(warm.cache["hits"], 20)
            self.assertLess(warm.timing["total_ms"], 300.0)

    def test_v07_universal_packager_emits_img_sbom_and_cap_cert(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pkg = package_target_image(
                ROOT / "images" / "iot_rtos.image.json",
                root_dir=ROOT,
                out_dir=Path(tmp) / "pkg_rtos",
                cache_dir=Path(tmp) / "cas",
            )
            self.assertTrue(pkg.ok)
            raw = Path(pkg.raw_img_path).read_bytes()
            xz = Path(pkg.xz_img_path).read_bytes()
            self.assertEqual(raw[510:512], b"\x55\xaa")
            self.assertEqual(lzma.decompress(xz), raw)
            self.assertTrue(Path(pkg.sbom_path).exists())
            self.assertTrue(Path(pkg.cap_cert_path).exists())
            sbom = json.loads(Path(pkg.sbom_path).read_text(encoding="utf-8"))
            self.assertEqual(sbom["schema"], "tessera.sbom.v1")

    def test_v07_fleet_build_all_and_doctor(self) -> None:
        doc = check_toolchain_doctor()
        self.assertTrue(doc["ok"])
        self.assertTrue(doc["tools"]["clang"])

        with tempfile.TemporaryDirectory() as tmp:
            fleet = build_all_targets(
                root_dir=ROOT,
                out_dir=Path(tmp) / "fleet",
                package_all=False,
                cache_dir=Path(tmp) / "cas",
            )
            self.assertTrue(fleet["ok"], fleet)
            self.assertEqual(fleet["targets_built"], 10)
            self.assertTrue(Path(fleet["fleet_report_path"]).exists())


class DistroInitTests(unittest.TestCase):
    def test_v08_service_boot_order_cycle_rejection_and_restart(self) -> None:
        sup = ServiceSupervisor(ROOT / "services")
        order = sup.boot_all()
        self.assertLess(order.index("vfs-mount"), order.index("net-a2a"))
        self.assertLess(order.index("net-a2a"), order.index("os-agent-shell"))
        self.assertEqual(sup.summary()["active_services"], 5)

        recovered = sup.simulate_crash_and_recover("net-a2a")
        self.assertEqual(recovered.status, "active")
        self.assertEqual(recovered.restarts, 1)

        # Capability-restricted supervisor blocks privileged services cleanly
        limited = ServiceSupervisor(ROOT / "services", granted_caps={"disk.inspect", "net.status"})
        limited.boot_all()
        self.assertEqual(limited.states["net-a2a"].status, "active")
        self.assertEqual(limited.states["ocp-telemetry"].status, "failed")

        # Cycle detection
        cyclic = {
            "a": ServiceUnit("a", "", "rtos", after=["b"]),
            "b": ServiceUnit("b", "", "rtos", after=["a"]),
        }
        with self.assertRaises(ValueError):
            resolve_boot_order(cyclic)


class PosixAndCoreutilsTests(unittest.TestCase):
    def test_v09_linux_abi_syscalls_compile_and_execute_with_clang(self) -> None:
        clang = shutil.which("clang")
        self.assertIsNotNone(clang)
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            abi_c = tmp_path / "linux_abi.c"
            abi_c.write_text(
                generate_c(parse_source((ROOT / "compat" / "linux_abi.tes").read_text(encoding="utf-8")), profile="server"),
                encoding="utf-8",
            )
            harness = tmp_path / "posix_main.c"
            harness.write_text(
                """
#include <stdint.h>
#include <assert.h>

typedef struct { uintptr_t base; uint32_t size; uint32_t irq; } tess_cap_t;
int64_t tess_posix_syscall(tess_cap_t bus, uint32_t nr, uint32_t arg0, uint32_t arg1, uint64_t cap_mask);

int main(void) {
    tess_cap_t bus = {0x3000u, 0x100u, 0u};
    assert(tess_posix_syscall(bus, 172u, 42u, 0u, 0x07u) == 42);
    assert(tess_posix_syscall(bus, 63u, 3u, 128u, 0x01u) == 128);
    assert(tess_posix_syscall(bus, 64u, 1u, 64u, 0x01u) == 0); /* missing write cap */
    assert(tess_posix_syscall(bus, 198u, 2u, 0u, 0x04u) == 3);
    assert(tess_posix_syscall(bus, 999u, 0u, 0u, 0x07u) == -38);
    return 0;
}
""",
                encoding="utf-8",
            )
            bin_out = tmp_path / "posix_bin"
            proc = subprocess.run(
                [clang, "-std=c99", "-Wall", "-Wextra", "-Werror", str(abi_c), str(ROOT / "arch" / "common" / "posix_bridge.c"), str(harness), "-o", str(bin_out)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            run = subprocess.run([str(bin_out)], capture_output=True, text=True, check=False)
            self.assertEqual(run.returncode, 0)

    def test_v09_userland_coreutils_work_in_os_agent_terminal(self) -> None:
        rt = OSAgentRuntime(ROOT / "images" / "laptop_os.image.json", root_dir=ROOT)
        op = rt.local_operator_session()

        r_uname = rt.execute_query(op, "uname -a")
        self.assertTrue(r_uname.ok)
        self.assertIn("TesseraOS", r_uname.summary)

        r_ls = rt.execute_query(op, "ls drivers")
        self.assertTrue(r_ls.ok)
        self.assertIn("uart_16550.tes", r_ls.data["entries"])

        r_ps = rt.execute_query(op, "ps")
        self.assertTrue(r_ps.ok)
        self.assertEqual(r_ps.data["active_services"], 5)

        r_dmesg = rt.execute_query(op, "dmesg")
        self.assertTrue(r_dmesg.ok)
        self.assertTrue(len(r_dmesg.data["dmesg"]) >= 3)

        # Path traversal outside rootfs must be rejected
        r_esc = rt.execute_query(op, "cat ../../etc/passwd")
        self.assertFalse(r_esc.ok)
        self.assertEqual(r_esc.error_code, "EACCES")


class PackageManagerTests(unittest.TestCase):
    def test_v095_signed_install_dependencies_tamper_rejection_and_rollback(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pm = PackageManager(ROOT / "pkg" / "repo.json", state_dir=Path(tmp) / "pkgdb", root_dir=ROOT)
            self.assertGreaterEqual(len(pm.search("ocp")), 1)

            # Generation 1: install tessera-ocp-suite (pulls tessera-net-stack + tessera-coreutils)
            r1 = pm.install("tessera-ocp-suite")
            self.assertTrue(r1["ok"])
            self.assertEqual(r1["generation"], 1)
            self.assertEqual(
                r1["newly_added"],
                ["tessera-coreutils", "tessera-net-stack", "tessera-ocp-suite"],
            )
            self.assertIn("ocp.spdm", r1["new_capabilities_granted"])

            # Generation 2: install tessera-wasm-rt
            r2 = pm.install("tessera-wasm-rt")
            self.assertTrue(r2["ok"])
            self.assertEqual(r2["generation"], 2)

            # Rollback to generation 1 atomically removes tessera-wasm-rt
            rb = pm.rollback(1)
            self.assertTrue(rb["ok"])
            self.assertNotIn("tessera-wasm-rt", rb["installed"])
            self.assertIn("tessera-ocp-suite", rb["installed"])

            # Tampered signature must fail install
            bad = pm.repo["tessera-coreutils"]
            pm.repo["tessera-coreutils"] = PackageEntry(
                bad.name,
                bad.version,
                bad.description,
                bad.depends,
                bad.caps,
                bad.size_kb,
                bad.payload,
                bad.sha256,
                "0" * 32,
            )
            with self.assertRaises(PermissionError):
                pm.install("tessera-coreutils")


class DistroReleaseLoopTests(unittest.TestCase):
    def test_v100_distro_build_ab_ota_and_iterative_readiness_loop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            distro = build_distro_image(
                ROOT / "images" / "laptop_os.image.json",
                root_dir=ROOT,
                out_dir=tmp_path / "laptop_distro",
                cache_dir=tmp_path / "cas",
            )
            self.assertTrue(distro["ok"])
            self.assertEqual(distro["services"]["active_services"], 5)
            self.assertIn("tessera-agent-sdk", distro["packages"]["installed"])

            # Verify healthy OTA switch and bad-boot automatic rollback
            ota_path = Path(distro["ota_slots_path"])
            sw = ota_switch_and_verify(ota_path, simulate_bad_boot=False)
            self.assertEqual(sw["active_slot"], "slot_b")
            rb = ota_switch_and_verify(ota_path, simulate_bad_boot=True)
            self.assertTrue(rb["rolled_back"])
            self.assertEqual(rb["active_slot"], "slot_b")

            # Run full iterative distro readiness loop
            loop_res = run_distro_iteration_loop(
                ROOT / "images" / "server_intel_ocp.image.json",
                root_dir=ROOT,
                out_dir=tmp_path / "loop_out",
            )
            self.assertTrue(loop_res["ok"], loop_res)
            self.assertEqual(loop_res["readiness_pct"], 100.0)
            self.assertTrue(all(loop_res["checks"].values()))


class AgentManagerTests(unittest.TestCase):
    def test_v110_agent_install_api_connect_escalation_block_and_revoke(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            authority = TokenAuthority(secret=b"agent-mgr-secret")
            am = AgentManager(
                ROOT / "pkg" / "agents_repo.json",
                state_dir=Path(tmp) / "agents",
                root_dir=ROOT,
                authority=authority,
            )

            # 1. Least-privilege policy blocks unapproved capabilities
            denied = am.install_agent("net-sec-agent", approved_caps=["disk.inspect", "sys.inspect"])
            self.assertFalse(denied["ok"])
            self.assertEqual(denied["error_code"], "AGENT_CAP_ESCALATION_DENIED")

            # 2. Install bbmc-agent (pulls storage-guardian-agent & net-sec-agent)
            res = am.install_agent("bbmc-agent")
            self.assertTrue(res["ok"])
            self.assertEqual(
                res["newly_installed"],
                ["storage-guardian-agent", "net-sec-agent", "bbmc-agent"],
            )
            bbmc_token = str(res["token"])

            # 3. Connect installed agent securely to OS HTTP APIs
            runtime = OSAgentRuntime(ROOT / "images" / "server_intel_ocp.image.json", root_dir=ROOT)
            handler_cls = make_agent_handler(runtime, authority, agent_manager=am)
            helper = OSAgentSearchAndA2ATests()

            status, conn = helper._invoke_handler(
                handler_cls,
                "POST",
                "/v1/agents/connect",
                headers={"Authorization": f"Bearer {bbmc_token}"},
            )
            self.assertEqual(status, 200)
            self.assertEqual(conn["connected_agent"], "bbmc-agent")
            self.assertIn("POST /v1/agent/job [intent:ocp_bbmc]", conn["exposed_apis"])

            status, listed = helper._invoke_handler(
                handler_cls,
                "GET",
                "/v1/agents/installed",
                headers={"Authorization": f"Bearer {bbmc_token}"},
            )
            self.assertEqual(status, 200)
            self.assertEqual(listed["count"], 3)

            # 4. Removing agent immediately revokes its OS API token -> 401
            rem = am.remove_agent("bbmc-agent")
            self.assertTrue(rem["ok"])
            self.assertTrue(rem["revoked"])
            status, _ = helper._invoke_handler(
                handler_cls,
                "POST",
                "/v1/agents/connect",
                headers={"Authorization": f"Bearer {bbmc_token}"},
            )
            self.assertEqual(status, 401)

            # 5. Installing another agent then rolling back revokes the rolled-back agent
            am.install_agent("hpm-fpga-agent")
            fpga_list = am.list_installed()
            self.assertIn("hpm-fpga-agent", fpga_list["agents"])
            rb = am.rollback(2)
            self.assertTrue(rb["ok"])
            self.assertIn("hpm-fpga-agent", rb["revoked_agents"])


if __name__ == "__main__":
    unittest.main()
