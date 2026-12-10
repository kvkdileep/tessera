"""Linux-inspired subsystem maintainer routing and PR TCB impact analyzer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Set


def load_maintainers(path: Path) -> List[Dict[str, object]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return list(data.get("subsystems", []))


def route_changed_files(
    maintainers_path: Path, changed_files: List[str]
) -> Dict[str, object]:
    """Map changed file paths to owning subsystems, maintainers, and required CI checks."""
    subsystems = load_maintainers(maintainers_path)
    matched_subsystems: List[str] = []
    reviewers: Set[str] = set()
    checks: Set[str] = set()
    tcb_critical = False
    unowned: List[str] = []

    for fpath in changed_files:
        norm = fpath.lstrip("./").replace("\\", "/")
        owner_found = False
        for sub in subsystems:
            prefixes = [str(p) for p in sub.get("paths", [])]
            if any(norm.startswith(pref) for pref in prefixes):
                owner_found = True
                name = str(sub["name"])
                if name not in matched_subsystems:
                    matched_subsystems.append(name)
                for m in sub.get("maintainers", []):
                    reviewers.add(str(m))
                for chk in sub.get("required_checks", []):
                    checks.add(str(chk))
                if bool(sub.get("tcb_critical", False)):
                    tcb_critical = True
        if not owner_found:
            unowned.append(norm)

    return {
        "changed_files": changed_files,
        "subsystems": matched_subsystems,
        "maintainers": sorted(reviewers),
        "required_checks": sorted(checks),
        "tcb_critical": tcb_critical,
        "requires_human_tcb_signoff": tcb_critical,
        "unowned_files": unowned,
    }
