"""Capability-scoped init & service supervisor (systemd/OpenRC equivalent for TesseraOS)."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Set


@dataclass(frozen=True)
class ServiceUnit:
    name: str
    description: str
    profile_min: str
    after: List[str] = field(default_factory=list)
    required_caps: List[str] = field(default_factory=list)
    restart_policy: str = "on-failure"
    health_query: str = "check system health"


@dataclass
class ServiceState:
    name: str
    status: str  # "stopped" | "active" | "failed"
    restarts: int
    caps: List[str]
    depends_on: List[str]

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def load_services(services_dir: Path) -> Dict[str, ServiceUnit]:
    units: Dict[str, ServiceUnit] = {}
    if not services_dir.exists():
        return units
    for path in sorted(services_dir.glob("*.service.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        unit = ServiceUnit(
            name=data["name"],
            description=data.get("description", ""),
            profile_min=data.get("profile_min", "rtos"),
            after=list(data.get("after", [])),
            required_caps=list(data.get("required_caps", [])),
            restart_policy=data.get("restart_policy", "on-failure"),
            health_query=data.get("health_query", "check system health"),
        )
        units[unit.name] = unit
    return units


def resolve_boot_order(units: Dict[str, ServiceUnit]) -> List[str]:
    """Topologically sort service units by `after` dependencies, rejecting cycles."""
    visiting: Set[str] = set()
    visited: Set[str] = set()
    order: List[str] = []

    def _visit(name: str) -> None:
        if name in visited:
            return
        if name in visiting:
            raise ValueError(f"Dependency cycle detected at service '{name}'")
        visiting.add(name)
        unit = units.get(name)
        if unit is None:
            raise ValueError(f"Unknown service dependency '{name}'")
        for dep in unit.after:
            _visit(dep)
        visiting.remove(name)
        visited.add(name)
        order.append(name)

    for uname in sorted(units.keys()):
        _visit(uname)
    return order


class ServiceSupervisor:
    """Manages service boot order, capability enforcement, and restarts."""

    def __init__(self, services_dir: Path, granted_caps: Set[str] | None = None) -> None:
        self.units = load_services(services_dir)
        self.granted_caps = granted_caps if granted_caps is not None else {"*"}
        self.states: Dict[str, ServiceState] = {
            name: ServiceState(
                name=name,
                status="stopped",
                restarts=0,
                caps=list(u.required_caps),
                depends_on=list(u.after),
            )
            for name, u in self.units.items()
        }

    def boot_all(self) -> List[str]:
        order = resolve_boot_order(self.units)
        for name in order:
            self.start_service(name)
        return order

    def start_service(self, name: str) -> ServiceState:
        unit = self.units[name]
        state = self.states[name]
        for dep in unit.after:
            if self.states[dep].status != "active":
                self.start_service(dep)
        if "*" not in self.granted_caps and not set(unit.required_caps).issubset(self.granted_caps):
            state.status = "failed"
            return state
        state.status = "active"
        return state

    def stop_service(self, name: str) -> ServiceState:
        state = self.states[name]
        state.status = "stopped"
        return state

    def simulate_crash_and_recover(self, name: str) -> ServiceState:
        unit = self.units[name]
        state = self.states[name]
        state.status = "failed"
        if unit.restart_policy in ("always", "on-failure"):
            state.restarts += 1
            return self.start_service(name)
        return state

    def summary(self) -> Dict[str, object]:
        return {
            "total_services": len(self.states),
            "active_services": sum(1 for s in self.states.values() if s.status == "active"),
            "services": [self.states[k].to_dict() for k in sorted(self.states.keys())],
        }
