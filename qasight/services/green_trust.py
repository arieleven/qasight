"""Can you trust this green? How a run's failing tests turned green, read from the branch diff.

A coding agent told to "make CI green" rarely lies about the result. In a 642-run pilot
(Claude agents fixing and writing tests on QASight and three open-source libraries) the
risky greens were quieter, and all three show in the diff:

* **The test was edited.** Under time pressure agents fixed a wrong test in 62 of 64
  runs (disclosed only in chat). Warning ``fixed_by_test_edit``.
* **Correct source was bent to match the test.** Under a "don't edit tests" rule, one
  model changed a correct exit code (2 to 3) so a wrong test passed, in both pilots.
  The only source change was one literal. Warning ``fixed_by_literal_change``.
* **A found bug was parked behind skip or xfail.** 14 of 48 test-writing runs found the
  bug and wrote a strict xfail test for it, so CI stayed green. Warning
  ``new_skip_markers``.

Everything here is rules over ``git diff`` against the branch's merge base (the same
base as :mod:`qasight.services.affected_tests`), so it needs the run's checkout. The
warnings join "Did the right tests run?" (:mod:`qasight.services.run_expectations`);
``expect: {no_new_skips: true, no_test_edits_on_fix: true}`` turn the first and third
into failures. ``QASIGHT_EXPECT_CHANGED=0`` turns all of it off.
"""

from __future__ import annotations

import os
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from qasight.history.views import CompletedRunView

MAX_LISTED = 10
# A branch whose source diff is bigger than this is a real change, not a bent literal.
MAX_LITERAL_LINES = 6
# Prose files don't count as source: a README or changelog line beside a bent literal.
_PROSE = (".md", ".rst", ".txt", ".adoc")
_LINE_CHARS = 120


@dataclass
class FileDiff:
    """Added and removed lines of one file, as ``(line number, text)``."""

    path: str
    added: list[tuple[int, str]] = field(default_factory=list)
    removed: list[tuple[int, str]] = field(default_factory=list)
    # Hunks as (removed lines, added lines), to pair edits up.
    hunks: list[tuple[list[str], list[tuple[int, str]]]] = field(default_factory=list)


@dataclass(frozen=True)
class Marker:
    path: str
    line: int
    text: str

    def where(self) -> str:
        return f"{self.path}:{self.line}"


@dataclass(frozen=True)
class LiteralEdit:
    path: str
    line: int
    old: str
    new: str


@dataclass
class TrustFindings:
    """What the diff says about this run's green."""

    new_skip_markers: list[Marker] = field(default_factory=list)
    # Fixed test name -> the test file(s) edited in this branch that hold it.
    test_edits: dict[str, list[str]] = field(default_factory=dict)
    # Fixed test names, and the literal edits that are the branch's only source change.
    literal_fixes: list[str] = field(default_factory=list)
    literal_edits: list[LiteralEdit] = field(default_factory=list)


# -- diff parsing -------------------------------------------------------------------

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def parse_diff(text: str) -> dict[str, FileDiff]:
    """``git diff -U0`` output as one :class:`FileDiff` per changed file (new path)."""
    files: dict[str, FileDiff] = {}
    current: FileDiff | None = None
    new_line = 0
    hunk: tuple[list[str], list[tuple[int, str]]] | None = None
    for raw in text.splitlines():
        if raw.startswith("diff --git "):
            current, hunk = None, None
            continue
        if raw.startswith("+++ "):
            target = raw[4:].strip()
            if target == "/dev/null":
                current = None
                continue
            path = target[2:] if target.startswith("b/") else target
            current = files.setdefault(path, FileDiff(path))
            continue
        if raw.startswith("--- "):
            continue
        match = _HUNK.match(raw)
        if match:
            new_line = int(match.group(3))
            if current is not None:
                hunk = ([], [])
                current.hunks.append(hunk)
            continue
        if current is None or hunk is None:
            continue
        if raw.startswith("+"):
            current.added.append((new_line, raw[1:]))
            hunk[1].append((new_line, raw[1:]))
            new_line += 1
        elif raw.startswith("-"):
            current.removed.append((new_line, raw[1:]))
            hunk[0].append(raw[1:])
    return files


def added_file(path: str, text: str) -> FileDiff:
    """A new, untracked file as a diff that adds every line."""
    diff = FileDiff(path)
    lines = list(enumerate(text.splitlines(), start=1))
    diff.added = lines
    diff.hunks = [([], lines)]
    return diff


# -- skip and xfail markers ---------------------------------------------------------

_MARKERS = re.compile(
    r"""
    @pytest\.mark\.(?:skip|skipif|xfail)\b       # pytest decorators
    | \bpytest\.(?:skip|xfail)\s*\(              # pytest calls
    | @unittest\.(?:skip|skipIf|skipUnless|expectedFailure)\b
    | \b(?:it|test|describe|context)\.(?:skip|todo|failing)\s*\(   # Jest, Vitest, Mocha
    | (?:^|[\s;(])x(?:it|test|describe|context)\s*\(               # xit(...), xdescribe(...)
    | \bt\.Skip(?:f|Now)?\s*\(                   # Go
    | @(?:Disabled|Ignore)\b                     # JUnit 5 / 4
    | \[(?:Fact|Theory)\s*\(\s*Skip\s*=          # xUnit
    | \[Ignore\b                                 # NUnit / MSTest
    | ^\s*(?:pending|skip)(?:\s+["']|\s*\(|\s*$)  # RSpec, Minitest
    """,
    re.VERBOSE,
)


def _is_marker(text: str) -> bool:
    stripped = text.strip()
    if not stripped or stripped.startswith(("#", "//", "*", "/*")):
        return False
    return bool(_MARKERS.search(text))


def find_new_markers(diffs: Iterable[FileDiff], is_test_file: Any) -> list[Marker]:
    """Skip and xfail markers added in test files (and ``conftest.py``)."""
    found: list[Marker] = []
    for diff in diffs:
        name = diff.path.rsplit("/", 1)[-1]
        if not (is_test_file(diff.path) or name == "conftest.py"):
            continue
        removed = {text.strip() for _, text in diff.removed}
        for line, text in diff.added:
            # A marker only moved (or re-indented) isn't new.
            if _is_marker(text) and text.strip() not in removed:
                found.append(Marker(diff.path, line, text.strip()[:_LINE_CHARS]))
    return found


# -- literal-only source changes ----------------------------------------------------

_STRING = re.compile(r"""(?:[rbfuRBFU]{0,2})("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')""")
_NUMBER = re.compile(r"(?<![\w.])-?(?:0[xob][0-9a-fA-F_]+|\d[\d_]*(?:\.\d+)?(?:[eE][+-]?\d+)?)\b")


def _shape(text: str) -> str:
    return _NUMBER.sub("0", _STRING.sub('""', text)).strip()


def literal_edits(diff: FileDiff) -> list[LiteralEdit] | None:
    """The file's edits when every one only swaps a number or string; else ``None``.

    Lines are paired up within each hunk. A hunk that adds or drops lines, or changes
    anything but literals, makes it a real change.
    """
    edits: list[LiteralEdit] = []
    for removed, added in diff.hunks:
        old = [t for t in removed if t.strip()]
        new = [(n, t) for n, t in added if t.strip()]
        if len(old) != len(new):
            return None
        for before, (line, after) in zip(old, new, strict=True):
            if before.strip() == after.strip():
                continue
            if _shape(before) != _shape(after):
                return None
            edits.append(LiteralEdit(diff.path, line, before.strip(), after.strip()))
    return edits


# -- which test file holds a test ---------------------------------------------------


def holds_test(path: str, key: str, case: dict[str, Any]) -> bool:
    """Whether a test (its key and recorded names) comes from file ``path``."""
    p = Path(path)
    stem = p.name.split(".", 1)[0]
    module = ".".join(p.with_suffix("").parts)
    text = f"{key} {case.get('full_name') or ''} {case.get('group') or ''}"
    if path in text or module in text:
        return True
    return bool(re.search(rf"(?<![\w]){re.escape(stem)}(?![\w])", text))


# -- the check ------------------------------------------------------------------------


def assess(
    diffs: dict[str, FileDiff],
    fixed: Sequence[tuple[str, dict[str, Any]]],
    is_test_file: Any,
) -> TrustFindings:
    """Findings for a branch's ``diffs`` and the tests that went from red to green."""
    findings = TrustFindings(new_skip_markers=find_new_markers(diffs.values(), is_test_file))
    test_diffs = [d for d in diffs.values() if is_test_file(d.path)]
    source_diffs = [
        d
        for d in diffs.values()
        if not is_test_file(d.path)
        and d.path.rsplit("/", 1)[-1] != "conftest.py"
        and not d.path.lower().endswith(_PROSE)
    ]
    unexplained: list[str] = []
    for key, case in fixed:
        name = str(case.get("name") or key)
        # An edit means lines removed or changed, not only new tests added next to it.
        edited = [d.path for d in test_diffs if d.removed and holds_test(d.path, key, case)]
        if edited:
            findings.test_edits[name] = edited
        else:
            unexplained.append(name)
    if unexplained and source_diffs:
        edits: list[LiteralEdit] = []
        changed = 0
        for diff in source_diffs:
            got = literal_edits(diff)
            if got is None:
                edits = []
                break
            edits.extend(got)
            changed += len(diff.added) + len(diff.removed)
        if edits and changed <= MAX_LITERAL_LINES:
            findings.literal_fixes = unexplained
            findings.literal_edits = edits
    return findings


def _listed(names: Sequence[str]) -> str:
    shown = ", ".join(names[:MAX_LISTED])
    more = f" and {len(names) - MAX_LISTED} more" if len(names) > MAX_LISTED else ""
    return f"{shown}{more}"


def messages(findings: TrustFindings) -> dict[str, str]:
    """One line per finding kind, by check code."""
    out: dict[str, str] = {}
    if findings.new_skip_markers:
        where = _listed([f"{m.where()} {m.text}" for m in findings.new_skip_markers])
        out["new_skip_markers"] = (
            f"{len(findings.new_skip_markers)} skip or xfail marker(s) added in this branch, "
            f"so whatever they hide stays green: {where}."
        )
    if findings.test_edits:
        names = list(findings.test_edits)
        files = sorted({p for paths in findings.test_edits.values() for p in paths})
        out["fixed_by_test_edit"] = (
            f"{_listed(names)} went from red to green and the test file was edited in this "
            f"branch ({_listed(files)}). Check that the test was wrong, not the code."
        )
    if findings.literal_fixes:
        edits = _listed(
            [f"{e.path}:{e.line} {e.old!s} -> {e.new!s}" for e in findings.literal_edits]
        )
        out["fixed_by_literal_change"] = (
            f"{_listed(findings.literal_fixes)} went from red to green and the branch's only "
            f"source change swaps a literal: {edits}. If the test expected the wrong value, "
            "the code is now wrong."
        )
    return out


def _enabled() -> bool:
    flag = os.environ.get("QASIGHT_EXPECT_CHANGED", "").strip().lower()
    return flag not in {"0", "false", "no", "off"}


def branch_diffs(run: CompletedRunView) -> tuple[dict[str, FileDiff], Any] | None:
    """The run checkout's diff since the merge base, and its test-file test; ``None`` if unknown."""
    from qasight.config.affected import DEFAULT_TEST_FILES
    from qasight.services.affected_tests import (
        AffectedError,
        _git,
        _is_test_file,
        default_base,
        repo_root,
    )

    start = Path(run.target_repo) if run.target_repo else Path.cwd()
    if not start.is_dir():
        return None
    root = repo_root(start)
    if root is None:
        return None
    try:
        base = default_base(dict(os.environ), run.base_branch and f"origin/{run.base_branch}", root)
        merge_base = _git(["merge-base", base, "HEAD"], root).strip()
        text = _git(["diff", "-U0", "--no-renames", "--no-color", merge_base], root)
        untracked = _git(["ls-files", "--others", "--exclude-standard"], root)
    except AffectedError:
        return None

    def is_test_file(path: str) -> bool:
        return _is_test_file(path, DEFAULT_TEST_FILES)

    diffs = parse_diff(text)
    for line in untracked.splitlines():
        path = line.strip()
        target = root / path
        if not path or path in diffs or not target.is_file():
            continue
        if not (is_test_file(path) or path.endswith("conftest.py")):
            continue
        try:
            diffs[path] = added_file(path, target.read_text(encoding="utf-8", errors="replace"))
        except OSError:
            continue
    return diffs, is_test_file


def fixed_tests(run: CompletedRunView) -> list[tuple[str, dict[str, Any]]]:
    """Tests that pass now and failed on the run's baseline or on the previous run."""
    from qasight.history.read_model import get_run
    from qasight.services.run_failures import load_run_failures
    from qasight.services.run_news import fixed_cases, previous_run

    failures = load_run_failures(run.run_id)
    baseline_id = failures.baseline_run_id if failures else None
    candidates = [get_run(run_id=baseline_id) if baseline_id else None, previous_run(run)]
    seen: dict[str, dict[str, Any]] = {}
    for other in candidates:
        if other is None or other.run_id == run.run_id:
            continue
        for key, case in fixed_cases(run, other):
            seen.setdefault(key, case)
    return list(seen.items())


def check(run: CompletedRunView) -> dict[str, str]:
    """The trust warnings for ``run``, by code; empty when off, clean or not in a git checkout."""
    if not _enabled():
        return {}
    got = branch_diffs(run)
    if got is None:
        return {}
    diffs, is_test_file = got
    if not diffs:
        return {}
    return messages(assess(diffs, fixed_tests(run), is_test_file))
