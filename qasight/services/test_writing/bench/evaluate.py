"""Score written tests on a benchmark task: the real fault first, then the rest.

The order is the order of trust:

1. **Real fault detected** (the headline). Tests are kept only if they pass
   all five runs on the fixed code (Meta's TestGen-LLM rule); the task counts
   as detected when one of those fails on the buggy code. No model, no score
   of ours: the bug and its fix come from the project's history.
2. **Standard metrics** on the fixed code: mutmut mutation score, line and
   branch coverage (:mod:`..standard`).
3. **Our overall score** (:mod:`..assess`), as an internal guide only, with
   the score version stamped on it.
"""

from __future__ import annotations

import sys
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .. import standard
from ..runner import FAILING, PASSING, Runner
from .tasks import Workspace

# A strict xfail is a test that the call raises (Pynguin writes every expected exception
# that way): green on fixed when it raises, and an xpass (a failure) on buggy when it no
# longer does. So fault detection counts it as green, like a passing test.
GREEN: frozenset[str] = PASSING | {"xfailed"}


@dataclass
class FaultResult:
    detected: bool
    stable_tests: int  # tests that passed all runs on the fixed code
    flaky_tests: list[str] = field(default_factory=list)
    failing_on_fixed: list[str] = field(default_factory=list)
    detecting: list[str] = field(default_factory=list)  # stable tests that fail on buggy
    only_errors: bool = False  # every detecting test errored rather than failed an assert
    note: str | None = None


def fault_detection(
    workspace: Workspace,
    runner: Runner,
    tests: Sequence[Path],
    *,
    stable_runs: int = standard.STABLE_RUNS,
) -> FaultResult:
    """Defects4J protocol: stable on fixed, then run those tests on buggy."""
    workspace.use("fixed")
    runner.volatile.update(workspace.fixed_files)
    steady = standard.stability(runner, tests, stable_runs, green=GREEN)
    stable = {n for n in steady.stable if not n.startswith("<collect>")}
    first = runner.run(tests)
    failing_fixed = sorted(
        o.nodeid for o in first.outcomes if o.status not in GREEN and o.nodeid not in steady.flaky
    )
    if not stable:
        note = (
            "no test passed all runs on the fixed code"
            if first.reported
            else "tests did not run: " + _why_not_run(first)
        )
        return FaultResult(False, 0, steady.flaky, failing_fixed, note=note)
    workspace.use("buggy")
    try:
        on_buggy = runner.run(tests)
    finally:
        workspace.use("fixed")
    if not on_buggy.reported:
        # Collection broke on the buggy code (an import error, a crash): every test fails.
        return FaultResult(
            True,
            len(stable),
            steady.flaky,
            failing_fixed,
            detecting=sorted(stable),
            only_errors=True,
            note="the tests could not even run on the buggy code",
        )
    status = {o.nodeid: o.status for o in on_buggy.outcomes}
    broke = any(n.startswith("<collect>") for n in status)
    # A test that vanished because its file no longer imports counts as an error.
    for name in stable:
        if name not in status and broke:
            status[name] = "error"
    detecting = sorted(n for n in stable if status.get(n) in FAILING)
    errors = [n for n in detecting if status[n] == "error"]
    return FaultResult(
        bool(detecting),
        len(stable),
        steady.flaky,
        failing_fixed,
        detecting=detecting,
        only_errors=bool(detecting) and len(errors) == len(detecting),
    )


def _why_not_run(run: Any) -> str:
    """The run's own reason, so a broken environment is recorded as one."""
    if run.timed_out:
        return "timed out"
    lines = [line.strip() for line in str(run.output).splitlines() if line.strip()]
    errors = [line for line in lines if "Error" in line or line.startswith(("E ", "ERROR"))]
    return ((errors or lines or ["no output"])[-1])[:200]


def gold_check(workspace: Workspace, runner: Runner) -> dict[str, Any]:
    """The developers' own test must pass on fixed and fail on buggy, or the task is broken."""
    before = {
        p: p.read_text(encoding="utf-8") if p.is_file() else None for p in workspace.gold_tests
    }
    for path, text in workspace.gold_tests.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    runner.volatile.update(workspace.gold_tests)
    # The named bug-revealing tests when known, else the whole gold files.
    targets = [workspace.root / i for i in workspace.gold_test_ids] or list(workspace.gold_tests)
    try:
        found = fault_detection(workspace, runner, targets, stable_runs=2)
    finally:
        for path, old in before.items():
            if old is None:
                path.unlink(missing_ok=True)
            else:
                path.write_text(old, encoding="utf-8")
    ok = found.detected and not found.failing_on_fixed
    data = asdict(found)
    if not ok and not data.get("note"):
        # Say why, so an unreproducible task is recorded with a reason.
        if found.failing_on_fixed:
            data["note"] = "gold test fails on the fixed code: " + ", ".join(
                found.failing_on_fixed[:3]
            )
        elif not found.detected:
            data["note"] = "gold test passes on the buggy code too"
    return {"ok": ok, **data}


def assess_tests(
    root: Path,
    target: Path,
    test_file: Path,
    runner: Runner,
    *,
    related: Sequence[Path] = (),
    fixed_source: str | None = None,
    progress: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Our overall score for an existing test file (the same as ``--assess``)."""
    from .. import checks
    from ..assess import Assessor
    from ..mutation import make_hard_mutants, make_mutants, make_unseen_mutants, restore_leftover
    from ..score_version import stamp

    restore_leftover(target)
    source = target.read_text(encoding="utf-8")
    rel = target.resolve().relative_to(root.resolve()).as_posix()
    first = make_mutants(source, salt=rel)
    hard = make_hard_mutants(source, salt=rel, avoid=[m.source for m in first])
    unseen = make_unseen_mutants(source, avoid=[m.source for m in [*first, *hard]])
    runner.volatile.update({target, test_file})
    run = runner.run([test_file])
    doubts = sorted({o.name for o in run.failing() if not o.nodeid.startswith("<collect>")})
    doubts += [d.test for d in checks.doubts(test_file.read_text(encoding="utf-8"))]
    result = Assessor(
        target_path=target,
        target_source=source,
        test_file=test_file,
        related=list(related),
        runner=runner,
        progress=progress or (lambda m: print(f"[assess] {m}", file=sys.stderr)),  # noqa: T201
    ).assess(
        held=[m for m in first if m.held_out],
        hard_held=[m for m in hard if m.held_out],
        unseen=unseen,
        fixed_source=fixed_source,
        doubts=sorted(set(doubts)),
    )
    return {**result.to_dict(), **stamp()}


@dataclass
class TaskScore:
    suite: str
    task: str
    group: str
    split: str | None
    solver: str
    fault: FaultResult | None
    standard: dict[str, Any] | None
    overall: dict[str, Any] | None
    tests_file: str | None
    tokens: int = 0
    cost_usd: float | None = None
    seconds: float = 0.0
    error: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["detected"] = bool(self.fault and self.fault.detected)
        return data
