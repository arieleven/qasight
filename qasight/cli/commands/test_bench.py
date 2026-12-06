"""``qasight test-bench`` — score test writing on outside benchmarks, not our own.

Real bugs from real projects (BugsInPy), scored the Defects4J way (tests are
written on the fixed code and must fail on the buggy code), with the standard
tools (mutmut, coverage.py), through Inspect AI, on a frozen held-out set
whose looks are counted. See :mod:`qasight.services.test_writing.bench`.
"""

from __future__ import annotations

import json
import os
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import typer

from qasight.cli.output_mode import wants_json
from qasight.engine.exit_codes import EngineExitCode

app = typer.Typer(
    help="Score test writing on outside benchmarks (BugsInPy real bugs, mutmut, coverage), "
    "through Inspect AI, on a frozen held-out set.",
    no_args_is_help=True,
)

CACHE_ENV = "QASIGHT_BENCH_CACHE"


def _cache() -> Path:
    return Path(os.environ.get(CACHE_ENV) or Path.home() / ".cache" / "qasight" / "bench")


def _suite(name: str, *, all_projects: bool = False) -> Any:
    from qasight.services.test_writing.bench.bugsinpy import DEFAULT_PROJECTS, BugsInPySuite
    from qasight.services.test_writing.bench.local import ShopSuite

    if name == "shop":
        return ShopSuite()
    if name == "bugsinpy":
        return BugsInPySuite(_cache(), projects=None if all_projects else DEFAULT_PROJECTS)
    raise typer.BadParameter("pick shop or bugsinpy", param_hint="SUITE")


def _fail(
    message: str, as_json: bool, code: EngineExitCode = EngineExitCode.INVALID_INPUT
) -> typer.Exit:
    if as_json:
        typer.echo(json.dumps({"error": message, "exit_code": int(code)}))
    else:
        typer.echo(message, err=True)
    return typer.Exit(int(code))


def _progress(message: str) -> None:
    print(f"[test-bench] {message}", file=sys.stderr, flush=True)  # noqa: T201


def _validated_path(suite: str) -> Path:
    return _cache() / f"{suite}-validated.json"


def _validated(suite: str) -> dict[str, Any]:
    """Checked tasks: the list shipped with the package, then this machine's own checks."""
    from qasight.services.test_writing.bench import splits

    found: dict[str, Any] = {}
    for path in (splits.checked_path(suite), _validated_path(suite)):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        found.update(data.get("tasks", data) if isinstance(data, dict) else {})
    return found


def _own_validated(suite: str) -> dict[str, Any]:
    try:
        return dict(json.loads(_validated_path(suite).read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}


@app.command("suites")
def suites(json_out: bool = typer.Option(False, "--json", help="Machine-readable output.")) -> None:
    """List the suites and what each one measures."""
    from qasight.services.test_writing.bench.bugsinpy import BugsInPySuite
    from qasight.services.test_writing.bench.local import ShopSuite

    rows = [
        {"name": ShopSuite.name, "title": ShopSuite.title, "needs": "nothing"},
        {"name": BugsInPySuite.name, "title": BugsInPySuite.title, "needs": "git, Docker"},
    ]
    if wants_json(json_out):
        typer.echo(json.dumps(rows, indent=2))
        return
    for row in rows:
        typer.echo(f"{row['name']:<10} {row['title']} (needs {row['needs']})")


def _spread(tasks: list[Any], limit: int) -> list[Any]:
    """At most *limit* tasks, one project at a time in turn, so a sample isn't one project."""
    if not limit or len(tasks) <= limit:
        return list(tasks)
    by_group: dict[str, list[Any]] = {}
    for task in tasks:
        by_group.setdefault(str(getattr(task, "group", "")), []).append(task)
    picked: list[Any] = []
    queues = list(by_group.values())
    while len(picked) < limit:
        for queue in queues:
            if queue and len(picked) < limit:
                picked.append(queue.pop(0))
    return picked


@app.command("check")
def check(
    suite_name: str = typer.Argument(..., metavar="SUITE"),
    ids: list[str] = typer.Option(None, "--id", help="Only these task ids (repeat)."),
    limit: int = typer.Option(
        0, "--limit", help="At most this many tasks, taken in turn from each project (0: all)."
    ),
    split_name: str = typer.Option(
        "tune", "--split", help="tune, holdout, reserve or all: which side of the frozen split."
    ),
    all_projects: bool = typer.Option(
        False, "--all", help="BugsInPy: keep the heavy projects too."
    ),
    jobs: int = typer.Option(1, "--jobs", "-j", min=1, help="Tasks checked at once."),
    prune_images: bool = typer.Option(
        False,
        "--prune-images",
        help="Remove each task's environment image after its check (saves disk; runs rebuild).",
    ),
    json_out: bool = typer.Option(False, "--json", help="Machine-readable output."),
) -> None:
    """Check tasks with the developers' own tests and no model: pass on fixed, fail on buggy.

    Tasks that pass join the validated list that ``run`` uses. Exit 0 when at least one
    task checks out, 1 when none does.
    """
    from qasight.services.test_writing.bench import splits
    from qasight.services.test_writing.bench.evaluate import gold_check
    from qasight.services.test_writing.bench.tasks import by_id

    as_json = wants_json(json_out)
    suite = _suite(suite_name, all_projects=all_projects)
    tasks = list(by_id(suite, ids or None))
    if split_name != "all" and not ids:
        try:
            side_ids = set(splits.load(suite.name).ids(split_name))
        except splits.SplitError as exc:
            raise _fail(str(exc), as_json) from None
        tasks = [t for t in tasks if t.id in side_ids]
    validated = _own_validated(suite.name)
    path = _validated_path(suite.name)
    path.parent.mkdir(parents=True, exist_ok=True)
    lock = threading.Lock()
    results: list[dict[str, Any]] = []

    def one(task: Any) -> None:
        _progress(f"checking {task.id}")
        try:
            with suite.prepare(task) as ws, ws.runner() as runner:
                found = gold_check(ws, runner)
        except Exception as exc:  # noqa: BLE001 - report and go on to the next task
            found = {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]}
        found["id"] = task.id
        with lock:
            results.append(found)
            validated[task.id] = {
                "ok": bool(found.get("ok")),
                "at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
                "why": found.get("error") or found.get("note"),
            }
            # Saved after every task, so a long run that stops keeps what it found.
            path.write_text(json.dumps(validated, indent=2, sort_keys=True), encoding="utf-8")
        _progress(f"{task.id}: {'ok' if found.get('ok') else 'FAIL'}")
        if prune_images and hasattr(suite, "drop_image"):
            suite.drop_image(task)

    picked = _spread(tasks, limit)
    if jobs <= 1:
        for task in picked:
            one(task)
    else:
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            list(pool.map(one, picked))
    order = {t.id: i for i, t in enumerate(picked)}
    results.sort(key=lambda r: order.get(r["id"], 0))
    ok = sum(1 for r in results if r.get("ok"))
    if as_json:
        typer.echo(json.dumps({"checked": len(results), "ok": ok, "results": results}, indent=2))
    else:
        for r in results:
            mark = "ok  " if r.get("ok") else "FAIL"
            typer.echo(f"{mark} {r['id']}  {r.get('error') or r.get('note') or ''}".rstrip())
        typer.echo(f"{ok} of {len(results)} tasks check out; saved to {path}")
    if not ok:
        raise typer.Exit(int(EngineExitCode.DOMAIN_FAILURE))


@app.command("split")
def split(
    suite_name: str = typer.Argument(..., metavar="SUITE"),
    freeze: bool = typer.Option(False, "--freeze", help="Draw and save the split (once)."),
    folder: Path = typer.Option(
        None, "--dir", help="Where manifests live (default: in the package)."
    ),
    all_projects: bool = typer.Option(
        False, "--all", help="BugsInPy: keep the heavy projects too."
    ),
    stratified: bool = typer.Option(
        False,
        "--stratified",
        help="With --freeze: split only checked tasks; whole held-out projects plus a capped "
        "share of every other project, the rest of that share in a reserve.",
    ),
    holdout_projects: list[str] = typer.Option(
        None, "--holdout-project", help="With --stratified: a project held out whole (repeat)."
    ),
    keep_tune: list[str] = typer.Option(
        None, "--keep-tune", help="With --stratified: a task already tuned on stays in tune."
    ),
    cap: int = typer.Option(
        20, "--cap", min=1, help="With --stratified: most held-out tasks from one project."
    ),
    replace: bool = typer.Option(
        False, "--replace", help="With --freeze: redraw a frozen split (say why in the PR)."
    ),
    json_out: bool = typer.Option(False, "--json", help="Machine-readable output."),
) -> None:
    """Show the frozen tune and held-out sets, or freeze them once (whole projects per side)."""
    from qasight.services.test_writing.bench import splits

    as_json = wants_json(json_out)
    suite = _suite(suite_name, all_projects=all_projects)
    validated = _validated(suite.name)
    ok = {k for k, v in validated.items() if v.get("ok")}
    try:
        if freeze:
            groups = {t.id: t.group for t in suite.tasks()}
            if stratified:
                made = splits.make_stratified(
                    suite.name,
                    groups,
                    ok,
                    holdout_groups=holdout_projects or (),
                    pinned_tune=keep_tune or (),
                    why_excluded={
                        k: str(v.get("why") or "") for k, v in validated.items() if k in groups
                    },
                    cap=cap,
                )
            else:
                made = splits.make(suite.name, groups)
            splits.save(made, folder, replace=replace)
        found = splits.load(suite.name, folder)
    except splits.SplitError as exc:
        raise _fail(str(exc), as_json) from None
    data = {
        "suite": found.suite,
        "method": found.method,
        "tune": len(found.tune),
        "holdout": len(found.holdout),
        "reserve": len(found.reserve),
        "excluded": len(found.excluded),
        "tune_validated": len(ok & set(found.tune)),
        "holdout_validated": len(ok & set(found.holdout)),
        "groups": found.groups,
        "digest": found.digest,
    }
    if as_json:
        typer.echo(json.dumps(data, indent=2))
        return
    typer.echo(
        f"{found.suite}: tune {data['tune']} tasks ({data['tune_validated']} checked), "
        f"held-out {data['holdout']} ({data['holdout_validated']} checked)"
        + (f", reserve {data['reserve']}" if found.reserve else "")
        + (f", not split {data['excluded']}" if found.excluded else "")
    )
    for side in (*splits.SPLITS, "mixed"):
        groups = sorted(g for g, s in found.groups.items() if s == side)
        typer.echo(f"  {side}: {', '.join(groups)}")


@app.command("run")
def run(  # noqa: PLR0913 - one option per knob
    suite_name: str = typer.Argument(..., metavar="SUITE"),
    split_name: str = typer.Option("tune", "--split", help="tune (default) or holdout."),
    solver: str = typer.Option(
        "qasight",
        "--solver",
        help="qasight, claude-code, coverup, pynguin, hypothesis, gold, or saved (rescore --from).",
    ),
    saved: Path = typer.Option(
        None, "--from", help="saved: a results folder whose kept tests are scored again."
    ),
    quality: str = typer.Option("review", "--quality", help="Pipeline level (qasight solver)."),
    model: str = typer.Option(None, "--model", help="haiku, sonnet, opus or writer+hunter."),
    provider: str = typer.Option(None, "--provider", help="AI provider (default: as set up)."),
    ids: list[str] = typer.Option(None, "--id", help="Only these task ids (must be in the split)."),
    limit: int = typer.Option(0, "--limit", help="At most this many tasks (0: all)."),
    epochs: int = typer.Option(1, "--epochs", help="Repeats per task (error bars over runs)."),
    unchecked: bool = typer.Option(
        False, "--unchecked", help="Also run tasks that never passed `check` (not for reporting)."
    ),
    extra_look: bool = typer.Option(
        False, "--extra-look", help="Score the held-out set past its look limit (reported)."
    ),
    no_mutation: bool = typer.Option(False, "--no-mutation", help="Skip mutmut (faster)."),
    no_assess: bool = typer.Option(False, "--no-assess", help="Skip our own overall score."),
    pynguin: str = typer.Option("pynguin", "--pynguin", help="Pynguin executable."),
    pynguin_mode: str = typer.Option(
        "auto",
        "--pynguin-mode",
        help="Docker tasks: auto, image (the task's own Python) or side (a Python 3.10 image).",
    ),
    pynguin_seconds: int = typer.Option(
        60, "--pynguin-seconds", min=5, help="Pynguin's search time per task."
    ),
    coverup: str = typer.Option("coverup", "--coverup", help="CoverUp executable."),
    drafts: int = typer.Option(
        1, "--drafts", min=1, max=8, help="qasight: drafts merged at write."
    ),
    probe: bool = typer.Option(
        False, "--probe", help="qasight and claude-code: add the probe step (label +probe)."
    ),
    properties: bool = typer.Option(
        False,
        "--properties",
        help="claude-code: add a pass where Claude writes Hypothesis property tests "
        "(label +properties).",
    ),
    out: Path = typer.Option(Path("bench-results"), "--out", help="Results folder."),
    json_out: bool = typer.Option(False, "--json", help="Machine-readable output."),
) -> None:
    """Write and score tests on a frozen split through Inspect AI; prints the report.

    The headline is the share of real faults detected (with a 95% interval);
    mutmut and coverage follow; our overall score is shown as a guide only.
    Exit 2 on bad input, 0 otherwise.
    """
    from qasight.services.test_writing.bench import inspect_task, report, splits
    from qasight.services.test_writing.bench.solve import SOLVERS, SolveOptions
    from qasight.services.test_writing.score_version import stamp

    as_json = wants_json(json_out)
    if solver not in SOLVERS:
        raise _fail(f"pick a solver: {', '.join(SOLVERS)}", as_json)
    if pynguin_mode not in ("auto", "image", "side"):
        raise _fail("--pynguin-mode must be auto, image or side", as_json)
    if properties and solver != "claude-code":
        raise _fail("--properties works with --solver claude-code", as_json)
    suite = _suite(suite_name)
    try:
        frozen = splits.load(suite.name)
        side_ids = frozen.ids(split_name)
    except splits.SplitError as exc:
        raise _fail(str(exc), as_json) from None
    if ids:
        outside = [i for i in ids if i not in side_ids]
        if outside:
            raise _fail(f"not in the {split_name} split: {', '.join(outside)}", as_json)
        side_ids = list(ids)
    validated = {k for k, v in _validated(suite.name).items() if v.get("ok")}
    tasks = [t for t in suite.tasks() if t.id in side_ids and (unchecked or t.id in validated)]
    rows_saved = None
    if solver == "saved":
        from qasight.services.test_writing.bench.solve import saved_rows

        if saved is None or not saved.is_dir():
            raise _fail("--solver saved needs --from RESULTS_FOLDER", as_json)
        try:
            rows_saved = saved_rows(saved)
        except ValueError as exc:
            raise _fail(str(exc), as_json) from None
        tasks = [t for t in tasks if t.id in rows_saved]
    tasks = _spread(tasks, limit)
    if not tasks:
        raise _fail(
            f"no checked tasks in the {split_name} split: run qasight test-bench check {suite.name}",
            as_json,
        )
    version = stamp()["score_version"]
    looks_before = 0
    if split_name == "holdout":
        try:
            looks_before = splits.check_look(_cache(), suite.name, version, extra=extra_look)
        except splits.SplitError as exc:
            raise _fail(str(exc), as_json) from None

    providers = None
    label = solver
    if solver == "qasight":
        from qasight.cli.commands.write_tests import _providers
        from qasight.services.test_writing import levels as levels_mod
        from qasight.services.test_writing import store

        if model is None and provider is None:
            model, _where = store.default_model()
        try:
            level, steps = levels_mod.resolve_steps(quality, None)
            providers = _providers(provider, model, None)
        except Exception as exc:  # noqa: BLE001 - bad level or no model
            raise _fail(str(exc), as_json) from None
        label = model or "default"
    else:
        level, steps = quality, ()
        label = model or ""

    stamp_now = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%S")
    run_dir = out / f"{suite.name}-{split_name}-{solver}-{stamp_now}"
    run_dir.mkdir(parents=True, exist_ok=True)
    opts = SolveOptions(
        solver=solver,
        level=level,
        steps=tuple(steps),
        providers=providers,
        model_label=label,
        pynguin=pynguin,
        pynguin_mode=pynguin_mode,
        pynguin_seconds=pynguin_seconds,
        coverup=coverup,
        drafts=drafts,
        probe=probe,
        properties=properties,
        agent_model=label if solver in ("claude-code", "coverup") else "",
        mutation=not no_mutation,
        assess=not no_assess,
        keep_tests=run_dir / "tests",
        saved=saved,
        saved_rows=rows_saved,
        progress=_progress,
    )
    try:
        rows = inspect_task.run(
            suite, tasks, opts, split=split_name, log_dir=run_dir / "inspect", epochs=epochs
        )
    except ImportError:
        raise _fail("Inspect AI isn't installed: pip install 'qasight[bench]'", as_json) from None
    with (run_dir / "rows.jsonl").open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, sort_keys=True) + "\n")
    looks_now = None
    if split_name == "holdout":
        looks_now = splits.record_look(
            _cache(),
            {
                "suite": suite.name,
                "score_version": version,
                "solver": (f"{solver}:{label}" if label else solver)
                + ("+probe" if probe else "")
                + ("+properties" if properties else ""),
                "level": level,
                "tasks": len(tasks),
                "dir": str(run_dir),
            },
        )
    summary = report.summarize(rows)
    data = {
        "suite": suite.name,
        "split": split_name,
        "score_version": version,
        "holdout_looks_before": looks_before if split_name == "holdout" else None,
        "holdout_looks_now": looks_now,
        "unchecked_included": unchecked,
        "results": str(run_dir),
        **summary,
    }
    (run_dir / "summary.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    if as_json:
        typer.echo(json.dumps(data, indent=2))
        return
    title = f"{suite.name} {split_name} ({len(tasks)} tasks, score {version})"
    if split_name == "holdout":
        title += f", held-out look {looks_now} (limit {splits.MAX_LOOKS})"
    typer.echo(report.text(summary, title=title))
    typer.echo(f"Results: {run_dir}  (inspect view --log-dir {run_dir / 'inspect'})")


@app.command("report")
def report_cmd(
    path: Path = typer.Argument(..., help="A results folder or rows.jsonl."),
    json_out: bool = typer.Option(False, "--json", help="Machine-readable output."),
) -> None:
    """Summarize saved results: detection with 95% intervals, metrics, paired comparisons."""
    from qasight.services.test_writing.bench import report

    target = path / "rows.jsonl" if (path / "rows.jsonl").is_file() else path
    rows = report.read_rows(target)
    if not rows and path.is_dir():
        rows = [r for f in sorted(path.rglob("rows.jsonl")) for r in report.read_rows(f)]
    summary = report.summarize(rows)
    if wants_json(json_out):
        typer.echo(json.dumps(summary, indent=2))
        return
    typer.echo(report.text(summary, title=f"{len(rows)} task runs"))


@app.command("kept")
def kept_cmd(
    json_out: bool = typer.Option(False, "--json", help="Machine-readable output."),
) -> None:
    """How many tests write-tests wrote are still in the repo (kept, edited, removed)."""
    from qasight.project_root import find_project_root
    from qasight.services.test_writing import kept, store

    data = kept.check(store.load(), find_project_root(Path.cwd()))
    if wants_json(json_out):
        typer.echo(json.dumps(data, indent=2))
        return
    if not data["runs"]:
        typer.echo("No write-tests runs with a record of their tests yet.")
        return
    typer.echo(
        f"Kept {data['kept']} of {data['written']} tests in {data['committed_runs']} committed "
        f"run(s) = {data['kept_pct']}% ({data['runs'] - data['committed_runs']} run(s) not in git)"
    )
    for model, row in data["by_model"].items():
        typer.echo(f"  {model}: {row['kept']}/{row['written']} = {row['kept_pct']}%")
