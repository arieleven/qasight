"""Parse a cycle's ``expect:`` section: what a run must show to count as evidence.

A green run proves little when no test ran, the wrong tests ran or most were skipped:
the most common way a coding agent fools itself ("tests pass" because none ran). These
rules are checked after a run is recorded (:mod:`qasight.services.run_expectations`);
a broken one turns a passing exit code into 1. The same rules come from ``qasight run``
and ``qasight ingest`` flags (``--expect-test``, ``--expect-min-tests``, ...), which
add to the config's. Every key is optional, and with none the section is off.

They match Allure 3's quality gate rules: ``min_tests`` is ``minTestsCount``,
``pass_rate`` is ``successRate``, ``max_failures`` is ``maxFailures``,
``max_duration_s`` is ``maxDuration`` and ``no_new_failures`` is ``newTests``-style
"nothing newly broken".

``no_new_skips`` and ``no_test_edits_on_fix`` come from the agent-trust pilot
(:mod:`qasight.services.green_trust`): no skip or xfail marker added in the branch, and
no red-to-green test whose test file the branch edited.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import Any

from qasight.config.errors import ConfigValidationError

KEYS = frozenset(
    {
        "tests",
        "min_tests",
        "pass_rate",
        "max_failures",
        "no_new_failures",
        "max_duration_s",
        "no_new_skips",
        "no_test_edits_on_fix",
    }
)


@dataclass(frozen=True)
class Expectations:
    # Each of these must have run (name, full name or a unique part of either).
    tests: tuple[str, ...] = ()
    min_tests: int | None = None
    # Percent of the tests that ran (skipped ones left out) that must pass, 0-100.
    pass_rate: float | None = None
    max_failures: int | None = None
    # No test may fail that passed (or did not exist) on the run's baseline.
    no_new_failures: bool = False
    max_duration_s: float | None = None
    # No skip or xfail marker added in the branch (services/green_trust.py).
    no_new_skips: bool = False
    # No test that went from red to green had its test file edited in the branch.
    no_test_edits_on_fix: bool = False

    @property
    def any(self) -> bool:
        return bool(
            self.tests
            or self.min_tests is not None
            or self.pass_rate is not None
            or self.max_failures is not None
            or self.no_new_failures
            or self.max_duration_s is not None
            or self.no_new_skips
            or self.no_test_edits_on_fix
        )

    def merged(self, other: Expectations) -> Expectations:
        """These rules with ``other``'s on top: its values win, its tests add."""
        return replace(
            self,
            tests=tuple(dict.fromkeys((*self.tests, *other.tests))),
            min_tests=other.min_tests if other.min_tests is not None else self.min_tests,
            pass_rate=other.pass_rate if other.pass_rate is not None else self.pass_rate,
            max_failures=other.max_failures
            if other.max_failures is not None
            else self.max_failures,
            no_new_failures=self.no_new_failures or other.no_new_failures,
            max_duration_s=other.max_duration_s
            if other.max_duration_s is not None
            else self.max_duration_s,
            no_new_skips=self.no_new_skips or other.no_new_skips,
            no_test_edits_on_fix=self.no_test_edits_on_fix or other.no_test_edits_on_fix,
        )


def _whole(raw: Any, *, key: str, where: str) -> int:
    if isinstance(raw, bool) or not isinstance(raw, int) or raw < 0:
        raise ConfigValidationError(f"{where}: 'expect.{key}' must be a whole number of 0 or more.")
    return raw


def _number(raw: Any, *, key: str, where: str, high: float | None = None) -> float:
    if isinstance(raw, bool) or not isinstance(raw, int | float) or raw < 0:
        raise ConfigValidationError(f"{where}: 'expect.{key}' must be a number of 0 or more.")
    if high is not None and raw > high:
        raise ConfigValidationError(f"{where}: 'expect.{key}' must be at most {high:g}.")
    return float(raw)


def parse_expectations(raw: Any, *, where: str) -> Expectations:
    """``expect:`` of one cycle (``where`` names it in errors); ``None`` means no rules."""
    if raw is None:
        return Expectations()
    if not isinstance(raw, dict):
        raise ConfigValidationError(f"{where}: 'expect:' must be a mapping.")
    unknown = sorted(set(raw) - KEYS)
    if unknown:
        raise ConfigValidationError(
            f"{where}: unknown key(s) under 'expect:': {', '.join(unknown)} "
            f"(known: {', '.join(sorted(KEYS))})."
        )
    tests_raw = raw.get("tests") or []
    if isinstance(tests_raw, str):
        tests_raw = [tests_raw]
    if not isinstance(tests_raw, list) or not all(
        isinstance(t, str) and t.strip() for t in tests_raw
    ):
        raise ConfigValidationError(f"{where}: 'expect.tests' must be a list of test names.")
    flags: dict[str, bool] = {}
    for key in ("no_new_failures", "no_new_skips", "no_test_edits_on_fix"):
        value = raw.get(key, False)
        if not isinstance(value, bool):
            raise ConfigValidationError(f"{where}: 'expect.{key}' must be true or false.")
        flags[key] = value
    return Expectations(
        tests=tuple(t.strip() for t in tests_raw),
        min_tests=_whole(raw["min_tests"], key="min_tests", where=where)
        if raw.get("min_tests") is not None
        else None,
        pass_rate=_number(raw["pass_rate"], key="pass_rate", where=where, high=100)
        if raw.get("pass_rate") is not None
        else None,
        max_failures=_whole(raw["max_failures"], key="max_failures", where=where)
        if raw.get("max_failures") is not None
        else None,
        no_new_failures=flags["no_new_failures"],
        no_new_skips=flags["no_new_skips"],
        no_test_edits_on_fix=flags["no_test_edits_on_fix"],
        max_duration_s=_number(raw["max_duration_s"], key="max_duration_s", where=where)
        if raw.get("max_duration_s") is not None
        else None,
    )
