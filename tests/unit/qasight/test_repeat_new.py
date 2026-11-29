"""``qasight run --repeat-new``: which tests are new, and the verdict (services/repeat_new.py)."""

from __future__ import annotations

import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from qasight.cli.app import app
from qasight.mcp_server import HistoryTools
from qasight.repository.db import reset_repository_cache
from qasight.repository.db_config import reset_engine_cache
from qasight.services import repeat_new

BASE = """<testsuite name="s"><testcase classname="t" name="test_old" time="0.1"/></testsuite>"""
WITH_NEW = """<testsuite name="s"><testcase classname="t" name="test_old" time="0.1"/>
<testcase classname="t" name="test_new" time="0.1"/></testsuite>"""
NEW_FAILS = """<testsuite name="s"><testcase classname="t" name="test_new" time="0.1">
<failure message="AssertionError: flaky">x</failure></testcase></testsuite>"""
NEW_PASSES = (
    """<testsuite name="s"><testcase classname="t" name="test_new" time="0.1"/></testsuite>"""
)


@pytest.fixture
def ingest(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):  # type: ignore[no-untyped-def]
    for name in ("TESTO_API_TOKEN", "TESTO_SERVER_URL", "CLAUDECODE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'history.db'}")
    monkeypatch.setattr("qasight.paths.ORCHESTRATOR_ROOT", tmp_path)
    monkeypatch.setattr("qasight.paths.STATIC_HISTORY_ROOT", tmp_path / "static" / "history")
    monkeypatch.chdir(tmp_path)
    reset_engine_cache()
    reset_repository_cache()

    def record(body: str) -> str:
        report = tmp_path / "r.xml"
        report.write_text(body, encoding="utf-8")
        result = CliRunner().invoke(app, ["ingest", str(report), "--cycle", "web", "--ci"])
        assert result.exit_code in (0, 1), result.output
        time.sleep(0.01)
        return HistoryTools().list_runs(cycle="web")["runs"][0]["run_id"]

    yield record
    reset_repository_cache()
    reset_engine_cache()


def test_new_tests_are_the_ones_the_baseline_lacked(ingest) -> None:  # type: ignore[no-untyped-def]
    first = ingest(BASE)
    assert repeat_new.new_tests(first).baseline_run_id is None  # nothing to compare with
    second = ingest(WITH_NEW)
    found = repeat_new.new_tests(second)
    assert found.baseline_run_id == first
    assert [t[1] for t in found.tests] == ["test_new"]
    selection = repeat_new.selection_for(found)
    assert [t.name for t in selection.tests] == ["test_new"]

    repeats = [ingest(NEW_PASSES), ingest(NEW_FAILS), ingest(NEW_PASSES)]
    verdict = repeat_new.verdict(found, repeats, 3)
    assert verdict.unstable == ["test_new"]
    assert verdict.results["test_new"] == (1, 3)
    lines = repeat_new.render_lines(found, verdict)
    assert "  Unstable      test_new: failed 1 of 3 repeat runs" in lines


def test_repeat_new_refuses_commands_and_all(tmp_path: Path) -> None:
    out = CliRunner().invoke(app, ["run", "--repeat-new", "2", "--", "true"])
    assert out.exit_code == 2 and "--repeat-new" in out.output
