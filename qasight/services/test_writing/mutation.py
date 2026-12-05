"""Planted bugs (mutants) in the target file, and how many of them the tests catch.

A mutant is one small change to the code a test should notice: ``<`` becomes
``<=``, ``+`` becomes ``-``, ``and`` becomes ``or``, a number moves by one, a
``return`` gives ``None``. The mutants are split in two halves by a hash of
each change: the pipeline's planted-bug step only sees the *guide* half, and the
quality score only counts the *held-out* half, so the steps can't learn the
answers to the score.

Harder planted bugs (:func:`make_hard_mutants`) are the second bar the
``raise_bar`` step moves to once the first set is all caught: a boundary moved
the other way, ``min`` and ``max`` swapped, ``round``/``abs`` dropped, ``int``
turned into ``round``, ``/`` turned into ``//``, ``x += y`` into ``x -= y``, a
fallback (``a or b``) or a comprehension filter removed, an ``if`` branch
switched off. They are split into guide and held-out halves the same way.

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
from collections.abc import Callable, Iterable, Iterator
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
    # 1: the standard set the quality score counts; 2: the harder bar of ``raise_bar``.
    tier: int = 1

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


# --- the harder bar ---------------------------------------------------------

HARD_INDEX_OFFSET = 100_000  # keeps hard mutant indexes apart from the standard ones
_CALL_SWAPS = {
    "min": "max",
    "max": "min",
    "floor": "ceil",
    "ceil": "floor",
    "any": "all",
    "all": "any",
}
_DROP_CALLS = frozenset({"round", "abs", "sorted", "reversed", "strip", "lower", "upper"})
_AUG_SWAPS: dict[type[ast.operator], type[ast.operator]] = {
    ast.Add: ast.Sub,
    ast.Sub: ast.Add,
    ast.Mult: ast.Div,
    ast.Div: ast.Mult,
}


def _call_name(node: ast.Call) -> str:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return ""


def _hard_sites(
    tree: ast.AST, source_lines: list[str]
) -> list[tuple[int, str, str, Callable[[ast.AST], ast.AST | None]]]:
    """Places for the harder bugs. ``apply`` changes the node, or returns its replacement."""
    docstrings = _docstring_nodes(tree)
    sites: list[tuple[int, str, str, Callable[[ast.AST], ast.AST | None]]] = []
    for index, node in enumerate(ast.walk(tree)):
        # A comprehension has no line of its own; its target's line is the one.
        line = getattr(node, "lineno", 0) or getattr(getattr(node, "target", None), "lineno", 0)
        if line and _skip_line(source_lines, line):
            continue
        if isinstance(node, ast.Constant) and id(node) not in docstrings:
            value = node.value
            if isinstance(value, int) and not isinstance(value, bool) and abs(value) < 10**9:

                def minus(n: ast.AST) -> None:
                    n.value = n.value - 1  # type: ignore[attr-defined]

                sites.append((index, "boundary", f"line {line}: {value} -> {value - 1}", minus))
            elif isinstance(value, float) and value not in (0.0,):
                bumped = value * 1.01 if abs(value) > 1e-12 else 0.01

                def bump(n: ast.AST, b: float = bumped) -> None:
                    n.value = b  # type: ignore[attr-defined]

                sites.append((index, "boundary", f"line {line}: {value!r} -> {bumped!r}", bump))
        elif isinstance(node, ast.Call):
            name = _call_name(node)
            if name in _CALL_SWAPS:
                swap = _CALL_SWAPS[name]

                def swap_call(n: ast.AST, s: str = swap) -> None:
                    func = n.func  # type: ignore[attr-defined]
                    if isinstance(func, ast.Name):
                        func.id = s
                    else:
                        func.attr = s

                sites.append((index, "call", f"line {line}: {name}() -> {swap}()", swap_call))
            elif name == "int" and len(node.args) == 1 and not node.keywords:

                def to_round(n: ast.AST) -> None:
                    n.func = ast.Name(id="round", ctx=ast.Load())  # type: ignore[attr-defined]

                sites.append((index, "rounding", f"line {line}: int() -> round()", to_round))
            if name in _DROP_CALLS:
                if isinstance(node.func, ast.Attribute):

                    def drop_method(n: ast.AST) -> ast.AST:
                        return n.func.value  # type: ignore[attr-defined, no-any-return]

                    sites.append((index, "rounding", f"line {line}: drop .{name}()", drop_method))
                elif node.args:

                    def drop_call(n: ast.AST) -> ast.AST:
                        return n.args[0]  # type: ignore[attr-defined, no-any-return]

                    sites.append((index, "rounding", f"line {line}: drop {name}()", drop_call))
        elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):

            def floor_div(n: ast.AST) -> None:
                n.op = ast.FloorDiv()  # type: ignore[attr-defined]

            sites.append((index, "rounding", f"line {line}: / -> //", floor_div))
        elif isinstance(node, ast.AugAssign) and type(node.op) in _AUG_SWAPS:
            aug = _AUG_SWAPS[type(node.op)]

            def swap_aug(n: ast.AST, s: type[ast.operator] = aug) -> None:
                n.op = s()  # type: ignore[attr-defined]

            sites.append(
                (
                    index,
                    "arithmetic",
                    f"line {line}: {_SYMBOLS[type(node.op)]}= -> {_SYMBOLS[aug]}=",
                    swap_aug,
                )
            )
        elif isinstance(node, ast.BoolOp) and len(node.values) == 2:
            word = "or" if isinstance(node.op, ast.Or) else "and"

            def keep_first(n: ast.AST) -> ast.AST:
                return n.values[0]  # type: ignore[attr-defined, no-any-return]

            sites.append((index, "fallback", f"line {line}: `a {word} b` -> `a`", keep_first))
        elif isinstance(node, ast.comprehension) and node.ifs:

            def drop_filter(n: ast.AST) -> None:
                n.ifs = []  # type: ignore[attr-defined]

            sites.append(
                (index, "filter", f"line {line}: drop the comprehension's `if`", drop_filter)
            )
        elif isinstance(node, ast.If):

            def branch_off(n: ast.AST) -> None:
                n.test = ast.Constant(value=False)  # type: ignore[attr-defined]

            sites.append((index, "branch", f"line {line}: `if` branch never taken", branch_off))
    return sites


def _replace_child(tree: ast.AST, old: ast.AST, new: ast.AST) -> bool:
    for parent in ast.walk(tree):
        for field, value in ast.iter_fields(parent):
            if value is old:
                setattr(parent, field, new)
                return True
            if isinstance(value, list):
                for i, item in enumerate(value):
                    if item is old:
                        value[i] = new
                        return True
    return False


def make_hard_mutants(
    source: str,
    *,
    max_mutants: int = DEFAULT_MAX_MUTANTS,
    salt: str = "",
    avoid: Iterable[str] = (),
) -> list[Mutant]:
    """The harder bar: up to *max_mutants* tier-2 mutants, split in halves like the first set.

    *avoid* holds mutated sources already planted (the first set), so the same change
    is never counted twice.
    """
    tree = ast.parse(source)
    lines = source.splitlines()
    sites = _hard_sites(tree, lines)
    rng = random.Random(hashlib.sha256(("hard\n" + source).encode()).hexdigest())  # noqa: S311
    if len(sites) > max_mutants:
        sites = sorted(rng.sample(sites, max_mutants), key=lambda s: s[0])
    original = ast.unparse(tree)
    seen = set(avoid) | {original}
    found: list[tuple[int, int, str, str, str]] = []
    for index, kind, description, apply in sites:
        fresh = copy.deepcopy(tree)
        for walk_index, node in enumerate(ast.walk(fresh)):
            if walk_index == index:
                replacement = apply(node)
                if replacement is not None and not _replace_child(fresh, node, replacement):
                    replacement = None
                    fresh = None  # type: ignore[assignment]
                break
        if fresh is None:
            continue
        try:
            mutated = ast.unparse(ast.fix_missing_locations(fresh))
            compile(mutated, "<mutant>", "exec")
        except (SyntaxError, ValueError, TypeError):
            continue
        if mutated in seen:
            continue
        seen.add(mutated)
        line = int(description.split(":")[0].removeprefix("line ") or 0)
        found.append((HARD_INDEX_OFFSET + index, line, kind, description, mutated))
    ranked = sorted(found, key=lambda f: _rank_key(f"hard:{f[0]}:{f[3]}", salt))
    held = {f[0] for f in ranked[1::2]}
    return [
        Mutant(i, line, kind, desc, src, i in held, tier=2) for i, line, kind, desc, src in found
    ]


# --- bugs the loop never sees -------------------------------------------------

UNSEEN_INDEX_OFFSET = 200_000
_EXCEPTION_SWAPS = {
    "ValueError": "TypeError",
    "TypeError": "ValueError",
    "KeyError": "LookupError",
    "IndexError": "LookupError",
}


def _unseen_sites(
    tree: ast.AST, source_lines: list[str]
) -> list[tuple[int, str, str, Callable[[ast.AST], ast.AST | None]]]:
    """Kinds of change no step ever shows a model: swapped arguments, the wrong exception,
    a ``range`` off by one, a dropped ``.get`` default, the two sides of a comparison
    swapped. Scoring against them tells understanding from learning what planted bugs
    look like."""
    sites: list[tuple[int, str, str, Callable[[ast.AST], ast.AST | None]]] = []
    for index, node in enumerate(ast.walk(tree)):
        line = getattr(node, "lineno", 0)
        if line and _skip_line(source_lines, line):
            continue
        if isinstance(node, ast.Call):
            name = _call_name(node)
            positional = [a for a in node.args if not isinstance(a, ast.Starred)]
            if (
                len(positional) == len(node.args) >= 2
                and name
                not in {"isinstance", "issubclass", "getattr", "setattr", "range", "max", "min"}
                and ast.dump(node.args[0]) != ast.dump(node.args[1])
            ):

                def swap_args(n: ast.AST) -> None:
                    args = n.args  # type: ignore[attr-defined]
                    args[0], args[1] = args[1], args[0]

                sites.append(
                    (
                        index,
                        "arguments",
                        f"line {line}: {name}() first two arguments swapped",
                        swap_args,
                    )
                )
            if name == "range" and 1 <= len(node.args) <= 2:
                which = len(node.args) - 1

                def shorter(n: ast.AST, i: int = which) -> None:
                    args = n.args  # type: ignore[attr-defined]
                    args[i] = ast.BinOp(left=args[i], op=ast.Sub(), right=ast.Constant(1))

                sites.append(
                    (index, "off-by-one", f"line {line}: range() stops one early", shorter)
                )
            if (
                name == "get"
                and isinstance(node.func, ast.Attribute)
                and len(node.args) == 2
                and not node.keywords
            ):

                def no_default(n: ast.AST) -> None:
                    n.args = n.args[:1]  # type: ignore[attr-defined]

                sites.append(
                    (index, "default", f"line {line}: .get() loses its default", no_default)
                )
        elif isinstance(node, ast.Raise) and isinstance(node.exc, ast.Call):
            exc_name = _call_name(node.exc)
            other = _EXCEPTION_SWAPS.get(exc_name, "RuntimeError" if exc_name else "")
            if other and other != exc_name and isinstance(node.exc.func, ast.Name):

                def wrong_exception(n: ast.AST, o: str = other) -> None:
                    n.exc.func = ast.Name(id=o, ctx=ast.Load())  # type: ignore[attr-defined]

                sites.append(
                    (
                        index,
                        "exception",
                        f"line {line}: raise {exc_name} -> {other}",
                        wrong_exception,
                    )
                )
        elif (
            isinstance(node, ast.Compare)
            and len(node.ops) == 1
            and type(node.ops[0]) in (ast.Lt, ast.LtE, ast.Gt, ast.GtE)
        ):

            def flip(n: ast.AST) -> None:
                n.left, n.comparators[0] = n.comparators[0], n.left  # type: ignore[attr-defined]

            sites.append((index, "operands", f"line {line}: comparison sides swapped", flip))
    return sites


def make_unseen_mutants(
    source: str, *, max_mutants: int = DEFAULT_MAX_MUTANTS, avoid: Iterable[str] = ()
) -> list[Mutant]:
    """Tier 3: changes of kinds the pipeline never plants or shows; every one is held out."""
    tree = ast.parse(source)
    sites = _unseen_sites(tree, source.splitlines())
    rng = random.Random(hashlib.sha256(("unseen\n" + source).encode()).hexdigest())  # noqa: S311
    if len(sites) > max_mutants:
        sites = sorted(rng.sample(sites, max_mutants), key=lambda s: s[0])
    seen = set(avoid) | {ast.unparse(tree)}
    found: list[Mutant] = []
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
        found.append(
            Mutant(UNSEEN_INDEX_OFFSET + index, line, kind, description, mutated, True, tier=3)
        )
    return found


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
