"""Recursive-descent parser for Tessera (.tes) modules."""

from __future__ import annotations

from typing import List, Optional, Set, Tuple

from tessera.ast_nodes import (
    AssignStmt,
    CallStmt,
    CapDecl,
    ContractAttr,
    Diagnostic,
    EffectSpec,
    ExprStmt,
    FunctionDecl,
    IfStmt,
    LetStmt,
    Module,
    Param,
    ReturnStmt,
    Span,
    Stmt,
    StructDecl,
    StructField,
    TrustedHwBlock,
)
from tessera.lexer import LexerError, Token, tokenize


class ParseError(Exception):
    def __init__(self, diagnostic: Diagnostic) -> None:
        super().__init__(diagnostic.message)
        self.diagnostic = diagnostic


class _Parser:
    def __init__(self, tokens: List[Token], filename: str) -> None:
        self.tokens = tokens
        self.filename = filename
        self.pos = 0

    def cur(self) -> Token:
        return self.tokens[self.pos]

    def skip_newlines(self) -> None:
        while self.cur().kind == "NEWLINE":
            self.pos += 1

    def expect(self, kind: str, value: Optional[str] = None) -> Token:
        tok = self.cur()
        if tok.kind != kind or (value is not None and tok.value != value):
            expected = value if value is not None else kind
            raise ParseError(
                Diagnostic(
                    code="E0001",
                    severity="error",
                    message=f"Expected {expected}, found '{tok.value or tok.kind}'",
                    span=tok.span,
                )
            )
        self.pos += 1
        return tok

    def match(self, kind: str, value: Optional[str] = None) -> Optional[Token]:
        tok = self.cur()
        if tok.kind == kind and (value is None or tok.value == value):
            self.pos += 1
            return tok
        return None

    def parse_module(self) -> Module:
        self.skip_newlines()
        mod_tok = self.expect("KEYWORD", "module")
        name_tok = self.expect("IDENT")
        self.skip_newlines()

        profiles: List[str] = ["bare", "rtos", "mobile", "laptop"]
        if self.cur().kind == "KEYWORD" and self.cur().value == "profiles":
            profiles = self.parse_profiles()
            self.skip_newlines()

        caps: List[CapDecl] = []
        structs: List[StructDecl] = []
        functions: List[FunctionDecl] = []

        while self.cur().kind != "EOF":
            self.skip_newlines()
            if self.cur().kind == "EOF":
                break
            if self.cur().kind == "KEYWORD" and self.cur().value == "cap_decl":
                caps.append(self.parse_cap_decl())
            elif self.cur().kind == "KEYWORD" and self.cur().value in ("struct", "linear"):
                structs.append(self.parse_struct())
            elif self.cur().kind in ("KEYWORD", "ATTR") and (
                self.cur().value == "fn" or self.cur().kind == "ATTR"
            ):
                functions.append(self.parse_function())
            else:
                tok = self.cur()
                raise ParseError(
                    Diagnostic(
                        code="E0002",
                        severity="error",
                        message=f"Unexpected top-level token '{tok.value}'",
                        span=tok.span,
                    )
                )
            self.skip_newlines()

        end_span = self.cur().span
        return Module(
            name=name_tok.value,
            profiles=profiles,
            caps=caps,
            structs=structs,
            functions=functions,
            span=Span(
                self.filename,
                mod_tok.span.line,
                mod_tok.span.col,
                end_span.end_line,
                end_span.end_col,
            ),
        )

    def parse_profiles(self) -> List[str]:
        self.expect("KEYWORD", "profiles")
        self.expect("SYMBOL", "[")
        items: List[str] = []
        while not (self.cur().kind == "SYMBOL" and self.cur().value == "]"):
            tok = self.expect("IDENT")
            items.append(tok.value)
            if not self.match("SYMBOL", ","):
                break
        self.expect("SYMBOL", "]")
        return items

    def parse_cap_decl(self) -> CapDecl:
        start = self.expect("KEYWORD", "cap_decl")
        name_tok = self.expect("IDENT")
        self.expect("SYMBOL", ":")
        resource, end_span = self.read_type_until({"\n", "EOF"})
        return CapDecl(
            name=name_tok.value,
            resource=resource,
            span=Span(
                self.filename,
                start.span.line,
                start.span.col,
                end_span.end_line,
                end_span.end_col,
            ),
        )

    def parse_struct(self) -> StructDecl:
        linear_tok = self.match("KEYWORD", "linear")
        struct_tok = self.expect("KEYWORD", "struct")
        start = linear_tok or struct_tok
        name_tok = self.expect("IDENT")
        self.skip_newlines()
        self.expect("SYMBOL", "{")
        fields: List[StructField] = []
        while True:
            self.skip_newlines()
            if self.cur().kind == "SYMBOL" and self.cur().value == "}":
                end_tok = self.expect("SYMBOL", "}")
                break
            fname = self.expect("IDENT")
            self.expect("SYMBOL", ":")
            ftype, end_span = self.read_type_until({",", "}", "\n"})
            self.match("SYMBOL", ",")
            fields.append(
                StructField(
                    name=fname.value,
                    type_expr=ftype,
                    span=Span(
                        self.filename,
                        fname.span.line,
                        fname.span.col,
                        end_span.end_line,
                        end_span.end_col,
                    ),
                )
            )
        return StructDecl(
            name=name_tok.value,
            fields=fields,
            span=Span(
                self.filename,
                start.span.line,
                start.span.col,
                end_tok.span.end_line,
                end_tok.span.end_col,
            ),
            is_linear=linear_tok is not None,
        )

    def parse_function(self) -> FunctionDecl:
        contracts: List[ContractAttr] = []
        while self.cur().kind == "ATTR":
            contracts.append(self.parse_contract_attr())
            self.skip_newlines()

        fn_tok = self.expect("KEYWORD", "fn")
        name_tok = self.expect("IDENT")
        self.expect("SYMBOL", "(")
        params: List[Param] = []
        while not (self.cur().kind == "SYMBOL" and self.cur().value == ")"):
            p_name = self.expect("IDENT")
            self.expect("SYMBOL", ":")
            p_type, p_end = self.read_type_until({",", ")"})
            is_cap = p_type.startswith("cap<") and p_type.endswith(">")
            cap_res = p_type[4:-1].strip() if is_cap else None
            params.append(
                Param(
                    name=p_name.value,
                    type_expr=p_type,
                    is_cap=is_cap,
                    cap_resource=cap_res,
                    span=Span(
                        self.filename,
                        p_name.span.line,
                        p_name.span.col,
                        p_end.end_line,
                        p_end.end_col,
                    ),
                )
            )
            if not self.match("SYMBOL", ","):
                break
        self.expect("SYMBOL", ")")

        return_type = "void"
        if self.match("SYMBOL", "->"):
            return_type, _ = self.read_type_until({"effect", "{", "\n"})

        self.skip_newlines()
        effects = EffectSpec()
        effect_span: Optional[Span] = None
        if self.cur().kind == "KEYWORD" and self.cur().value == "effect":
            effects, effect_span = self.parse_effect_spec()
            self.skip_newlines()

        body, end_span = self.parse_block()
        return FunctionDecl(
            name=name_tok.value,
            params=params,
            return_type=return_type,
            effects=effects,
            contracts=contracts,
            body=body,
            span=Span(
                self.filename,
                fn_tok.span.line,
                fn_tok.span.col,
                end_span.end_line,
                end_span.end_col,
            ),
            effect_span=effect_span,
        )

    def parse_contract_attr(self) -> ContractAttr:
        attr_tok = self.expect("ATTR")
        kind = attr_tok.value[1:]
        self.expect("SYMBOL", "(")
        expr, end_span = self.read_balanced_expr(")")
        self.expect("SYMBOL", ")")
        return ContractAttr(
            kind=kind,
            expr=expr,
            span=Span(
                self.filename,
                attr_tok.span.line,
                attr_tok.span.col,
                end_span.end_line,
                end_span.end_col,
            ),
        )

    def parse_effect_spec(self) -> Tuple[EffectSpec, Span]:
        start = self.expect("KEYWORD", "effect")
        self.expect("SYMBOL", "(")
        raw_items: List[str] = []
        irq_safe = False
        no_alloc = False
        no_panic = False
        allocates = False
        can_panic = False
        wcet_cycles: Optional[int] = None

        while not (self.cur().kind == "SYMBOL" and self.cur().value == ")"):
            item, _ = self.read_balanced_expr(",", stop_at_close_paren=True)
            item = item.strip()
            if item:
                raw_items.append(item)
                if item == "irq_safe":
                    irq_safe = True
                elif item == "no_alloc":
                    no_alloc = True
                elif item == "no_panic":
                    no_panic = True
                elif item == "allocates":
                    allocates = True
                elif item == "can_panic":
                    can_panic = True
                elif item.startswith("wcet"):
                    parts = item.split("<=")
                    if len(parts) == 2 and parts[1].strip().isdigit():
                        wcet_cycles = int(parts[1].strip())
            if not self.match("SYMBOL", ","):
                break
        end_tok = self.expect("SYMBOL", ")")
        return (
            EffectSpec(
                irq_safe=irq_safe,
                no_alloc=no_alloc,
                no_panic=no_panic,
                allocates=allocates,
                can_panic=can_panic,
                wcet_cycles=wcet_cycles,
                raw_items=raw_items,
            ),
            Span(
                self.filename,
                start.span.line,
                start.span.col,
                end_tok.span.end_line,
                end_tok.span.end_col,
            ),
        )

    def parse_block(self) -> Tuple[List[Stmt], Span]:
        self.expect("SYMBOL", "{")
        stmts: List[Stmt] = []
        while True:
            self.skip_newlines()
            if self.cur().kind == "SYMBOL" and self.cur().value == "}":
                end_tok = self.expect("SYMBOL", "}")
                return stmts, end_tok.span
            if self.cur().kind == "EOF":
                tok = self.cur()
                raise ParseError(
                    Diagnostic(
                        code="E0003",
                        severity="error",
                        message="Expected '}' before end of file",
                        span=tok.span,
                    )
                )
            stmts.append(self.parse_stmt())

    def parse_stmt(self) -> Stmt:
        tok = self.cur()
        if tok.kind == "KEYWORD" and tok.value == "let":
            return self.parse_let()
        if tok.kind == "KEYWORD" and tok.value == "return":
            return self.parse_return()
        if tok.kind == "KEYWORD" and tok.value == "if":
            return self.parse_if()
        if tok.kind == "KEYWORD" and tok.value == "trusted_hw":
            return self.parse_trusted_hw()

        line_tokens, end_span = self.read_expr_tokens_until({"\n", "}"})
        if not line_tokens:
            raise ParseError(
                Diagnostic(
                    code="E0004",
                    severity="error",
                    message=f"Unexpected token '{tok.value}'",
                    span=tok.span,
                )
            )
        span = Span(
            self.filename,
            line_tokens[0].span.line,
            line_tokens[0].span.col,
            end_span.end_line,
            end_span.end_col,
        )

        eq_idx = self._find_top_level_symbol(line_tokens, "=")
        if eq_idx is not None:
            target = self._join_tokens(line_tokens[:eq_idx])
            rhs_tokens = line_tokens[eq_idx + 1 :]
            call = self._maybe_parse_call(rhs_tokens, span, assign_to=target)
            if call is not None:
                return call
            return AssignStmt(span=span, target=target, expr=self._join_tokens(rhs_tokens))

        call = self._maybe_parse_call(line_tokens, span)
        if call is not None:
            return call
        return ExprStmt(span=span, expr=self._join_tokens(line_tokens))

    def parse_let(self) -> Stmt:
        start = self.expect("KEYWORD", "let")
        mutable = self.match("KEYWORD", "mut") is not None
        name_tok = self.expect("IDENT")
        type_expr: Optional[str] = None
        if self.match("SYMBOL", ":"):
            type_expr, _ = self.read_type_until({"="})
        self.expect("SYMBOL", "=")
        rhs_tokens, end_span = self.read_expr_tokens_until({"\n", "}"})
        span = Span(
            self.filename,
            start.span.line,
            start.span.col,
            end_span.end_line,
            end_span.end_col,
        )
        return LetStmt(
            span=span,
            name=name_tok.value,
            mutable=mutable,
            type_expr=type_expr,
            expr=self._join_tokens(rhs_tokens),
        )

    def parse_return(self) -> ReturnStmt:
        start = self.expect("KEYWORD", "return")
        if self.cur().kind in ("NEWLINE", "EOF") or (
            self.cur().kind == "SYMBOL" and self.cur().value == "}"
        ):
            return ReturnStmt(span=start.span, expr=None)
        tokens, end_span = self.read_expr_tokens_until({"\n", "}"})
        return ReturnStmt(
            span=Span(
                self.filename,
                start.span.line,
                start.span.col,
                end_span.end_line,
                end_span.end_col,
            ),
            expr=self._join_tokens(tokens),
        )

    def parse_if(self) -> IfStmt:
        start = self.expect("KEYWORD", "if")
        cond_tokens, _ = self.read_expr_tokens_until({"{"})
        then_body, end_span = self.parse_block()
        else_body: List[Stmt] = []
        self.skip_newlines()
        if self.match("KEYWORD", "else"):
            self.skip_newlines()
            else_body, end_span = self.parse_block()
        return IfStmt(
            span=Span(
                self.filename,
                start.span.line,
                start.span.col,
                end_span.end_line,
                end_span.end_col,
            ),
            cond=self._join_tokens(cond_tokens),
            then_body=then_body,
            else_body=else_body,
        )

    def parse_trusted_hw(self) -> TrustedHwBlock:
        start = self.expect("KEYWORD", "trusted_hw")
        self.skip_newlines()
        invariant: Optional[str] = None
        if self.cur().kind == "ATTR" and self.cur().value == "@invariant":
            attr = self.parse_contract_attr()
            invariant = attr.expr
            self.skip_newlines()
        body, end_span = self.parse_block()
        return TrustedHwBlock(
            span=Span(
                self.filename,
                start.span.line,
                start.span.col,
                end_span.end_line,
                end_span.end_col,
            ),
            invariant=invariant,
            body=body,
        )

    def read_type_until(self, stop_values: Set[str]) -> Tuple[str, Span]:
        tokens: List[Token] = []
        angle_depth = 0
        paren_depth = 0
        bracket_depth = 0
        while self.cur().kind != "EOF":
            tok = self.cur()
            if angle_depth == 0 and paren_depth == 0 and bracket_depth == 0:
                if tok.kind == "NEWLINE" and "\n" in stop_values:
                    break
                if tok.value in stop_values:
                    break
            if tok.value == "<":
                angle_depth += 1
            elif tok.value == ">" and angle_depth > 0:
                angle_depth -= 1
            elif tok.value == "(":
                paren_depth += 1
            elif tok.value == ")" and paren_depth > 0:
                paren_depth -= 1
            elif tok.value == "[":
                bracket_depth += 1
            elif tok.value == "]" and bracket_depth > 0:
                bracket_depth -= 1
            tokens.append(tok)
            self.pos += 1

        if not tokens:
            tok = self.cur()
            raise ParseError(
                Diagnostic(
                    code="E0005",
                    severity="error",
                    message="Expected type expression",
                    span=tok.span,
                )
            )
        return self._join_tokens(tokens, tight=True), tokens[-1].span

    def read_balanced_expr(
        self, stop_sym: str, stop_at_close_paren: bool = False
    ) -> Tuple[str, Span]:
        tokens: List[Token] = []
        depth = 0
        while self.cur().kind != "EOF":
            tok = self.cur()
            if depth == 0:
                if tok.kind == "SYMBOL" and tok.value == stop_sym:
                    break
                if stop_at_close_paren and tok.kind == "SYMBOL" and tok.value == ")":
                    break
            if tok.kind == "SYMBOL" and tok.value in ("(", "[", "<"):
                depth += 1
            elif tok.kind == "SYMBOL" and tok.value in (")", "]", ">") and depth > 0:
                depth -= 1
            tokens.append(tok)
            self.pos += 1
        end_span = tokens[-1].span if tokens else self.cur().span
        return self._join_tokens(tokens), end_span

    def read_expr_tokens_until(self, stop_values: Set[str]) -> Tuple[List[Token], Span]:
        tokens: List[Token] = []
        paren = 0
        while self.cur().kind != "EOF":
            tok = self.cur()
            if paren == 0:
                if tok.kind == "NEWLINE" and "\n" in stop_values:
                    break
                if tok.value in stop_values:
                    break
            if tok.kind == "SYMBOL" and tok.value == "(":
                paren += 1
            elif tok.kind == "SYMBOL" and tok.value == ")" and paren > 0:
                paren -= 1
            tokens.append(tok)
            self.pos += 1
        end_span = tokens[-1].span if tokens else self.cur().span
        return tokens, end_span

    def _find_top_level_symbol(self, tokens: List[Token], sym: str) -> Optional[int]:
        depth = 0
        for idx, tok in enumerate(tokens):
            if tok.value in ("(", "["):
                depth += 1
            elif tok.value in (")", "]") and depth > 0:
                depth -= 1
            elif depth == 0 and tok.kind == "SYMBOL" and tok.value == sym:
                return idx
        return None

    def _maybe_parse_call(
        self, tokens: List[Token], span: Span, assign_to: Optional[str] = None
    ) -> Optional[CallStmt]:
        if len(tokens) < 3:
            return None
        paren_idx = None
        for idx, t in enumerate(tokens):
            if t.kind == "SYMBOL" and t.value == "(":
                paren_idx = idx
                break
        if paren_idx is None or paren_idx == 0:
            return None
        if not (tokens[-1].kind == "SYMBOL" and tokens[-1].value == ")"):
            return None
        callee_tokens = tokens[:paren_idx]
        if not all(
            t.kind == "IDENT" or (t.kind == "SYMBOL" and t.value == ".")
            for t in callee_tokens
        ):
            return None
        callee = "".join(t.value for t in callee_tokens)
        args = self._split_args(tokens[paren_idx + 1 : -1])
        return CallStmt(span=span, callee=callee, args=args, assign_to=assign_to)

    def _split_args(self, tokens: List[Token]) -> List[str]:
        if not tokens:
            return []
        args: List[str] = []
        current: List[Token] = []
        depth = 0
        for tok in tokens:
            if tok.value in ("(", "["):
                depth += 1
            elif tok.value in (")", "]") and depth > 0:
                depth -= 1
            if depth == 0 and tok.kind == "SYMBOL" and tok.value == ",":
                args.append(self._join_tokens(current))
                current = []
            else:
                current.append(tok)
        if current:
            args.append(self._join_tokens(current))
        return args

    def _join_tokens(self, tokens: List[Token], tight: bool = False) -> str:
        if not tokens:
            return ""
        out: List[str] = []
        no_space_before = {",", ")", "]", ">", ".", ":", "("}
        no_space_after = {"(", "[", "<", ".", "&", "!"}
        for idx, tok in enumerate(tokens):
            if idx > 0:
                prev = tokens[idx - 1].value
                cur = tok.value
                if tight and (prev in ("<", ",", ":") or cur in (">", ",", "<")):
                    pass
                elif cur in no_space_before or prev in no_space_after:
                    pass
                elif prev == ":" and not tight:
                    out.append(" ")
                else:
                    out.append(" ")
            out.append(tok.value)
        return "".join(out)


def parse_source(source: str, filename: str = "<input>") -> Module:
    """Lex and parse Tessera source text into a Module AST."""
    try:
        tokens = tokenize(source, filename=filename)
    except LexerError as exc:
        raise ParseError(
            Diagnostic(
                code="E0000",
                severity="error",
                message=exc.message,
                span=exc.span,
            )
        ) from exc
    return _Parser(tokens, filename=filename).parse_module()
