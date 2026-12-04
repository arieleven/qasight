"""Static trust checks on a generated test file, and parking tests as doubts.

The checks find tests that would stay green whatever the code does: no
assertion at all, an assertion on a constant, a skip or a non-doubt xfail, an
error swallowed by ``except: pass``. They read the file's syntax tree only, so
they cost no tokens; the pipeline asks the model to fix them only when one is
found.

A *doubt* is a test the pipeline thinks shows a real bug: it is kept, marked
``@pytest.mark.xfail(strict=True, reason="qasight-doubt: ...")``, so the suite
stays green, the test turns red the day the code is fixed, and the doubt is
listed for a person to read (the human gate).
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

DOUBT_PREFIX = "qasight-doubt:"
_RAISES_HELPERS = {"raises", "warns", "deprecated_call", "approx"}


@dataclass(frozen=True)
class Finding:
    test: str
    line: int
    problem: str


@dataclass(frozen=True)
class Doubt:
    test: str
    reason: str


def _is_test(node: ast.AST) -> bool:
    return isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("test")


def _tests(tree: ast.Module) -> list[ast.FunctionDef | ast.AsyncFunctionDef]:
    found: list[ast.FunctionDef | ast.AsyncFunctionDef] = []
    for node in tree.body:
        if _is_test(node):
            found.append(node)  # type: ignore[arg-type]
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            found += [item for item in node.body if _is_test(item)]  # type: ignore[misc]
    return found


def _decorator_text(node: ast.FunctionDef | ast.AsyncFunctionDef) -> list[str]:
    return [ast.unparse(d) for d in node.decorator_list]


def _checks_something(node: ast.AST) -> bool:
    for child in ast.walk(node):
        if isinstance(child, ast.Assert):
            return True
        if isinstance(child, ast.With | ast.AsyncWith):
            for item in child.items:
                call = item.context_expr
                if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute | ast.Name):
                    name = call.func.attr if isinstance(call.func, ast.Attribute) else call.func.id
                    if name in _RAISES_HELPERS:
                        return True
        if isinstance(child, ast.Call):
            func = child.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
            # unittest-style and mock assertions, pytest.fail
            if name.startswith(("assert", "fail")) or name == "fail":
                return True
    return False


def find_problems(source: str) -> list[Finding]:
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [Finding("<file>", exc.lineno or 0, f"does not parse: {exc.msg}")]
    findings: list[Finding] = []
    for test in _tests(tree):
        decorators = _decorator_text(test)
        for text in decorators:
            if re.search(r"\bmark\.skip(if)?\b", text):
                findings.append(Finding(test.name, test.lineno, "is skipped"))
            elif re.search(r"\bmark\.xfail\b", text) and DOUBT_PREFIX not in text:
                findings.append(
                    Finding(
                        test.name, test.lineno, "is marked xfail without a qasight-doubt reason"
                    )
                )
        if not _checks_something(test):
            findings.append(Finding(test.name, test.lineno, "has no assertion"))
        for child in ast.walk(test):
            if isinstance(child, ast.Assert) and isinstance(child.test, ast.Constant):
                findings.append(Finding(test.name, child.lineno, "asserts a constant"))
            if isinstance(child, ast.ExceptHandler) and all(
                isinstance(stmt, ast.Pass) for stmt in child.body
            ):
                findings.append(
                    Finding(test.name, child.lineno, "swallows an exception (except: pass)")
                )
            if isinstance(child, ast.Call) and ast.unparse(child.func) == "pytest.skip":
                findings.append(Finding(test.name, child.lineno, "calls pytest.skip"))
    return findings


def doubts(source: str) -> list[Doubt]:
    """Tests parked as doubts, with their reason."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return []
    found: list[Doubt] = []
    for test in _tests(tree):
        for decorator in test.decorator_list:
            text = ast.unparse(decorator)
            if DOUBT_PREFIX in text:
                reason = ""
                if isinstance(decorator, ast.Call):
                    for keyword in decorator.keywords:
                        if keyword.arg == "reason" and isinstance(keyword.value, ast.Constant):
                            reason = str(keyword.value.value)
                found.append(Doubt(test.name, reason.removeprefix(DOUBT_PREFIX).strip()))
    return found


def count_tests(source: str) -> int:
    try:
        return len(_tests(ast.parse(source)))
    except SyntaxError:
        return 0


def park(source: str, reasons: dict[str, str]) -> str:
    """Add the doubt marker to each named test (by function name) that doesn't have one."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source
    lines = source.splitlines()
    inserts: list[tuple[int, str]] = []
    for test in _tests(tree):
        if test.name not in reasons or any(DOUBT_PREFIX in t for t in _decorator_text(test)):
            continue
        first = min([d.lineno for d in test.decorator_list] + [test.lineno])
        indent = re.match(r"\s*", lines[first - 1]).group(0)  # type: ignore[union-attr]
        reason = " ".join(reasons[test.name].split())[:200]
        marker = (
            f"{indent}@pytest.mark.xfail(strict=True, reason={(DOUBT_PREFIX + ' ' + reason)!r})"
        )
        inserts.append((first - 1, marker))
    if not inserts:
        return source
    for index, marker in sorted(inserts, reverse=True):
        lines.insert(index, marker)
    text = "\n".join(lines) + "\n"
    if not re.search(r"^\s*import pytest\b", text, re.MULTILINE):
        text = _add_import(text)
    return text


def _add_import(text: str) -> str:
    """``import pytest`` after the module docstring and ``__future__`` imports."""
    tree = ast.parse(text)
    after = 0
    for node in tree.body:
        is_doc = isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
        is_future = isinstance(node, ast.ImportFrom) and node.module == "__future__"
        if (is_doc and after == 0) or is_future:
            after = node.end_lineno or node.lineno
            continue
        break
    lines = text.splitlines()
    lines.insert(after, "import pytest")
    return "\n".join(lines) + "\n"
