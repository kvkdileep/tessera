"""Comprehensive sanity test suite for Tessera language, TesseraKit, and telemetry."""

from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from telemetry.analyzer import analyze_friction
from telemetry.collector import FrictionEvent, append_event, load_events
from tessera.checker import check_module
from tessera.codegen_c import generate_c
from tessera.formatter import format_module
from tessera.parser import parse_source
from tesserakit.builder import build_image, simulate_image
from tesserakit.graph import diff_capabilities, validate_hardware_graph
from tesserakit.manifest import BoardSpec, DriverDecl, ImageSpec, load_image


ROOT = Path(__file__).resolve().parent.parent


class TesseraLanguageSanityTests(unittest.TestCase):
    def test_starter_modules_verify_and_format_idempotently(self) -> None:
        files = [
            ROOT / "drivers" / "uart_16550.tes",
            ROOT / "drivers" / "timer_clint.tes",
            ROOT / "kernel" / "core_scheduler.tes",
        ]
        for path in files:
            src = path.read_text(encoding="utf-8")
            mod = parse_source(src, filename=str(path))
            for profile in ("bare", "rtos", "mobile", "laptop"):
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
        self.assertIn("E2001", codes)  # undeclared cap_decl
        self.assertIn("E2002", codes)  # ambient uart.write_reg without cap param
        self.assertIn("E4001", codes)  # trusted_hw without @invariant

    def test_codegen_compiles_and_executes_with_clang(self) -> None:
        clang = shutil.which("clang")
        self.assertIsNotNone(clang, "clang must be available for C99 backend sanity test")

        sched_mod = parse_source(
            (ROOT / "kernel" / "core_scheduler.tes").read_text(encoding="utf-8")
        )
        timer_mod = parse_source(
            (ROOT / "drivers" / "timer_clint.tes").read_text(encoding="utf-8")
        )

        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sched_c = tmp_path / "sched.c"
            timer_c = tmp_path / "timer.c"
            harness_c = tmp_path / "main.c"
            bin_out = tmp_path / "sanity_bin"

            sched_c.write_text(generate_c(sched_mod, profile="rtos"), encoding="utf-8")
            timer_c.write_text(generate_c(timer_mod, profile="rtos"), encoding="utf-8")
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

int main(void) {
    assert(select_next_priority(10, 42) == 42);
    assert(select_next_priority(50, 20) == 50);
    /* @pre(current_prio <= 255) rejects invalid input */
    assert(select_next_priority(300, 10) == 0);

    tess_cap_t clint = {0x02000000u, 0x10000u, 7u};
    assert(handle_timer_irq(clint, 99) == 99);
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
    def test_rtos_and_laptop_images_build_and_simulate(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            for img_name in ("iot_rtos.image.json", "laptop_os.image.json"):
                sim = simulate_image(
                    ROOT / "images" / img_name, root_dir=ROOT, out_dir=out_dir / img_name
                )
                self.assertTrue(sim["ok"], f"{img_name} sim failed: {sim}")
                self.assertTrue(sim["build"]["clang_compiled"])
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
                base.drivers[1],
            ],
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

    def test_cli_json_diagnostics_and_sim(self) -> None:
        proc = subprocess.run(
            ["python3", str(ROOT / "tessera_cli.py"), "check", "--diag=json", str(ROOT / "drivers" / "uart_16550.tes")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])


if __name__ == "__main__":
    unittest.main()
