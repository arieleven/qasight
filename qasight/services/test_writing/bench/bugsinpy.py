"""BugsInPy: 501 real bugs from 17 Python projects, each with its developer fix.

Widen et al., *BugsInPy: a database of existing bugs in Python programs*
(ESEC/FSE 2020 demo), https://github.com/soarsmu/BugsInPy. Each bug gives the
buggy and fixed commits, the fix as a patch, the developer's bug-revealing
test, the Python version and pinned requirements.

How a task is built (see :mod:`.tasks` for the protocol):

* The project at the **fixed** commit, with the developer's bug-revealing
  test files put back to their buggy-commit text, so the model never sees the
  test that gives the answer away.
* The **buggy** version is the fixed one with only BugsInPy's source patch
  undone, so nothing but the bug differs.
* The target is the source file the fix changed most.
* The environment is ``python:<version>`` plus the bug's requirements and
  setup, built once in Docker and kept as an image.

The default set leaves out projects whose tests need compiled extensions or
GPUs (pandas, matplotlib, keras, spacy, ansible); ``--all`` keeps them.
A task joins the frozen split only after its gold check passes (the
developer's test passes on fixed and fails on buggy in our environment), the
way SWT-bench and SWE-bench keep only instances that validate.
"""

from __future__ import annotations

import re
import shlex
import shutil
import subprocess
import tarfile
import tempfile
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Final

from . import docker_env
from .tasks import BenchTask, Workspace

DATA_URL: Final[str] = "https://github.com/soarsmu/BugsInPy"
DEFAULT_PROJECTS: Final[tuple[str, ...]] = (
    "PySnooper",
    "black",
    "cookiecutter",
    "fastapi",
    "httpie",
    "luigi",
    "sanic",
    "scrapy",
    "thefuck",
    "tornado",
    "tqdm",
    "youtube-dl",
)
_INFO = re.compile(r'^\s*(\w+)\s*=\s*"(.*)"\s*$')
_DIFF_FILE = re.compile(r"^diff --git a/(\S+) b/(\S+)", re.MULTILINE)
_INSTALL_SELF = re.compile(r"^\s*python3?\s+setup\.py\s+(install|develop)\b")


def read_any(path: Path) -> str:
    """BugsInPy files come in UTF-8, UTF-8 with BOM and UTF-16 with CRLF: read them all."""
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = raw.decode("utf-16", errors="replace")
    else:
        text = raw.decode("utf-8-sig", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n").replace("\x00", "")


def parse_info(text: str) -> dict[str, str]:
    """``key="value"`` lines (BugsInPy's bug.info and project.info)."""
    found: dict[str, str] = {}
    for line in text.splitlines():
        match = _INFO.match(line)
        if match:
            found[match.group(1)] = match.group(2)
    return found


def patch_files(patch: str) -> dict[str, int]:
    """Files a patch changes -> lines changed, test files left out."""
    sizes: dict[str, int] = {}
    current = None
    for line in patch.splitlines():
        header = _DIFF_FILE.match(line)
        if header:
            current = header.group(2)
            sizes[current] = 0
        elif current and line[:1] in "+-" and not line.startswith(("+++", "---")):
            sizes[current] += 1
    return {
        path: n
        for path, n in sizes.items()
        if path.endswith(".py") and not re.search(r"(^|/)(tests?|testing)(/|_)|test_", path)
    }


def setup_commands(setup_sh: str) -> list[str]:
    """setup.sh minus installing the project itself (it must run from the folder)."""
    return [
        line.strip()
        for line in setup_sh.splitlines()
        if line.strip() and not line.strip().startswith("#") and not _INSTALL_SELF.match(line)
    ]


# Test requirement files only: a dev file is the whole developer setup (pandas' pulls
# dask, notebook and PyQt5, and a pytest-xdist too new for its frozen pytest).
_TEST_REQUIREMENTS: Final[tuple[str, ...]] = (
    "test_requirements.txt",
    "test-requirements.txt",
    "requirements_test.txt",
    "requirements-test.txt",
    "requirements-tests.txt",
    "tests/requirements.txt",
    "requirements/test.txt",
    "requirements/tests.txt",
    "requirements/testing.txt",
)
_TEST_EXTRAS: Final[tuple[str, ...]] = ("test", "tests", "testing")
# Lint, release and docs tools: never needed to run a test, and slow to install.
_NOT_FOR_TESTS: Final[frozenset[str]] = frozenset(
    {
        "bandit", "black", "check-manifest", "codecov", "coveralls", "flake8", "isort",
        "mypy", "pip-tools", "pre-commit", "pyclean", "pylint", "sphinx", "tox", "twine",
        "wheel", "pytest-cov",
    }
)  # fmt: skip
_SELF_INSTALL = re.compile(r"pip3?\s+install\b.*\s(-e\s+)?\.(\[[^\]]*\])?(\s|$)")


def _installs_self(command: str) -> bool:
    """A setup.sh line like ``python -m pip install -ve .`` (the project from its folder)."""
    return bool(_SELF_INSTALL.search(command + " "))


def declared_test_extras(root: Path) -> list[str]:
    """Test extras the project declares (``extras_require``), so none is installed blind."""
    text = "".join(
        read_any(root / name) for name in ("setup.py", "setup.cfg") if (root / name).is_file()
    )
    return [e for e in _TEST_EXTRAS if re.search(rf"""['"]?\b{e}\b['"]?\s*[:=]""", text)]


_REQUIREMENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(\[[^\]]*\])?\s*([<>=!~].*)?$")


def test_requirements(root: Path) -> list[str]:
    """Packages the project's own tests need that a frozen environment can miss.

    BugsInPy's ``requirements.txt`` is a freeze of the runtime environment; test-only
    packages (pytest-mock, python_toolbox) live in the project's test requirement files
    and in ``tox.ini``'s ``deps``. Plain names and version specs only: ``-r``/``-e``,
    URLs and tox factor lines (``py27: mock``) are left out.
    """
    lines: list[str] = []
    for rel in _TEST_REQUIREMENTS:
        path = root / rel
        if path.is_file():
            lines += read_any(path).splitlines()
    tox = root / "tox.ini"
    if tox.is_file():
        in_deps = False
        for line in read_any(tox).splitlines():
            if re.match(r"^\s*deps\s*=", line):
                in_deps = True
                line = line.split("=", 1)[1]
            elif in_deps and not (line[:1].isspace() and line.strip()):
                in_deps = False
            if in_deps:
                lines.append(line)
    found: list[str] = []
    for raw in lines:
        line = raw.split("#", 1)[0].strip()
        name = re.split(r"[\[<>=!~\s]", line, maxsplit=1)[0].lower()
        if (
            line
            and _REQUIREMENT.match(line)
            and line not in found
            and name not in _NOT_FOR_TESTS
            and not name.startswith(("sphinx", "flake8-"))
        ):
            found.append(line)
    return found


_PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9._-]*)==(\d+)\.(\d+)(?:\.(\d+))?(\S*)$")


# Major releases that came after every BugsInPy fix (the newest is from 2020) and dropped
# what those projects need: Cython 3 (2023) won't build spacy's old .pyx files.
# Major releases after BugsInPy's projects that break them when a range is left open:
# Cython 3 (spacy's C build), importlib_metadata 5 (dropped the dict-like
# ``entry_points()`` spacy reads).
_NEWER_THAN_BUGSINPY: Final[dict[str, str]] = {"cython": "<3", "importlib-metadata": "<5"}


def cap_newer(line: str) -> str:
    """Bound an open range below a major release no BugsInPy project could have used."""
    req, sep, marker = line.partition(";")
    name = re.split(r"[\[<>=!~\s]", req.strip(), maxsplit=1)[0]
    cap = _NEWER_THAN_BUGSINPY.get(re.sub(r"[-_.]+", "-", name).lower())
    if not cap or "==" in req or "<" in req:
        return line
    spec = req.strip()[len(name) :].strip()
    return f"{name}{spec + ',' if spec else ''}{cap}" + (f"; {marker.strip()}" if sep else "")


_CHECK_MISSING = re.compile(
    r"^(\S+) \S+ requires ([A-Za-z0-9][A-Za-z0-9._-]*[^,]*), which is not installed", re.MULTILINE
)


def _same_name(spec: str, project: str) -> bool:
    name = re.split(r"[\[<>=!~;\s]", spec, maxsplit=1)[0]
    return re.sub(r"[-_.]+", "-", name).lower() == re.sub(r"[-_.]+", "-", project).lower()


_CHECK_CLASH = re.compile(r"^(pytest\S*) \S+ has requirement pytest\b", re.MULTILINE | re.I)


def clashing_plugins(report: str) -> list[str]:
    """pytest plugins ``pip check`` says need another pytest than the one installed."""
    return sorted({m.group(1) for m in _CHECK_CLASH.finditer(report) if m.group(1) != "pytest"})


def missing_from_check(report: str) -> list[str]:
    """Missing dependencies of pytest and its plugins, from ``pip check``.

    "pytest-xdist 1.31.0 requires execnet>=1.1, which is not installed" -> ``execnet>=1.1``.
    Only pytest's own family: a broken plugin stops every run, while filling every gap
    in pandas' dev environment (tables, s3fs, ...) took longer than the check itself.
    """
    found: list[str] = []
    for match in _CHECK_MISSING.finditer(report):
        spec = match.group(2).strip()
        if match.group(1).lower().startswith("pytest") and spec not in found:
            found.append(spec)
    return found


def pin_fallbacks(line: str) -> list[str]:
    """Nearest stand-ins for an exact pin the index no longer serves.

    Releases get yanked (BugsInPy's keras freezes ``numpy==1.19.0rc2``, gone from
    PyPI), and a missing package fails the task for a reason that has nothing to
    do with the bug. A pre-release, dev or post pin falls back to its own release
    (``1.19.0``), then any pin to the newest patch of its ``major.minor`` series.
    """
    match = _PIN.match(line.strip())
    if not match:
        return []
    name, major, minor, patch, rest = match.groups()
    base = f"{major}.{minor}.{patch or 0}"
    found = [f"{name}=={base}"] if rest else []
    return [*found, f"{name}~={major}.{minor}.0"]


# --prefer-binary: a range (spacy's ``preshed>=3.0.2,<3.1.0``) takes the newest release
# with a wheel, not a newer sdist whose build pulls today's Cython and fails.
# pytest-cov is off: coverage is measured apart, and an old release left in a freeze
# breaks a newer pytest (scrapy). Lint plugins stay: conftests read their options.
_NO_PLUGINS: Final[tuple[str, ...]] = ("-p", "no:pytest_cov")
_FROZEN_PIP: Final[str] = "python -m pip install -q --no-deps --prefer-binary"
_MAX_DROPS: Final[int] = 12
_RESOLVE_S: Final[int] = 300
_BLOCKER = re.compile(
    r"(?:No matching distribution found for|satisfies the requirement|"
    r"Could not build wheels for|Failed building wheel for|Failed to build)\s+([A-Za-z0-9._-]+)"
)


def blocking_pin(message: str, lines: list[str]) -> str | None:
    """The requirement line pip's error names as the one it couldn't install."""
    for match in _BLOCKER.finditer(message):
        wanted = re.split(r"[=<>!~\[]", match.group(1), maxsplit=1)[0]
        key = re.sub(r"[-_.]+", "-", wanted).lower()
        for line in lines:
            name = re.split(r"[=<>!~\[\s;]", line, maxsplit=1)[0]
            if re.sub(r"[-_.]+", "-", name).lower() == key:
                return line
    return None


_TEST_MODULE = re.compile(r"^tests?$|^test|_tests?$")


def gold_node_ids(run_test: str, root: Path | None = None) -> list[str]:
    """run_test.sh lines -> pytest node ids (unittest dotted names converted).

    A dotted name is cut where the module ends: at a file that exists under *root*
    when given, else at the last part named like a test module (``test_x``,
    ``websocket_test``), so ``tornado.test.websocket_test.WebSocketTest.test_nodelay``
    becomes ``tornado/test/websocket_test.py::WebSocketTest::test_nodelay``.
    """
    ids = []
    for line in run_test.splitlines():
        words = line.split()
        if not words:
            continue
        if "unittest" in words:
            for word in words[words.index("unittest") + 1 :]:
                if word.startswith("-"):
                    continue
                parts = word.split(".")
                # tests.test_black.BlackTestCase.test_x -> tests/test_black.py::BlackTestCase::test_x
                cuts = [c for c in range(len(parts) - 1, 0, -1)]
                found = [
                    c for c in cuts if root and (root / ("/".join(parts[:c]) + ".py")).is_file()
                ]
                found = found or [c for c in cuts if _TEST_MODULE.search(parts[c - 1])]
                if found:
                    cut = found[0]
                    ids.append("::".join(["/".join(parts[:cut]) + ".py", *parts[cut:]]))
        else:
            ids += [w for w in words if "::" in w or w.endswith(".py")]
    # unittest runs any method it is named (scrapy-1 names a helper, ``_get_spiderargs``);
    # pytest collects only test methods, and a name it can't find fails the whole run.
    collectable = [i for i in ids if "::" not in i or i.rsplit("::", 1)[1].startswith("test")]
    return collectable or ids


def _git(repo: Path, *args: str, timeout: float = 900.0) -> str:
    done = subprocess.run(  # nosec: B603, B607 - fixed argv, git from PATH
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        check=False,
    )
    if done.returncode != 0:
        raise RuntimeError(f"git {args[0]} failed: {done.stderr.strip()[-400:]}")
    return done.stdout


class BugsInPySuite:
    name = "bugsinpy"
    title = "BugsInPy: real bugs and fixes from Python projects (Defects4J protocol)"

    def __init__(
        self,
        cache: Path,
        *,
        projects: tuple[str, ...] | None = DEFAULT_PROJECTS,
        data: Path | None = None,
    ) -> None:
        self.cache = cache
        self.projects = projects
        self.data = data or cache / "BugsInPy"
        # ``check --jobs`` prepares several tasks at once: one clone per project.
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    def _lock(self, key: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(key, threading.Lock())

    # --- data -------------------------------------------------------------

    def fetch(self) -> Path:
        """Clone (or reuse) the BugsInPy data repository."""
        with self._lock("data"):
            return self._fetch()

    def _fetch(self) -> Path:
        if not (self.data / "projects").is_dir():
            self.data.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(  # nosec: B603, B607 - fixed argv
                ["git", "clone", "-q", "--depth", "1", DATA_URL, str(self.data)],
                check=True,
                timeout=900,
            )
        return self.data

    def _bug_dir(self, project: str, number: str) -> Path:
        return self.data / "projects" / project / "bugs" / number

    def tasks(self) -> list[BenchTask]:
        self.fetch()
        found: list[BenchTask] = []
        for project_dir in sorted((self.data / "projects").iterdir()):
            project = project_dir.name
            if self.projects and project not in self.projects:
                continue
            url = parse_info(read_any(project_dir / "project.info")).get("github_url", "")
            bugs = project_dir / "bugs"
            if not bugs.is_dir():
                continue
            for bug in sorted(bugs.iterdir(), key=lambda p: int(p.name) if p.name.isdigit() else 0):
                try:
                    info = parse_info(read_any(bug / "bug.info"))
                    patch = (bug / "bug_patch.txt").read_text(encoding="utf-8", errors="replace")
                except OSError:
                    continue
                sources = patch_files(patch)
                if not sources or not info.get("fixed_commit_id"):
                    continue
                target = max(sources, key=lambda p: (sources[p], p))
                found.append(
                    BenchTask(
                        suite=self.name,
                        id=f"{project}-{bug.name}",
                        group=project,
                        target=target,
                        python=info.get("python_version", "3.8"),
                        meta={
                            "url": url,
                            "buggy": info.get("buggy_commit_id", ""),
                            "fixed": info["fixed_commit_id"],
                            "test_file": info.get("test_file", ""),
                            "sources": ";".join(sorted(sources)),
                        },
                    )
                )
        return found

    # --- workspace --------------------------------------------------------

    def _repo(self, task: BenchTask) -> Path:
        with self._lock(f"repo:{task.group}"):
            return self._clone(task)

    def _clone(self, task: BenchTask) -> Path:
        repo = self.cache / "repos" / task.group
        if not (repo / "HEAD").exists() and not (repo / ".git").exists():
            repo.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(  # nosec: B603, B607 - fixed argv
                ["git", "clone", "-q", "--bare", "--filter=blob:none", task.meta["url"], str(repo)],
                check=True,
                timeout=1800,
            )
        return repo

    def _export(self, repo: Path, commit: str, dest: Path) -> None:
        archive = dest.parent / "tree.tar"
        _git(repo, "archive", "--format=tar", "-o", str(archive), commit, timeout=1800)
        with tarfile.open(archive) as tar:
            tar.extractall(dest, filter="data")
        archive.unlink()

    def image_tag(self, task: BenchTask) -> str:
        return f"{docker_env.IMAGE_REPO}/{self.name}:{task.id.lower()}"

    def drop_image(self, task: BenchTask) -> None:
        """Remove the task's environment image (``check --prune-images``)."""
        docker_env.remove_image(self.image_tag(task))

    def _image(self, task: BenchTask, root: Path) -> str:
        tag = self.image_tag(task)
        if docker_env.image_exists(tag):
            return tag
        bug = self._bug_dir(task.group, task.id.rsplit("-", 1)[1])
        requirements = (
            read_any(bug / "requirements.txt") if (bug / "requirements.txt").is_file() else ""
        )
        setup = read_any(bug / "setup.sh") if (bug / "setup.sh").is_file() else ""
        name = f"qasight-build-{task.id.lower()}"
        lines = [
            line.strip()
            for line in requirements.splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        with docker_env.container(
            docker_env.base_image(task.python), name=name, workdir=root, env=docker_env.env_flag()
        ):
            # The exact freeze, with no resolving (new transitive versions break old code).
            self._install_frozen(name, root, lines)
            setup_lines = setup_commands(setup)
            for command in setup_lines:
                docker_env.exec_in(name, command + " || true", workdir=root)
            self._install_missing(
                name,
                root,
                installs_self=any(map(_installs_self, setup_lines)),
                project=task.group,
            )
            docker_env.exec_in(
                name,
                "python -c 'import pytest' 2>/dev/null || python -m pip install -q pytest; "
                "python -c 'import coverage' 2>/dev/null || python -m pip install -q coverage",
                workdir=root,
            )
            docker_env.commit(name, tag)
        return tag

    @staticmethod
    def _install_frozen(name: str, root: Path, lines: list[str]) -> None:
        """BugsInPy's freeze in one pip call, dropping each pin pip names as the blocker.

        One dead pin (a yanked ``mysql-connector-python==8.0.20`` among luigi's 195)
        used to send every line through its own pip call. Now the pin pip reports is
        set aside and the rest go in again together; set-aside pins then try their
        stand-ins (:func:`pin_fallbacks`) one by one. When pip's message names no pin,
        what is left goes one line at a time, as before.
        """
        req = root.parent / "requirements.txt"
        left = [cap_newer(line) for line in lines]
        dropped: list[str] = []
        for _ in range(_MAX_DROPS):
            req.write_text("\n".join(left) + "\n", encoding="utf-8")
            code, output = docker_env.exec_output(
                name, f"{_FROZEN_PIP} -r {shlex.quote(str(req))}", workdir=root
            )
            if code == 0:
                left = []
                break
            # pip's own message, whole: its "ignored versions" line can run to 30 KB.
            blocker = blocking_pin(output, left)
            if blocker is None:
                break
            left.remove(blocker)
            dropped.append(blocker)
        for line in [*left, *dropped]:
            tries = [line, *pin_fallbacks(line)] if line in dropped else [line]
            docker_env.exec_in(
                name,
                " || ".join(f"{_FROZEN_PIP} " + shlex.quote(t) for t in tries) + " || true",
                workdir=root,
            )

    @staticmethod
    def _declared_deps(name: str, root: Path) -> dict[str, list[str]] | None:
        """``setup.py egg_info``'s requires.txt by section ("" is install_requires).

        Read without building the project (pandas' C build takes minutes, and
        ``prepare`` builds it anyway). None when there is no setup.py or it fails.
        """
        if not (root / "setup.py").is_file():
            return None
        info = root.parent / "egg-info"
        info.mkdir(exist_ok=True)
        code, _ = docker_env.exec_output(
            name,
            f"python setup.py -q egg_info --egg-base {shlex.quote(str(info))}",
            workdir=root,
            timeout=600,
        )
        found = sorted(info.glob("*.egg-info/requires.txt"))
        if code != 0 or not found:
            return None
        sections: dict[str, list[str]] = {"": []}
        current = ""
        for line in read_any(found[0]).splitlines():
            if line.startswith("["):
                current = line.strip("[]").split(":", 1)[0]
                sections.setdefault(current, [])
            elif line.strip():
                sections[current].append(line.strip())
        return sections

    @staticmethod
    def _install_missing(
        name: str, root: Path, *, installs_self: bool = False, project: str = ""
    ) -> None:
        """What BugsInPy's freeze left out, never changing a version it pinned.

        BugsInPy's setup.sh installs the project itself (``setup.py develop``), which
        pulls dependencies the freeze missed (cookiecutter needs ``future``), and the
        project's tests need test-only packages (pytest-mock, python_toolbox). Both go
        in under a constraints file from ``pip freeze``: an unpinned ``pytest-mock``
        resolves to a release that fits the old pytest, and a project pin that clashes
        with the freeze (keras wants keras_applications 1.0.4, TensorFlow needs 1.0.8)
        fails and is skipped rather than downgrading the working environment.
        """
        packaged = (root / "setup.py").is_file() or (root / "pyproject.toml").is_file()
        extras = declared_test_extras(root)
        wanted = test_requirements(root)
        if not wanted and not packaged:
            return
        folder = root.parent
        constraints = folder / "constraints.txt"
        frozen = docker_env.exec_in(name, "python -m pip freeze", workdir=root)
        constraints.write_text(
            "\n".join(line for line in frozen.splitlines() if "==" in line) + "\n",
            encoding="utf-8",
        )
        pip = f"python -m pip install -q -c {shlex.quote(str(constraints))} "
        quiet = " >/dev/null 2>&1 || true"
        declared = BugsInPySuite._declared_deps(name, root) if packaged else None
        if declared is not None:
            # Dependencies and test extras from egg_info, without building the project.
            deps = list(declared[""]) if not installs_self else []
            deps += [d for e in extras for d in declared.get(e, [])]
            wanted = [*deps, *(w for w in wanted if w not in deps)]
            extras = []
        elif packaged and not installs_self:
            # Skipped when setup.sh already built it (matplotlib): C builds take minutes.
            docker_env.exec_in(name, pip + "--no-build-isolation -e ." + quiet, workdir=root)
        if wanted:
            (folder / "test-requirements.txt").write_text("\n".join(wanted) + "\n", "utf-8")
            try:
                # Time-boxed: under a long freeze pip's resolver can backtrack for an hour
                # (pandas' dev requirements).
                docker_env.exec_in(
                    name,
                    f"timeout {_RESOLVE_S} "
                    + pip
                    + "-r "
                    + shlex.quote(str(folder / "test-requirements.txt")),
                    workdir=root,
                )
            except docker_env.DockerError:
                # One at a time, still resolved under the constraints (with --no-deps an
                # unpinned pytest-timeout came in at 2.4, which needs pytest 7): what fits
                # goes in, the rest is skipped.
                for line in wanted:
                    docker_env.exec_in(
                        name, "timeout 120 " + pip + shlex.quote(line) + quiet, workdir=root
                    )
        if packaged:
            for extra in extras:
                docker_env.exec_in(
                    name, pip + f"--no-build-isolation -e '.[{extra}]'" + quiet, workdir=root
                )
        # Packages put in with --no-deps can miss their own dependencies (pytest-xdist
        # without execnet breaks every pandas run): ``pip check`` names them.
        for _ in range(2):
            _, report = docker_env.exec_output(name, "python -m pip check", workdir=root)
            # A plugin too new for the frozen pytest (pytest-xdist 3.6 under pytest 5.4)
            # stops every run: swap it for the newest release that fits, or drop it.
            for plugin in clashing_plugins(report):
                fresh = folder / "constraints-fresh.txt"
                docker_env.exec_in(
                    name,
                    f"python -m pip uninstall -q -y {shlex.quote(plugin)} ; "
                    f"python -m pip freeze | grep '==' > {shlex.quote(str(fresh))} ; "
                    f"python -m pip install -q -c {shlex.quote(str(fresh))} --prefer-binary "
                    + shlex.quote(plugin)
                    + quiet,
                    workdir=root,
                )
            # Not the project itself: ``prepare`` installs it from the folder.
            missing = [m for m in missing_from_check(report) if not _same_name(m, project)]
            if not missing:
                break
            docker_env.exec_in(
                name,
                " ; ".join(pip + "--prefer-binary " + shlex.quote(m) + quiet for m in missing),
                workdir=root,
            )

    @contextmanager
    def prepare(self, task: BenchTask) -> Iterator[Workspace]:
        repo = self._repo(task)
        bug = self._bug_dir(task.group, task.id.rsplit("-", 1)[1])
        patch = (bug / "bug_patch.txt").read_text(encoding="utf-8", errors="replace")
        shared = docker_env.shared_dir()
        with tempfile.TemporaryDirectory(prefix=f"qasight-bench-{task.id}-", dir=shared) as scratch:
            root = Path(scratch) / "project"
            root.mkdir()
            self._export(repo, task.meta["fixed"], root)
            # Buggy sources: the fixed files with only the source patch undone.
            fixed_files: dict[Path, str] = {}
            buggy_files: dict[Path, str] = {}
            undo = Path(scratch) / "undo"
            for rel in task.meta["sources"].split(";"):
                src = root / rel
                if not src.is_file():
                    continue
                (undo / rel).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, undo / rel)
                fixed_files[src] = src.read_text(encoding="utf-8", errors="replace")
            (undo / "fix.patch").write_text(patch, encoding="utf-8")
            includes = [f"--include={rel}" for rel in task.meta["sources"].split(";")]
            undone = subprocess.run(  # nosec: B603, B607 - fixed argv
                ["git", "apply", "-R", *includes, "fix.patch"],
                cwd=undo,
                capture_output=True,
                text=True,
                timeout=120,
                check=False,
            )
            for src in fixed_files:
                if undone.returncode == 0:
                    buggy_files[src] = (undo / src.relative_to(root)).read_text(
                        encoding="utf-8", errors="replace"
                    )
                else:
                    # A few BugsInPy patches don't fit their own fixed commit (pandas-17's
                    # rewrites the whole file): the buggy commit's file is the ground truth.
                    rel = src.relative_to(root).as_posix()
                    try:
                        buggy_files[src] = _git(repo, "show", f"{task.meta['buggy']}:{rel}")
                    except RuntimeError:
                        raise RuntimeError(
                            f"could not undo the fix: {undone.stderr.strip()[-400:]}"
                        ) from None
            # The developer's bug-revealing tests: kept aside, buggy-commit text in the folder.
            gold: dict[Path, str] = {}
            for rel in filter(None, task.meta.get("test_file", "").split(";")):
                path = root / rel.strip()
                if path.is_file():
                    gold[path] = path.read_text(encoding="utf-8", errors="replace")
                try:
                    before = _git(repo, "show", f"{task.meta['buggy']}:{rel.strip()}")
                except RuntimeError:
                    path.unlink(missing_ok=True)
                else:
                    path.write_text(before, encoding="utf-8")
            image = self._image(task, root)
            name = f"qasight-bench-{task.id.lower()}-{Path(scratch).name[-6:].lower()}"
            with docker_env.container(image, name=name, workdir=root, env=docker_env.env_flag()):
                python = docker_env.write_wrapper(Path(scratch), name)
                if (root / "setup.py").is_file() or (root / "pyproject.toml").is_file():
                    # Installed from this folder (generated version files, entry points),
                    # in develop mode so the fixed and buggy swaps take effect.
                    docker_env.exec_in(
                        name,
                        "python -m pip install -q --no-deps --no-build-isolation -e . "
                        ">/dev/null 2>&1 || python setup.py develop >/dev/null 2>&1 || true",
                        workdir=root,
                    )
                yield Workspace(
                    root=root,
                    target=root / task.target,
                    python=str(python),
                    buggy_files=buggy_files,
                    fixed_files=fixed_files,
                    gold_tests=gold,
                    gold_test_ids=gold_node_ids(read_any(bug / "run_test.sh"), root),
                    # Same flags for every project: its addopts may need plugins we skip.
                    # One token: pytest < 3.3 reads ``-o`` as nargs="*", so a separate
                    # value would swallow the test paths that follow it.
                    pytest_args=["--override-ini=addopts=", *_NO_PLUGINS],
                    image=image,
                    python_version=task.python,
                )
