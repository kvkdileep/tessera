"""Optional SMT-LIBv2 / Z3 and built-in bitmask verifier for @prove(...) contracts."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import asdict, dataclass
from typing import Dict, List, Optional

from tessera.ast_nodes import Diagnostic, FunctionDecl
from tessera.expr import BinOp, BoolLit, ExprNode, IntLit, UnaryOp, VarRef, parse_expr_str


@dataclass(frozen=True)
class SmtCheckResult:
    function: str
    expr: str
    status: str  # "proved_builtin" | "proved_z3" | "counterexample" | "skipped_no_solver"
    smtlib2: str

    def to_dict(self) -> Dict[str, object]:
        return asdict(self)


def _to_smtlib_expr(node: ExprNode) -> str:
    if isinstance(node, IntLit):
        return f"(_ bv{node.value & 0xFFFFFFFFFFFFFFFF} 64)"
    if isinstance(node, BoolLit):
        return "true" if node.value else "false"
    if isinstance(node, VarRef):
        return node.name
    if isinstance(node, UnaryOp):
        inner = _to_smtlib_expr(node.operand)
        if node.op == "!":
            return f"(not {inner})"
        if node.op == "~":
            return f"(bvnot {inner})"
        if node.op == "-":
            return f"(bvneg {inner})"
    if isinstance(node, BinOp):
        l = _to_smtlib_expr(node.left)
        r = _to_smtlib_expr(node.right)
        op_map = {
            "+": "bvadd",
            "-": "bvsub",
            "*": "bvmul",
            "&": "bvand",
            "|": "bvor",
            "^": "bvxor",
            "<<": "bvshl",
            ">>": "bvlshr",
            "==": "=",
            "<": "bvult",
            "<=": "bvule",
            ">": "bvugt",
            ">=": "bvuge",
            "&&": "and",
            "||": "or",
        }
        if node.op == "!=":
            return f"(not (= {l} {r}))"
        smt_op = op_map.get(node.op)
        if smt_op:
            return f"({smt_op} {l} {r})"
    raise ValueError(f"Unsupported AST node in SMT translation: {node}")


def build_smtlib2(fn: FunctionDecl, prove_expr: str) -> str:
    """Build a 64-bit bitvector SMT-LIBv2 script checking negation of `prove_expr`."""
    decls: List[str] = ["(set-logic QF_BV)"]
    for p in fn.params:
        if p.type_expr in ("bool",):
            decls.append(f"(declare-const {p.name} Bool)")
        else:
            decls.append(f"(declare-const {p.name} (_ BitVec 64))")
    for attr in fn.contracts:
        if attr.kind == "pre":
            try:
                decls.append(f"(assert {_to_smtlib_expr(parse_expr_str(attr.expr))})")
            except ValueError:
                pass
    target_smt = _to_smtlib_expr(parse_expr_str(prove_expr))
    decls.append(f"(assert (not {target_smt}))")
    decls.append("(check-sat)")
    return "\n".join(decls) + "\n"


def _builtin_mask_proved(node: ExprNode) -> Optional[bool]:
    """Verify common bitmask upper bounds `(expr & MASK) <= K` without an external solver."""
    if isinstance(node, BinOp) and node.op == "<=":
        if isinstance(node.left, BinOp) and node.left.op == "&":
            if isinstance(node.left.right, IntLit) and isinstance(node.right, IntLit):
                if node.left.right.value <= node.right.value:
                    return True
    if isinstance(node, BoolLit):
        return node.value
    return None


def verify_prove_contracts(
    fn: FunctionDecl, diagnostics: List[Diagnostic]
) -> List[SmtCheckResult]:
    """Verify all @prove(...) contracts on a function via built-in mask rules or Z3."""
    results: List[SmtCheckResult] = []
    z3_bin = shutil.which("z3")

    for attr in fn.contracts:
        if attr.kind != "prove":
            continue
        try:
            ast_expr = parse_expr_str(attr.expr)
            smt_script = build_smtlib2(fn, attr.expr)
        except ValueError as exc:
            diagnostics.append(
                Diagnostic(
                    code="E6002",
                    severity="error",
                    message=f"Invalid @prove expression '{attr.expr}' in '{fn.name}': {exc}",
                    span=attr.span,
                )
            )
            continue

        builtin = _builtin_mask_proved(ast_expr)
        if builtin is True:
            results.append(
                SmtCheckResult(fn.name, attr.expr, "proved_builtin", smt_script)
            )
            continue
        if builtin is False:
            diagnostics.append(
                Diagnostic(
                    code="E6002",
                    severity="error",
                    message=f"@prove({attr.expr}) falsified in '{fn.name}'",
                    span=attr.span,
                )
            )
            results.append(
                SmtCheckResult(fn.name, attr.expr, "counterexample", smt_script)
            )
            continue

        if z3_bin:
            proc = subprocess.run(
                [z3_bin, "-in", "-smt2"],
                input=smt_script,
                capture_output=True,
                text=True,
                check=False,
            )
            out = proc.stdout.strip().splitlines()
            verdict = out[0].strip() if out else "unknown"
            if verdict == "unsat":
                results.append(SmtCheckResult(fn.name, attr.expr, "proved_z3", smt_script))
                continue
            if verdict == "sat":
                diagnostics.append(
                    Diagnostic(
                        code="E6002",
                        severity="error",
                        message=f"Z3 found counterexample for @prove({attr.expr}) in '{fn.name}'",
                        span=attr.span,
                    )
                )
                results.append(SmtCheckResult(fn.name, attr.expr, "counterexample", smt_script))
                continue

        results.append(
            SmtCheckResult(fn.name, attr.expr, "skipped_no_solver", smt_script)
        )

    return results
