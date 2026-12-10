"""Human- and agent-readable end-of-build report formatter for TesseraKit."""

from __future__ import annotations

from typing import TYPE_CHECKING, List

if TYPE_CHECKING:
    from tesserakit.builder import BuildReport


def format_build_report(report: "BuildReport") -> str:
    """Render a structured end-of-build report with timing, size, static analysis, and suggestions."""
    status = "PASS" if report.ok else "FAIL"
    timing = report.timing
    size = report.size
    sa = report.static_analysis

    lines: List[str] = [
        "",
        "========================================================================",
        f"  TesseraKit Build Report  [{status}]  {report.image_name} ({report.profile}/{report.arch}, pack={report.capability_pack})",
        "========================================================================",
        f"  1. Build Time : {timing.get('total_ms', 0.0):.2f} ms total "
        f"(graph={timing.get('graph_validation_ms', 0.0):.2f}ms, "
        f"verify={timing.get('parse_and_verify_ms', 0.0):.2f}ms, "
        f"codegen={timing.get('codegen_ms', 0.0):.2f}ms, "
        f"clang={timing.get('clang_compile_ms', 0.0):.2f}ms)",
        f"  2. Build Size : compiled_obj={size.get('total_obj_bytes', 0)} B "
        f"({size.get('total_obj_kb', 0.0):.2f} KB), "
        f"generated_c={size.get('total_c_bytes', 0)} B",
        f"     Budgets    : Flash {report.estimated_flash_kb}/{size.get('max_flash_kb', 0)} KB "
        f"({size.get('flash_utilization_pct', 0.0):.1f}%) | "
        f"RAM {report.estimated_ram_kb}/{size.get('max_ram_kb', 0)} KB "
        f"({size.get('ram_utilization_pct', 0.0):.1f}%)",
    ]
    if report.cache.get("enabled"):
        lines.append(
            f"     CAS Cache  : hits={report.cache.get('hits', 0)}, "
            f"misses={report.cache.get('misses', 0)} "
            f"({report.cache.get('hit_rate_pct', 0.0):.1f}% hit rate)"
        )
    lines.extend([
        "  3. Static Code Analysis:",
        f"     Grade / Score : {sa.get('grade', 'N/A')} ({sa.get('quality_score', 0)}/100) | "
        f"Modules={sa.get('modules_analyzed', 0)}, Functions={sa.get('total_functions', 0)}, "
        f"LoC={sa.get('total_source_lines', 0)}",
        f"     Safety & WCET : no_alloc={sa.get('no_alloc_functions', 0)}/{sa.get('total_functions', 0)}, "
        f"no_panic={sa.get('no_panic_functions', 0)}/{sa.get('total_functions', 0)}, "
        f"irq_safe={sa.get('irq_safe_functions', 0)}/{sa.get('total_functions', 0)}, "
        f"@pre/@post={sa.get('contract_annotated_functions', 0)}/{sa.get('total_functions', 0)}, "
        f"max_wcet={sa.get('max_declared_wcet_cycles', 0)} cycles",
        f"     TCB & Caps    : trusted_hw_blocks={report.tcb_blocks}, "
        f"IRQs={sa.get('board_irq_utilization', '0/0')}, "
        f"MMIO={sa.get('board_mmio_utilization', '0/0')}, "
        f"findings={len(sa.get('findings', []))}",
    ])

    mod_sizes = size.get("per_module_sizes", [])
    if mod_sizes:
        top = ", ".join(f"{m['module']}={m['obj_bytes']}B" for m in mod_sizes[:5])
        lines.append(f"     Largest Objs  : {top}")

    if report.suggestions:
        lines.append("  4. Suggestions & Improvements:")
        for idx, s in enumerate(report.suggestions, start=1):
            lines.append(f"     {idx}. {s}")

    if report.errors:
        lines.append("  Errors:")
        for err in report.errors:
            lines.append(f"     - [{err.get('code', 'ERR')}] {err.get('message', '')}")

    if report.report_path:
        lines.append(f"  Report JSON : {report.report_path}")
    lines.append("========================================================================")
    return "\n".join(lines)
