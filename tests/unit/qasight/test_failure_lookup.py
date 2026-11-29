"""One failure on demand (services/failure_lookup.py), its MCP tools and `qasight runs failure/log`."""

from __future__ import annotations

import json
import time
from pathlib import Path

import pytest
from typer.testing import CliRunner

from qasight.cli.app import app
from qasight.mcp_server import HistoryTools, ToolInputError
from qasight.repository.db import reset_repository_cache
from qasight.repository.db_config import reset_engine_cache

TRACE = """Traceback (most recent call last):
  File "app/cart.py", line 9, in total
    return sum(self._price(i) for i in self.items)
  File "/usr/lib/python3.13/site-packages/pricing/api.py", line 40, in lookup
    raise KeyError(item)
KeyError: 'apple'"""

RED = f"""<testsuite name="cart">
<testcase classname="tests.test_cart" name="test_ok" time="0.1"/>
<testcase classname="tests.test_cart" name="test_total" time="0.2">
<failure message="KeyError: 'apple'">{TRACE}</failure>
<system-out>connecting to db
connecting to db
connecting to db
ready</system-out></testcase>
<testcase classname="tests.test_cart" name="test_tax" time="0.2">
<failure message="KeyError: 'pear'">{TRACE.replace("apple", "pear")}</failure></testcase>
</testsuite>"""


@pytest.fixture
def run_id(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> str:
    for name in ("TESTO_API_TOKEN", "TESTO_SERVER_URL", "CLAUDECODE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'history.db'}")
    monkeypatch.setattr("qasight.paths.ORCHESTRATOR_ROOT", tmp_path)
    monkeypatch.setattr("qasight.paths.STATIC_HISTORY_ROOT", tmp_path / "static" / "history")
    monkeypatch.chdir(tmp_path)
    reset_engine_cache()
    reset_repository_cache()
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "cart.py").write_text(
        "\n".join(f"line {n}" for n in range(1, 20)) + "\n", encoding="utf-8"
    )
    report = tmp_path / "r.xml"
    report.write_text(RED, encoding="utf-8")
    result = CliRunner().invoke(app, ["ingest", str(report), "--cycle", "web", "--ci"])
    assert result.exit_code == 1, result.output
    time.sleep(0.01)
    rid = HistoryTools().list_runs(cycle="web")["runs"][0]["run_id"]
    yield rid
    reset_repository_cache()
    reset_engine_cache()


def test_get_failure_returns_a_brief_then_raw_on_demand(run_id: str) -> None:
    tools = HistoryTools()
    data = tools.get_failure(run_id, "test_total")
    text = data["brief"]["text"]
    assert "KeyError: 'apple'" in text
    assert "app/cart.py:9 in total" in text  # project frame, with its function
    assert "pricing" in text  # the library boundary frame is kept
    assert "raw" not in data
    raw = tools.get_failure(run_id, "test_total", raw=True)["raw"]
    assert "Traceback (most recent call last)" in raw["trace"]


def test_failing_tests_carry_group_ids_and_inline_briefs(run_id: str) -> None:
    result = HistoryTools().failing_tests("web")
    gids = {t["name"]: t["group_id"] for t in result["tests"]}
    assert gids["test_total"] == gids["test_tax"]  # same error once values are blanked
    assert result["same_cause_groups"][0]["group_id"] == gids["test_total"]
    assert len(result["briefs"]) == 1  # one brief per distinct cause
    assert "KeyError" in result["briefs"][0]["brief"]


def test_failure_group_finds_every_test_with_the_cause(run_id: str) -> None:
    tools = HistoryTools()
    gid = tools.get_failure(run_id, "test_tax")["brief"]["group_id"]
    group = tools.get_failure_group(gid, cycle="web")
    assert group["tests"] == 2 and group["runs_with_it"] == 1
    assert {o["test"].rsplit(".", 1)[-1] for o in group["occurrences"]} >= {"test_tax"}


def test_unknown_test_and_bad_pattern_are_tool_errors(run_id: str) -> None:
    tools = HistoryTools()
    with pytest.raises(ToolInputError, match="no test matching"):
        tools.get_failure(run_id, "test_nope")
    with pytest.raises(ToolInputError, match="tests match"):
        tools.get_failure(run_id, "test_t")  # test_total and test_tax
    with pytest.raises(ToolInputError, match="bad pattern"):
        tools.search_log(run_id, "(")


def test_cli_runs_failure_and_log(run_id: str) -> None:
    runner = CliRunner()
    out = runner.invoke(app, ["runs", "failure", "test_total", "--run", run_id[:8]])
    assert out.exit_code == 0, out.output
    assert out.output.startswith("Test: ") and "KeyError: 'apple'" in out.output
    as_json = runner.invoke(app, ["runs", "failure", "test_total", "--json", "--raw"])
    assert json.loads(as_json.output)["raw"]["trace"].startswith("Traceback")
    missing = runner.invoke(app, ["runs", "failure", "test_nope"])
    assert missing.exit_code == 2


def test_search_log_and_log_range(run_id: str) -> None:
    tools = HistoryTools()
    found = tools.search_log(run_id, "recorded \\d+ test", context=0)
    assert found["total_matches"] >= 1 and found["matches"][0]["line"] >= 1
    log = found["matches"][0]["log"]
    tail = tools.log_range(run_id, -1, log=log)
    assert tail["end"] == tail["total_lines"] and len(tail["lines"]) == 1
    head = tools.log_range(run_id, 1, 2, log=log)
    assert head["start"] == 1 and head["lines"][0].startswith("1: ")
    cli = CliRunner().invoke(app, ["runs", "log", "--grep", "recorded"])
    assert cli.exit_code == 0 and "match(es)" in cli.output
