"""Test health split by what the tests ran on: one row per hardware, node, cluster, protocol...

``qasight hardware`` and ``GET /api/v1/analytics/hardware`` answer "is a machine
making our tests fail?". For one dimension key (default ``hardware``, else the
first machine-like key the results carry; see :mod:`~qasight.services.dimensions`)
each value gets, over the recent runs of one cycle or of every cycle:

- how many results passed and failed there, in how many runs and tests;
- the tests that were flaky **on that value alone** (outcomes compared only with
  other results on the same value, branch and environment);
- whether it is **suspect**: on the tests it shares with the other values, it fails
  at least twice as often and at least 10 points more often (with at least
  :data:`MIN_SUSPECT_FAILURES` failures, so one bad run doesn't flag a machine);
- a daily pass-rate curve, one line per value.

Tests that fail almost only on one value and pass elsewhere are listed apart
(:class:`OnlyHere`): those are hardware-specific failures, not flaky tests.
"""

from __future__ import annotations

import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from qasight.history.cases import cases_for_run
from qasight.history.read_model import latest_run_per_cycle, list_cycle_runs
from qasight.history.views import CompletedRunView
from qasight.services import dimensions, flaky_service

DEFAULT_WINDOW = 50
MIN_SUSPECT_FAILURES = 3
MIN_SUSPECT_RESULTS = 5
# Share of a test's failures on one value, and its pass rate elsewhere, for "fails only on X".
ONLY_HERE_SHARE = 0.8
ONLY_HERE_PASS_ELSEWHERE = 0.9
MAX_FAILING_TESTS = 5
MAX_ONLY_HERE = 100
_PASS = "passed"  # nosec B105 - a status, not a password
_FAIL = frozenset({"failed", "broken"})
_SKIP = frozenset({"skipped"})


@dataclass(frozen=True)
class ValueHealth:
    value: str
    results: int
    passed: int
    failed: int
    skipped: int
    runs: int
    tests: int
    flaky: int
    last_seen: float
    # The most often failing tests on this value, most failures first.
    failing_tests: tuple[str, ...] = ()
    suspect: bool = False
    # "fails 31% of the tests it shares with the others, which fail them 4% of the time"
    suspect_reason: str = ""
    # Failure rate on the tests it shares with other values, and theirs (0-100).
    shared_fail_pct: float | None = None
    others_fail_pct: float | None = None

    @property
    def pass_rate(self) -> float | None:
        ran = self.passed + self.failed
        return round(100.0 * self.passed / ran, 1) if ran else None


@dataclass(frozen=True)
class OnlyHere:
    """A test that fails (almost) only on one value and passes on the others."""

    cycle: str
    key: str
    name: str
    value: str
    failed_here: int
    ran_here: int
    passed_elsewhere: int
    ran_elsewhere: int
    message: str = ""


@dataclass(frozen=True)
class CurvePoint:
    day: str
    value: str
    passed: int
    failed: int

    @property
    def pass_rate(self) -> float | None:
        ran = self.passed + self.failed
        return round(100.0 * self.passed / ran, 1) if ran else None


@dataclass(frozen=True)
class HardwareReport:
    key: str
    # Every dimension key the analyzed results carry, machine-like ones first.
    keys: tuple[str, ...]
    cycle: str | None
    where: str
    window: int
    runs_analyzed: int
    results_analyzed: int
    # Results with no value for ``key``.
    untagged: int
    values: tuple[ValueHealth, ...]
    only_here: tuple[OnlyHere, ...]
    curve: tuple[CurvePoint, ...]
    generated_at: float = field(default_factory=time.time)


@dataclass
class _Acc:
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    runs: set[str] = field(default_factory=set)
    tests: set[tuple[str, str]] = field(default_factory=set)
    last_seen: float = 0.0
    fails_by_test: dict[tuple[str, str], int] = field(default_factory=dict)


def recent_runs(cycle: str | None, window: int) -> list[CompletedRunView]:
    """The last ``window`` runs of ``cycle`` (or of every cycle), oldest first."""
    cycles = [cycle] if cycle else sorted(latest_run_per_cycle())
    runs = [r for c in cycles for r in list_cycle_runs(c, limit=window)]
    runs.sort(key=lambda r: (r.created_at, r.run_id))
    return runs


def default_key(keys: Iterable[str]) -> str:
    """``hardware`` if present, else the first machine-like key, else the first key; ``""`` if none."""
    seen = list(keys)
    if "hardware" in seen:
        return "hardware"
    for key in seen:
        if key in dimensions.HARDWARE_LABELS:
            return key
    return seen[0] if seen else ""


def ordered_keys(keys: set[str]) -> tuple[str, ...]:
    machine = sorted(k for k in keys if k in dimensions.HARDWARE_LABELS)
    return tuple(machine + sorted(k for k in keys if k not in dimensions.HARDWARE_LABELS))


def _day(ts: float) -> str:
    return datetime.fromtimestamp(ts, tz=UTC).strftime("%Y-%m-%d") if ts else ""


def _first_line(text: Any) -> str:
    lines = str(text or "").strip().splitlines()
    return lines[0][:300] if lines else ""


def hardware_report(
    *,
    key: str | None = None,
    cycle: str | None = None,
    window: int = DEFAULT_WINDOW,
    where: Mapping[str, Iterable[str]] | None = None,
) -> HardwareReport:
    """Health per value of ``key`` over the last ``window`` runs (see the module docstring)."""
    window = max(1, int(window))
    runs = recent_runs(cycle, window)
    where = dict(where or {})

    # (run, case, dims) for every result that passes the filter.
    rows: list[tuple[CompletedRunView, str, dict[str, Any], dict[str, str]]] = []
    keys: set[str] = set()
    analyzed_runs = 0
    for run in runs:
        cases = cases_for_run(run)
        if not cases:
            continue
        analyzed_runs += 1
        held = dimensions.stage_dims(run)
        for test_key, case in cases.items():
            dims = dimensions.test_dims(run, case, stages=held)
            keys.update(dims)
            if where and not dimensions.matches(dims, where):
                continue
            rows.append((run, test_key, case, dims))

    ordered = ordered_keys(keys)
    chosen = (key or "").strip().lower() or default_key(ordered)

    accs: dict[str, _Acc] = {}
    # (cycle, test) -> value -> [passed, failed]
    per_test: dict[tuple[str, str], dict[str, list[int]]] = {}
    names: dict[tuple[str, str], str] = {}
    messages: dict[tuple[str, str, str], str] = {}
    observations: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    curve: dict[tuple[str, str], list[int]] = {}
    untagged = 0
    for run, test_key, case, dims in rows:
        value = dims.get(chosen) if chosen else None
        if not value:
            untagged += 1
            continue
        status = str(case.get("status") or "")
        cyc = run.cycle or ""
        test = (cyc, test_key)
        names[test] = str(case.get("name") or test_key)
        acc = accs.setdefault(value, _Acc())
        acc.runs.add(run.run_id)
        acc.tests.add(test)
        acc.last_seen = max(acc.last_seen, run.created_at)
        counts = per_test.setdefault(test, {}).setdefault(value, [0, 0])
        point = curve.setdefault((_day(run.created_at), value), [0, 0])
        if status == _PASS:
            acc.passed += 1
            counts[0] += 1
            point[0] += 1
        elif status in _FAIL:
            acc.failed += 1
            counts[1] += 1
            point[1] += 1
            acc.fails_by_test[test] = acc.fails_by_test.get(test, 0) + 1
            messages[(cyc, test_key, value)] = _first_line(case.get("message"))
        elif status in _SKIP:
            acc.skipped += 1
        observations.setdefault((cyc, test_key, value), []).append(
            flaky_service.observation(run, case)
        )

    flaky_per_value: dict[str, int] = {}
    for (_cyc, test_key, value), obs in observations.items():
        if flaky_service.classify(test_key, obs) is not None:
            flaky_per_value[value] = flaky_per_value.get(value, 0) + 1

    values: list[ValueHealth] = []
    for value, acc in accs.items():
        shared_ran = shared_failed = other_ran = other_failed = 0
        for test in acc.tests:
            by_value = per_test.get(test, {})
            if len(by_value) < 2:
                continue
            here = by_value.get(value, [0, 0])
            shared_ran += here[0] + here[1]
            shared_failed += here[1]
            for other, (p, f) in by_value.items():
                if other != value:
                    other_ran += p + f
                    other_failed += f
        shared_pct = 100.0 * shared_failed / shared_ran if shared_ran else None
        others_pct = 100.0 * other_failed / other_ran if other_ran else None
        suspect = (
            shared_pct is not None
            and others_pct is not None
            and shared_ran >= MIN_SUSPECT_RESULTS
            and shared_failed >= MIN_SUSPECT_FAILURES
            and shared_pct >= 2 * others_pct
            and shared_pct - others_pct >= 10.0
        )
        reason = (
            f"fails {shared_pct:.0f}% of the tests it shares with the others, "
            f"which fail them {others_pct:.0f}% of the time"
            if suspect and shared_pct is not None and others_pct is not None
            else ""
        )
        worst = sorted(acc.fails_by_test.items(), key=lambda kv: (-kv[1], names[kv[0]]))
        values.append(
            ValueHealth(
                value=value,
                results=acc.passed + acc.failed + acc.skipped,
                passed=acc.passed,
                failed=acc.failed,
                skipped=acc.skipped,
                runs=len(acc.runs),
                tests=len(acc.tests),
                flaky=flaky_per_value.get(value, 0),
                last_seen=acc.last_seen,
                failing_tests=tuple(names[t] for t, _ in worst[:MAX_FAILING_TESTS]),
                suspect=suspect,
                suspect_reason=reason,
                shared_fail_pct=round(shared_pct, 1) if shared_pct is not None else None,
                others_fail_pct=round(others_pct, 1) if others_pct is not None else None,
            )
        )
    # Suspects first, then the lowest pass rate.
    values.sort(
        key=lambda v: (not v.suspect, v.pass_rate if v.pass_rate is not None else 101, v.value)
    )

    only_here: list[OnlyHere] = []
    for test, by_value in per_test.items():
        if len(by_value) < 2:
            continue
        total_fails = sum(f for _, f in by_value.values())
        if total_fails < 2:
            continue
        for value, (_p, f) in by_value.items():
            elsewhere = [(p2, f2) for v2, (p2, f2) in by_value.items() if v2 != value]
            ran_else = sum(p2 + f2 for p2, f2 in elsewhere)
            passed_else = sum(p2 for p2, _ in elsewhere)
            if (
                f >= 2
                and f / total_fails >= ONLY_HERE_SHARE
                and ran_else >= 2
                and passed_else / ran_else >= ONLY_HERE_PASS_ELSEWHERE
            ):
                only_here.append(
                    OnlyHere(
                        cycle=test[0],
                        key=test[1],
                        name=names[test],
                        value=value,
                        failed_here=f,
                        ran_here=by_value[value][0] + f,
                        passed_elsewhere=passed_else,
                        ran_elsewhere=ran_else,
                        message=messages.get((test[0], test[1], value), ""),
                    )
                )
    only_here.sort(key=lambda o: (-o.failed_here, o.value, o.name))

    return HardwareReport(
        key=chosen,
        keys=ordered,
        cycle=cycle,
        where=dimensions.where_label(where),
        window=window,
        runs_analyzed=analyzed_runs,
        results_analyzed=len(rows),
        untagged=untagged,
        values=tuple(values),
        only_here=tuple(only_here[:MAX_ONLY_HERE]),
        curve=tuple(
            CurvePoint(day=day, value=value, passed=p, failed=f)
            for (day, value), (p, f) in sorted(curve.items())
            if day
        ),
    )
