"""Static capability, effect, WCET, and TCB verifier for Tessera."""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Set, Tuple

from tessera.ast_nodes import (
    CallStmt,
    Diagnostic,
    FixIt,
    FunctionDecl,
    IfStmt,
    LetStmt,
    Module,
    Stmt,
    TrustedHwBlock,
)
from tessera.static_types import check_types_and_linearity
from tessera.smt_check import SmtCheckResult, verify_prove_contracts


VALID_PROFILES: Set[str] = {"bare", "rtos", "mobile", "laptop", "server"}
CALL_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_\.]*)\s*\(([^()]*)\)")


class VerificationResult:
    def __init__(
        self,
        diagnostics: List[Diagnostic],
        tcb_blocks: int,
        declared_caps: List[str],
        functions_checked: int,
        smt_results: Optional[List[SmtCheckResult]] = None,
    ) -> None:
        self.diagnostics = diagnostics
        self.tcb_blocks = tcb_blocks
        self.declared_caps = declared_caps
        self.functions_checked = functions_checked
        self.smt_results = smt_results or []

    @property
    def ok(self) -> bool:
        return not any(d.severity == "error" for d in self.diagnostics)

    def to_dict(self) -> Dict[str, object]:
        return {
            "ok": self.ok,
            "functions_checked": self.functions_checked,
            "tcb_blocks": self.tcb_blocks,
            "declared_caps": self.declared_caps,
            "smt_proofs": [s.to_dict() for s in self.smt_results],
            "diagnostics": [d.to_dict() for d in self.diagnostics],
        }


def check_module(
    module: Module, target_profile: Optional[str] = None
) -> VerificationResult:
    """Verify effects, WCET budgets, capability boundaries, and trusted_hw invariants."""
    diagnostics: List[Diagnostic] = []

    for prof in module.profiles:
        if prof not in VALID_PROFILES:
            diagnostics.append(
                Diagnostic(
                    code="E1001",
                    severity="error",
                    message=f"Unknown profile '{prof}'; expected one of {sorted(VALID_PROFILES)}",
                    span=module.span,
                )
            )

    if target_profile and target_profile not in module.profiles:
        diagnostics.append(
            Diagnostic(
                code="E1002",
                severity="error",
                message=f"Module '{module.name}' does not support target profile '{target_profile}'",
                span=module.span,
                hint=f"Supported profiles: {module.profiles}",
            )
        )

    fn_map: Dict[str, FunctionDecl] = {fn.name: fn for fn in module.functions}
    module_caps: Set[str] = {c.resource for c in module.caps}
    tcb_blocks = 0
    smt_results: List[SmtCheckResult] = []

    for fn in module.functions:
        fn_caps: Set[str] = set()
        for param in fn.params:
            if param.is_cap and param.cap_resource:
                fn_caps.add(param.name)
                if module_caps and param.cap_resource not in module_caps:
                    diagnostics.append(
                        Diagnostic(
                            code="E2001",
                            severity="error",
                            message=f"Capability '{param.cap_resource}' in '{fn.name}' is not declared in module cap_decl manifest",
                            span=param.span,
                            hint="Declare the capability at module scope with `cap_decl`",
                            fixits=[
                                FixIt(
                                    description=f"Declare capability '{param.cap_resource}' at module top",
                                    line=module.span.line + 1,
                                    col=1,
                                    end_line=module.span.line + 1,
                                    end_col=1,
                                    replacement=f"cap_decl {param.name}_cap: {param.cap_resource}\n",
                                )
                            ],
                        )
                    )

        if target_profile in ("bare", "rtos") and fn.effects.allocates:
            diagnostics.append(
                Diagnostic(
                    code="E3001",
                    severity="error",
                    message=f"Function '{fn.name}' declares `allocates`, which is forbidden under '{target_profile}' profile",
                    span=fn.effect_span or fn.span,
                )
            )

        tcb_count_fn = _check_stmts(
            fn=fn,
            stmts=fn.body,
            fn_map=fn_map,
            fn_caps=fn_caps,
            diagnostics=diagnostics,
            caller_wcet=fn.effects.wcet_cycles,
        )
        tcb_blocks += tcb_count_fn
        check_types_and_linearity(module, fn, fn_map, diagnostics)
        smt_results.extend(verify_prove_contracts(fn, diagnostics))

    return VerificationResult(
        diagnostics=diagnostics,
        tcb_blocks=tcb_blocks,
        declared_caps=sorted(module_caps),
        functions_checked=len(module.functions),
        smt_results=smt_results,
    )


def _extract_calls(stmts: List[Stmt]) -> List[Tuple[Stmt, str, List[str]]]:
    calls: List[Tuple[Stmt, str, List[str]]] = []
    for stmt in stmts:
        if isinstance(stmt, CallStmt):
            calls.append((stmt, stmt.callee, stmt.args))
        elif isinstance(stmt, LetStmt):
            for match in CALL_RE.finditer(stmt.expr):
                args = [a.strip() for a in match.group(2).split(",") if a.strip()]
                calls.append((stmt, match.group(1), args))
        elif isinstance(stmt, IfStmt):
            calls.extend(_extract_calls(stmt.then_body))
            calls.extend(_extract_calls(stmt.else_body))
        elif isinstance(stmt, TrustedHwBlock):
            calls.extend(_extract_calls(stmt.body))
    return calls


def _check_stmts(
    fn: FunctionDecl,
    stmts: List[Stmt],
    fn_map: Dict[str, FunctionDecl],
    fn_caps: Set[str],
    diagnostics: List[Diagnostic],
    caller_wcet: Optional[int],
) -> int:
    tcb_blocks = 0
    for stmt in stmts:
        if isinstance(stmt, TrustedHwBlock):
            tcb_blocks += 1
            if not stmt.invariant:
                diagnostics.append(
                    Diagnostic(
                        code="E4001",
                        severity="error",
                        message=f"`trusted_hw` block in '{fn.name}' must carry an `@invariant(...)` contract",
                        span=stmt.span,
                        hint="Every unsafe hardware block requires an explicit safety invariant for TCB auditing.",
                        fixits=[
                            FixIt(
                                description="Add required @invariant contract to trusted_hw block",
                                line=stmt.span.line,
                                col=stmt.span.col + len("trusted_hw"),
                                end_line=stmt.span.line,
                                end_col=stmt.span.col + len("trusted_hw"),
                                replacement=" @invariant(valid_hw_state)",
                            )
                        ],
                    )
                )
            tcb_blocks += _check_stmts(
                fn, stmt.body, fn_map, fn_caps, diagnostics, caller_wcet
            )
        elif isinstance(stmt, IfStmt):
            tcb_blocks += _check_stmts(
                fn, stmt.then_body, fn_map, fn_caps, diagnostics, caller_wcet
            )
            tcb_blocks += _check_stmts(
                fn, stmt.else_body, fn_map, fn_caps, diagnostics, caller_wcet
            )

    callee_wcet_sum = 0
    for stmt, callee, args in _extract_calls(stmts):
        if "." in callee:
            recv = callee.split(".", 1)[0]
            if recv not in fn_caps and recv != "self":
                diagnostics.append(
                    Diagnostic(
                        code="E2002",
                        severity="error",
                        message=f"Ambient hardware/object access '{callee}' in '{fn.name}' without capability parameter '{recv}'",
                        span=stmt.span,
                        hint=f"Pass `{recv}: cap<...>` explicitly into '{fn.name}'",
                    )
                )
            continue

        target = fn_map.get(callee)
        if target is None:
            continue

        if (fn.effects.no_alloc or fn.effects.irq_safe) and target.effects.allocates:
            fixits: List[FixIt] = []
            if target.effect_span:
                fixits.append(
                    FixIt(
                        description=f"Replace 'allocates' with 'no_alloc' on '{target.name}' or remove call",
                        line=target.effect_span.line,
                        col=target.effect_span.col,
                        end_line=target.effect_span.end_line,
                        end_col=target.effect_span.end_col,
                        replacement="effect(no_alloc)",
                    )
                )
            diagnostics.append(
                Diagnostic(
                    code="E3002",
                    severity="error",
                    message=f"Effect violation: '{fn.name}' (irq_safe/no_alloc) cannot call allocating function '{target.name}'",
                    span=stmt.span,
                    hint="Use a static pool/region instead of dynamic allocation inside real-time or no_alloc paths.",
                    fixits=fixits,
                )
            )

        if fn.effects.irq_safe and not target.effects.irq_safe:
            fixits = []
            if target.effect_span is None:
                fixits.append(
                    FixIt(
                        description=f"Mark '{target.name}' as effect(irq_safe, no_alloc)",
                        line=target.span.line,
                        col=target.span.end_col,
                        end_line=target.span.line,
                        end_col=target.span.end_col,
                        replacement=" effect(irq_safe, no_alloc)",
                    )
                )
            diagnostics.append(
                Diagnostic(
                    code="E3003",
                    severity="error",
                    message=f"Effect violation: irq_safe '{fn.name}' cannot call non-irq_safe '{target.name}'",
                    span=stmt.span,
                    fixits=fixits,
                )
            )

        if fn.effects.no_panic and target.effects.can_panic:
            diagnostics.append(
                Diagnostic(
                    code="E3004",
                    severity="error",
                    message=f"Effect violation: no_panic '{fn.name}' cannot call '{target.name}' which declares `can_panic`",
                    span=stmt.span,
                )
            )

        for idx, param in enumerate(target.params):
            if param.is_cap and idx < len(args):
                passed = args[idx]
                if passed not in fn_caps:
                    diagnostics.append(
                        Diagnostic(
                            code="E2003",
                            severity="error",
                            message=f"Missing capability '{passed}' passed to '{target.name}' inside '{fn.name}'",
                            span=stmt.span,
                        )
                    )

        if target.effects.wcet_cycles is not None:
            callee_wcet_sum += target.effects.wcet_cycles

    if caller_wcet is not None and callee_wcet_sum > caller_wcet:
        diagnostics.append(
            Diagnostic(
                code="E3005",
                severity="error",
                message=f"WCET budget exceeded in '{fn.name}': callee sum {callee_wcet_sum} cycles > declared bound {caller_wcet}",
                span=fn.effect_span or fn.span,
                fixits=(
                    [
                        FixIt(
                            description=f"Raise WCET bound of '{fn.name}' to {callee_wcet_sum + 50}",
                            line=fn.effect_span.line,
                            col=fn.effect_span.col,
                            end_line=fn.effect_span.end_line,
                            end_col=fn.effect_span.end_col,
                            replacement=f"effect(irq_safe, no_alloc, wcet <= {callee_wcet_sum + 50})",
                        )
                    ]
                    if fn.effect_span
                    else []
                ),
            )
        )

    return tcb_blocks
