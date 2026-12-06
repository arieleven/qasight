"""Standard metrics next to our own score: numbers that mean what they mean elsewhere.

Our overall score (:mod:`.assess`) is an internal guide. A number that a
tester outside QASight can read without our docs comes from the standard
tools, scored the standard way:

``coverage``
    coverage.py with ``--branch`` on the file under test: line coverage
    (statements run), branch coverage (both ways of each branch taken) and
    coverage.py's own combined percent. TestGenEval and most papers report it.
``mutation``
    The mutmut mutation score: ``killed / (total - skipped)``, timeouts
    counted as killed (mutmut and PIT both do), mutants that no test reaches
    counted as survivors. mutmut 3 needs Python 3.10+ in the project's
    interpreter; without it the reason is reported, never a made-up number.
``stability``
    Meta's TestGen-LLM rule: a test counts only if it passes every one of
    five runs in a row. Tests that flip are listed as flaky.

Everything here runs tools; nothing calls a model.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Final

from .runner import PASSING, Runner

STABLE_RUNS: Final[int] = 5
MUTMUT_TIMEOUT_S: Final[float] = 3600.0  # TestGenEval's cap per mutation run
# mutmut 3 imports pytest in-process, so it needs Python 3.10+ in the project. Older
# projects (BugsInPy runs 3.6 to 3.8) get mutmut 2, which runs the tests as a command.
MUTMUT2_ENV: Final[str] = "QASIGHT_MUTMUT2"
MUTMUT2_VERSION: Final[str] = "2.5.1"
_SKIP_COPY: Final[frozenset[str]] = frozenset(
    {".git", "mutants", "__pycache__", ".venv", "venv", ".tox", ".mypy_cache", ".pytest_cache"}
)


@dataclass
class CoverageParts:
    lines_pct: float | None
    branches_pct: float | None
    percent: float | None
    statements: int = 0
    branches: int = 0


@dataclass
class MutationScore:
    tool: str
    score: float | None
    killed: int = 0
    survived: int = 0
    timeout: int = 0
    no_tests: int = 0
    skipped: int = 0
    suspicious: int = 0
    total: int = 0
    version: str | None = None
    unavailable: str | None = None
    seconds: float | None = None
    deselected: list[str] = field(default_factory=list)  # failing tests left out


@dataclass
class Stability:
    runs: int
    stable: list[str] = field(default_factory=list)
    flaky: list[str] = field(default_factory=list)


@dataclass
class StandardMetrics:
    coverage: CoverageParts | None
    mutation: MutationScore | None
    stability: Stability | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "coverage": asdict(self.coverage) if self.coverage else None,
            "mutation": asdict(self.mutation) if self.mutation else None,
            "stability": asdict(self.stability) if self.stability else None,
        }


def _pct(part: int, whole: int) -> float | None:
    return round(100.0 * part / whole, 1) if whole else None


def coverage_parts(summary: dict[str, Any]) -> CoverageParts:
    """Line, branch and combined percent from a coverage.py JSON ``summary``."""
    statements = int(summary.get("num_statements") or 0)
    branches = int(summary.get("num_branches") or 0)
    percent = summary.get("percent_covered")
    return CoverageParts(
        lines_pct=_pct(int(summary.get("covered_lines") or 0), statements),
        branches_pct=_pct(int(summary.get("covered_branches") or 0), branches),
        percent=None if percent is None else round(float(percent), 1),
        statements=statements,
        branches=branches,
    )


def measure_coverage(runner: Runner, files: Sequence[Path], target: Path) -> CoverageParts | None:
    report = runner.coverage(files, target)
    if report is None or report.summary is None:
        return None
    return coverage_parts(report.summary)


def stability(
    runner: Runner,
    files: Sequence[Path],
    runs: int = STABLE_RUNS,
    *,
    green: frozenset[str] = PASSING,
) -> Stability:
    """Run *files* ``runs`` times; a test is stable only when it was *green* every time."""
    seen: dict[str, int] = {}
    for _ in range(runs):
        result = runner.run(files)
        for outcome in result.outcomes:
            if outcome.status in green:
                seen[outcome.nodeid] = seen.get(outcome.nodeid, 0) + 1
            else:
                seen.setdefault(outcome.nodeid, 0)
    stable = sorted(n for n, c in seen.items() if c == runs)
    flaky = sorted(n for n, c in seen.items() if 0 < c < runs)
    return Stability(runs=runs, stable=stable, flaky=flaky)


# --- mutmut -----------------------------------------------------------------


def mutation_score(stats: dict[str, Any]) -> float | None:
    """mutmut's CI/CD stats -> the standard score (timeouts count as killed)."""
    total = int(stats.get("total") or 0) - int(stats.get("skipped") or 0)
    if total <= 0:
        return None
    killed = int(stats.get("killed") or 0) + int(stats.get("timeout") or 0)
    return round(100.0 * killed / total, 1)


def _without_mutmut_section(text: str) -> str:
    """Drop ``[tool.mutmut]`` (and its sub-tables) from a pyproject.toml text."""
    out: list[str] = []
    skipping = False
    for line in text.splitlines():
        header = re.match(r"^\s*\[\[?([^\]]+)\]\]?\s*$", line)
        if header:
            skipping = header.group(1).strip().startswith("tool.mutmut")
        if not skipping:
            out.append(line)
    return "\n".join(out) + "\n"


def _toml_list(items: Sequence[str]) -> str:
    return "[" + ", ".join(json.dumps(i) for i in items) + "]"


def mutmut_config(
    root: Path, target: Path, tests: Sequence[Path], extra: Sequence[str] = ()
) -> str:
    """The ``[tool.mutmut]`` section that mutates *target* only and runs *tests*."""
    rel = target.resolve().relative_to(root.resolve())
    top = rel.parts[0]
    source = f"{top}/" if len(rel.parts) > 1 else top
    also = sorted(
        (f"{p.name}/" if p.is_dir() else p.name)
        for p in root.iterdir()
        if p.name not in _SKIP_COPY and p.name != top and not p.name.startswith(".")
    )
    selection = [str(t.resolve().relative_to(root.resolve())) for t in tests]
    return (
        "[tool.mutmut]\n"
        f"source_paths = {_toml_list([source])}\n"
        f"only_mutate = {_toml_list([rel.as_posix()])}\n"
        f"also_copy = {_toml_list(also)}\n"
        f"pytest_add_cli_args = {_toml_list(['-p', 'no:cacheprovider', *extra])}\n"
        f"pytest_add_cli_args_test_selection = {_toml_list(selection)}\n"
    )


def _copy_project(root: Path, dest: Path) -> None:
    shutil.copytree(root, dest, ignore=lambda _d, names: [n for n in names if n in _SKIP_COPY])


def _mutmut_version(python: str) -> str | None:
    try:
        done = subprocess.run(  # nosec: B603 - fixed argv, shell=False
            [python, "-c", "import importlib.metadata as m; print(m.version('mutmut'))"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 and done.stdout.strip() else None


def run_mutmut(
    root: Path,
    target: Path,
    tests: Sequence[Path],
    *,
    python: str,
    timeout_s: float = MUTMUT_TIMEOUT_S,
    max_children: int | None = None,
    pytest_args: Sequence[str] = (),
) -> MutationScore:
    """Run mutmut on *target* with *tests* in a scratch copy of *root*.

    The project is copied so mutmut's ``mutants/`` folder and the rewritten
    config never touch the user's checkout.
    """
    import time

    version = _mutmut_version(python)
    if not version:
        legacy = mutmut2_command()
        if legacy:
            return run_mutmut2(
                root, target, tests, python=python, command=legacy,
                pytest_args=pytest_args, timeout_s=timeout_s,
            )  # fmt: skip
        return MutationScore(
            tool="mutmut",
            score=None,
            unavailable="mutmut isn't installed for this interpreter (pip install mutmut; "
            "it needs Python 3.10+), and no mutmut 2 for older projects (uvx or "
            f"{MUTMUT2_ENV})",
        )
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="qasight-mutmut-") as scratch:
        work = Path(scratch).resolve() / "project"  # macOS: /var is a symlink
        _copy_project(root, work)
        rel_target = work / target.resolve().relative_to(root.resolve())
        rel_tests = [work / t.resolve().relative_to(root.resolve()) for t in tests]
        pyproject = work / "pyproject.toml"
        text = pyproject.read_text(encoding="utf-8") if pyproject.is_file() else ""
        pyproject.write_text(
            _without_mutmut_section(text)
            + "\n"
            + mutmut_config(work, rel_target, rel_tests, pytest_args),
            encoding="utf-8",
        )
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        children = str(max_children or max(1, min(4, (os.cpu_count() or 2) - 1)))
        try:
            done = subprocess.run(  # nosec: B603 - fixed argv, shell=False
                [python, "-m", "mutmut", "run", "--max-children", children],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
                check=False,
            )
            subprocess.run(  # nosec: B603 - fixed argv, shell=False
                [python, "-m", "mutmut", "export-cicd-stats"],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return MutationScore(
                tool="mutmut",
                score=None,
                version=version,
                unavailable=f"mutmut took longer than {int(timeout_s)} s",
            )
        stats_file = work / "mutants" / "mutmut-cicd-stats.json"
        try:
            stats = json.loads(stats_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            tail = (done.stdout + done.stderr).strip().splitlines()[-3:]
            return MutationScore(
                tool="mutmut",
                score=None,
                version=version,
                unavailable="mutmut gave no stats: " + " / ".join(tail)[:300],
            )
    return MutationScore(
        tool="mutmut",
        score=mutation_score(stats),
        killed=int(stats.get("killed") or 0),
        survived=int(stats.get("survived") or 0),
        timeout=int(stats.get("timeout") or 0),
        no_tests=int(stats.get("no_tests") or 0),
        skipped=int(stats.get("skipped") or 0),
        suspicious=int(stats.get("suspicious") or 0),
        total=int(stats.get("total") or 0),
        version=version,
        seconds=round(time.monotonic() - started, 1),
    )


def mutmut2_command() -> list[str] | None:
    """mutmut 2 for projects older than Python 3.10: ``$QASIGHT_MUTMUT2``, else uvx."""
    configured = os.environ.get(MUTMUT2_ENV, "").strip()
    if configured:
        return configured.split()
    uvx = shutil.which("uvx")
    if uvx:
        return [uvx, "--from", f"mutmut=={MUTMUT2_VERSION}", "mutmut"]
    return None


def _mutmut2_ids(command: list[str], status: str, work: Path, env: dict[str, str]) -> int:
    done = subprocess.run(  # nosec: B603 - fixed argv, shell=False
        [*command, "result-ids", status],
        cwd=work,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
        check=False,
    )
    # Only the ids: mutmut also prints notes ("mutmut cache is out of date...").
    return sum(1 for word in done.stdout.split() if word.isdigit()) if done.returncode == 0 else 0


def run_mutmut2(
    root: Path,
    target: Path,
    tests: Sequence[Path],
    *,
    python: str,
    command: list[str],
    pytest_args: Sequence[str] = (),
    timeout_s: float = MUTMUT_TIMEOUT_S,
) -> MutationScore:
    """mutmut 2 on *target*: it runs ``python -m pytest TESTS`` per mutant, so *python*
    can be any interpreter, a benchmark container's included. Its operators differ from
    mutmut 3's, so the score is reported as tool ``mutmut2`` and never mixed with it."""
    import shlex
    import time

    if not tests or not target.is_file():
        return MutationScore(
            tool="mutmut2", score=None, version=MUTMUT2_VERSION,
            unavailable="no tests or no target file to mutate",
        )  # fmt: skip
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="qasight-mutmut2-") as scratch:
        work = Path(scratch).resolve() / "project"  # macOS: /var is a symlink
        _copy_project(root, work)
        rel_target = target.resolve().relative_to(root.resolve()).as_posix()
        rel_tests = [str(t.resolve().relative_to(root.resolve())) for t in tests]
        runner = shlex.join(
            [python, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", *pytest_args, *rel_tests]
        )
        # The copy must win over an editable install of the original checkout.
        env = dict(os.environ, PYTHONPATH=str(work))
        args = [*command, "run", "--paths-to-mutate", rel_target, "--runner", runner]
        tests_dir = rel_tests[0].split("/")[0] if rel_tests and "/" in rel_tests[0] else "."
        args += ["--tests-dir", tests_dir, "--no-progress"]
        try:
            done = subprocess.run(  # nosec: B603 - fixed argv, shell=False
                args,
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return MutationScore(
                tool="mutmut2",
                score=None,
                version=MUTMUT2_VERSION,
                unavailable=f"mutmut 2 took longer than {int(timeout_s)} s",
            )
        counts = {
            s: _mutmut2_ids(command, s, work, env)
            for s in ("killed", "survived", "timeout", "suspicious", "skipped", "untested")
        }
    total = sum(counts.values())
    if not total:
        tail = (done.stdout + done.stderr).strip().splitlines()[-3:]
        return MutationScore(
            tool="mutmut2",
            score=None,
            version=MUTMUT2_VERSION,
            unavailable="mutmut 2 made no mutants: " + " / ".join(tail)[:300],
        )
    stats = {"total": total, "killed": counts["killed"], "timeout": counts["timeout"],
             "skipped": counts["skipped"] + counts["untested"]}  # fmt: skip
    return MutationScore(
        tool="mutmut2",
        score=mutation_score(stats),
        killed=counts["killed"],
        survived=counts["survived"],
        timeout=counts["timeout"],
        skipped=counts["skipped"],
        suspicious=counts["suspicious"],
        no_tests=counts["untested"],
        total=total,
        version=MUTMUT2_VERSION,
        seconds=round(time.monotonic() - started, 1),
    )


def measure(
    runner: Runner,
    target: Path,
    tests: Sequence[Path],
    *,
    mutation: bool = True,
    stable_runs: int = STABLE_RUNS,
) -> StandardMetrics:
    """All standard metrics for *tests* against *target*.

    *tests* may be pytest node ids (``tests/test_x.py::test_a``): every metric runs just
    those, so a failing neighbour in the same file doesn't spoil mutation's clean run.
    """
    deselect: list[str] = []
    if mutation:
        # Mutation needs a green suite; tests that fail on this code (a writer's doubts,
        # which may point at a real bug) are left out of it, and listed.
        first = runner.run(tests)
        deselect = sorted(
            o.nodeid
            for o in first.outcomes
            if o.status not in PASSING and not o.nodeid.startswith("<")  # not collect errors
        )
    found = None
    if mutation:
        found = run_mutmut(
            runner.root,
            target,
            tests,
            python=runner.python,
            pytest_args=[*runner.extra_args, *(a for n in deselect for a in ("--deselect", n))],
        )
        found.deselected = deselect
    return StandardMetrics(
        coverage=measure_coverage(runner, tests, target),
        mutation=found,
        stability=stability(runner, tests, stable_runs) if stable_runs > 0 else None,
    )
