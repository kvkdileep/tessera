"""Closed-loop self-improvement engine with strict TCB security constitution guardrails."""

from __future__ import annotations

import json
import subprocess
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Dict, List, Optional

from telemetry.analyzer import TCB_SENSITIVE_CATEGORIES, analyze_friction
from telemetry.collector import load_events


PROTECTED_TCB_PATHS = ("tessera/checker.py", "tessera/static_types.py", "kernel/")


@dataclass(frozen=True)
class EvolvePatch:
    patch_id: str
    target_file: str
    category: str
    description: str
    auto_apply_allowed: bool
    requires_human_tcb_signoff: bool
    applied: bool
    preview_diff: str

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def _is_tcb_protected(target_file: str, category: str) -> bool:
    if category in TCB_SENSITIVE_CATEGORIES:
        return True
    norm = target_file.replace("\\", "/")
    return any(norm.startswith(prefix) or f"/{prefix}" in norm for prefix in PROTECTED_TCB_PATHS)


def run_canary_tests(root_dir: Path) -> bool:
    proc = subprocess.run(
        ["python3", "-m", "unittest", "discover", "-s", "tests", "-v"],
        cwd=str(root_dir),
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.returncode == 0


def synthesize_evolution(
    root_dir: Path,
    friction_log: Path,
    build_report_path: Optional[Path] = None,
    apply_safe: bool = False,
    run_canary: bool = True,
) -> Dict[str, object]:
    """Synthesize guarded improvement patches from friction telemetry and build reports."""
    events = load_events(friction_log)
    telemetry_report = analyze_friction(events)
    patches: List[EvolvePatch] = []
    idx = 0

    for prop in telemetry_report.get("proposals", []):
        idx += 1
        cat = str(prop["category"])
        code = str(prop["diagnostic_code"])
        target = "tessera/checker.py" if cat in TCB_SENSITIVE_CATEGORIES else "drivers/"
        tcb_locked = _is_tcb_protected(target, cat) or bool(prop["requires_human_tcb_signoff"])
        patches.append(
            EvolvePatch(
                patch_id=f"EVOLVE-{idx:03d}",
                target_file=target,
                category=cat,
                description=f"[{code}] {prop['recommendation']}",
                auto_apply_allowed=not tcb_locked,
                requires_human_tcb_signoff=tcb_locked,
                applied=False,
                preview_diff=f"# Proposal for {code} ({prop['occurrences']} events, avg_retries={prop['avg_retries']})",
            )
        )

    if build_report_path is not None and build_report_path.exists():
        rep = json.loads(build_report_path.read_text(encoding="utf-8"))
        size = rep.get("size", {})
        est_flash = int(size.get("estimated_flash_kb", 0))
        max_flash = int(size.get("max_flash_kb", 0))
        img_name = str(rep.get("image_name", ""))
        if max_flash > 64 and est_flash > 0 and (est_flash / max_flash) < 0.20:
            candidate_img = _locate_image_file(root_dir, img_name)
            if candidate_img is not None:
                rel_img = str(candidate_img.relative_to(root_dir))
                recommended_kb = max(32, est_flash * 2)
                tcb_locked = _is_tcb_protected(rel_img, "build_budget")
                applied = False
                if apply_safe and not tcb_locked:
                    data = json.loads(candidate_img.read_text(encoding="utf-8"))
                    data.setdefault("budgets", {})["max_flash_kb"] = recommended_kb
                    candidate_img.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
                    applied = True
                idx += 1
                patches.append(
                    EvolvePatch(
                        patch_id=f"EVOLVE-{idx:03d}",
                        target_file=rel_img,
                        category="build_template",
                        description=f"Tighten max_flash_kb from {max_flash} KB to {recommended_kb} KB (usage {est_flash} KB).",
                        auto_apply_allowed=not tcb_locked,
                        requires_human_tcb_signoff=tcb_locked,
                        applied=applied,
                        preview_diff=f"- \"max_flash_kb\": {max_flash}\n+ \"max_flash_kb\": {recommended_kb}",
                    )
                )

    canary_ok = run_canary_tests(root_dir) if run_canary else None
    return {
        "ok": True if canary_ok is None else canary_ok,
        "apply_safe": apply_safe,
        "canary_passed": canary_ok,
        "telemetry_summary": {
            "total_events": telemetry_report["total_events"],
            "pass_at_1_rate": telemetry_report["pass_at_1_rate"],
        },
        "patches": [p.to_dict() for p in patches],
    }


def _locate_image_file(root_dir: Path, image_name: str) -> Optional[Path]:
    images_dir = root_dir / "images"
    if not images_dir.exists():
        return None
    for path in sorted(images_dir.glob("*.image.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if data.get("name") == image_name:
                return path
        except Exception:
            continue
    return None
