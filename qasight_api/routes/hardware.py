"""Results split by what they ran on: ``/analytics/hardware``, ``/analytics/matrix``, ``/analytics/perf``.

The same services as ``qasight hardware``, ``qasight matrix`` and ``qasight perf``
(``qasight/services/hardware_health.py``, ``matrix.py``, ``perf_metrics.py``). Every
route takes ``where=hardware=gen4;node=node-07`` (``;`` between keys, commas for any
of several values, ``*`` globs; ``qasight/services/dimensions.py``).
"""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from qasight.services.dimensions import InvalidWhere, parse_where_query
from qasight_api.models import ApiModel

router = APIRouter(prefix="/api/v1", tags=["analytics"])

_WHERE = Query(
    None,
    max_length=500,
    description="Only results that ran here: 'hardware=gen4;node=node-07' "
    "(commas for any of several values, * globs).",
)


def where_filter(raw: str | None) -> dict[str, tuple[str, ...]]:
    """A ``where`` query value as a filter; 422 when it can't be read."""
    try:
        return parse_where_query(raw)
    except InvalidWhere as exc:
        raise HTTPException(status_code=422, detail=f"where: {exc}") from exc


class HardwareValueItem(ApiModel):
    value: str
    results: int
    passed: int
    failed: int
    skipped: int
    runs: int
    tests: int
    flaky: int
    last_seen: float
    pass_rate: float | None
    failing_tests: list[str]
    suspect: bool
    suspect_reason: str
    shared_fail_pct: float | None
    others_fail_pct: float | None


class OnlyHereItem(ApiModel):
    cycle: str
    key: str
    name: str
    value: str
    failed_here: int
    ran_here: int
    passed_elsewhere: int
    ran_elsewhere: int
    message: str


class CurvePointItem(ApiModel):
    day: str
    value: str
    passed: int
    failed: int
    pass_rate: float | None


class HardwareResponse(ApiModel):
    key: str
    keys: list[str]
    cycle: str | None
    where: str
    window: int
    runs_analyzed: int
    results_analyzed: int
    untagged: int
    values: list[HardwareValueItem]
    only_here: list[OnlyHereItem]
    curve: list[CurvePointItem]


class MatrixCellItem(ApiModel):
    row: str
    col: str
    state: str
    passed: int
    failed: int
    skipped: int
    runs: int
    run_ids: list[str]
    latest_at: float
    pass_rate: float | None


class MatrixResponse(ApiModel):
    rows_by: str
    cols_by: str
    rows: list[str]
    cols: list[str]
    cells: list[MatrixCellItem]
    cycle: str | None
    where: str
    window: int
    runs_analyzed: int
    keys: list[str]
    missing: int
    failing: int


class PerfPointItem(ApiModel):
    run_id: str
    created_at: float
    value: float
    release: str | None
    commit: str | None


class PerfItemModel(ApiModel):
    cycle: str
    key: str
    name: str
    metric: str
    unit: str
    better: str
    environment: str
    value: float
    baseline: float | None
    change_pct: float | None
    noise_pct: float | None
    verdict: str
    run_id: str
    points: list[PerfPointItem]


class PerfResponse(ApiModel):
    cycle: str
    run_id: str | None
    release: str | None
    where: str
    window: int
    threshold_pct: float
    runs_analyzed: int
    regressions: int
    improvements: int
    items: list[PerfItemModel]


class SeriesLineItem(ApiModel):
    value: str
    points: list[PerfPointItem]


class PerfSeriesResponse(ApiModel):
    cycle: str
    key: str
    name: str
    metric: str
    unit: str
    better: str
    by: str
    lines: list[SeriesLineItem]


@router.get("/analytics/hardware", response_model=HardwareResponse)
def get_hardware(
    by: str | None = Query(None, max_length=60, description="Dimension key (default: hardware)."),
    cycle: str | None = Query(None, max_length=512, description="One cycle (default: all)."),
    window: int = Query(50, ge=1, le=500),
    where: str | None = _WHERE,
) -> HardwareResponse:
    """Pass rate, failures, flaky tests and suspect values per hardware, node, site or other key."""
    from qasight.services.hardware_health import hardware_report

    report = hardware_report(key=by, cycle=cycle or None, window=window, where=where_filter(where))
    return HardwareResponse(
        key=report.key,
        keys=list(report.keys),
        cycle=report.cycle,
        where=report.where,
        window=report.window,
        runs_analyzed=report.runs_analyzed,
        results_analyzed=report.results_analyzed,
        untagged=report.untagged,
        values=[
            HardwareValueItem(
                **{**vars(v), "failing_tests": list(v.failing_tests)}, pass_rate=v.pass_rate
            )
            for v in report.values
        ],
        only_here=[OnlyHereItem(**vars(o)) for o in report.only_here],
        curve=[CurvePointItem(**vars(p), pass_rate=p.pass_rate) for p in report.curve],
    )


@router.get("/analytics/matrix", response_model=MatrixResponse)
def get_matrix(
    rows: str = Query("release", max_length=60),
    cols: str = Query("hardware", max_length=60),
    cycle: str | None = Query(None, max_length=512),
    window: int = Query(50, ge=1, le=500),
    expect: str | None = Query(
        None, max_length=500, description="Column values every row must have: 'gen3,gen4,gen5'."
    ),
    where: str | None = _WHERE,
) -> MatrixResponse:
    """Pass rate per rows x cols (release, branch, commit, cycle or any key), missing cells included."""
    from qasight.services.matrix import build_matrix

    report = build_matrix(
        rows=rows,
        cols=cols,
        cycle=cycle or None,
        window=window,
        where=where_filter(where),
        expect=[expect] if expect else (),
    )
    return MatrixResponse(
        rows_by=report.rows_by,
        cols_by=report.cols_by,
        rows=list(report.rows),
        cols=list(report.cols),
        cells=[
            MatrixCellItem(**{**vars(c), "run_ids": list(c.run_ids)}, pass_rate=c.pass_rate)
            for c in report.cells
        ],
        cycle=report.cycle,
        where=report.where,
        window=report.window,
        runs_analyzed=report.runs_analyzed,
        keys=list(report.keys),
        missing=report.missing,
        failing=report.failing,
    )


def _points(points: tuple) -> list[PerfPointItem]:  # type: ignore[type-arg]
    return [PerfPointItem(**vars(p)) for p in points]


@router.get("/analytics/perf", response_model=PerfResponse)
def get_perf(
    cycle: str = Query(..., max_length=512),
    run_id: str | None = Query(None, max_length=64),
    window: int = Query(30, ge=1, le=200),
    threshold: float = Query(10.0, ge=0.0, le=1000.0),
    where: str | None = _WHERE,
) -> PerfResponse:
    """Each performance number of a run (or release) against earlier releases on the same hardware."""
    from qasight.services.perf_metrics import perf_report

    report = perf_report(
        cycle=cycle,
        run_id=run_id,
        window=window,
        threshold_pct=threshold,
        where=where_filter(where),
    )
    return PerfResponse(
        cycle=report.cycle,
        run_id=report.run_id,
        release=report.release,
        where=report.where,
        window=report.window,
        threshold_pct=report.threshold_pct,
        runs_analyzed=report.runs_analyzed,
        regressions=report.regressions,
        improvements=report.improvements,
        items=[PerfItemModel(**{**vars(i), "points": _points(i.points)}) for i in report.items],
    )


@router.get("/analytics/perf/series", response_model=PerfSeriesResponse)
def get_perf_series(
    cycle: str = Query(..., max_length=512),
    key: str = Query(..., max_length=500),
    metric: str = Query(..., max_length=200),
    by: str = Query("hardware", max_length=60),
    window: int = Query(50, ge=1, le=500),
    where: str | None = _WHERE,
) -> PerfSeriesResponse:
    """One test's metric over time, one line per value of ``by``: the curve per hardware."""
    from qasight.services.perf_metrics import metric_series

    series = metric_series(
        cycle=cycle, key=key, metric=metric, by=by, window=window, where=where_filter(where)
    )
    if series is None:
        raise HTTPException(status_code=404, detail=f"No run of {cycle} has {metric} for that test")
    return PerfSeriesResponse(
        cycle=series.cycle,
        key=series.key,
        name=series.name,
        metric=series.metric,
        unit=series.unit,
        better=series.better,
        by=series.by,
        lines=[
            SeriesLineItem(value=line.value, points=_points(line.points)) for line in series.lines
        ],
    )
