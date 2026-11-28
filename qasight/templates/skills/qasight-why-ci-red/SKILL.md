---
name: qasight-why-ci-red
description: Explain why the tests or CI are red using this project's QASight run history, labelling each failure as a new regression, flaky, a known cause or infrastructure, with the command to rerun it. Use when asked why CI, a build or the tests failed.
---

<!-- Added by `qasight mcp install`. Edit freely: it never overwrites this file. -->

# Why is CI red?

QASight records every test run of this project. Answer from that history, not by
rereading the whole CI log. Use the `qasight` MCP tools when they are connected; the
same answers come from the CLI with `--json` (on by itself inside Claude Code).

## Steps

1. Find the failing run.
   - MCP: `failing_tests(cycle)` (cycle names: `list_cycles`), or `get_run(run_id)`.
   - CLI: `qasight runs show latest --json` (add `--cycle NAME` if there are several).
2. Group the failures by cause. Each failure has a `group_id`: failures that share one
   failed the same way, so explain the group once, with its count.
3. For each group, read one failure's brief before anything else.
   - The list already carries `briefs` for the first few causes.
   - Otherwise MCP `get_failure(run_id, test)`, or `qasight runs failure "TEST" --run RUN`.
   - The brief has the error, the stack frames with library frames folded, the source at
     the raise and the log's head, first error and tail. Ask for `raw=true` / `--raw`,
     `search_log` / `qasight runs log --grep` or `log_range` only when the brief isn't enough.
4. Label each group with one of:
   - **New regression**: `new: true` (it passed on the baseline, the PR's target branch).
     Name the change that most likely broke it.
   - **Flaky**: `flaky: true`, or `get_failure_group(group_id)` shows it failing and
     passing across runs. Check `flaky_tests(cycle)` for its reasons and category.
   - **Known cause**: `cause` is set (someone marked it). Repeat the cause and its note.
   - **Infrastructure**: refused connections, DNS, a full disk, out of memory, a missing
     service (`suggested_cause: environment`). Say what to fix in the environment.
   - **Still failing**: not new, `failing_runs` above 1. Say since which run.
5. Give the rerun command from `rerun_commands` for what the person should run next.

## Report

Lead with one sentence: how many failures, how many distinct causes, and whether any are
new. Then one short paragraph per cause: label, the tests (count), the error line, the
file and function it points to, and the next step. Cite test ids and `path:line` from the
brief; don't describe a cause the evidence doesn't show.

## Fixing

If you go on to fix a failure, fix the root cause. Never raise a timeout, add a retry,
loosen an assertion, skip or quarantine a test to make CI green, unless the person asks
for exactly that.
