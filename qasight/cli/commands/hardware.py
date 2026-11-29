"""``qasight hardware``, ``qasight matrix`` and ``qasight perf``: results split by what they ran on.

All three read the same dimensions (run environment, a stage's leased key, a test's
own ``node``/``hardware``/``env.*`` properties; ``qasight/services/dimensions.py``)
and take the same ``--where KEY=VALUE`` filter. ``--json`` prints the report for
scripts and coding agents; ``--fail-on-suspect``, ``--fail-on-missing`` and
``--fail-on-regression`` exit 1 for CI gates.
"""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import typer

from qasight.engine.exit_codes import EngineExitCode

_WHERE_HELP = (
    "Only results that ran here, KEY=VALUE (repeatable; values split on commas, * globs): "
    "--where hardware=gen4 --where node=node-0*."
)


def _where(pairs: list[str] | None) -> dict[str, tuple[str, ...]]:
    from qasight.cli.ui.console import default_console
    from qasight.services.dimensions import InvalidWhere, parse_where

    try:
        return parse_where(pairs or [])
    except InvalidWhere as exc:
        default_console().print(f"[fail]--where:[/] {exc}")
        raise typer.Exit(code=int(EngineExitCode.INVALID_INPUT)) from exc


def _num(value: float) -> str:
    """``195,411`` or ``0.8686``: thousands get commas, small numbers four digits."""
    return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:.4g}"


def _pct(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}%"


def hardware(
    by: str | None = typer.Option(
        None,
        "--by",
        help="Dimension to split by: hardware, node, cluster, site, protocol... "
        "(default: hardware, else the first machine-like key the results carry).",
    ),
    cycle: str | None = typer.Option(
        None, "--cycle", help="Only this cycle's runs (default: every cycle)."
    ),
    window: int = typer.Option(50, "--window", min=1, help="Recent runs per cycle to look at."),
    where: list[str] | None = typer.Option(None, "--where", help=_WHERE_HELP),
    as_json: bool = typer.Option(False, "--json", help="Print the report as JSON."),
    fail_on_suspect: bool = typer.Option(
        False, "--fail-on-suspect", help="Exit 1 when any value is suspect (for CI gates)."
    ),
) -> None:
    """Pass rate, flaky tests and suspect machines per hardware, node or any other dimension."""
    from rich.markup import escape
    from rich.table import Table

    from qasight.cli.output_mode import wants_json
    from qasight.cli.ui.console import default_console
    from qasight.services.hardware_health import hardware_report

    report = hardware_report(key=by, cycle=cycle, window=window, where=_where(where))
    suspects = [v for v in report.values if v.suspect]
    exit_code = int(EngineExitCode.DOMAIN_FAILURE) if (fail_on_suspect and suspects) else 0
    if wants_json(as_json):
        payload = asdict(report)
        for item, value in zip(payload["values"], report.values, strict=True):
            item["pass_rate"] = value.pass_rate
        for item, point in zip(payload["curve"], report.curve, strict=True):
            item["pass_rate"] = point.pass_rate
        typer.echo(json.dumps(payload, indent=2))
        raise typer.Exit(code=exit_code)

    console = default_console()
    if not report.key:
        console.print(
            "[warn]No hardware or environment recorded on these results.[/] Record it with "
            "--env hardware=gen4 on qasight run / ingest, a test property such as "
            "record_property('node', 'node-07'), or TESTO_SITE for the site."
        )
        raise typer.Exit(code=int(EngineExitCode.INVALID_INPUT))
    scope = f"cycle {report.cycle}" if report.cycle else "every cycle"
    console.print(
        f"[muted]{report.results_analyzed} results in {report.runs_analyzed} runs of {scope}, "
        f"split by[/] [bold]{escape(report.key)}[/]"
        + (f" [muted](where {escape(report.where)})[/]" if report.where else "")
        + (
            f"  [muted]other keys: {', '.join(k for k in report.keys if k != report.key)}[/]"
            if len(report.keys) > 1
            else ""
        )
    )
    table = Table(title_justify="left")
    table.add_column(report.key.capitalize())
    table.add_column("Pass rate", justify="right")
    table.add_column("Failed", justify="right")
    table.add_column("Flaky", justify="right")
    table.add_column("Runs", justify="right")
    table.add_column("Tests", justify="right")
    table.add_column("Verdict")
    for v in report.values:
        verdict = f"[fail]suspect[/]: {escape(v.suspect_reason)}" if v.suspect else ""
        table.add_row(
            escape(v.value),
            _pct(v.pass_rate),
            str(v.failed),
            str(v.flaky),
            str(v.runs),
            str(v.tests),
            verdict,
        )
    console.print(table)
    if report.only_here:
        only = Table(
            title=f"Fails only on one {report.key} ({len(report.only_here)}): "
            "hardware-specific, not flaky",
            title_justify="left",
        )
        only.add_column("Test")
        only.add_column(report.key.capitalize())
        only.add_column("Failed there", justify="right")
        only.add_column("Passed elsewhere", justify="right")
        only.add_column("Last error", style="muted")
        for o in report.only_here[:20]:
            only.add_row(
                escape(o.name),
                escape(o.value),
                f"{o.failed_here}/{o.ran_here}",
                f"{o.passed_elsewhere}/{o.ran_elsewhere}",
                escape(o.message[:80]),
            )
        console.print(only)
    if report.untagged:
        console.print(f"[muted]{report.untagged} results have no {report.key}.[/]")
    raise typer.Exit(code=exit_code)


def matrix(
    rows: str = typer.Option(
        "release", "--rows", help="Rows: release, branch, commit, cycle or a dimension key."
    ),
    cols: str = typer.Option(
        "hardware",
        "--cols",
        help="Columns: a dimension key (hardware, protocol, site...) or "
        "release, branch, commit, cycle.",
    ),
    cycle: str | None = typer.Option(
        None, "--cycle", help="Only this cycle's runs (default: every cycle)."
    ),
    window: int = typer.Option(50, "--window", min=1, help="Recent runs per cycle to look at."),
    where: list[str] | None = typer.Option(None, "--where", help=_WHERE_HELP),
    expect: list[str] | None = typer.Option(
        None,
        "--expect",
        help="Column values every row must have (repeatable or comma-separated): "
        "--expect gen3,gen4,gen5. A row without one shows it as missing.",
    ),
    as_json: bool = typer.Option(False, "--json", help="Print the matrix as JSON."),
    fail_on_missing: bool = typer.Option(
        False, "--fail-on-missing", help="Exit 1 when the newest row has a missing cell."
    ),
) -> None:
    """Pass rate per release x hardware (or any two dimensions), with the cells never run."""
    from rich.table import Table

    from qasight.cli.output_mode import wants_json
    from qasight.cli.ui.console import default_console
    from qasight.services.matrix import build_matrix, cell_payload

    report = build_matrix(
        rows=rows, cols=cols, cycle=cycle, window=window, where=_where(where), expect=expect or ()
    )
    newest = report.rows[0] if report.rows else None
    newest_missing = [c for c in report.cells if c.row == newest and c.state == "missing"]
    exit_code = int(EngineExitCode.DOMAIN_FAILURE) if (fail_on_missing and newest_missing) else 0
    if wants_json(as_json):
        payload = asdict(report)
        payload["cells"] = [cell_payload(c) for c in report.cells]
        typer.echo(json.dumps(payload, indent=2))
        raise typer.Exit(code=exit_code)

    console = default_console()
    if not report.rows:
        console.print(
            f"[warn]No results carry both {report.rows_by!r} and {report.cols_by!r}.[/] "
            f"Keys seen: {', '.join(report.keys) or 'none'}."
        )
        raise typer.Exit(code=int(EngineExitCode.INVALID_INPUT))
    table = Table(
        title=f"{report.rows_by} x {report.cols_by}: {report.failing} failing, "
        f"{report.missing} missing",
        title_justify="left",
    )
    table.add_column(report.rows_by.capitalize())
    for col in report.cols:
        table.add_column(col, justify="center")
    by_cell = {(c.row, c.col): c for c in report.cells}
    for row in report.rows:
        shown = []
        for col in report.cols:
            c = by_cell[(row, col)]
            if c.state == "missing":
                shown.append("[warn]missing[/]")
            elif c.state == "failed":
                shown.append(f"[fail]{_pct(c.pass_rate)}[/] ({c.failed} failed)")
            else:
                shown.append(f"[ok]{_pct(c.pass_rate)}[/]")
        table.add_row(row, *shown)
    console.print(table)
    raise typer.Exit(code=exit_code)


def perf(
    cycle: str | None = typer.Option(
        None,
        "--cycle",
        help="Cycle whose numbers to check (default: the only cycle in qasight.yaml, else the "
        "newest recorded run's).",
    ),
    run: str | None = typer.Option(
        None,
        "--run",
        help="Run to judge (default: the cycle's latest; with a release, its "
        "latest number on each environment).",
    ),
    window: int = typer.Option(30, "--window", min=1, help="Earlier runs to build baselines from."),
    threshold: float = typer.Option(
        10.0, "--threshold", min=0.0, help="Percent worse than the baseline that counts as slower."
    ),
    where: list[str] | None = typer.Option(None, "--where", help=_WHERE_HELP),
    show_all: bool = typer.Option(False, "--all", help="List unchanged numbers too."),
    as_json: bool = typer.Option(False, "--json", help="Print the report as JSON."),
    fail_on_regression: bool = typer.Option(
        False, "--fail-on-regression", help="Exit 1 when any number got worse (for CI gates)."
    ),
    config: Path | None = typer.Option(
        None, "--config", help="qasight.yaml (default: auto-discover)."
    ),
) -> None:
    """Throughput, IOPS and latency per test against earlier releases on the same hardware."""
    from rich.markup import escape
    from rich.table import Table

    from qasight.cli.cycle_pick import require_cycle
    from qasight.cli.output_mode import wants_json
    from qasight.cli.ui.console import default_console
    from qasight.services.perf_metrics import perf_report

    report = perf_report(
        cycle=require_cycle(cycle, config=config),
        run_id=run,
        window=window,
        threshold_pct=threshold,
        where=_where(where),
    )
    exit_code = (
        int(EngineExitCode.DOMAIN_FAILURE) if (fail_on_regression and report.regressions) else 0
    )
    if wants_json(as_json):
        payload = asdict(report)
        payload["regressions"] = report.regressions
        payload["improvements"] = report.improvements
        typer.echo(json.dumps(payload, indent=2))
        raise typer.Exit(code=exit_code)

    console = default_console()
    if not report.items:
        console.print(
            f"[warn]No performance numbers in cycle {report.cycle!r}.[/] A test reports one with "
            "a metric.<name> property (pytest: record_property('metric.read_bw', '1830 MB/s')), "
            "or ingest a fio JSON report (fio --output-format=json)."
        )
        raise typer.Exit(code=int(EngineExitCode.INVALID_INPUT))
    console.print(
        f"[muted]{len(report.items)} numbers in[/] [bold]{escape(report.cycle)}[/]"
        + (f" [muted]release[/] [bold]{escape(report.release)}[/]" if report.release else "")
        + f"[muted]: {report.regressions} slower, {report.improvements} faster "
        f"(over {report.threshold_pct:g}% and the usual spread)[/]"
    )
    shown = [i for i in report.items if show_all or i.verdict not in ("ok",)]
    if not shown:
        console.print("[ok]No number moved past the threshold.[/]")
        raise typer.Exit(code=exit_code)
    table = Table(title_justify="left")
    table.add_column("Test")
    table.add_column("Metric")
    table.add_column("Where", style="muted")
    table.add_column("Now", justify="right")
    table.add_column("Baseline", justify="right")
    table.add_column("Change", justify="right")
    table.add_column("Verdict")
    style = {"regressed": "fail", "improved": "ok", "changed": "warn"}
    for i in shown:
        change = "-" if i.change_pct is None else f"{i.change_pct:+.1f}%"
        base = "-" if i.baseline is None else _num(i.baseline)
        mark = style.get(i.verdict)
        verdict = f"[{mark}]{i.verdict}[/]" if mark else i.verdict
        table.add_row(
            escape(i.name),
            escape(i.metric),
            escape(i.environment),
            f"{_num(i.value)} {i.unit}".strip(),
            base,
            change,
            verdict,
        )
    console.print(table)
    raise typer.Exit(code=exit_code)
