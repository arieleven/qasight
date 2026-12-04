"""Bridge module that wires ``qasight run`` and ``qasight ingest`` to :class:`~qasight.services.cycle_run.CycleRunService`.

This is the only CLI-side module that knows the renderer classes.  The
service and the engine only see a :class:`qasight.cli.ui.renderers.Renderer`
protocol instance and a listener for trigger/archive messages.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import TYPE_CHECKING
from uuid import UUID

from rich.console import Console
from rich.panel import Panel

from qasight.cli.ui.renderers import (
    BufferedRenderer,
    CIRenderer,
    Renderer,
    StreamRenderer,
)
from qasight.config.errors import ConfigDiscoveryError, ConfigError, PlanNotFoundError
from qasight.config.loader import discover_and_load, load_config_or_defaults
from qasight.config.resolver import resolve_plan
from qasight.config.schema import Plan, QASightConfig
from qasight.config.triggers import TriggerResult
from qasight.engine.exit_codes import EngineExitCode

if TYPE_CHECKING:
    from qasight.config.expectations import Expectations
    from qasight.services.run_expectations import ExpectationReport
    from qasight.services.test_selection import Selection


def _print_config_warnings(warnings: tuple[str, ...], *, console: Console, ci: bool) -> None:
    """Keys the config has that nothing reads; stderr under --ci so stdout stays NDJSON."""
    for message in warnings:
        if ci:
            print(f"warning: {message}", file=sys.stderr)
        else:
            console.print(f"[yellow]warning:[/] {message}")


def execute_plan_command(
    *,
    console: Console,
    plan_name: str | None,
    config_path: Path | None,
    stream: bool,
    ci: bool,
    persist: bool,
    workers_override: int | None,
    force: bool = False,
    report_db: bool = True,
    async_report_db: bool = False,
    coverage: list[Path] | None = None,
    tests: list[str] | None = None,
    rerun_failed: str | None = None,
    repeat_new: int = 0,
) -> int:
    """Load + resolve + execute one plan (or every cycle when ``plan_name == 'all'``)."""
    try:
        cfg = discover_and_load(config_path=config_path)
    except (ConfigError, ConfigDiscoveryError) as exc:
        _emit_config_error(console=console, exc=exc, ci=ci)
        return int(EngineExitCode.INVALID_INPUT)
    _print_config_warnings(cfg.warnings, console=console, ci=ci)
    coverage_reports = tuple(p.expanduser().resolve() for p in coverage or ())

    if repeat_new and (plan_name == "all" or not persist):
        _emit_config_error(
            console=console,
            exc=ConfigError("--repeat-new needs one cycle and a recorded run (no --no-persist)."),
            ci=ci,
        )
        return int(EngineExitCode.INVALID_INPUT)
    selection = None
    if tests or rerun_failed:
        from qasight.services import test_selection

        try:
            if plan_name == "all":
                raise test_selection.SelectionError(
                    "--test and --rerun-failed need one cycle, not --cycle all."
                )
            selection = (
                test_selection.from_run_failures(rerun_failed)
                if rerun_failed
                else test_selection.from_names(tests or [])
            )
        except test_selection.SelectionError as exc:
            _emit_config_error(console=console, exc=exc, ci=ci)
            return int(EngineExitCode.INVALID_INPUT)

    if plan_name == "all":
        if coverage_reports:
            _emit_config_error(
                console=console,
                exc=ConfigError("--coverage needs one cycle, not --cycle all."),
                ci=ci,
            )
            return int(EngineExitCode.INVALID_INPUT)
        if not cfg.cycles:
            _emit_config_error(
                console=console,
                exc=ConfigError("no cycles defined in configuration."),
                ci=ci,
            )
            return int(EngineExitCode.INVALID_INPUT)
        worst = 0
        for name in sorted(cfg.cycles.keys()):
            ec = _execute_one_cycle(
                cfg=cfg,
                plan=cfg.cycles[name],
                console=console,
                stream=stream,
                ci=ci,
                persist=persist,
                workers_override=workers_override,
                force=force,
                report_db=report_db,
                async_report_db=async_report_db,
            )
            worst = max(worst, ec)
            if ec in (EngineExitCode.INTERRUPTED, EngineExitCode.TERMINATED):
                return ec  # Ctrl-C / SIGTERM stops the remaining cycles too
        return worst

    try:
        plan = resolve_plan(cfg, plan_name=plan_name)
    except PlanNotFoundError as exc:
        _emit_config_error(console=console, exc=exc, ci=ci)
        return int(EngineExitCode.INVALID_INPUT)

    code = _execute_one_cycle(
        cfg=cfg,
        plan=plan,
        console=console,
        stream=stream,
        ci=ci,
        persist=persist,
        workers_override=workers_override,
        force=force,
        report_db=report_db,
        async_report_db=async_report_db,
        coverage_reports=coverage_reports,
        selection=selection,
    )
    if repeat_new and code not in (EngineExitCode.INTERRUPTED, EngineExitCode.TERMINATED):
        code = max(
            code,
            _repeat_new_tests(
                cfg=cfg,
                plan=plan,
                console=console,
                ci=ci,
                repeats=repeat_new,
                workers_override=workers_override,
                report_db=report_db,
            ),
        )
    return code


def _latest_run_id(cycle: str) -> str | None:
    from qasight.history.read_model import latest_run_per_cycle

    run = latest_run_per_cycle().get(cycle)
    return run.run_id if run is not None else None


def _repeat_new_tests(
    *,
    cfg: QASightConfig,
    plan: Plan,
    console: Console,
    ci: bool,
    repeats: int,
    workers_override: int | None,
    report_db: bool,
) -> int:
    """``--repeat-new``: rerun the tests the baseline didn't have; 1 if any of them fails once."""
    from rich.markup import escape

    from qasight.cli.ui.renderers import emit_ndjson
    from qasight.services import repeat_new

    run_id = _latest_run_id(plan.name)
    found = repeat_new.new_tests(run_id) if run_id else None
    if found is None or not found.tests:
        why = (
            "no baseline run to compare with"
            if found is not None and found.baseline_run_id is None
            else "no new tests"
        )
        if ci:
            emit_ndjson({"event": "repeat_new", "repeats": 0, "skipped": why})
        else:
            console.print(f"[muted]--repeat-new: {why}; nothing to repeat.[/]")
        return int(EngineExitCode.SUCCESS)
    from dataclasses import replace

    from qasight.config.expectations import Expectations
    from qasight.services import run_expectations

    selection = repeat_new.selection_for(found)
    run_ids: list[str] = []
    # The repeats run a few tests on purpose: the main run's expectations stand.
    saved = (run_expectations.requested(), run_expectations.last_report())
    run_expectations.set_requested(Expectations())
    narrowed = replace(plan, expect=Expectations())
    try:
        for _ in range(repeats):
            ec = _execute_one_cycle(
                cfg=cfg,
                plan=narrowed,
                console=console,
                stream=False,
                ci=ci,
                persist=True,
                workers_override=workers_override,
                force=True,
                report_db=report_db,
                selection=selection,
            )
            latest = _latest_run_id(plan.name)
            if latest and latest not in run_ids and latest != run_id:
                run_ids.append(latest)
            if ec in (EngineExitCode.INTERRUPTED, EngineExitCode.TERMINATED):
                return int(ec)
    finally:
        run_expectations.restore(*saved)
    result = repeat_new.verdict(found, run_ids, repeats)
    if ci:
        emit_ndjson(result.to_dict())
    else:
        for line in repeat_new.render_lines(found, result):
            tone = "fail" if "Unstable" in line else "muted"
            console.print(f"[{tone}]{escape(line)}[/]", highlight=False)
    return int(EngineExitCode.DOMAIN_FAILURE) if result.unstable else int(EngineExitCode.SUCCESS)


def execute_ingest_command(
    *,
    console: Console,
    reports: list[str],
    cycle: str,
    stage: str,
    tier: str,
    repo: Path,
    config_path: Path | None,
    ci: bool,
    persist: bool,
    server: str | None = None,
    token: str | None = None,
    coverage: list[str] | None = None,
) -> int:
    """Record existing test result files (JUnit XML and the other known formats) as a run of *cycle*, through the same service as ``qasight run``.

    With *server*, upload the files to that server's ``POST /api/v1/ingest``
    instead; it records them through the same service on its side.
    """
    from qasight.services.cycle_run import junit_ingest_plan

    repo_dir = repo.expanduser().resolve()
    try:
        cfg = load_config_or_defaults(config_path=config_path)
        patterns = report_patterns(reports, repo=repo_dir)
        plan = junit_ingest_plan(
            cycle=cycle.strip(),
            reports=patterns,
            target_repo=repo_dir,
            stage_name=stage.strip(),
            tier=tier.strip().lower(),
        )
        files = matching_reports(patterns, repo=repo_dir)
        if not files:
            raise ConfigError(f"no report file matches {list(patterns)} in {repo_dir}.")
        coverage_files = _coverage_files(coverage or [], repo=repo_dir)
    except ConfigError as exc:
        _emit_config_error(console=console, exc=exc, ci=ci)
        return int(EngineExitCode.INVALID_INPUT)

    if server:
        from qasight.reporting.coverage_import import parse_coverage

        extra = parse_coverage(coverage_files).as_metadata() if coverage_files else {}
        return _upload_to_server(
            console=console,
            server=server,
            token=token,
            plan=plan,
            files=files,
            ci=ci,
            extra_metadata=extra,
        )

    return _execute_one_cycle(
        cfg=cfg,
        plan=plan,
        console=console,
        stream=False,
        ci=ci,
        persist=persist,
        workers_override=None,
        force=True,
        report_db=persist,
        coverage_reports=tuple(coverage_files),
    )


def _coverage_files(raw: list[str], *, repo: Path) -> list[Path]:
    """``--coverage`` files (relative to *repo*), checked now so a typo fails before recording."""
    from qasight.reporting.coverage_import import CoverageFormatError, parse_coverage

    found = matching_reports(report_patterns(raw, repo=repo), repo=repo) if raw else []
    if raw and not found:
        raise ConfigError(f"no coverage report matches {raw} in {repo}.")
    try:
        parse_coverage(found)
    except CoverageFormatError as exc:
        raise ConfigError(f"--coverage: {exc}") from exc
    return found


def _upload_to_server(
    *,
    console: Console,
    server: str,
    token: str | None,
    plan: Plan,
    files: list[Path],
    ci: bool,
    extra_metadata: dict[str, str] | None = None,
) -> int:
    from qasight.services.ingest_client import (
        IngestUploadError,
        client_run_metadata,
        upload_reports,
    )

    (stage,) = plan.stages
    try:
        body = upload_reports(
            server=server,
            token=token,
            cycle=plan.name,
            files=files,
            stage=stage.name,
            tier=stage.tier,
            metadata={**client_run_metadata(), **(extra_metadata or {})},
        )
    except IngestUploadError as exc:
        if ci:
            from qasight.cli.ui.ci_renderer import emit_ndjson

            emit_ndjson({"event": "error", "code": "infra_failure", "message": str(exc)})
        else:
            console.print(f"[fail]error:[/] {exc}")
        return int(EngineExitCode.INFRA_FAILURE)

    exit_code = int(body.get("exit_code", EngineExitCode.INTERNAL_ERROR))
    if ci:
        from qasight.cli.ui.ci_renderer import emit_ndjson

        emit_ndjson({"event": "ingest_uploaded", "server": server, **body})
        return exit_code
    style = "ok" if exit_code == 0 else "fail"
    console.print(
        f"[{style}]{body.get('tests', 0)} test(s), {body.get('failed', 0)} failed,[/] "
        f"recorded on {server} as cycle [bold]{body.get('cycle')}[/] "
        f"(run {body.get('run_id') or 'not saved'})"
    )
    if body.get("run_url"):
        console.print(f"[muted]{body['run_url']}[/]")
    return exit_code


def report_patterns(reports: list[str], *, repo: Path) -> tuple[str, ...]:
    """Turn ``qasight ingest`` arguments into globs relative to *repo*.

    The shell usually expands globs into absolute or relative file paths; an
    absolute one must sit inside *repo*. A directory (``allure-results/``)
    stands for the files directly in it.
    """
    out: list[str] = []
    for raw in reports:
        text = raw.strip()
        if not text:
            continue
        path = Path(text).expanduser()
        if path.is_absolute():
            try:
                text = path.resolve().relative_to(repo).as_posix()
            except ValueError:
                raise ConfigError(
                    f"report {raw!r} is outside --repo {repo}; pass --repo to a parent directory."
                ) from None
        if (repo / text).is_dir():
            text = f"{text.rstrip('/')}/*"
        out.append(text)
    return tuple(out)


def matching_reports(patterns: tuple[str, ...], *, repo: Path) -> list[Path]:
    """Files under *repo* that *patterns* match (what the ``junit`` stage will read)."""
    found: list[Path] = []
    from qasight.reporting.junit_import import report_paths

    for pattern in patterns:
        for match in report_paths(repo, pattern):
            resolved = match.resolve()
            if resolved.is_file() and repo in resolved.parents and resolved not in found:
                found.append(resolved)
    return found


def _execute_one_cycle(
    *,
    cfg: QASightConfig,
    plan: Plan,
    console: Console,
    stream: bool,
    ci: bool,
    persist: bool,
    workers_override: int | None,
    force: bool,
    report_db: bool = True,
    async_report_db: bool = False,
    coverage_reports: tuple[Path, ...] = (),
    selection: Selection | None = None,
) -> int:
    from qasight.services.cycle_run import CycleRunOptions, CycleRunService, NoStagesEnabledError
    from qasight.services.test_selection import SelectionError

    service = CycleRunService(
        listener=_ConsoleCycleListener(console=console, ci=ci), console=console
    )
    renderer = (
        CIRenderer(defer_finish=True)
        if ci
        else _pick_renderer(console=console, stream=stream, ci=ci)
    )
    outcome = None
    try:
        outcome = service.run(
            cfg=cfg,
            plan=plan,
            renderer=renderer,
            options=CycleRunOptions(
                persist=persist,
                force=force,
                workers_override=workers_override,
                report_db=report_db,
                async_report_db=async_report_db,
                ci=ci,
                coverage_reports=coverage_reports,
                selection=selection,
            ),
        )
    except (NoStagesEnabledError, SelectionError) as exc:
        _emit_config_error(console=console, exc=exc, ci=ci)
        return int(EngineExitCode.INVALID_INPUT)
    finally:
        expectations = None
        if outcome is not None and outcome.run_id and not outcome.skipped:
            expectations = check_expectations(outcome.run_id, plan.expect)
        if isinstance(renderer, CIRenderer):
            news = None
            if outcome is not None and outcome.run_id and not outcome.skipped:
                news = run_news_dict(outcome.run_id)
            renderer.finish(
                news=news, expectations=expectations.to_dict() if expectations else None
            )
    if not ci and outcome.run_id and not outcome.skipped:
        emit_run_news(console=console, run_id=outcome.run_id)
        if expectations is not None:
            emit_expectations(console=console, report=expectations)
    if outcome.run_id and not outcome.skipped:
        auto_publish(cycle=plan.name, config_path=cfg.source_path)
    return outcome.exit_code


def auto_publish(*, cycle: str, config_path: Path | None) -> None:
    """In CI, publish the run just recorded: PR/MR comment, job summary, annotations, alerts.

    What ``qasight ci publish`` does, so a pipeline needs only ``qasight run`` (or
    ``ingest``). Messages go to stderr, so ``--ci`` stdout stays NDJSON. Off with
    ``TESTO_PUBLISH=0`` (or ``settings: {publish: false}``); never changes the exit code.
    """
    import os
    import sys

    try:
        from qasight.services.ci_publish import PublishOptions, auto_publish_enabled, publish

        env = dict(os.environ)
        if not auto_publish_enabled(env):
            return
        publish(
            cycle=cycle,
            env=env,
            opts=PublishOptions(config_path=config_path),
            echo=lambda line: print(f"qasight publish: {line}", file=sys.stderr),
            skip_published=False,
        )
    except Exception as exc:  # noqa: BLE001 — the run is recorded; publishing is best-effort
        print(f"qasight publish: skipped ({exc})", file=sys.stderr)


def check_expectations(run_id: str, cycle_rules: Expectations) -> ExpectationReport | None:
    """ "Did the right tests run?" for the run just recorded; never fails the run itself."""
    _record_receipt(run_id)
    try:
        from qasight.services import run_expectations

        return run_expectations.check_run(run_id, cycle_rules.merged(run_expectations.requested()))
    except Exception:  # noqa: BLE001 — a check that crashes must not hide the run
        return None


def _record_receipt(run_id: str) -> None:
    """Keep the fingerprint of the code this run measured (``summary --json``'s receipt)."""
    try:
        from qasight.history.read_model import get_run
        from qasight.services.run_receipt import record

        run = get_run(run_id=run_id)
        if run is not None:
            record(run)
    except Exception:  # noqa: BLE001 — a receipt is a bonus, never a failure
        return


def emit_expectations(*, console: Console, report: ExpectationReport) -> None:
    from rich.markup import escape

    from qasight.services.run_expectations import render_lines

    for line in render_lines(report):
        tone = "fail" if line.startswith("  Expectation") else "warn"
        console.print(f"[{tone}]{escape(line)}[/]", highlight=False)


def _news_enabled() -> bool:
    import os

    return os.environ.get("TESTO_RUN_NEWS", "").strip().lower() not in {"0", "false", "no", "off"}


def run_news_dict(run_id: str) -> dict[str, object] | None:
    """The run's news for ``plan_finished``'s ``news`` field, or ``None``."""
    if not _news_enabled():
        return None
    try:
        from qasight.services.run_news import run_news

        news = run_news(run_id)
    except Exception:  # noqa: BLE001 — the summary is a bonus, never a failure
        return None
    return news.to_dict() if news is not None else None


def emit_run_news(*, console: Console, run_id: str) -> None:
    """End a recorded run with what's new in it (new failures, flaky, slower, fixed).

    ``--ci`` puts the same data on ``plan_finished`` as ``news`` instead. Never
    fails the run: the run is already recorded, and its exit code stands.
    ``TESTO_RUN_NEWS=0`` turns it off.
    """
    if not _news_enabled():
        return
    try:
        from qasight.services.run_news import render_lines, run_news

        news = run_news(run_id)
    except Exception:  # noqa: BLE001 — the summary is a bonus, never a failure
        return
    if news is None:
        return
    from rich.markup import escape

    lines = render_lines(news)
    style = "fail" if news.outcome == "failed" else "ok"
    console.print(f"[{style}]{escape(lines[0])}[/]", highlight=False)
    for line in lines[1:-1]:
        tone = "fail" if line.startswith(("  New failure", "  Still failing")) else "warn"
        if line.startswith(("  Fixed", "  Nothing new")):
            tone = "ok"
        if line.startswith("  …"):
            tone = "muted"
        console.print(f"[{tone}]{escape(line)}[/]", highlight=False)
    console.print(f"[muted]{escape(lines[-1])}[/]", highlight=False)


class _ConsoleCycleListener:
    """Renders the service's trigger and archive moments as Rich panels or NDJSON."""

    def __init__(self, *, console: Console, ci: bool) -> None:
        self._console = console
        self._ci = ci

    def trigger_evaluated(self, plan: Plan, result: TriggerResult) -> None:
        _emit_cycle_trigger_event(ci=self._ci, plan=plan, tr=result)
        if result.stimulus:
            _emit_cycle_activating(console=self._console, ci=self._ci, plan=plan, tr=result)
        else:
            _emit_cycle_resting(console=self._console, ci=self._ci, plan=plan)

    def selection_applied(self, plan: Plan, selection: Selection) -> None:
        from qasight.services.test_selection import describe

        if self._ci:
            from qasight.cli.ui.ci_renderer import emit_ndjson

            emit_ndjson(
                {
                    "event": "selection",
                    "source": selection.source,
                    "tests": len(selection.tests),
                    "stages": [s.name for s in plan.stages],
                }
            )
            return
        self._console.print(
            f"[muted]Running {len(selection.tests)} chosen test(s) ({selection.source}):[/]"
        )
        for line in describe(plan):
            self._console.print(f"[muted]  {line}[/]")

    def trigger_bypassed(self, plan: Plan) -> None:
        if not self._ci:
            self._console.print("[muted]Trigger bypassed (--force).[/]")

    def report_archived(self, report_id: UUID | None, *, background: bool) -> None:
        if self._ci:
            return
        if background:
            self._console.print(
                "[dim]Report database archive started in background "
                "(may not complete if the process exits immediately).[/]"
            )
        elif report_id is not None:
            self._console.print(f"[muted]Recorded run[/] [bold]{report_id}[/]")


def _emit_cycle_trigger_event(*, ci: bool, plan: Plan, tr: TriggerResult) -> None:
    if not ci:
        return
    from qasight.cli.ui.ci_renderer import emit_ndjson

    emit_ndjson(
        {
            "event": "cycle_trigger",
            "cycle": plan.name,
            "status": "activated" if tr.stimulus else "resting",
            "reason": tr.reason,
            "matched": list(tr.matched_paths),
            "mode": tr.mode,
        }
    )


def _emit_cycle_resting(*, console: Console, ci: bool, plan: Plan) -> None:
    if ci:
        return
    msg = f"Cycle {plan.name} skipped: No stimulus detected in targeted muscle groups."
    console.print(Panel(msg, title="Resting", border_style="dim"))


def _emit_cycle_activating(*, console: Console, ci: bool, plan: Plan, tr: TriggerResult) -> None:
    if ci:
        return
    hint = tr.matched_paths[0] if tr.matched_paths else ""
    if not hint and plan.trigger is not None and plan.trigger.paths:
        hint = plan.trigger.paths[0]
    body = f"[ok]Stimulus detected[/] in [bold]{hint}[/]. [bold]Activating Cycle:[/] {plan.name}."
    console.print(Panel(body, title="Trigger", border_style="green"))


def _pick_renderer(*, console: Console, stream: bool, ci: bool) -> Renderer:
    if ci:
        return CIRenderer()
    if stream:
        return StreamRenderer(console)
    return BufferedRenderer(console)


def _emit_config_error(*, console: Console, exc: Exception, ci: bool) -> None:
    if ci:
        from qasight.cli.ui.ci_renderer import emit_ndjson

        emit_ndjson({"event": "error", "code": "invalid_input", "message": str(exc)})
    else:
        console.print(f"[fail]error:[/] {exc}")
