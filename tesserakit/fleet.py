"""Parallel fleet build-all orchestrator across every Tessera target image."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Dict, List, Optional

from tesserakit.builder import build_image
from tesserakit.packager import package_target_image


def build_all_targets(
    root_dir: Path,
    out_dir: Path,
    package_all: bool = False,
    cache_dir: Optional[Path] = None,
) -> Dict[str, object]:
    """Build (and optionally package) all image manifests in `images/` with full capabilities."""
    t0 = time.perf_counter()
    image_files = sorted((root_dir / "images").glob("*.image.json"))
    effective_cache = cache_dir if cache_dir is not None else (root_dir / ".tessera-cache" / "cas")

    def _run_one(img_path: Path) -> Dict[str, object]:
        target_out = out_dir / img_path.stem.replace(".image", "")
        if package_all:
            pkg = package_target_image(
                img_path, root_dir=root_dir, out_dir=target_out, cache_dir=effective_cache
            )
            rep_dict = pkg.build_report
            return {
                "image": pkg.image_name,
                "profile": pkg.profile,
                "arch": pkg.arch,
                "ok": pkg.ok,
                "build_ms": rep_dict["timing"]["total_ms"],
                "obj_bytes": pkg.compiled_obj_bytes,
                "raw_img_bytes": pkg.raw_img_bytes,
                "xz_img_bytes": pkg.xz_img_bytes,
                "grade": rep_dict["static_analysis"]["grade"],
                "modules": pkg.modules_count,
                "drivers": pkg.drivers_count,
                "packaged": True,
            }
        rep = build_image(
            img_path, root_dir=root_dir, out_dir=target_out, compile_c=True, cache_dir=effective_cache
        )
        return {
            "image": rep.image_name,
            "profile": rep.profile,
            "arch": rep.arch,
            "ok": rep.ok,
            "build_ms": rep.timing.get("total_ms", 0.0),
            "obj_bytes": rep.size.get("total_obj_bytes", 0),
            "grade": rep.static_analysis.get("grade", "N/A"),
            "modules": rep.static_analysis.get("modules_analyzed", 0),
            "tcb_blocks": rep.tcb_blocks,
            "cache_hits": rep.cache.get("hits", 0),
            "packaged": False,
            "errors": rep.errors,
        }

    # Pre-warm CAS once or run sequentially/bounded threads safely (CAS writes distinct hash filenames)
    results: List[Dict[str, object]] = []
    with ThreadPoolExecutor(max_workers=min(4, max(1, len(image_files)))) as pool:
        for item in pool.map(_run_one, image_files):
            results.append(item)

    total_ms = round((time.perf_counter() - t0) * 1000.0, 2)
    all_ok = all(bool(r["ok"]) for r in results)
    report_path = out_dir / "fleet_report.json"
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = {
        "ok": all_ok,
        "targets_built": len(results),
        "total_wall_ms": total_ms,
        "package_all": package_all,
        "targets": results,
        "fleet_report_path": str(report_path),
    }
    report_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
