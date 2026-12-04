"""The ``--expect-*`` flags ``qasight run`` and ``qasight ingest`` share.

They add to the cycle's ``expect:`` rules (:mod:`qasight.config.expectations`); the
check runs once the run is recorded (:mod:`qasight.services.run_expectations`).
"""

from __future__ import annotations

from qasight.config.expectations import Expectations

TEST_HELP = (
    "This test must have run (repeatable): its name, full name or a part of either. "
    "Exit 1 if it didn't, even when everything passed."
)
MIN_TESTS_HELP = "At least this many tests must have run (skipped ones don't count); else exit 1."
PASS_RATE_HELP = "Percent of the tests that ran that must pass (0-100); else exit 1."  # nosec B105 - help text
MAX_FAILURES_HELP = "At most this many failed tests; else exit 1."
NO_NEW_HELP = "Exit 1 when a test fails that passed on the run's baseline (a PR's target branch)."
MAX_DURATION_HELP = "The run must take at most this many seconds; else exit 1."
NO_NEW_SKIPS_HELP = (
    "Exit 1 when the branch adds a skip or xfail marker to a test file "
    "(a found bug parked as known-broken stays green)."
)
NO_TEST_EDITS_HELP = (
    "Exit 1 when a test went from red to green and the branch edited its test file "
    "(check the test was wrong, not the code)."
)


def apply(
    *,
    tests: list[str] | None,
    min_tests: int | None,
    pass_rate: float | None,
    max_failures: int | None,
    no_new_failures: bool,
    max_duration: float | None,
    no_new_skips: bool = False,
    no_test_edits: bool = False,
) -> None:
    """Hand the command's ``--expect-*`` rules to the run hook."""
    from qasight.services import run_expectations

    run_expectations.set_requested(
        Expectations(
            tests=tuple(t.strip() for t in tests or () if t and t.strip()),
            min_tests=min_tests,
            pass_rate=pass_rate,
            max_failures=max_failures,
            no_new_failures=no_new_failures,
            max_duration_s=max_duration,
            no_new_skips=no_new_skips,
            no_test_edits_on_fix=no_test_edits,
        )
    )


def exit_code(code: int) -> int:
    """``code``, or 1 when it is 0 and the recorded run broke an expectation."""
    from qasight.services.run_expectations import final_exit_code

    return final_exit_code(code)
