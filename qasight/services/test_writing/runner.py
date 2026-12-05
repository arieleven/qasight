"""Run pytest (and coverage) on chosen test files and read back each test's outcome.

Each run gets a tiny pytest plugin, written to a temporary folder and loaded with
``-p``, that records every test's outcome and failure text in a JSON file. That
works with any interpreter (``--python``), even one without QASight installed,
and doesn't depend on the project's own report options.

Byte code goes to a ``PYTHONPYCACHEPREFIX`` of the runner's own, and the cached
byte code of every file the pipeline rewrites (the target while a planted bug is
in it, the test files) is deleted before each run, so a change of the same size
written in the same second can never be shadowed by a stale ``.pyc``, while the
libraries stay compiled between runs.
"""

from __future__ import annotations

import json
import os
import subprocess  # nosec: B404 - fixed argv, no shell
import sys
import tempfile
import time
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

PLUGIN_MODULE = "qasight_tw_probe"
REPORT_ENV = "QASIGHT_TW_REPORT"
ORDER_ENV = "QASIGHT_TW_ORDER"
_PLUGIN_SOURCE = """
import json
import os
import random

_RESULTS = {}
_DURATIONS = {}


def pytest_collection_modifyitems(session, config, items):
    order = os.environ.get("QASIGHT_TW_ORDER", "")
    if order == "reverse":
        items.reverse()
    elif order.startswith("shuffle:"):
        random.Random(order).shuffle(items)


def _keep(nodeid, status, message):
    old = _RESULTS.get(nodeid)
    if old is None or old["status"] == "passed":
        _RESULTS[nodeid] = {"status": status, "message": message[-1500:]}


def pytest_runtest_logreport(report):
    xfail = hasattr(report, "wasxfail")
    if report.when == "call":
        _DURATIONS[report.nodeid] = float(getattr(report, "duration", 0.0) or 0.0)
        if xfail:
            status = "xfailed" if report.skipped else "xpassed"
        else:
            status = report.outcome
    elif report.failed:
        status = "error"
    elif report.skipped and report.when == "setup":
        status = "xfailed" if xfail else "skipped"
    else:
        return
    message = "" if report.passed else str(getattr(report, "longreprtext", "") or "")
    _keep(report.nodeid, status, message)


def pytest_collectreport(report):
    if report.failed:
        _keep("<collect> " + report.nodeid, "error", str(report.longreprtext or ""))


def pytest_sessionfinish(session, exitstatus):
    with open(os.environ["QASIGHT_TW_REPORT"], "w", encoding="utf-8") as handle:
        json.dump(
            {"exitstatus": int(exitstatus), "results": _RESULTS, "durations": _DURATIONS}, handle
        )
"""

PASSING = frozenset({"passed"})
FAILING = frozenset({"failed", "error", "xpassed"})


@dataclass
class TestOutcome:
    nodeid: str
    status: str
    message: str = ""

    @property
    def name(self) -> str:
        """The test function's name, without the file or parameters."""
        return self.nodeid.split("::")[-1].split("[")[0]


@dataclass
class RunResult:
    outcomes: list[TestOutcome] = field(default_factory=list)
    returncode: int = 0
    duration_s: float = 0.0
    output: str = ""
    timed_out: bool = False
    reported: bool = True
    # Seconds each test's call phase took.
    durations: dict[str, float] = field(default_factory=dict)

    def passing(self) -> list[TestOutcome]:
        return [o for o in self.outcomes if o.status in PASSING]

    def failing(self) -> list[TestOutcome]:
        return [o for o in self.outcomes if o.status in FAILING]

    def collect_errors(self) -> list[TestOutcome]:
        return [o for o in self.outcomes if o.nodeid.startswith("<collect>")]

    @property
    def any_failed(self) -> bool:
        """Something failed, or the run never reported (crash, timeout)."""
        return self.timed_out or not self.reported or bool(self.failing())


@dataclass
class Coverage:
    percent: float
    missing_lines: list[int] = field(default_factory=list)
    missing_branches: list[tuple[int, int]] = field(default_factory=list)
    # coverage.py's JSON summary for the file (statements, branches, covered...).
    summary: dict[str, Any] | None = None


class Runner:
    """Runs pytest in the project folder with one interpreter and one plugin folder."""

    def __init__(
        self,
        root: Path,
        *,
        python: str | None = None,
        timeout_s: float = 300.0,
        extra_args: Sequence[str] = (),
    ) -> None:
        self.root = root
        # Added to every pytest call (a benchmark clears a project's addopts with them).
        self.extra_args = list(extra_args)
        self.python = python or sys.executable
        self.timeout_s = timeout_s
        self._tmp = tempfile.TemporaryDirectory(prefix="qasight-tw-")
        # Resolved: on macOS /var/folders is a symlink to /private/var/folders, and a
        # benchmark container mounts only the real path, so the plugin must live there.
        self.tmp = Path(self._tmp.name).resolve()
        (self.tmp / "plugin").mkdir()
        (self.tmp / "plugin" / f"{PLUGIN_MODULE}.py").write_text(_PLUGIN_SOURCE, encoding="utf-8")
        self._runs = 0
        self._pytest_major: int | None = None
        # Files the pipeline rewrites; their cached byte code is dropped before each run.
        self.volatile: set[Path] = set()

    def close(self) -> None:
        self._tmp.cleanup()

    def __enter__(self) -> Runner:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _env(self, report: Path, order: str = "") -> dict[str, str]:
        env = dict(os.environ)
        env[REPORT_ENV] = str(report)
        env[ORDER_ENV] = order
        env.pop("PYTHONDONTWRITEBYTECODE", None)
        env["PYTHONPYCACHEPREFIX"] = str(self.tmp / "pyc")
        env["PYTHONPATH"] = os.pathsep.join(
            p for p in (str(self.tmp / "plugin"), str(self.root), env.get("PYTHONPATH", "")) if p
        )
        return env

    def _modern_pytest(self) -> bool:
        """pytest 6+ (``--no-header``, ``-rN``); old projects pin pytest 3 to 5."""
        if self._pytest_major is None:
            try:
                done = subprocess.run(  # nosec: B603 - fixed argv, shell=False
                    [self.python, "-c", "import pytest; print(pytest.__version__)"],
                    cwd=self.root,
                    capture_output=True,
                    text=True,
                    timeout=120,
                    check=False,
                )
                self._pytest_major = int(done.stdout.strip().split(".")[0])
            except (OSError, ValueError, subprocess.TimeoutExpired):
                self._pytest_major = 0
        return self._pytest_major >= 6

    def _forget_volatile(self) -> None:
        prefix = self.tmp / "pyc"
        for path in self.volatile:
            mirror = prefix / path.resolve().parent.relative_to(path.resolve().anchor)
            for stale in mirror.glob(f"{path.stem}.*.pyc"):
                stale.unlink(missing_ok=True)

    def _pytest_args(
        self, files: Sequence[Path], *, deselect: Iterable[str] = (), first_failure: bool = False
    ) -> list[str]:
        args = ["-p", PLUGIN_MODULE, "-p", "no:cacheprovider", "-q"]
        if self._modern_pytest():
            args += ["--no-header", "-rN"]
        args += self.extra_args
        if first_failure:
            args.append("-x")
        for nodeid in deselect:
            args += ["--deselect", nodeid]
        args += [os.path.relpath(f, self.root) for f in files]
        return args

    def run(
        self,
        files: Sequence[Path],
        *,
        deselect: Iterable[str] = (),
        first_failure: bool = False,
        timeout_s: float | None = None,
        prefix: Sequence[str] = ("-m", "pytest"),
        order: str = "",
        extra_env: dict[str, str] | None = None,
    ) -> RunResult:
        self._runs += 1
        self._forget_volatile()
        report = self.tmp / f"report{self._runs}.json"
        command = [
            self.python,
            *prefix,
            *self._pytest_args(files, deselect=deselect, first_failure=first_failure),
        ]
        started = time.monotonic()
        try:
            completed = subprocess.run(  # nosec: B603 - fixed argv, shell=False
                command,
                cwd=self.root,
                env={**self._env(report, order), **(extra_env or {})},
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout_s or self.timeout_s,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return RunResult(timed_out=True, reported=False, duration_s=time.monotonic() - started)
        result = RunResult(
            returncode=completed.returncode,
            duration_s=time.monotonic() - started,
            output=(completed.stdout + completed.stderr)[-4000:],
        )
        try:
            data = json.loads(report.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            result.reported = False
            return result
        result.durations = {
            str(k): float(v) for k, v in (data.get("durations") or {}).items() if v is not None
        }
        for nodeid, entry in (data.get("results") or {}).items():
            result.outcomes.append(
                TestOutcome(nodeid, str(entry.get("status")), str(entry.get("message") or ""))
            )
        return result

    def coverage(self, files: Sequence[Path], target: Path) -> Coverage | None:
        """Line and branch coverage of *target* by *files*, or None.

        None when ``coverage`` isn't installed for this interpreter or the run broke.
        """
        data_file = self.tmp / f"cov{self._runs}.data"
        json_file = self.tmp / f"cov{self._runs}.json"
        prefix = (
            "-m",
            "coverage",
            "run",
            "--branch",
            f"--include={target}",
            "-m",
            "pytest",
        )
        # COVERAGE_FILE, not --data-file (coverage 6.1+): old projects pin coverage 4 or 5.
        cov_env = {"COVERAGE_FILE": str(data_file)}
        result = self.run(files, prefix=prefix, extra_env=cov_env)
        if not result.reported:
            return None
        try:
            subprocess.run(  # nosec: B603 - fixed argv, shell=False
                [
                    self.python,
                    "-m",
                    "coverage",
                    "json",
                    "-o",
                    str(json_file),
                ],  # no -q: coverage 5.1 rejects it
                cwd=self.root,
                env={**os.environ, **cov_env},
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            report = json.loads(json_file.read_text(encoding="utf-8"))
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return None
        for entry in (report.get("files") or {}).values():
            summary = entry.get("summary") or {}
            return Coverage(
                percent=round(float(summary.get("percent_covered") or 0.0), 1),
                missing_lines=[int(n) for n in entry.get("missing_lines") or []],
                missing_branches=[(int(a), int(b)) for a, b in entry.get("missing_branches") or []],
                summary=dict(summary),
            )
        return Coverage(percent=0.0)
