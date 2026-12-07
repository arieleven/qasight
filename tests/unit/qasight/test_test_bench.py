"""``qasight test-bench``: outside benchmarks, standard metrics, frozen splits, kept tests."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from qasight.services.test_writing import kept, score_version, standard
from qasight.services.test_writing.bench import bugsinpy, report, splits
from qasight.services.test_writing.bench.evaluate import fault_detection, gold_check
from qasight.services.test_writing.bench.local import ShopSuite

# --- the score's version ------------------------------------------------------


def test_scoring_code_matches_its_version():
    """Changing assess.py, mutation.py or checks.py needs a new SCORE_VERSION.

    If this fails, the scoring changed: bump SCORE_VERSION and add the new
    fingerprint to KNOWN, so old curve points are never compared with new ones.
    """
    assert score_version.KNOWN[score_version.SCORE_VERSION] == score_version.fingerprint()


def test_fingerprint_ignores_comments_and_docstrings(tmp_path):
    folder = Path(score_version.__file__).parent
    for name in score_version.SCORING_MODULES:
        text = (folder / name).read_text(encoding="utf-8")
        (tmp_path / name).write_text("# a new comment\n" + text, encoding="utf-8")
    assert score_version.fingerprint(tmp_path) == score_version.fingerprint()
    changed = tmp_path / "changed"
    changed.mkdir()
    for name in score_version.SCORING_MODULES:
        (changed / name).write_text((tmp_path / name).read_text(encoding="utf-8"), encoding="utf-8")
    (changed / "assess.py").write_text(
        (changed / "assess.py").read_text(encoding="utf-8") + "\nX = 1\n", encoding="utf-8"
    )
    assert score_version.fingerprint(changed) != score_version.fingerprint()


def test_stamp_and_same_score():
    stamp = score_version.stamp()
    assert stamp["score_version"] == score_version.SCORE_VERSION
    assert score_version.same_score({"score_version": score_version.SCORE_VERSION})
    assert not score_version.same_score({"score_version": "2020.1"})
    assert not score_version.same_score({})


# --- frozen splits --------------------------------------------------------------


def _tasks(groups: dict[str, int]) -> dict[str, str]:
    return {f"{g}-{i}": g for g, n in groups.items() for i in range(n)}


def test_split_keeps_each_project_on_one_side():
    tasks = _tasks({"a": 5, "b": 3, "c": 4, "d": 2, "e": 6})
    made = splits.make("x", tasks)
    for group in "abcde":
        sides = {made.side(t) for t, g in tasks.items() if g == group}
        assert len(sides) == 1
    assert made.tune and made.holdout
    assert set(made.tune) | set(made.holdout) == set(tasks)
    assert len(made.holdout) >= round(0.3 * len(tasks))
    # The same seed draws the same split.
    assert splits.make("x", tasks).holdout == made.holdout


def test_split_with_one_project_splits_tasks():
    made = splits.make("x", _tasks({"only": 10}))
    assert made.tune and made.holdout


def test_frozen_split_refuses_edits_and_redraws(tmp_path):
    made = splits.make("x", _tasks({"a": 2, "b": 2, "c": 2}))
    splits.save(made, tmp_path)
    assert splits.load("x", tmp_path).digest == made.digest
    with pytest.raises(splits.SplitError, match="never redrawn"):
        splits.save(made, tmp_path)
    path = splits.manifest_path("x", tmp_path)
    data = json.loads(path.read_text())
    data["holdout"].append(data["tune"].pop())
    path.write_text(json.dumps(data))
    with pytest.raises(splits.SplitError, match="edited"):
        splits.load("x", tmp_path)
    with pytest.raises(splits.SplitError, match="no frozen split"):
        splits.load("missing", tmp_path)


def test_stratified_split_caps_projects_and_keeps_a_reserve(tmp_path):
    tasks = _tasks({"big": 100, "mid": 10, "tiny": 2, "whole": 6, "dead": 3})
    checked = [t for t in tasks if t != "mid-9" and not t.startswith("dead")]
    made = splits.make_stratified(
        "x",
        tasks,
        checked,
        holdout_groups=["whole"],
        pinned_tune=["mid-0", "mid-1", "mid-2"],
        why_excluded={"mid-9": "gold test passes on the buggy code too"},
        cap=20,
    )
    held = {g: sum(1 for t in made.holdout if tasks[t] == g) for g in ("big", "mid", "tiny")}
    assert held == {"big": 20, "mid": 3, "tiny": 1}  # 30 % capped at 20; round(0.6) = 1
    assert len([t for t in made.reserve if tasks[t] == "big"]) == 10
    assert all(f"whole-{i}" in made.holdout for i in range(6))
    assert {"mid-0", "mid-1", "mid-2"} <= set(made.tune)
    assert made.excluded["mid-9"].startswith("gold test")
    assert made.excluded["dead-0"] == "not checked"
    assert made.groups == {"big": "mixed", "mid": "mixed", "tiny": "mixed", "whole": "holdout"}
    assert made.tier("whole-0", "whole") == "unseen-project"
    assert made.tier(made.holdout[0], "big") == "unseen-bug"
    sides = [made.tune, made.holdout, made.reserve]
    assert sum(map(len, sides)) == len(checked)
    # Dropping one project doesn't reshuffle the others.
    fewer = splits.make_stratified("x", {t: g for t, g in tasks.items() if g != "tiny"}, checked)
    again = splits.make_stratified("x", tasks, checked)
    assert [t for t in fewer.holdout if tasks[t] == "big"] == [
        t for t in again.holdout if tasks[t] == "big"
    ]
    splits.save(made, tmp_path)
    loaded = splits.load("x", tmp_path)
    assert loaded.ids("reserve") == made.reserve
    path = splits.manifest_path("x", tmp_path)
    data = json.loads(path.read_text())
    data["tune"].append(data["reserve"].pop())
    path.write_text(json.dumps(data))
    with pytest.raises(splits.SplitError, match="edited"):
        splits.load("x", tmp_path)


def test_holdout_looks_are_counted_and_capped(tmp_path):
    for n in range(splits.MAX_LOOKS):
        assert splits.check_look(tmp_path, "x", "v1", extra=False) == n
        assert splits.record_look(tmp_path, {"suite": "x", "score_version": "v1"}) == n + 1
    with pytest.raises(splits.SplitError, match="extra-look"):
        splits.check_look(tmp_path, "x", "v1", extra=False)
    assert splits.check_look(tmp_path, "x", "v1", extra=True) == splits.MAX_LOOKS
    # A new score version starts a new count.
    assert splits.check_look(tmp_path, "x", "v2", extra=False) == 0


def test_shipped_manifests_are_intact():
    for suite in ("shop", "bugsinpy"):
        found = splits.load(suite)
        assert found.tune and found.holdout


# --- standard metrics -----------------------------------------------------------


def test_coverage_parts_from_a_coverage_summary():
    parts = standard.coverage_parts(
        {
            "num_statements": 20,
            "covered_lines": 15,
            "num_branches": 8,
            "covered_branches": 2,
            "percent_covered": 60.71,
        }
    )
    assert (parts.lines_pct, parts.branches_pct, parts.percent) == (75.0, 25.0, 60.7)
    assert standard.coverage_parts({}).lines_pct is None


def test_mutation_score_counts_timeouts_as_killed():
    stats = {"killed": 6, "timeout": 2, "survived": 1, "no_tests": 1, "skipped": 2, "total": 12}
    assert standard.mutation_score(stats) == 80.0
    assert standard.mutation_score({"total": 0}) is None


def test_mutmut_config_replaces_the_project_section(tmp_path):
    text = (
        "[project]\nname = 'x'\n\n[tool.mutmut]\npaths_to_mutate = ['a']\n"
        "[tool.mutmut.extra]\nk = 1\n\n[tool.pytest.ini_options]\nx = 1\n"
    )
    cleaned = standard._without_mutmut_section(text)
    assert "tool.mutmut" not in cleaned
    assert "[project]" in cleaned and "[tool.pytest.ini_options]" in cleaned
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "mod.py").write_text("")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_mod.py").write_text("")
    (tmp_path / "helpers").mkdir()
    config = standard.mutmut_config(
        tmp_path, tmp_path / "pkg" / "mod.py", [tmp_path / "tests" / "test_mod.py"]
    )
    assert 'source_paths = ["pkg/"]' in config
    assert 'only_mutate = ["pkg/mod.py"]' in config
    assert '"helpers/"' in config and '"tests/"' in config
    assert 'pytest_add_cli_args_test_selection = ["tests/test_mod.py"]' in config


def test_mutmut_missing_is_reported_not_invented(tmp_path, monkeypatch):
    monkeypatch.setattr(standard, "_mutmut_version", lambda _python: None)
    monkeypatch.setattr(standard, "mutmut2_command", lambda: None)
    found = standard.run_mutmut(tmp_path, tmp_path / "m.py", [], python="python")
    assert found.score is None and "isn't installed" in (found.unavailable or "")
    # mutmut 2 never scores a missing file (its notes once counted as killed mutants).
    found = standard.run_mutmut2(tmp_path, tmp_path / "m.py", [], python="python", command=["x"])
    assert found.score is None and found.unavailable


# --- BugsInPy data parsing ------------------------------------------------------


def test_bugsinpy_parsers(tmp_path):
    info = bugsinpy.parse_info('python_version="3.7.0"\nbuggy_commit_id="abc"\ntest_file="t.py"')
    assert info == {"python_version": "3.7.0", "buggy_commit_id": "abc", "test_file": "t.py"}
    patch = (
        "diff --git a/pkg/core.py b/pkg/core.py\n--- a/pkg/core.py\n+++ b/pkg/core.py\n"
        "@@ -1 +1 @@\n-x = 1\n+x = 2\n"
        "diff --git a/tests/test_core.py b/tests/test_core.py\n+++ b/tests/test_core.py\n+y\n"
    )
    assert bugsinpy.patch_files(patch) == {"pkg/core.py": 2}
    assert bugsinpy.setup_commands("python setup.py install\npip3 install nose\n# c\n") == [
        "pip3 install nose"
    ]
    assert bugsinpy.gold_node_ids(
        "python -m unittest -q tests.test_black.BlackTestCase.test_x\n"
        "pytest tests/rules/test_a.py::test_b\n"
    ) == ["tests/test_black.py::BlackTestCase::test_x", "tests/rules/test_a.py::test_b"]
    utf16 = tmp_path / "req.txt"
    utf16.write_bytes("attrs==19.3.0\r\nsix==1.15.0\r\n".encode("utf-16"))
    assert bugsinpy.read_any(utf16) == "attrs==19.3.0\nsix==1.15.0\n"


# --- the Defects4J protocol on the shop suite ----------------------------------


@pytest.fixture
def shop_task():
    suite = ShopSuite()
    task = next(t for t in suite.tasks() if t.id == "shop-tax")
    return suite, task


def test_gold_check_passes_on_the_shop_bugs(shop_task):
    suite, task = shop_task
    with suite.prepare(task) as ws, ws.runner() as runner:
        found = gold_check(ws, runner)
        assert not any(p.exists() for p in ws.gold_tests)
    assert found["ok"] and found["detected"]


def test_weak_tests_do_not_detect_the_fault(shop_task):
    suite, task = shop_task
    with suite.prepare(task) as ws, ws.runner() as runner:
        weak = ws.root / "tests" / "test_weak.py"
        weak.write_text(
            "from shop.tax import is_exempt\n\n"
            "def test_food_is_exempt():\n    assert is_exempt('NY', 'food', 500)\n"
            "def test_fails_on_fixed():\n    assert False\n"
        )
        found = fault_detection(ws, runner, [weak], stable_runs=2)
    assert not found.detected
    assert found.stable_tests == 1
    assert found.failing_on_fixed == ["tests/test_weak.py::test_fails_on_fixed"]


def test_a_strict_xfail_counts_as_green_and_detects(shop_task):
    """Pynguin writes expected exceptions as strict xfails: an xpass on buggy is a catch."""
    suite, task = shop_task
    with suite.prepare(task) as ws, ws.runner() as runner:
        xfail = ws.root / "tests" / "test_xfail.py"
        xfail.write_text(
            "import pytest\nfrom shop.tax import is_exempt\n\n"
            "@pytest.mark.xfail(strict=True)\n"
            "def test_raises_on_fixed():\n    assert not is_exempt('NY', 'clothing', 11_000)\n"
        )
        found = fault_detection(ws, runner, [xfail], stable_runs=2)
    assert found.stable_tests == 1 and not found.failing_on_fixed
    assert found.detected and found.detecting == ["tests/test_xfail.py::test_raises_on_fixed"]


# --- report -------------------------------------------------------------------


def test_wilson_and_mcnemar():
    assert report.wilson(0, 0) is None
    low, high = report.wilson(8, 10)
    assert 44 < low < 50 and 94 < high < 97
    assert report.wilson(10, 10)[1] == 100.0
    assert report.mcnemar_exact(0, 0) == 1.0
    assert report.mcnemar_exact(0, 6) == pytest.approx(0.0312, abs=1e-3)


def test_summarize_pairs_solvers_on_shared_tasks():
    rows = [
        {"solver": "a", "task": "t1", "epoch": 1, "detected": True},
        {"solver": "a", "task": "t2", "epoch": 1, "detected": True, "cost_usd": 0.5},
        {"solver": "b", "task": "t1", "epoch": 1, "detected": False, "error": "broke"},
        {
            "solver": "b",
            "task": "t2",
            "epoch": 1,
            "detected": True,
            "standard": {"mutation": {"score": 40.0}, "coverage": {"lines_pct": 80.0}},
        },
    ]
    summary = report.summarize(rows)
    a, b = summary["solvers"]
    assert (a["detected"], a["tasks"], a["cost_usd"]) == (2, 2, 0.5)
    assert (b["detected"], b["errors"], b["mutation_mean"]) == (1, 1, 40.0)
    assert summary["pairs"] == [
        {"a": "a", "b": "b", "tasks": 2, "only_a": 1, "only_b": 0, "p_value": 1.0}
    ]
    assert "real faults detected 2/2" in report.text(summary)


# --- kept tests -----------------------------------------------------------------


def test_kept_tracks_kept_edited_and_removed(tmp_path):
    source = (
        "def test_a():\n    assert 1\n\ndef test_b():\n    assert 2\n\n"
        "class TestC:\n    def test_d(self):\n        assert 3\n\ndef helper():\n    pass\n"
    )
    written = kept.fingerprints(source)
    assert set(written) == {"test_a", "test_b", "TestC::test_d"}
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    out = tmp_path / "tests" / "test_x.py"
    out.parent.mkdir()
    out.write_text(source.replace("assert 2", "assert 2 == 2").replace("def test_a", "def gone"))
    record = {
        "id": "r1",
        "target": "x.py",
        "out": "tests/test_x.py",
        "model": "haiku",
        "written": written,
    }
    found = kept.check([record], tmp_path)
    assert found["committed_runs"] == 0  # not in git yet: not accepted
    subprocess.run(["git", "-C", str(tmp_path), "add", "."], check=True)
    found = kept.check([record, {"id": "old"}], tmp_path)
    detail = found["details"][0]
    assert (detail["kept"], detail["edited"], detail["removed"]) == (1, 1, 1)
    assert found["kept_pct"] == pytest.approx(66.7)
    assert found["by_model"]["haiku"]["kept"] == 2


# --- through Inspect AI and the CLI --------------------------------------------


def test_inspect_run_scores_the_gold_tests(shop_task, tmp_path):
    pytest.importorskip("inspect_ai")
    from qasight.services.test_writing.bench import inspect_task
    from qasight.services.test_writing.bench.solve import SolveOptions

    suite, task = shop_task
    rows = inspect_task.run(
        suite,
        [task],
        SolveOptions(solver="gold", mutation=False, assess=False),
        split="holdout",
        log_dir=tmp_path / "logs",
    )
    assert len(rows) == 1
    assert rows[0]["detected"] is True and rows[0]["split"] == "holdout"
    assert rows[0]["standard"]["coverage"]["lines_pct"] is not None
    assert list((tmp_path / "logs").glob("*.eval"))


def test_cli_suites_split_and_check(tmp_path, monkeypatch):
    from qasight.cli.app import app

    monkeypatch.setenv("QASIGHT_BENCH_CACHE", str(tmp_path))
    runner = CliRunner()
    listed = runner.invoke(app, ["test-bench", "suites", "--json"])
    assert listed.exit_code == 0, listed.output
    assert {r["name"] for r in json.loads(listed.output)} == {"shop", "bugsinpy"}
    shown = runner.invoke(app, ["test-bench", "split", "shop", "--json"])
    assert shown.exit_code == 0, shown.output
    assert json.loads(shown.output)["holdout_validated"] == 0
    checked = runner.invoke(app, ["test-bench", "check", "shop", "--id", "shop-money", "--json"])
    assert checked.exit_code == 0, checked.output
    assert json.loads(checked.stdout)["ok"] == 1
    assert json.loads((tmp_path / "shop-validated.json").read_text())["shop-money"]["ok"]
    # Checks run several at once and keep each task's result.
    both = runner.invoke(
        app, ["test-bench", "check", "shop", "--split", "all", "-j", "2", "--json"]
    )
    assert both.exit_code == 0, both.output
    assert json.loads(both.stdout)["checked"] == 3
    assert len(json.loads((tmp_path / "shop-validated.json").read_text())) == 3
    refused = runner.invoke(
        app,
        ["test-bench", "run", "shop", "--split", "tune", "--id", "shop-tax", "--solver", "gold"],
    )
    assert refused.exit_code == 2
    assert "not in the tune split" in refused.output


def test_runner_temp_folder_is_the_real_path(tmp_path, monkeypatch):
    """macOS reaches the temp folder through a symlink; containers mount the real path."""
    import tempfile

    from qasight.services.test_writing.runner import PLUGIN_MODULE, Runner

    real = tmp_path / "real"
    real.mkdir()
    link = tmp_path / "link"
    link.symlink_to(real, target_is_directory=True)
    monkeypatch.setattr(tempfile, "tempdir", str(link))
    with Runner(tmp_path) as runner:
        assert runner.tmp == runner.tmp.resolve()
        assert runner.tmp.parent == real
        assert (runner.tmp / "plugin" / f"{PLUGIN_MODULE}.py").is_file()


def test_limit_takes_tasks_from_each_project_in_turn():
    from types import SimpleNamespace

    from qasight.cli.commands.test_bench import _spread

    tasks = [SimpleNamespace(id=f"{g}-{n}", group=g) for g in ("black", "tqdm") for n in (1, 2, 3)]
    assert [t.id for t in _spread(tasks, 3)] == ["black-1", "tqdm-1", "black-2"]
    assert len(_spread(tasks, 0)) == 6 and len(_spread(tasks, 10)) == 6


def test_cli_check_skips_the_held_out_side_by_default(tmp_path, monkeypatch):
    from qasight.cli.app import app

    monkeypatch.setenv("QASIGHT_BENCH_CACHE", str(tmp_path))
    checked = CliRunner().invoke(app, ["test-bench", "check", "shop", "--json"])
    assert checked.exit_code == 0, checked.output
    ids = {r["id"] for r in json.loads(checked.stdout)["results"]}
    assert ids and "shop-tax" not in ids  # shop-tax is held out


def test_mutmut2_scores_projects_older_than_python_310(tmp_path, monkeypatch):
    """mutmut 3 needs 3.10+ in the project; mutmut 2 runs the tests as a command instead."""
    import sys

    command = standard.mutmut2_command()
    if not command:
        pytest.skip("no mutmut 2 here (uvx or QASIGHT_MUTMUT2)")
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "__init__.py").write_text("")
    source = "def add(a, b):\n    if a > 10:\n        return a + b + 1\n    return a + b\n"
    (tmp_path / "pkg" / "calc.py").write_text(source)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text(
        "from pkg.calc import add\n\n\ndef test_add():\n    assert add(1, 2) == 3\n"
    )
    found = standard.run_mutmut2(
        tmp_path,
        tmp_path / "pkg" / "calc.py",
        [tmp_path / "tests" / "test_calc.py"],
        python=sys.executable,
        command=command,
        timeout_s=600,
    )
    assert found.tool == "mutmut2" and found.unavailable is None, found
    assert found.total >= 3 and 0 < found.killed < found.total and found.score is not None
    assert (tmp_path / "pkg" / "calc.py").read_text() == source


def test_measure_takes_node_ids(tmp_path, monkeypatch):
    seen: dict = {}

    class FakeRunner:
        root = tmp_path
        python = "python"
        extra_args = ["-o", "addopts="]

        def coverage(self, files, target):
            seen["coverage"] = [str(f) for f in files]

        def run(self, files):
            from qasight.services.test_writing.runner import RunResult, TestOutcome

            return RunResult(
                outcomes=[
                    TestOutcome("tests/test_a.py::test_x", "passed"),
                    TestOutcome("tests/test_a.py::test_y", "failed"),  # a doubt
                ]
            )

    def fake_mutmut(root, target, files, *, python, pytest_args):
        seen["mutmut"] = ([str(f) for f in files], list(pytest_args))
        return standard.MutationScore(tool="mutmut", score=50.0)

    monkeypatch.setattr(standard, "run_mutmut", fake_mutmut)
    ids = [Path("tests/test_a.py::test_x"), Path("tests/test_a.py::test_y")]
    found = standard.measure(FakeRunner(), tmp_path / "a.py", ids, stable_runs=0)  # type: ignore[arg-type]
    assert seen["coverage"] == ["tests/test_a.py::test_x", "tests/test_a.py::test_y"]
    # The failing test (a doubt) is left out of mutation, which needs a green suite.
    assert seen["mutmut"] == (
        seen["coverage"],
        ["-o", "addopts=", "--deselect", "tests/test_a.py::test_y"],
    )
    assert found.mutation is not None and found.mutation.score == 50.0
    assert found.mutation.deselected == ["tests/test_a.py::test_y"]


def test_saved_tests_are_rescored_without_a_model(shop_task, tmp_path):
    from qasight.services.test_writing.bench.solve import (
        SolveOptions,
        run_task,
        saved_rows,
    )

    suite, task = shop_task
    first = run_task(
        suite,
        task,
        SolveOptions(
            solver="gold", mutation=False, assess=False, keep_tests=tmp_path / "run" / "tests"
        ),
    )
    row = first.to_dict()
    row["solver"] = "claude-code"  # an older row: no model in the label
    (tmp_path / "run" / "rows.jsonl").write_text(json.dumps(row) + "\n")
    rows = saved_rows(tmp_path / "run")
    assert set(rows) == {task.id}
    again = run_task(
        suite, task, SolveOptions(solver="saved", mutation=False, assess=False, saved_rows=rows)
    )
    assert again.error is None and again.fault is not None and again.fault.detected
    assert again.solver == "claude-code:" + tmp_path.name
    assert again.meta["rescored_from"] == str(tmp_path / "run")
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "rows.jsonl").write_text("")
    with pytest.raises(ValueError, match="pass one run"):
        saved_rows(tmp_path)


def test_rows_carry_the_model_in_the_solver_label():
    from qasight.services.test_writing.bench.solve import SolveOptions, _label

    assert _label(SolveOptions(solver="claude-code", agent_model="haiku")) == "claude-code:haiku"
    assert _label(SolveOptions(solver="qasight", model_label="haiku", level="review")) == (
        "qasight:haiku:review"
    )


def test_pynguin_is_not_applicable_before_python_310(tmp_path):
    from qasight.services.test_writing import engines

    old = tmp_path / "python"
    old.write_text("#!/bin/sh\necho 3 7\n")
    old.chmod(0o755)
    ran = engines.pynguin(tmp_path, "m.py", exe="no-pynguin", project_python=str(old))
    assert ran.error and "not applicable" in ran.error and ran.info["not_applicable"]


def test_report_counts_mutation_tasks_and_not_applicable():
    rows = [
        {"solver": "s", "detected": True, "standard": {"mutation": {"score": 80.0}}},
        {"solver": "s", "detected": False, "standard": {"mutation": {"score": None}}},
        {"solver": "s", "detected": False, "error": "not applicable: x",
         "meta": {"not_applicable": True}},
    ]  # fmt: skip
    found = report.summarize(rows)["solvers"][0]
    assert found["mutation_tasks"] == 1 and found["not_applicable"] == 1
    text = report.text({"solvers": [found], "pairs": []}, title="t")
    assert "mutmut 80.0 on 1 of 3 tasks" in text and "1 not applicable" in text
    assert "broke" not in text


# --- Pynguin inside a Docker task -----------------------------------------------


@pytest.mark.parametrize(
    ("python", "mode", "expected"),
    [
        ((3, 6), "auto", ("side", "pynguin")),
        ((3, 7), "auto", ("side", "pynguin")),
        ((3, 8), "auto", ("image", "pynguin==0.17.0")),
        ((3, 9), "auto", ("image", "pynguin==0.17.0")),
        ((3, 10), "auto", ("image", "pynguin")),
        ((3, 8), "side", ("side", "pynguin")),
    ],
)
def test_pynguin_plan_follows_each_release_python_range(python, mode, expected):
    from qasight.services.test_writing.bench import pynguin_docker

    assert pynguin_docker.plan(python, mode) == expected


def test_pynguin_plan_refuses_image_mode_below_38():
    from qasight.services.test_writing.bench import pynguin_docker

    with pytest.raises(ValueError, match="no Pynguin release runs on Python 3.7"):
        pynguin_docker.plan((3, 7), "image")
    with pytest.raises(ValueError, match="mode must be one of"):
        pynguin_docker.plan((3, 10), "nope")


def test_pynguin_command_names_the_time_limit_per_release(tmp_path):
    from qasight.services.test_writing.bench import pynguin_docker as pd

    old = pd.command(pd.LEGACY_SPEC, root=tmp_path, module="a.b", out_dir=tmp_path, seconds=9)
    new = pd.command(pd.LATEST_SPEC, root=tmp_path, module="a.b", out_dir=tmp_path, seconds=9)
    assert old[-2:] == ["--budget", "9"] and "--maximum-mutation-time" not in old
    assert new[-4:] == ["--maximum-search-time", "9", "--maximum-mutation-time", "18"]
    assert "--module-name" in old and "a.b" in old
    assert pd.module_name("tqdm/contrib/__init__.py") == "tqdm.contrib"
    assert pd.module_name("thefuck/rules/pip.py") == "thefuck.rules.pip"


def test_pynguin_output_skips_the_failing_file(tmp_path):
    from qasight.services.test_writing.bench import pynguin_docker

    (tmp_path / "test_pkg_mod_failing.py").write_text("")
    (tmp_path / "test_pkg_mod.py").write_text("")
    assert pynguin_docker.pick_output(tmp_path, "pkg.mod") == tmp_path / "test_pkg_mod.py"
    (tmp_path / "test_pkg_mod.py").unlink()
    assert pynguin_docker.pick_output(tmp_path, "pkg.mod") is None


def test_frozen_names_drops_pins_and_the_scorer_tools():
    from qasight.services.test_writing.bench import pynguin_docker

    freeze = (
        "colorama==0.4.1\n-e git+https://x#egg=thefuck\npytest==3.10\nsix>=1.0\nfoo @ file:///x\n"
    )
    assert pynguin_docker.frozen_names(freeze) == ["colorama", "six"]


def test_docker_task_runs_pynguin_through_its_image(tmp_path, monkeypatch):
    from qasight.services.test_writing.bench import pynguin_docker, solve
    from qasight.services.test_writing.bench.tasks import BenchTask, Workspace

    seen = {}

    def fake_run(root, target, **kw):
        seen.update(kw, target=target)
        return solve.engines.EngineRun("pynguin", model="none")

    monkeypatch.setattr(pynguin_docker, "run", fake_run)
    task = BenchTask(suite="s", id="t-1", group="t", target="t/m.py", python="3.7.0")
    ws = Workspace(
        root=tmp_path, target=tmp_path / "t/m.py", python="python", buggy_files={},
        fixed_files={}, gold_tests={}, image="qasight-bench/s:t-1", python_version="3.7.0",
    )  # fmt: skip
    solve._engine(task, ws, solve.SolveOptions(solver="pynguin", pynguin_mode="side"))
    assert seen["task_image"] == "qasight-bench/s:t-1" and seen["mode"] == "side"
    assert seen["python_version"] == "3.7.0" and seen["target"] == "t/m.py"


def test_auto_mode_falls_back_to_the_side_image_on_38(tmp_path, monkeypatch):
    from qasight.services.test_writing import engines
    from qasight.services.test_writing.bench import pynguin_docker

    calls = []

    def fake_attempt(root, target, *, chosen, spec, **_kw):
        calls.append((chosen, spec))
        ran = engines.EngineRun(
            "pynguin", model="none", seconds=10.0, info={"pynguin_mode": chosen}
        )
        if chosen == "image":
            ran.error = "Pynguin wrote no tests: crash"
        else:
            ran.tests = [tmp_path / "t.py"]
        return ran

    monkeypatch.setattr(pynguin_docker, "_attempt", fake_attempt)
    ran = pynguin_docker.run(tmp_path / "p", "m.py", task_image="i", python_version="3.8.3")
    assert calls == [("image", "pynguin==0.17.0"), ("side", "pynguin")]
    assert ran.tests and ran.seconds == 20.0
    assert ran.info["pynguin_first_try"]["error"] == "Pynguin wrote no tests: crash"
    calls.clear()
    pynguin_docker.run(tmp_path / "p", "m.py", task_image="i", python_version="3.8.3", mode="image")
    assert calls == [("image", "pynguin==0.17.0")]
    assert pynguin_docker.run(tmp_path, "m.py", task_image="i", python_version="?").error


def test_test_requirements_read_project_files_and_tox(tmp_path):
    (tmp_path / "test_requirements.txt").write_text(
        "pytest\npytest-mock  # fixtures\n-r other.txt\nflake8\nfreezegun>=0.3\n"
    )
    (tmp_path / "tox.ini").write_text(
        "[tox]\nenvlist = py36\n\n[testenv]\ndeps =\n    python_toolbox\n    py27: mock\n"
        "    -e .\ncommands = pytest\n"
    )
    assert bugsinpy.test_requirements(tmp_path) == [
        "pytest",
        "pytest-mock",
        "freezegun>=0.3",
        "python_toolbox",
    ]
    assert bugsinpy.test_requirements(tmp_path / "missing") == []


def test_pin_fallbacks_for_yanked_releases():
    assert bugsinpy.pin_fallbacks("numpy==1.19.0rc2") == ["numpy==1.19.0", "numpy~=1.19.0"]
    assert bugsinpy.pin_fallbacks("six==1.15") == ["six~=1.15.0"]
    assert bugsinpy.pin_fallbacks("requests>=2") == []


def test_blocking_pin_and_self_install_and_extras(tmp_path):
    message = (
        "ERROR: Ignored the following versions ...\n"
        "ERROR: No matching distribution found for mysql-connector-python==8.0.20\n"
    )
    lines = ["six==1.15.0", "mysql_connector_python==8.0.20"]
    assert bugsinpy.blocking_pin(message, lines) == "mysql_connector_python==8.0.20"
    assert bugsinpy.blocking_pin("ERROR: Failed building wheel for PyYAML", ["pyyaml==5.1"])
    assert bugsinpy.blocking_pin("some other failure", lines) is None
    assert bugsinpy._installs_self("python -mpip install -ve .")
    assert bugsinpy._installs_self("pip install -e .[test]")
    assert not bugsinpy._installs_self("pip install pytest==3.10.1")
    (tmp_path / "setup.py").write_text("setup(extras_require={'tests': ['pytest']})")
    assert bugsinpy.declared_test_extras(tmp_path) == ["tests"]


def test_gold_node_ids_skip_helpers_pytest_cannot_collect():
    run = (
        "python -m unittest -q tests.test_offsite.TestOffsite4._get_spiderargs\n"
        "python -m unittest -q tests.test_offsite.TestOffsite4.test_process_output\n"
    )
    assert bugsinpy.gold_node_ids(run) == [
        "tests/test_offsite.py::TestOffsite4::test_process_output"
    ]


def test_missing_from_pip_check_and_cython_cap():
    report = (
        "pytest-xdist 1.31.0 requires execnet>=1.1, which is not installed.\n"
        "baz 2 has requirement six>=1, but you have six 0.9.\n"
    )
    assert bugsinpy.missing_from_check(report) == ["execnet>=1.1"]
    assert bugsinpy.cap_newer("cython>=0.25") == "cython>=0.25,<3"
    assert bugsinpy.cap_newer("Cython==0.29.21") == "Cython==0.29.21"
    assert bugsinpy.cap_newer("six") == "six"
    assert (
        bugsinpy.cap_newer('importlib_metadata>=0.20; python_version < "3.8"')
        == 'importlib_metadata>=0.20,<5; python_version < "3.8"'
    )


def test_env_flag_keeps_new_gcc_warnings_from_failing_old_c_builds() -> None:
    from qasight.services.test_writing.bench import docker_env

    flags = docker_env.env_flag()["CFLAGS"].split()
    # pandas builds with -Werror; gcc 12 flags its Cython output with array-bounds.
    assert "-Wno-error=array-bounds" in flags
    assert flags[0] == "-O0"
    assert all(f.startswith("-Wno-error=") for f in flags[1:])
