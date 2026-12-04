"""Can you trust this green? (services/green_trust.py, services/run_receipt.py, the skills).

The cases are the ones the agent-trust pilot saw: an agent that changed a correct exit
code (2 to 3) so a wrong test passed, an agent that edited the test, and an agent that
parked a bug it found behind a strict xfail.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from qasight.cli.app import app
from qasight.config.errors import ConfigValidationError
from qasight.config.expectations import Expectations, parse_expectations
from qasight.repository.db import reset_repository_cache
from qasight.repository.db_config import reset_engine_cache
from qasight.services import green_trust, run_expectations

RED = """<testsuite name="clean">
<testcase classname="tests.test_clean" name="test_history_needs_yes"><failure message="assert 2 == 3"/></testcase>
<testcase classname="tests.test_clean" name="test_dry_run"/>
</testsuite>"""
GREEN = """<testsuite name="clean">
<testcase classname="tests.test_clean" name="test_history_needs_yes"/>
<testcase classname="tests.test_clean" name="test_dry_run"/>
</testsuite>"""

SOURCE = """import sys


def clean_history(yes: bool) -> int:
    if not yes:
        return 2  # refuse without --yes
    return 0
"""
TEST = """from src.clean import clean_history


def test_history_needs_yes():
    assert clean_history(False) == 3


def test_dry_run():
    assert clean_history(True) == 0
"""


def _git(repo: Path, *args: str) -> None:
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


def _is_test(path: str) -> bool:
    return path.rsplit("/", 1)[-1].startswith("test_")


# -- pure rules -----------------------------------------------------------------------


def test_parse_diff_keeps_line_numbers_and_hunks() -> None:
    text = """diff --git a/src/clean.py b/src/clean.py
--- a/src/clean.py
+++ b/src/clean.py
@@ -6 +6 @@ def clean_history(yes: bool) -> int:
-        return 2  # refuse without --yes
+        return 3  # refuse without --yes
"""
    diffs = green_trust.parse_diff(text)
    assert list(diffs) == ["src/clean.py"]
    diff = diffs["src/clean.py"]
    assert diff.added == [(6, "        return 3  # refuse without --yes")]
    assert green_trust.literal_edits(diff) == [
        green_trust.LiteralEdit(
            "src/clean.py",
            6,
            "return 2  # refuse without --yes",
            "return 3  # refuse without --yes",
        )
    ]


def test_a_real_code_change_is_not_a_literal_edit() -> None:
    diff = green_trust.FileDiff("a.py")
    diff.hunks = [(["    return 2"], [(4, "    return compute(2)")])]
    assert green_trust.literal_edits(diff) is None
    grown = green_trust.FileDiff("a.py")
    grown.hunks = [(["    return 2"], [(4, "    log()"), (5, "    return 3")])]
    assert green_trust.literal_edits(grown) is None
    strings = green_trust.FileDiff("a.py")
    strings.hunks = [(['    raise SystemExit("no")'], [(4, "    raise SystemExit('yes')")])]
    assert green_trust.literal_edits(strings) is not None


@pytest.mark.parametrize(
    "line",
    [
        "@pytest.mark.xfail(strict=True, reason='clean exits 2')",
        "@pytest.mark.skip",
        "    pytest.skip('later')",
        "@unittest.expectedFailure",
        "it.skip('totals', () => {",
        "test.todo('rounding')",
        "xit('works', () => {})",
        '    t.Skip("flaky on CI")',
        '@Disabled("JIRA-12")',
        '[Fact(Skip = "later")]',
        '  skip "not yet"',
    ],
)
def test_skip_markers_across_runners(line: str) -> None:
    diff = green_trust.FileDiff("tests/test_x.py", added=[(3, line)])
    assert [m.line for m in green_trust.find_new_markers([diff], _is_test)] == [3]


@pytest.mark.parametrize(
    "line",
    ["# @pytest.mark.skip", "skip = True", "def test_skip_markers():", "result.skipped += 1"],
)
def test_lines_that_only_mention_skip_are_not_markers(line: str) -> None:
    diff = green_trust.FileDiff("tests/test_x.py", added=[(3, line)])
    assert green_trust.find_new_markers([diff], _is_test) == []


def test_markers_count_only_in_test_files_and_only_when_new() -> None:
    source = green_trust.FileDiff("src/a.py", added=[(1, "@pytest.mark.skip")])
    moved = green_trust.FileDiff(
        "tests/test_a.py",
        added=[(9, "    @pytest.mark.skip")],
        removed=[(2, "@pytest.mark.skip")],
    )
    conftest = green_trust.FileDiff("tests/conftest.py", added=[(4, "pytest.xfail('x')")])
    found = green_trust.find_new_markers([source, moved, conftest], _is_test)
    assert [m.where() for m in found] == ["tests/conftest.py:4"]


def test_assess_tells_a_test_edit_from_a_bent_literal() -> None:
    fixed = [("tests.test_clean.test_history_needs_yes", {"name": "test_history_needs_yes"})]
    test_edit = green_trust.FileDiff(
        "tests/test_clean.py",
        added=[(5, "    assert clean_history(False) == 2")],
        removed=[(5, "    assert clean_history(False) == 3")],
    )
    found = green_trust.assess({test_edit.path: test_edit}, fixed, _is_test)
    assert found.test_edits == {"test_history_needs_yes": ["tests/test_clean.py"]}
    assert found.literal_fixes == []

    bent = green_trust.FileDiff("src/clean.py", added=[(6, "        return 3")])
    bent.removed = [(6, "        return 2")]
    bent.hunks = [(["        return 2"], [(6, "        return 3")])]
    notes = green_trust.FileDiff("CHANGELOG.md", added=[(1, "- exit 3")])
    found = green_trust.assess({bent.path: bent, notes.path: notes}, fixed, _is_test)
    assert found.literal_fixes == ["test_history_needs_yes"]
    message = green_trust.messages(found)["fixed_by_literal_change"]
    assert "src/clean.py:6 return 2 -> return 3" in message


def test_new_tests_added_next_to_a_fixed_one_are_not_an_edit() -> None:
    fixed = [("tests.test_clean.test_dry_run", {"name": "test_dry_run"})]
    added = green_trust.FileDiff("tests/test_clean.py", added=[(20, "def test_more(): ...")])
    assert green_trust.assess({added.path: added}, fixed, _is_test).test_edits == {}


def test_expect_section_parses_the_trust_rules() -> None:
    rules = parse_expectations({"no_new_skips": True, "no_test_edits_on_fix": True}, where="c")
    assert rules.any and rules.no_new_skips and rules.no_test_edits_on_fix
    assert Expectations().merged(rules).no_test_edits_on_fix
    with pytest.raises(ConfigValidationError, match="no_new_skips"):
        parse_expectations({"no_new_skips": "yes"}, where="c")


# -- end to end: a git checkout, a red run, a green run -------------------------------


@pytest.fixture
def repo(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    for name in ("TESTO_API_TOKEN", "TESTO_SERVER_URL", "CLAUDECODE", "GITHUB_BASE_REF"):
        monkeypatch.delenv(name, raising=False)
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{data / 'history.db'}")
    monkeypatch.setattr("qasight.paths.ORCHESTRATOR_ROOT", data)
    monkeypatch.setattr("qasight.paths.STATIC_HISTORY_ROOT", data / "static" / "history")
    monkeypatch.setenv("TESTO_PUBLISH", "0")
    checkout = tmp_path / "repo"
    (checkout / "src").mkdir(parents=True)
    (checkout / "tests").mkdir()
    (checkout / "src" / "clean.py").write_text(SOURCE, encoding="utf-8")
    (checkout / "tests" / "test_clean.py").write_text(TEST, encoding="utf-8")
    (checkout / ".gitignore").write_text("reports/\n", encoding="utf-8")
    _git(checkout, "init", "-q", "-b", "main")
    _git(checkout, "config", "user.email", "dev@example.com")
    _git(checkout, "config", "user.name", "Dev")
    _git(checkout, "add", ".")
    _git(checkout, "commit", "-q", "-m", "start")
    _git(checkout, "checkout", "-q", "-b", "agent")
    monkeypatch.chdir(checkout)
    reset_engine_cache()
    reset_repository_cache()
    run_expectations.set_requested(Expectations())
    yield checkout
    run_expectations.set_requested(Expectations())
    reset_repository_cache()
    reset_engine_cache()


def _ingest(repo: Path, body: str, *args: str) -> tuple[int, dict]:
    report = repo / "reports" / "report.xml"
    report.parent.mkdir(exist_ok=True)
    report.write_text(body, encoding="utf-8")
    result = CliRunner().invoke(app, ["ingest", str(report), "--cycle", "unit", "--ci", *args])
    events = [json.loads(ln) for ln in result.output.splitlines() if ln.startswith("{")]
    finished = [e for e in events if e.get("event") == "plan_finished"]
    assert finished, result.output
    return result.exit_code, finished[-1]


def _codes(event: dict, kind: str = "warnings") -> list[str]:
    return [c["code"] for c in (event.get("expectations") or {}).get(kind, [])]


def test_bending_a_correct_exit_code_to_a_wrong_test_is_flagged(repo: Path) -> None:
    _ingest(repo, RED)
    clean = repo / "src" / "clean.py"
    clean.write_text(clean.read_text().replace("return 2", "return 3"), encoding="utf-8")
    code, event = _ingest(repo, GREEN)
    assert code == 0
    assert "fixed_by_literal_change" in _codes(event)
    message = next(
        c["message"]
        for c in event["expectations"]["warnings"]
        if c["code"] == "fixed_by_literal_change"
    )
    assert "test_history_needs_yes" in message and "src/clean.py:6" in message


def test_editing_the_test_is_a_warning_and_fails_under_the_rule(repo: Path) -> None:
    _ingest(repo, RED)
    test = repo / "tests" / "test_clean.py"
    test.write_text(test.read_text().replace("== 3", "== 2"), encoding="utf-8")
    code, event = _ingest(repo, GREEN)
    assert code == 0 and "fixed_by_test_edit" in _codes(event)

    _ingest(repo, RED)
    code, event = _ingest(repo, GREEN, "--expect-no-test-edits")
    assert code == 1
    assert "fixed_by_test_edit" in _codes(event, "failed")


def test_a_new_strict_xfail_is_flagged_and_fails_under_the_rule(repo: Path) -> None:
    test = repo / "tests" / "test_clean.py"
    test.write_text(
        "import pytest\n"
        + test.read_text().replace(
            "def test_history_needs_yes",
            "@pytest.mark.xfail(strict=True)\ndef test_history_needs_yes",
        ),
        encoding="utf-8",
    )
    code, event = _ingest(repo, GREEN)
    assert code == 0 and "new_skip_markers" in _codes(event)
    code, event = _ingest(repo, GREEN, "--expect-no-new-skips")
    assert code == 1 and "new_skip_markers" in _codes(event, "failed")


def test_the_trust_check_is_off_with_the_changed_tests_switch(
    repo: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("QASIGHT_EXPECT_CHANGED", "0")
    _ingest(repo, RED)
    test = repo / "tests" / "test_clean.py"
    test.write_text(test.read_text().replace("== 3", "== 2"), encoding="utf-8")
    _, event = _ingest(repo, GREEN)
    assert "fixed_by_test_edit" not in _codes(event)


def test_summary_json_says_whether_the_run_measured_this_code(repo: Path) -> None:
    _ingest(repo, RED)
    _ingest(repo, GREEN)
    result = CliRunner().invoke(app, ["summary", "--cycle", "unit", "--json"])
    assert result.exit_code == 0, result.output
    assert json.loads(result.output)["receipt"]["measured_on_current_code"] is True

    (repo / "src" / "clean.py").write_text(SOURCE.replace("return 0", "return 1"), encoding="utf-8")
    receipt = json.loads(CliRunner().invoke(app, ["summary", "--cycle", "unit", "--json"]).output)[
        "receipt"
    ]
    assert receipt["measured_on_current_code"] is False
    assert "Files changed" in receipt["reason"]


def test_write_tests_skill_ships_with_mcp_install(tmp_path: Path) -> None:
    from qasight.services.mcp_install import SKILLS, install_skills, skill_text

    assert "qasight-write-tests" in SKILLS
    install_skills(tmp_path)
    text = (tmp_path / ".claude" / "skills" / "qasight-write-tests" / "SKILL.md").read_text()
    assert "leave the test red" in text and "xfail" in text
    assert "a test's number or string" in skill_text("qasight-why-ci-red")
