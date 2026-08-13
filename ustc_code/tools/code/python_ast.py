from __future__ import annotations

import ast
import hashlib
from pathlib import Path

from ustc_code.tools.code.models import Symbol


class PythonSyntaxError(ValueError):
    """Raised when a Python source file cannot be parsed."""


def supports_path(path: Path) -> bool:
    return path.suffix == ".py"


def parse_symbols(path: Path, text: str, relative_path: str) -> list[Symbol]:
    """Return class and function entities in a Python source file."""
    try:
        tree = ast.parse(text, filename=str(path))
    except SyntaxError as exc:
        raise PythonSyntaxError(str(exc)) from exc

    lines = text.splitlines(keepends=True)
    symbols: list[Symbol] = []

    def visit(nodes: list[ast.stmt], parents: tuple[str, ...] = ()) -> None:
        for node in nodes:
            if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                start_line = min(
                    [node.lineno, *(decorator.lineno for decorator in node.decorator_list)]
                )
                end_line = node.end_lineno
                assert end_line is not None
                source = "".join(lines[start_line - 1 : end_line])
                qualified = ".".join((*parents, node.name))
                selector = f"{relative_path}::{qualified}"
                kind = (
                    "class"
                    if isinstance(node, ast.ClassDef)
                    else "async_function"
                    if isinstance(node, ast.AsyncFunctionDef)
                    else "function"
                )
                symbols.append(
                    Symbol(
                        path=str(path),
                        selector=selector,
                        kind=kind,
                        start_line=start_line,
                        end_line=end_line,
                        source=source,
                        digest=f"sha256:{hashlib.sha256(source.encode()).hexdigest()}",
                    )
                )
                visit(node.body, (*parents, node.name))
                continue

            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.stmt):
                    visit([child], parents)

    visit(tree.body)
    return symbols
