"""Full-capability pack resolver ensuring every build includes complete kernel, driver, net, and OCP stacks."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Set, Tuple

from tesserakit.manifest import BoardSpec, DriverDecl, ImageSpec


CORE_MODULES: List[str] = [
    "kernel/core_scheduler.tes",
    "kernel/os_agent.tes",
    "kernel/mmu_pmp.tes",
    "kernel/ipc_ring.tes",
    "kernel/percpu_smp.tes",
    "kernel/slab_region.tes",
    "kernel/vfs_cap.tes",
    "net/pkt_pool.tes",
    "net/mini_http.tes",
    "ocp/mctp.tes",
    "ocp/pldm.tes",
    "ocp/spdm.tes",
    "ocp/redfish_bridge.tes",
]

# (mmio_region, irq_key_candidates, driver_source, default_name, flash_kb, ram_kb)
BOARD_DRIVER_CATALOG: List[Tuple[str, Tuple[str, ...], str, str, int, int]] = [
    ("uart0", ("uart0_rx",), "drivers/uart_16550.tes", "uart-console", 6, 2),
    ("clint0", ("timer0",), "drivers/timer_clint.tes", "clint-tick", 4, 1),
    ("gpio0", ("gpio0_irq",), "drivers/gpio_pinmux.tes", "gpio-io", 4, 1),
    ("spi0", ("spi0_done",), "drivers/spi_flash.tes", "spi-nor", 6, 2),
    ("i2c0", ("i2c0_irq",), "drivers/i2c_sensor_bus.tes", "i2c-sensors", 6, 2),
    ("sdhci0", ("sdhci0_irq",), "drivers/sdhci_emmc.tes", "sdhci-emmc", 12, 8),
    ("mbox0", ("mbox0_irq",), "drivers/rpi_mailbox.tes", "rpi-mailbox", 6, 2),
    ("wdt0", ("wdt0_bark",), "drivers/watchdog_wdt.tes", "sys-watchdog", 4, 1),
    ("pmu0", ("pmu0_wake",), "drivers/power_pmu.tes", "pmu-power", 6, 2),
    ("net0", ("net0_rx",), "drivers/nic_virtio_eth.tes", "eth-nic", 16, 16),
    ("pcie0", ("pcie0_inta",), "drivers/pcie_ecam.tes", "pcie-bus", 12, 8),
    ("nvme0", ("nvme0_cq",), "drivers/nvme_blk.tes", "nvme-blk", 16, 16),
    ("fb0", ("fb0_vsync",), "drivers/fb_text_console.tes", "agent-search-fb", 12, 64),
    ("espi0", ("espi0_oob",), "drivers/espi_kcs_bmc.tes", "bbmc-espi", 10, 4),
    ("i3c0", ("i3c0_ibi",), "drivers/i3c_sideband.tes", "dcsci-i3c", 8, 4),
    ("fpga0", ("fpga0_ltpi",), "drivers/hpm_fpga_ltpi.tes", "hpm-fpga", 12, 8),
    ("cxl0", ("cxl0_aer",), "drivers/pcie_vdm_cxl.tes", "cxl-vdm", 10, 8),
    ("ras0", ("ras0_mce",), "drivers/ras_telemetry.tes", "ras-telemetry", 8, 4),
]

_PROFILES_RE = re.compile(r"^\s*profiles\s*\[([^\]]+)\]", re.MULTILINE)


def _supports_profile(src_path: Path, profile: str) -> bool:
    if not src_path.exists():
        return False
    m = _PROFILES_RE.search(src_path.read_text(encoding="utf-8"))
    if not m:
        return True
    profs = {p.strip() for p in m.group(1).split(",") if p.strip()}
    return profile in profs


def resolve_full_capabilities(
    image: ImageSpec, board: BoardSpec, root_dir: Path
) -> ImageSpec:
    """Expand an ImageSpec with the complete kernel, net, OCP, and board driver stack."""
    if image.capability_pack != "full":
        return image

    modules: List[str] = list(image.modules)
    seen_mods: Set[str] = set(modules)

    for rel_mod in CORE_MODULES:
        if rel_mod in seen_mods:
            continue
        if rel_mod == "net/mini_http.tes" and "net0" not in board.mmio_regions:
            continue
        if _supports_profile(root_dir / rel_mod, image.profile):
            modules.append(rel_mod)
            seen_mods.add(rel_mod)

    drivers: List[DriverDecl] = list(image.drivers)
    seen_sources: Set[str] = {d.source for d in drivers}
    claimed_caps: Set[str] = {c for d in drivers for c in d.caps}

    for mmio_key, irq_keys, src_rel, drv_name, fl_kb, rm_kb in BOARD_DRIVER_CATALOG:
        if src_rel in seen_sources:
            continue
        if mmio_key not in board.mmio_regions:
            continue
        if not _supports_profile(root_dir / src_rel, image.profile):
            continue

        mmio_cap = f'MMIO("{mmio_key}")'
        if mmio_cap in claimed_caps:
            continue

        caps: List[str] = [mmio_cap]
        for ik in irq_keys:
            if ik in board.irqs:
                irq_cap = f'IRQ("{ik}")'
                if irq_cap not in claimed_caps:
                    caps.append(irq_cap)
                break

        drivers.append(
            DriverDecl(
                name=drv_name,
                source=src_rel,
                caps=caps,
                estimated_flash_kb=fl_kb,
                estimated_ram_kb=rm_kb,
            )
        )
        seen_sources.add(src_rel)
        claimed_caps.update(caps)

    return ImageSpec(
        name=image.name,
        profile=image.profile,
        board=image.board,
        max_flash_kb=image.max_flash_kb,
        max_ram_kb=image.max_ram_kb,
        max_irq_ns=image.max_irq_ns,
        modules=modules,
        drivers=drivers,
        verify=image.verify,
        capability_pack=image.capability_pack,
    )


def estimate_footprint_kb(image: ImageSpec) -> Tuple[int, int]:
    """Compute realistic flash & RAM estimates across all kernel, net, OCP, and driver modules."""
    base_flash = 8 if image.profile in ("bare", "rtos") else 64
    base_ram = 4 if image.profile in ("bare", "rtos") else 32
    mod_flash = len(image.modules) * 3
    mod_ram = len(image.modules) * 1
    drv_flash = sum(d.estimated_flash_kb for d in image.drivers)
    drv_ram = sum(d.estimated_ram_kb for d in image.drivers)
    return base_flash + mod_flash + drv_flash, base_ram + mod_ram + drv_ram
