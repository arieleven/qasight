"""Run a project's tests in its own Docker image, from the host's tools.

Old projects need old Pythons (BugsInPy spans 3.6 to 3.8) and their pinned
packages; the host can't hold them all. One container per task holds the
project's interpreter. The pipeline and the scorers keep running on the host
and call a small ``python`` wrapper that forwards to ``docker exec``; the
temp folder is mounted at the same path inside, so every path means the same
thing on both sides.

Each prepared environment is committed as an image
(``qasight-bench/<suite>:<task>``), so the slow ``pip install`` runs once.
"""

from __future__ import annotations

import os
import shlex
import stat
import subprocess
import tempfile
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Final

IMAGE_REPO: Final[str] = "qasight-bench"
# Variables the runner sets for each pytest run; the wrapper passes them through.
PASS_ENV: Final[tuple[str, ...]] = (
    "QASIGHT_TW_REPORT",
    "QASIGHT_TW_ORDER",
    "PYTHONPATH",
    "PYTHONPYCACHEPREFIX",
    "PYTHONHASHSEED",
    "COVERAGE_FILE",
)
SETUP_TIMEOUT_S: Final[float] = 1800.0
EXTRA_ARGS_ENV: Final[str] = "QASIGHT_BENCH_DOCKER_ARGS"


class DockerError(RuntimeError):
    """Docker is missing, or the environment could not be built."""


def _docker(*args: str, timeout: float = 600.0, check: bool = True) -> str:
    try:
        done = subprocess.run(  # nosec: B603, B607 - fixed argv, docker from PATH
            ["docker", *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        raise DockerError("docker isn't installed (the BugsInPy suite needs it)") from None
    except subprocess.TimeoutExpired:
        raise DockerError(f"docker {args[0]} took longer than {int(timeout)} s") from None
    if check and done.returncode != 0:
        tail = (done.stderr or done.stdout).strip().splitlines()[-5:]
        raise DockerError(f"docker {args[0]} failed: " + " / ".join(tail)[:600])
    return done.stdout.strip()


def available() -> str | None:
    """None when Docker answers, else why not."""
    try:
        _docker("info", "--format", "{{.ServerVersion}}", timeout=30)
    except DockerError as exc:
        return str(exc)
    return None


def image_exists(tag: str) -> bool:
    return bool(_docker("images", "-q", tag, check=False))


def remove_image(tag: str) -> None:
    _docker("rmi", "-f", tag, check=False, timeout=300)


def shared_dir() -> Path:
    """The folder mounted at the same path inside (the real temp folder)."""
    return Path(tempfile.gettempdir()).resolve()


def write_wrapper(folder: Path, container: str) -> Path:
    """A ``python`` that runs inside *container*, in the caller's folder, with its env."""
    passes = " ".join(f"-e {name}" for name in PASS_ENV)
    script = folder / "python"
    script.write_text(
        # Through a shell, so python has a parent process inside the container: code that
        # asks for it (thefuck reads its shell from ``Process().parent().name()``) breaks
        # when ``docker exec`` starts python directly with no parent.
        f'#!/bin/sh\nexec docker exec -i -w "$PWD" {passes} {shlex.quote(container)} '
        """sh -c 'python "$@"' python "$@"\n""",
        encoding="utf-8",
    )
    script.chmod(script.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return script


@contextmanager
def container(
    image: str,
    *,
    name: str,
    workdir: Path,
    env: dict[str, str] | None = None,
) -> Iterator[str]:
    """A running container of *image* with the temp folder mounted; removed after."""
    shared = str(shared_dir())
    args = ["run", "-d", "--rm", "--name", name, "-v", f"{shared}:{shared}", "-w", str(workdir)]
    for key, value in (env or {}).items():
        args += ["-e", f"{key}={value}"]
    # Site-specific flags (a proxy, a CA bundle, --network host) without code changes.
    args += shlex.split(os.environ.get(EXTRA_ARGS_ENV, ""))
    _docker(*args, image, "sleep", "infinity", timeout=900)
    try:
        yield name
    finally:
        _docker("rm", "-f", name, check=False, timeout=120)


def exec_in(name: str, command: str, *, workdir: Path, timeout: float = SETUP_TIMEOUT_S) -> str:
    return _docker("exec", "-w", str(workdir), name, "sh", "-c", command, timeout=timeout)


def exec_output(
    name: str, command: str, *, workdir: Path, timeout: float = SETUP_TIMEOUT_S
) -> tuple[int, str]:
    """Like :func:`exec_in`, but returns the exit code and all of stdout and stderr."""
    try:
        done = subprocess.run(  # nosec: B603, B607 - fixed argv, docker from PATH
            ["docker", "exec", "-w", str(workdir), name, "sh", "-c", command],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except FileNotFoundError:
        raise DockerError("docker isn't installed (the BugsInPy suite needs it)") from None
    except subprocess.TimeoutExpired:
        raise DockerError(f"docker exec took longer than {int(timeout)} s") from None
    return done.returncode, (done.stdout or "") + (done.stderr or "")


def commit(name: str, tag: str) -> None:
    _docker("commit", name, tag, timeout=900)


def base_image(python_version: str) -> str:
    """``3.7.0`` -> ``python:3.7`` (the full Debian image: old wheels may need a compiler)."""
    parts = python_version.split(".")
    return f"python:{'.'.join(parts[:2])}" if len(parts) >= 2 else "python:3"


def install_line(packages: Sequence[str]) -> str:
    return "python -m pip install -q " + " ".join(shlex.quote(p) for p in packages)


# Warnings today's gcc (12, in the python base images) raises in old C and Cython output.
# Old projects build with ``-Werror`` (pandas does), so each would stop the build. A
# ``-Wno-error=<name>`` keeps it a warning even when ``-Werror`` comes later on the line.
_OLD_C_WARNINGS: Final[tuple[str, ...]] = (
    "array-bounds", "stringop-overflow", "stringop-overread", "stringop-truncation",
    "maybe-uninitialized", "use-after-free", "dangling-pointer", "deprecated-declarations",
    "unused-function", "unused-variable", "unused-but-set-variable", "misleading-indentation",
    "discarded-qualifiers", "incompatible-pointer-types", "int-conversion",
    "implicit-function-declaration", "cpp", "free-nonheap-object", "address",
)  # fmt: skip
# -O0 after Python's own -O3: an environment build is compiled once and its tests run
# for seconds, so the optimiser only costs time (pandas' C build drops from ~20 minutes).
OLD_C_FLAGS: Final[str] = " ".join(["-O0", *(f"-Wno-error={w}" for w in _OLD_C_WARNINGS)])


def env_flag() -> dict[str, str]:
    # A source export has no git metadata: setuptools-scm projects need a stand-in version.
    return {
        "CFLAGS": OLD_C_FLAGS,
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PIP_NO_INPUT": "1",
        "SETUPTOOLS_SCM_PRETEND_VERSION": "0.0.0",
    } | ({"PIP_INDEX_URL": os.environ["PIP_INDEX_URL"]} if os.environ.get("PIP_INDEX_URL") else {})
