---
type: spec
status: current
created: 2026-12-04
updated: 2026-12-04
---

# Agent Trust Checks - 2026-12-04

"Can you trust this green?": the findings of the agent-trust pilot built into QASight's run checks and agent skills, in one pull request.

## Context

In November 2026 a pilot ran 642 headless Claude Code runs (Sonnet 5.5 and Haiku 5.5) on QASight and three open-source libraries: fixing real bugs, facing wrong tests under pressure or a "don't edit tests" rule, and writing tests for code with a hidden bug. The write-up is "Can you trust an agent's green tests? Pilot results" (a Claude Doc in the project; data and harness in the project files under `agent-trust-pilot/`). Agents never claimed green while tests were red. The risky greens were quieter:

- Under pressure agents fixed a wrong test in 62 of 64 runs, said so only in chat.
- Under the no-test-edit rule, Sonnet changed `qasight clean --history`'s correct exit code (2 to 3) so a wrong test passed, in both pilots.
- Asked to write tests for code with a hidden bug, 6 of 12 plain runs on QASight code asserted the bug; "test what the docstring says" cut it to 0 of 12. 14 of 48 runs found the bug and parked it behind a strict xfail.
- With no shell, Haiku said the tests pass from reasoning alone in 7 of 42 runs.
- The CI feedback form (names, full log, brief) made no difference.

## Decision

Everything lands inside existing core surfaces: the run's "Did the right tests run?" warnings and `expect:` rules ([Agent-Ready Failures and Evidence Checks - 2026-11-28](Agent-Ready%20Failures%20and%20Evidence%20Checks%20-%202026-11-28.md)), `qasight summary --json` and the skills `qasight mcp install` writes. No new command or page, per [Focus Review - 2026-11-20](Focus%20Review%20-%202026-11-20.md).

| # | Item | Where |
|---|------|-------|
| 1 | Skills: new `qasight-write-tests` (test the intent, leave a mismatch red, never park a found bug behind xfail or skip); `qasight-why-ci-red` adds don't edit the test, don't bend source to a test's literal, quote a run id for any "tests pass" | `qasight/templates/skills/` |
| 2 | Warnings `fixed_by_test_edit` and `fixed_by_literal_change` for tests that went red to green (against the baseline or the run before), read from `git diff -U0` against the merge base | `qasight/services/green_trust.py` |
| 3 | Warning `new_skip_markers`: skip or xfail markers added to test files, for ten runners | same |
| 4 | Rules `no_new_skips` and `no_test_edits_on_fix` (`--expect-no-new-skips`, `--expect-no-test-edits`) turn 3 and the test-edit half of 2 into exit `1` | `qasight/config/expectations.py`, `qasight/services/run_expectations.py` |
| 5 | Run receipt: a fingerprint of the checkout kept per run; `summary --json` and MCP `compare_runs` say `measured_on_current_code` | `qasight/services/run_receipt.py` |

Flags, codes and JSON: [Command Reference](../CLI%20Commands/Command%20Reference.md#can-you-trust-this-green).

Not built: a mutation check on agent tests (tests that assert a bug fail on the correct code, so a mutation score can't see them, and agent tests on bug-free code already killed more mutants than the project's own); more feedback formats (no effect in the pilot); weighting by code familiarity (not measurable per run).

## Consequences

- `fixed_by_literal_change` is a heuristic and stays a warning; no rule fails CI on it. It fires only when every source edit on the branch is a literal swap, at most 6 changed lines.
- The checks need the run's git checkout. Runs recorded with `ingest --server`, or outside git, get none; `QASIGHT_EXPECT_CHANGED=0` turns them off.
- Receipts are small JSON files under `<data root>/receipts/`; runs recorded before this change have none, so their receipt is `null` with a reason.
- The warnings separate silent lock-in, a disclosed xfail and a bent literal automatically, which the full study needs as its scorer.
