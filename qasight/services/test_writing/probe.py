"""The probe brief: the inputs a test writer skips, read from the code before it writes.

The first engine comparison (``qasight test-bench``, 12 BugsInPy bugs) found that
21 of 23 missed bugs had the right function called with ordinary inputs. Each bug
needed one of: an odd value (a ``+`` in a word, an apostrophe), two options set
together (``unit_scale`` with ``total=None``), a near-miss negative for a matcher,
a host constant patched (``os.pathsep``), or a sharper check (``pytest.raises``
with ``match=``). :func:`analyze` reads those from the target with :mod:`ast`, no
model, and :func:`brief_text` turns them into a list a writer must cover. Option pairs
change exactly two options at a time, every pair of options in turn.
:func:`weak_raises` runs ruff's flake8-pytest-style rules (PT011, PT012, PT017)
on the written tests.
"""

from __future__ import annotations

import ast
import itertools
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

MAX_FUNCTIONS: Final[int] = 12
USUAL: Final[str] = "<usual>"  # the "default" of a required input: an ordinary value
MAX_PAIRS: Final[int] = 30  # per function
MAX_MARKERS: Final[int] = 12
# Values that broke real code in the comparison, by the kind of default they replace.
EDGE_STRINGS: Final[tuple[str, ...]] = ('""', '" "', '"un+install"', '"it\'s"', '"a/b"', '"é"')
EDGE_NUMBERS: Final[tuple[str, ...]] = ("0", "-1", "1", "0.5", "10**9")
# Attribute reads whose value depends on the machine running the tests.
HOST_CONSTANTS: Final[frozenset[str]] = frozenset(
    {
        "os.sep",
        "os.pathsep",
        "os.linesep",
        "os.name",
        "os.altsep",
        "os.environ",
        "os.getcwd",
        "os.path.sep",
        "sys.platform",
        "sys.maxsize",
        "sys.byteorder",
        "sys.stdout.encoding",
        "platform.system",
        "locale.getlocale",
        "locale.getpreferredencoding",
        "time.timezone",
        "time.time",
        "datetime.now",
        "datetime.datetime.now",
        "datetime.date.today",
        "shutil.get_terminal_size",
        "getpass.getuser",
    }
)
MATCH_METHODS: Final[frozenset[str]] = frozenset(
    {"startswith", "endswith", "split", "find", "index", "count", "replace", "partition"}
)
RE_FUNCS: Final[frozenset[str]] = frozenset({"match", "search", "fullmatch", "findall", "sub"})


@dataclass
class Option:
    name: str
    default: str  # source text of the default


@dataclass
class Function:
    name: str
    line: int
    options: list[Option] = field(default_factory=list)
    # Option pairs the body reads together (one condition, one expression, an if and its
    # body), most often first: where two options interact, and so where pairs break.
    together: list[tuple[str, str]] = field(default_factory=list)


@dataclass
class Brief:
    functions: list[Function] = field(default_factory=list)
    host: list[str] = field(default_factory=list)  # host-dependent reads, e.g. os.pathsep
    markers: list[str] = field(default_factory=list)  # literals the code matches input against
    raises: list[str] = field(default_factory=list)  # exception types the code raises

    def empty(self) -> bool:
        return not (self.functions or self.host or self.markers or self.raises)


def _dotted(node: ast.AST) -> str | None:
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
        return ".".join(reversed(parts))
    return None


def _options(args: ast.arguments) -> list[Option]:
    positional = [*args.posonlyargs, *args.args]
    found = [
        Option(a.arg, ast.unparse(d))
        for a, d in zip(
            positional[len(positional) - len(args.defaults) :], args.defaults, strict=True
        )
    ]
    found += [
        Option(a.arg, ast.unparse(d))
        for a, d in zip(args.kwonlyargs, args.kw_defaults, strict=True)
        if d is not None
    ]
    # Required inputs too: tqdm-4 needed total=None, a positional with no default.
    required = positional[: len(positional) - len(args.defaults)]
    found = [Option(a.arg, USUAL) for a in required] + found
    return [o for o in found if o.name not in ("self", "cls")]


def _names(node: ast.AST) -> set[str]:
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _together(
    fn: ast.FunctionDef | ast.AsyncFunctionDef, options: set[str]
) -> list[tuple[str, str]]:
    """Pairs of *options* used in one condition or expression, or an if test and its body."""
    counts: dict[tuple[str, str], int] = {}

    def add(names: set[str]) -> None:
        used = sorted(names & options)
        for pair in itertools.combinations(used, 2):
            counts[pair] = counts.get(pair, 0) + 1

    for node in ast.walk(fn):
        if isinstance(node, ast.If | ast.While | ast.IfExp):
            body = node.body if isinstance(node.body, list) else [node.body]
            inside: set[str] = set()
            for stmt in body:
                inside |= _names(stmt)
            add(_names(node.test) | inside)
        elif isinstance(node, ast.BoolOp | ast.Compare | ast.BinOp):
            add(_names(node))
        elif isinstance(node, ast.Call):
            add(set().union(*(_names(a) for a in [*node.args, *(k.value for k in node.keywords)])))
    return [p for p, _n in sorted(counts.items(), key=lambda item: (-item[1], item[0]))]


def _public(name: str) -> bool:
    return not name.startswith("_") or name in ("__init__", "__len__", "__iter__", "__call__")


def analyze(source: str) -> Brief:
    """Options, host constants, matched literals and raised errors of *source*."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return Brief()
    brief = Brief()
    host: set[str] = set()
    markers: dict[str, None] = {}
    raises: dict[str, None] = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef):
            for item in node.body:
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) and _public(item.name):
                    opts = _options(item.args)
                    if opts:
                        together = _together(item, {o.name for o in opts})
                        brief.functions.append(
                            Function(f"{node.name}.{item.name}", item.lineno, opts, together)
                        )
        elif isinstance(node, ast.Attribute):
            name = _dotted(node)
            if name and any(name == h or name.endswith("." + h) for h in HOST_CONSTANTS):
                host.add(name)
        elif isinstance(node, ast.Compare):
            for op, right in zip(node.ops, node.comparators, strict=True):
                for side in (node.left, right):
                    if (
                        isinstance(op, ast.In | ast.NotIn | ast.Eq | ast.NotEq)
                        and isinstance(side, ast.Constant)
                        and isinstance(side.value, str)
                        and 0 < len(side.value) <= 40
                    ):
                        markers[side.value] = None
        elif isinstance(node, ast.Call):
            func = node.func
            if isinstance(func, ast.Attribute) and (
                func.attr in MATCH_METHODS
                or (func.attr in RE_FUNCS and _dotted(func.value) in ("re", "regex"))
            ):
                for arg in node.args[:1]:
                    if isinstance(arg, ast.Constant) and isinstance(arg.value, str) and arg.value:
                        markers[arg.value] = None
        elif isinstance(node, ast.Raise) and node.exc is not None:
            exc = node.exc.func if isinstance(node.exc, ast.Call) else node.exc
            name = _dotted(exc)
            if name and name[:1].isupper():
                raises[name] = None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and _public(node.name):
            opts = _options(node.args)
            if opts:
                together = _together(node, {o.name for o in opts})
                brief.functions.append(Function(node.name, node.lineno, opts, together))
    brief.functions = sorted(brief.functions, key=lambda f: -len(f.options))[:MAX_FUNCTIONS]
    brief.host = sorted(host)
    brief.markers = list(markers)[:MAX_MARKERS]
    brief.raises = list(raises)
    return brief


def eval_number(text: str) -> float:
    return float(10**9) if text == "10**9" else float(ast.literal_eval(text))


def edge_values(default: str) -> list[str]:
    """Values worth trying in place of *default* (source text in, source text out)."""
    if default == USUAL:
        return ["None", "0", '""']
    try:
        value = ast.literal_eval(default)
    except (ValueError, SyntaxError):
        return ["None"] if default != "None" else []
    if value is None:
        # tqdm-6 needed an iterable with no len(): a generator.
        return ["a non-default value", "a generator (no len())", "0", '""']
    if isinstance(value, bool):
        return ["3 (a number, if it takes one)", repr(not value)]
    if isinstance(value, int | float):
        return [v for v in (*EDGE_NUMBERS, "None") if v == "None" or eval_number(v) != value]
    if isinstance(value, str):
        return [v for v in (*EDGE_STRINGS, "None") if v == "None" or ast.literal_eval(v) != value]
    if isinstance(value, list | tuple | dict | set):
        return ["an empty one", "one item", "None"]
    return ["None"]


def pairs(function: Function, limit: int = MAX_PAIRS) -> list[dict[str, str]]:
    """Settings with exactly two options off their defaults, every pair of options in turn.

    Not all-pairs rows (allpairspy and the like change many options at once): when one
    value is rejected, the pair that matters is hidden behind the error.
    """
    opts = [o for o in function.options if edge_values(o.default)]
    if len(opts) < 2:
        return []
    values = [edge_values(o.default)[:3] for o in opts]
    index = {o.name: k for k, o in enumerate(opts)}
    # Pairs the code reads together first, with every value of each; then the rest.
    settings: list[dict[str, str]] = []
    known = [(a, b) for a, b in function.together if a in index and b in index]
    for turn in range(2):  # the oddest value of each first, then the next
        for a_name, b_name in known:
            x, y = values[index[a_name]], values[index[b_name]]
            settings.append({a_name: x[turn % len(x)], b_name: y[turn % len(y)]})
            if len(settings) >= limit:
                return settings
    near = {tuple(sorted(p)) for p in function.together}
    # Then the other pairs, least-used options first, so a short list spreads over all.
    left = [
        (i, j)
        for i, j in itertools.combinations(range(len(opts)), 2)
        if tuple(sorted((opts[i].name, opts[j].name))) not in near
    ]
    used = [0] * len(opts)
    order: list[tuple[int, int]] = []
    while left:
        best = min(left, key=lambda p: (used[p[0]] + used[p[1]], p))
        left.remove(best)
        order.append(best)
        used[best[0]] += 1
        used[best[1]] += 1
    for turn in range(max(len(v) for v in values)):
        for i, j in order:
            a, b = values[i], values[j]
            settings.append({opts[i].name: a[turn % len(a)], opts[j].name: b[turn % len(b)]})
            if len(settings) >= limit:
                return settings
    return settings


def brief_text(found: Brief) -> str:
    """The probe brief as prompt text; empty when the code gives nothing to probe."""
    if found.empty():
        return ""
    lines = [
        "Probe pass. Writers miss real bugs by calling the right function with ordinary inputs, "
        "one option at a time. Add tests for the cases below that the file doesn't cover yet. "
        "Work out each expected value from the docstrings and the meaning of the options, "
        "never by copying the code's own formula."
    ]
    for fn in found.functions:
        combos = pairs(fn)
        edges = [f"{o.name}: {', '.join(edge_values(o.default)[:4])}" for o in fn.options]
        lines.append(f"\n{fn.name} (line {fn.line})")
        lines.append(
            "  odd values, each alone with every other option at its default (None included): "
            + "; ".join(e for e in edges if e.split(": ")[1])
        )
        if combos:
            lines.append("  options together (pairs the code reads together come first):")
            lines += ["    " + ", ".join(f"{k}={v}" for k, v in combo.items()) for combo in combos]
    if found.markers:
        listed = ", ".join(json.dumps(m) for m in found.markers)
        lines.append(
            f"\nThe code matches input against {listed}. For each, add a near-miss: input that "
            "contains it in a different position or context (inside another word, at the end, "
            "next to punctuation) and must NOT match, and one that must. Where a pattern captures "
            "a value (a name, a word), use values with odd characters in them: +, ', -, a space, "
            "a dot, é."
        )
    if found.host:
        lines.append(
            f"\nThe result depends on the machine: {', '.join(found.host)}. Patch each with "
            "monkeypatch to the other platform's value (for example os.pathsep ';' and ':', "
            "os.sep '\\\\' and '/') and build the expected value by hand, not from the same constant."
        )
    if found.raises:
        lines.append(
            f"\nThe code raises {', '.join(found.raises)}. Every pytest.raises needs match= on "
            "the message, so a different error of the same type fails the test."
        )
    return "\n".join(lines)


def _ruff() -> list[str] | None:
    exe = shutil.which("ruff")
    if exe:
        return [exe]
    try:
        import ruff  # type: ignore[import-not-found]  # noqa: F401
    except ImportError:
        return None
    return [sys.executable, "-m", "ruff"]


def weak_raises(test_file: Path) -> list[dict[str, Any]] | None:
    """ruff's PT011 / PT012 / PT017 findings in *test_file*; None when ruff isn't installed."""
    command = _ruff()
    if command is None:
        return None
    try:
        done = subprocess.run(  # nosec: B603 - fixed argv, shell=False
            [
                *command,
                "check",
                "--isolated",
                "--select",
                "PT011,PT012,PT017",
                # Every exception type needs match=, not only the broad ones (the default).
                "--config",
                "lint.flake8-pytest-style.raises-require-match-for = ['*']",
                "--output-format",
                "json",
                "--exit-zero",
                str(test_file),
            ],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        found = json.loads(done.stdout or "[]")
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    return [
        {
            "code": f.get("code"),
            "line": (f.get("location") or {}).get("row"),
            "message": f.get("message"),
        }
        for f in found
    ]
