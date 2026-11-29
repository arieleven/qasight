"""Hardware views (2026-11-29): results split by hardware, node, site or protocol.

Dimensions (run environment, a stage's leased key, a test's own ``node`` or
``env.*`` properties), ``--where`` filters, the hardware report with suspect
machines and hardware-specific failures, the release x hardware matrix, and
performance numbers (``metric.*`` properties, fio) with regressions per hardware.
"""

from __future__ import annotations

import json
from typing import Any

import pytest
from typer.testing import CliRunner

from qasight.cli.app import app
from qasight.history.views import CompletedRunView
from qasight.reporting.fio_import import fio_results_for_report, is_fio_report
from qasight.services import (
    dimensions,
    flaky_service,
    hardware_health,
    matrix,
    perf_metrics,
    run_environment,
)
from qasight.services.dimensions import InvalidWhere

pytestmark = [pytest.mark.unit, pytest.mark.tier_fast]


def _run(
    run_id: str,
    at: float,
    *,
    cycle: str = "system",
    env: str = "",
    release: str | None = None,
    stages: list[dict[str, Any]] | None = None,
) -> CompletedRunView:
    return CompletedRunView(
        run_id=run_id,
        status=None,
        created_at=at,
        started_at=at,
        finished_at=at + 1,
        test_kind="unit",
        returncode=0,
        wall_duration_ms=1000.0,
        metrics_duration_ms=None,
        total_tests=None,
        passed=None,
        failed=None,
        broken=None,
        skipped=None,
        avg_case_ms=None,
        health_pct=None,
        target_repo=None,
        snapshot_dir=None,
        audit_json=None,
        cycle=cycle,
        branch="main",
        commit=run_id,
        environment=env or None,
        release=release,
        stage_health=stages or [],
    )


def _case(status: str, *labels: tuple[str, str], name: str = "", message: str = "") -> dict:
    return {
        "name": name,
        "status": status,
        "message": message,
        "stage": "junit",
        "labels": [{"name": k, "value": v} for k, v in labels],
    }


# --- dimensions ------------------------------------------------------------------------


def test_a_test_carries_the_run_environment_its_stage_key_and_its_own_node() -> None:
    run = _run(
        "r1",
        1,
        env="hardware=gen4, os=linux",
        stages=[{"name": "junit", "resource": {"pool": "cluster", "item": "lab-3"}}],
    )
    case = _case("passed", ("node", "node-07"), ("env.protocol", "NFS4"), ("owner", "storage"))
    assert dimensions.test_dims(run, case) == {
        "cluster": "lab-3",
        "hardware": "gen4",
        "node": "node-07",
        "os": "linux",
        "protocol": "NFS4",
    }
    assert dimensions.run_dims(run) == {"cluster": "lab-3", "hardware": "gen4", "os": "linux"}


def test_where_filters_take_commas_globs_and_env_prefixes() -> None:
    where = dimensions.parse_where(["hardware=gen4,gen5", "env.node=node-0*"])
    assert where == {"hardware": ("gen4", "gen5"), "node": ("node-0*",)}
    assert dimensions.matches({"hardware": "gen5", "node": "node-07"}, where)
    assert not dimensions.matches({"hardware": "gen3", "node": "node-07"}, where)
    assert not dimensions.matches({"hardware": "gen4"}, where)
    assert dimensions.parse_where_query("site=tlv;hardware=gen4") == {
        "site": ("tlv",),
        "hardware": ("gen4",),
    }
    with pytest.raises(InvalidWhere):
        dimensions.parse_where(["hardware"])


def test_testo_site_adds_the_site_to_any_environment() -> None:
    assert run_environment.resolve("hardware=gen4", {"TESTO_SITE": "tlv"}, None) == (
        "hardware=gen4, site=tlv"
    )
    assert run_environment.resolve(None, {"TESTO_SITE": "tlv"}, None) == "site=tlv"
    # A site named explicitly wins.
    assert run_environment.resolve("site=ams", {"TESTO_SITE": "tlv"}, None) == "site=ams"


def test_flaky_detection_keeps_each_node_apart() -> None:
    """Always failing on node-07 and passing on node-03 is not flaky."""
    runs = []
    for i in range(6):
        node = "node-07" if i % 2 else "node-03"
        runs.append(
            (
                _run(f"r{i}", i),
                {"t": _case("failed" if node == "node-07" else "passed", ("node", node))},
            )
        )
    assert flaky_service.flaky_keys(runs) == set()
    # Without the node the same outcomes flip on one branch: flaky.
    plain = [(run, {"t": {**cases["t"], "labels": []}}) for run, cases in runs]
    assert flaky_service.flaky_keys(plain) == {"t"}


# --- the hardware report and the matrix -----------------------------------------------


@pytest.fixture
def lab(monkeypatch: pytest.MonkeyPatch) -> None:
    """Six runs on gen4: node-07 fails half its tests; test 'rdma' fails only on gen3."""
    runs = []
    cases: dict[str, dict[str, dict]] = {}
    for i in range(6):
        hardware = "gen3" if i % 3 == 0 else "gen4"
        release = "5.1" if i < 3 else "5.2"
        run = _run(f"r{i}", 100 + i, env=f"hardware={hardware}", release=release)
        runs.append(run)
        cases[run.run_id] = {}
        for t in range(6):
            node = "node-07" if (t + i) % 3 == 0 and hardware == "gen4" else f"node-0{t % 3 + 1}"
            status = "passed"
            if node == "node-07" and t % 2 == 0:
                status = "failed"
            if t == 5 and hardware == "gen3":
                status = "failed"
            cases[run.run_id][f"k{t}"] = _case(
                status,
                ("node", node),
                ("env.protocol", "nfs" if t < 3 else "s3"),
                name="rdma" if t == 5 else f"test_{t}",
                message="I/O error" if status == "failed" else "",
            )

    def list_cycle_runs(cycle: str, limit: int | None = None) -> list[CompletedRunView]:
        newest_first = sorted(runs, key=lambda r: -r.created_at)
        return newest_first[:limit] if limit else newest_first

    for module in (hardware_health, perf_metrics):
        monkeypatch.setattr(module, "list_cycle_runs", list_cycle_runs)
        monkeypatch.setattr(module, "cases_for_run", lambda run: cases[run.run_id])
    monkeypatch.setattr(matrix, "cases_for_run", lambda run: cases[run.run_id])
    monkeypatch.setattr(hardware_health, "latest_run_per_cycle", lambda: {"system": runs[-1]})


@pytest.mark.usefixtures("lab")
def test_a_failing_node_is_suspect_and_its_failures_are_hardware_specific() -> None:
    report = hardware_health.hardware_report(key="node")
    assert report.keys[:2] == ("hardware", "node")
    worst = report.values[0]
    assert worst.value == "node-07" and worst.suspect
    assert "fails" in worst.suspect_reason
    assert not any(v.suspect for v in report.values[1:])
    # rdma runs on node-03 in every gen3 run, so it also shows as failing only there.
    assert all(o.value == "node-07" or o.name == "rdma" for o in report.only_here)
    assert report.curve and {p.value for p in report.curve} >= {"node-07"}


@pytest.mark.usefixtures("lab")
def test_the_default_key_is_hardware_and_where_narrows_the_results() -> None:
    report = hardware_health.hardware_report()
    assert report.key == "hardware"
    assert {v.value for v in report.values} == {"gen3", "gen4"}
    rdma = [o for o in report.only_here if o.name == "rdma"]
    assert rdma and rdma[0].value == "gen3"
    only_gen4 = hardware_health.hardware_report(key="node", where={"hardware": ("gen4",)})
    assert only_gen4.where == "hardware=gen4"
    assert only_gen4.results_analyzed == 4 * 6


@pytest.mark.usefixtures("lab")
def test_the_matrix_shows_each_release_on_each_hardware_and_the_missing_cells() -> None:
    grid = matrix.build_matrix(rows="release", cols="hardware", expect=["gen3,gen4,gen5"])
    assert grid.rows == ("5.2", "5.1")
    assert grid.cols == ("gen3", "gen4", "gen5")
    cells = {(c.row, c.col): c for c in grid.cells}
    assert cells[("5.2", "gen5")].state == "missing"
    assert cells[("5.1", "gen3")].state == "failed"
    assert grid.missing == 2
    by_protocol = matrix.build_matrix(rows="hardware", cols="protocol")
    assert by_protocol.cols == ("nfs", "s3")


# --- performance numbers ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "unit", "better"),
    [
        ("read_bw", "MB/s", "higher"),
        ("write_iops", "IOPS", "higher"),
        ("p99_latency", "ms", "lower"),
        ("rebuild_time", "", "lower"),
        ("throughput", "", "higher"),
        ("widgets", "", ""),
    ],
)
def test_which_way_is_better_comes_from_the_unit_then_the_name(
    name: str, unit: str, better: str
) -> None:
    assert perf_metrics.infer_better(name, unit) == better


def test_metric_labels_become_numbers_and_better_can_be_set() -> None:
    case = _case(
        "passed",
        ("metric.read_bw", "1,830 MB/s"),
        ("metric.p99", "2.4 ms"),
        ("metric.score", "77"),
        ("metric.score.better", "lower"),
        ("metric.junk", "n/a"),
        ("node", "n1"),
    )
    found = perf_metrics.case_metrics(case)
    assert set(found) == {"read_bw", "p99", "score"}
    assert found["read_bw"].value == 1830 and found["read_bw"].unit == "MB/s"
    assert (
        found["p99"].value == 2.4 and found["p99"].unit == "ms" and found["p99"].better == "lower"
    )
    assert found["score"].better == "lower"
    assert perf_metrics.parse_value("1830 MB/s") == (1830.0, "MB/s")
    assert perf_metrics.parse_value("1,234,567 IOPS") == (1234567.0, "IOPS")
    assert perf_metrics.parse_value("1,5 s") == (1.0, ",5 s")  # not a thousands separator


def test_a_change_inside_the_usual_spread_is_not_a_regression() -> None:
    noisy = [100.0, 130.0, 70.0, 120.0, 80.0]
    assert perf_metrics._verdict(85.0, noisy, "higher", 10.0)[3] == "ok"
    steady = [100.0, 101.0, 99.0, 100.0, 100.5]
    baseline, change, _noise, verdict = perf_metrics._verdict(75.0, steady, "higher", 10.0)
    assert baseline == 100.0 and change == -25.0 and verdict == "regressed"
    assert perf_metrics._verdict(75.0, steady, "lower", 10.0)[3] == "improved"
    assert perf_metrics._verdict(75.0, steady, "", 10.0)[3] == "changed"
    assert perf_metrics._verdict(75.0, [], "higher", 10.0)[3] == "new"


@pytest.fixture
def perf_history(monkeypatch: pytest.MonkeyPatch) -> None:
    """Releases 5.1 (three runs) then 5.2 (two runs) on gen4 and gen5; 5.2 writes 25% slower."""
    runs, cases = [], {}
    at = 0
    for release, count in (("5.1", 3), ("5.2", 2)):
        for i in range(count):
            for hardware, base in (("gen4", 200_000.0), ("gen5", 260_000.0)):
                at += 1
                run = _run(
                    f"{release}-{i}-{hardware}",
                    at,
                    cycle="perf",
                    env=f"hardware={hardware}",
                    release=release,
                )
                runs.append(run)
                iops = base * (0.75 if release == "5.2" else 1.0) * (1 + 0.01 * i)
                cases[run.run_id] = {
                    "w": _case(
                        "passed", ("metric.write_iops", f"{iops:.0f} IOPS"), name="rand-write"
                    ),
                    "r": _case("passed", ("metric.read_iops", "400000 IOPS"), name="rand-read"),
                }

    def list_cycle_runs(cycle: str, limit: int | None = None) -> list[CompletedRunView]:
        newest_first = sorted(runs, key=lambda r: -r.created_at)
        return newest_first[:limit] if limit else newest_first

    monkeypatch.setattr(perf_metrics, "list_cycle_runs", list_cycle_runs)
    monkeypatch.setattr(perf_metrics, "cases_for_run", lambda run: cases[run.run_id])


@pytest.mark.usefixtures("perf_history")
def test_a_release_is_judged_on_every_hardware_against_earlier_releases() -> None:
    report = perf_metrics.perf_report(cycle="perf")
    assert report.release == "5.2"
    regressed = {(i.metric, i.environment) for i in report.items if i.verdict == "regressed"}
    assert regressed == {("write_iops", "hardware=gen4"), ("write_iops", "hardware=gen5")}
    assert report.regressions == 2
    read = [i for i in report.items if i.metric == "read_iops"]
    assert {i.verdict for i in read} == {"ok"}
    gen5 = perf_metrics.perf_report(cycle="perf", where={"hardware": ("gen5",)})
    assert {i.environment for i in gen5.items} == {"hardware=gen5"}
    series = perf_metrics.metric_series(cycle="perf", key="w", metric="write_iops")
    assert series is not None and [line.value for line in series.lines] == ["gen4", "gen5"]
    assert all(len(line.points) == 5 for line in series.lines)


@pytest.mark.usefixtures("perf_history")
def test_cli_perf_json_and_regression_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    result = CliRunner().invoke(app, ["perf", "--cycle", "perf", "--json", "--fail-on-regression"])
    assert result.exit_code == 1, result.output
    payload = json.loads(result.output)
    assert payload["regressions"] == 2 and payload["release"] == "5.2"


@pytest.mark.usefixtures("lab")
def test_cli_hardware_and_matrix_json(monkeypatch: pytest.MonkeyPatch) -> None:
    runner = CliRunner()
    hw = runner.invoke(app, ["hardware", "--by", "node", "--json", "--fail-on-suspect"])
    assert hw.exit_code == 1, hw.output
    assert json.loads(hw.output)["values"][0]["value"] == "node-07"
    grid = runner.invoke(
        app, ["matrix", "--expect", "gen3,gen4,gen5", "--json", "--fail-on-missing"]
    )
    assert grid.exit_code == 1, grid.output
    assert json.loads(grid.output)["missing"] == 2
    bad = runner.invoke(app, ["hardware", "--where", "nonsense"])
    assert bad.exit_code == 2


# --- fio ----------------------------------------------------------------------------------


def test_fio_jobs_become_tests_with_bandwidth_iops_and_latency() -> None:
    report = {
        "fio version": "fio-3.36",
        "jobs": [
            {
                "jobname": "rand-read-4k",
                "error": 0,
                "job_runtime": 60000,
                "job options": {"rw": "randread", "bs": "4k"},
                "read": {
                    "io_bytes": 10**9,
                    "bw": 1_000_000,  # KiB/s
                    "iops": 250_000.0,
                    "lat_ns": {"mean": 400_000.0},
                    "clat_ns": {"percentile": {"99.000000": 900_000, "99.900000": 2_000_000}},
                },
                "write": {"io_bytes": 0, "bw": 0, "iops": 0},
            },
            {"jobname": "broken", "error": 5, "read": {"io_bytes": 0}, "write": {"io_bytes": 0}},
        ],
    }
    assert is_fio_report(report)
    first, second = fio_results_for_report(report, tool="t", fallback_ms=0)
    assert first["status"] == "passed" and first["stop"] - first["start"] == 60000
    metrics = perf_metrics.case_metrics({"labels": first["labels"]})
    assert metrics["read_bw"].value == pytest.approx(1024.0) and metrics["read_bw"].unit == "MB/s"
    assert metrics["read_iops"].better == "higher"
    assert (
        metrics["read_lat_p99"].value == pytest.approx(0.9)
        and metrics["read_lat_p99"].better == "lower"
    )
    assert metrics["read_lat_p99_9"].value == pytest.approx(2.0)
    assert not any(name.startswith("write") for name in metrics)
    assert second["status"] == "failed"
