"""Who writes the tests for a task, and one task end to end.

Solvers:

``qasight``
    Our pipeline at a chosen level and model (or ``writer+hunter`` mix).
``claude-code``
    Plain Claude Code as an agent, on the plan login: told to write tests for
    the file and run them, nothing else. It scores 87.8% (Opus 5.5) on
    SWT-bench Verified, so it is the bar our pipeline has to beat.
``coverup``
    CoverUp (plasma-umass/coverup, Apache 2.0), the open coverage-guided LLM
    test generator. It calls the Anthropic or OpenAI API itself, so it runs
    only with ``ANTHROPIC_API_KEY`` (or ``OPENAI_API_KEY``) set, never through
    the plan login, and needs Python 3.10+ like the project.
``pynguin``
    Pynguin (se2p/pynguin), the standard search-based test generator for
    Python: the no-model baseline every LLM result should beat. It imports
    the module, so it runs where the code runs: on a Docker task, inside the
    task's image or a Python 3.10 side image (:mod:`.pynguin_docker`).
``hypothesis``
    Hypothesis' ghostwriter (MPL-2.0): property tests with no model. With
    ``claude-code``, ``properties`` adds a pass where Claude writes the
    properties (label ``+properties``). Both install Hypothesis into the task's
    throwaway environment when it is missing.
``gold``
    The developers' own bug-revealing tests: the ceiling, and a check that
    the task and the scoring work (it should score close to 100% detected).

:func:`run_task` prepares the workspace, lets the solver write, then scores
(:mod:`.evaluate`). It never raises for one task: an error is kept on the
task's score, so one broken environment can't hide the rest of a run.
"""

from __future__ import annotations

import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from .. import engines, levels
from ..runner import Runner
from . import evaluate
from .tasks import BenchTask, Suite, Workspace

SOLVERS = (*engines.ENGINES_BY_ID, "gold", "saved")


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
    pynguin_mode: str = "auto"  # Docker tasks: auto, image (task's own) or side (Python 3.10)
    agent_model: str = ""  # claude-code / coverup model ("" = the tool's default)
    agent_max_turns: int = 40
    coverup: str = "coverup"
    drafts: int = 1
    probe: bool = False  # the probe step (claude-code: a second pass; qasight: a step)
    properties: bool = False  # claude-code: a Hypothesis property pass
    standard: bool = True
    mutation: bool = True
    assess: bool = True
    keep_tests: Path | None = None  # copy each written test file here
    saved: Path | None = None  # "saved": a results folder whose kept tests are rescored
    saved_rows: dict[str, dict[str, Any]] | None = None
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
        steps=levels.with_probe(opts.steps) if opts.probe else opts.steps,
        force=True,
        drafts=opts.drafts,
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


def write_gold(ws: Workspace) -> tuple[list[Path], dict[str, Any]]:
    for path, text in ws.gold_tests.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return list(ws.gold_tests), {}


def _engine(task: BenchTask, ws: Workspace, opts: SolveOptions) -> engines.EngineRun:
    if opts.solver == "claude-code":
        return engines.claude_code(
            ws.root,
            task.target,
            python=ws.python,
            model=opts.agent_model,
            max_turns=opts.agent_max_turns,
            probe=opts.probe,
            properties=opts.properties,
            install=True,
        )
    if opts.solver == "hypothesis":
        return engines.hypothesis(
            ws.root,
            task.target,
            python=ws.python,
            install=True,
            pytest_args=tuple(ws.pytest_args),
        )
    if opts.solver == "coverup":
        return engines.coverup(ws.root, task.target, exe=opts.coverup, model=opts.agent_model)
    if ws.image:
        # In the task's image (or a 3.10 side image), so the project's Python fits Pynguin.
        from . import pynguin_docker

        return pynguin_docker.run(
            ws.root,
            task.target,
            task_image=ws.image,
            python_version=ws.python_version or task.python,
            seconds=opts.pynguin_seconds,
            mode=opts.pynguin_mode,
        )
    return engines.pynguin(
        ws.root,
        task.target,
        exe=opts.pynguin,
        seconds=opts.pynguin_seconds,
        project_python=ws.python,
    )


def _label(opts: SolveOptions) -> str:
    extra = "+probe" if opts.probe and opts.solver in ("qasight", "claude-code") else ""
    if opts.properties and opts.solver == "claude-code":
        extra += "+properties"
    if opts.solver == "qasight":
        return f"qasight:{opts.model_label}:{opts.level}{extra}"
    if opts.solver in ("claude-code", "coverup"):
        return f"{opts.solver}:{opts.agent_model or 'default'}{extra}"
    return opts.solver


def saved_rows(folder: Path) -> dict[str, dict[str, Any]]:
    """task id -> its row, from the one run (one rows.jsonl) under *folder*."""
    import json

    found = sorted(folder.rglob("rows.jsonl"))
    if len(found) > 1:
        raise ValueError(f"{folder} holds {len(found)} runs: pass one run's folder")
    rows: dict[str, dict[str, Any]] = {}
    for path in found:
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                row = json.loads(line)
                row["_dir"] = str(path.parent)
                rows[str(row.get("task"))] = row
    return rows


def restore_saved(task: BenchTask, ws: Workspace, row: dict[str, Any]) -> tuple[list[Path], str]:
    """Put a run's kept test files back where they were written; and the run's label.

    No model is called: the same tests are scored again with today's metrics (mutmut,
    coverage), so an old run gains the columns it lacked.
    """
    kept = Path(row["_dir"]) / "tests" / task.id
    where = Path(str(row.get("tests_file") or "tests/x.py").split("::")[0]).parent
    tests: list[Path] = []
    for path in sorted(kept.glob("*.py")) if kept.is_dir() else []:
        dest = ws.root / where / path.name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
        tests.append(dest)
    label = str(row.get("solver") or "saved")
    if label in engines.ENGINES_BY_ID and engines.ENGINES_BY_ID[label].uses_model:
        label = f"{label}:{Path(row['_dir']).parent.name}"  # older rows had no model
    return tests, label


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
        solver=_label(opts),
        fault=None,
        standard=None,
        overall=None,
        tests_file=None,
    )
    try:
        with suite.prepare(task) as ws, ws.runner() as runner:
            runner.volatile.update(ws.fixed_files)
            tests: list[Path]
            if opts.solver == "saved":
                row = (opts.saved_rows or {}).get(task.id)
                if row is None:
                    score.error = "not in the saved results"
                    return score
                tests, score.solver = restore_saved(task, ws, row)
                info: dict[str, Any] = {}
                score.meta["rescored_from"] = row["_dir"]
            elif opts.solver == "gold":
                tests, info = write_gold(ws)
                if ws.gold_test_ids:
                    tests = [ws.root / i for i in ws.gold_test_ids]
            elif opts.solver in ("pynguin", "claude-code", "coverup", "hypothesis"):
                ran = _engine(task, ws, opts)
                tests = ran.tests
                info = {
                    "error": ran.error,
                    "tokens": {"total": ran.tokens},
                    "cost_usd": ran.cost_usd,
                    **ran.info,
                }
            else:
                one, info = write_qasight(task, ws, runner, opts)
                tests = [one] if one else []
                score.tokens = int((info.get("tokens") or {}).get("total") or 0)
                score.cost_usd = info.get("cost_usd")
                score.meta["run"] = {
                    k: info.get(k)
                    for k in ("quality", "quality_hard", "level", "model", "by_model")
                }
            if opts.solver in ("claude-code", "coverup"):
                score.tokens = int((info.get("tokens") or {}).get("total") or 0)
                score.cost_usd = info.get("cost_usd")
            if info.get("error"):
                score.error = str(info["error"])
            if info.get("not_applicable"):
                score.meta["not_applicable"] = True
            # Where Pynguin ran (mode, its Python, release), so a row says how fair the try was.
            score.meta.update({k: v for k, v in info.items() if k.startswith("pynguin_")})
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
            if opts.standard:
                from .. import standard

                # All of *tests*: gold names the developers' bug tests by node id.
                score.standard = standard.measure(
                    runner, ws.target, tests, mutation=opts.mutation, stable_runs=0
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
