"""Did the right tests actually run? Checks on a run just recorded.

Two kinds, both on the run's ``news`` (``plan_finished`` in ``--json``, the lines
after a run in the terminal) under ``expectations``:

* **Warnings**, always on and never changing the exit code: no test ran, every test
  was skipped, most were skipped, or a test file changed in this branch (against the
  pull request's target, else ``origin/main``) and no test from it ran. Then "can you
  trust this green?" (:mod:`qasight.services.green_trust`): a red-to-green test whose
  test file the branch edited, a fix whose only source change swaps a literal, and
  skip or xfail markers added in the branch.
* **Rules**, off unless asked for, from a cycle's ``expect:`` (:mod:`qasight.config.expectations`)
  and the ``--expect-*`` flags of ``qasight run`` and ``qasight ingest``: tests that
  must have run, at least N tests, a pass rate, at most N failures, no new failures,
  a time limit. A broken rule turns exit code 0 into 1 (:func:`final_exit_code`), the
  way Allure 3's quality gate does.

The CLI sets the rules for the command with :func:`set_requested`; the run hook calls
:func:`check_run` once the run is recorded and remembers the result for
:func:`final_exit_code`.
"""

from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from qasight.config.expectations import Expectations
from qasight.history.views import CompletedRunView

_FAILED = frozenset({"failed", "broken"})
# Skipped share of a run above which it gets a warning (all skipped is its own warning).
MOSTLY_SKIPPED = 0.5
MAX_LISTED = 10


@dataclass(frozen=True)
class Check:
    code: str
    message: str


@dataclass
class ExpectationReport:
    run_id: str
    warnings: list[Check] = field(default_factory=list)
    failed: list[Check] = field(default_factory=list)
    rules: dict[str, Any] = field(default_factory=dict)

    @property
    def ok(self) -> bool:
        return not self.failed

    def to_dict(self) -> dict[str, Any]:
        return {
            "ok": self.ok,
            "warnings": [asdict(c) for c in self.warnings],
            "failed": [asdict(c) for c in self.failed],
            "rules": self.rules,
        }


# Rules asked for on the command line (``--expect-*``), added to the cycle's ``expect:``.
_requested = Expectations()
# Whether the last check broke a rule, for the exit code.
_last: ExpectationReport | None = None


def set_requested(rules: Expectations) -> None:
    global _requested, _last
    _requested = rules
    _last = None


def restore(rules: Expectations, report: ExpectationReport | None) -> None:
    """Put back what :func:`requested` and :func:`last_report` were (around extra runs)."""
    global _requested, _last
    _requested, _last = rules, report


def requested() -> Expectations:
    return _requested


def last_report() -> ExpectationReport | None:
    return _last


def final_exit_code(code: int) -> int:
    """``code``, or 1 when it is 0 and the last checked run broke a rule."""
    if code == 0 and _last is not None and not _last.ok:
        return 1
    return code


def _matches(needle: str, cases: dict[str, dict[str, Any]]) -> bool:
    text = needle.strip().lower()
    for key, case in cases.items():
        if case.get("status") == "skipped":
            continue
        names = (key, str(case.get("name") or ""), str(case.get("full_name") or ""))
        if text in (n.lower() for n in names):
            return True
        if any(text in n.lower() for n in names[1:]):
            return True
    return False


def _changed_test_files(run: CompletedRunView) -> list[str]:
    """Test files changed in the run's checkout since the merge base with its target branch."""
    if os.environ.get("QASIGHT_EXPECT_CHANGED", "").strip().lower() in {"0", "false", "no", "off"}:
        return []
    from qasight.config.affected import DEFAULT_TEST_FILES
    from qasight.services.affected_tests import (
        AffectedError,
        _is_test_file,
        changed_files,
        default_base,
        repo_root,
    )

    start = Path(run.target_repo) if run.target_repo else Path.cwd()
    if not start.is_dir():
        return []
    root = repo_root(start)
    if root is None:
        return []
    try:
        base = default_base(dict(os.environ), run.base_branch and f"origin/{run.base_branch}", root)
        changed = changed_files(root, base)
    except AffectedError:
        return []
    return [
        p
        for p in changed
        if _is_test_file(p, DEFAULT_TEST_FILES)
        and not p.endswith(".feature")
        and (root / p).is_file()
    ]


def _ran_from(path: str, cases: dict[str, dict[str, Any]]) -> bool:
    """Whether a test from file ``path`` ran: its stem or dotted module shows in a test's ids."""
    p = Path(path)
    stem = p.name.split(".", 1)[0]
    module = ".".join(p.with_suffix("").parts)
    for key, case in cases.items():
        if case.get("status") == "skipped":
            continue
        text = f"{key} {case.get('full_name') or ''} {case.get('group') or ''}"
        if path in text or module in text or stem in text:
            return True
    return False


def _new_failures(run: CompletedRunView) -> list[str]:
    from qasight.services.run_failures import load_run_failures

    failures = load_run_failures(run.run_id)
    return [t.full_name or t.name for t in failures.tests if t.new] if failures else []


def check_run(run_id: str, rules: Expectations | None = None) -> ExpectationReport | None:
    """The warnings and rule results for ``run_id``; ``None`` when it isn't recorded.

    ``rules`` default to the command line's (:func:`requested`); the run hook passes the
    cycle's ``expect:`` merged with them.
    """
    global _last
    from qasight.history.cases import cases_for_run
    from qasight.history.read_model import get_run

    run = get_run(run_id=run_id)
    if run is None:
        return None
    rules = rules if rules is not None else _requested
    cases = cases_for_run(run)
    total = int(run.total_tests or len(cases))
    skipped = int(run.skipped or sum(1 for c in cases.values() if c.get("status") == "skipped"))
    failed = int((run.failed or 0) + (run.broken or 0))
    ran = max(0, total - skipped)
    report = ExpectationReport(run_id=run.run_id)

    if total == 0:
        report.warnings.append(
            Check("no_tests", "No tests ran. A green exit code here proves nothing.")
        )
    elif skipped == total:
        report.warnings.append(Check("all_skipped", f"All {total} tests were skipped."))
    elif skipped / total > MOSTLY_SKIPPED:
        report.warnings.append(Check("mostly_skipped", f"{skipped} of {total} tests were skipped."))
    if total:
        missing = [p for p in _changed_test_files(run) if not _ran_from(p, cases)]
        if missing:
            shown = ", ".join(missing[:MAX_LISTED])
            more = f" and {len(missing) - MAX_LISTED} more" if len(missing) > MAX_LISTED else ""
            report.warnings.append(
                Check(
                    "changed_tests_not_run",
                    f"Changed test file(s) with no test in this run: {shown}{more}.",
                )
            )

    _trust(run, rules, report)

    if rules.any:
        report.rules = {k: v for k, v in asdict(rules).items() if v not in (None, (), False)}
        report.rules["tests"] = list(rules.tests)
        for name in rules.tests:
            if not _matches(name, cases):
                report.failed.append(
                    Check("expected_test_missing", f"Expected test did not run: {name}")
                )
        if rules.min_tests is not None and ran < rules.min_tests:
            report.failed.append(
                Check(
                    "min_tests",
                    f"{ran} test(s) ran (not skipped); at least {rules.min_tests} expected.",
                )
            )
        if rules.pass_rate is not None and ran:
            rate = 100.0 * (ran - failed) / ran
            if rate + 1e-9 < rules.pass_rate:
                report.failed.append(
                    Check(
                        "pass_rate",
                        f"Pass rate {rate:.1f}%; at least {rules.pass_rate:g}% expected.",
                    )
                )
        elif rules.pass_rate is not None and not ran:
            report.failed.append(Check("pass_rate", "No tests ran, so there is no pass rate."))
        if rules.max_failures is not None and failed > rules.max_failures:
            report.failed.append(
                Check(
                    "max_failures",
                    f"{failed} test(s) failed; at most {rules.max_failures} allowed.",
                )
            )
        if rules.no_new_failures:
            new = _new_failures(run)
            if new:
                shown = ", ".join(new[:MAX_LISTED])
                report.failed.append(Check("new_failures", f"{len(new)} new failure(s): {shown}"))
        if rules.max_duration_s is not None:
            took = (run.wall_duration_ms or 0) / 1000.0
            if took > rules.max_duration_s:
                report.failed.append(
                    Check(
                        "max_duration",
                        f"The run took {took:.1f}s; at most {rules.max_duration_s:g}s allowed.",
                    )
                )
        report.rules = {k: v for k, v in report.rules.items() if v not in ([], None)}
    _last = report
    return report


# Trust warnings a rule turns into failures (services/green_trust.py).
_TRUST_RULES = {"new_skip_markers": "no_new_skips", "fixed_by_test_edit": "no_test_edits_on_fix"}


def _trust(run: CompletedRunView, rules: Expectations, report: ExpectationReport) -> None:
    """Can you trust this green? Test edits, bent literals and new skip markers in the branch."""
    from qasight.services import green_trust

    try:
        found = green_trust.check(run)
    except Exception:  # noqa: BLE001 — a diff we can't read must not hide the run
        return
    for code, message in found.items():
        rule = _TRUST_RULES.get(code)
        if rule and getattr(rules, rule):
            report.failed.append(Check(code, message))
        else:
            report.warnings.append(Check(code, message))


def render_lines(report: ExpectationReport) -> list[str]:
    """Plain-text lines for the terminal (callers add colour)."""
    lines = [f"  Warning       {c.message}" for c in report.warnings]
    lines += [f"  Expectation   {c.message}" for c in report.failed]
    return lines
