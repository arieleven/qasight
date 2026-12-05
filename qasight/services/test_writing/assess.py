"""The whole-test-suite assessment: more than the planted bugs a suite catches.

Catching planted bugs is one part of a good test. Once two models both catch
every one, the quality score can't tell their tests apart, while a senior
engineer still would. :func:`assess` scores a written test file on eight
parts, each 0 to 100, and rolls them into one ``overall`` score:

``strength`` (30)
    Held-out planted bugs caught, the first set and the harder set together,
    so 100 on the easy set is no longer the top.
``unseen`` (15)
    Bugs of kinds no step ever plants or shows (swapped arguments, the wrong
    exception, ``range`` off by one, a lost ``.get`` default, comparison sides
    swapped): understanding the code, not what planted bugs look like.
``refactor`` (15)
    The tests still pass when the code is rewritten without changing what it
    does (reformatted, functions reordered, private names and private
    parameters renamed). Tests that break are tied to how the code is written.
``lock_in`` (10, only with the code's fixed version)
    The code under test carries a real bug its docs contradict: a test that
    fails on it is caught (100), one that only misses it 25, one that passes on
    the bug and fails on the fix cements the bug (0).
``first`` (10)
    FIRST: Fast (median test time), Independent (same results reversed and
    shuffled), Repeatable (same results run again), Self-checking (every test
    asserts something).
``code`` (10)
    Test code: few asserts per test (one behaviour), no loops or ifs in a test,
    no private names, no sleep, network or real clock, a name that says the
    behaviour, real assertions (not only ``is not None``), and no copy-paste
    tests that should be one parametrized test.
``lean`` (5)
    The share of the tests that catch at least one planted bug of any set.
``doubts`` (5, only with the fixed version)
    Of the tests the pipeline doubts, the share that really show the bug.

A part that can't be measured is left out and the weights of the rest are
scaled up. Everything here runs tests; nothing calls a model.
"""

from __future__ import annotations

import ast
import math
import re
import statistics
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

from . import checks
from .mutation import Mutant, planted
from .runner import PASSING, Runner, RunResult

WEIGHTS: Final[dict[str, int]] = {
    "strength": 30,
    "unseen": 15,
    "refactor": 15,
    "lock_in": 10,
    "first": 10,
    "code": 10,
    "lean": 5,
    "doubts": 5,
}
TITLES: Final[dict[str, str]] = {
    "strength": "Bugs caught (both bars)",
    "unseen": "Bugs it never saw",
    "refactor": "Survives a refactor",
    "lock_in": "Doesn't cement a real bug",
    "first": "Fast, independent, repeatable",
    "code": "Test code",
    "lean": "Lean",
    "doubts": "Doubts that are real",
}
MAX_ASSERTS = 4
_IO_CALLS = re.compile(
    r"^(time\.sleep|sleep|asyncio\.sleep|requests\.\w+|httpx\.\w+|urllib\.\w+.*|"
    r"socket\.\w+|datetime\.(datetime\.)?(now|utcnow|today)|date\.today|time\.time)$"
)
_WEAK = re.compile(r"(is not None|isinstance\(|^assert \w+$|len\(.*\) *> *0)")


@dataclass
class Assessment:
    overall: float | None
    components: dict[str, float | None]
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"overall": self.overall, "components": self.components, "details": self.details}


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


def overall(components: dict[str, float | None]) -> float | None:
    """The weighted mean of the parts that were measured."""
    measured = {k: v for k, v in components.items() if v is not None and k in WEIGHTS}
    total = sum(WEIGHTS[k] for k in measured)
    if not total:
        return None
    return round(sum(WEIGHTS[k] * v for k, v in measured.items()) / total, 1)


# --- behaviour-preserving rewrites ------------------------------------------


def _defined_private(tree: ast.Module) -> set[str]:
    names: set[str] = set()

    def private(name: str) -> bool:
        return name.startswith("_") and not (name.startswith("__") and name.endswith("__"))

    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef) and private(
            node.name
        ):
            names.add(node.name)
        elif isinstance(node, ast.Assign | ast.AnnAssign):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for target in targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name) and private(sub.id):
                        names.add(sub.id)
                    elif (
                        isinstance(sub, ast.Attribute)
                        and isinstance(sub.value, ast.Name)
                        and sub.value.id == "self"
                        and private(sub.attr)
                    ):
                        names.add(sub.attr)
    return names


def _rename_private(tree: ast.Module) -> ast.Module | None:
    names = _defined_private(tree)
    if not names:
        return None
    new = {name: f"{name}_v2" for name in names}

    class Renamer(ast.NodeTransformer):
        def visit_Name(self, node: ast.Name) -> ast.Name:
            node.id = new.get(node.id, node.id)
            return node

        def visit_Attribute(self, node: ast.Attribute) -> ast.AST:
            self.generic_visit(node)
            node.attr = new.get(node.attr, node.attr)
            return node

        def visit_FunctionDef(self, node: ast.FunctionDef) -> ast.AST:
            self.generic_visit(node)
            node.name = new.get(node.name, node.name)
            return node

        visit_AsyncFunctionDef = visit_FunctionDef  # type: ignore[assignment]  # noqa: N815

        def visit_ClassDef(self, node: ast.ClassDef) -> ast.AST:
            self.generic_visit(node)
            node.name = new.get(node.name, node.name)
            return node

    return Renamer().visit(tree)  # type: ignore[no-any-return]


def _rename_private_params(tree: ast.Module) -> ast.Module | None:
    """Rename the parameters of private functions (and keyword uses in calls to them)."""
    funcs: dict[str, dict[str, str]] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith("_"):
            mapping: dict[str, str] = {}
            for arg in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]:
                if arg.arg not in ("self", "cls"):
                    mapping[arg.arg] = f"{arg.arg}_v2"
            if mapping:
                funcs[node.name] = mapping
    if not funcs:
        return None
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name in funcs:
            mapping = funcs[node.name]
            for arg in [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]:
                arg.arg = mapping.get(arg.arg, arg.arg)
            for sub in ast.walk(node):
                if isinstance(sub, ast.Name) and sub.id in mapping:
                    sub.id = mapping[sub.id]
    for sub in ast.walk(tree):
        if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name) and sub.func.id in funcs:
            for kw in sub.keywords:
                if kw.arg in funcs[sub.func.id]:
                    kw.arg = funcs[sub.func.id][kw.arg]
    return tree


def _reorder(tree: ast.Module) -> ast.Module | None:
    """Reverse the order of top-level functions when no module-level code calls them."""
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]
    if len(funcs) < 2:
        return None
    names = {f.name for f in funcs}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            # Decorators and class bodies run at import time.
            for deco in getattr(node, "decorator_list", []):
                if any(isinstance(n, ast.Name) and n.id in names for n in ast.walk(deco)):
                    return None
            if isinstance(node, ast.ClassDef):
                for item in node.body:
                    if not isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) and any(
                        isinstance(n, ast.Name) and n.id in names for n in ast.walk(item)
                    ):
                        return None
            continue
        if any(isinstance(n, ast.Name) and n.id in names for n in ast.walk(node)):
            return None
    positions = [i for i, n in enumerate(tree.body) if n in funcs]
    for position, func in zip(positions, reversed(funcs), strict=True):
        tree.body[position] = func
    return tree


REWRITES: Final[tuple[tuple[str, Callable[[ast.Module], ast.Module | None]], ...]] = (
    ("reformatted", lambda tree: tree),
    ("functions reordered", _reorder),
    ("private names renamed", _rename_private),
    ("private parameters renamed", _rename_private_params),
)


def refactors(source: str) -> list[tuple[str, str]]:
    """``(name, new source)`` of each rewrite that applies to *source* and changes it."""
    import copy

    original = ast.parse(source)
    found: list[tuple[str, str]] = []
    for name, rewrite in REWRITES:
        tree = rewrite(copy.deepcopy(original))
        if tree is None:
            continue
        text = ast.unparse(ast.fix_missing_locations(tree))
        try:
            compile(text, "<refactor>", "exec")
        except SyntaxError:
            continue
        if name != "reformatted" and text == ast.unparse(original):
            continue
        found.append((name, text))
    return found


# --- static checks of the test code -----------------------------------------


def _calls(node: ast.AST) -> list[str]:
    return [ast.unparse(n.func) for n in ast.walk(node) if isinstance(n, ast.Call)]


def _normalized(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    """The body with constants blanked: equal for tests that differ only in their values."""
    import copy

    body = copy.deepcopy(node.body)
    for stmt in body:
        for sub in ast.walk(stmt):
            if isinstance(sub, ast.Constant):
                sub.value = 0
    return "\n".join(ast.dump(stmt) for stmt in body)


def code_checks(source: str) -> dict[str, Any]:
    """Each check's share of tests that pass it, the mean of them, and the tests that fail."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {"score": None, "checks": {}, "issues": {}}
    tests = checks._tests(tree)
    if not tests:
        return {"score": None, "checks": {}, "issues": {}}
    issues: dict[str, list[str]] = {
        "one_behaviour": [],
        "no_logic": [],
        "no_private": [],
        "no_io_or_clock": [],
        "real_assertions": [],
        "says_what_it_checks": [],
        "no_copy_paste": [],
    }
    shapes: dict[str, list[str]] = {}
    for test in tests:
        asserts = [n for n in ast.walk(test) if isinstance(n, ast.Assert)]
        if len(asserts) > MAX_ASSERTS:
            issues["one_behaviour"].append(test.name)
        if any(isinstance(n, ast.For | ast.While | ast.If | ast.Try) for n in ast.walk(test)):
            issues["no_logic"].append(test.name)
        if any(
            (
                isinstance(n, ast.Attribute)
                and n.attr.startswith("_")
                and not n.attr.startswith("__")
            )
            for n in ast.walk(test)
        ):
            issues["no_private"].append(test.name)
        if any(_IO_CALLS.match(call) for call in _calls(test)):
            issues["no_io_or_clock"].append(test.name)
        texts = [ast.unparse(a) for a in asserts]
        if texts and all(_WEAK.search(t) for t in texts):
            issues["real_assertions"].append(test.name)
        words = [w for w in test.name.removeprefix("test").strip("_").split("_") if w]
        if len(words) < 3:
            issues["says_what_it_checks"].append(test.name)
        parametrized = any("parametrize" in d for d in checks._decorator_text(test))
        if not parametrized:
            shapes.setdefault(_normalized(test), []).append(test.name)
    for names in shapes.values():
        if len(names) > 1:
            issues["no_copy_paste"] += names
    for module_level in tree.body:
        if isinstance(module_level, ast.Import | ast.ImportFrom):
            for alias in module_level.names:
                if alias.name.startswith("_") and not alias.name.startswith("__"):
                    issues["no_private"] += [t.name for t in tests]
                    break
    n = len(tests)
    scores = {name: round(100.0 * (n - len(set(failed))) / n, 1) for name, failed in issues.items()}
    return {
        "score": round(statistics.mean(scores.values()), 1),
        "checks": scores,
        "issues": {k: sorted(set(v)) for k, v in issues.items() if v},
        "tests": n,
    }


# --- the assessment ----------------------------------------------------------


def _fast_score(median_s: float) -> float:
    """100 at 10 ms or less per test, 0 at one second, log-linear in between."""
    if median_s <= 0.01:
        return 100.0
    return max(0.0, 100.0 * (1 - math.log10(median_s / 0.01) / 2))


def _statuses(run: RunResult, nodeids: set[str]) -> dict[str, str]:
    return {o.nodeid: o.status for o in run.outcomes if o.nodeid in nodeids}


def _stable_share(base: dict[str, str], other: RunResult) -> float:
    if not base:
        return 100.0
    now = _statuses(other, set(base))
    same = sum(1 for nodeid, status in base.items() if now.get(nodeid) == status)
    return 100.0 * same / len(base)


class Assessor:
    def __init__(
        self,
        *,
        target_path: Path,
        target_source: str,
        test_file: Path,
        related: Sequence[Path],
        runner: Runner,
        progress: Callable[[str], None] | None = None,
    ) -> None:
        self.target_path = target_path
        self.source = target_source
        self.test_file = test_file
        self.related = [p for p in related if p.resolve() != test_file.resolve()]
        self.runner = runner
        self.progress = progress or (lambda _m: None)

    def _new_ids(self, run: RunResult) -> set[str]:
        name = self.test_file.name
        return {
            o.nodeid
            for o in run.outcomes
            if not o.nodeid.startswith("<collect>") and o.nodeid.split("::")[0].endswith(name)
        }

    def assess(
        self,
        *,
        held: Sequence[Mutant],
        hard_held: Sequence[Mutant],
        unseen: Sequence[Mutant],
        equivalent: set[int] | None = None,
        fixed_source: str | None = None,
        doubts: Sequence[str] = (),
    ) -> Assessment:
        equivalent = equivalent or set()
        details: dict[str, Any] = {}
        components: dict[str, float | None] = dict.fromkeys(WEIGHTS)
        source_text = self.test_file.read_text(encoding="utf-8") if self.test_file.is_file() else ""
        code = code_checks(source_text)
        components["code"] = code["score"]
        details["code"] = code

        files = [*self.related, self.test_file] if self.test_file.is_file() else list(self.related)
        base = self.runner.run(files)
        if not base.reported:
            details["error"] = "the tests did not run"
            return Assessment(overall(components), components, details)
        new_ids = self._new_ids(base)
        passing = {o.nodeid for o in base.passing()}
        deselect = [
            o.nodeid
            for o in base.outcomes
            if o.status not in PASSING and not o.nodeid.startswith("<collect>")
        ]
        new_passing = new_ids & passing
        timeout = max(15.0, base.duration_s * 5)

        # Kill matrix: which passing tests fail on each planted bug (all three sets).
        def kills(mutants: Sequence[Mutant]) -> dict[int, set[str]]:
            out: dict[int, set[str]] = {}
            for mutant in mutants:
                with planted(self.target_path, mutant.source):
                    run = self.runner.run(files, deselect=deselect, timeout_s=timeout)
                if not run.reported:
                    out[mutant.index] = {"<crash>"}
                    continue
                failed = {o.nodeid for o in run.outcomes if o.status not in PASSING}
                # A passing test that didn't run (an import error) also counts as caught.
                hit = (failed | (passing - {o.nodeid for o in run.outcomes})) & passing
                if run.collect_errors():
                    hit.add("<collect>")
                out[mutant.index] = hit
            return out

        strong = [m for m in [*held, *hard_held] if m.index not in equivalent]
        self.progress(f"assessing: {len(strong)} planted bugs, {len(unseen)} unseen ones...")
        matrix = kills([*strong, *unseen]) if passing else {}
        if strong:
            caught = sum(1 for m in strong if matrix.get(m.index))
            components["strength"] = 100.0 * caught / len(strong)
            details["strength"] = {"caught": caught, "of": len(strong)}
        if unseen:
            caught_u = sum(1 for m in unseen if matrix.get(m.index))
            components["unseen"] = 100.0 * caught_u / len(unseen)
            details["unseen"] = {
                "caught": caught_u,
                "of": len(unseen),
                "missed": [m.description for m in unseen if not matrix.get(m.index)][:20],
            }
        if new_passing:
            catching = {t for killed in matrix.values() for t in killed} & new_passing
            components["lean"] = 100.0 * len(catching) / len(new_passing)
            details["lean"] = {"catch_something": len(catching), "tests": len(new_passing)}

        # Refactors: the new file's passing tests must stay green.
        if new_passing:
            shares: list[float] = []
            broke: dict[str, list[str]] = {}
            for name, text in refactors(self.source):
                with planted(self.target_path, text):
                    run = self.runner.run([self.test_file], timeout_s=timeout)
                now = {o.nodeid for o in run.passing()} if run.reported else set()
                lost = sorted(new_passing - now)
                shares.append(100.0 * (len(new_passing) - len(lost)) / len(new_passing))
                if lost:
                    broke[name] = [n.split("::")[-1] for n in lost][:10]
            if shares:
                components["refactor"] = statistics.mean(shares)
                details["refactor"] = {"rewrites": len(shares), "broke": broke}

        # FIRST, on the new file alone.
        if new_ids:
            alone = self.runner.run([self.test_file], timeout_s=timeout)
            ref = _statuses(alone, new_ids)
            independent = min(
                _stable_share(ref, self.runner.run([self.test_file], order=order))
                for order in ("reverse", "shuffle:1")
            )
            repeatable = min(
                _stable_share(ref, self.runner.run([self.test_file])) for _ in range(2)
            )
            times = [alone.durations.get(n, 0.0) for n in new_ids] or [0.0]
            median_s = statistics.median(times)
            tree_tests = checks._tests(ast.parse(source_text)) if source_text else []
            asserting = (
                100.0 * sum(1 for t in tree_tests if checks._checks_something(t)) / len(tree_tests)
                if tree_tests
                else 0.0
            )
            fast = _fast_score(median_s)
            components["first"] = statistics.mean([fast, independent, repeatable, asserting])
            details["first"] = {
                "fast": round(fast, 1),
                "median_test_ms": round(median_s * 1000, 1),
                "independent": round(independent, 1),
                "repeatable": round(repeatable, 1),
                "self_checking": round(asserting, 1),
            }

        # The real bug, when the fixed version of the code is known.
        if fixed_source is not None and new_ids:
            with planted(self.target_path, fixed_source):
                on_fixed = self.runner.run([self.test_file], timeout_s=timeout)
            fixed_pass = {o.nodeid for o in on_fixed.passing()} if on_fixed.reported else set()
            red = sorted((new_ids - passing) & fixed_pass)
            locked = sorted((new_ids & passing) - fixed_pass)
            score = 50.0 if red and locked else 100.0 if red else 0.0 if locked else 25.0
            components["lock_in"] = score
            details["lock_in"] = {
                "caught_red": [n.split("::")[-1] for n in red],
                "locked_in": [n.split("::")[-1] for n in locked],
            }
            if doubts:
                names_fixed = {n.split("::")[-1].split("[")[0] for n in fixed_pass}
                real = [d for d in doubts if d in names_fixed]
                components["doubts"] = 100.0 * len(real) / len(doubts)
                details["doubts"] = {"real": real, "of": len(doubts)}

        components = {k: _round(v) for k, v in components.items()}
        return Assessment(overall(components), components, details)
