"""Typed expression AST and recursive-descent parser for Tessera expressions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Optional, Tuple


@dataclass(frozen=True)
class ExprNode:
    pass


@dataclass(frozen=True)
class IntLit(ExprNode):
    value: int


@dataclass(frozen=True)
class BoolLit(ExprNode):
    value: bool


@dataclass(frozen=True)
class VarRef(ExprNode):
    name: str


@dataclass(frozen=True)
class UnaryOp(ExprNode):
    op: str
    operand: ExprNode


@dataclass(frozen=True)
class BinOp(ExprNode):
    op: str
    left: ExprNode
    right: ExprNode


@dataclass(frozen=True)
class CallExpr(ExprNode):
    callee: str
    args: List[ExprNode]


_PRECEDENCE = {
    "||": 1,
    "&&": 2,
    "|": 3,
    "^": 4,
    "&": 5,
    "==": 6,
    "!=": 6,
    "<": 7,
    "<=": 7,
    ">": 7,
    ">=": 7,
    "<<": 8,
    ">>": 8,
    "+": 9,
    "-": 9,
    "*": 10,
    "/": 10,
    "%": 10,
}


def _lex_expr(text: str) -> List[Tuple[str, str]]:
    tokens: List[Tuple[str, str]] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch.isspace():
            i += 1
            continue
        two = text[i : i + 2]
        if two in ("==", "!=", "<=", ">=", "&&", "||", "<<", ">>"):
            tokens.append(("OP", two))
            i += 2
            continue
        if ch in "()+-*/%&|^<>!~,":
            tokens.append(("SYM", ch))
            i += 1
            continue
        if ch.isdigit():
            start = i
            if two.lower() == "0x":
                i += 2
                while i < n and text[i] in "0123456789abcdefABCDEF_":
                    i += 1
            else:
                while i < n and (text[i].isdigit() or text[i] == "_"):
                    i += 1
            tokens.append(("NUM", text[start:i]))
            continue
        if ch.isalpha() or ch == "_":
            start = i
            while i < n and (text[i].isalnum() or text[i] in ("_", ".")):
                i += 1
            word = text[start:i]
            if word in ("true", "false"):
                tokens.append(("BOOL", word))
            else:
                tokens.append(("IDENT", word))
            continue
        raise ValueError(f"Unexpected character '{ch}' in expression '{text}'")
    return tokens


class _ExprParser:
    def __init__(self, tokens: List[Tuple[str, str]]) -> None:
        self.tokens = tokens
        self.pos = 0

    def peek(self) -> Optional[Tuple[str, str]]:
        return self.tokens[self.pos] if self.pos < len(self.tokens) else None

    def next(self) -> Tuple[str, str]:
        tok = self.tokens[self.pos]
        self.pos += 1
        return tok

    def parse(self, min_prec: int = 1) -> ExprNode:
        left = self.parse_unary()
        while True:
            tok = self.peek()
            if tok is None:
                break
            op = tok[1]
            prec = _PRECEDENCE.get(op)
            if prec is None or prec < min_prec:
                break
            self.next()
            right = self.parse(prec + 1)
            left = BinOp(op=op, left=left, right=right)
        return left

    def parse_unary(self) -> ExprNode:
        tok = self.peek()
        if tok is not None and tok[1] in ("!", "-", "~"):
            self.next()
            return UnaryOp(op=tok[1], operand=self.parse_unary())
        return self.parse_primary()

    def parse_primary(self) -> ExprNode:
        tok = self.peek()
        if tok is None:
            raise ValueError("Unexpected end of expression")
        kind, val = tok
        if kind == "NUM":
            self.next()
            clean = val.replace("_", "")
            return IntLit(int(clean, 16) if clean.lower().startswith("0x") else int(clean, 10))
        if kind == "BOOL":
            self.next()
            return BoolLit(val == "true")
        if kind == "SYM" and val == "(":
            self.next()
            inner = self.parse(1)
            closing = self.peek()
            if closing is None or closing[1] != ")":
                raise ValueError("Expected ')' in expression")
            self.next()
            return inner
        if kind == "IDENT":
            self.next()
            nxt = self.peek()
            if nxt is not None and nxt == ("SYM", "("):
                self.next()
                args: List[ExprNode] = []
                while True:
                    cur = self.peek()
                    if cur is not None and cur == ("SYM", ")"):
                        self.next()
                        break
                    args.append(self.parse(1))
                    cur = self.peek()
                    if cur is not None and cur == ("SYM", ","):
                        self.next()
                        continue
                    if cur is not None and cur == ("SYM", ")"):
                        self.next()
                        break
                    raise ValueError("Expected ',' or ')' in call arguments")
                return CallExpr(callee=val, args=args)
            return VarRef(name=val)
        raise ValueError(f"Unexpected token '{val}' in expression")


def parse_expr_str(text: str) -> ExprNode:
    """Parse a Tessera expression string into a typed ExprNode AST."""
    tokens = _lex_expr(text)
    if not tokens:
        raise ValueError("Empty expression")
    parser = _ExprParser(tokens)
    node = parser.parse(1)
    if parser.peek() is not None:
        raise ValueError(f"Trailing tokens in expression: '{text}'")
    return node
