"""Test-writing engines: existing tools first, plugged in like Code quality's scanners.

QASight doesn't need its own test writer to be the best one. It runs the
tools that exist, scores every one of them the same way (``qasight
test-bench``: real bugs caught, mutmut, coverage) and lets the user pick.

``claude-code`` (default)
    Plain Claude Code as an agent, on the user's own login (no API key): told
    to write tests for the file, run them and stop when they pass. It scores
    87.8% (Opus 5.5) on SWT-bench Verified.
``qasight``
    QASight's staged pipeline (levels, model mixes, planted bugs): one engine
    among the others.
``coverup``
    CoverUp (plasma-umass/coverup, Apache 2.0), coverage-guided LLM test
    generation. It calls the Anthropic or OpenAI API itself, so it needs
    ``ANTHROPIC_API_KEY`` or ``OPENAI_API_KEY``; it is never run on the plan
    login. Needs Python 3.10+ in the project.
``pynguin``
    Pynguin (se2p/pynguin), search-based generation with no model at all.
    Needs Python 3.10+ and imports the module, so it runs in an isolated
    environment.
``hypothesis``
    Hypothesis' ghostwriter (HypothesisWorks/hypothesis, MPL-2.0): a property
    test per public function, no model. ``claude-code --properties`` adds a pass
    where Claude writes the properties and Hypothesis searches the inputs
    (:mod:`.properties`).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Final

ENGINE_ENV: Final[str] = "QASIGHT_WRITE_TESTS_ENGINE"
# The old product name, and where ``settings: {write_tests: {engine}}`` in qasight.yaml lands.
ENGINE_ENVS: Final[tuple[str, ...]] = (ENGINE_ENV, "TESTO_WRITE_TESTS_ENGINE")
DEFAULT_ENGINE: Final[str] = "claude-code"


@dataclass(frozen=True)
class Engine:
    id: str
    name: str
    tagline: str
    needs: str
    uses_model: bool
    license: str
    url: str


ENGINES: Final[tuple[Engine, ...]] = (
    Engine(
        "claude-code",
        "Claude Code",
        "The Claude Code agent writes the tests and runs them until they pass.",
        "the Claude Code CLI, logged in (no API key)",
        True,
        "Anthropic",
        "https://code.claude.com",
    ),
    Engine(
        "qasight",
        "QASight pipeline",
        "Staged steps you pick on the cost and quality curve: review, planted bugs, raise the bar.",
        "a model: Claude Code login or the provider from qasight ai setup",
        True,
        "MIT",
        "https://github.com/arieleven/qasight",
    ),
    Engine(
        "coverup",
        "CoverUp",
        "Asks the model for tests line by line where coverage is missing.",
        "pip install coverup, and ANTHROPIC_API_KEY or OPENAI_API_KEY",
        True,
        "Apache-2.0",
        "https://github.com/plasma-umass/coverup",
    ),
    Engine(
        "pynguin",
        "Pynguin",
        "Search-based generation with no model: random calls, kept when they add coverage.",
        "pip install pynguin (Python 3.10+); run it isolated, it imports your code",
        False,
        "MIT",
        "https://github.com/se2p/pynguin",
    ),
    Engine(
        "hypothesis",
        "Hypothesis ghostwriter",
        "Property tests with no model: Hypothesis searches odd inputs and option combinations.",
        "pip install 'hypothesis[cli]' in the project's Python; it imports your code",
        False,
        "MPL-2.0",
        "https://hypothesis.readthedocs.io/en/latest/ghostwriter.html",
    ),
)
ENGINES_BY_ID: Final[dict[str, Engine]] = {e.id: e for e in ENGINES}


class EngineError(ValueError):
    """Unknown engine, or one that can't run here."""


PROBE_ENV: Final[str] = "QASIGHT_WRITE_TESTS_PROBE"
PROBE_ENVS: Final[tuple[str, ...]] = (PROBE_ENV, "TESTO_WRITE_TESTS_PROBE")
_TRUE: Final[frozenset[str]] = frozenset({"1", "true", "yes", "on"})
_FALSE: Final[frozenset[str]] = frozenset({"0", "false", "no", "off"})
PICKED_IN_UI: Final[str] = "the engine picked in Settings > Test writing"


def _saved_settings() -> Any:
    try:
        from qasight.services.ai.cli_settings import settings_store

        return settings_store().get()
    except Exception:  # noqa: BLE001 - a broken settings file never stops a run
        return None


def resolve_source(
    engine: str | None,
    env: dict[str, str] | None = None,
    *,
    pipeline_asked: bool = False,
    saved: str | None = None,
) -> tuple[str, str]:
    """``(engine, where it came from)``.

    ``--engine`` > ``QASIGHT_WRITE_TESTS_ENGINE`` (or ``settings: {write_tests: {engine}}``
    in qasight.yaml) > a pipeline-only option such as ``--quality`` (picks ``qasight``) >
    the engine picked in the UI > ``claude-code``.
    *saved* stands in for the UI's saved engine; ``None`` reads the settings file.
    """
    source = os.environ if env is None else env
    if saved is None:
        settings = _saved_settings()
        saved = getattr(settings, "test_writing_engine", "") if settings is not None else ""
    env_name = next((n for n in ENGINE_ENVS if (source.get(n) or "").strip()), ENGINE_ENV)
    for value, where in (
        (engine, "--engine"),
        (source.get(env_name), env_name),
        ("qasight" if pipeline_asked else None, "a pipeline option (--quality, --steps, ...)"),
        (saved, PICKED_IN_UI),
    ):
        name = (value or "").strip().lower()
        if name:
            if name not in ENGINES_BY_ID:
                raise EngineError(
                    f"pick an engine: {', '.join(ENGINES_BY_ID)} (got {name!r} from {where})"
                )
            return name, where
    return DEFAULT_ENGINE, "default"


def resolve(
    engine: str | None,
    env: dict[str, str] | None = None,
    *,
    pipeline_asked: bool = False,
    saved: str | None = None,
) -> str:
    """The engine to run; see :func:`resolve_source` for the order."""
    return resolve_source(engine, env, pipeline_asked=pipeline_asked, saved=saved)[0]


def resolve_probe(
    probe: bool | None, env: dict[str, str] | None = None, *, saved: bool | None = None
) -> tuple[bool, str]:
    """``(probe on, where it came from)``: ``--probe/--no-probe`` > ``QASIGHT_WRITE_TESTS_PROBE``
    > the probe switch in the UI > off."""
    if probe is not None:
        return probe, "--probe" if probe else "--no-probe"
    source = os.environ if env is None else env
    for name in PROBE_ENVS:
        value = (source.get(name) or "").strip().lower()
        if value in _TRUE:
            return True, name
        if value in _FALSE:
            return False, name
    if saved is None:
        settings = _saved_settings()
        saved = (
            bool(getattr(settings, "test_writing_probe", False)) if settings is not None else False
        )
    if saved:
        return True, "the probe switch in Settings > Test writing"
    return False, "default"


def readiness(engine_id: str, env: dict[str, str] | None = None) -> tuple[bool, str]:
    """``(ready, why not)`` for running *engine_id* on this machine; a quick check, no run.

    The API runs it where the UI's server runs, which is the machine ``qasight
    write-tests`` usually runs on too.
    """
    source = os.environ if env is None else env
    if engine_id == "claude-code":
        from qasight.services.ai.providers.claude_code_provider import resolve_claude_cli

        if resolve_claude_cli():
            return True, ""
        return False, "Claude Code CLI not found (npm install -g @anthropic-ai/claude-code)"
    if engine_id == "coverup":
        if not shutil.which("coverup"):
            return False, "coverup is not installed (pip install coverup)"
        if not (source.get("ANTHROPIC_API_KEY") or source.get("OPENAI_API_KEY")):
            return (
                False,
                "CoverUp calls the model API itself: set ANTHROPIC_API_KEY or OPENAI_API_KEY",
            )
        return True, ""
    if engine_id == "pynguin":
        if shutil.which("pynguin"):
            return True, ""
        return False, "pynguin is not installed (pip install pynguin, Python 3.10+)"
    if engine_id == "hypothesis":
        import importlib.util

        if importlib.util.find_spec("hypothesis") and importlib.util.find_spec("black"):
            return True, ""
        return False, "Hypothesis' ghostwriter is not installed (pip install 'hypothesis[cli]')"
    if engine_id == "qasight":
        return True, ""
    return False, f"unknown engine {engine_id!r}"


def command_line(engine: str, probe: bool) -> str:
    """The ``qasight write-tests`` line that runs *engine* (and the probe) explicitly."""
    return f"qasight write-tests src/your_module.py --engine {engine}" + (
        " --probe" if probe else ""
    )


def describe(settings: Any = None, env: dict[str, str] | None = None) -> dict[str, Any]:
    """Every engine with its readiness, the engine and probe ``write-tests`` would use, and why.

    *settings* is the saved AI settings (``None`` reads the settings file). Shared by
    ``qasight write-tests --engines`` and ``GET /api/v1/ai/test-writing/engine``.
    """
    if settings is None:
        settings = _saved_settings()
    saved = (getattr(settings, "test_writing_engine", "") or "").strip().lower()
    saved_probe = bool(getattr(settings, "test_writing_probe", False))
    try:
        selected, selected_from = resolve_source(None, env, saved=saved)
    except EngineError:
        selected, selected_from = (
            DEFAULT_ENGINE,
            "default (the saved or environment engine is unknown)",
        )
    probe, probe_from = resolve_probe(None, env, saved=saved_probe)
    rows = []
    for e in ENGINES:
        ready, why = readiness(e.id, env)
        rows.append(e.__dict__ | {"ready": ready, "not_ready_reason": why or None})
    return {
        "engines": rows,
        "selected": selected,
        "selected_from": selected_from,
        "saved": saved or None,
        "probe": probe,
        "probe_from": probe_from,
        "command": command_line(selected, probe),
        "env_var": ENGINE_ENV,
        "probe_env_var": PROBE_ENV,
        # The environment (or qasight.yaml) decides, so a pick in the UI changes nothing.
        "engine_overridden": selected_from in ENGINE_ENVS,
        "probe_overridden": probe_from in PROBE_ENVS,
        "yaml": f"settings:\n  write_tests: {{engine: {selected}, probe: {str(probe).lower()}}}",
    }


@dataclass
class EngineRun:
    engine: str
    tests: list[Path] = field(default_factory=list)
    tokens: int = 0
    cost_usd: float | None = None
    seconds: float = 0.0
    model: str = ""
    error: str | None = None
    info: dict[str, Any] = field(default_factory=dict)


AGENT_PROMPT = """Write pytest tests for `{target}` in this project.

Put them in `{out}`. Test the behaviour its docstrings, comments and callers describe.
Run them with `{python} -m pytest {out} -q` and fix the tests until they pass on the current
code. Don't change any file except `{out}`. When the tests pass, stop.
"""


PROBE_PROMPT = """Now a probe pass on `{out}`, the tests you wrote for `{target}`.

{brief}

Add the missing tests to `{out}` and run `{python} -m pytest {out} -q` until every test passes
on the current code. Don't change any file except `{out}`. When the tests pass, stop.
"""


PROPERTIES_PROMPT = """Now a property pass on `{out}`, the tests you wrote for `{target}`.

Add Hypothesis property tests to `{out}` (`from hypothesis import assume, given, strategies as st`).

- Each property states what must hold for every input the docstrings, comments and callers
  allow: a round trip, an invariant (length, order, type, range, what is kept or dropped),
  idempotence, agreement with a simpler way to compute the same thing, or how the output must
  change when the input changes. Not only "it does not crash".
- Strategies must reach the odd values: empty, one item, punctuation and unicode inside words
  (`+`, `'`, `-`, `/`), separators, None, 0, negatives, huge numbers, generators with no len().
- Draw the options together in one test (`st.booleans()`, `st.none() | ...`,
  `st.sampled_from(...)`), so combinations are tried, not one option at a time.
- Narrow a strategy or use `assume()` for inputs the code rejects by design; never wrap the call
  in a bare try/except.
{skeleton}
Keep the tests already in the file. Run `{python} -m pytest {out} -q` until every test passes on
the current code. A property that fails although the code's own docs promise it may be a real
bug: take it out of the file and name it in your last message. Don't change any file except
`{out}`. When the tests pass, stop.
"""

SKELETON_INTRO = """
Hypothesis' ghostwriter suggests these starting points (only "does not crash" checks and the
round trips it spotted). Give them real assertions and wider strategies:

```python
{code}
```
"""


def properties_brief(
    root: Path, target: str, *, python: str, install: bool
) -> tuple[str | None, str | None]:
    """(the skeleton part of the properties prompt, None), or (None, why it can't run)."""
    from . import properties

    missing = properties.ensure(python, root, install=install)
    if missing:
        return None, missing
    code, _why = properties.ghostwrite(python, root, target)
    return (SKELETON_INTRO.format(code=code.strip()) if code else ""), None


def _agent(
    exe: str, root: Path, prompt: str, *, python: str, model: str, max_turns: int, timeout_s: float
) -> tuple[subprocess.CompletedProcess[str] | None, dict[str, Any], str | None]:
    command = [
        exe,
        "--print",
        "--output-format",
        "json",
        "--tools",
        "Read,Write,Edit,Glob,Grep,Bash",
        "--allowedTools",
        f"Read,Write,Edit,Glob,Grep,Bash({python} -m pytest:*)",
        "--strict-mcp-config",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--max-turns",
        str(max_turns),
    ]
    if model and model.lower() != "default":
        command += ["--model", model]
    try:
        done = subprocess.run(  # nosec: B603 - fixed argv, shell=False
            command,
            input=prompt,
            cwd=root,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return None, {}, f"Claude Code did not finish: {exc}"
    try:
        payload = json.loads(done.stdout or "{}")
    except ValueError:
        payload = {}
    return done, payload if isinstance(payload, dict) else {}, None


def _add_usage(run: EngineRun, payload: dict[str, Any]) -> None:
    found = payload.get("usage")
    usage: dict[str, Any] = found if isinstance(found, dict) else {}
    run.tokens += sum(
        int(usage.get(k) or 0)
        for k in ("input_tokens", "output_tokens", "cache_creation_input_tokens")
    )
    cost = payload.get("total_cost_usd")
    if isinstance(cost, int | float):
        run.cost_usd = (run.cost_usd or 0.0) + float(cost)


def claude_code(
    root: Path,
    target: str,
    *,
    python: str,
    out: str | None = None,
    model: str = "",
    max_turns: int = 40,
    timeout_s: float = 3600.0,
    probe: bool = False,
    properties: bool = False,
    install: bool = False,
) -> EngineRun:
    """Plain Claude Code with file tools, and Bash only for the project's own pytest.

    With *probe*, a second call hands it the probe brief (:mod:`.probe`): the odd values,
    option pairs, near-miss negatives and machine constants writers skip. With
    *properties*, another call has it add Hypothesis property tests (:mod:`.properties`);
    *install* lets that pass install Hypothesis into a throwaway environment.
    """
    from qasight.services.ai.providers.claude_code_provider import resolve_claude_cli

    run = EngineRun("claude-code", model=model or "default")
    exe = resolve_claude_cli()
    if exe is None:
        run.error = "Claude Code CLI not found (npm install -g @anthropic-ai/claude-code)"
        return run
    out_rel = out or f"tests/test_{Path(target).stem}_claude_code.py"
    (root / out_rel).parent.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()

    def ask(prompt: str) -> tuple[Any, dict[str, Any], str | None]:
        return _agent(
            exe, root, prompt, python=python, model=model, max_turns=max_turns, timeout_s=timeout_s
        )

    done, payload, error = ask(AGENT_PROMPT.format(target=target, out=out_rel, python=python))
    if error:
        run.error = error
        return run
    _add_usage(run, payload)
    run.info = {"turns": payload.get("num_turns"), "stop": payload.get("subtype")}
    path = root / out_rel
    if probe and path.is_file():
        from . import probe as probe_mod

        brief = probe_mod.brief_text(probe_mod.analyze((root / target).read_text(encoding="utf-8")))
        weak = probe_mod.weak_raises(path) or []
        if weak:
            brief += "\n\nThese pytest.raises calls accept any error of that type; add match=:\n"
            brief += "\n".join(f"line {w['line']}: {w['message']}" for w in weak)
        if brief.strip():
            _done, payload2, error2 = ask(
                PROBE_PROMPT.format(target=target, out=out_rel, python=python, brief=brief)
            )
            _add_usage(run, payload2)
            run.info["probe"] = error2 or payload2.get("subtype") or "done"
        else:
            run.info["probe"] = "nothing to probe"
    if properties and path.is_file():
        skeleton, missing = properties_brief(root, target, python=python, install=install)
        if missing:
            run.info["properties"] = missing
        else:
            _done, payload3, error3 = ask(
                PROPERTIES_PROMPT.format(
                    target=target, out=out_rel, python=python, skeleton=skeleton or ""
                )
            )
            _add_usage(run, payload3)
            run.info["properties"] = error3 or payload3.get("subtype") or "done"
            last = payload3.get("result")
            if isinstance(last, str) and last.strip():
                run.info["properties_note"] = last.strip()[-600:]
            if path.is_file():
                from . import properties as properties_mod

                text = path.read_text(encoding="utf-8")
                pinned = properties_mod.pin(text)
                if pinned != text:
                    path.write_text(pinned, encoding="utf-8")
    run.seconds = round(time.monotonic() - started, 1)
    if path.is_file():
        run.tests = [path]
    else:
        tail = (done.stderr or done.stdout)[-300:] if done is not None else ""
        run.error = "Claude Code wrote no test file: " + tail
    return run


def coverup(
    root: Path, target: str, *, exe: str = "coverup", model: str = "", timeout_s: float = 3600.0
) -> EngineRun:
    """CoverUp on one file; only with an API key of its own."""
    run = EngineRun("coverup", model=model or "default")
    if not (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("OPENAI_API_KEY")):
        run.error = "CoverUp calls the model API itself: set ANTHROPIC_API_KEY or OPENAI_API_KEY"
        return run
    tests_dir = root / "tests"
    tests_dir.mkdir(exist_ok=True)
    before = set(tests_dir.glob("test_coverup_*.py"))
    command = [
        shutil.which(exe) or exe,
        "--package-dir",
        str((root / target).parent),
        "--tests-dir",
        str(tests_dir),
        "--no-checkpoint",
    ]
    if model:
        command += ["--model", model]
    if os.environ.get("ANTHROPIC_API_KEY") and not os.environ.get("OPENAI_API_KEY"):
        command += ["--prompt", "claude"]
    command.append(str(root / target))
    started = time.monotonic()
    try:
        done = subprocess.run(  # nosec: B603 - fixed argv, shell=False
            command,
            cwd=root,
            env=dict(os.environ, PYTHONPATH=str(root)),
            capture_output=True,
            text=True,
            timeout=timeout_s,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        run.error = f"CoverUp did not finish: {exc}"
        return run
    run.seconds = round(time.monotonic() - started, 1)
    run.tests = sorted(set(tests_dir.glob("test_coverup_*.py")) - before)
    if not run.tests:
        run.error = "CoverUp wrote no tests: " + (done.stdout + done.stderr)[-300:]
    return run


def python_version(python: str) -> tuple[int, int] | None:
    """The (major, minor) of *python*, a container's wrapper included; None if it won't run."""
    try:
        done = subprocess.run(  # nosec: B603 - fixed argv, shell=False
            [python, "-c", "import sys; print('%d %d' % sys.version_info[:2])"],
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        major, minor = done.stdout.split()[:2]
        return int(major), int(minor)
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def pynguin(
    root: Path,
    target: str,
    *,
    exe: str = "pynguin",
    seconds: int = 60,
    project_python: str | None = None,
) -> EngineRun:
    """Pynguin on one module; the test file lands in tests/.

    Pynguin imports the module into its own interpreter, which must be 3.10+, so a
    project on an older Python (all of BugsInPy) can't be generated for at all: that is
    reported as the engine not applying, not as a crash.
    """
    run = EngineRun("pynguin", model="none")
    if project_python:
        version = python_version(project_python)
        if version is not None and version < (3, 10):
            run.error = (
                f"not applicable: Pynguin needs the project on Python 3.10+, "
                f"this one runs {version[0]}.{version[1]}"
            )
            run.info["not_applicable"] = True
            return run
    out_dir = root.parent / f"pynguin-out-{Path(target).stem}"
    module = target.removesuffix(".py").replace("/", ".").removesuffix(".__init__")
    env = dict(os.environ, PYNGUIN_DANGER_AWARE="1", PYTHONPATH=str(root))
    started = time.monotonic()
    try:
        done = subprocess.run(  # nosec: B603 - fixed argv, shell=False
            [
                shutil.which(exe) or exe,
                "--project-path",
                str(root),
                "--module-name",
                module,
                "--output-path",
                str(out_dir),
                "--maximum-search-time",
                str(seconds),
            ],
            cwd=root,
            env=env,
            capture_output=True,
            text=True,
            timeout=seconds * 4 + 120,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        run.error = f"Pynguin did not run: {exc}"
        return run
    run.seconds = round(time.monotonic() - started, 1)
    produced = sorted(out_dir.glob("test_*.py"))
    if not produced:
        run.error = "Pynguin wrote no tests: " + (done.stdout + done.stderr)[-300:]
        return run
    dest = root / "tests" / f"test_{Path(target).stem}_pynguin.py"
    dest.parent.mkdir(exist_ok=True)
    shutil.copy2(produced[0], dest)
    run.tests = [dest]
    return run


def hypothesis(
    root: Path,
    target: str,
    *,
    python: str,
    out: str | None = None,
    install: bool = False,
    runner: Any = None,
    pytest_args: tuple[str, ...] = (),
) -> EngineRun:
    """Hypothesis' ghostwriter on one module, pinned, minus tests that fail on this code.

    The failing ones are listed in ``info["failing_on_current"]``: each crashed on some
    input, which is either a bug or an input the code rejects by design.
    """
    from . import properties
    from .runner import Runner

    run = EngineRun("hypothesis", model="none")
    started = time.monotonic()
    missing = properties.ensure(python, root, install=install)
    if missing:
        run.error = missing
        return run
    code, why = properties.ghostwrite(python, root, target)
    if code is None:
        run.error = why
        return run
    path = root / (out or f"tests/test_{Path(target).stem}_hypothesis.py")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(properties.pin(code), encoding="utf-8")
    own = runner is None
    active = runner or Runner(root, python=python, extra_args=pytest_args)
    try:
        passed, failing = properties.keep_passing(active, path)
    finally:
        if own:
            active.close()
    run.seconds = round(time.monotonic() - started, 1)
    run.info["failing_on_current"] = failing or None
    if passed == 0:
        run.error = "no ghostwritten test passes on the current code" + (
            f" ({len(failing)} failed)" if failing else ""
        )
        path.unlink(missing_ok=True)
        return run
    run.tests = [path]
    return run
