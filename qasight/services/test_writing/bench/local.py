"""The ``shop`` suite: three real bugs in the sample package, for a fast check.

It ships with QASight (``examples/write-tests-bench``), runs in seconds with
the current interpreter and needs no network or Docker, so CI can run the
whole benchmark path on it. Three tasks are far too few to report on; it
proves the plumbing, the real suites give the numbers.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from .tasks import BenchTask, Workspace

_BUGS = {
    "tax": "NY clothing at exactly 110.00 is taxed; the docs say it is still exempt.",
    "money": "share() gives the extra cents to the last shares; the docs say the first.",
    "cart": "Free shipping counts tax; the docs say 50 dollars of subtotal, before tax.",
}


def bench_folder() -> Path:
    """``examples/write-tests-bench`` in a checkout, else the copy next to the package."""
    here = Path(__file__).resolve()
    for parent in here.parents:
        candidate = parent / "examples" / "write-tests-bench"
        if (candidate / "fixed").is_dir():
            return candidate
    raise FileNotFoundError("examples/write-tests-bench isn't here (it ships with the source)")


class ShopSuite:
    name = "shop"
    title = "Sample shop package, 3 real bugs (plumbing check, not a result)"

    def __init__(self, folder: Path | None = None, python: str | None = None) -> None:
        self.folder = folder
        self.python = python or sys.executable

    def _folder(self) -> Path:
        return self.folder or bench_folder()

    def tasks(self) -> list[BenchTask]:
        return [
            BenchTask(
                suite=self.name,
                id=f"shop-{name}",
                group=f"shop-{name}",
                target=f"shop/{name}.py",
                issue=issue,
            )
            for name, issue in _BUGS.items()
        ]

    @contextmanager
    def prepare(self, task: BenchTask) -> Iterator[Workspace]:
        name = task.target.removeprefix("shop/").removesuffix(".py")
        src = self._folder()
        with tempfile.TemporaryDirectory(prefix=f"qasight-bench-{task.id}-") as scratch:
            root = Path(scratch) / "project"
            root.mkdir()
            shutil.copytree(
                src / "shop", root / "shop", ignore=shutil.ignore_patterns("__pycache__")
            )
            (root / "tests").mkdir()
            shutil.copy2(src / "tests" / "test_smoke.py", root / "tests" / "test_smoke.py")
            shutil.copy2(src / "pyproject.toml", root / "pyproject.toml")
            # Only this task's bug: every other file is at its fixed version.
            for fixed_file in (src / "fixed" / "shop").glob("*.py"):
                shutil.copy2(fixed_file, root / "shop" / fixed_file.name)
            target = root / task.target
            buggy = (src / "shop" / f"{name}.py").read_text(encoding="utf-8")
            fixed = (src / "fixed" / "shop" / f"{name}.py").read_text(encoding="utf-8")
            gold_src = src / "gold" / f"test_gold_{name}.py"
            gold_path = root / "tests" / f"test_gold_{name}.py"
            workspace = Workspace(
                root=root,
                target=target,
                python=self.python,
                buggy_files={target: buggy},
                fixed_files={target: fixed},
                gold_tests={gold_path: gold_src.read_text(encoding="utf-8")},
            )
            workspace.use("fixed")
            yield workspace
