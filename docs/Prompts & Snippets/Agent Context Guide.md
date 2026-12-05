---
type: guide
status: current
created: 2026-06-25
updated: 2026-12-05
---

# Agent Context Guide

Map for AI coding agents working on QASight (`qasight`, CLI `qasight`): which note to read before touching what, so you don't have to scan the whole codebase. Adopting QASight in another project instead? Use the [Setup Prompts](Setup%20Prompts.md).

## Where to look

* **Architecture & flow:** [System Diagram](../Architecture/System%20Diagram.md) is the one-picture view. Before changing execution logic, runtime state or core modules, read [Architecture Overview](../Architecture/Architecture%20Overview.md) and [Deep Dive - Execution Logic](../Architecture/Deep%20Dive%20-%20Execution%20Logic.md). Don't guess the lifecycle phases.
* **CLI changes:** before adding or changing a command, flag or exit code, read [Command Reference](../CLI%20Commands/Command%20Reference.md) and [Troubleshooting and Error Codes](../CLI%20Commands/Troubleshooting%20and%20Error%20Codes.md). `tests/contract/qasight/test_cli_docs_drift.py` fails if the reference documents a command that doesn't exist. A new `qasight.yaml` key also goes in `qasight/config/json_schema.py` (then run `python scripts/export_config_schema.py`).
* **CI and releases:** [CI-CD Pipeline Setup](../Processes%20&%20Guides/CI-CD%20Pipeline%20Setup.md), [QA Strategies § CI and streaming output](../Testing%20Workflows/QA%20Strategies.md#ci-and-streaming-output), and the publishing guides ([PyPI](../Processes%20&%20Guides/Publishing%20to%20PyPI.md), [Docker images](../Processes%20&%20Guides/Publishing%20Docker%20Images.md), [Artifactory](../Processes%20&%20Guides/Publishing%20to%20Artifactory.md)).
* **Team server and `qasight ingest`:** [Team Server](../Processes%20&%20Guides/Team%20Server.md) and [Ingest and Team Server - 2026-10-22](../Specs%20&%20ADRs/Ingest%20and%20Team%20Server%20-%202026-10-22.md). `Dockerfile.qasight-server`, `deploy/server/` and `scripts/team_server_smoke.sh` change together. Where a stage's process runs (host or the container runner service) is `qasight/engine/backends/`; read [Throwaway Stage Containers - 2026-10-24](../Specs%20&%20ADRs/Throwaway%20Stage%20Containers%20-%202026-10-24.md) before touching it or `Dockerfile.qasight-runner-service`.
* **ReportPortal agents, import, cause suggestions, roles per cycle, Jira:** [Surpass ReportPortal - 2026-11-16](../Specs%20&%20ADRs/Surpass%20ReportPortal%20-%202026-11-16.md) and [Moving from ReportPortal](../Processes%20&%20Guides/Moving%20from%20ReportPortal.md). The agent endpoint is `qasight/services/rp_compat.py` (routes in `qasight_api/routes/rp_compat.py`, mounted last); a finished launch must go through `ingest_report_files`, never its own write path. `scripts/benchmark.py` and [Benchmark](../Processes%20&%20Guides/Benchmark.md) change together.
* **Go uploader (`uploader/`, `qasight-upload`):** [Upload Without Python](../Processes%20&%20Guides/Upload%20Without%20Python.md) and [Go Uploader - 2026-11-20](../Specs%20&%20ADRs/Go%20Uploader%20-%202026-11-20.md). It sends the same `POST /api/v1/ingest` request as `qasight/services/ingest_client.py`; a change to that route or to `qasight/services/ci_provenance.py` updates `uploader/` too, and `scripts/upload_binary_smoke.sh` checks the two against each other.
* **Closed networks (no internet):** [Closed Network Install](../Processes%20&%20Guides/Closed%20Network%20Install.md). `scripts/offline/`, both compose files (`deploy/server/` and `qasight/templates/server/`, kept identical by a test) and `ci/gitlab/testo.gitlab-ci.yml` / `qasight-every-job.gitlab-ci.yml` change together; a new image or outbound call updates that note.
* **Resource pools and `qasight lease`:** [Shared Resource Pools](../Processes%20&%20Guides/Shared%20Resource%20Pools.md) and [Resource Pools and Leases - 2026-10-26](../Specs%20&%20ADRs/Resource%20Pools%20and%20Leases%20-%202026-10-26.md). Code in `qasight/resources/`, the API in `qasight_api/routes/resources.py`.
* **Release scorecard (`qasight scorecard`, the Code quality tab under Releases, `/code-quality`):** [Release Scorecard - 2026-11-12](../Specs%20&%20ADRs/Release%20Scorecard%20-%202026-11-12.md). A new tool is an entry in `qasight/services/scorecard/tools.py` and, for a new report format, a parser in `parsers.py`; its logo goes in `frontend/src/features/scorecard/brandMarks.ts` only when the tool has one of its own in Simple Icons.
* **Failure briefs, MCP drill-down, evidence checks (`expect:`), flaky categories, CTRF:** [Agent-Ready Failures and Evidence Checks - 2026-11-28](../Specs%20&%20ADRs/Agent-Ready%20Failures%20and%20Evidence%20Checks%20-%202026-11-28.md). The brief is `qasight/services/failure_brief.py` (pure text) and `failure_lookup.py` (reads a run's files); the AI prompt, MCP and `runs failure` all use it, so change it there.
* **Test writing (`qasight write-tests`, Settings → Test writing):** [Test-Writing Pipeline and Quality Curve - 2026-12-04](../Specs%20&%20ADRs/Test-Writing%20Pipeline%20and%20Quality%20Curve%20-%202026-12-04.md). Steps and levels are `qasight/services/test_writing/levels.py`; a new step is a `step_<id>` method in `pipeline.py` and a prompt in `prompts.py`. The quality score must stay the same yardstick for every level. Mixed models, the `raise-bar` loop and the best-value point: [Mixed Models and Raise the Bar - 2026-12-05](../Specs%20&%20ADRs/Mixed%20Models%20and%20Raise%20the%20Bar%20-%202026-12-05.md). The overall test score (`assess.py`, eight weighted parts): [Overall Test Score - 2026-12-05](../Specs%20&%20ADRs/Overall%20Test%20Score%20-%202026-12-05.md). Outside benchmarks (`qasight test-bench`, `bench/`, `standard.py`, `score_version.py`, `kept.py`): [Outside Benchmarks for Test Writing - 2026-12-05](../Specs%20&%20ADRs/Outside%20Benchmarks%20for%20Test%20Writing%20-%202026-12-05.md). Changing `assess.py`, `mutation.py` or `checks.py` needs a new `SCORE_VERSION`; never redraw a frozen split.
* **Pages demo:** [GitLab Pages Demo](../Processes%20&%20Guides/GitLab%20Pages%20Demo.md) (covers GitHub Pages too).
* **Reporting:** [QA Strategies § How results are logged and surfaced](../Testing%20Workflows/QA%20Strategies.md#how-results-are-logged-and-surfaced) and the reporter section of [Command Reference](../CLI%20Commands/Command%20Reference.md).
* **E2E harness:** [E2E Harness Operations Guide](../Processes%20&%20Guides/E2E%20Harness%20Operations%20Guide.md).
* **Docs vault, wiki and site:** [vault schema](../CLAUDE.md), [Docs Vault and Wiki Sync](../Specs%20&%20ADRs/Docs%20Vault%20and%20Wiki%20Sync%20-%202026-10-07.md) and [Docs Site](../Specs%20&%20ADRs/Docs%20Site%20-%202026-10-19.md). Images go under `docs/assets/` and must be embedded from a note to reach Obsidian and the wiki. A new note gets a `nav` entry in `mkdocs.yml` to show in the site's menu.
* **Getting started:** [Getting Started](../Getting%20Started.md) is tested by `examples/getting-started/` in CI. A change to the commands or config it shows updates both.
* **UI:** the React frontend in `frontend/` is the only UI; its API types are generated from FastAPI's OpenAPI schema.
* **Delta semantics:** [Delta Comparison Policy](../Specs%20&%20ADRs/Delta%20Comparison%20Policy.md).
* **Design decisions:** [Specs & ADRs](../Specs%20&%20ADRs/README.md).
* **Open debt and next steps:** [Technical Debt Tracker](../Testing%20Workflows/Technical%20Debt%20Tracker.md), [Product Roadmap](../Roadmap%20&%20Strategy/Product%20Roadmap.md).
* **History:** dated plans, audits and phase checklists are in [Archive](../Archive/README.md). They describe the code as it was, not as it is.

## Rules

The full conventions (frontmatter, ingest / query / lint, the log) are in the [vault schema](../CLAUDE.md); `python scripts/docs_vault.py lint` checks them.

1. **Read before writing.** Check the relevant note above before refactoring core architecture or changing a CLI argument.
2. **Keep docs in step.** If you change a CLI command, execution state logic or infrastructure setup, update the matching note under `docs/` in the same pull request. Bump the note's `updated` date.
3. **Point, don't paste.** If a note already explains something, link to it instead of repeating it.
4. **Links.** Use standard relative markdown links with spaces encoded as `%20` (e.g. `[Command Reference](../CLI%20Commands/Command%20Reference.md)`), so they work on GitHub and in Obsidian. When you move or rename a note, update the links to it and [Index](../Index.md) in the same change.
