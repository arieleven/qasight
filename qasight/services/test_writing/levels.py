"""The steps of the test-writing pipeline and the quality levels that group them.

The steps run in one fixed order, and each level is a prefix of it, named for
what it adds: ``write`` writes the tests and fixes them until they run,
``review`` adds a review and a coverage pass, ``bug-hunt`` adds the planted-bug
passes, and ``raise-bar`` loops: once every planted bug is caught it plants
harder ones and asks for tricky inputs, until nothing is left to catch. Because
the levels are prefixes, one ``raise-bar`` run can be scored at
the end of each level and gives the whole cost and quality curve for that file.
The first names (``quick``, ``balanced``, ``max``) are still accepted.

The human gate is not a step: every level ends with the list of tests the
pipeline doubts (tests that fail because the code may be wrong), which is the
only part a person needs to read.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final


@dataclass(frozen=True)
class Step:
    id: str
    title: str
    what: str
    # Whether the step calls the model (context packing and the trust scan alone don't).
    calls_model: bool = True


STEPS: Final[tuple[Step, ...]] = (
    Step(
        "spec",
        "Spec list",
        "Turn the spec, ticket or the code's docstrings into a numbered list of behaviours.",
    ),
    Step(
        "context",
        "Context packing",
        "Give the model the file, its public names and the tests that already import it.",
        calls_model=False,
    ),
    Step(
        "examples",
        "Examples",
        "Show one or two existing tests from the project so new tests match its style.",
        calls_model=False,
    ),
    Step("write", "Write", "Write one test file covering every behaviour on the list."),
    Step(
        "run_repair",
        "Run and repair",
        "Run the tests; for each failure decide whether the test or the code is wrong. "
        "Wrong tests are fixed; tests that show a likely bug stay red and are listed as doubts.",
    ),
    Step(
        "trust",
        "Trust checks",
        "Find tests with no assertion, constant assertions, new skips and swallowed errors, "
        "and fix them (calls the model only when something is found).",
    ),
    Step(
        "probe",
        "Probe",
        "Optional (--probe), in no level: read the code for the inputs writers skip (odd "
        "values, two options at once, near-miss negatives, machine-dependent constants) and "
        "add tests for them; pytest.raises without match= is fixed too.",
    ),
    Step("self_review", "Self-review", "Reread the tests against the spec list and fill the gaps."),
    Step(
        "reviewer",
        "Reviewer model",
        "A second model (or a second role) names bugs that would slip past the tests; "
        "the writer adds tests for them.",
    ),
    Step("coverage", "Coverage", "Add tests for the lines and branches no test runs."),
    Step(
        "mutation",
        "Planted bugs",
        "Plant small bugs in the code and add tests for the ones no test catches "
        "(only half of the planted bugs; the other half is kept for the score).",
    ),
    Step(
        "attempts",
        "More attempts",
        "Write two more suites from scratch and keep the tests from them that catch bugs "
        "the suite misses.",
    ),
    Step(
        "second_round",
        "Second round",
        "Run the reviewer, coverage and planted-bug steps once more on what is left "
        "(skipped when nothing is left to catch).",
    ),
    Step(
        "raise_bar",
        "Raise the bar",
        "Loop: add tests for the planted bugs still caught by nothing; once none are left, plant "
        "harder ones (boundaries moved both ways, min and max swapped, rounding dropped, "
        "fallbacks and filters removed) and ask for tricky inputs (rounding, empty, huge, "
        "negative). Stops when nothing is left to catch or a round adds nothing.",
    ),
)

STEP_IDS: Final[tuple[str, ...]] = tuple(step.id for step in STEPS)
# Steps no level includes: added on request (--probe), so the levels' curve keeps its meaning.
OPTIONAL_STEPS: Final[frozenset[str]] = frozenset({"probe"})
LEVEL_STEP_IDS: Final[tuple[str, ...]] = tuple(s for s in STEP_IDS if s not in OPTIONAL_STEPS)
STEPS_BY_ID: Final[dict[str, Step]] = {step.id: step for step in STEPS}


@dataclass(frozen=True)
class Level:
    name: str
    title: str
    when: str
    steps: tuple[str, ...]


def _upto(last: str) -> tuple[str, ...]:
    return LEVEL_STEP_IDS[: LEVEL_STEP_IDS.index(last) + 1]


LEVELS: Final[tuple[Level, ...]] = (
    Level(
        "write",
        "Write and fix",
        "every commit: write the tests, run them, fix the wrong ones",
        _upto("trust"),
    ),
    Level(
        "review",
        "Review and coverage",
        "pull requests: adds a second look and tests for lines nothing runs",
        _upto("coverage"),
    ),
    Level(
        "bug-hunt",
        "Planted-bug hunt",
        "before a release: plants small bugs and adds tests for the ones that slip through",
        _upto("second_round"),
    ),
    Level(
        "raise-bar",
        "Reach 100, then raise the bar",
        "the most you can get: keeps planting harder bugs and tricky inputs until nothing "
        "slips through",
        LEVEL_STEP_IDS,
    ),
)
LEVEL_NAMES: Final[tuple[str, ...]] = tuple(level.name for level in LEVELS)
LEVELS_BY_NAME: Final[dict[str, Level]] = {level.name: level for level in LEVELS}
DEFAULT_LEVEL: Final[str] = "review"
# The first names (2026-12-04), still accepted everywhere a level is read.
OLD_NAMES: Final[dict[str, str]] = {"quick": "write", "balanced": "review", "max": "bug-hunt"}


def canonical(name: str | None) -> str:
    """A level name as it is today (``max`` -> ``bug-hunt``); unknown names unchanged."""
    text = (name or "").strip()
    return OLD_NAMES.get(text.lower(), text.lower() if text.lower() in LEVELS_BY_NAME else text)


# Where to score a run: the end of each level it reaches.
LEVEL_ENDS: Final[dict[str, str]] = {level.steps[-1]: level.name for level in LEVELS}


class LevelError(ValueError):
    """An unknown level or step name."""


def resolve_steps(level: str | None, steps: str | None) -> tuple[str, tuple[str, ...]]:
    """``(level name, steps)`` from ``--quality`` and ``--steps``.

    ``--steps`` (comma-separated ids) wins and gives level ``custom``; the steps
    still run in the pipeline's order, and ``write`` is always included.
    """
    if steps:
        wanted = {part.strip() for part in steps.split(",") if part.strip()}
        unknown = sorted(wanted - set(STEP_IDS))
        if unknown:
            raise LevelError(
                f"unknown step(s) {', '.join(unknown)}; pick from {', '.join(STEP_IDS)}"
            )
        wanted.add("write")
        return "custom", tuple(step for step in STEP_IDS if step in wanted)
    name = canonical(level or DEFAULT_LEVEL)
    if name not in LEVELS_BY_NAME:
        raise LevelError(f"unknown quality level {name!r}; pick from {', '.join(LEVEL_NAMES)}")
    return name, LEVELS_BY_NAME[name].steps


def describe_levels() -> list[dict[str, object]]:
    """Every level with its steps, for ``--plan`` and the API."""
    return [
        {
            "name": level.name,
            "title": level.title,
            "when": level.when,
            "steps": list(level.steps),
        }
        for level in LEVELS
    ]


def with_probe(steps: tuple[str, ...]) -> tuple[str, ...]:
    """*steps* plus the probe step, in the pipeline's order."""
    wanted = {*steps, "probe"}
    return tuple(s for s in STEP_IDS if s in wanted)


def describe_steps() -> list[dict[str, object]]:
    return [
        {"id": s.id, "title": s.title, "what": s.what, "calls_model": s.calls_model} for s in STEPS
    ]
