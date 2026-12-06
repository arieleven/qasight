"""Pynguin for a task that runs in its own Docker image.

Pynguin imports the module under test into its own interpreter and works on its
bytecode, so it must run on a Python the project runs on. Every PyPI release
says which (``requires_python``):

* 0.18 and later need 3.10+;
* 0.1 to 0.17 need 3.8+ (0.17.0, 2022-02, is the last);
* no release runs on 3.6 or 3.7.

So each task gets one of two modes:

``image``
    Pynguin in a venv inside the task's own image (``--system-site-packages``,
    so it sees the project's pinned packages and its own pins don't touch
    them): the latest Pynguin on 3.10+, 0.17.0 on 3.8 and 3.9.
``side``
    For 3.6 and 3.7, a side image on Python 3.10 with the latest Pynguin, the
    project's own install requirements and, best effort, every package the
    task image holds (unpinned, since old pins rarely build on 3.10). Pynguin
    writes the tests there; they are scored in the task's image like every
    other engine's, so a test that only works on 3.10 fails there, as it should.

Either image is committed once (``<task image>-pynguin`` or
``-pynguin-py3.10``) so the installs run once per task.
"""

from __future__ import annotations

import re
import shlex
import shutil
import time
from pathlib import Path
from typing import Final

from .. import engines
from . import docker_env

LEGACY_SPEC: Final[str] = "pynguin==0.17.0"  # the last release that runs on 3.8 and 3.9
LATEST_SPEC: Final[str] = "pynguin"
SIDE_PYTHON: Final[str] = "3.10"
VENV: Final[str] = "/opt/pynguin"
MODES: Final[tuple[str, ...]] = ("auto", "image", "side")
# Never carried into the side image: the scorer's own tools, and Pynguin's.
_SKIP_FREEZE: Final[frozenset[str]] = frozenset(
    {"pip", "setuptools", "wheel", "pytest", "coverage", "pynguin", "pkg-resources"}
)


def parse_version(text: str) -> tuple[int, int] | None:
    match = re.match(r"\s*(\d+)\.(\d+)", text or "")
    return (int(match.group(1)), int(match.group(2))) if match else None


def plan(python: tuple[int, int], mode: str = "auto") -> tuple[str, str]:
    """(mode, pip spec) for a project on *python*."""
    if mode not in MODES:
        raise ValueError(f"pynguin mode must be one of {', '.join(MODES)}")
    if mode == "side" or (mode == "auto" and python < (3, 8)):
        return "side", LATEST_SPEC
    if python < (3, 8):
        raise ValueError(f"no Pynguin release runs on Python {python[0]}.{python[1]}")
    return "image", LEGACY_SPEC if python < (3, 10) else LATEST_SPEC


def module_name(target: str) -> str:
    """``pkg/sub/__init__.py`` -> ``pkg.sub`` (Pynguin imports it by that name)."""
    return target.removesuffix(".py").replace("/", ".").removesuffix(".__init__")


def wall_seconds(seconds: int) -> int:
    """The hard stop: search, then assertion mutants (capped at 2x on 0.18+), then slack."""
    return seconds * 4 + 300


def command(spec: str, *, root: Path, module: str, out_dir: Path, seconds: int) -> list[str]:
    """Pynguin's argv: 0.17 calls the time limit ``--budget``, later ones ``--maximum-search-time``.

    0.18+ also caps the mutation analysis that picks assertions, which otherwise runs for
    as long as the mutants take; 0.17 has no such limit, so only the hard stop bounds it.
    """
    legacy = spec == LEGACY_SPEC
    limits = (
        ["--budget", str(seconds)]
        if legacy
        else ["--maximum-search-time", str(seconds), "--maximum-mutation-time", str(seconds * 2)]
    )
    return [
        f"{VENV}/bin/pynguin",
        "--project-path",
        str(root),
        "--module-name",
        module,
        "--output-path",
        str(out_dir),
        "-v",
        *limits,
    ]


def pick_output(out_dir: Path, module: str) -> Path | None:
    """The main test file: 0.17 also writes ``*_failing.py``, whose tests only swallow errors."""
    produced = sorted(out_dir.glob("test_*.py"))
    named = out_dir / f"test_{module.replace('.', '_')}.py"
    if named in produced:
        return named
    kept = [p for p in produced if not p.stem.endswith("_failing")]
    return kept[0] if kept else None


def frozen_names(freeze: str) -> list[str]:
    """``pip freeze`` lines -> bare package names, the scorer's and editable lines left out."""
    names = []
    for line in freeze.splitlines():
        line = line.strip()
        if not line or line.startswith(("#", "-e", "-")) or " @ " in line:
            continue
        name = re.split(r"[=<>!~ ;\[]", line, maxsplit=1)[0]
        if name and name.lower() not in _SKIP_FREEZE:
            names.append(name)
    return names


def _install_venv(name: str, spec: str, workdir: Path) -> None:
    docker_env.exec_in(
        name,
        f"python -m venv --system-site-packages {VENV} && "
        f"{VENV}/bin/python -m pip install -q {shlex.quote(spec)}",
        workdir=workdir,
    )


def image_for(task_image: str, mode: str, spec: str, root: Path) -> str:
    """The task's Pynguin image, built and committed on first use."""
    if mode == "image":
        tag = f"{task_image}-pynguin"
        if docker_env.image_exists(tag):
            return tag
        name = f"qasight-pynguin-build-{int(time.time())}"
        with docker_env.container(task_image, name=name, workdir=root, env=docker_env.env_flag()):
            _install_venv(name, spec, root)
            docker_env.commit(name, tag)
        return tag
    tag = f"{task_image}-pynguin-py{SIDE_PYTHON}"
    if docker_env.image_exists(tag):
        return tag
    freeze = docker_env._docker(  # noqa: SLF001 - same package
        "run", "--rm", "--entrypoint", "python", task_image, "-m", "pip", "freeze", check=False
    )
    name = f"qasight-pynguin-side-{int(time.time())}"
    base = docker_env.base_image(SIDE_PYTHON)
    with docker_env.container(base, name=name, workdir=root, env=docker_env.env_flag()):
        _install_venv(name, spec, root)
        pip = f"{VENV}/bin/python -m pip install -q"
        # The project's own install requirements, from a copy (the folder stays as it is).
        docker_env.exec_in(
            name,
            f"cp -r {shlex.quote(str(root))} /tmp/project && {pip} /tmp/project "
            ">/dev/null 2>&1 || true; rm -rf /tmp/project",
            workdir=root,
        )
        for package in frozen_names(freeze):
            docker_env.exec_in(
                name, f"{pip} {shlex.quote(package)} >/dev/null 2>&1 || true", workdir=root
            )
        docker_env.commit(name, tag)
    return tag


NO_TYPE_HINTS: Final[tuple[str, ...]] = ("--type_inference_strategy", "NONE")


def _type_hint_crash(log: Path) -> bool:
    text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
    return "get_type_hints" in text or "typeinference" in text


def _exec(name: str, argv: list[str], *, root: Path, log: Path, seconds: int) -> None:
    """Run Pynguin in the container; its exit code isn't the verdict, its output file is."""
    docker_env._docker(  # noqa: SLF001 - same package
        "exec",
        "-w",
        str(root),
        name,
        "sh",
        "-c",
        " ".join(shlex.quote(a) for a in argv) + f" > {shlex.quote(str(log))} 2>&1",
        timeout=wall_seconds(seconds),
        check=False,
    )


def _attempt(
    root: Path,
    target: str,
    *,
    task_image: str,
    python_version: str,
    seconds: int,
    chosen: str,
    spec: str,
) -> engines.EngineRun:
    result = engines.EngineRun("pynguin", model="none")
    module = module_name(target)
    out_dir = root.parent / f"pynguin-out-{Path(target).stem}"
    result.info.update(
        pynguin_mode=chosen,
        pynguin_python=SIDE_PYTHON if chosen == "side" else python_version,
        pynguin_spec=spec,
    )
    log = root.parent / "pynguin.log"
    started = time.monotonic()
    try:
        image = image_for(task_image, chosen, spec, root)
        name = f"qasight-pynguin-{root.parent.name[-6:].lower()}-{int(time.time())}"
        argv = command(spec, root=root, module=module, out_dir=out_dir, seconds=seconds)
        env = {"PYNGUIN_DANGER_AWARE": "1", "PYTHONPATH": str(root)}
        with docker_env.container(image, name=name, workdir=root, env=env):
            installed = docker_env.exec_in(
                name,
                f"{VENV}/bin/python -m pip show pynguin | sed -n 's/^Version: //p'",
                workdir=root,
            )
            result.info["pynguin_version"] = installed.strip()
            _exec(name, argv, root=root, log=log, seconds=seconds)
            if pick_output(out_dir, module) is None and _type_hint_crash(log):
                # Pynguin reads the module's type hints with typing.get_type_hints, which
                # crashes on some hints; it can still search without them.
                result.info["pynguin_type_hints"] = "off (they crashed it)"
                _exec(name, [*argv, *NO_TYPE_HINTS], root=root, log=log, seconds=seconds)
    except docker_env.DockerError as exc:
        hung = "took longer" in str(exc)
        result.error = (
            f"Pynguin hung: no tests after {wall_seconds(seconds)} s (it writes them only at the end)"
            if hung
            else f"Pynguin did not run: {exc}"
        )
        result.seconds = round(time.monotonic() - started, 1)
        return result
    result.seconds = round(time.monotonic() - started, 1)
    produced = pick_output(out_dir, module)
    if produced is None:
        text = log.read_text(encoding="utf-8", errors="replace") if log.is_file() else ""
        errors = [line for line in text.splitlines() if "ERROR" in line or "Error" in line]
        tail = " / ".join(errors[-3:])[:400] or text[-300:]
        result.error = "Pynguin wrote no tests: " + tail
        return result
    dest = root / "tests" / f"test_{Path(target).stem}_pynguin.py"
    dest.parent.mkdir(exist_ok=True)
    dest.write_text(produced.read_text(encoding="utf-8"), encoding="utf-8")
    result.tests = [dest]
    return result


def run(
    root: Path,
    target: str,
    *,
    task_image: str,
    python_version: str,
    seconds: int = 60,
    mode: str = "auto",
) -> engines.EngineRun:
    """Pynguin on one module of a Docker task; the test file lands in tests/.

    In ``auto`` mode a 3.8 or 3.9 project that gets no tests from the old release in
    its own image tries the latest one in the side image too, and the row keeps both.
    """
    version = parse_version(python_version)
    if version is None:
        return engines.EngineRun(
            "pynguin", model="none", error=f"Pynguin: unknown project Python {python_version!r}"
        )
    try:
        chosen, spec = plan(version, mode)
    except ValueError as exc:
        return engines.EngineRun(
            "pynguin", model="none", error=f"not applicable: {exc}", info={"not_applicable": True}
        )

    def attempt(chosen: str, spec: str) -> engines.EngineRun:
        return _attempt(
            root,
            target,
            task_image=task_image,
            python_version=python_version,
            seconds=seconds,
            chosen=chosen,
            spec=spec,
        )

    first = attempt(chosen, spec)
    if first.tests or mode != "auto" or chosen != "image" or version >= (3, 10):
        return first
    shutil.rmtree(root.parent / f"pynguin-out-{Path(target).stem}", ignore_errors=True)
    second = attempt("side", LATEST_SPEC)
    second.seconds = round(first.seconds + second.seconds, 1)
    second.info["pynguin_first_try"] = {**first.info, "error": first.error}
    if not second.tests:
        second.error = f"{first.error} | then on Python {SIDE_PYTHON}: {second.error}"
    return second
