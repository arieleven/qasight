"""The benchmark as an Inspect AI task: standard logs, epochs, metrics with error bars.

Inspect AI (UK AI Security Institute, https://inspect.aisi.org.uk) is the
open standard harness for model evaluations. Running the benchmark through it
gives, for free: a log file per run that ``inspect view`` opens, repeats
(``epochs``) with a standard error on every metric, sample-level retries and
limits, and logs other tools and people already read.

Our pipeline talks to its own model providers (the Claude Code login, no API
key), so the Inspect model is a placeholder (``mockllm/model``). The solver
does the whole task (:func:`.solve.run_task`) and keeps the score in the
sample store; the scorers read it:

``detected``  real fault detected, ``accuracy`` and ``stderr`` (the headline)
``mutation``  mutmut score on the fixed code, ``mean`` and ``stderr``
``line_coverage`` and ``branch_coverage``  coverage.py on the fixed code
``overall``  our score, internal guide only

Needs the ``bench`` extra (``pip install 'qasight[bench]'``).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..score_version import stamp
from .solve import SolveOptions, run_task
from .tasks import BenchTask, Suite

STORE_KEY = "qasight_bench"
PLACEHOLDER_MODEL = "mockllm/model"


def _value(data: dict[str, Any] | None, *path: str) -> float | None:
    cur: Any = data
    for key in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return float(cur) if isinstance(cur, int | float) else None


def build_task(
    suite: Suite,
    tasks: list[BenchTask],
    opts: SolveOptions,
    *,
    split: str | None,
    epochs: int = 1,
) -> Any:
    from inspect_ai import Task
    from inspect_ai.dataset import MemoryDataset, Sample
    from inspect_ai.scorer import (
        CORRECT,
        INCORRECT,
        Score,
        Target,
        accuracy,
        mean,
        scorer,
        stderr,
    )
    from inspect_ai.solver import Generate, TaskState, solver

    by_id = {t.id: t for t in tasks}

    @solver
    def write_and_score() -> Any:
        async def solve(state: TaskState, generate: Generate) -> TaskState:
            import anyio

            task = by_id[str(state.sample_id)]
            result = await anyio.to_thread.run_sync(lambda: run_task(suite, task, opts, split))
            state.store.set(STORE_KEY, result.to_dict())
            state.output.completion = result.tests_file or (result.error or "")
            return state

        return solve

    def _read(state: TaskState) -> dict[str, Any]:
        return dict(state.store.get(STORE_KEY) or {})

    @scorer(metrics=[accuracy(), stderr()])
    def detected() -> Any:
        async def score(state: TaskState, target: Target) -> Score:
            data = _read(state)
            if not data.get("fault"):
                # No tests, or the run broke: counted as not detected, like SWT-bench does.
                return Score(value=INCORRECT, explanation=data.get("error") or "no score")
            fault = data.get("fault") or {}
            return Score(
                value=CORRECT if data.get("detected") else INCORRECT,
                answer=", ".join(fault.get("detecting") or []) or None,
                explanation=fault.get("note"),
                metadata={
                    "tokens": data.get("tokens"),
                    "cost_usd": data.get("cost_usd"),
                    "stable_tests": fault.get("stable_tests"),
                    "only_errors": fault.get("only_errors"),
                },
            )

        return score

    def _metric_scorer(name: str, *path: str) -> Any:
        @scorer(metrics=[mean(), stderr()], name=name)
        def make() -> Any:
            async def score(state: TaskState, target: Target) -> Score:
                value = _value(_read(state), *path)
                return Score(
                    value=value if value is not None else 0.0,
                    metadata={"measured": value is not None},
                )

            return score

        return make()

    return Task(
        name=f"qasight_bench_{suite.name}",
        dataset=MemoryDataset(
            [
                Sample(
                    id=t.id,
                    input=f"Write tests for {t.target} ({t.group}).",
                    target="detect the real fault",
                    metadata={"group": t.group, "target": t.target, "python": t.python},
                )
                for t in tasks
            ]
        ),
        solver=write_and_score(),
        scorer=[
            detected(),
            _metric_scorer("mutation", "standard", "mutation", "score"),
            _metric_scorer("line_coverage", "standard", "coverage", "lines_pct"),
            _metric_scorer("branch_coverage", "standard", "coverage", "branches_pct"),
            _metric_scorer("overall", "overall", "overall"),
        ],
        epochs=epochs,
        metadata={"suite": suite.name, "split": split, "solver": opts.solver, **stamp()},
    )


def run(
    suite: Suite,
    tasks: list[BenchTask],
    opts: SolveOptions,
    *,
    split: str | None,
    log_dir: Path,
    epochs: int = 1,
    max_samples: int = 1,
) -> list[dict[str, Any]]:
    """Run through Inspect; returns each sample's stored task score."""
    from inspect_ai import eval as inspect_eval

    task = build_task(suite, tasks, opts, split=split, epochs=epochs)
    logs = inspect_eval(
        task,
        model=PLACEHOLDER_MODEL,
        log_dir=str(log_dir),
        max_samples=max_samples,
        display="none",
        fail_on_error=False,
    )
    rows: list[dict[str, Any]] = []
    for log in logs:
        for sample in log.samples or []:
            data = dict((sample.store or {}).get(STORE_KEY) or {})
            data["epoch"] = sample.epoch
            data["inspect_log"] = log.location
            rows.append(data)
    return rows
