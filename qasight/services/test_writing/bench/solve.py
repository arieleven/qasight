"""Who writes the tests for a task, and one task end to end.

Solvers:

``qasight``
    Our pipeline at a chosen level and model (or ``writer+hunter`` mix).
``pynguin``
    Pynguin (se2p/pynguin), the standard search-based test generator for
    Python: the no-model baseline every LLM result should beat. It needs
    Python 3.10+ and imports the module, so it runs where the code runs.
``gold``
    The developers' own bug-revealing tests: the ceiling, and a check that
    the task and the scoring work (it should score close to 100% detected).

:func:`run_task` prepares the workspace, lets the solver write, then scores
(:mod:`.evaluate`). It never raises for one task: an error is kept on the
task's score, so one broken environment can't hide the rest of a run.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..runner import Runner
from . import evaluate
from .tasks import BenchTask, Suite, Workspace

SOLVERS = ("qasight", "pynguin", "gold")


@dataclass
class SolveOptions:
    solver: str = "qasight"
    level: str = "review"
    steps: tuple[str, ...] = ()
    # Built by the caller (the CLI owns provider set-up): writer, reviewer, hunter.
    providers: tuple[Any, Any, Any] | None = None
    model_label: str = ""
    pynguin: str = "pynguin"
    pynguin_seconds: int = 60
    standard: bool = True
    mutation: bool = True
    assess: bool = True
    keep_tests: Path | None = None  # copy each written test file here
    progress: Callable[[str], None] = field(default=lambda _m: None)


def _module_name(task: BenchTask) -> str:
    return task.target.removesuffix(".py").replace("/", ".")


def write_qasight(
    task: BenchTask, ws: Workspace, runner: Runner, opts: SolveOptions
) -> tuple[Path | None, dict[str, Any]]:
    from ..pipeline import Options, Pipeline

    if not opts.providers:
        raise ValueError("the qasight solver needs a model")
    writer, reviewer, hunter = opts.providers
    options = Options(
        target=task.target,
        root=ws.root,
        level=opts.level,
        steps=opts.steps,
        force=True,
        # The bench scores with the standard tools; skip our score inside the run.
        assess=False,
    )
    result = Pipeline(
        options,
        writer=writer,
        reviewer=reviewer,
        hunter=hunter,
        runner=runner,
        progress=opts.progress,
    ).run()
    data = result.to_dict()
    out = ws.root / result.out if result.out else None
    return (out if out and out.is_file() else None), data


def write_pynguin(
    task: BenchTask, ws: Workspace, opts: SolveOptions
) -> tuple[Path | None, dict[str, Any]]:
    exe = shutil.which(opts.pynguin) or opts.pynguin
    out_dir = ws.root.parent / "pynguin-out"
    env = dict(os.environ, PYNGUIN_DANGER_AWARE="1", PYTHONPATH=str(ws.root))
    started = time.monotonic()
    try:
        done = subprocess.run(  # nosec: B603 - fixed argv, shell=False
            [
                exe,
                "--project-path",
                str(ws.root),
                "--module-name",
                _module_name(task),
                "--output-path",
                str(out_dir),
                "--maximum-search-time",
                str(opts.pynguin_seconds),
            ],
            cwd=ws.root,
            env=env,
            capture_output=True,
            text=True,
            timeout=opts.pynguin_seconds * 4 + 120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, {"error": f"pynguin did not run: {exc}"}
    produced = sorted(out_dir.glob("test_*.py"))
    if not produced:
        tail = (done.stdout + done.stderr).strip().splitlines()[-3:]
        return None, {"error": "pynguin wrote no tests: " + " / ".join(tail)[:300]}
    tests_dir = ws.root / "tests"
    tests_dir.mkdir(exist_ok=True)
    dest = tests_dir / f"test_{Path(task.target).stem}_pynguin.py"
    shutil.copy2(produced[0], dest)
    return dest, {"seconds": round(time.monotonic() - started, 1)}


def write_gold(ws: Workspace) -> tuple[list[Path], dict[str, Any]]:
    for path, text in ws.gold_tests.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return list(ws.gold_tests), {}


def run_task(
    suite: Suite, task: BenchTask, opts: SolveOptions, split: str | None = None
) -> evaluate.TaskScore:
    """Prepare, write, score one task; errors stay on the score."""
    started = time.monotonic()
    score = evaluate.TaskScore(
        suite=task.suite,
        task=task.id,
        group=task.group,
        split=split,
        solver=opts.solver
        if opts.solver != "qasight"
        else f"qasight:{opts.model_label}:{opts.level}",
        fault=None,
        standard=None,
        overall=None,
        tests_file=None,
    )
    try:
        with suite.prepare(task) as ws, ws.runner() as runner:
            runner.volatile.update(ws.fixed_files)
            tests: list[Path]
            if opts.solver == "gold":
                tests, info = write_gold(ws)
                if ws.gold_test_ids:
                    tests = [ws.root / i for i in ws.gold_test_ids]
            elif opts.solver == "pynguin":
                one, info = write_pynguin(task, ws, opts)
                tests = [one] if one else []
            else:
                one, info = write_qasight(task, ws, runner, opts)
                tests = [one] if one else []
                score.tokens = int((info.get("tokens") or {}).get("total") or 0)
                score.cost_usd = info.get("cost_usd")
                score.meta["run"] = {
                    k: info.get(k)
                    for k in ("quality", "quality_hard", "level", "model", "by_model")
                }
            if info.get("error"):
                score.error = str(info["error"])
            if not tests:
                score.error = score.error or "no tests were written"
                return score
            file_tests = [t for t in tests if t.is_file()]
            score.tests_file = (
                str(file_tests[0].relative_to(ws.root)) if file_tests else str(tests[0])
            )
            if opts.keep_tests and file_tests:
                keep = opts.keep_tests / task.id
                keep.mkdir(parents=True, exist_ok=True)
                for path in file_tests:
                    shutil.copy2(path, keep / path.name)
            score.fault = evaluate.fault_detection(ws, runner, tests)
            ws.use("fixed")
            if opts.standard and file_tests:
                from .. import standard

                score.standard = standard.measure(
                    runner, ws.target, file_tests, mutation=opts.mutation, stable_runs=0
                ).to_dict()
            if opts.assess and file_tests:
                score.overall = evaluate.assess_tests(
                    ws.root, ws.target, file_tests[0], runner, progress=opts.progress
                )
    except Exception as exc:  # noqa: BLE001 - one task's failure must not end the run
        score.error = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        score.seconds = round(time.monotonic() - started, 1)
    return score
