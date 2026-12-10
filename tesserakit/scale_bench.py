"""Linux-scale driver scaffolding and cold-vs-incremental CAS build benchmark."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Dict, List

from tessera.checker import check_module
from tessera.formatter import format_module
from tessera.parser import parse_source
from tesserakit.builder import build_image


def scaffold_driver(
    name: str,
    mmio_region: str,
    profiles: List[str] | None = None,
) -> str:
    """Generate a canonical capability-scoped Tessera driver template."""
    prof_list = profiles or ["bare", "rtos", "mobile", "laptop", "server"]
    mod_name = name.replace("-", "_")
    raw = f"""module {mod_name}
profiles [{', '.join(prof_list)}]

cap_decl dev_mmio: MMIO({mmio_region})

struct {mod_name.title().replace('_', '')}State {{
    ready: bool,
    tx_count: u32,
}}

@pre(reg_offset <= 4092)
fn {mod_name}_read_status(dev: cap<MMIO({mmio_region})>, reg_offset: u32) -> u32 effect(irq_safe, no_alloc, no_panic, wcet <= 120) {{
    return dev.read_reg(reg_offset)
}}

@pre(value <= 65535)
fn {mod_name}_write_cmd(dev: cap<MMIO({mmio_region})>, value: u32) -> u32 effect(no_alloc, no_panic, wcet <= 160) {{
    dev.write_reg(0x04, value)
    return 1
}}
"""
    mod = parse_source(raw, filename=f"{mod_name}.tes")
    res = check_module(mod)
    if not res.ok:
        raise ValueError(f"Generated driver failed check: {res.diagnostics}")
    return format_module(mod)


def run_scale_benchmark(
    root_dir: Path, num_drivers: int = 40, compile_c: bool = True
) -> Dict[str, object]:
    """Benchmark O(changed) incremental CAS rebuilds across N capability-isolated drivers."""
    with tempfile.TemporaryDirectory() as tmp:
        ws = Path(tmp)
        (ws / "boards").mkdir()
        (ws / "drivers").mkdir()
        (ws / "images").mkdir()
        cas_dir = ws / ".cas"

        mmio_regions: Dict[str, Dict[str, str]] = {}
        irqs: Dict[str, int] = {}
        driver_entries: List[Dict[str, object]] = []

        for idx in range(num_drivers):
            reg = f"dev{idx}"
            irq_name = f"irq{idx}"
            mmio_regions[reg] = {"base": f"0x{0x40000000 + idx * 0x1000:08x}", "size": "0x1000"}
            irqs[irq_name] = 10 + idx
            src_rel = f"drivers/drv_{idx:03d}.tes"
            (ws / src_rel).write_text(
                scaffold_driver(f"drv_{idx:03d}", reg, profiles=["rtos"]),
                encoding="utf-8",
            )
            driver_entries.append(
                {
                    "name": f"drv-{idx:03d}",
                    "source": src_rel,
                    "caps": [f'MMIO("{reg}")', f'IRQ("{irq_name}")'],
                    "estimated_flash_kb": 4,
                    "estimated_ram_kb": 1,
                }
            )

        (ws / "boards" / "scale_board.json").write_text(
            json.dumps(
                {
                    "name": "scale_board",
                    "arch": "riscv32",
                    "flash_kb": 16384,
                    "ram_kb": 4096,
                    "mmio_regions": mmio_regions,
                    "irqs": irqs,
                },
                indent=2,
            ),
            encoding="utf-8",
        )
        img_path = ws / "images" / "scale_rtos.image.json"
        img_path.write_text(
            json.dumps(
                {
                    "name": "scale-rtos",
                    "profile": "rtos",
                    "board": "boards/scale_board.json",
                    "budgets": {
                        "max_flash_kb": num_drivers * 8 + 64,
                        "max_ram_kb": num_drivers * 4 + 32,
                        "max_irq_ns": 1000,
                    },
                    "modules": [],
                    "drivers": driver_entries,
                },
                indent=2,
            ),
            encoding="utf-8",
        )

        # 1. Cold build
        cold_rep = build_image(
            img_path, root_dir=ws, out_dir=ws / "out_cold", compile_c=compile_c, cache_dir=cas_dir
        )

        # 2. Mutate exactly 1 driver out of N and run warm incremental build
        drv0 = ws / "drivers" / "drv_000.tes"
        drv0.write_text(drv0.read_text(encoding="utf-8") + "\n// incremental edit\n", encoding="utf-8")
        warm_rep = build_image(
            img_path, root_dir=ws, out_dir=ws / "out_warm", compile_c=compile_c, cache_dir=cas_dir
        )

        cold_ms = float(cold_rep.timing.get("total_ms", 0.0))
        warm_ms = float(warm_rep.timing.get("total_ms", 0.0))
        speedup = round(cold_ms / warm_ms, 2) if warm_ms > 0 else 0.0

        # 3. Verify all real workspace images parse & validate cleanly
        real_images = sorted((root_dir / "images").glob("*.image.json"))
        matrix_ok = 0
        for rimg in real_images:
            rrep = build_image(
                rimg,
                root_dir=root_dir,
                out_dir=ws / "matrix" / rimg.stem,
                compile_c=False,
            )
            if rrep.ok:
                matrix_ok += 1

        return {
            "ok": cold_rep.ok and warm_rep.ok and (matrix_ok == len(real_images)),
            "num_synthetic_drivers": num_drivers,
            "cold_build_ms": cold_ms,
            "incremental_1_changed_ms": warm_ms,
            "incremental_speedup_x": speedup,
            "cold_cache": cold_rep.cache,
            "warm_cache": warm_rep.cache,
            "real_image_matrix_verified": f"{matrix_ok}/{len(real_images)}",
        }
