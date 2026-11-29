"""Performance numbers per test (throughput, IOPS, latency...) and the builds that got slower.

A test reports a number by giving itself a label ``metric.<name>`` whose value is
a number and an optional unit: ``metric.read_bw = "1830 MB/s"``,
``metric.p99_latency = "2.4 ms"``. JUnit writers put labels in a ``<testcase>``'s
``<properties>``, so in pytest it is one line::

    record_property("metric.read_bw", "1830 MB/s")

and :mod:`~qasight.reporting.fio_import` turns a ``fio --output-format=json``
report into one test per job with its bandwidth, IOPS and latency percentiles.

Whether higher is better comes from the unit and name (``/s``, ``iops``,
``throughput`` -> higher; ``ms``, ``latency``, ``p99`` -> lower), or from a label
``metric.<name>.better = higher|lower``.

:func:`perf_report` compares each number in a run (default: the cycle's latest;
when it has a release, that release's latest number on each environment)
with the median of the same test, metric **and environment** (hardware, node,
protocol...; :mod:`~qasight.services.dimensions`) over the runs before it; when the
run has a release, only runs of other releases count, so a release's own repeat
runs don't hide its regression. It is a
regression when it is worse by more than ``threshold_pct`` and by more than twice
the usual run-to-run spread (median absolute deviation), so noisy numbers don't
cry wolf. :func:`metric_series` gives one test's metric over time, one line per
value of a dimension: the "curve per hardware".
"""

from __future__ import annotations

import re
import statistics
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Any

from qasight.history.cases import cases_for_run
from qasight.history.read_model import list_cycle_runs
from qasight.history.views import CompletedRunView
from qasight.services import dimensions

METRIC_PREFIX = "metric."
BETTER_SUFFIX = ".better"
DEFAULT_WINDOW = 30
DEFAULT_THRESHOLD_PCT = 10.0
MAX_POINTS = 60
_NUMBER = re.compile(r"^\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*(.*?)\s*$")
_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}(?!\d))")
_LOWER_UNITS = frozenset(
    {"ns", "us", "µs", "ms", "s", "sec", "secs", "seconds", "min", "%cpu", "errors"}
)
_HIGHER_NAME = re.compile(r"(throughput|bandwidth|\bbw\b|_bw|bw_|iops|ops|qps|tps|rate|speed|hit)")
_LOWER_NAME = re.compile(
    r"(latency|\blat\b|_lat|lat_|p\d{2}|time|duration|elapsed|wait|error|fail|cpu|mem|retries)"
)


@dataclass(frozen=True)
class Metric:
    name: str
    value: float
    unit: str = ""
    # "higher", "lower" or "" (unknown: any big change is reported as "changed").
    better: str = ""


@dataclass(frozen=True)
class PerfPoint:
    run_id: str
    created_at: float
    value: float
    release: str | None = None
    commit: str | None = None


@dataclass(frozen=True)
class PerfItem:
    cycle: str
    key: str
    name: str
    metric: str
    unit: str
    better: str
    # Where it ran: "hardware=gen4, protocol=nfs4" (the baseline only uses the same).
    environment: str
    value: float
    baseline: float | None
    change_pct: float | None
    noise_pct: float | None
    # "regressed", "improved", "changed", "ok" or "new" (no earlier value to compare).
    verdict: str
    run_id: str
    points: tuple[PerfPoint, ...] = ()


@dataclass(frozen=True)
class PerfReport:
    cycle: str
    run_id: str | None
    release: str | None
    where: str
    window: int
    threshold_pct: float
    runs_analyzed: int
    items: tuple[PerfItem, ...]

    @property
    def regressions(self) -> int:
        return sum(1 for i in self.items if i.verdict == "regressed")

    @property
    def improvements(self) -> int:
        return sum(1 for i in self.items if i.verdict == "improved")


@dataclass(frozen=True)
class SeriesLine:
    value: str
    points: tuple[PerfPoint, ...]


@dataclass(frozen=True)
class MetricSeries:
    cycle: str
    key: str
    name: str
    metric: str
    unit: str
    better: str
    by: str
    lines: tuple[SeriesLine, ...] = field(default_factory=tuple)


def parse_value(raw: str) -> tuple[float, str] | None:
    """``"1830 MB/s"`` -> ``(1830.0, "MB/s")``; ``None`` when it doesn't start with a number."""
    # "1,830 MB/s": drop thousands separators between digits first.
    match = _NUMBER.match(_THOUSANDS.sub("", str(raw or "")))
    if not match:
        return None
    try:
        number = float(match.group(1))
    except ValueError:
        return None
    if number != number or number in (float("inf"), float("-inf")):
        return None
    return number, match.group(2)[:20]


def infer_better(name: str, unit: str) -> str:
    """``"higher"``, ``"lower"`` or ``""`` from a metric's unit, then its name."""
    u = unit.strip().lower()
    n = name.lower()
    if u.endswith("/s") or u in ("iops", "ops", "qps", "tps", "hz", "x"):
        return "higher"
    if u in _LOWER_UNITS:
        return "lower"
    if _LOWER_NAME.search(n):
        return "lower"
    if _HIGHER_NAME.search(n):
        return "higher"
    return ""


def case_metrics(case: Mapping[str, Any]) -> dict[str, Metric]:
    """The ``metric.*`` numbers a test result carries, by metric name."""
    raw: dict[str, tuple[float, str]] = {}
    better: dict[str, str] = {}
    for label in case.get("labels") or ():
        if not isinstance(label, Mapping):
            continue
        name = str(label.get("name") or "").strip()
        if not name.lower().startswith(METRIC_PREFIX):
            continue
        metric = name[len(METRIC_PREFIX) :].strip()
        value = str(label.get("value") or "").strip()
        if metric.lower().endswith(BETTER_SUFFIX):
            word = value.lower()
            if word in ("higher", "lower"):
                better[metric[: -len(BETTER_SUFFIX)]] = word
            continue
        if metric and (parsed := parse_value(value)) is not None:
            raw[metric] = parsed
    return {
        m: Metric(name=m, value=v, unit=u, better=better.get(m) or infer_better(m, u))
        for m, (v, u) in raw.items()
    }


def _verdict(
    value: float, prior: list[float], better: str, threshold_pct: float
) -> tuple[float | None, float | None, float | None, str]:
    """``(baseline, change_pct, noise_pct, verdict)`` of ``value`` against earlier ``prior``."""
    if not prior:
        return None, None, None, "new"
    baseline = statistics.median(prior)
    if baseline == 0:
        return baseline, None, None, "ok" if value == 0 else "changed"
    change = 100.0 * (value - baseline) / abs(baseline)
    noise = 0.0
    if len(prior) >= 3:
        mad = statistics.median(abs(p - baseline) for p in prior)
        noise = 100.0 * 1.4826 * mad / abs(baseline)
    limit = max(threshold_pct, 2.0 * noise)
    if abs(change) <= limit:
        verdict = "ok"
    elif not better:
        verdict = "changed"
    else:
        worse = change < 0 if better == "higher" else change > 0
        verdict = "regressed" if worse else "improved"
    return baseline, round(change, 1), round(noise, 1), verdict


def _runs(cycle: str, run_id: str | None, window: int) -> list[CompletedRunView]:
    """The target run and up to ``window`` runs before it, oldest first."""
    runs = list_cycle_runs(cycle)
    start = 0
    if run_id:
        found = next((i for i, r in enumerate(runs) if r.run_id == run_id), None)
        if found is None:
            return []
        start = found
    return list(reversed(runs[start : start + window + 1]))


_ORDER = {"regressed": 0, "changed": 1, "improved": 2, "new": 3, "ok": 4}


def perf_report(
    *,
    cycle: str,
    run_id: str | None = None,
    window: int = DEFAULT_WINDOW,
    threshold_pct: float = DEFAULT_THRESHOLD_PCT,
    where: Mapping[str, Iterable[str]] | None = None,
) -> PerfReport:
    """Every metric of one run against its baseline (see the module docstring)."""
    window = max(1, int(window))
    where = dict(where or {})
    runs = _runs(cycle, run_id, window)
    if not runs:
        return PerfReport(
            cycle, run_id, None, dimensions.where_label(where), window, threshold_pct, 0, ()
        )
    target = runs[-1]
    series: dict[tuple[str, str, str], list[PerfPoint]] = {}
    current: dict[tuple[str, str, str], tuple[Metric, str, PerfPoint]] = {}
    analyzed = 0
    for run in runs:
        cases = cases_for_run(run)
        if not cases:
            continue
        analyzed += 1
        held = dimensions.stage_dims(run)
        for test_key, case in cases.items():
            metrics = case_metrics(case)
            if not metrics:
                continue
            dims = dimensions.test_dims(run, case, stages=held)
            if where and not dimensions.matches(dims, where):
                continue
            lane = dimensions.canonical(dims)
            for metric in metrics.values():
                ident = (test_key, metric.name, lane)
                point = PerfPoint(run.run_id, run.created_at, metric.value, run.release, run.commit)
                series.setdefault(ident, []).append(point)
                # The release's latest number on each environment is what is judged.
                if run is target or (target.release and run.release == target.release):
                    current[ident] = (metric, str(case.get("name") or test_key), point)

    items: list[PerfItem] = []
    for ident, (metric, name, here) in current.items():
        test_key, metric_name, lane = ident
        points = series.get(ident, [])
        prior = [p for p in points if p.created_at < here.created_at]
        # A release is judged against the releases before it, not its own earlier runs
        # (which may already carry the regression).
        earlier = [p for p in prior if target.release and p.release != target.release] or prior
        baseline, change, noise, verdict = _verdict(
            metric.value, [p.value for p in earlier], metric.better, threshold_pct
        )
        items.append(
            PerfItem(
                cycle=cycle,
                key=test_key,
                name=name,
                metric=metric_name,
                unit=metric.unit,
                better=metric.better,
                environment=lane,
                value=metric.value,
                baseline=baseline,
                change_pct=change,
                noise_pct=noise,
                verdict=verdict,
                run_id=here.run_id,
                points=tuple(points[-MAX_POINTS:]),
            )
        )
    items.sort(
        key=lambda i: (_ORDER.get(i.verdict, 9), -abs(i.change_pct or 0.0), i.name, i.metric)
    )
    return PerfReport(
        cycle=cycle,
        run_id=target.run_id,
        release=target.release,
        where=dimensions.where_label(where),
        window=window,
        threshold_pct=threshold_pct,
        runs_analyzed=analyzed,
        items=tuple(items),
    )


def metric_series(
    *,
    cycle: str,
    key: str,
    metric: str,
    by: str = "hardware",
    window: int = 50,
    where: Mapping[str, Iterable[str]] | None = None,
) -> MetricSeries | None:
    """One test's ``metric`` over the last ``window`` runs, one line per value of ``by``.

    ``None`` when no run has that test with that metric.
    """
    by = by.strip().lower()
    where = dict(where or {})
    lines: dict[str, list[PerfPoint]] = {}
    found: Metric | None = None
    name = key
    for run in reversed(list_cycle_runs(cycle, limit=max(1, int(window)))):
        case = cases_for_run(run).get(key)
        if not case:
            continue
        m = case_metrics(case).get(metric)
        if m is None:
            continue
        dims = dimensions.test_dims(run, case)
        if where and not dimensions.matches(dims, where):
            continue
        found, name = m, str(case.get("name") or key)
        lines.setdefault(dims.get(by, "") or "(not set)", []).append(
            PerfPoint(run.run_id, run.created_at, m.value, run.release, run.commit)
        )
    if found is None:
        return None
    return MetricSeries(
        cycle=cycle,
        key=key,
        name=name,
        metric=metric,
        unit=found.unit,
        better=found.better,
        by=by,
        lines=tuple(SeriesLine(v, tuple(p[-MAX_POINTS:])) for v, p in sorted(lines.items())),
    )


def has_metrics(case: Mapping[str, Any]) -> bool:
    """True when the result carries at least one ``metric.*`` label."""
    return any(
        isinstance(label, Mapping)
        and str(label.get("name") or "").lower().startswith(METRIC_PREFIX)
        for label in case.get("labels") or ()
    )
