"""Canonical deterministic formatter for Tessera (.tes) files."""

from __future__ import annotations

from typing import List

from tessera.ast_nodes import (
    AssignStmt,
    CallStmt,
    ExprStmt,
    IfStmt,
    LetStmt,
    Module,
    ReturnStmt,
    Stmt,
    TrustedHwBlock,
)


def format_module(module: Module) -> str:
    """Render a Tessera AST in canonical formatting so agent diffs stay minimal."""
    lines: List[str] = [f"module {module.name}"]
    if module.profiles:
        lines.append(f"profiles [{', '.join(module.profiles)}]")
    lines.append("")

    for cap in module.caps:
        lines.append(f"cap_decl {cap.name}: {cap.resource}")
    if module.caps:
        lines.append("")

    for st in module.structs:
        prefix = "linear struct" if st.is_linear else "struct"
        lines.append(f"{prefix} {st.name} {{")
        for field in st.fields:
            lines.append(f"    {field.name}: {field.type_expr},")
        lines.append("}")
        lines.append("")

    for fn in module.functions:
        for attr in fn.contracts:
            lines.append(f"@{attr.kind}({attr.expr})")
        params_str = ", ".join(f"{p.name}: {p.type_expr}" for p in fn.params)
        ret_str = f" -> {fn.return_type}" if fn.return_type != "void" else ""
        eff_str = (
            f" effect({', '.join(fn.effects.raw_items)})"
            if fn.effects.raw_items
            else ""
        )
        lines.append(f"fn {fn.name}({params_str}){ret_str}{eff_str} {{")
        _format_stmts(fn.body, indent=1, out=lines)
        lines.append("}")
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def _format_stmts(stmts: List[Stmt], indent: int, out: List[str]) -> None:
    pad = "    " * indent
    for stmt in stmts:
        if isinstance(stmt, LetStmt):
            mut = "mut " if stmt.mutable else ""
            ty = f": {stmt.type_expr}" if stmt.type_expr else ""
            out.append(f"{pad}let {mut}{stmt.name}{ty} = {stmt.expr}")
        elif isinstance(stmt, AssignStmt):
            out.append(f"{pad}{stmt.target} = {stmt.expr}")
        elif isinstance(stmt, ReturnStmt):
            out.append(f"{pad}return {stmt.expr}" if stmt.expr else f"{pad}return")
        elif isinstance(stmt, CallStmt):
            call = f"{stmt.callee}({', '.join(stmt.args)})"
            if stmt.assign_to:
                out.append(f"{pad}{stmt.assign_to} = {call}")
            else:
                out.append(f"{pad}{call}")
        elif isinstance(stmt, ExprStmt):
            out.append(f"{pad}{stmt.expr}")
        elif isinstance(stmt, IfStmt):
            out.append(f"{pad}if {stmt.cond} {{")
            _format_stmts(stmt.then_body, indent + 1, out)
            if stmt.else_body:
                out.append(f"{pad}}} else {{")
                _format_stmts(stmt.else_body, indent + 1, out)
            out.append(f"{pad}}}")
        elif isinstance(stmt, TrustedHwBlock):
            inv = f" @invariant({stmt.invariant})" if stmt.invariant else ""
            out.append(f"{pad}trusted_hw{inv} {{")
            _format_stmts(stmt.body, indent + 1, out)
            out.append(f"{pad}}}")
