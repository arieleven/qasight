"""Benchmark tasks: real code with a real bug, in a folder the tests can run in.

Every suite gives the same shape, so one evaluation scores them all:

* ``fixed``: the code as it should be. Tests are **written against it**.
* ``buggy``: the same files with the real bug put back. The written tests are
  **run against it**; a test that passes on ``fixed`` and fails on ``buggy``
  detects the real fault. This is the protocol of the Defects4J studies of
  generated tests (Shamshiri et al., ASE 2015) and of BugsInPy's own
  evaluations.
* ``gold_tests``: the tests the project's developers added with the fix. They
  are taken *out* of the folder before the model sees it (they would give
  the answer away) and are used only to check that the task works:
  they must pass on ``fixed`` and fail on ``buggy``.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import AbstractContextManager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from ..runner import Runner


@dataclass(frozen=True)
class BenchTask:
    suite: str
    id: str
    group: str  # the project; splits keep a group on one side
    target: str  # the file the tests are written for, relative to the project root
    python: str = "3"  # the Python version the project needs
    issue: str | None = None  # the bug report, when there is one (not shown in this protocol)
    meta: dict[str, str] = field(default_factory=dict, hash=False, compare=False)


@dataclass
class Workspace:
    """A ready project folder at the fixed version, and how to flip it to buggy."""

    root: Path
    target: Path
    python: str  # interpreter (or wrapper) that runs pytest for this project
    buggy_files: dict[Path, str]  # file -> its buggy text
    fixed_files: dict[Path, str]  # file -> its fixed text
    gold_tests: dict[Path, str]  # developer test file -> its text at the fix
    gold_test_ids: list[str] = field(default_factory=list)  # pytest node ids, when known
    notes: list[str] = field(default_factory=list)
    pytest_args: list[str] = field(default_factory=list)  # e.g. clear the project's addopts
    image: str | None = None  # the Docker image the project runs in, when it has one
    python_version: str = ""  # the project's Python ("3.7.0"), when the suite knows it

    def runner(self) -> Runner:
        """A test runner for this workspace (its interpreter and pytest arguments)."""
        return Runner(self.root, python=self.python, extra_args=self.pytest_args)

    def use(self, version: str) -> None:
        """Write the ``fixed`` or ``buggy`` source files into the folder."""
        files = self.buggy_files if version == "buggy" else self.fixed_files
        for path, text in files.items():
            path.write_text(text, encoding="utf-8")


class Suite(Protocol):
    name: str
    title: str

    def tasks(self) -> list[BenchTask]: ...

    def prepare(self, task: BenchTask) -> AbstractContextManager[Workspace]:
        """A context manager that yields a workspace and cleans it up after."""
        ...


def by_id(suite: Suite, ids: list[str] | None = None) -> Iterator[BenchTask]:
    wanted = set(ids or [])
    for task in suite.tasks():
        if not wanted or task.id in wanted:
            yield task
