"""Planted bugs (mutants) in the target file, and how many of them the tests catch.

A mutant is one small change to the code a test should notice: ``<`` becomes
``<=``, ``+`` becomes ``-``, ``and`` becomes ``or``, a number moves by one, a
``return`` gives ``None``. The mutants are split in two halves by a hash of
each change: the pipeline's planted-bug step only sees the *guide* half, and the
quality score only counts the *held-out* half, so the steps can't learn the
answers to the score.

The target file is changed in place while a mutant runs and always put back
(``finally``). A copy of the original is kept next to it as
``<file>.qasight-original`` for the duration, and :func:`restore_leftover`
puts it back at the start of the next run if a process was killed mid-way.
"""

from __future__ import annotations

import ast
import copy
import hashlib
import random
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

BACKUP_SUFFIX = ".qasight-original"
DEFAULT_MAX_MUTANTS = 60

_COMPARE_SWAPS: dict[type[ast.cmpop], type[ast.cmpop]] = {
    ast.Lt: ast.LtE,
    ast.LtE: ast.Lt,
    ast.Gt: ast.GtE,
    ast.GtE: ast.Gt,
    ast.Eq: ast.NotEq,
    ast.NotEq: ast.Eq,
    ast.In: ast.NotIn,
    ast.NotIn: ast.In,
    ast.Is: ast.IsNot,
    ast.IsNot: ast.Is,
}
_BINOP_SWAPS: dict[type[ast.operator], type[ast.operator]] = {
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.Div,
    ast.Div: ast.Mult,
    ast.FloorDiv: ast.Div,
    ast.Mod: ast.FloorDiv,
}
_SYMBOLS = {
    ast.Lt: "<", ast.LtE: "<=", ast.Gt: ">", ast.GtE: ">=", ast.Eq: "==", ast.NotEq: "!=",
    ast.In: "in", ast.NotIn: "not in", ast.Is: "is", ast.IsNot: "is not",
    ast.Add: "+", ast.Sub: "-", ast.Mult: "*", ast.Div: "/", ast.FloorDiv: "//", ast.Mod: "%",
}  # fmt: skip


@dataclass(frozen=True)
class Mutant:
    index: int  # position in the walk of the module
    line: int
    kind: str
    description: str  # "line 12: < -> <="
    source: str  # the whole mutated module
    held_out: bool

    @property
    def id(self) -> str:
        return f"m{self.index}"


def _docstring_nodes(tree: ast.AST) -> set[int]:
    found: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            body = node.body
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                found.add(id(body[0].value))
    return found


def _skip_line(source_lines: list[str], line: int) -> bool:
    text = source_lines[line - 1] if 0 < line <= len(source_lines) else ""
    return "pragma: no mutate" in text or "pragma: no cover" in text


def _sites(
    tree: ast.AST, source_lines: list[str]
) -> list[tuple[int, str, str, Callable[[ast.AST], None]]]:
    """``(walk index, kind, description, apply)`` for every place a bug can be planted.

    ``apply`` mutates the node with the same walk index in a fresh copy of the tree.
    """
    docstrings = _docstring_nodes(tree)
    sites: list[tuple[int, str, str, Callable[[ast.AST], None]]] = []
    for index, node in enumerate(ast.walk(tree)):
        line = getattr(node, "lineno", 0)
        if line and _skip_line(source_lines, line):
            continue
        if isinstance(node, ast.Compare):
            for op_index, op in enumerate(node.ops):
                swap = _COMPARE_SWAPS.get(type(op))
                if swap is None:
                    continue

                def apply(n: ast.AST, i: int = op_index, s: type[ast.cmpop] = swap) -> None:
                    n.ops[i] = s()  # type: ignore[attr-defined]

                sites.append(
                    (
                        index,
                        "compare",
                        f"line {line}: {_SYMBOLS[type(op)]} -> {_SYMBOLS[swap]}",
                        apply,
                    )
                )
        elif isinstance(node, ast.BinOp) and type(node.op) in _BINOP_SWAPS:
            swap_op = _BINOP_SWAPS[type(node.op)]

            def apply_bin(n: ast.AST, s: type[ast.operator] = swap_op) -> None:
                n.op = s()  # type: ignore[attr-defined]

            sites.append(
                (
                    index,
                    "arithmetic",
                    f"line {line}: {_SYMBOLS[type(node.op)]} -> {_SYMBOLS[swap_op]}",
                    apply_bin,
                )
            )
        elif isinstance(node, ast.BoolOp):
            new = ast.Or if isinstance(node.op, ast.And) else ast.And
            old_name, new_name = ("and", "or") if new is ast.Or else ("or", "and")

            def apply_bool(n: ast.AST, s: type[ast.boolop] = new) -> None:
                n.op = s()  # type: ignore[attr-defined]

            sites.append((index, "logic", f"line {line}: {old_name} -> {new_name}", apply_bool))
        elif isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):

            def apply_not(n: ast.AST) -> None:
                n.op = ast.UAdd()  # type: ignore[attr-defined]  # ``+x`` keeps x's truth

            sites.append((index, "logic", f"line {line}: drop `not`", apply_not))
        elif isinstance(node, ast.Constant) and id(node) not in docstrings:
            value = node.value
            if isinstance(value, bool):

                def apply_flag(n: ast.AST) -> None:
                    n.value = not n.value  # type: ignore[attr-defined]

                sites.append(
                    (index, "constant", f"line {line}: {value} -> {not value}", apply_flag)
                )
            elif isinstance(value, int) and abs(value) < 10**9:

                def apply_num(n: ast.AST) -> None:
                    n.value = n.value + 1  # type: ignore[attr-defined]

                sites.append((index, "constant", f"line {line}: {value} -> {value + 1}", apply_num))
        elif (
            isinstance(node, ast.Return)
            and node.value is not None
            and not (isinstance(node.value, ast.Constant) and node.value.value is None)
        ):

            def apply_return(n: ast.AST) -> None:
                n.value = ast.Constant(value=None)  # type: ignore[attr-defined]

            sites.append((index, "return", f"line {line}: return None", apply_return))
    return sites


def _rank_key(description: str, salt: str) -> str:
    return hashlib.sha256(f"{salt}\n{description}".encode()).hexdigest()


def make_mutants(
    source: str, *, max_mutants: int = DEFAULT_MAX_MUTANTS, salt: str = ""
) -> list[Mutant]:
    """Up to *max_mutants* mutants, spread over the file, the same ones every time."""
    tree = ast.parse(source)
    lines = source.splitlines()
    sites = _sites(tree, lines)
    rng = random.Random(hashlib.sha256(source.encode()).hexdigest())  # noqa: S311 - not crypto
    if len(sites) > max_mutants:
        sites = sorted(rng.sample(sites, max_mutants), key=lambda s: s[0])
    found: list[tuple[int, int, str, str, str]] = []
    seen: set[str] = set()
    for index, kind, description, apply in sites:
        fresh = copy.deepcopy(tree)
        for walk_index, node in enumerate(ast.walk(fresh)):
            if walk_index == index:
                apply(node)
                break
        try:
            mutated = ast.unparse(ast.fix_missing_locations(fresh))
            compile(mutated, "<mutant>", "exec")
        except (SyntaxError, ValueError, TypeError):
            continue
        if mutated in seen:
            continue
        seen.add(mutated)
        line = int(description.split(":")[0].removeprefix("line ") or 0)
        found.append((index, line, kind, description, mutated))
    # Every other mutant, in an order set by a hash of the change, is held out for the score:
    # an even split that doesn't follow the file's layout.
    ranked = sorted(found, key=lambda f: _rank_key(f"{f[0]}:{f[3]}", salt))
    held = {f[0] for f in ranked[1::2]}
    return [Mutant(i, line, kind, desc, src, i in held) for i, line, kind, desc, src in found]


def restore_leftover(path: Path) -> bool:
    """Put back the original if an earlier run died with a mutant in place."""
    backup = path.with_name(path.name + BACKUP_SUFFIX)
    if not backup.is_file():
        return False
    path.write_bytes(backup.read_bytes())
    backup.unlink()
    return True


@contextmanager
def planted(path: Path, mutant_source: str) -> Iterator[None]:
    """Write the mutant to *path* for the duration of the block, then restore the file."""
    backup = path.with_name(path.name + BACKUP_SUFFIX)
    original = path.read_bytes()
    backup.write_bytes(original)
    try:
        path.write_text(mutant_source + "\n", encoding="utf-8")
        yield
    finally:
        path.write_bytes(original)
        backup.unlink(missing_ok=True)


def mutant_diff(original: str, mutant: Mutant) -> str:
    """The original line and a short note of the change, for a prompt."""
    lines = original.splitlines()
    text = lines[mutant.line - 1].strip() if 0 < mutant.line <= len(lines) else ""
    return f"- {mutant.description}   (code: {text})"
