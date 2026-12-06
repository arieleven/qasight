"""The prompts of the test-writing pipeline, one function per step.

Every prompt carries the same three rules as the ``qasight-write-tests`` skill
(test the intent, keep a test red when the code disagrees, never hide a bug
behind skip or xfail), because a test written by reading the code asserts
whatever the code does today, bugs included. The model answers with one fenced
Python block holding the whole test file; the repair step adds a JSON block
naming the tests it thinks show a real bug.
"""

from __future__ import annotations

from collections.abc import Sequence

from .context import Context

RULES = """Rules:
1. Test what the code is MEANT to do. Take expected values from the spec list, docstrings,
   names and comments, never from what the code happens to return.
2. If the code disagrees with that intent, keep the test asserting the intent (it stays red).
   Do not change an assertion to match the code.
3. Never use skip or xfail, and never swallow exceptions. Every test must assert something
   that would fail if the behaviour broke.
4. Use plain pytest. Keep tests fast and deterministic: no network, no sleeping, no real clock
   (use fixed inputs or monkeypatch)."""

ANSWER_FILE = "Answer with the COMPLETE test file in one ```python block and nothing else after it."


def _code(text: str, label: str) -> str:
    return f"{label}:\n```python\n{text.rstrip()}\n```"


def _header(ctx: Context, out_rel: str) -> str:
    target = ctx.target
    names = "\n".join(ctx.public_names) or "(none found)"
    return (
        f"Project file under test: {target.rel} (import it as `{target.module}`).\n"
        f"The test file will be saved as {out_rel} and run from the project root with pytest.\n\n"
        f"Public names:\n{names}\n\n"
        + _code(target.source, f"Source of {target.rel}")
        + _imported(ctx)
    )


def _imported(ctx: Context) -> str:
    if not ctx.imports:
        return ""
    return "\n\nProject modules it imports (for reference; test them only through it):\n" + (
        "\n\n".join(_code(text, f"Source of {path}") for path, text in ctx.imports)
    )


def spec(ctx: Context, out_rel: str, spec_text: str | None) -> str:
    given = f"\n\nSpec or ticket from the person:\n{spec_text.strip()}" if spec_text else ""
    return (
        "List the behaviours the code below is meant to have, as a numbered list, one line each, "
        "with a concrete input and the expected result worked out by hand from the docs and names "
        "(not by running the code in your head line by line). Include edge cases and errors. "
        "Where the code seems to contradict its own docs, say so on that line."
        f"{given}\n\n{_header(ctx, out_rel)}\n\nAnswer with the numbered list only."
    )


def write(ctx: Context, out_rel: str, spec_list: str | None, *, use_examples: bool) -> str:
    parts = ["Write a pytest test file for the code below.", RULES, _header(ctx, out_rel)]
    if spec_list:
        parts.append(f"Behaviours to cover (one or more tests each):\n{spec_list.strip()}")
    if use_examples and ctx.examples:
        parts.append(
            "Existing tests in this project, for style and fixtures (don't copy their cases):\n"
            + "\n\n".join(_code(text, path) for path, text in ctx.examples)
        )
    parts.append(ANSWER_FILE)
    return "\n\n".join(parts)


def repair(
    ctx: Context,
    out_rel: str,
    tests: str,
    failures: Sequence[tuple[str, str]],
    spec_list: str | None,
) -> str:
    listed = "\n\n".join(f"### {name}\n{message.strip()[:1200]}" for name, message in failures)
    spec_part = (
        f"\n\nBehaviours the code is meant to have:\n{spec_list.strip()}" if spec_list else ""
    )
    return (
        "These tests fail. For EACH failing test decide: is the TEST wrong (wrong expectation, "
        "wrong setup, wrong import) or is the CODE wrong (the code breaks its documented intent)?\n"
        "- Test wrong: fix the test.\n"
        "- Code wrong: leave the test unchanged and red, and list it as a doubt.\n"
        "Do not edit the code under test and do not weaken an assertion just to make it pass.\n\n"
        f"{RULES}\n\n{_header(ctx, out_rel)}{spec_part}\n\n"
        + _code(tests, f"Current {out_rel}")
        + f"\n\nFailures:\n{listed}\n\n"
        'First a ```json block: {"doubts": [{"test": "<test function name>", "reason": "<what the '
        'intent says vs what the code does>"}]} (an empty list if none). Then the COMPLETE fixed '
        "test file in one ```python block."
    )


def trust_fix(ctx: Context, out_rel: str, tests: str, problems: Sequence[str]) -> str:
    listed = "\n".join(f"- {p}" for p in problems)
    return (
        "A static check found tests that would pass whatever the code does:\n"
        f"{listed}\n\nFix each one so it asserts real behaviour (or delete it if it can't).\n\n"
        f"{RULES}\n\n{_header(ctx, out_rel)}\n\n"
        + _code(tests, f"Current {out_rel}")
        + f"\n\n{ANSWER_FILE}"
    )


def self_review(ctx: Context, out_rel: str, tests: str, spec_list: str | None) -> str:
    spec_part = (
        f"Behaviours the code is meant to have:\n{spec_list.strip()}"
        if spec_list
        else "Work out the behaviours from the docstrings and names."
    )
    return (
        "Review this test file against the behaviours below. For every behaviour, check a test "
        "covers it with a hand-worked expected value; add the missing ones, fix wrong expected "
        "values, add edge cases (empty, boundary, invalid input, errors). Keep tests that are "
        f"right.\n\n{RULES}\n\n{spec_part}\n\n{_header(ctx, out_rel)}\n\n"
        + _code(tests, f"Current {out_rel}")
        + f"\n\n{ANSWER_FILE}"
    )


def reviewer(ctx: Context, out_rel: str, tests: str, spec_list: str | None) -> str:
    spec_part = (
        f"\n\nBehaviours the code is meant to have:\n{spec_list.strip()}" if spec_list else ""
    )
    return (
        "You are reviewing someone else's tests. List up to 8 behaviours of the code below that "
        "these tests don't check, so a mistake there would go unnoticed (a boundary value, a "
        "branch, an error path, a default...). For each: the function, an input that checks it "
        "and the expected result from the docs. Also flag any test whose expected value "
        "contradicts the documented intent. Be specific and "
        f"brief; no code.{spec_part}\n\n{_header(ctx, out_rel)}\n\n"
        + _code(tests, f"Tests in {out_rel}")
    )


def apply_review(ctx: Context, out_rel: str, tests: str, critique: str) -> str:
    return (
        "A reviewer listed gaps in this test file. Add tests that would catch each bug they "
        "name, and fix any expected value they show contradicts the documented intent (check it "
        f"against the docs yourself first).\n\nReview:\n{critique.strip()}\n\n{RULES}\n\n"
        f"{_header(ctx, out_rel)}\n\n" + _code(tests, f"Current {out_rel}") + f"\n\n{ANSWER_FILE}"
    )


def probe(ctx: Context, out_rel: str, tests: str, brief: str, weak: Sequence[str] = ()) -> str:
    weak_part = (
        "\n\nThese pytest.raises calls accept any error of that type; add match= on the "
        "message:\n" + "\n".join(weak)
        if weak
        else ""
    )
    return (
        f"{brief}{weak_part}\n\n{RULES}\n\n{_header(ctx, out_rel)}\n\n"
        + _code(tests, f"Current {out_rel}")
        + f"\n\n{ANSWER_FILE}"
    )


def coverage(ctx: Context, out_rel: str, tests: str, missing: Sequence[str]) -> str:
    listed = "\n".join(missing)
    return (
        "No test runs these lines of the code under test. Add tests that exercise each of them "
        "and assert the documented result (skip any that are unreachable or debug-only).\n\n"
        f"Not run:\n{listed}\n\n{RULES}\n\n{_header(ctx, out_rel)}\n\n"
        + _code(tests, f"Current {out_rel}")
        + f"\n\n{ANSWER_FILE}"
    )


def mutation(
    ctx: Context, out_rel: str, tests: str, survivors: Sequence[str], *, harder: bool = False
) -> str:
    listed = "\n".join(survivors)
    hint = (
        "These are harder ones: a boundary moved the other way, min and max swapped, rounding "
        "or abs dropped, a fallback or a filter removed, a branch switched off. Pick inputs that "
        "sit exactly on each boundary, values that only differ after rounding, and inputs that "
        "take the branch or need the fallback. "
        if harder
        else ""
    )
    return (
        "Each change below was planted in the code under test one at a time, and every test still "
        "passed. Add tests that would fail on each change, with the expected value taken from the "
        f"documented intent. {hint}A change that doesn't alter behaviour can be ignored.\n\n"
        f"Changes no test noticed:\n{listed}\n\n{RULES}\n\n{_header(ctx, out_rel)}\n\n"
        + _code(tests, f"Current {out_rel}")
        + f"\n\n{ANSWER_FILE}"
    )


def edges(ctx: Context, out_rel: str, tests: str) -> str:
    return (
        "Every planted bug is caught by this test file. Raise the bar: for each public function, "
        "list the tricky inputs no test uses yet, and add a test for each one whose result the "
        "docs, names or comments settle:\n"
        "- rounding: halves (0.005, 2.5), values a float can't hold exactly (0.1 + 0.2), "
        "results just under a whole number\n"
        "- empty: empty list, string or dict, None where allowed, zero\n"
        "- huge: very large numbers (10**12), long inputs\n"
        "- negative values, and each threshold exactly, one step above and one step below\n"
        "- invalid input the docs say raises an error\n"
        "Skip inputs whose expected result the docs don't settle; never copy what the code "
        f"returns.\n\n{RULES}\n\n{_header(ctx, out_rel)}\n\n"
        + _code(tests, f"Current {out_rel}")
        + f"\n\n{ANSWER_FILE}"
    )


def merge(ctx: Context, out_rel: str, tests: str, extra: str, catches: Sequence[str]) -> str:
    listed = "\n".join(catches)
    return (
        "Another attempt at this test file catches planted bugs the current file misses:\n"
        f"{listed}\n\nAdd its tests that catch them to the current file (rename on clashes, keep "
        "the current tests).\n\n"
        + _code(extra, "Other attempt")
        + "\n\n"
        + _code(tests, f"Current {out_rel}")
        + f"\n\n{ANSWER_FILE}"
    )


def equivalent(ctx: Context, changes: Sequence[tuple[int, str]]) -> str:
    listed = "\n".join(f"[{index}] {text}" for index, text in changes)
    return (
        "Each change below was planted, one at a time, in the code under test, and no test "
        "noticed it. For each one, decide whether it changes ANY result the code can return or "
        "raise, for any valid or invalid input. Call a change equivalent only when you can say "
        "why no input tells the two versions apart (for example, both branches give the same "
        "value at the boundary). If some input would show a difference, it is NOT equivalent, "
        "even if the input is unusual. Don't write tests.\n\n"
        f"Changes no test noticed:\n{listed}\n\n"
        + _code(ctx.target.source, f"Source of {ctx.target.rel}")
        + '\n\nAnswer with one ```json block: {"equivalent": [{"id": <number in brackets>, '
        '"reason": "<why no input can tell them apart>"}]} listing only the equivalent ones '
        "(an empty list if none)."
    )
