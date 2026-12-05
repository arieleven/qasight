"""Merge test files without a model: Testuary's structural merge.

Testuary (arXiv 2610.14808) writes several suites at once and merges them
deterministically before any agent loop; that first phase alone beat CoverUp
on TestGenEval. :func:`merge_suites` keeps every import once, every helper and
fixture once (the first definition of a name wins), and every test, renaming
a clash (``test_x`` from draft 2 becomes ``test_x_d2``) so no test is lost.
"""

from __future__ import annotations

import ast
from collections.abc import Sequence


def _is_test(node: ast.stmt) -> bool:
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
        return node.name.startswith("test")
    return isinstance(node, ast.ClassDef) and node.name.startswith("Test")


def _name(node: ast.stmt) -> str | None:
    if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
        return node.name
    if isinstance(node, ast.Assign) and len(node.targets) == 1:
        target = node.targets[0]
        return target.id if isinstance(target, ast.Name) else None
    return None


def merge_suites(sources: Sequence[str]) -> str | None:
    """One test module from several; None when none of them parses."""
    imports: list[str] = []
    helpers: list[str] = []
    tests: list[str] = []
    seen_imports: set[str] = set()
    seen_names: set[str] = set()
    for number, source in enumerate(sources, start=1):
        try:
            tree = ast.parse(source)
        except SyntaxError:
            continue
        for node in tree.body:
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
                continue  # module docstring
            if isinstance(node, ast.Import | ast.ImportFrom):
                text = ast.unparse(node)
                if text not in seen_imports:
                    seen_imports.add(text)
                    imports.append(text)
                continue
            name = _name(node)
            if _is_test(node) and name is not None:
                if name in seen_names:
                    renamed = f"{name}_d{number}"
                    assert isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef)
                    node.name = renamed
                    name = renamed
                seen_names.add(name)
                tests.append(ast.unparse(node))
            elif name is None or name not in seen_names:
                if name is not None:
                    seen_names.add(name)
                helpers.append(ast.unparse(node))
    if not tests:
        return None
    future = [i for i in imports if i.startswith("from __future__")]
    rest = [i for i in imports if not i.startswith("from __future__")]
    parts = ["\n".join(future + rest), *helpers, *tests]
    return "\n\n\n".join(p for p in parts if p) + "\n"
