"""Lexer for Tessera (.tes) source files."""

from __future__ import annotations

from dataclasses import dataclass
from typing import List, Set

from tessera.ast_nodes import Span


KEYWORDS: Set[str] = {
    "module",
    "profiles",
    "cap_decl",
    "linear",
    "struct",
    "fn",
    "effect",
    "let",
    "mut",
    "return",
    "if",
    "else",
    "trusted_hw",
}


@dataclass(frozen=True)
class Token:
    kind: str  # IDENT, NUMBER, STRING, SYMBOL, KEYWORD, ATTR, NEWLINE, EOF
    value: str
    span: Span


class LexerError(Exception):
    def __init__(self, message: str, span: Span) -> None:
        super().__init__(message)
        self.message = message
        self.span = span


def tokenize(source: str, filename: str = "<input>") -> List[Token]:
    """Tokenize Tessera source into tokens with exact line/column spans."""
    tokens: List[Token] = []
    i = 0
    line = 1
    col = 1
    n = len(source)

    while i < n:
        ch = source[i]

        if ch == "\n":
            tokens.append(
                Token("NEWLINE", "\n", Span(filename, line, col, line, col + 1))
            )
            i += 1
            line += 1
            col = 1
            continue

        if ch in (" ", "\t", "\r"):
            i += 1
            col += 1
            continue

        if ch == "/" and i + 1 < n and source[i + 1] == "/":
            while i < n and source[i] != "\n":
                i += 1
                col += 1
            continue

        if ch == '"':
            start_col = col
            i += 1
            col += 1
            buf: List[str] = []
            while i < n and source[i] != '"':
                if source[i] == "\n":
                    raise LexerError(
                        "Unterminated string literal",
                        Span(filename, line, start_col, line, col),
                    )
                if source[i] == "\\" and i + 1 < n:
                    buf.append(source[i : i + 2])
                    i += 2
                    col += 2
                else:
                    buf.append(source[i])
                    i += 1
                    col += 1
            if i >= n:
                raise LexerError(
                    "Unterminated string literal",
                    Span(filename, line, start_col, line, col),
                )
            i += 1
            col += 1
            tokens.append(
                Token(
                    "STRING",
                    f'"{"".join(buf)}"',
                    Span(filename, line, start_col, line, col),
                )
            )
            continue

        if ch == "@":
            start_col = col
            i += 1
            col += 1
            ident_start = i
            while i < n and (source[i].isalnum() or source[i] == "_"):
                i += 1
                col += 1
            name = source[ident_start:i]
            if not name:
                raise LexerError(
                    "Expected attribute name after '@'",
                    Span(filename, line, start_col, line, col),
                )
            tokens.append(
                Token("ATTR", f"@{name}", Span(filename, line, start_col, line, col))
            )
            continue

        two = source[i : i + 2]
        if two in ("->", "<=", ">=", "==", "!=", "&&", "||", "<<", ">>"):
            tokens.append(
                Token("SYMBOL", two, Span(filename, line, col, line, col + 2))
            )
            i += 2
            col += 2
            continue

        if ch.isdigit():
            start_col = col
            start = i
            if two.lower() == "0x":
                i += 2
                col += 2
                while i < n and (source[i] in "0123456789abcdefABCDEF_"):
                    i += 1
                    col += 1
            else:
                while i < n and (source[i].isdigit() or source[i] == "_"):
                    i += 1
                    col += 1
            tokens.append(
                Token(
                    "NUMBER",
                    source[start:i],
                    Span(filename, line, start_col, line, col),
                )
            )
            continue

        if ch.isalpha() or ch == "_":
            start_col = col
            start = i
            while i < n and (source[i].isalnum() or source[i] == "_"):
                i += 1
                col += 1
            word = source[start:i]
            kind = "KEYWORD" if word in KEYWORDS else "IDENT"
            tokens.append(
                Token(kind, word, Span(filename, line, start_col, line, col))
            )
            continue

        if ch in "{}()[],:;.<>=+-*/&!|^~%":
            tokens.append(
                Token("SYMBOL", ch, Span(filename, line, col, line, col + 1))
            )
            i += 1
            col += 1
            continue

        raise LexerError(
            f"Unexpected character '{ch}'",
            Span(filename, line, col, line, col + 1),
        )

    tokens.append(Token("EOF", "", Span(filename, line, col, line, col)))
    return tokens
