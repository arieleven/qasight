---
name: qasight-triage-flaky
description: Triage a flaky test with this project's QASight run history - its pass/fail pattern, flaky category, top errors and cost - and recommend fix, quarantine or escalate. Use when asked about a flaky, intermittent or unstable test.
---

<!-- Added by `qasight mcp install`. Edit freely: it never overwrites this file. -->

# Triage this flaky test

QASight keeps every run of this project, so a flaky test's whole record is available.
Use the `qasight` MCP tools when they are connected; otherwise the CLI with `--json`.

## Steps

1. Find the test and confirm it is flaky.
   - MCP: `flaky_tests(cycle)`; CLI: `qasight flaky --cycle NAME --json`.
   - Each flaky test has `reasons` (passed on retry, passed and failed on one commit,
     flipped on a branch), a `category` with its evidence (timeout, network, concurrency,
     order dependency, randomness, time, async wait, resources, environment), its
     `history` (P/F per run) and what it cost (`red_runs`, `cost_minutes`).
   - A test in `broken` is not flaky: it fails every time. Treat it as a real failure.
2. Read its history: `test_history(cycle, test)` (or `qasight summary`-style output) gives
   each run's status, duration, branch and message. Look for a pattern: one branch, one
   environment, slow runs failing, failures after a given commit.
3. Read the errors: `get_failure(run_id, test)` on two or three failing runs. If they share
   a `group_id` it is one cause; `get_failure_group(group_id)` shows every test that fails
   the same way (several tests failing alike points at shared state or infrastructure).
4. Decide, and say why:
   - **Fix** when the cause is in the test or the code and you can see it. Name the file,
     the function and the change.
   - **Quarantine** (`qasight quarantine add`, or `quarantine:` in qasight.yaml with a
     reason and owner) when it costs a lot and the fix isn't clear yet. QASight releases
     it after clean runs.
   - **Escalate** when the cause is outside the test: a service, the network, the CI
     machines. Say who or what to ask.

## Fixing

Fix the root cause. Never raise a timeout, add a retry or a sleep, or loosen an assertion
to make the test pass; that hides the bug the test found. If the right fix is a wait,
wait for the condition (the element, the response, the job), not for a fixed time. After
the fix, run the test several times on the same commit
(`qasight run --cycle NAME --test "TEST"` in a loop, or `--repeat-new N` for a new test)
to show it is stable.
