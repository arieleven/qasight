"""Property-based tests with Hypothesis: the ghostwriter engine and the Claude property pass.

The missed-bug study (2026-12-06) found that writers call the right function with
ordinary inputs: a ``+`` inside a word, an apostrophe, two options at once. That
is what property-based testing searches for, and Hypothesis (MPL-2.0) already
does it well, so QASight runs it instead of building its own input generator.

``hypothesis`` engine (no model)
    ``hypothesis.extra.ghostwriter.magic`` writes a property test for every
    public function and class of the module: round trips it spots, otherwise a
    fuzz test that the call does not crash. Tests that fail on the current code
    are taken out of the file and listed (each is a crash on some input: a bug,
    or an input the code rejects by design).
``--properties`` (with ``claude-code``)
    A second Claude Code pass adds property tests with real oracles, starting
    from the ghostwriter's skeleton. The model knows what should hold; Hypothesis
    finds the input that breaks it.

Every ``@given`` test gets a pinned ``settings`` (derandomized, no example
database, no deadline): the same file finds the same inputs on every run, so the
benchmark's five stability runs and the buggy/fixed comparison stay fair, and
nothing is written to ``.hypothesis/``.
"""

from __future__ import annotations

import ast
import os
import re
import subprocess
from pathlib import Path
from typing import Final

from .runner import PASSING, Runner

PIN_NAME: Final[str] = "_qasight_settings"
PIN_LINES: Final[str] = (
    "from hypothesis import HealthCheck, settings\n\n"
    f"{PIN_NAME} = settings(\n"
    "    derandomize=True, database=None, deadline=None, suppress_health_check=list(HealthCheck)\n"
    ")\n"
)
INSTALL_HINT: Final[str] = "pip install 'hypothesis[cli]' (the ghostwriter needs black)"
_GHOSTWRITE: Final[str] = """
import importlib, sys
sys.path.insert(0, {root!r})
from hypothesis.extra import ghostwriter
module = importlib.import_module({module!r})
sys.stdout.write(ghostwriter.magic(module, style="pytest"))
"""


def _tidy(source: str) -> str:
    """At most two blank lines in a row (black's rule) after lines were added or taken out."""
    return re.sub(r"\n{4,}", "\n\n\n", source)


def module_name(target: str) -> str:
    """``src/pkg/mod.py`` -> ``pkg.mod``; ``pkg/__init__.py`` -> ``pkg``."""
    parts = list(Path(target.removesuffix(".py")).parts)
    if parts and parts[0] == "src":
        parts = parts[1:]
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _python(python: str, args: list[str], cwd: Path, timeout_s: float) -> tuple[int, str, str]:
    try:
        done = subprocess.run(  # nosec: B603 - fixed argv, shell=False
            [python, *args],
            cwd=cwd,
            env=dict(os.environ, PYTHONPATH=str(cwd)),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, "", str(exc)
    return done.returncode, done.stdout, done.stderr


def ensure(python: str, root: Path, *, install: bool) -> str | None:
    """None when *python* can import the ghostwriter; else why not.

    With *install* (a throwaway benchmark environment) a missing Hypothesis is
    installed first; a user's own environment is never changed behind their back.
    """
    probe = ["-c", "import hypothesis.extra.ghostwriter"]
    if _python(python, probe, root, 120)[0] == 0:
        return None
    if not install:
        return f"Hypothesis isn't installed for {python}: {INSTALL_HINT}"
    code, out, err = _python(python, ["-m", "pip", "install", "-q", "hypothesis[cli]"], root, 900)
    if code != 0 or _python(python, probe, root, 120)[0] != 0:
        return "could not install Hypothesis: " + (err or out).strip()[-300:]
    return None


def ghostwrite(
    python: str, root: Path, target: str, *, timeout_s: float = 600.0
) -> tuple[str | None, str | None]:
    """(test source, None) from the ghostwriter, or (None, why not)."""
    script = _GHOSTWRITE.format(root=str(root), module=module_name(target))
    code, out, err = _python(python, ["-c", script], root, timeout_s)
    if code != 0 or "def test_" not in out:
        return None, "the ghostwriter wrote nothing: " + (err or out).strip()[-300:]
    return out, None


def _is_call_to(node: ast.expr, name: str) -> bool:
    func = node.func if isinstance(node, ast.Call) else node
    if isinstance(func, ast.Attribute):
        return func.attr == name
    return isinstance(func, ast.Name) and func.id == name


def pin(source: str) -> str:
    """Pin every ``@given`` test that has no ``@settings`` of its own; idempotent.

    Per test rather than a loaded profile, so the rest of the project's suite
    keeps its own Hypothesis settings.
    """
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return source
    lines = source.splitlines(keepends=True)
    inserts: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) or not node.decorator_list:
            continue
        decorators = node.decorator_list
        if not any(_is_call_to(d, "given") for d in decorators):
            continue
        if any(_is_call_to(d, "settings") or _is_call_to(d, PIN_NAME) for d in decorators):
            continue
        first = min(d.lineno for d in decorators)
        indent = lines[first - 1][: len(lines[first - 1]) - len(lines[first - 1].lstrip())]
        inserts.append((first - 1, f"{indent}@{PIN_NAME}\n"))
    if not inserts:
        return source
    if f"{PIN_NAME} = settings(" not in source:
        heads = [
            n
            for n in tree.body
            if isinstance(n, ast.Import | ast.ImportFrom)
            or (isinstance(n, ast.Expr) and isinstance(n.value, ast.Constant))
        ]
        lead: list[ast.stmt] = []
        for n in tree.body:
            if n not in heads:
                break
            lead.append(n)
        after = (lead[-1].end_lineno or 0) if lead else 0
        inserts.append((after, "\n" + PIN_LINES + "\n"))
    for index, text in sorted(inserts, key=lambda item: item[0], reverse=True):
        lines.insert(index, text)
    return _tidy("".join(lines))


def drop_tests(source: str, names: set[str]) -> str:
    """*source* without the top-level test functions named in *names*."""
    tree = ast.parse(source)
    lines = source.splitlines(keepends=True)
    spans: list[tuple[int, int]] = []
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name in names:
            start = min([node.lineno, *(d.lineno for d in node.decorator_list)])
            spans.append((start - 1, node.end_lineno or node.lineno))
    for start, end in sorted(spans, reverse=True):
        del lines[start:end]
    return _tidy("".join(lines))


def keep_passing(runner: Runner, path: Path) -> tuple[int, dict[str, str]]:
    """Run *path*; take out the tests that fail on the current code.

    Returns (tests left, {failing test: the start of its failure}).
    """
    result = runner.run([path])
    failing = {
        o.name: o.message.strip().splitlines()[-1][:300] if o.message.strip() else o.status
        for o in result.outcomes
        if o.status not in PASSING and o.status != "skipped" and not o.nodeid.startswith("<")
    }
    if failing:
        path.write_text(drop_tests(path.read_text(encoding="utf-8"), set(failing)), "utf-8")
    passed = sum(1 for o in result.outcomes if o.status in PASSING)
    return passed, failing
