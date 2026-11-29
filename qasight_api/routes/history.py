from __future__ import annotations

import os

from fastapi import APIRouter, HTTPException, Query

from qasight.config.errors import ConfigError
from qasight.config.loader import discover_and_load
from qasight.history.read_model import get_run, list_run_sessions
from qasight.history.report_links import local_report_links
from qasight.history.snapshots import snapshot_file_names, snapshot_url_base
from qasight.services.dimensions import run_matches
from qasight.services.run_failures import load_run_failures
from qasight_api.models import (
    DeleteRunsRequest,
    DeleteRunsResponse,
    FailingTestItem,
    FailureGroupItem,
    RetentionSettings,
    RunDetail,
    RunDetailResponse,
    RunFailuresResponse,
    RunListItem,
    RunListResponse,
    RunMarkdownResponse,
    RunPyramidResponse,
    RunReportsResponse,
    RunSettingsResponse,
    StageHealth,
)
from qasight_api.routes.hardware import where_filter
from qasight_api.routes.triage import triage_item
from qasight_api.security import read_config_path

router = APIRouter(prefix="/api/v1", tags=["history"])


@router.get("/runs", response_model=RunListResponse)
def list_runs(
    limit: int = Query(30, ge=1, le=500),
    cycle: str | None = None,
    where: str | None = Query(
        None,
        max_length=500,
        description="Only runs that ran here (or have a test that did): "
        "'hardware=gen4;node=node-07', commas for any of several values, * globs.",
    ),
) -> RunListResponse:
    """Recent runs, newest first; ``cycle`` keeps only that cycle's, ``where`` only matching hardware."""
    filters = where_filter(where)
    sessions = (
        list_run_sessions(
            limit=limit, cycle=cycle or None, keep=lambda run: run_matches(run, filters)
        )
        if filters
        else list_run_sessions(limit=limit, cycle=cycle or None)
    )
    items = [
        RunListItem(
            run_id=s.run_id,
            created_at=s.created_at,
            returncode=s.returncode,
            status=s.status.value if s.status is not None else None,
            cycle=s.cycle,
            health_pct=s.health_pct,
            total_tests=s.total_tests,
            passed=s.passed,
            failed=s.failed,
            skipped=s.skipped,
            broken=s.broken,
            links_under_static=s.links_under_static,
            branch=s.branch,
            commit=s.commit,
            environment=s.environment,
            release=s.release,
        )
        for s in sessions
    ]
    return RunListResponse(items=items)


@router.post("/runs:delete", response_model=DeleteRunsResponse)
def delete_runs(body: DeleteRunsRequest) -> DeleteRunsResponse:
    """Delete the chosen runs: rows, per-test rows and report copies. Can't be undone.

    A run still running is skipped. In accounts mode this needs the admin role.
    """
    from qasight.history.retention import delete_runs as delete_run_history

    report = delete_run_history(body.run_ids)
    return DeleteRunsResponse(
        deleted=list(report.run_ids),
        test_rows_deleted=report.test_rows_deleted,
        snapshots_deleted=report.snapshots_deleted,
        skipped_running=list(report.skipped_running),
        not_found=list(report.not_found),
        errors=list(report.errors),
    )


@router.get("/run-settings", response_model=RunSettingsResponse)
def run_settings() -> RunSettingsResponse:
    """How long runs are kept (``history.retention``) and the default stage time limit.

    Read from ``qasight.yaml``, with ``TESTO_RETENTION_DAYS`` /
    ``TESTO_RETENTION_RUNS_PER_CYCLE`` on top (they also work without a file). The
    server reads retention when it starts, so restart it after an edit.
    """
    from qasight.config.errors import ConfigError
    from qasight.config.history_section import (
        SERVER_PRUNE_INTERVAL_S,
        HistoryConfig,
        with_env_overrides,
    )
    from qasight.project_root import find_project_root
    from qasight.project_settings import effective_settings
    from qasight_api.models import ProjectSetting

    cfg = None
    try:
        cfg = discover_and_load()
    except ConfigError:
        pass
    try:
        retention = with_env_overrides(cfg.history if cfg else HistoryConfig()).retention
    except ConfigError:
        retention = cfg.history.retention if cfg else HistoryConfig().retention
    return RunSettingsResponse(
        config_found=cfg is not None,
        retention=RetentionSettings(
            days=retention.days,
            runs_per_cycle=retention.runs_per_cycle,
            enabled=retention.enabled,
        ),
        cleanup_interval_hours=SERVER_PRUNE_INTERVAL_S / 3600 if retention.enabled else None,
        default_stage_timeout_s=cfg.defaults.timeout_s if cfg else None,
        project_folder=str(find_project_root()),
        settings=[
            ProjectSetting(name=s.name, env=s.env, value=s.value, source=s.source)
            for s in effective_settings()
        ],
    )


@router.get("/runs/{run_id}", response_model=RunDetailResponse)
def get_run_detail(run_id: str) -> RunDetailResponse:
    record = get_run(run_id=run_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return RunDetailResponse(
        run=RunDetail(
            run_id=record.run_id,
            status=record.status.value if record.status is not None else None,
            created_at=record.created_at,
            started_at=record.started_at,
            finished_at=record.finished_at,
            test_kind=record.test_kind,
            cycle=record.cycle,
            returncode=record.returncode,
            wall_duration_ms=record.wall_duration_ms,
            metrics_duration_ms=record.metrics_duration_ms,
            total_tests=record.total_tests,
            passed=record.passed,
            failed=record.failed,
            broken=record.broken,
            skipped=record.skipped,
            avg_case_ms=record.avg_case_ms,
            health_pct=record.health_pct,
            target_repo=record.target_repo,
            snapshot_dir=record.snapshot_dir,
            audit_json=record.audit_json,
            branch=record.branch,
            commit=record.commit,
            base_branch=record.base_branch,
            environment=record.environment,
            release=record.release,
            repository=record.repository,
            coverage_pct=record.coverage_pct,
            coverage_covered=record.coverage_covered,
            coverage_total=record.coverage_total,
            stage_health=[
                StageHealth(
                    name=str(s.get("name")),
                    framework=s.get("framework"),
                    total_tests=s.get("total_tests"),
                    passed=s.get("passed"),
                    failed=s.get("failed"),
                    broken=s.get("broken"),
                    skipped=s.get("skipped"),
                    health_pct=s.get("health_pct"),
                    crash_kind=s.get("crash_kind"),
                    crash_detail=s.get("crash_detail"),
                )
                for s in record.stage_health
            ],
        ),
        metrics=None,
        sync=None,
    )


@router.get("/runs/{run_id}/reports", response_model=RunReportsResponse)
def get_run_reports(run_id: str) -> RunReportsResponse:
    record = get_run(run_id=run_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    allure_base = os.getenv("ALLURE_SERVER_URL", "").rstrip("/")
    allure_url = None
    if allure_base:
        from qasight.history.report_links import allure_report_url_for_run

        allure_url = allure_report_url_for_run(run_id)
    return RunReportsResponse(
        allure_server_url=allure_url,
        static_links=local_report_links(run_id),
        artifact_links=snapshot_file_names(record=record),
        artifacts_url=snapshot_url_base(record=record),
    )


@router.get("/runs/{run_id}/failures", response_model=RunFailuresResponse)
def get_run_failures(run_id: str) -> RunFailuresResponse:
    """The run's failing tests: message, stage, how long each has been failing, flaky or not."""
    failures = load_run_failures(run_id)
    if failures is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    return RunFailuresResponse(
        run_id=failures.run_id,
        runs_considered=failures.runs_considered,
        new_failures=failures.new_failures,
        baseline_run_id=failures.baseline_run_id,
        baseline_branch=failures.baseline_branch,
        rerun_commands=list(failures.rerun_commands),
        tests=[
            FailingTestItem(**{**vars(t), "triage": triage_item(t.triage) if t.triage else None})
            for t in failures.tests
        ],
        groups=[
            FailureGroupItem(message=g.message, count=g.count, keys=list(g.keys))
            for g in failures.groups
        ],
    )


@router.get("/runs/{run_id}/markdown", response_model=RunMarkdownResponse)
def get_run_markdown(run_id: str) -> RunMarkdownResponse:
    """The run as Markdown (headline, stages, failing tests, changes since its baseline).

    The same text as ``qasight report markdown --run-id``, so the UI's "Copy summary"
    pastes into a pull request, Confluence, Notion or Jira the way the CLI's does.
    """
    from qasight.services.run_summary_markdown import load_run_summary, render_markdown

    summary = load_run_summary(run_id=run_id)
    if summary is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")
    text = render_markdown(summary)
    # The first line is a hidden marker the GitHub Action finds its comment by; a paste doesn't need it.
    if text.startswith("<!--"):
        text = text.split("\n", 1)[1] if "\n" in text else ""
    return RunMarkdownResponse(run_id=run_id, markdown=text.lstrip("\n"))


@router.get("/runs/{run_id}/pyramid", response_model=RunPyramidResponse)
def get_run_pyramid(run_id: str, config_path: str | None = None) -> RunPyramidResponse:
    """Unit/integration/e2e tier composition for a run (UI/API parity with ``qasight report pyramid``)."""
    from qasight.reporting.pyramid_data import build_pyramid_model, run_needs_config_tiers
    from qasight.reporting.pyramid_viz import classify_shape

    record = get_run(run_id=run_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Run not found: {run_id}")

    # Runs record each stage's tier. Only older records without one fall back
    # to the tiers in the current YAML.
    stages: tuple = ()
    if record.cycle and run_needs_config_tiers(record):
        try:
            cfg = discover_and_load(config_path=read_config_path(config_path))
        except ConfigError as exc:
            raise HTTPException(status_code=503, detail=f"config error: {exc}") from exc
        plan = cfg.cycles.get(record.cycle)
        if plan is not None:
            stages = plan.stages

    model = build_pyramid_model(record, stages)
    shape, message = classify_shape(model)
    return RunPyramidResponse(
        unit=model.unit,
        integration=model.integration,
        e2e=model.e2e,
        shape=shape.value,
        message=message,
    )
