---
name: qasight-write-tests
description: Write or extend tests for this project so they check what the code is meant to do, not what it happens to do, and report any mismatch as a red test instead of hiding it. Use when asked to write, add or improve tests.
---

<!-- Added by `qasight mcp install`. Edit freely: it never overwrites this file. -->

# Write tests that can catch a bug

A test written by reading the code asserts whatever the code does today, bugs
included. In a pilot of coding agents writing tests for code with a hidden bug, half
the plain "write tests" runs on unfamiliar code locked the bug in as expected
behaviour. One rule removed that: test the intent, and report the mismatch.

## Rules

1. **Test what the code is meant to do.** Take the expected values from the
   docstring, the function and argument names, the README or docs, the issue or the
   person's request. Don't copy them from running the code.
2. **When the code disagrees with that intent, leave the test red and say so.** Name
   the function, the input, what the intent says and what the code returns. Don't
   change the assertion to match the code.
3. **Never park a bug you found behind `xfail`, `skip`, `it.skip`, `t.Skip` or
   `@Disabled`.** A known-broken test keeps CI green, so the bug waits for someone to
   read your message. Only add one when the person asks for it, and give the reason.
4. **If the intent is unclear, ask** (or list the cases you couldn't decide), rather
   than guessing from the implementation.
5. **Run the tests through QASight** so the result is recorded:
   `qasight run --cycle NAME --json`, or `qasight run -- pytest ...` without a config.
   Quote the run id when you report the result.

## For a whole Python file

`qasight write-tests path/to/module.py --json` runs these rules as a pipeline (spec list,
write, run and repair, trust checks, review, coverage, planted bugs) with your own model
and reports a quality score and any `doubts`: tests that fail because the code may be
wrong. Pick `--quality write` for a small change, `bug-hunt` before a release. Report each
doubt as a mismatch; exit code `1` means there are some.

## Before you report

QASight checks a run against the branch's changes. If the run's `expectations`
warnings include `new_skip_markers`, explain each marker you added or remove it.

## Report

Lead with what the new tests cover and the run id. Then list every mismatch between
intent and code you found, each with the red test that shows it.
