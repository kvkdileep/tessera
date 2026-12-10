"""Hardware capability graph validation and PR privilege diffing."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Set

from tesserakit.manifest import BoardSpec, ImageSpec


@dataclass(frozen=True)
class ResourceConflict:
    code: str
    resource: str
    owners: List[str]
    message: str

    def to_dict(self) -> Dict[str, object]:
        return {
            "code": self.code,
            "resource": self.resource,
            "owners": self.owners,
            "message": self.message,
        }


def validate_hardware_graph(board: BoardSpec, image: ImageSpec) -> List[ResourceConflict]:
    """Detect hardware IRQ/MMIO conflicts and undeclared board resources at graph time."""
    conflicts: List[ResourceConflict] = []
    claimed: Dict[str, str] = {}

    for drv in image.drivers:
        for cap in drv.caps:
            if cap.startswith("MMIO(") and cap.endswith(")"):
                region = cap[5:-1].strip().strip('"')
                if region not in board.mmio_regions:
                    conflicts.append(
                        ResourceConflict(
                            code="G1001",
                            resource=cap,
                            owners=[drv.name],
                            message=f"Driver '{drv.name}' requests unknown MMIO region '{region}' on board '{board.name}'",
                        )
                    )
            elif cap.startswith("IRQ(") and cap.endswith(")"):
                irq_key = cap[4:-1].strip().strip('"')
                valid_irqs = {str(v) for v in board.irqs.values()} | set(board.irqs.keys())
                if irq_key not in valid_irqs:
                    conflicts.append(
                        ResourceConflict(
                            code="G1002",
                            resource=cap,
                            owners=[drv.name],
                            message=f"Driver '{drv.name}' requests unknown IRQ '{irq_key}' on board '{board.name}'",
                        )
                    )

            if cap in claimed:
                conflicts.append(
                    ResourceConflict(
                        code="G1003",
                        resource=cap,
                        owners=[claimed[cap], drv.name],
                        message=f"Exclusive hardware capability '{cap}' claimed by both '{claimed[cap]}' and '{drv.name}'",
                    )
                )
            else:
                claimed[cap] = drv.name

    return conflicts


def diff_capabilities(base: ImageSpec, candidate: ImageSpec) -> Dict[str, object]:
    """Audit capability and resource budget deltas between a base image and a PR image."""
    base_caps: Dict[str, Set[str]] = {d.name: set(d.caps) for d in base.drivers}
    cand_caps: Dict[str, Set[str]] = {d.name: set(d.caps) for d in candidate.drivers}

    added_privileges: Dict[str, List[str]] = {}
    removed_privileges: Dict[str, List[str]] = {}

    for drv_name, caps in cand_caps.items():
        prev = base_caps.get(drv_name, set())
        added = sorted(caps - prev)
        if added:
            added_privileges[drv_name] = added

    for drv_name, caps in base_caps.items():
        cur = cand_caps.get(drv_name, set())
        removed = sorted(caps - cur)
        if removed:
            removed_privileges[drv_name] = removed

    return {
        "profile_changed": base.profile != candidate.profile,
        "added_privileges": added_privileges,
        "removed_privileges": removed_privileges,
        "privilege_escalated": bool(added_privileges),
        "flash_budget_delta_kb": candidate.max_flash_kb - base.max_flash_kb,
        "ram_budget_delta_kb": candidate.max_ram_kb - base.max_ram_kb,
    }
