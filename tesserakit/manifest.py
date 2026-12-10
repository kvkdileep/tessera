"""Declarative board, driver, and image manifest loaders for TesseraKit."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List


@dataclass(frozen=True)
class BoardSpec:
    name: str
    arch: str
    flash_kb: int
    ram_kb: int
    mmio_regions: Dict[str, Dict[str, str]]
    irqs: Dict[str, int]
    emulator: str = "qemu"


@dataclass(frozen=True)
class DriverDecl:
    name: str
    source: str
    caps: List[str] = field(default_factory=list)
    estimated_flash_kb: int = 4
    estimated_ram_kb: int = 1


@dataclass(frozen=True)
class ImageSpec:
    name: str
    profile: str
    board: str
    max_flash_kb: int
    max_ram_kb: int
    max_irq_ns: int
    modules: List[str]
    drivers: List[DriverDecl]
    verify: List[str] = field(default_factory=lambda: ["cap_audit", "wcet"])
    capability_pack: str = "full"  # "full" | "minimal"


def load_board(path: Path) -> BoardSpec:
    data = json.loads(path.read_text(encoding="utf-8"))
    return BoardSpec(
        name=data["name"],
        arch=data["arch"],
        flash_kb=int(data["flash_kb"]),
        ram_kb=int(data["ram_kb"]),
        mmio_regions=data.get("mmio_regions", {}),
        irqs=data.get("irqs", {}),
        emulator=data.get("emulator", "qemu"),
    )


def load_image(path: Path) -> ImageSpec:
    data = json.loads(path.read_text(encoding="utf-8"))
    budgets = data.get("budgets", {})
    drivers = [
        DriverDecl(
            name=d["name"],
            source=d["source"],
            caps=list(d.get("caps", [])),
            estimated_flash_kb=int(d.get("estimated_flash_kb", 4)),
            estimated_ram_kb=int(d.get("estimated_ram_kb", 1)),
        )
        for d in data.get("drivers", [])
    ]
    return ImageSpec(
        name=data["name"],
        profile=data["profile"],
        board=data["board"],
        max_flash_kb=int(budgets.get("max_flash_kb", 512)),
        max_ram_kb=int(budgets.get("max_ram_kb", 128)),
        max_irq_ns=int(budgets.get("max_irq_ns", 1000)),
        modules=list(data.get("modules", [])),
        drivers=drivers,
        verify=list(data.get("verify", ["cap_audit", "wcet"])),
        capability_pack=str(data.get("capability_pack", "full")),
    )
