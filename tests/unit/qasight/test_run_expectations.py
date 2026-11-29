"""Did the right tests run? (services/run_expectations.py, config/expectations.py, --expect-*)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from qasight.cli.app import app
from qasight.config.errors import ConfigValidationError
from qasight.config.expectations import Expectations, parse_expectations
from qasight.repository.db import reset_repository_cache
from qasight.repository.db_config import reset_engine_cache
from qasight.services import run_expectations

GREEN = """<testsuite name="cart">
<testcase classname="tests.test_cart" name="test_adds" time="0.2"/>
<testcase classname="tests.test_cart" name="test_totals" time="0.1"/>
<testcase classname="tests.test_cart" name="test_later" time="0.1"><skipped/></testcase>
</testsuite>"""
SKIPPED = """<testsuite name="cart">
<testcase classname="tests.test_cart" name="test_adds"><skipped/></testcase>
</testsuite>"""


@pytest.fixture
def workdir(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    for name in ("TESTO_API_TOKEN", "TESTO_SERVER_URL", "CLAUDECODE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'history.db'}")
    monkeypatch.setattr("qasight.paths.ORCHESTRATOR_ROOT", tmp_path)
    monkeypatch.setattr("qasight.paths.STATIC_HISTORY_ROOT", tmp_path / "static" / "history")
    monkeypatch.setenv("QASIGHT_EXPECT_CHANGED", "0")
    monkeypatch.chdir(tmp_path)
    reset_engine_cache()
    reset_repository_cache()
    run_expectations.set_requested(Expectations())
    yield tmp_path
    run_expectations.set_requested(Expectations())
    reset_repository_cache()
    reset_engine_cache()


def _ingest(path: Path, body: str, *args: str) -> tuple[int, dict]:
    report = path / "r.xml"
    report.write_text(body, encoding="utf-8")
    result = CliRunner().invoke(app, ["ingest", str(report), "--cycle", "web", "--ci", *args])
    finished = [json.loads(ln) for ln in result.output.splitlines() if ln.startswith("{")]
    finished = [e for e in finished if e.get("event") == "plan_finished"]
    return result.exit_code, finished[-1] if finished else {}


def test_a_green_run_that_misses_an_expected_test_exits_1(workdir: Path) -> None:
    code, event = _ingest(workdir, GREEN, "--expect-test", "test_checkout", "--expect-test", "adds")
    assert code == 1
    failed = event["expectations"]["failed"]
    assert [c["code"] for c in failed] == ["expected_test_missing"]
    assert "test_checkout" in failed[0]["message"]


def test_rules_that_hold_keep_exit_0(workdir: Path) -> None:
    code, event = _ingest(
        workdir,
        GREEN,
        "--expect-min-tests",
        "2",
        "--expect-pass-rate",
        "100",
        "--expect-max-failures",
        "0",
        "--expect-no-new-failures",
    )
    assert code == 0, event
    assert event["expectations"]["ok"] is True
    assert event["expectations"]["rules"]["min_tests"] == 2


def test_min_tests_counts_only_tests_that_ran(workdir: Path) -> None:
    code, event = _ingest(workdir, GREEN, "--expect-min-tests", "3")
    assert code == 1
    assert event["expectations"]["failed"][0]["code"] == "min_tests"


def test_all_skipped_is_a_warning_not_a_failure(workdir: Path) -> None:
    code, event = _ingest(workdir, SKIPPED)
    assert code == 0
    assert [w["code"] for w in event["expectations"]["warnings"]] == ["all_skipped"]


def test_text_output_shows_warnings_and_broken_rules(workdir: Path) -> None:
    report = workdir / "r.xml"
    report.write_text(SKIPPED, encoding="utf-8")
    out = CliRunner().invoke(
        app, ["ingest", str(report), "--cycle", "web", "--expect-min-tests", "1"]
    )
    assert out.exit_code == 1
    assert "Warning       All 1 tests were skipped." in out.output
    assert "Expectation   0 test(s) ran" in out.output


def test_config_expect_section_parses_and_rejects_typos() -> None:
    rules = parse_expectations(
        {"tests": ["a"], "min_tests": 5, "pass_rate": 95, "no_new_failures": True},
        where="cycle 'web'",
    )
    assert rules.any and rules.min_tests == 5 and rules.pass_rate == 95.0
    assert not parse_expectations(None, where="x").any
    with pytest.raises(ConfigValidationError, match="unknown key"):
        parse_expectations({"min_test": 5}, where="cycle 'web'")
    with pytest.raises(ConfigValidationError, match="at most 100"):
        parse_expectations({"pass_rate": 120}, where="cycle 'web'")
    merged = rules.merged(Expectations(tests=("b",), min_tests=7))
    assert merged.tests == ("a", "b") and merged.min_tests == 7 and merged.pass_rate == 95.0


def test_final_exit_code_only_turns_success_into_failure() -> None:
    run_expectations.restore(
        Expectations(),
        run_expectations.ExpectationReport(
            run_id="r", failed=[run_expectations.Check("min_tests", "x")]
        ),
    )
    try:
        assert run_expectations.final_exit_code(0) == 1
        assert run_expectations.final_exit_code(3) == 3
    finally:
        run_expectations.set_requested(Expectations())
    assert run_expectations.final_exit_code(0) == 0
