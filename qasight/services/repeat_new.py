"""``qasight run --repeat-new N``: run the tests a change adds N more times, before they merge.

A flaky test is cheapest to fix the day it is written. Mergify and CircleCI rerun
newly added tests inside the pull request for the same reason. After a cycle's run,
the tests in it that its baseline (the pull request's target branch, else the run
before on the branch, as in :mod:`qasight.services.run_failures`) did not have are
run N more times on the same commit, each as a recorded run. Any failure among them
makes the command exit 1, and since the runs share a commit, flaky detection
(:mod:`qasight.services.flaky_service`, "passed and failed on the same commit")
marks the test flaky in the history too.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from qasight.history.views import CompletedRunView

if TYPE_CHECKING:
    from qasight.services.test_selection import Selection

# Most new tests repeated in one go; the rest are named and left alone.
MAX_NEW_TESTS = 50


@dataclass(frozen=True)
class NewTests:
    run_id: str
    baseline_run_id: str | None
    # (key, name, full_name, group, stage) of each new test that ran (not skipped).
    tests: tuple[tuple[str, str, str, str, str], ...] = ()
    left_out: int = 0


@dataclass
class RepeatVerdict:
    repeats: int
    run_ids: list[str] = field(default_factory=list)
    # Test name -> (failed runs, runs it appeared in).
    results: dict[str, tuple[int, int]] = field(default_factory=dict)

    @property
    def unstable(self) -> list[str]:
        return sorted(name for name, (failed, _) in self.results.items() if failed)

    def to_dict(self) -> dict[str, object]:
        return {
            "event": "repeat_new",
            "repeats": self.repeats,
            "run_ids": self.run_ids,
            "tests": [
                {"name": name, "failed_runs": failed, "runs": runs}
                for name, (failed, runs) in sorted(self.results.items())
            ],
            "unstable": self.unstable,
        }


def _baseline(run: CompletedRunView) -> CompletedRunView | None:
    from qasight.history.read_model import list_cycle_runs
    from qasight.services.run_failures import _baseline as pick

    if not run.cycle:
        return None
    earlier = list_cycle_runs(run.cycle, before_run_id=run.run_id)
    lineage = [r for r in earlier if r.branch in (run.branch, None)] if run.branch else earlier
    return pick(run, earlier, lineage)


def new_tests(run_id: str) -> NewTests | None:
    """The tests ``run_id`` ran that its baseline did not have; ``None`` if the run is unknown."""
    from qasight.history.cases import cases_for_run
    from qasight.history.read_model import get_run

    run = get_run(run_id=run_id)
    if run is None:
        return None
    baseline = _baseline(run)
    if baseline is None:
        return NewTests(run_id=run.run_id, baseline_run_id=None)
    before = cases_for_run(baseline)
    if not before:
        return NewTests(run_id=run.run_id, baseline_run_id=baseline.run_id)
    found = [
        (
            key,
            str(case.get("name") or key),
            str(case.get("full_name") or ""),
            str(case.get("group") or ""),
            str(case.get("stage") or ""),
        )
        for key, case in cases_for_run(run).items()
        if key not in before and case.get("status") != "skipped"
    ]
    return NewTests(
        run_id=run.run_id,
        baseline_run_id=baseline.run_id,
        tests=tuple(found[:MAX_NEW_TESTS]),
        left_out=max(0, len(found) - MAX_NEW_TESTS),
    )


def selection_for(found: NewTests) -> Selection:
    """A :class:`~qasight.services.test_selection.Selection` of ``found``'s tests."""
    from qasight.services.test_selection import SelectedTest
    from qasight.services.test_selection import Selection as _Selection

    return _Selection(
        tests=tuple(
            SelectedTest(name=name, full_name=full, group=group, stage=stage)
            for _key, name, full, group, stage in found.tests
        ),
        source=f"new tests of run {found.run_id[:8]}",
    )


def verdict(found: NewTests, run_ids: list[str], repeats: int) -> RepeatVerdict:
    """How each new test did in the repeat runs."""
    from qasight.history.cases import cases_for_run
    from qasight.history.read_model import get_run

    result = RepeatVerdict(repeats=repeats, run_ids=list(run_ids))
    counts: dict[str, list[int]] = {name: [0, 0] for _k, name, *_ in found.tests}
    keys = {key: name for key, name, *_ in found.tests}
    for run_id in run_ids:
        run = get_run(run_id=run_id)
        if run is None:
            continue
        for key, case in cases_for_run(run).items():
            name = keys.get(key)
            if name is None or case.get("status") == "skipped":
                continue
            counts[name][1] += 1
            if case.get("status") in ("failed", "broken"):
                counts[name][0] += 1
    result.results = {name: (c[0], c[1]) for name, c in counts.items()}
    return result


def render_lines(found: NewTests, result: RepeatVerdict) -> list[str]:
    lines = [f"New tests repeated {result.repeats} more time(s): {len(found.tests)} test(s)"]
    for name, (failed, runs) in sorted(result.results.items()):
        if failed:
            lines.append(f"  Unstable      {name}: failed {failed} of {runs} repeat runs")
        elif runs < result.repeats:
            lines.append(f"  Not run       {name}: ran in {runs} of {result.repeats} repeat runs")
    if not result.unstable:
        lines.append("  Every new test passed every time.")
    if found.left_out:
        lines.append(
            f"  {found.left_out} more new test(s) were not repeated (limit {MAX_NEW_TESTS})."
        )
    return lines
