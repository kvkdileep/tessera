"""Typed expression checking, linear resource tracking, and static @pre interval checks."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Set, Tuple

from tessera.ast_nodes import (
    AssignStmt,
    CallStmt,
    Diagnostic,
    ExprStmt,
    FixIt,
    FunctionDecl,
    IfStmt,
    LetStmt,
    Module,
    ReturnStmt,
    Span,
    Stmt,
    TrustedHwBlock,
)
from tessera.expr import BinOp, BoolLit, CallExpr, ExprNode, IntLit, UnaryOp, VarRef, parse_expr_str


INT_TYPES: Set[str] = {"u8", "u16", "u32", "u64", "i32", "i64", "usize", "int"}
COMPARISON_OPS: Set[str] = {"==", "!=", "<", "<=", ">", ">="}
LOGIC_OPS: Set[str] = {"&&", "||"}
ARITH_BIT_OPS: Set[str] = {"+", "-", "*", "/", "%", "&", "|", "^", "<<", ">>"}

PRE_BOUND_RE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(<=|>=|<|>|!=|==)\s*(0x[0-9a-fA-F]+|\d+)\s*$")


@dataclass(frozen=True)
class Interval:
    lo: Optional[int] = None
    hi: Optional[int] = None
    not_equal: Optional[int] = None


def _is_int(ty: str) -> bool:
    return ty in INT_TYPES


def _types_compatible(expected: str, actual: str) -> bool:
    if expected == actual or actual == "unknown" or expected == "unknown":
        return True
    if _is_int(expected) and _is_int(actual):
        return True
    return False


def _parse_pre_intervals(fn: FunctionDecl) -> Dict[str, Interval]:
    intervals: Dict[str, Interval] = {}
    for attr in fn.contracts:
        if attr.kind != "pre":
            continue
        m = PRE_BOUND_RE.match(attr.expr)
        if not m:
            continue
        var, op, num_str = m.group(1), m.group(2), m.group(3)
        val = int(num_str, 16) if num_str.lower().startswith("0x") else int(num_str, 10)
        prev = intervals.get(var, Interval())
        lo, hi, neq = prev.lo, prev.hi, prev.not_equal
        if op == "<=":
            hi = val if hi is None else min(hi, val)
        elif op == "<":
            hi = (val - 1) if hi is None else min(hi, val - 1)
        elif op == ">=":
            lo = val if lo is None else max(lo, val)
        elif op == ">":
            lo = (val + 1) if lo is None else max(lo, val + 1)
        elif op == "==":
            lo = val
            hi = val
        elif op == "!=":
            neq = val
        intervals[var] = Interval(lo=lo, hi=hi, not_equal=neq)
    return intervals


def _eval_interval(expr: ExprNode, var_intervals: Dict[str, Interval]) -> Optional[Interval]:
    if isinstance(expr, IntLit):
        return Interval(lo=expr.value, hi=expr.value)
    if isinstance(expr, VarRef):
        return var_intervals.get(expr.name)
    if isinstance(expr, BinOp) and expr.op in ("+", "-"):
        li = _eval_interval(expr.left, var_intervals)
        ri = _eval_interval(expr.right, var_intervals)
        if li and ri and li.lo is not None and li.hi is not None and ri.lo is not None and ri.hi is not None:
            if expr.op == "+":
                return Interval(lo=li.lo + ri.lo, hi=li.hi + ri.hi)
            return Interval(lo=li.lo - ri.hi, hi=li.hi - ri.lo)
    return None


def _interval_violates(arg_iv: Interval, req: Interval) -> Optional[str]:
    if req.hi is not None and arg_iv.lo is not None and arg_iv.lo > req.hi:
        return f"value {arg_iv.lo} exceeds @pre upper bound {req.hi}"
    if req.lo is not None and arg_iv.hi is not None and arg_iv.hi < req.lo:
        return f"value {arg_iv.hi} is below @pre lower bound {req.lo}"
    if req.not_equal is not None and arg_iv.lo is not None and arg_iv.hi is not None:
        if arg_iv.lo == req.not_equal and arg_iv.hi == req.not_equal:
            return f"value {arg_iv.lo} violates @pre (!= {req.not_equal})"
    return None


def _check_expr_type(
    node: ExprNode,
    env: Dict[str, str],
    fn_map: Dict[str, FunctionDecl],
    fn: FunctionDecl,
    span: Span,
    diagnostics: List[Diagnostic],
    caller_intervals: Dict[str, Interval],
) -> str:
    if isinstance(node, IntLit):
        return "int"
    if isinstance(node, BoolLit):
        return "bool"
    if isinstance(node, VarRef):
        if "." in node.name:
            base, fld = node.name.split(".", 1)
            if base in env:
                base_ty = env[base]
                if base_ty.startswith("pool<") and fld in ("capacity", "used"):
                    return "u32"
                return "unknown"
        if node.name not in env:
            diagnostics.append(
                Diagnostic(
                    code="E1010",
                    severity="error",
                    message=f"Undefined identifier '{node.name}' in '{fn.name}'",
                    span=span,
                )
            )
            return "unknown"
        return env[node.name]
    if isinstance(node, UnaryOp):
        inner_ty = _check_expr_type(
            node.operand, env, fn_map, fn, span, diagnostics, caller_intervals
        )
        if node.op == "!" and inner_ty not in ("bool", "unknown"):
            diagnostics.append(
                Diagnostic(
                    code="E1011",
                    severity="error",
                    message=f"Unary '!' expects bool, found '{inner_ty}'",
                    span=span,
                )
            )
            return "bool"
        return inner_ty
    if isinstance(node, BinOp):
        lt = _check_expr_type(node.left, env, fn_map, fn, span, diagnostics, caller_intervals)
        rt = _check_expr_type(node.right, env, fn_map, fn, span, diagnostics, caller_intervals)
        if node.op in LOGIC_OPS:
            if lt not in ("bool", "unknown") or rt not in ("bool", "unknown"):
                diagnostics.append(
                    Diagnostic(
                        code="E1011",
                        severity="error",
                        message=f"Logical operator '{node.op}' requires bool operands, found '{lt}' and '{rt}'",
                        span=span,
                    )
                )
            return "bool"
        if node.op in COMPARISON_OPS:
            if not _types_compatible(lt, rt):
                diagnostics.append(
                    Diagnostic(
                        code="E1011",
                        severity="error",
                        message=f"Cannot compare incompatible types '{lt}' and '{rt}'",
                        span=span,
                    )
                )
            return "bool"
        if node.op in ARITH_BIT_OPS:
            if not (_is_int(lt) or lt == "unknown") or not (_is_int(rt) or rt == "unknown"):
                diagnostics.append(
                    Diagnostic(
                        code="E1011",
                        severity="error",
                        message=f"Arithmetic/bitwise operator '{node.op}' requires integer operands, found '{lt}' and '{rt}'",
                        span=span,
                    )
                )
                return "unknown"
            return rt if lt == "int" else lt
    if isinstance(node, CallExpr):
        return _check_call_expr(node, env, fn_map, fn, span, diagnostics, caller_intervals)
    return "unknown"


def _check_call_expr(
    node: CallExpr,
    env: Dict[str, str],
    fn_map: Dict[str, FunctionDecl],
    fn: FunctionDecl,
    span: Span,
    diagnostics: List[Diagnostic],
    caller_intervals: Dict[str, Interval],
) -> str:
    if node.callee == "consume":
        for a in node.args:
            _check_expr_type(a, env, fn_map, fn, span, diagnostics, caller_intervals)
        return "void"

    if "." in node.callee:
        for a in node.args:
            _check_expr_type(a, env, fn_map, fn, span, diagnostics, caller_intervals)
        if node.callee.endswith(".read_reg"):
            return "u32"
        if node.callee.endswith(".write_reg"):
            return "void"
        return "unknown"

    target = fn_map.get(node.callee)
    if target is None:
        for a in node.args:
            _check_expr_type(a, env, fn_map, fn, span, diagnostics, caller_intervals)
        return "unknown"

    if len(node.args) != len(target.params):
        diagnostics.append(
            Diagnostic(
                code="E1012",
                severity="error",
                message=f"Call to '{target.name}' expects {len(target.params)} argument(s), got {len(node.args)}",
                span=span,
            )
        )

    pre_reqs = _parse_pre_intervals(target)
    for idx, arg_node in enumerate(node.args):
        arg_ty = _check_expr_type(
            arg_node, env, fn_map, fn, span, diagnostics, caller_intervals
        )
        if idx < len(target.params):
            param = target.params[idx]
            if not _types_compatible(param.type_expr, arg_ty):
                diagnostics.append(
                    Diagnostic(
                        code="E1011",
                        severity="error",
                        message=f"Argument '{param.name}' of '{target.name}' expects '{param.type_expr}', got '{arg_ty}'",
                        span=span,
                    )
                )
            req = pre_reqs.get(param.name)
            if req is not None:
                arg_iv = _eval_interval(arg_node, caller_intervals)
                if arg_iv is not None:
                    reason = _interval_violates(arg_iv, req)
                    if reason:
                        fixits: List[FixIt] = []
                        if req.hi is not None and isinstance(arg_node, IntLit):
                            fixits.append(
                                FixIt(
                                    description=f"Clamp literal argument '{param.name}' to <= {req.hi}",
                                    line=span.line,
                                    col=span.col,
                                    end_line=span.end_line,
                                    end_col=span.end_col,
                                    replacement=f"{target.name}({', '.join(str(req.hi) if i == idx else _expr_fallback(a) for i, a in enumerate(node.args))})",
                                )
                            )
                        diagnostics.append(
                            Diagnostic(
                                code="E6001",
                                severity="error",
                                message=f"Compile-time @pre violation calling '{target.name}': {reason}",
                                span=span,
                                fixits=fixits,
                            )
                        )
    return target.return_type


def _expr_fallback(node: ExprNode) -> str:
    if isinstance(node, IntLit):
        return str(node.value)
    if isinstance(node, VarRef):
        return node.name
    return "0"


def check_types_and_linearity(
    module: Module, fn: FunctionDecl, fn_map: Dict[str, FunctionDecl], diagnostics: List[Diagnostic]
) -> None:
    """Run typed expression checks, @pre interval checks, and linear resource tracking."""
    linear_structs: Set[str] = {s.name for s in module.structs if s.is_linear}
    env: Dict[str, str] = {}
    live_linear: Set[str] = set()
    consumed_linear: Set[str] = set()

    for p in fn.params:
        env[p.name] = p.type_expr
        if p.type_expr in linear_structs:
            live_linear.add(p.name)

    caller_intervals = _parse_pre_intervals(fn)

    _walk_stmts(
        stmts=fn.body,
        env=env,
        fn=fn,
        fn_map=fn_map,
        linear_structs=linear_structs,
        live_linear=live_linear,
        consumed_linear=consumed_linear,
        caller_intervals=caller_intervals,
        diagnostics=diagnostics,
        is_top_level=True,
    )

    # Check if any linear resource was left unconsumed at end of function
    for leaked in sorted(live_linear):
        diagnostics.append(
            Diagnostic(
                code="E5001",
                severity="error",
                message=f"Linear resource '{leaked}' in '{fn.name}' is never consumed or transferred",
                span=fn.span,
                hint=f"Call `consume({leaked})` or pass '{leaked}' to a consuming function before returning.",
                fixits=[
                    FixIt(
                        description=f"Consume linear resource '{leaked}' before function exit",
                        line=fn.span.end_line,
                        col=1,
                        end_line=fn.span.end_line,
                        end_col=1,
                        replacement=f"    consume({leaked})\n",
                    )
                ],
            )
        )


def _consume_linear_refs(
    expr_str: str,
    live_linear: Set[str],
    consumed_linear: Set[str],
    span: Span,
    fn_name: str,
    diagnostics: List[Diagnostic],
    is_transfer: bool,
) -> None:
    try:
        node = parse_expr_str(expr_str)
    except ValueError:
        return

    def _visit(n: ExprNode, transferring: bool) -> None:
        if isinstance(n, VarRef):
            if n.name in consumed_linear:
                diagnostics.append(
                    Diagnostic(
                        code="E5002",
                        severity="error",
                        message=f"Use-after-consume of linear resource '{n.name}' in '{fn_name}'",
                        span=span,
                    )
                )
            elif transferring and n.name in live_linear:
                live_linear.remove(n.name)
                consumed_linear.add(n.name)
        elif isinstance(n, CallExpr):
            child_transfer = n.callee == "consume" or not ("." in n.callee)
            for arg in n.args:
                _visit(arg, transferring=child_transfer)
        elif isinstance(n, UnaryOp):
            _visit(n.operand, transferring=False)
        elif isinstance(n, BinOp):
            _visit(n.left, transferring=False)
            _visit(n.right, transferring=False)

    _visit(node, transferring=is_transfer)


def _walk_stmts(
    stmts: List[Stmt],
    env: Dict[str, str],
    fn: FunctionDecl,
    fn_map: Dict[str, FunctionDecl],
    linear_structs: Set[str],
    live_linear: Set[str],
    consumed_linear: Set[str],
    caller_intervals: Dict[str, Interval],
    diagnostics: List[Diagnostic],
    is_top_level: bool = False,
) -> bool:
    """Walk statements; returns True if block definitely returned."""
    returned = False
    for stmt in stmts:
        if isinstance(stmt, LetStmt):
            try:
                expr_node = parse_expr_str(stmt.expr)
                inferred = _check_expr_type(
                    expr_node, env, fn_map, fn, stmt.span, diagnostics, caller_intervals
                )
            except ValueError:
                inferred = "unknown"

            declared = stmt.type_expr or inferred
            if stmt.type_expr and not _types_compatible(stmt.type_expr, inferred):
                diagnostics.append(
                    Diagnostic(
                        code="E1011",
                        severity="error",
                        message=f"Type mismatch in `let {stmt.name}: {stmt.type_expr}`: expression has type '{inferred}'",
                        span=stmt.span,
                    )
                )
            _consume_linear_refs(
                stmt.expr, live_linear, consumed_linear, stmt.span, fn.name, diagnostics, is_transfer=False
            )
            env[stmt.name] = declared
            if declared in linear_structs:
                live_linear.add(stmt.name)

        elif isinstance(stmt, AssignStmt):
            try:
                expr_node = parse_expr_str(stmt.expr)
                inferred = _check_expr_type(
                    expr_node, env, fn_map, fn, stmt.span, diagnostics, caller_intervals
                )
                target_ty = env.get(stmt.target, "unknown")
                if not _types_compatible(target_ty, inferred):
                    diagnostics.append(
                        Diagnostic(
                            code="E1011",
                            severity="error",
                            message=f"Cannot assign '{inferred}' to '{stmt.target}' of type '{target_ty}'",
                            span=stmt.span,
                        )
                    )
            except ValueError:
                pass
            _consume_linear_refs(
                stmt.expr, live_linear, consumed_linear, stmt.span, fn.name, diagnostics, is_transfer=False
            )

        elif isinstance(stmt, CallStmt):
            call_text = f"{stmt.callee}({', '.join(stmt.args)})"
            try:
                call_node = parse_expr_str(call_text)
                ret_ty = _check_expr_type(
                    call_node, env, fn_map, fn, stmt.span, diagnostics, caller_intervals
                )
                if stmt.assign_to:
                    target_ty = env.get(stmt.assign_to, "unknown")
                    if not _types_compatible(target_ty, ret_ty):
                        diagnostics.append(
                            Diagnostic(
                                code="E1011",
                                severity="error",
                                message=f"Cannot assign call result '{ret_ty}' to '{stmt.assign_to}' of type '{target_ty}'",
                                span=stmt.span,
                            )
                        )
            except ValueError:
                pass
            _consume_linear_refs(
                call_text, live_linear, consumed_linear, stmt.span, fn.name, diagnostics, is_transfer=True
            )

        elif isinstance(stmt, ExprStmt):
            try:
                expr_node = parse_expr_str(stmt.expr)
                _check_expr_type(
                    expr_node, env, fn_map, fn, stmt.span, diagnostics, caller_intervals
                )
            except ValueError:
                pass
            _consume_linear_refs(
                stmt.expr, live_linear, consumed_linear, stmt.span, fn.name, diagnostics, is_transfer=False
            )

        elif isinstance(stmt, ReturnStmt):
            returned = True
            if stmt.expr is not None:
                try:
                    expr_node = parse_expr_str(stmt.expr)
                    ret_ty = _check_expr_type(
                        expr_node, env, fn_map, fn, stmt.span, diagnostics, caller_intervals
                    )
                    if not _types_compatible(fn.return_type, ret_ty):
                        diagnostics.append(
                            Diagnostic(
                                code="E1011",
                                severity="error",
                                message=f"Return type mismatch in '{fn.name}': expected '{fn.return_type}', got '{ret_ty}'",
                                span=stmt.span,
                            )
                        )
                except ValueError:
                    pass
                _consume_linear_refs(
                    stmt.expr, live_linear, consumed_linear, stmt.span, fn.name, diagnostics, is_transfer=True
                )
            for leaked in sorted(live_linear):
                diagnostics.append(
                    Diagnostic(
                        code="E5001",
                        severity="error",
                        message=f"Linear resource '{leaked}' leaked on return from '{fn.name}'",
                        span=stmt.span,
                        hint=f"Call `consume({leaked})` before returning.",
                    )
                )
                live_linear.discard(leaked)

        elif isinstance(stmt, IfStmt):
            try:
                cond_node = parse_expr_str(stmt.cond)
                cond_ty = _check_expr_type(
                    cond_node, env, fn_map, fn, stmt.span, diagnostics, caller_intervals
                )
                if cond_ty not in ("bool", "unknown"):
                    diagnostics.append(
                        Diagnostic(
                            code="E1011",
                            severity="error",
                            message=f"`if` condition must be `bool`, found '{cond_ty}'",
                            span=stmt.span,
                        )
                    )
            except ValueError:
                pass

            then_live = set(live_linear)
            then_cons = set(consumed_linear)
            then_ret = _walk_stmts(
                stmt.then_body,
                dict(env),
                fn,
                fn_map,
                linear_structs,
                then_live,
                then_cons,
                caller_intervals,
                diagnostics,
            )

            else_live = set(live_linear)
            else_cons = set(consumed_linear)
            else_ret = False
            if stmt.else_body:
                else_ret = _walk_stmts(
                    stmt.else_body,
                    dict(env),
                    fn,
                    fn_map,
                    linear_structs,
                    else_live,
                    else_cons,
                    caller_intervals,
                    diagnostics,
                )

            # Reconcile linear state across branches
            if then_ret and not else_ret:
                live_linear.clear()
                live_linear.update(else_live)
                consumed_linear.update(else_cons)
            elif else_ret and not then_ret:
                live_linear.clear()
                live_linear.update(then_live)
                consumed_linear.update(then_cons)
            elif not (then_ret and else_ret):
                if then_live != else_live:
                    diff = sorted(then_live ^ else_live)
                    diagnostics.append(
                        Diagnostic(
                            code="E5003",
                            severity="error",
                            message=f"Inconsistent linear resource consumption across if/else branches for {diff}",
                            span=stmt.span,
                        )
                    )
                live_linear.clear()
                live_linear.update(then_live & else_live)
                consumed_linear.update(then_cons | else_cons)
            else:
                live_linear.clear()
                consumed_linear.update(then_cons | else_cons)

        elif isinstance(stmt, TrustedHwBlock):
            _walk_stmts(
                stmt.body,
                env,
                fn,
                fn_map,
                linear_structs,
                live_linear,
                consumed_linear,
                caller_intervals,
                diagnostics,
            )

    return returned
