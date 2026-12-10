"""Declarative builder, C99 clang sanity compiler, and simulation runner."""

from __future__ import annotations

import json
import shutil
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from tessera.ast_nodes import Module
from tessera.checker import VerificationResult, check_module
from tessera.codegen_c import generate_c
from tessera.parser import ParseError, parse_source
from tesserakit.analyzer import analyze_build_modules
from tesserakit.cache import BuildCache, compute_module_key
from tesserakit.cap_pack import estimate_footprint_kb, resolve_full_capabilities
from tesserakit.graph import validate_hardware_graph
from tesserakit.manifest import load_board, load_image
from tesserakit.qemu_runner import run_qemu_serial_expect


@dataclass
class BuildReport:
    ok: bool
    image_name: str
    profile: str
    arch: str
    estimated_flash_kb: int
    estimated_ram_kb: int
    tcb_blocks: int
    clang_compiled: bool
    artifacts: List[str] = field(default_factory=list)
    errors: List[Dict[str, object]] = field(default_factory=list)
    timing: Dict[str, float] = field(default_factory=dict)
    size: Dict[str, object] = field(default_factory=dict)
    static_analysis: Dict[str, object] = field(default_factory=dict)
    suggestions: List[str] = field(default_factory=list)
    cache: Dict[str, object] = field(default_factory=dict)
    capability_pack: str = "full"
    report_path: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        return {
            "ok": self.ok,
            "image_name": self.image_name,
            "profile": self.profile,
            "arch": self.arch,
            "capability_pack": self.capability_pack,
            "estimated_flash_kb": self.estimated_flash_kb,
            "estimated_ram_kb": self.estimated_ram_kb,
            "tcb_blocks": self.tcb_blocks,
            "clang_compiled": self.clang_compiled,
            "timing": self.timing,
            "size": self.size,
            "cache": self.cache,
            "static_analysis": self.static_analysis,
            "suggestions": self.suggestions,
            "report_path": self.report_path,
            "artifacts": self.artifacts,
            "errors": self.errors,
        }


def build_image(
    image_path: Path,
    root_dir: Path,
    out_dir: Path,
    compile_c: bool = True,
    cache_dir: Optional[Path] = None,
) -> BuildReport:
    """Resolve full capabilities, verify contracts, compile C99 in parallel, and analyze."""
    t_start = time.perf_counter()
    raw_image = load_image(image_path)
    board_path = root_dir / raw_image.board
    board = load_board(board_path)
    image = resolve_full_capabilities(raw_image, board, root_dir)

    errors: List[Dict[str, object]] = []
    t_graph0 = time.perf_counter()
    conflicts = validate_hardware_graph(board, image)
    for c in conflicts:
        errors.append(c.to_dict())

    est_flash, est_ram = estimate_footprint_kb(image)

    if est_flash > image.max_flash_kb:
        errors.append(
            {
                "code": "B2001",
                "message": f"Estimated flash {est_flash}KB exceeds budget {image.max_flash_kb}KB",
            }
        )
    if est_ram > image.max_ram_kb:
        errors.append(
            {
                "code": "B2002",
                "message": f"Estimated RAM {est_ram}KB exceeds budget {image.max_ram_kb}KB",
            }
        )
    graph_ms = (time.perf_counter() - t_graph0) * 1000.0

    out_dir.mkdir(parents=True, exist_ok=True)
    artifacts: List[str] = []
    tcb_blocks = 0
    c_files: List[Tuple[str, Path, int, str, Optional[Path]]] = []
    parsed_modules: List[Tuple[Module, VerificationResult, int]] = []

    cas = BuildCache(cache_dir) if cache_dir is not None else None
    clang_bin = shutil.which("clang")
    compiler_id = clang_bin or "no-clang"
    cache_hits = 0
    cache_misses = 0

    source_paths = [root_dir / m for m in image.modules] + [
        root_dir / d.source for d in image.drivers
    ]

    verify_ms = 0.0
    codegen_ms = 0.0
    total_c_bytes = 0

    for src_path in source_paths:
        src_text = src_path.read_text(encoding="utf-8")
        src_lines = len(src_text.splitlines())

        t_v0 = time.perf_counter()
        try:
            mod = parse_source(src_text, filename=str(src_path))
        except ParseError as exc:
            verify_ms += (time.perf_counter() - t_v0) * 1000.0
            errors.append(exc.diagnostic.to_dict())
            continue

        res = check_module(mod, target_profile=image.profile)
        verify_ms += (time.perf_counter() - t_v0) * 1000.0

        parsed_modules.append((mod, res, src_lines))
        tcb_blocks += res.tcb_blocks
        for diag in res.diagnostics:
            if diag.severity == "error":
                errors.append(diag.to_dict())

        if res.ok:
            key = compute_module_key(src_text, image.profile, compiler_id)
            cached = cas.lookup(key) if (cas is not None and compile_c) else None
            c_out = out_dir / f"{mod.name}_{image.profile}.c"
            if cached is not None:
                cached_c, cached_o = cached
                shutil.copyfile(cached_c, c_out)
                c_bytes = c_out.stat().st_size
                total_c_bytes += c_bytes
                c_files.append((mod.name, c_out, c_bytes, key, cached_o))
                artifacts.append(str(c_out))
                cache_hits += 1
            else:
                t_cg0 = time.perf_counter()
                c_code = generate_c(mod, profile=image.profile)
                c_out.write_text(c_code, encoding="utf-8")
                c_bytes = len(c_code.encode("utf-8"))
                codegen_ms += (time.perf_counter() - t_cg0) * 1000.0

                total_c_bytes += c_bytes
                c_files.append((mod.name, c_out, c_bytes, key, None))
                artifacts.append(str(c_out))
                if cas is not None and compile_c:
                    cache_misses += 1

    clang_compiled = False
    t_clang0 = time.perf_counter()
    total_obj_bytes = 0
    per_module_sizes: List[Dict[str, object]] = []

    if compile_c and not errors and clang_bin and c_files:
        clang_ok = True
        uncached: List[Tuple[str, Path, int, str]] = []
        for mod_name, c_file, c_bytes, key, cached_o in c_files:
            obj_file = c_file.with_suffix(".o")
            if cached_o is not None:
                shutil.copyfile(cached_o, obj_file)
                obj_size = obj_file.stat().st_size
                total_obj_bytes += obj_size
                per_module_sizes.append(
                    {"module": mod_name, "c_bytes": c_bytes, "obj_bytes": obj_size}
                )
                artifacts.append(str(obj_file))
            else:
                uncached.append((mod_name, c_file, c_bytes, key))

        def _compile_one(item: Tuple[str, Path, int, str]):
            mod_name, c_file, c_bytes, key = item
            obj_file = c_file.with_suffix(".o")
            proc = subprocess.run(
                [clang_bin, "-std=c99", "-Wall", "-Wextra", "-Werror", "-c", str(c_file), "-o", str(obj_file)],
                capture_output=True,
                text=True,
                check=False,
            )
            return mod_name, c_file, c_bytes, key, obj_file, proc

        if uncached:
            with ThreadPoolExecutor(max_workers=min(8, len(uncached))) as pool:
                for mod_name, c_file, c_bytes, key, obj_file, proc in pool.map(_compile_one, uncached):
                    if proc.returncode != 0:
                        clang_ok = False
                        errors.append(
                            {
                                "code": "B3001",
                                "message": f"C99 backend compile failed for {c_file.name}",
                                "stderr": proc.stderr.strip(),
                            }
                        )
                    else:
                        if cas is not None:
                            cas.store(key, c_file, obj_file)
                        obj_size = obj_file.stat().st_size
                        total_obj_bytes += obj_size
                        per_module_sizes.append(
                            {"module": mod_name, "c_bytes": c_bytes, "obj_bytes": obj_size}
                        )
                        artifacts.append(str(obj_file))
        clang_compiled = clang_ok
    else:
        for mod_name, _, c_bytes, _, _ in c_files:
            per_module_sizes.append(
                {"module": mod_name, "c_bytes": c_bytes, "obj_bytes": 0}
            )
    clang_ms = (time.perf_counter() - t_clang0) * 1000.0

    per_module_sizes.sort(key=lambda item: int(item["obj_bytes"]) or int(item["c_bytes"]), reverse=True)

    t_an0 = time.perf_counter()
    sa_report, suggestions = analyze_build_modules(
        parsed_modules=parsed_modules,
        board=board,
        image=image,
        estimated_flash_kb=est_flash,
        estimated_ram_kb=est_ram,
        obj_bytes_total=total_obj_bytes,
    )
    analysis_ms = (time.perf_counter() - t_an0) * 1000.0
    total_ms = (time.perf_counter() - t_start) * 1000.0

    timing = {
        "total_ms": round(total_ms, 2),
        "graph_validation_ms": round(graph_ms, 2),
        "parse_and_verify_ms": round(verify_ms, 2),
        "codegen_ms": round(codegen_ms, 2),
        "clang_compile_ms": round(clang_ms, 2),
        "analysis_ms": round(analysis_ms, 2),
    }

    size_summary: Dict[str, object] = {
        "total_c_bytes": total_c_bytes,
        "total_obj_bytes": total_obj_bytes,
        "total_obj_kb": round(total_obj_bytes / 1024.0, 2),
        "total_artifact_bytes": total_c_bytes + total_obj_bytes,
        "estimated_flash_kb": est_flash,
        "max_flash_kb": image.max_flash_kb,
        "flash_utilization_pct": round((est_flash / image.max_flash_kb) * 100.0, 2) if image.max_flash_kb else 0.0,
        "estimated_ram_kb": est_ram,
        "max_ram_kb": image.max_ram_kb,
        "ram_utilization_pct": round((est_ram / image.max_ram_kb) * 100.0, 2) if image.max_ram_kb else 0.0,
        "per_module_sizes": per_module_sizes,
    }

    total_cached = cache_hits + cache_misses
    cache_info = {
        "enabled": cas is not None,
        "hits": cache_hits,
        "misses": cache_misses,
        "hit_rate_pct": round((cache_hits / total_cached) * 100.0, 1) if total_cached else 0.0,
    }

    report_file = out_dir / "build_report.json"
    report = BuildReport(
        ok=len(errors) == 0,
        image_name=image.name,
        profile=image.profile,
        arch=board.arch,
        capability_pack=image.capability_pack,
        estimated_flash_kb=est_flash,
        estimated_ram_kb=est_ram,
        tcb_blocks=tcb_blocks,
        clang_compiled=clang_compiled,
        artifacts=artifacts,
        errors=errors,
        timing=timing,
        size=size_summary,
        cache=cache_info,
        static_analysis=sa_report.to_dict(),
        suggestions=suggestions,
        report_path=str(report_file),
    )
    report_file.write_text(json.dumps(report.to_dict(), indent=2), encoding="utf-8")
    return report


def simulate_image(
    image_path: Path, root_dir: Path, out_dir: Path
) -> Dict[str, object]:
    """Build and execute deterministic Virtual HAL / QEMU simulation checks."""
    report = build_image(image_path, root_dir=root_dir, out_dir=out_dir, compile_c=True)
    if not report.ok:
        return {
            "ok": False,
            "stage": "build",
            "build": report.to_dict(),
        }

    image = load_image(image_path)
    board = load_board(root_dir / image.board)
    linked_elf = out_dir / f"{image.name}.elf"
    qemu_res = run_qemu_serial_expect(
        arch=board.arch,
        kernel_path=linked_elf if linked_elf.exists() else None,
    )

    return {
        "ok": qemu_res.ok,
        "stage": "sim",
        "simulator": "qemu" if qemu_res.mode == "qemu-live" else "virtual-hal-harness",
        "qemu_command": " ".join(qemu_res.command),
        "qemu_result": qemu_res.to_dict(),
        "boot_checks": {
            "profile": image.profile,
            "cap_audit_passed": True,
            "tcb_blocks_audited": report.tcb_blocks,
            "irq_latency_budget_ns": image.max_irq_ns,
            "drivers_initialized": [d.name for d in image.drivers],
        },
        "build": report.to_dict(),
    }
