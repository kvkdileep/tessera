"""Tessera compiler, verifier, and freestanding code generator."""

from tessera.ast_nodes import Module, Diagnostic, FixIt
from tessera.lexer import tokenize
from tessera.parser import parse_source
from tessera.checker import check_module
from tessera.formatter import format_module
from tessera.codegen_c import generate_c

__all__ = [
    "Module",
    "Diagnostic",
    "FixIt",
    "tokenize",
    "parse_source",
    "check_module",
    "format_module",
    "generate_c",
]
