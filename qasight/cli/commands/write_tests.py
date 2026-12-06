"""``qasight write-tests`` — write tests for a Python file with a staged pipeline.

``--quality write|review|bug-hunt`` picks how many steps run (more steps, more
tokens, higher quality, less gain per token); ``--plan`` shows the steps
without calling a model; ``--curve`` prints the recorded cost and quality
curve. The model is the one ``qasight ai setup`` set, else the Claude Code CLI
with its own login, so no API key is needed. See
:mod:`qasight.services.test_writing`.
"""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import typer

from qasight.cli.output_mode import wants_json
from qasight.engine.exit_codes import EngineExitCode

# Test writing answers are long (Opus took over 10 minutes on one review); give the model
# much more time than a failure summary.
MIN_TIMEOUT_S = 1800.0


def _fail(message: str, code: EngineExitCode, as_json: bool) -> typer.Exit:
    if as_json:
        typer.echo(json.dumps({"error": message, "exit_code": int(code)}))
    else:
        typer.echo(message, err=True)
    return typer.Exit(int(code))


def split_mix(model: str | None) -> tuple[str | None, str | None]:
    """``haiku+sonnet`` -> (``haiku``, ``sonnet``): the writer, and the hunter of a mix."""
    if not model or "+" not in model:
        return model, None
    writer, _, hunter = model.partition("+")
    return writer.strip() or None, hunter.strip() or None


def _providers(
    provider: str | None, model: str | None, reviewer_model: str | None
) -> tuple[Any, Any, Any]:
    from qasight.services.ai import build_ai_provider
    from qasight.services.ai.cli_settings import PROVIDERS, detect_settings, settings_store
    from qasight.services.ai.integration_settings import AiIntegrationSettings
    from qasight.services.ai.provider_base import AiProviderName

    settings = settings_store().get()
    model, hunter_model = split_mix(model)
    if provider:
        name = provider.strip().lower()
        if name not in PROVIDERS:
            raise typer.BadParameter(f"pick one of {', '.join(PROVIDERS)}", param_hint="--provider")
        if name != settings.provider:
            if name not in ("claude_code", "openai") and not model:
                raise typer.BadParameter("name the model with --model", param_hint="--provider")
            settings = AiIntegrationSettings(
                provider=cast(AiProviderName, name),
                model="" if name == "claude_code" else AiIntegrationSettings().model,
            )
    elif not settings.enabled:
        found = detect_settings()
        if found is None:
            raise RuntimeError(
                "No model to write tests with: install the Claude Code CLI and sign in "
                "(no API key needed), or run `qasight ai setup`."
            )
        settings = found.settings
    settings = replace(
        settings,
        enabled=True,
        model=model if model is not None else settings.model,
        timeout_s=max(settings.timeout_s, MIN_TIMEOUT_S),
        max_output_tokens=16_000,
    )
    writer = build_ai_provider(
        config=settings.to_provider_config(), runtime_api_key=settings.runtime_api_key
    )

    def other(name: str | None) -> Any:
        if not name:
            return None
        return build_ai_provider(
            config=replace(settings, model=name).to_provider_config(),
            runtime_api_key=settings.runtime_api_key,
        )

    return writer, other(reviewer_model), other(hunter_model)


def _level_line(level: dict[str, Any], selected: str | None, indent: str = "  ") -> str:
    mark = "  <- default" if level["name"] == selected else ""
    cost = f"  ${level['cost_usd']:.2f}" if level.get("cost_usd") else ""
    return (
        f"{indent}{level['name']:<16} quality {level['quality']:>5}   tokens {level['tokens']:>7,}"
        f"{cost}   ({level['runs']} run(s)){mark}"
    )


def _best_lines(best: dict[str, Any]) -> list[str]:
    metric = best.get("metric") or "quality"
    noun = "overall score" if metric == "overall" else "quality"

    def price(p: dict[str, Any]) -> str:
        return f"${p['cost_usd']:.2f}" if best["by"] == "cost" else f"{p['tokens']:,} tokens"

    def show(p: dict[str, Any]) -> str:
        return f"{p['model']} {p['level']} ({noun} {p.get(metric)}, {price(p)})"

    lines = [f"Best value: {show(best['cheapest'])} is the cheapest way to the top {noun}."]
    if best.get("dearest"):
        lines.append(f"  The dearest at that {noun}: {show(best['dearest'])}, {best['times']}x.")
    if best.get("cheaper"):
        lines.append(f"  At half the price or less: {show(best['cheaper'])}.")
    return lines


def _curve_text(data: dict[str, Any]) -> str:
    from qasight.services.test_writing.store import predicted

    if not data["runs"]:
        return (
            "No test-writing runs recorded yet. "
            "Run `qasight write-tests FILE --quality raise-bar` to get the curve."
        )
    scope = ", ".join(x for x in (data["target"], data.get("model")) if x)
    lines = [f"Cost and quality curve ({data['runs']} run(s){', ' + scope if scope else ''}):"]
    if data["baseline"] is not None:
        lines.append(f"  existing tests   quality {data['baseline']:>5}   tokens       0")
    for level in data["levels"]:
        lines.append(_level_line(level, data["selected"]))
    if data["fit"]:
        at = [10_000, 50_000, 200_000]
        guesses = ", ".join(f"{t:,} tokens -> {predicted(data['fit'], t)}" for t in at)
        lines.append(f"  fitted curve: {guesses}")
    models = data.get("models") or []
    if len(models) > 1 and not data.get("model"):
        lines.append("Per model (pick one with --model):")
        for curve in models:
            mark = "  <- default" if curve["model"] == data.get("selected_model") else ""
            lines.append(f"  {curve['model']}{mark}")
            lines += [_level_line(level, None, "    ") for level in curve["levels"]]
    best = data.get("best")
    if best and len(models) > 1:
        lines += _best_lines(best)
    picked_model = data.get("selected_model") or "the provider's own"
    lines.append(
        f"Default level: {data['selected']} ({data['selected_from']}); model: {picked_model}."
    )
    return "\n".join(lines)


def _assess_only(
    target: str, test_file: str, fixed: str | None, tests: list[str], python: str | None
) -> dict[str, Any]:
    from qasight.project_root import find_project_root
    from qasight.services.test_writing.assess import Assessor
    from qasight.services.test_writing.context import find_related_tests, load_target
    from qasight.services.test_writing.mutation import (
        make_hard_mutants,
        make_mutants,
        make_unseen_mutants,
        restore_leftover,
    )
    from qasight.services.test_writing.runner import Runner

    root = find_project_root(Path.cwd())
    found = load_target(root, target)
    restore_leftover(found.path)
    out = (root / test_file).resolve()
    if not out.is_file():
        raise ValueError(f"{test_file}: no such file")
    related = (
        [(root / t).resolve() for t in tests] if tests else find_related_tests(found, exclude=out)
    )
    first = make_mutants(found.source, salt=found.rel)
    hard = make_hard_mutants(found.source, salt=found.rel, avoid=[m.source for m in first])
    unseen = make_unseen_mutants(found.source, avoid=[m.source for m in [*first, *hard]])
    fixed_source = None
    if fixed:
        path = Path(fixed) if Path(fixed).is_absolute() else root / fixed
        fixed_source = path.read_text(encoding="utf-8")
    from qasight.services.test_writing import checks

    doubts: list[str] = []
    with Runner(root, python=python) as runner:
        runner.volatile.update({found.path, out})
        run = runner.run([out])
        doubts = sorted({o.name for o in run.failing() if not o.nodeid.startswith("<collect>")})
        doubts += [d.test for d in checks.doubts(out.read_text(encoding="utf-8"))]

        def progress(message: str) -> None:
            print(f"[write-tests] {message}", file=sys.stderr, flush=True)  # noqa: T201

        result = Assessor(
            target_path=found.path,
            target_source=found.source,
            test_file=out,
            related=related,
            runner=runner,
            progress=progress,
        ).assess(
            held=[m for m in first if m.held_out],
            hard_held=[m for m in hard if m.held_out],
            unseen=unseen,
            fixed_source=fixed_source,
            doubts=sorted(set(doubts)),
        )
    return {"target": found.rel, "tests": test_file, **result.to_dict()}


def _assessment_text(data: dict[str, Any]) -> str:
    from qasight.services.test_writing.assess import TITLES, WEIGHTS

    lines = [
        f"Overall {data['overall']} for {data.get('tests') or 'the tests'} ({data['target']}):"
    ]
    for key, weight in WEIGHTS.items():
        value = data["components"].get(key)
        shown = "not measured" if value is None else f"{value:>5}"
        lines.append(f"  {TITLES[key]:<31} {shown}   (weight {weight})")
    details = data.get("details") or {}
    code = details.get("code") or {}
    for check, failed in (code.get("issues") or {}).items():
        lines.append(f"  test code, {check.replace('_', ' ')}: {', '.join(failed[:6])}")
    for name, lost in ((details.get("refactor") or {}).get("broke") or {}).items():
        lines.append(f"  breaks when {name}: {', '.join(lost[:6])}")
    locked = (details.get("lock_in") or {}).get("locked_in")
    if locked:
        lines.append(f"  cements the real bug: {', '.join(locked[:6])}")
    return "\n".join(lines)


def _run_engine(
    engine: str,
    target: str,
    *,
    model: str,
    python: str | None,
    assess: bool,
    record: bool,
    probe: bool = False,
    properties: bool = False,
) -> dict[str, Any]:
    """Write tests with another engine, score them like ours, keep the record."""
    import uuid
    from datetime import UTC, datetime

    from qasight.project_root import find_project_root
    from qasight.services.test_writing import engines, store
    from qasight.services.test_writing.kept import fingerprints
    from qasight.services.test_writing.runner import Runner
    from qasight.services.test_writing.score_version import stamp

    root = find_project_root(Path.cwd())
    interpreter = python or sys.executable
    if engine == "claude-code":
        ran = engines.claude_code(
            root, target, python=interpreter, model=model, probe=probe, properties=properties
        )
    elif engine == "hypothesis":
        ran = engines.hypothesis(root, target, python=interpreter)
    elif engine == "coverup":
        ran = engines.coverup(root, target, model=model)
    else:
        ran = engines.pynguin(root, target)
    files = [str(p.relative_to(root)) for p in ran.tests]
    data: dict[str, Any] = {
        "id": f"tw_{uuid.uuid4().hex[:12]}",
        "created_at": datetime.now(tz=UTC).isoformat(timespec="seconds"),
        "engine": engine,
        "target": target,
        "out": files[0] if files else None,
        "tests_files": files,
        "level": engine,
        "model": f"{engine}:{ran.model}",
        "tokens": {"total": ran.tokens},
        "cost_usd": ran.cost_usd,
        "duration_s": ran.seconds,
        "points": [],
        "error": ran.error,
        "notes": [f"{k}: {v}" for k, v in ran.info.items() if v is not None],
        "failing_on_current": ran.info.get("failing_on_current"),
        "written": {},
        "source": "cli",
        **stamp(),
    }
    if ran.tests:
        written: dict[str, str] = {}
        for path in ran.tests:
            written.update(fingerprints(path.read_text(encoding="utf-8")))
        data["written"] = written
        if assess:
            from qasight.services.test_writing.bench.evaluate import assess_tests

            with Runner(root, python=interpreter) as runner:
                found = assess_tests(root, root / target, ran.tests[0], runner)
            data["assessment"] = found
            data["overall"] = found.get("overall")
    if record and ran.tests:
        try:
            store.save(data)
        except Exception as exc:  # noqa: BLE001 - the tests are written either way
            data["notes"].append(f"not recorded: {exc}")
    data["next"] = f"qasight run -- pytest {' '.join(files)}" if files else None
    return data


def _engine_text(data: dict[str, Any]) -> str:
    if data.get("error"):
        return f"{data['engine']}: {data['error']}"
    lines = [
        f"{data['engine']} wrote {', '.join(data['tests_files'])} ({len(data['written'])} tests)"
    ]
    cost = f", ${data['cost_usd']:.2f} at API prices" if data.get("cost_usd") else ""
    lines.append(f"  {data['tokens']['total']:,} tokens{cost}, {data['duration_s']} s")
    if data.get("overall") is not None:
        lines.append(f"  overall {data['overall']} (QASight's score, a guide)")
    failing = data.get("failing_on_current") or {}
    if failing:
        lines.append(
            f"  taken out, {len(failing)} failed on the current code (a bug, or input the code "
            "rejects by design):"
        )
        lines += [f"    {name}: {why}" for name, why in list(failing.items())[:10]]
    lines.append("Compare engines on real bugs: qasight test-bench run bugsinpy --solver ENGINE")
    return "\n".join(lines)


def _engines_text(data: dict[str, Any]) -> str:
    lines = ["Test-writing engines (--engine):"]
    for e in data["engines"]:
        mark = "*" if e["id"] == data["selected"] else " "
        state = "ready" if e["ready"] else f"not ready: {e['not_ready_reason']}"
        lines.append(f" {mark} {e['id']:<12} {e['name']}: {e['tagline']} ({state})")
    lines.append(f"Default engine: {data['selected']} ({data['selected_from']}).")
    lines.append(f"Probe: {'on' if data['probe'] else 'off'} ({data['probe_from']}).")
    lines.append(
        f"Change the default with {data['env_var']}=ENGINE, {data['probe_env_var']}=1, "
        "or in Settings > Test writing."
    )
    return "\n".join(lines)


def _result_text(result: dict[str, Any]) -> str:
    lines: list[str] = []
    score = result["score"]
    lines.append(
        f"Wrote {result['out']} ({score['tests']} tests, {score['passing']} passing) for "
        f"{result['target']}, level {result['level']}."
    )
    if result["quality"] is not None:
        base = result["baseline"]
        since = f", up from {base} with the existing tests" if base is not None else ""
        lines.append(
            f"Quality {result['quality']}: the tests catch {score['caught']} of {score['mutants']} "
            f"planted bugs{since}."
        )
    if result.get("quality_hard") is not None:
        lines.append(
            f"Harder bar {result['quality_hard']}: {score.get('hard_caught')} of "
            f"{score.get('hard_mutants')} harder planted bugs caught."
        )
    for entry in result.get("bar") or []:
        lines.append(
            f"  round {entry['round']} (bar {entry['bar']}, {entry['left']} of {entry['pool']} "
            f"guide bugs left): {entry['did']}"
        )
    if result.get("equivalent"):
        lines.append(
            f"Left out of the score: {len(result['equivalent'])} planted change(s) that change no "
            f"result (score without this check: {result.get('quality_raw')}):"
        )
        lines += [f"  {e['change'].lstrip('- ')}: {e['reason']}" for e in result["equivalent"]]
    if result.get("assessment"):
        lines.append(_assessment_text({**result["assessment"], "target": result["target"],
                                       "tests": result["out"]}))  # fmt: skip
    cost = f" (about ${result['cost_usd']:.2f} at API prices)" if result.get("cost_usd") else ""
    lines.append(f"Tokens {result['tokens']['total']:,} in {result['calls']} model call(s){cost}.")
    by_model = result.get("by_model") or {}
    if len(by_model) > 1:
        parts = [
            f"{name} {usage['tokens']:,} tokens"
            + (f" ${usage['cost_usd']:.2f}" if usage.get("cost_usd") else "")
            for name, usage in by_model.items()
        ]
        lines.append("By model: " + ", ".join(parts) + ".")
    curve = [
        f"{p['after']} {p['quality']} @ {p['tokens']:,}"
        for p in result["points"]
        if p["quality"] is not None
    ]
    if len(curve) > 1:
        lines.append("Curve: " + " -> ".join(curve))
    if result["doubts"]:
        lines.append("Doubts (tests that may show a real bug; read these):")
        lines += [f"  {d['test']}: {d['reason']}" for d in result["doubts"]]
    for note in result.get("notes") or []:
        lines.append(f"Note: {note}")
    if result.get("error"):
        lines.append(f"Stopped early: {result['error']}")
    lines.append(f"Next: qasight run -- pytest {result['out']}")
    return "\n".join(lines)


def write_tests(  # noqa: PLR0913 - one option per pipeline knob
    target: str = typer.Argument(None, help="The Python file to write tests for."),
    quality: str = typer.Option(
        None,
        "--quality",
        "-q",
        help="write, review, bug-hunt or raise-bar (default: the level picked on the curve, "
        "else review). "
        "The first names quick, balanced and max still work.",
    ),
    steps: str = typer.Option(
        None, "--steps", help="Comma-separated step ids to run instead of a level (see --plan)."
    ),
    spec: Path = typer.Option(
        None,
        "--spec",
        help="A spec, ticket or docs file the tests should follow.",
        exists=True,
        dir_okay=False,
    ),
    out: str = typer.Option(
        None, "--out", help="Test file to write (default: tests/test_<name>_qasight.py)."
    ),
    force: bool = typer.Option(False, "--force", help="Replace the test file if it exists."),
    tests: list[str] = typer.Option(
        None,
        "--tests",
        help="Existing test files to score with (default: those importing the file).",
    ),
    provider: str = typer.Option(
        None, "--provider", help="Override the provider (claude_code needs no key)."
    ),
    model: str = typer.Option(
        None,
        "--model",
        help="Model that writes the tests, e.g. haiku, sonnet, opus, or a mix such as "
        "haiku+sonnet (Haiku writes, Sonnet reviews and hunts for bugs). Default: the one "
        "picked on the curve, else the provider's. With --curve: only that model's runs.",
    ),
    reviewer_model: str = typer.Option(
        None,
        "--reviewer-model",
        help="A different model for the reviewer step (default: the same one).",
    ),
    python: str = typer.Option(
        None, "--python", help="Interpreter that runs the tests (default: this one)."
    ),
    max_mutants: int = typer.Option(
        60, "--max-mutants", min=0, help="Planted bugs, half kept for the score."
    ),
    park_doubts: bool = typer.Option(
        False,
        "--park-doubts",
        help="Mark doubted tests xfail(strict) so the suite is green (default: leave them red).",
    ),
    measure_steps: bool = typer.Option(
        False, "--measure-steps", help="Score after every step, not only each level."
    ),
    plan: bool = typer.Option(
        False, "--plan", help="Show the steps the level runs; no model call."
    ),
    curve: bool = typer.Option(False, "--curve", help="Print the recorded cost and quality curve."),
    import_file: Path = typer.Option(
        None,
        "--import",
        help="With --curve: add runs from a JSON-lines file first.",
        exists=True,
        dir_okay=False,
    ),
    rounds: int = typer.Option(
        4, "--rounds", min=1, max=20, help="raise-bar: rounds of the loop at most."
    ),
    no_stop_early: bool = typer.Option(
        False,
        "--no-stop-early",
        help="Run every planted-bug step even when no planted bug is left to catch.",
    ),
    fixed: str = typer.Option(
        None,
        "--fixed",
        help="The code's fixed version, when the file carries a known real bug: scores whether "
        "the tests cement it and how many doubts are real.",
    ),
    assess_file: str = typer.Option(
        None,
        "--assess",
        help="Score an existing test file for FILE on every part of the overall score; no model.",
    ),
    no_assess: bool = typer.Option(
        False,
        "--no-assess",
        help="Skip the whole-suite assessment (refactors, unseen bugs, FIRST, test code).",
    ),
    probe: bool = typer.Option(
        None,
        "--probe/--no-probe",
        help="Add the probe step (any engine): odd values, two options at once, near-miss "
        "negatives, machine constants, pytest.raises with match=. Default: "
        "QASIGHT_WRITE_TESTS_PROBE, else the probe switch in Settings > Test writing, else off.",
    ),
    properties: bool = typer.Option(
        False,
        "--properties",
        help="claude-code: a pass where Claude writes Hypothesis property tests from the "
        "ghostwriter's skeleton (needs hypothesis[cli] in the project's Python).",
    ),
    drafts: int = typer.Option(
        1,
        "--drafts",
        min=1,
        max=8,
        help="Drafts the write step asks for and merges without a model (Testuary's first phase).",
    ),
    engine: str = typer.Option(
        None,
        "--engine",
        help="claude-code (default), qasight, coverup, pynguin or hypothesis. Default: "
        "QASIGHT_WRITE_TESTS_ENGINE, else qasight when --quality or --steps is given, else the "
        "engine picked in Settings > Test writing, else claude-code.",
    ),
    list_engines: bool = typer.Option(
        False,
        "--engines",
        help="List the engines, whether each can run here, and the engine and probe a run "
        "would use (and why); no model call.",
    ),
    no_judge: bool = typer.Option(
        False,
        "--no-judge",
        help="Don't ask the model which uncaught planted bugs change nothing (one call).",
    ),
    no_record: bool = typer.Option(False, "--no-record", help="Don't keep this run for the curve."),
    json_out: bool = typer.Option(False, "--json", help="Machine-readable output."),
) -> None:
    """Write tests for a Python file with a staged pipeline; pick a level on the cost and quality curve.

    Exit codes: 0 written; 1 written, and some tests fail because the code may be
    wrong (listed as doubts); 2 bad input or no model; 3 the model failed part-way
    (what was written so far is kept and reported).
    """
    from qasight.services.test_writing import engines as engines_mod
    from qasight.services.test_writing import levels as levels_mod
    from qasight.services.test_writing import store

    probe, _probe_from = engines_mod.resolve_probe(probe)
    as_json = wants_json(json_out)

    if list_engines:
        data = engines_mod.describe()
        typer.echo(json.dumps(data, indent=2) if as_json else _engines_text(data))
        return

    if curve or import_file:
        if import_file:
            saved, problems = store.import_records(store.read_jsonl(import_file))
            if not as_json:
                typer.echo(f"Imported {saved} run(s) from {import_file}.", err=True)
                for problem in problems[:10]:
                    typer.echo(f"  skipped {problem}", err=True)
        data = store.curve(target=target, model=model)
        typer.echo(json.dumps(data, indent=2) if as_json else _curve_text(data))
        return

    if assess_file:
        if not target:
            raise _fail(
                "Name the code the tests are for: qasight write-tests --assess TESTS FILE",
                EngineExitCode.INVALID_INPUT,
                as_json,
            )
        try:
            data = _assess_only(target, assess_file, fixed, tests or [], python)
        except (ValueError, OSError) as exc:
            raise _fail(str(exc), EngineExitCode.INVALID_INPUT, as_json) from None
        typer.echo(json.dumps(data, indent=2) if as_json else _assessment_text(data))
        return

    pipeline_asked = quality is not None or steps is not None or drafts > 1 or rounds != 4
    if quality is None and steps is None:
        quality, _where = store.default_level()
    try:
        level, chosen = levels_mod.resolve_steps(quality, steps)
    except levels_mod.LevelError as exc:
        raise _fail(str(exc), EngineExitCode.INVALID_INPUT, as_json) from None
    if probe:
        chosen = levels_mod.with_probe(chosen)

    if plan:
        data = {
            "level": level,
            "steps": [levels_mod.STEPS_BY_ID[s].__dict__ for s in chosen],
            "levels": levels_mod.describe_levels(),
        }
        if as_json:
            typer.echo(json.dumps(data, indent=2))
        else:
            typer.echo(f"Level {level} runs {len(chosen)} steps:")
            for step in chosen:
                info = levels_mod.STEPS_BY_ID[step]
                typer.echo(f"  {step:<13} {info.what}")
        return

    if not target:
        raise _fail(
            "Name the Python file to write tests for: qasight write-tests src/app/cart.py",
            EngineExitCode.INVALID_INPUT,
            as_json,
        )

    from qasight.project_root import find_project_root

    try:
        chosen_engine = engines_mod.resolve(engine, pipeline_asked=pipeline_asked)
    except engines_mod.EngineError as exc:
        raise _fail(str(exc), EngineExitCode.INVALID_INPUT, as_json) from None
    if properties and chosen_engine != "claude-code":
        raise _fail(
            "--properties works with the claude-code engine (--engine hypothesis needs no model)",
            EngineExitCode.INVALID_INPUT,
            as_json,
        )
    if chosen_engine != "qasight":
        data = _run_engine(
            chosen_engine,
            target,
            model=(split_mix(model)[0] or "") if model else "",
            python=python,
            assess=not no_assess,
            record=not no_record,
            probe=probe,
            properties=properties,
        )
        typer.echo(json.dumps(data, indent=2) if as_json else _engine_text(data))
        if data.get("error"):
            raise typer.Exit(int(EngineExitCode.INFRA_FAILURE))
        return

    from qasight.services.ai.provider_base import AiProviderError
    from qasight.services.test_writing.context import TargetError
    from qasight.services.test_writing.pipeline import Options, Pipeline, PipelineError
    from qasight.services.test_writing.runner import Runner

    if model is None and provider is None:
        model, _where = store.default_model()
    try:
        writer, reviewer, hunter = _providers(provider, model, reviewer_model)
    except (RuntimeError, ValueError, AiProviderError) as exc:
        raise _fail(str(exc), EngineExitCode.INVALID_INPUT, as_json) from None

    root = find_project_root(Path.cwd())
    options = Options(
        target=target,
        root=root,
        level=level,
        steps=chosen,
        spec_text=spec.read_text(encoding="utf-8") if spec else None,
        out=out,
        force=force,
        max_mutants=max_mutants,
        park_doubts=park_doubts,
        measure_steps=measure_steps,
        tests=tuple(tests or ()),
        judge=not no_judge,
        rounds=rounds,
        stop_early=not no_stop_early,
        assess=not no_assess,
        fixed=fixed,
        drafts=drafts,
    )

    def progress(message: str) -> None:
        print(f"[write-tests] {message}", file=sys.stderr, flush=True)  # noqa: T201

    with Runner(root, python=python) as runner:
        pipeline = Pipeline(
            options,
            writer=writer,
            reviewer=reviewer,
            hunter=hunter,
            runner=runner,
            progress=progress,
        )
        try:
            result = pipeline.run().to_dict()
        except (TargetError, PipelineError) as exc:
            raise _fail(str(exc), EngineExitCode.INVALID_INPUT, as_json) from None

    if not no_record and result["points"]:
        try:
            store.save(result)
        except Exception as exc:  # noqa: BLE001 - the tests are written either way
            result.setdefault("notes", []).append(f"not recorded for the curve: {exc}")
    result["next"] = f"qasight run -- pytest {result['out']}"
    typer.echo(json.dumps(result, indent=2) if as_json else _result_text(result))
    if result.get("error"):
        raise typer.Exit(int(EngineExitCode.INFRA_FAILURE))
    if result["doubts"] and not park_doubts:
        raise typer.Exit(int(EngineExitCode.DOMAIN_FAILURE))
