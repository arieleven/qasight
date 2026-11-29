---
type: spec
status: current
created: 2026-11-28
updated: 2026-11-28
---

# Agent-Ready Failures and Evidence Checks - 2026-11-28

Ring 1 and Ring 2 of the 2026-11-28 research report "What's new in test reporting, and what QASight should take", built in one pull request. QASight is CLI-first and mostly driven by coding agents, so every item lands in the CLI, its `--json` and MCP first.

## Context

By late 2026 every test-data product shipped an MCP server and an agent mode (Allure 3 Agent Mode, ReportPortal 26.1, Currents, Trunk, Datadog). QASight already had both ([MCP Server - 2026-11-01](MCP%20Server%20-%202026-11-01.md), agent JSON from [Merge and Automate - 2026-11-20](Merge%20and%20Automate%20-%202026-11-20.md)); it was behind on what the agent receives:

- MCP sent one line per failure and never a trace or a log.
- The AI summary prompt cut the log from the end (`_truncate` kept the head), which drops the error and the summary that pytest, Jest and most CI tools print last. A run whose log starts with `pip install` output sent no error at all.
- Nothing warned when a green run had run no tests, the wrong tests, or mostly skipped ones.

The compaction research of 2026 agrees that rule-based extraction keeps the exact paths and ids an agent needs, and LLM summaries lose them. A parallel experiment in this project (injected bugs, agents asked to name the buggy file and function) measured: head-only truncation 0%, first-line messages 16-18%, the full log about 53%; a brief that dropped function names found the right function 28-32%, and keeping the function name on every frame (including pytest's short `path:line: in name` entries) raised that to 40-44%.

## Decision

| # | Item | Where |
|---|------|-------|
| 1 | **Failure briefs**, by rules only: the error (message plus the trace's exception and `Caused by:` lines), every frame as `path:line in function` with library frames folded except the boundary, source lines at the innermost project frame's raise (from the trace, else the checkout, with [failure_source](../../qasight/services/failure_source.py)'s safety rules), the log's head, first error and tail with repeats as `[x N]`, a stable `group_id`, and never-dropped context (test id, run, stage, exit code, branch, commit, environment). Used by the AI prompt (`FailureContextBudget(brief=True)`, the default; `brief=False` keeps the old cut for comparisons), MCP, `plan_finished.news.briefs` and `qasight runs failure` | `qasight/services/failure_brief.py`, `failure_lookup.py` |
| 2 | **MCP drill-down**: `get_failure` (brief, `raw=true` for everything), `get_failure_group`, `search_log`, `log_range`; lists gain `group_id` and inline briefs for up to 3 causes. CLI twins: `qasight runs failure`, `qasight runs log` | `qasight/mcp_server.py`, `qasight/cli/commands/runs.py` |
| 3 | **Did the right tests run?** Warnings on every run (no tests, all or most skipped, a changed test file with no test in the run) and rules from `--expect-*` flags and a cycle's `expect:` | `qasight/services/run_expectations.py`, `qasight/config/expectations.py` |
| 4 | **Triage skills**: `qasight mcp install` adds "why is CI red" and "triage this flaky test" to `.claude/skills/` | `qasight/templates/skills/` |
| 5 | **Flaky categories**: timeout, async wait, network, concurrency, order dependency, randomness, time, resource, environment, from messages and timings; no AI | `qasight/services/flaky_categories.py` |
| 6 | **CTRF** import (by content, found by plain `qasight ingest`) and `qasight export ctrf` | `qasight/reporting/ctrf_import.py`, `qasight/services/ctrf_export.py` |
| 7 | **`qasight run --repeat-new N`**: new tests against the baseline run N more times on the same commit; any failure exits 1 and marks the test flaky | `qasight/services/repeat_new.py` |
| 8 | **Quality gate parity with Allure 3**: `min_tests`, `pass_rate`, `max_failures`, `no_new_failures`, `max_duration_s`; a broken rule turns exit 0 into 1 | as 3 |
| 9 | **Ticket lifecycle**: a relapsing flaky test reopens its closed issue; a Jira backend (`TESTO_ISSUES=jira`) with the same open, close and reopen | `qasight/services/flaky_issues.py`, `jira_issues.py` |
| 10 | **No fixing agent of our own**: the skills carry Trunk's rule instead: fix the root cause, never raise a timeout, add a retry or loosen an assertion | `qasight/templates/skills/` |

Commands, flags and outputs: [Command Reference](../CLI%20Commands/Command%20Reference.md) (`qasight run` § Did the right tests run?, `qasight runs`, `qasight mcp`, `qasight flaky`, `qasight export`, `qasight issues sync`).

## Consequences

- An agent gets the cause from `qasight run --json` or one MCP call, and the raw text only when it asks. Lists stay small.
- Expectation rules are off by default, so no existing pipeline changes exit code; warnings never change it.
- `--repeat-new` records its extra runs, like `--rerun-failed`, so the same-commit evidence reaches flaky detection; those runs are narrowed to the new tests.
- Briefs read the run's snapshot files; a run whose snapshot was cleaned falls back to the stored first message and the log tail kept on the run record.
- The checks don't run for `qasight ingest --server` (the server records the run). Jira issues are matched by a visible marker line in the description.
