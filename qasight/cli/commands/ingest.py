"""``qasight ingest`` — record test results that another step already wrote, as a run of a cycle.

The low-effort way in: keep your CI as it is, add one step after the tests,
and every run lands in QASight's history (Compare, trends, ``qasight flaky``,
reporters, PR comment). Works for any runner that writes JUnit XML: pytest,
JUnit5, PHPUnit, GoogleTest, Maestro, ... and also reads runners' own formats,
recognised by content (see :mod:`qasight.reporting.junit_import`):
Playwright and Jest/Vitest JSON, .NET ``.trx``, ``go test -json``, Robot
Framework ``output.xml`` and Allure results folders.

With no file arguments it finds them itself
(:func:`qasight.services.project_setup.find_result_files`), and the cycle
defaults to the folder's name, so plain ``qasight ingest`` after the tests works.

With ``--server`` the files go to a shared QASight server instead, so
every CI job of a team records into one history.

With ``--from-github`` it fills the history from CI runs that happened before
QASight: the result files a repository's past workflow runs uploaded as
artifacts are each recorded as one run, dated when it happened
(:mod:`qasight.services.github_backfill`).
"""

from __future__ import annotations

import os
from pathlib import Path

import typer

from qasight.cli import expect_flags
from qasight.engine.exit_codes import EngineExitCode


def ingest(
    reports: list[str] = typer.Argument(
        None,
        help=(
            "Result files, folders or glob patterns (quote globs: 'reports/**/*.xml'), "
            "relative to --repo or inside it: JUnit XML, Playwright or Jest/Vitest JSON, "
            ".NET .trx, go test -json output, Robot Framework output.xml, "
            "or an allure-results folder. None given: every result file under --repo "
            "that git doesn't track, found by content."
        ),
    ),
    cycle: str = typer.Option(
        None,
        "--cycle",
        help="Cycle to record the run under (default: the --repo folder's name). "
        "Use the same name every time to build its history.",
    ),
    stage: str = typer.Option("junit", "--stage", help="Stage name the tests are grouped under."),
    tier: str = typer.Option(
        "unit", "--tier", help="Test-pyramid tier of these tests: unit, integration or e2e."
    ),
    repo: Path = typer.Option(
        Path("."),
        "--repo",
        file_okay=False,
        help="Directory the report paths are relative to (default: the current directory).",
    ),
    config: Path = typer.Option(
        None,
        "--config",
        "-c",
        dir_okay=False,
        help="qasight.yaml for reporters and the database (optional; discovered if present).",
    ),
    ci: bool = typer.Option(
        False,
        "--ci",
        "--json",
        help="Emit NDJSON events on stdout instead of Rich panels (machine-readable). "
        "On by itself for coding agents (CLAUDECODE=1) and with QASIGHT_OUTPUT=json.",
    ),
    no_persist: bool = typer.Option(
        False,
        "--no-persist",
        help="Skip all persistence (only useful to check that the reports parse).",
    ),
    server: str = typer.Option(
        None,
        "--server",
        envvar="TESTO_SERVER_URL",
        help="Upload to this QASight server (team history) instead of recording locally.",
    ),
    token: str = typer.Option(
        None,
        "--token",
        envvar="TESTO_API_TOKEN",
        help="The server's API token (default: $TESTO_API_TOKEN).",
    ),
    coverage: list[str] = typer.Option(
        None,
        "--coverage",
        help=(
            "Code coverage report to store with the run (repeatable, relative to --repo): "
            "Cobertura or JaCoCo XML, LCOV, or a Go cover profile."
        ),
    ),
    env: list[str] = typer.Option(
        None,
        "--env",
        help=(
            "What this run tests on, KEY=VALUE (repeatable): --env browser=firefox --env os=linux. "
            "Flaky detection and the test page keep environments apart. Default: $TESTO_ENV."
        ),
    ),
    from_github: bool = typer.Option(
        False,
        "--from-github",
        help=(
            "Fill the history from past GitHub Actions runs: download each run's artifacts "
            "with the GitHub CLI and record the result files in them, dated when the run "
            "happened. Runs already recorded are skipped."
        ),
    ),
    from_gitlab: bool = typer.Option(
        False,
        "--from-gitlab",
        help=(
            "Record GitLab pipelines' test reports (jobs with artifacts:reports:junit) through "
            "GitLab's API, dated when each ran; each job becomes a cycle unless --cycle is given. "
            "Pipelines already recorded are skipped, so it can run on a schedule. Token: "
            "$TESTO_GITLAB_TOKEN (read_api)."
        ),
    ),
    gitlab_url: str | None = typer.Option(
        None,
        "--gitlab-url",
        help="With --from-gitlab: your GitLab, https://gitlab.example.local. Default: $CI_SERVER_URL.",
    ),
    project: str | None = typer.Option(
        None,
        "--project",
        help="With --from-gitlab: the project, group/name or its id. Default: $CI_PROJECT_ID.",
    ),
    runs: int = typer.Option(
        20,
        "--runs",
        min=1,
        max=1000,
        help="With --from-github or --from-gitlab: how many recent runs or pipelines to read.",
    ),
    workflow: str | None = typer.Option(
        None, "--workflow", help="With --from-github: only this workflow (name or file name)."
    ),
    branch: str | None = typer.Option(
        None,
        "--branch",
        help="With --from-github or --from-gitlab: only runs or pipelines on this branch.",
    ),
    release: str | None = typer.Option(
        None,
        "--release",
        help=(
            "The release this run tests (2.3, v2.3.0-rc1); the Releases page groups runs by it. "
            "Default: $TESTO_RELEASE."
        ),
    ),
    expect_test: list[str] = typer.Option(None, "--expect-test", help=expect_flags.TEST_HELP),
    expect_min_tests: int | None = typer.Option(
        None, "--expect-min-tests", min=0, help=expect_flags.MIN_TESTS_HELP
    ),
    expect_pass_rate: float | None = typer.Option(
        None, "--expect-pass-rate", min=0, max=100, help=expect_flags.PASS_RATE_HELP
    ),
    expect_max_failures: int | None = typer.Option(
        None, "--expect-max-failures", min=0, help=expect_flags.MAX_FAILURES_HELP
    ),
    expect_no_new_failures: bool = typer.Option(
        False, "--expect-no-new-failures", help=expect_flags.NO_NEW_HELP
    ),
    expect_max_duration: float | None = typer.Option(
        None, "--expect-max-duration", min=0, help=expect_flags.MAX_DURATION_HELP
    ),
    expect_no_new_skips: bool = typer.Option(
        False, "--expect-no-new-skips", help=expect_flags.NO_NEW_SKIPS_HELP
    ),
    expect_no_test_edits: bool = typer.Option(
        False, "--expect-no-test-edits", help=expect_flags.NO_TEST_EDITS_HELP
    ),
) -> None:
    """Record test results from any runner (JUnit XML or a runner's own format) as a run of a cycle."""
    from qasight.cli.output_mode import wants_json

    ci = wants_json(ci)
    from qasight.services.run_environment import InvalidEnvironmentPair, apply_cli_pairs

    try:
        apply_cli_pairs(env or [], os.environ)
    except InvalidEnvironmentPair as exc:
        typer.echo(f"error: --env: {exc}", err=True)
        raise typer.Exit(code=int(EngineExitCode.INVALID_INPUT)) from exc
    from qasight.services.run_release import InvalidRelease, apply_cli_option

    try:
        apply_cli_option(release, os.environ)
    except InvalidRelease as exc:
        typer.echo(f"error: --release: {exc}", err=True)
        raise typer.Exit(code=int(EngineExitCode.INVALID_INPUT)) from exc
    expect_flags.apply(
        tests=expect_test,
        min_tests=expect_min_tests,
        pass_rate=expect_pass_rate,
        max_failures=expect_max_failures,
        no_new_failures=expect_no_new_failures,
        max_duration=expect_max_duration,
        no_new_skips=expect_no_new_skips,
        no_test_edits=expect_no_test_edits,
    )
    from qasight.cli.runner import execute_ingest_command
    from qasight.cli.ui.console import default_console, make_console

    console = make_console(plain=True) if ci else default_console()
    from qasight.cli.server_url import server_url_problem

    problem = server_url_problem(server)
    if problem:
        console.print(f"error: {problem}" if ci else f"[fail]{problem}[/]")
        raise typer.Exit(code=int(EngineExitCode.INVALID_INPUT))
    from qasight.services.project_setup import (
        cycle_name_for,
        find_result_files,
        latest_result_set,
        result_patterns,
        written_in_this_job,
    )

    repo_dir = repo.expanduser().resolve()
    if from_gitlab:
        clash = "--from-github" if from_github else "--server" if server else "the file arguments"
        if from_github or server or reports:
            message = f"--from-gitlab records into this machine's history by itself; drop {clash}"
            console.print(f"error: {message}" if ci else f"[fail]{message}[/]")
            raise typer.Exit(code=int(EngineExitCode.INVALID_INPUT))
        raise typer.Exit(
            code=_from_gitlab(
                console=console,
                gitlab_url=gitlab_url,
                project=project,
                cycle=(cycle or "").strip() or None,
                runs=runs,
                branch=branch,
                record=lambda files, folder, name: execute_ingest_command(
                    console=console,
                    reports=files,
                    cycle=name,
                    stage=stage,
                    tier=tier,
                    repo=folder,
                    config_path=config,
                    ci=ci,
                    persist=not no_persist,
                    coverage=[],
                ),
                ci=ci,
            )
        )
    if from_github:
        if server or reports:
            message = "--from-github records locally and finds the files itself; drop " + (
                "--server" if server else "the file arguments"
            )
            console.print(f"error: {message}" if ci else f"[fail]{message}[/]")
            raise typer.Exit(code=int(EngineExitCode.INVALID_INPUT))
        raise typer.Exit(
            code=_from_github(
                console=console,
                repo_dir=repo_dir,
                cycle=(cycle or "").strip() or cycle_name_for(repo_dir),
                runs=runs,
                workflow=workflow,
                branch=branch,
                record=lambda files, folder, name: execute_ingest_command(
                    console=console,
                    reports=files,
                    cycle=name,
                    stage=stage,
                    tier=tier,
                    repo=folder,
                    config_path=config,
                    ci=ci,
                    persist=not no_persist,
                    coverage=[],
                ),
                ci=ci,
            )
        )
    if not reports:
        found, earlier = written_in_this_job(find_result_files(repo_dir), os.environ)
        if earlier and not ci:
            console.print(
                f"Left out {len(earlier)} result file(s) written before this CI job started "
                "(artifacts of earlier jobs). Pass the files to record them anyway.",
                markup=False,
            )
        if not found:
            message = (
                f"no result files found under {repo_dir} (JUnit XML, Jest/Vitest/Playwright/"
                "RSpec JSON, .trx, go test -json, Robot output.xml, allure-results; files git "
                "tracks are skipped). Pass the files, or make the test step write one."
            )
            console.print(f"error: {message}" if ci else f"[fail]{message}[/]")
            raise typer.Exit(code=int(EngineExitCode.INVALID_INPUT))
        found, older = latest_result_set(found)
        reports = result_patterns(found, repo=repo_dir)
        if not ci:
            shown = ", ".join(reports[:10])
            more = f" and {len(reports) - 10} more" if len(reports) > 10 else ""
            console.print(f"Found {len(reports)} result file(s): {shown}{more}", markup=False)
        if older and not ci:
            skipped = ", ".join(str(o.relative_to(repo_dir)) for o in older[:5])
            more = f" and {len(older) - 5} more" if len(older) > 5 else ""
            console.print(
                f"Left out {len(older)} older result file(s) of the same tests: {skipped}{more}. "
                "Pass the files to choose them yourself.",
                markup=False,
            )
    exit_code = execute_ingest_command(
        console=console,
        reports=reports,
        cycle=(cycle or "").strip() or cycle_name_for(repo_dir),
        stage=stage,
        tier=tier,
        repo=repo,
        config_path=config,
        ci=ci,
        persist=not no_persist,
        server=server,
        token=token,
        coverage=coverage or [],
    )
    raise typer.Exit(code=expect_flags.exit_code(int(exit_code)))


def _from_github(
    *,
    console,  # noqa: ANN001 — a Rich console
    repo_dir: Path,
    cycle: str,
    runs: int,
    workflow: str | None,
    branch: str | None,
    record,  # noqa: ANN001 — (files, folder, cycle) -> exit code
    ci: bool,
) -> int:
    """``qasight ingest --from-github``: record past CI runs; 0, or 2 when gh couldn't list them."""
    from qasight.services import github_backfill

    def say(text: str) -> None:
        if not ci:
            console.print(text)

    try:
        report = github_backfill.backfill(
            cwd=repo_dir,
            cycle=cycle,
            limit=runs,
            workflow=workflow,
            branch=branch,
            record=lambda files, folder: int(record(files, folder, cycle)),
            progress=say,
        )
    except github_backfill.BackfillError as exc:
        console.print(f"error: --from-github: {exc}" if ci else f"[fail]--from-github: {exc}[/]")
        return int(EngineExitCode.INVALID_INPUT)
    say(
        f"Recorded {len(report.recorded)} past run(s) into cycle '{cycle}'"
        f"; {len(report.already)} already recorded"
        f", {len(report.no_results)} without result files"
        f", {len(report.failed)} failed."
    )
    for run, error in report.failed:
        say(f"  run {run.run_id}: {error}")
    if report.no_results and not report.recorded and not report.already:
        say(
            "None of these runs uploaded result files as artifacts. Upload them "
            "(actions/upload-artifact) or add QASight to the workflow: qasight init --attach."
        )
    return 0


def _from_gitlab(
    *,
    console,  # noqa: ANN001 — a Rich console
    gitlab_url: str | None,
    project: str | None,
    cycle: str | None,
    runs: int,
    branch: str | None,
    record,  # noqa: ANN001 — (files, folder, cycle) -> exit code
    ci: bool,
) -> int:
    """``qasight ingest --from-gitlab``: 0, or 2 when GitLab couldn't be read or isn't named."""
    from qasight.services import gitlab_backfill

    def fail(text: str) -> int:
        if ci:
            from qasight.cli.ui.ci_renderer import emit_ndjson

            emit_ndjson({"event": "error", "code": "invalid_input", "message": text})
        else:
            console.print(f"[fail]--from-gitlab: {text}[/]", markup=True)
        return int(EngineExitCode.INVALID_INPUT)

    def say(text: str) -> None:
        if not ci:
            console.print(text, markup=False)

    base = gitlab_backfill.gitlab_url(gitlab_url, os.environ)
    ref = gitlab_backfill.project_ref(project, os.environ)
    if base is None or ref is None:
        return fail(
            "name your GitLab and project: --gitlab-url https://gitlab.example.local "
            "--project group/name (in a GitLab job they default to $CI_SERVER_URL and "
            "$CI_PROJECT_ID)"
        )
    client = gitlab_backfill.GitLabClient(base, ref, gitlab_backfill.token_from(os.environ))
    try:
        report = gitlab_backfill.backfill(
            client=client,
            project=ref,
            limit=runs,
            cycle=cycle,
            branch=branch,
            record=lambda files, folder, name: int(record(files, folder, name)),
            progress=say,
        )
    except gitlab_backfill.GitLabError as exc:
        return fail(str(exc))
    cycles = sorted({name for _, name in report.recorded})
    if ci:
        from qasight.cli.ui.ci_renderer import emit_ndjson

        emit_ndjson(
            {
                "event": "gitlab_backfill_finished",
                "recorded": len(report.recorded),
                "already": len(report.already),
                "no_results": len(report.no_results),
                "failed": len(report.failed),
                "cycles": cycles,
            }
        )
        return 0
    say(
        f"Recorded {len(report.recorded)} run(s) from GitLab pipelines"
        + (f" into {len(cycles)} cycle(s): {', '.join(cycles[:10])}" if cycles else "")
        + f"; {len(report.already)} already recorded"
        f", {len(report.no_results)} pipeline(s) without test reports"
        f", {len(report.failed)} failed."
    )
    for pipeline, error in report.failed:
        say(f"  pipeline {pipeline.pipeline_id}: {error}")
    if report.no_results and not report.recorded and not report.already:
        say(
            "None of these pipelines has a test report. Give the test jobs "
            "`artifacts: reports: junit: <their JUnit files>`, or record from the jobs "
            "themselves with the GitLab include (Closed Network Install guide)."
        )
    return 0
