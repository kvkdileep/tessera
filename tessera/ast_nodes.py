"""Typed AST, diagnostic, and machine-applicable fixit definitions for Tessera."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional


@dataclass(frozen=True)
class Span:
    file: str
    line: int
    col: int
    end_line: int
    end_col: int


@dataclass(frozen=True)
class FixIt:
    description: str
    line: int
    col: int
    end_line: int
    end_col: int
    replacement: str

    def to_dict(self) -> Dict[str, object]:
        return {
            "description": self.description,
            "line": self.line,
            "col": self.col,
            "end_line": self.end_line,
            "end_col": self.end_col,
            "replacement": self.replacement,
        }


@dataclass(frozen=True)
class Diagnostic:
    code: str
    severity: str  # "error" | "warning"
    message: str
    span: Span
    fixits: List[FixIt] = field(default_factory=list)
    hint: Optional[str] = None

    def to_dict(self) -> Dict[str, object]:
        return {
            "code": self.code,
            "severity": self.severity,
            "message": self.message,
            "file": self.span.file,
            "line": self.span.line,
            "col": self.span.col,
            "end_line": self.span.end_line,
            "end_col": self.span.end_col,
            "hint": self.hint,
            "fixits": [f.to_dict() for f in self.fixits],
        }


@dataclass(frozen=True)
class Param:
    name: str
    type_expr: str
    is_cap: bool
    cap_resource: Optional[str]
    span: Span


@dataclass(frozen=True)
class EffectSpec:
    irq_safe: bool = False
    no_alloc: bool = False
    no_panic: bool = False
    allocates: bool = False
    can_panic: bool = False
    wcet_cycles: Optional[int] = None
    raw_items: List[str] = field(default_factory=list)


@dataclass
class Stmt:
    span: Span


@dataclass
class LetStmt(Stmt):
    name: str
    mutable: bool
    type_expr: Optional[str]
    expr: str


@dataclass
class AssignStmt(Stmt):
    target: str
    expr: str


@dataclass
class ReturnStmt(Stmt):
    expr: Optional[str]


@dataclass
class ExprStmt(Stmt):
    expr: str


@dataclass
class CallStmt(Stmt):
    callee: str
    args: List[str]
    assign_to: Optional[str] = None


@dataclass
class IfStmt(Stmt):
    cond: str
    then_body: List[Stmt]
    else_body: List[Stmt]


@dataclass
class TrustedHwBlock(Stmt):
    invariant: Optional[str]
    body: List[Stmt]


@dataclass
class ContractAttr:
    kind: str  # "pre" | "post" | "invariant"
    expr: str
    span: Span


@dataclass
class FunctionDecl:
    name: str
    params: List[Param]
    return_type: str
    effects: EffectSpec
    contracts: List[ContractAttr]
    body: List[Stmt]
    span: Span
    effect_span: Optional[Span] = None


@dataclass
class StructField:
    name: str
    type_expr: str
    span: Span


@dataclass
class StructDecl:
    name: str
    fields: List[StructField]
    span: Span
    is_linear: bool = False


@dataclass
class CapDecl:
    name: str
    resource: str
    span: Span


@dataclass
class Module:
    name: str
    profiles: List[str]
    caps: List[CapDecl]
    structs: List[StructDecl]
    functions: List[FunctionDecl]
    span: Span
