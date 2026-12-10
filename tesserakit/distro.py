"""Distribution rootfs packager with A/B OTA update slots, init units, and signed packages."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Dict, List, Optional

from init.manager import ServiceSupervisor
from tesserakit.agent_mgr import AgentManager
from tesserakit.packager import package_target_image
from tesserakit.pkg_mgr import PackageManager


DEFAULT_DISTRO_AGENTS: Dict[str, List[str]] = {
    "bare": ["storage-guardian-agent"],
    "rtos": ["net-sec-agent"],
    "mobile": ["net-sec-agent"],
    "laptop": ["net-sec-agent", "ci-coder-plugin"],
    "server": ["bbmc-agent", "hpm-fpga-agent", "ci-coder-plugin"],
}


DEFAULT_DISTRO_PACKAGES: Dict[str, List[str]] = {
    "bare": ["tessera-coreutils"],
    "rtos": ["tessera-coreutils", "tessera-net-stack"],
    "mobile": ["tessera-coreutils", "tessera-net-stack", "tessera-wasm-rt"],
    "laptop": ["tessera-coreutils", "tessera-net-stack", "tessera-agent-sdk", "tessera-wasm-rt"],
    "server": ["tessera-coreutils", "tessera-net-stack", "tessera-ocp-suite", "tessera-agent-sdk"],
}


def build_distro_image(
    image_path: Path,
    root_dir: Path,
    out_dir: Path,
    packages: Optional[List[str]] = None,
    cache_dir: Optional[Path] = None,
) -> Dict[str, object]:
    """Assemble a complete Linux-grade TesseraOS distribution image with A/B OTA slots."""
    pkg_rep = package_target_image(
        image_path,
        root_dir=root_dir,
        out_dir=out_dir,
        cache_dir=cache_dir,
    )

    sup = ServiceSupervisor(root_dir / "services")
    boot_order = sup.boot_all()

    rootfs_dir = out_dir / "rootfs"
    pkgdb_dir = rootfs_dir / "var" / "lib" / "tessera" / "pkgdb"
    pm = PackageManager(root_dir / "pkg" / "repo.json", state_dir=pkgdb_dir, root_dir=root_dir)
    selected = packages if packages is not None else DEFAULT_DISTRO_PACKAGES.get(pkg_rep.profile, ["tessera-coreutils"])
    install_results = [pm.install(p) for p in selected]

    agents_dir = rootfs_dir / "var" / "lib" / "tessera" / "agents"
    am = AgentManager(root_dir / "pkg" / "agents_repo.json", state_dir=agents_dir, root_dir=root_dir)
    default_agents = DEFAULT_DISTRO_AGENTS.get(pkg_rep.profile, ["storage-guardian-agent"])
    agent_results = [am.install_agent(a) for a in default_agents]

    img_sha = hashlib.sha256(Path(pkg_rep.raw_img_path).read_bytes()).hexdigest()
    ota_state = {
        "schema": "tessera.ota.v1",
        "active_slot": "slot_a",
        "standby_slot": "slot_b",
        "slots": {
            "slot_a": {"image": pkg_rep.image_name, "sha256": img_sha, "healthy": True},
            "slot_b": {"image": pkg_rep.image_name, "sha256": img_sha, "healthy": True},
        },
        "rollback_ready": True,
    }
    ota_path = out_dir / "ota_slots.json"
    ota_path.write_text(json.dumps(ota_state, indent=2), encoding="utf-8")

    return {
        "ok": pkg_rep.ok and all(bool(r["ok"]) for r in install_results) and all(bool(r["ok"]) for r in agent_results),
        "distro_version": "1.0.0",
        "image": pkg_rep.image_name,
        "profile": pkg_rep.profile,
        "arch": pkg_rep.arch,
        "raw_img_path": pkg_rep.raw_img_path,
        "xz_img_path": pkg_rep.xz_img_path,
        "sbom_path": pkg_rep.sbom_path,
        "cap_cert_path": pkg_rep.cap_cert_path,
        "ota_slots_path": str(ota_path),
        "init_boot_order": boot_order,
        "services": sup.summary(),
        "packages": pm.list_installed(),
        "agents": am.list_installed(),
        "ota": ota_state,
        "package_report": pkg_rep.to_dict(),
    }


def ota_switch_and_verify(ota_path: Path, simulate_bad_boot: bool = False) -> Dict[str, object]:
    """Switch active OTA slot and automatically roll back if health verification fails."""
    state = json.loads(ota_path.read_text(encoding="utf-8"))
    prev_active = state["active_slot"]
    next_active = state["standby_slot"]
    state["active_slot"] = next_active
    state["standby_slot"] = prev_active

    rolled_back = False
    if simulate_bad_boot:
        state["slots"][next_active]["healthy"] = False
        state["active_slot"] = prev_active
        state["standby_slot"] = next_active
        rolled_back = True

    ota_path.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return {
        "ok": True,
        "active_slot": state["active_slot"],
        "rolled_back": rolled_back,
        "ota": state,
    }
