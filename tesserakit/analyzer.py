"""Static code analysis and actionable improvement engine for TesseraKit builds."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Dict, List, Set

from tessera.ast_nodes import IfStmt, Module, Stmt, TrustedHwBlock
from tessera.checker import VerificationResult
from tesserakit.manifest import BoardSpec, ImageSpec


@dataclass(frozen=True)
class StaticFinding:
    code: str
    severity: str  # "info" | "warning"
    module: str
    function: str
    message: str

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


@dataclass
class StaticAnalysisReport:
    modules_analyzed: int
    total_functions: int
    total_structs: int
    total_source_lines: int
    irq_safe_functions: int
    no_alloc_functions: int
    no_panic_functions: int
    contract_annotated_functions: int
    wcet_bounded_functions: int
    max_declared_wcet_cycles: int
    total_declared_wcet_cycles: int
    tcb_blocks: List[Dict[str, str]] = field(default_factory=list)
    capabilities_used: List[str] = field(default_factory=list)
    board_irq_utilization: str = "0/0"
    board_mmio_utilization: str = "0/0"
    findings: List[StaticFinding] = field(default_factory=list)
    quality_score: int = 100
    grade: str = "A"

    def to_dict(self) -> Dict[str, object]:
        return {
            "modules_analyzed": self.modules_analyzed,
            "total_functions": self.total_functions,
            "total_structs": self.total_structs,
            "total_source_lines": self.total_source_lines,
            "irq_safe_functions": self.irq_safe_functions,
            "no_alloc_functions": self.no_alloc_functions,
            "no_panic_functions": self.no_panic_functions,
            "contract_annotated_functions": self.contract_annotated_functions,
            "wcet_bounded_functions": self.wcet_bounded_functions,
            "max_declared_wcet_cycles": self.max_declared_wcet_cycles,
            "total_declared_wcet_cycles": self.total_declared_wcet_cycles,
            "tcb_blocks": self.tcb_blocks,
            "capabilities_used": self.capabilities_used,
            "board_irq_utilization": self.board_irq_utilization,
            "board_mmio_utilization": self.board_mmio_utilization,
            "findings": [f.to_dict() for f in self.findings],
            "quality_score": self.quality_score,
            "grade": self.grade,
        }


def _walk_trusted_blocks(stmts: List[Stmt]) -> List[TrustedHwBlock]:
    found: List[TrustedHwBlock] = []
    for st in stmts:
        if isinstance(st, TrustedHwBlock):
            found.append(st)
            found.extend(_walk_trusted_blocks(st.body))
        elif isinstance(st, IfStmt):
            found.extend(_walk_trusted_blocks(st.then_body))
            found.extend(_walk_trusted_blocks(st.else_body))
    return found


def analyze_build_modules(
    parsed_modules: List[tuple[Module, VerificationResult, int]],
    board: BoardSpec,
    image: ImageSpec,
    estimated_flash_kb: int,
    estimated_ram_kb: int,
    obj_bytes_total: int,
) -> tuple[StaticAnalysisReport, List[str]]:
    """Run static code analysis across all modules and synthesize build suggestions."""
    total_functions = 0
    total_structs = 0
    total_lines = 0
    irq_safe_fns = 0
    no_alloc_fns = 0
    no_panic_fns = 0
    contract_fns = 0
    wcet_fns = 0
    max_wcet = 0
    total_wcet = 0
    tcb_details: List[Dict[str, str]] = []
    caps_used: Set[str] = set()
    findings: List[StaticFinding] = []

    for mod, res, src_lines in parsed_modules:
        total_lines += src_lines
        total_structs += len(mod.structs)
        caps_used.update(res.declared_caps)

        for fn in mod.functions:
            total_functions += 1
            if fn.effects.irq_safe:
                irq_safe_fns += 1
            if fn.effects.no_alloc:
                no_alloc_fns += 1
            if fn.effects.no_panic:
                no_panic_fns += 1
            if fn.contracts:
                contract_fns += 1
            if fn.effects.wcet_cycles is not None:
                wcet_fns += 1
                total_wcet += fn.effects.wcet_cycles
                if fn.effects.wcet_cycles > max_wcet:
                    max_wcet = fn.effects.wcet_cycles

            if not fn.contracts and fn.params:
                findings.append(
                    StaticFinding(
                        code="SA001",
                        severity="info",
                        module=mod.name,
                        function=fn.name,
                        message=f"'{fn.name}' takes parameters without a @pre(...) contract.",
                    )
                )
            if fn.effects.wcet_cycles is None:
                findings.append(
                    StaticFinding(
                        code="SA002",
                        severity="warning" if image.profile in ("bare", "rtos") else "info",
                        module=mod.name,
                        function=fn.name,
                        message=f"'{fn.name}' has no explicit `wcet <= N` timing bound.",
                    )
                )
            if not fn.effects.no_panic and image.profile in ("bare", "rtos"):
                findings.append(
                    StaticFinding(
                        code="SA003",
                        severity="warning",
                        module=mod.name,
                        function=fn.name,
                        message=f"'{fn.name}' does not declare `no_panic` under '{image.profile}' profile.",
                    )
                )

            for blk in _walk_trusted_blocks(fn.body):
                tcb_details.append(
                    {
                        "module": mod.name,
                        "function": fn.name,
                        "invariant": blk.invariant or "MISSING",
                        "statements": str(len(blk.body)),
                    }
                )
                if len(blk.body) > 5:
                    findings.append(
                        StaticFinding(
                            code="SA005",
                            severity="warning",
                            module=mod.name,
                            function=fn.name,
                            message=f"`trusted_hw` block in '{fn.name}' has {len(blk.body)} statements; keep TCB blocks minimal.",
                        )
                    )

    claimed_irqs = sum(
        1 for d in image.drivers for c in d.caps if c.startswith("IRQ(")
    )
    claimed_mmio = sum(
        1 for d in image.drivers for c in d.caps if c.startswith("MMIO(")
    )

    score = 100
    warnings = sum(1 for f in findings if f.severity == "warning")
    score -= warnings * 5
    if total_functions > 0:
        no_alloc_ratio = no_alloc_fns / total_functions
        contract_ratio = contract_fns / total_functions
        if no_alloc_ratio < 1.0:
            score -= int((1.0 - no_alloc_ratio) * 15)
        if contract_ratio < 0.5:
            score -= int((0.5 - contract_ratio) * 10)
    score = max(0, min(100, score))
    grade = "A+" if score >= 95 else ("A" if score >= 88 else ("B" if score >= 75 else "C"))

    report = StaticAnalysisReport(
        modules_analyzed=len(parsed_modules),
        total_functions=total_functions,
        total_structs=total_structs,
        total_source_lines=total_lines,
        irq_safe_functions=irq_safe_fns,
        no_alloc_functions=no_alloc_fns,
        no_panic_functions=no_panic_fns,
        contract_annotated_functions=contract_fns,
        wcet_bounded_functions=wcet_fns,
        max_declared_wcet_cycles=max_wcet,
        total_declared_wcet_cycles=total_wcet,
        tcb_blocks=tcb_details,
        capabilities_used=sorted(caps_used),
        board_irq_utilization=f"{claimed_irqs}/{len(board.irqs)}",
        board_mmio_utilization=f"{claimed_mmio}/{len(board.mmio_regions)}",
        findings=findings,
        quality_score=score,
        grade=grade,
    )

    suggestions = _synthesize_suggestions(
        report=report,
        board=board,
        image=image,
        estimated_flash_kb=estimated_flash_kb,
        estimated_ram_kb=estimated_ram_kb,
        obj_bytes_total=obj_bytes_total,
    )
    return report, suggestions


def _synthesize_suggestions(
    report: StaticAnalysisReport,
    board: BoardSpec,
    image: ImageSpec,
    estimated_flash_kb: int,
    estimated_ram_kb: int,
    obj_bytes_total: int,
) -> List[str]:
    suggestions: List[str] = []

    missing_pre = [f for f in report.findings if f.code == "SA001"]
    if missing_pre:
        sample = ", ".join(f"{f.module}::{f.function}" for f in missing_pre[:3])
        suggestions.append(
            f"Add `@pre(...)` bounds to {len(missing_pre)} parameterized function(s) (e.g. {sample}) to strengthen static verification."
        )

    missing_wcet = [f for f in report.findings if f.code == "SA002"]
    if missing_wcet:
        suggestions.append(
            f"Annotate {len(missing_wcet)} function(s) with explicit `wcet <= N` bounds for deterministic timing audits."
        )

    flash_pct = (estimated_flash_kb / image.max_flash_kb) * 100 if image.max_flash_kb else 0.0
    ram_pct = (estimated_ram_kb / image.max_ram_kb) * 100 if image.max_ram_kb else 0.0
    if flash_pct < 20.0 and image.max_flash_kb > 64:
        recommended_cap = max(32, estimated_flash_kb * 2)
        suggestions.append(
            f"Flash budget usage is only {flash_pct:.1f}% ({estimated_flash_kb}/{image.max_flash_kb} KB); tighten `max_flash_kb` toward ~{recommended_cap} KB to catch binary bloat early."
        )
    elif flash_pct > 80.0:
        suggestions.append(
            f"Flash usage is high ({flash_pct:.1f}%). Consider stripping unused drivers or compiling with `-Os`."
        )

    if ram_pct > 80.0:
        suggestions.append(
            f"RAM usage is at {ram_pct:.1f}% ({estimated_ram_kb}/{image.max_ram_kb} KB); shrink static ring buffers or driver pools."
        )

    if report.tcb_blocks:
        mods = sorted({b["module"] for b in report.tcb_blocks})
        suggestions.append(
            f"Audit {len(report.tcb_blocks)} `trusted_hw` TCB block(s) in {', '.join(mods)}; consider wrapping repeating register sequences into safe HAL helpers."
        )

    if "rpi" in board.name:
        suggestions.append(
            f"Board '{board.name}' supports flashable SD packaging: run `python3 tessera_cli.py flash-rpi images/{image.name.replace('tessera-', '')}_os.image.json` to generate `.img`/`.img.xz`."
        )
    elif obj_bytes_total > 0 and not suggestions:
        suggestions.append("Build meets all static analysis, capability, and budget targets cleanly.")

    if not suggestions:
        suggestions.append("All static checks, capability boundaries, and resource budgets are optimal.")

    return suggestions
