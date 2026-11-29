"""CTRF import (reporting/ctrf_import.py) and export (services/ctrf_export.py)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from qasight.cli.app import app
from qasight.reporting.ctrf_import import ctrf_results_for_report, is_ctrf_report
from qasight.repository.db import reset_repository_cache
from qasight.repository.db_config import reset_engine_cache
from qasight.services.project_setup import looks_like_results

REPORT = {
    "reportFormat": "CTRF",
    "specVersion": "0.0.0",
    "results": {
        "tool": {"name": "jest"},
        "summary": {
            "tests": 4,
            "passed": 2,
            "failed": 1,
            "skipped": 1,
            "start": 1000,
            "stop": 9000,
        },
        "tests": [
            {"name": "adds", "status": "passed", "duration": 12, "suite": ["cart", "math"]},
            {"name": "retries", "status": "passed", "duration": 5, "flaky": True, "retries": 2},
            {
                "name": "totals",
                "status": "failed",
                "duration": 30,
                "message": "expect(received).toBe(expected)",
                "trace": "Error: expected 42\n    at Object.<anonymous> (src/cart.test.ts:9:5)",
                "filePath": "src/cart.test.ts",
                "tags": ["smoke"],
            },
            {"name": "later", "status": "pending", "duration": 0},
        ],
    },
}


def test_ctrf_maps_statuses_flaky_and_names() -> None:
    assert is_ctrf_report(REPORT)
    old = {"results": {"tool": {"name": "x"}, "tests": []}}  # before reportFormat existed
    assert is_ctrf_report(old) and not is_ctrf_report({"results": {"tests": []}})
    results = ctrf_results_for_report(REPORT, tool="ingest", fallback_ms=0)
    by_name = {r["name"]: r for r in results}
    assert [by_name[n]["status"] for n in ("adds", "retries", "totals", "later")] == [
        "passed",
        "passed",
        "failed",
        "skipped",
    ]
    assert by_name["retries"]["statusDetails"]["flaky"] is True
    assert by_name["totals"]["fullName"] == "src/cart.test.ts › totals"
    assert by_name["adds"]["fullName"] == "cart › math › adds"
    assert "src/cart.test.ts:9" in by_name["totals"]["statusDetails"]["trace"]


def test_ingest_finds_a_ctrf_file_and_export_writes_it_back(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    for name in ("TESTO_API_TOKEN", "TESTO_SERVER_URL", "CLAUDECODE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'history.db'}")
    monkeypatch.setattr("qasight.paths.ORCHESTRATOR_ROOT", tmp_path)
    monkeypatch.setattr("qasight.paths.STATIC_HISTORY_ROOT", tmp_path / "static" / "history")
    monkeypatch.chdir(tmp_path)
    reset_engine_cache()
    reset_repository_cache()
    try:
        report = tmp_path / "ctrf" / "ctrf-report.json"
        report.parent.mkdir()
        report.write_text(json.dumps(REPORT), encoding="utf-8")
        assert looks_like_results(report)
        runner = CliRunner()
        result = runner.invoke(app, ["ingest", str(report), "--cycle", "web"])
        assert result.exit_code == 1, result.output  # one test failed

        out = tmp_path / "out.json"
        exported = runner.invoke(app, ["export", "ctrf", "--cycle", "web", "-o", str(out)])
        assert exported.exit_code == 0, exported.output
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["reportFormat"] == "CTRF"
        summary = data["results"]["summary"]
        assert (summary["tests"], summary["passed"], summary["failed"], summary["skipped"]) == (
            4,
            2,
            1,
            1,
        )
        failed = next(t for t in data["results"]["tests"] if t["status"] == "failed")
        assert "src/cart.test.ts:9" in failed["trace"]
        assert is_ctrf_report(data)
    finally:
        reset_repository_cache()
        reset_engine_cache()
