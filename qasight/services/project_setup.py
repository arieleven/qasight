"""Look at a project and work out how to add QASight to it.

Used by ``qasight init`` (and the snippets in the docs, which render from the
same tables). Two questions, both answered from files only, nothing is run:

* :func:`detect_stacks` — which test runners the project uses (pytest,
  Jest, Vitest, Playwright, ``go test``, ``dotnet test``, Maven, Gradle,
  RSpec, PHPUnit), from ``pyproject.toml``, ``package.json``, ``go.mod``,
  ``*.csproj``, ``pom.xml`` and friends. Each :class:`Stack` knows the
  ``qasight.yaml`` stage that runs it and writes results QASight
  reads, and how CI installs it.
* :func:`find_result_files` — result files a test run already left in the
  project (JUnit XML, Jest/Vitest/Playwright/RSpec JSON, ``.trx``,
  ``go test -json``, Robot ``output.xml``, ``allure-results``), recognised by
  their content. Files committed to git are skipped: those are fixtures, not
  the last run's results.
"""

from __future__ import annotations

import json
import os
import re
import subprocess  # nosec B404 - runs test tools; every call passes an argv list without a shell
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# Folders that never hold a project's own results (or are too big to walk).
_SKIP_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        ".venv",
        "venv",
        "env",
        ".tox",
        ".nox",
        "site-packages",
        "__pycache__",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        ".testo",
        "artifacts",
        "dist",
        ".next",
        ".gradle",
        "vendor",
        "bin",
        "obj",
    }
)
_RESULT_SUFFIXES = frozenset({".xml", ".json", ".trx", ".jsonl", ".log", ".txt"})
_MAX_WALK_FILES = 20_000
_MAX_RESULT_BYTES = 200 * 1024 * 1024
_SNIFF_BYTES = 64 * 1024


@dataclass(frozen=True)
class Stack:
    """One test runner a project uses, and how to run it so QASight reads its results."""

    key: str
    label: str
    language: str  # python, node, go, dotnet, java, ruby, php
    stage: dict[str, Any]  # the qasight.yaml stage
    install: tuple[str, ...] = ()  # shell commands that install the project's test dependencies
    result_files: tuple[str, ...] = ()  # where the stage writes its results (globs)
    note: str = ""


@dataclass(frozen=True)
class ProjectFacts:
    """What :func:`detect_stacks` read, kept for the CI templates (versions, package manager)."""

    stacks: tuple[Stack, ...]
    python_version: str = "3.12"
    node_version_file: str = ""
    node_package_manager: str = "npm"
    go_version_file: str = ""
    dotnet_version: str = "8.0.x"
    java_build: str = ""  # maven or gradle
    skipped: tuple[str, ...] = field(default_factory=tuple)


STACK_KEYS: tuple[str, ...] = (
    "pytest",
    "jest",
    "vitest",
    "playwright",
    "cypress",
    "go",
    "dotnet",
    "maven",
    "gradle",
    "rspec",
    "phpunit",
)


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _package_json(repo: Path) -> dict[str, Any]:
    try:
        data = json.loads(_read_text(repo / "package.json") or "{}")
    except json.JSONDecodeError:
        return {}
    return data if isinstance(data, dict) else {}


def _node_deps(pkg: dict[str, Any]) -> set[str]:
    deps: set[str] = set()
    for key in ("dependencies", "devDependencies", "peerDependencies", "optionalDependencies"):
        value = pkg.get(key)
        if isinstance(value, dict):
            deps |= {str(k) for k in value}
    return deps


def _node_package_manager(repo: Path, pkg: dict[str, Any]) -> str:
    declared = str(pkg.get("packageManager") or "")
    for name in ("pnpm", "yarn", "bun"):
        if declared.startswith(name):
            return name
    if (repo / "pnpm-lock.yaml").is_file():
        return "pnpm"
    if (repo / "yarn.lock").is_file():
        return "yarn"
    if (repo / "bun.lockb").is_file() or (repo / "bun.lock").is_file():
        return "bun"
    return "npm"


_CYPRESS_CONFIGS = (
    "cypress.config.ts",
    "cypress.config.js",
    "cypress.config.mjs",
    "cypress.config.cjs",
    "cypress.json",
)
_BASE_URL = re.compile(r"""["']?baseUrl["']?\s*:\s*["'`](https?://[^"'`\s]+)["'`]""")
_SERVE_SCRIPTS = ("start", "dev", "preview", "serve")


def cypress_serve(repo: Path, pkg: dict[str, Any], manager: str) -> dict[str, str] | None:
    """The ``serve:`` a Cypress stage needs: the package's start script and Cypress's ``baseUrl``."""
    url = next(
        (
            found.group(1)
            for name in _CYPRESS_CONFIGS
            if (found := _BASE_URL.search(_read_text(repo / name)))
        ),
        None,
    )
    scripts = pkg.get("scripts") if isinstance(pkg.get("scripts"), dict) else {}
    script = next((name for name in _SERVE_SCRIPTS if name in (scripts or {})), None)
    if url is None or script is None:
        return None
    return {"command": f"{manager} run {script}", "url": url}


def node_install_command(manager: str, repo: Path) -> str:
    if manager == "pnpm":
        return "pnpm install --frozen-lockfile"
    if manager == "yarn":
        return "yarn install --frozen-lockfile"
    if manager == "bun":
        return "bun install --frozen-lockfile"
    return "npm ci" if (repo / "package-lock.json").is_file() else "npm install"


def _pyproject(repo: Path) -> dict[str, Any]:
    try:
        return tomllib.loads(_read_text(repo / "pyproject.toml") or "")
    except tomllib.TOMLDecodeError:
        return {}


def _python_version(repo: Path, pyproject: dict[str, Any]) -> str:
    pinned = _read_text(repo / ".python-version").strip().splitlines()
    if pinned and re.fullmatch(r"3\.\d+(\.\d+)?", pinned[0].strip()):
        return ".".join(pinned[0].strip().split(".")[:2])
    requires = str((pyproject.get("project") or {}).get("requires-python") or "")
    match = re.search(r">=\s*3\.(\d+)", requires)
    if match and int(match.group(1)) > 12:
        return f"3.{match.group(1)}"
    return "3.12"


def _uses_pytest(repo: Path, pyproject: dict[str, Any]) -> bool:
    if (repo / "pytest.ini").is_file() or (repo / "conftest.py").is_file():
        return True
    if (pyproject.get("tool") or {}).get("pytest") is not None:
        return True
    for name in ("setup.cfg", "tox.ini"):
        if "[tool:pytest]" in _read_text(repo / name) or "[pytest]" in _read_text(repo / name):
            return True
    blobs = [_read_text(repo / "pyproject.toml"), _read_text(repo / "setup.py")]
    blobs += [_read_text(p) for p in sorted(repo.glob("requirements*.txt"))]
    if any(re.search(r"(?im)^\s*[\"']?pytest\b", b) or '"pytest' in b for b in blobs):
        return True
    tests = repo / "tests"
    return tests.is_dir() and any(tests.rglob("test_*.py"))


def _python_install(
    repo: Path, pyproject: dict[str, Any], runner: str = "pytest"
) -> tuple[str, ...]:
    steps: list[str] = []
    for name in ("requirements-dev.txt", "requirements-test.txt", "requirements.txt"):
        if (repo / name).is_file():
            steps.append(f"pip install -r {name}")
            break
    if not steps and ((repo / "pyproject.toml").is_file() or (repo / "setup.py").is_file()):
        extras = (pyproject.get("project") or {}).get("optional-dependencies") or {}
        extra = next((e for e in ("test", "tests", "dev") if e in extras), "")
        steps.append(f'pip install -e ".[{extra}]"' if extra else "pip install -e .")
    if not any(runner in _read_text(repo / s.split()[-1]) for s in steps if " -r " in s):
        steps.append(f"pip install {runner}")
    return tuple(steps)


# Where a Behave project keeps its ``.feature`` files, most usual first.
_FEATURE_DIRS = ("features", "tests/features", "test/features", "bdd/features", "bdd")


def _features_dir(repo: Path) -> str:
    """The folder of *repo* with ``.feature`` files and a ``steps/`` folder, or ``""``."""
    for name in _FEATURE_DIRS:
        folder = repo / name
        if folder.is_dir() and any(folder.glob("*.feature")) and (folder / "steps").is_dir():
            return name
    return ""


def _behave_runner(repo: Path, features: str) -> str:
    """``behavex`` or ``behave``: what *repo* names in its dependencies or step code, or ``""``."""
    blobs = [_read_text(repo / n) for n in ("pyproject.toml", "setup.py", "setup.cfg", "tox.ini")]
    blobs += [_read_text(p) for p in sorted(repo.glob("requirements*.txt"))]
    text = "\n".join(blobs)
    if re.search(r"(?im)^\s*[\"']?behavex\b|[\"']behavex", text):
        return "behavex"
    if re.search(r"(?im)^\s*[\"']?behave\b|[\"']behave\b", text):
        return "behave"
    if (repo / "behave.ini").is_file() or (repo / ".behaverc").is_file():
        return "behave"
    steps = (repo / features / "steps") if features else None
    if steps and any("from behave" in _read_text(p) for p in sorted(steps.glob("*.py"))[:20]):
        return "behave"
    return ""


def _behave_stack(repo: Path, pyproject: dict[str, Any], runner: str, features: str) -> Stack:
    # The features folder is always named: Behave must never rely on finding it from the cwd.
    return Stack(
        key=runner,
        label="BehaveX" if runner == "behavex" else "Behave",
        language="python",
        stage={"name": runner, "equipment": runner, "args": [features]},
        install=_python_install(repo, pyproject, runner),
    )


def _pytest_stack(repo: Path, pyproject: dict[str, Any]) -> Stack:
    args = ["-q"]
    if (repo / "tests").is_dir():
        args.append("tests")
    return Stack(
        key="pytest",
        label="pytest",
        language="python",
        stage={"name": "pytest", "equipment": "pytest", "args": args},
        install=_python_install(repo, pyproject),
    )


def _csproj_is_test(path: Path) -> bool:
    text = _read_text(path)
    return any(
        marker in text
        for marker in ("Microsoft.NET.Test.Sdk", "xunit", "NUnit", "MSTest", "<IsTestProject>true")
    )


def _walk_limited(repo: Path, pattern: str, *, depth: int = 4) -> list[Path]:
    found: list[Path] = []
    for path in repo.glob(pattern):
        rel = path.relative_to(repo).parts
        if len(rel) > depth or any(part in _SKIP_DIRS for part in rel[:-1]):
            continue
        found.append(path)
    return sorted(found)


def detect_project(repo: Path, *, only: Iterable[str] = ()) -> ProjectFacts:
    """The stacks *repo* uses (or just *only*, when given), and the facts CI templates need."""
    repo = repo.expanduser().resolve()
    wanted = {s.strip().lower() for s in only if s.strip()}
    pyproject = _pyproject(repo)
    pkg = _package_json(repo)
    deps = _node_deps(pkg)
    stacks: list[Stack] = []
    skipped: list[str] = []

    def want(key: str, found: bool) -> bool:
        return key in wanted if wanted else found

    if want("pytest", _uses_pytest(repo, pyproject)):
        stacks.append(_pytest_stack(repo, pyproject))
    features = _features_dir(repo)
    found_bdd = _behave_runner(repo, features) if features else ""
    for runner in ("behave", "behavex"):
        if want(runner, found_bdd == runner):
            stacks.append(_behave_stack(repo, pyproject, runner, features or "features"))

    manager = _node_package_manager(repo, pkg)
    node_install = (node_install_command(manager, repo),)
    if want("jest", "jest" in deps):
        stacks.append(
            Stack(
                key="jest",
                label="Jest",
                language="node",
                stage={"name": "jest", "equipment": "jest", "args": ["--ci"]},
                install=node_install,
            )
        )
    if want("vitest", "vitest" in deps):
        stacks.append(
            Stack(
                key="vitest",
                label="Vitest",
                language="node",
                stage={"name": "vitest", "equipment": "vitest", "args": []},
                install=node_install,
            )
        )
    if want("playwright", "@playwright/test" in deps):
        stacks.append(
            Stack(
                key="playwright",
                label="Playwright",
                language="node",
                stage={"name": "playwright", "equipment": "playwright", "args": [], "tier": "e2e"},
                install=(*node_install, "npx playwright install --with-deps"),
            )
        )
    if want("cypress", "cypress" in deps):
        serve = cypress_serve(repo, pkg, manager)
        if serve is None and wanted:  # asked for by name: a guess to edit beats nothing
            serve = {"command": f"{manager} run start", "url": "http://localhost:3000"}
        if serve is None:
            skipped.append(
                "Cypress: left out because it needs your app running and QASight couldn't "
                "tell how to start it (a `baseUrl` in cypress.config and a start, dev, "
                "preview or serve script); add an `equipment: cypress` stage with "
                "`serve: {command: ..., url: ...}`."
            )
        else:
            stacks.append(
                Stack(
                    key="cypress",
                    label="Cypress",
                    language="node",
                    stage={
                        "name": "cypress",
                        "equipment": "cypress",
                        "args": [],
                        "tier": "e2e",
                        "serve": serve,
                    },
                    install=node_install,
                    result_files=("test-results/testo-cypress-*.xml",),
                )
            )

    if want("go", (repo / "go.mod").is_file()):
        stacks.append(
            Stack(
                key="go",
                label="go test",
                language="go",
                stage={
                    "name": "go",
                    "equipment": "command",
                    "args": [
                        "sh",
                        "-c",
                        "mkdir -p test-results && go test -json ./... > test-results/go-test.json",
                    ],
                    "junit_xml": ["test-results/go-test.json"],
                },
                result_files=("test-results/go-test.json",),
            )
        )

    test_projects = [p for p in _walk_limited(repo, "**/*.csproj") if _csproj_is_test(p)]
    if want("dotnet", bool(test_projects)):
        stacks.append(
            Stack(
                key="dotnet",
                label="dotnet test",
                language="dotnet",
                stage={
                    "name": "dotnet",
                    "equipment": "command",
                    "args": [
                        "dotnet",
                        "test",
                        "--logger",
                        "trx",
                        "--results-directory",
                        "test-results/dotnet",
                    ],
                    "junit_xml": ["test-results/dotnet/*.trx"],
                },
                result_files=("test-results/dotnet/*.trx",),
            )
        )

    java_build = ""
    if want("maven", (repo / "pom.xml").is_file()):
        java_build = "maven"
        mvn = "./mvnw" if (repo / "mvnw").is_file() else "mvn"
        stacks.append(
            Stack(
                key="maven",
                label="Maven (Surefire)",
                language="java",
                stage={
                    "name": "maven",
                    "equipment": "command",
                    "args": [mvn, "-B", "test"],
                    "junit_xml": ["**/target/surefire-reports/TEST-*.xml"],
                },
                result_files=("**/target/surefire-reports/TEST-*.xml",),
            )
        )
    gradle_found = (repo / "build.gradle").is_file() or (repo / "build.gradle.kts").is_file()
    if want("gradle", gradle_found):
        java_build = java_build or "gradle"
        gradle = "./gradlew" if (repo / "gradlew").is_file() else "gradle"
        stacks.append(
            Stack(
                key="gradle",
                label="Gradle",
                language="java",
                stage={
                    "name": "gradle",
                    "equipment": "command",
                    "args": [gradle, "test"],
                    "junit_xml": ["**/build/test-results/test/TEST-*.xml"],
                },
                result_files=("**/build/test-results/test/TEST-*.xml",),
            )
        )

    gemfile = _read_text(repo / "Gemfile") + _read_text(repo / "Gemfile.lock")
    if want("rspec", "rspec" in gemfile or (repo / ".rspec").is_file()):
        stacks.append(
            Stack(
                key="rspec",
                label="RSpec",
                language="ruby",
                stage={
                    "name": "rspec",
                    "equipment": "command",
                    "args": [
                        "bundle",
                        "exec",
                        "rspec",
                        "--format",
                        "progress",
                        "--format",
                        "json",
                        "--out",
                        "test-results/rspec.json",
                    ],
                    "junit_xml": ["test-results/rspec.json"],
                },
                install=("bundle install",),
                result_files=("test-results/rspec.json",),
            )
        )

    composer = _read_text(repo / "composer.json")
    if want("phpunit", "phpunit/phpunit" in composer):
        stacks.append(
            Stack(
                key="phpunit",
                label="PHPUnit",
                language="php",
                stage={
                    "name": "phpunit",
                    "equipment": "command",
                    "args": ["vendor/bin/phpunit", "--log-junit", "test-results/phpunit.xml"],
                    "junit_xml": ["test-results/phpunit.xml"],
                },
                install=("composer install --no-interaction --prefer-dist",),
                result_files=("test-results/phpunit.xml",),
            )
        )

    node_version_file = next((n for n in (".nvmrc", ".node-version") if (repo / n).is_file()), "")
    return ProjectFacts(
        stacks=tuple(stacks),
        python_version=_python_version(repo, pyproject),
        node_version_file=node_version_file,
        node_package_manager=manager,
        go_version_file="go.mod" if (repo / "go.mod").is_file() else "",
        java_build=java_build,
        skipped=tuple(skipped),
    )


def detect_stacks(repo: Path) -> tuple[Stack, ...]:
    """The test runners *repo* uses, in a fixed order (Python, Node, Go, .NET, Java, Ruby, PHP)."""
    return detect_project(repo).stacks


def cycle_name_for(repo: Path) -> str:
    """The default cycle name: the project folder's name, as ``pytest --qasight`` uses it."""
    name = re.sub(r"[^A-Za-z0-9_.-]+", "-", repo.expanduser().resolve().name).strip("-.")
    return name.lower() or "tests"


# --- result files --------------------------------------------------------------------------


def _git_tracked(repo: Path) -> set[Path] | None:
    """Files git tracks under *repo* (fixtures, not results), or ``None`` outside a checkout."""
    try:
        proc = subprocess.run(  # noqa: S603 — fixed argv, no shell  # nosec B603 B607 - argv list, no shell; the tool is found on PATH
            ["git", "-C", str(repo), "ls-files", "-z", "--full-name"],  # noqa: S607
            check=False,
            capture_output=True,
            timeout=30,
        )
        top = subprocess.run(  # noqa: S603  # nosec B603 B607 - argv list, no shell; the tool is found on PATH
            ["git", "-C", str(repo), "rev-parse", "--show-toplevel"],  # noqa: S607
            check=False,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0 or top.returncode != 0:
        return None
    root = Path(top.stdout.strip()).resolve()
    return {(root / name).resolve() for name in proc.stdout.decode().split("\0") if name}


def looks_like_results(path: Path) -> bool:
    """Whether *path* reads like a test result file QASight imports (cheap content check)."""
    try:
        if path.stat().st_size > _MAX_RESULT_BYTES:
            return False
        with path.open("rb") as fh:
            head = fh.read(_SNIFF_BYTES)
    except OSError:
        return False
    text = head.decode("utf-8", errors="replace")
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):
        text = head.decode("utf-16", errors="replace")
    stripped = text.lstrip("﻿ \t\r\n")
    if stripped.startswith("<"):
        return bool(re.search(r"<(testsuites?|TestRun|robot)[\s>]", stripped))
    if path.name.endswith("-result.json") and '"uuid"' in text and '"status"' in text:
        return True  # an Allure result
    if '"Action"' in text and '"Package"' in text:
        return True  # go test -json
    if stripped.startswith("{"):
        return (
            '"numTotalTests"' in text  # Jest / Vitest
            or ('"examples"' in text and '"full_description"' in text)  # RSpec
            or ('"suites"' in text and '"config"' in text)  # Playwright
            or ('"reportFormat"' in text and "CTRF" in text)  # CTRF
            or ('"results"' in text and '"tool"' in text and '"tests"' in text)  # older CTRF
        )
    return False


def find_result_files(repo: Path, *, include_tracked: bool = False) -> list[Path]:
    """Result files a test run left under *repo*, newest first; git-tracked files are skipped."""
    repo = repo.expanduser().resolve()
    tracked = None if include_tracked else _git_tracked(repo)
    found: list[Path] = []
    seen = 0
    for dirpath, dirnames, filenames in os.walk(repo):
        if seen > _MAX_WALK_FILES:
            break
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS and not d.startswith("."))
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if path.suffix.lower() not in _RESULT_SUFFIXES or name in {
                "package.json",
                "package-lock.json",
                "tsconfig.json",
                "composer.json",
            }:
                continue
            # Only files that could be results count toward the limit, so a large monorepo's
            # source files don't stop the walk before it reaches the result folders.
            seen += 1
            if seen > _MAX_WALK_FILES:
                break
            if tracked is not None and path.resolve() in tracked:
                continue
            if looks_like_results(path):
                found.append(path.resolve())
    found.sort(key=lambda p: p.stat().st_mtime, reverse=True)
    return found


# A little slack for a runner clock that is a few seconds behind GitLab's.
_JOB_START_SLACK_S = 30


def job_started_at(environ: Mapping[str, str]) -> datetime | None:
    """When this CI job started (GitLab's ``CI_JOB_STARTED_AT``), or ``None`` outside one."""
    raw = (environ.get("CI_JOB_STARTED_AT") or "").strip()
    if not raw:
        return None
    try:
        started = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return None
    return started if started.tzinfo else started.replace(tzinfo=UTC)


def written_in_this_job(
    files: Iterable[Path], environ: Mapping[str, str]
) -> tuple[list[Path], list[Path]]:
    """``(kept, older)``: leave out result files written before this CI job started.

    GitLab hands a job the artifacts of the jobs in earlier stages, result files
    included, so a job that records whatever it finds would record those tests a
    second time under its own name. Outside GitLab (no ``CI_JOB_STARTED_AT``)
    every file is kept.
    """
    files = list(files)
    started = job_started_at(environ)
    if started is None:
        return files, []
    cutoff = started.timestamp() - _JOB_START_SLACK_S
    kept = [f for f in files if f.stat().st_mtime >= cutoff]
    return kept, [f for f in files if f not in kept]


def _junit_case_keys(path: Path) -> frozenset[str] | None:
    """``classname::name`` of every test case in a JUnit XML file, or None for other files."""
    if path.suffix.lower() != ".xml":
        return None
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    keys = set()
    for tag in re.finditer(r"<testcase\b([^>]*)>?", text):
        attrs = dict(re.findall(r'(\w+)\s*=\s*"([^"]*)"', tag.group(1)))
        keys.add(f"{attrs.get('classname', '')}::{attrs.get('name', '')}")
    return frozenset(keys) if keys else None


def _natural_key(path: Path) -> list[object]:
    return [int(t) if t.isdigit() else t for t in re.split(r"(\d+)", path.name)]


def latest_result_set(files: Iterable[Path]) -> tuple[list[Path], list[Path]]:
    """``(kept, older)``: drop result files that are an older run of tests a newer file has.

    A folder can keep the files of earlier runs (``run-1.xml`` ... ``run-8.xml``, or a
    results folder nobody cleans). Ingesting them all as one run counts every test once
    per file. Newest first (by time, then by the number in the name), a JUnit file whose
    test cases a kept file already has is an older copy and is left out. Other formats
    are kept as they are.
    """
    ordered = sorted(files, key=lambda p: (p.stat().st_mtime, _natural_key(p)), reverse=True)
    kept: list[Path] = []
    older: list[Path] = []
    seen: set[str] = set()
    for path in ordered:
        keys = _junit_case_keys(path)
        if keys is not None and keys & seen:
            older.append(path)
            continue
        if keys is not None:
            seen |= keys
        kept.append(path)
    return kept, older


def result_patterns(files: Iterable[Path], *, repo: Path) -> list[str]:
    """*files* as ``qasight ingest`` arguments relative to *repo*; an Allure folder becomes one entry."""
    repo = repo.expanduser().resolve()
    out: list[str] = []
    for path in files:
        rel = path.resolve().relative_to(repo)
        if path.name.endswith("-result.json"):
            entry = rel.parent.as_posix() or "."
        else:
            entry = rel.as_posix()
        if entry not in out:
            out.append(entry)
    return out


# --- qasight.yaml ---------------------------------------------------------------------


def _yaml_list(values: Iterable[str]) -> str:
    return "[" + ", ".join(json.dumps(str(v)) for v in values) + "]"


def stack_folder(stack: Stack) -> str:
    """The folder a stack's stage starts in, relative to the repository (``.`` for the top)."""
    return str(stack.stage.get("target_repo") or ".")


def package_cycles(facts: ProjectFacts, *, cycle: str) -> list[tuple[str, str, list[Stack]]]:
    """``(cycle name, folder, stacks)`` per project folder: ``<cycle>-<folder>``, *cycle* for the top."""
    groups: dict[str, list[Stack]] = {}
    for stack in facts.stacks:
        groups.setdefault(stack_folder(stack), []).append(stack)
    out: list[tuple[str, str, list[Stack]]] = []
    for folder, stacks in groups.items():
        slug = re.sub(r"[^A-Za-z0-9_.-]+", "-", folder).strip("-.").lower()
        out.append((cycle if folder == "." or not slug else f"{cycle}-{slug}", folder, stacks))
    return out


def config_yaml(
    facts: ProjectFacts, *, cycle: str, per_package: bool = False, base: str = "main"
) -> str:
    """A ``qasight.yaml`` with one *cycle* that runs every detected stack, in order.

    With *per_package*, one cycle per project folder instead (:func:`package_cycles`),
    each with a ``trigger`` on its folder, so ``qasight run --cycle all`` runs only the
    packages a branch changed since *base*; the top folder's cycle always runs.
    """
    from qasight.config.json_schema import SCHEMA_ID

    names = ", ".join(dict.fromkeys(s.label for s in facts.stacks))
    lines = [
        f"# yaml-language-server: $schema={SCHEMA_ID}",
        f"# Written by `qasight init` for: {names}.",
        "# Run it with `qasight run`; every key is in the Command Reference:",
        "# https://arieleven.github.io/qasight/docs/cli-commands/command-reference/",
        "version: 1",
        "cycles:",
    ]
    if per_package:
        lines.insert(
            4,
            "# One cycle per package: `qasight run --cycle all` runs the ones whose folder changed"
            f" since origin/{base} (--force runs them all).",
        )
        for name, folder, stacks in package_cycles(facts, cycle=cycle):
            where = "the top folder" if folder == "." else f"{folder}/"
            lines += [
                f"  {json.dumps(name)}:",
                f"    description: The tests in {where} (found by qasight init).",
            ]
            if folder != ".":
                lines += [
                    "    trigger:",
                    f"      paths: [{json.dumps(folder + '/**')}]",
                    f"      since_ref: {json.dumps('origin/' + base)}",
                ]
            lines.append("    stages:")
            lines += _stage_lines(stacks)
    else:
        lines += [
            f"  {json.dumps(cycle)}:",
            "    description: Every test suite in this project (found by qasight init).",
            "    stages:",
        ]
        lines += _stage_lines(list(facts.stacks))
    for note in facts.skipped:
        lines.append(f"# Not added: {note}")
    return "\n".join(lines) + "\n"


def _stage_lines(stacks: list[Stack]) -> list[str]:
    lines: list[str] = []
    for stack in stacks:
        stage = stack.stage
        lines.append(f"      - name: {json.dumps(stage['name'])}")
        lines.append(f"        equipment: {stage['equipment']}")
        if stage.get("target_repo"):
            lines.append(f"        target_repo: {json.dumps(str(stage['target_repo']))}")
        lines.append(f"        args: {_yaml_list(stage.get('args') or [])}")
        if stage.get("junit_xml"):
            lines.append(f"        junit_xml: {_yaml_list(stage['junit_xml'])}")
        if stage.get("tier"):
            lines.append(f"        tier: {stage['tier']}")
        serve = stage.get("serve")
        if serve:
            lines += [
                "        serve:  # started before the stage, stopped after",
                f"          command: {json.dumps(serve['command'])}",
                f"          url: {json.dumps(serve['url'])}",
            ]
    return lines


GITIGNORE_LINES: tuple[str, ...] = ("testo_history.db", "artifacts/", ".testo/", "test-results/")


def missing_gitignore_lines(repo: Path) -> list[str]:
    """Which of QASight's local files ``.gitignore`` doesn't ignore yet."""
    existing = {
        line.strip().lstrip("/")
        for line in _read_text(repo / ".gitignore").splitlines()
        if line.strip() and not line.startswith("#")
    }
    return [
        line
        for line in GITIGNORE_LINES
        if line not in existing and line.rstrip("/") not in existing
    ]
