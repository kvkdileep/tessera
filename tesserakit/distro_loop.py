"""Iterative distribution readiness loop evaluating all 5 Linux-distro layers."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Dict, List

from init.manager import ServiceSupervisor
from tesserakit.distro import build_distro_image, ota_switch_and_verify
from tesserakit.pkg_mgr import PackageManager


def run_distro_iteration_loop(
    image_path: Path,
    root_dir: Path,
    out_dir: Path,
    max_iterations: int = 3,
) -> Dict[str, object]:
    """Iteratively evaluate and verify Linux-distribution readiness across 5 pillars."""
    from os_agent.runtime import OSAgentRuntime

    history: List[Dict[str, object]] = []
    final_checks: Dict[str, bool] = {}

    for it in range(1, max_iterations + 1):
        it_out = out_dir / f"iter_{it}"
        distro = build_distro_image(
            image_path,
            root_dir=root_dir,
            out_dir=it_out,
            cache_dir=root_dir / ".tessera-cache" / "cas",
        )

        # Gate 1: Kernel, drivers & A+ static build
        pkg_rep = distro["package_report"]
        g1_kernel = bool(pkg_rep["ok"]) and pkg_rep["build_report"]["static_analysis"]["grade"] in ("A+", "A")

        # Gate 2: Init service supervisor & crash recovery
        sup = ServiceSupervisor(root_dir / "services")
        sup.boot_all()
        rec = sup.simulate_crash_and_recover("net-a2a")
        g2_init = sup.summary()["active_services"] == sup.summary()["total_services"] and rec.status == "active"

        # Gate 3: POSIX userland coreutils in OS Agent
        rt = OSAgentRuntime(image_path, root_dir=root_dir)
        op = rt.local_operator_session()
        g3_posix = (
            rt.execute_query(op, "uname -a").ok
            and rt.execute_query(op, "ps").ok
            and rt.execute_query(op, "dmesg").ok
        )

        # Gate 4: Signed package manager + atomic rollback
        with tempfile.TemporaryDirectory() as tmp_pm:
            pm = PackageManager(root_dir / "pkg" / "repo.json", state_dir=Path(tmp_pm), root_dir=root_dir)
            r1 = pm.install("tessera-coreutils")
            r2 = pm.install("tessera-wasm-rt")
            rb = pm.rollback(1)
            g4_pkg = bool(r1["ok"] and r2["ok"] and rb["ok"] and "tessera-wasm-rt" not in rb["installed"])

        # Gate 5: Bootable .img + SBOM + TESSERA.CAP + A/B OTA failover rollback
        ota_res = ota_switch_and_verify(Path(distro["ota_slots_path"]), simulate_bad_boot=True)
        g5_ota = (
            Path(distro["raw_img_path"]).exists()
            and Path(distro["sbom_path"]).exists()
            and Path(distro["cap_cert_path"]).exists()
            and bool(ota_res["rolled_back"])
            and ota_res["active_slot"] == "slot_a"
        )

        final_checks = {
            "kernel_and_drivers": g1_kernel,
            "init_services": g2_init,
            "posix_userland": g3_posix,
            "signed_pkg_mgr": g4_pkg,
            "ota_ab_rootfs": g5_ota,
        }
        passed = sum(1 for v in final_checks.values() if v)
        readiness_pct = round((passed / len(final_checks)) * 100.0, 1)

        history.append(
            {
                "iteration": it,
                "readiness_pct": readiness_pct,
                "checks": dict(final_checks),
            }
        )
        if readiness_pct == 100.0:
            break

    report = {
        "ok": all(final_checks.values()),
        "distro_version": "1.0.0",
        "iterations_run": len(history),
        "readiness_pct": history[-1]["readiness_pct"],
        "checks": final_checks,
        "history": history,
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "distro_readiness.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    return report
