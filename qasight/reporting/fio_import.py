"""Convert a fio JSON report (``fio --output-format=json``) into Allure ``*-result.json`` dicts.

fio is the standard storage benchmark: it has no pass/fail tests, it measures.
Each job becomes one result named ``fio › <jobname>``: passed when fio reports no
error for it (``"error": 0``), failed otherwise. Its numbers become ``metric.*``
labels, which :mod:`qasight.services.perf_metrics` tracks run over run:

    read_bw / write_bw / trim_bw          MB/s   (fio's ``bw`` is KiB/s)
    read_iops / write_iops / trim_iops    IOPS
    read_lat_mean / write_lat_mean        ms     (total latency, ``lat_ns``)
    read_lat_p99 / write_lat_p99          ms     (completion latency, ``clat_ns``)
    read_lat_p99_9 / write_lat_p99_9      ms

Only directions that moved data (``io_bytes > 0``) get numbers, so a read-only job
has no ``write_*`` metrics. fio's old microsecond fields (``clat``, ``lat``) are read
when the nanosecond ones are missing. A job's ``job options`` (``bs``, ``rw``,
``iodepth``, ``numjobs``) become labels, so two jobs with the same name and
different settings read apart.
"""

from __future__ import annotations

from typing import Any

from qasight.reporting.imported_results import make_result

_DIRECTIONS = ("read", "write", "trim")
# Kept short: a test keeps at most 20 labels, and the metrics need most of them.
_OPTION_LABELS = ("rw", "bs", "iodepth", "numjobs")


def is_fio_report(data: Any) -> bool:
    return (
        isinstance(data, dict)
        and isinstance(data.get("jobs"), list)
        and ("fio version" in data or "global options" in data)
    )


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _latency_ms(stats: dict[str, Any], ns_key: str, us_key: str) -> dict[str, Any] | None:
    """A latency block and its scale to ms (``clat_ns`` in ns, the old ``clat`` in us)."""
    block = stats.get(ns_key)
    if isinstance(block, dict):
        return {"block": block, "to_ms": 1e-6}
    block = stats.get(us_key)
    if isinstance(block, dict):
        return {"block": block, "to_ms": 1e-3}
    return None


def _percentile(block: dict[str, Any], wanted: float) -> float | None:
    percentiles = block.get("percentile")
    if not isinstance(percentiles, dict):
        return None
    for key, value in percentiles.items():
        try:
            if abs(float(key) - wanted) < 1e-6:
                return _num(value)
        except ValueError:
            continue
    return None


def _fmt(value: float) -> str:
    return f"{value:.4g}" if abs(value) < 1000 else f"{value:.0f}"


def _metrics(job: dict[str, Any]) -> list[dict[str, str]]:
    labels: list[dict[str, str]] = []

    def add(name: str, value: float | None, unit: str) -> None:
        if value is not None:
            labels.append({"name": f"metric.{name}", "value": f"{_fmt(value)} {unit}".strip()})

    for direction in _DIRECTIONS:
        stats = job.get(direction)
        if not isinstance(stats, dict) or not (_num(stats.get("io_bytes")) or 0) > 0:
            continue
        bw = _num(stats.get("bw"))
        add(f"{direction}_bw", bw * 1024 / 1e6 if bw is not None else None, "MB/s")
        add(f"{direction}_iops", _num(stats.get("iops")), "IOPS")
        total = _latency_ms(stats, "lat_ns", "lat")
        if total is not None and (mean := _num(total["block"].get("mean"))) is not None:
            add(f"{direction}_lat_mean", mean * total["to_ms"], "ms")
        clat = _latency_ms(stats, "clat_ns", "clat")
        if clat is not None:
            for wanted, suffix in ((99.0, "p99"), (99.9, "p99_9")):
                value = _percentile(clat["block"], wanted)
                add(
                    f"{direction}_lat_{suffix}",
                    value * clat["to_ms"] if value is not None else None,
                    "ms",
                )
    return labels


def fio_results_for_report(
    data: dict[str, Any], *, tool: str, fallback_ms: int
) -> list[dict[str, Any]]:
    start_ms = int((_num(data.get("timestamp_ms")) or 0) or fallback_ms)
    results: list[dict[str, Any]] = []
    for index, job in enumerate(data["jobs"]):
        if not isinstance(job, dict):
            continue
        name = str(job.get("jobname") or f"job {index + 1}")
        raw_options = job.get("job options")
        options: dict[str, Any] = raw_options if isinstance(raw_options, dict) else {}
        option_labels = [
            {"name": key, "value": str(options[key])}
            for key in _OPTION_LABELS
            if options.get(key) not in (None, "")
        ]
        error = job.get("error")
        failed = isinstance(error, int) and not isinstance(error, bool) and error != 0
        elapsed_s = _num(job.get("elapsed"))
        runtime = _num(job.get("job_runtime")) or (elapsed_s * 1000 if elapsed_s else None)
        settings = ", ".join(f"{lab['name']}={lab['value']}" for lab in option_labels[:4])
        results.append(
            make_result(
                tool=tool,
                framework="fio",
                language="c",
                name=name,
                full_name=f"fio › {name}" + (f" [{settings}]" if settings else ""),
                status="failed" if failed else "passed",
                start_ms=start_ms,
                duration_ms=int(runtime or 0),
                suite="fio",
                message=f"fio reported error {error} for job {name!r}" if failed else None,
                labels=[*option_labels, *_metrics(job)],
            )
        )
    return results
