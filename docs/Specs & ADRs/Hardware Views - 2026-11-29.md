---
type: spec
status: current
created: 2026-11-29
updated: 2026-11-29
---

# Hardware Views - 2026-11-29

Hardware as first-class metadata: every result knows what it ran on, every view can be filtered by it, and three new views answer the questions a storage or hardware test lab asks first.

## Context

QASight already recorded a run's environment (`--env hardware=gen4`, [Test Labels, Environments and Releases - 2026-11-02](Test%20Labels,%20Environments%20and%20Releases%20-%202026-11-02.md)) and leased lab machines ([Shared Resource Pools](../Processes%20&%20Guides/Shared%20Resource%20Pools.md)). What a hardware lab could not do:

- Say which **node** a single test ran on when one run spans many machines; the leased machine was not stored with the run.
- **Search** runs and flaky tests by hardware.
- Tell a bad machine from a flaky test: a test failing on `node-07` and passing on `node-03` looked flaky.
- See **which release ran on which hardware**, and which combinations nobody ran.
- Compare **performance numbers** (throughput, IOPS, latency) release over release on the same hardware.
- Merge results from labs in several sites.

## Decision

| # | Item | Where |
|---|------|-------|
| 1 | **Dimensions**: a result's keys are its run environment, the machine its stage leased (`<pool>=<item>`, now stored on each stage), and its own JUnit properties with a machine-like name or `env.<key>`; the test's own key wins. `pytest --qasight` records a leased machine per test as `env.<pool>` | `qasight/services/dimensions.py`, `engine/executor.py`, `pytest_plugin.py` |
| 2 | **`--where KEY=VALUE`** (commas mean "or", `*` globs) on `qasight flaky`, `hardware`, `matrix`, `perf`, the run list API and MCP; `;` between keys in the API | `dimensions.parse_where`, `read_model.list_run_sessions` |
| 3 | **Flaky per machine**: outcomes are compared only within the same dimensions, so a test that fails on one node and passes on another is hardware-specific, not flaky | `flaky_service.observation` |
| 4 | **`qasight hardware`**: pass rate, failures, flaky and suspects per value of a key, tests that fail only on one value, a daily pass-rate curve | `qasight/services/hardware_health.py` |
| 5 | **`qasight matrix`**: pass rate per release x hardware (any two keys), with expected cells never run shown as missing | `qasight/services/matrix.py` |
| 6 | **`qasight perf`**: `metric.<name>` properties as numbers; each release compared with the median of earlier releases on the same environment, counting changes over a threshold and twice the median absolute deviation; fio JSON import | `qasight/services/perf_metrics.py`, `qasight/reporting/fio_import.py` |
| 7 | **Sites**: `TESTO_SITE` adds `site=<it>` to every run (Python CLI and `qasight-upload`); one central server for all sites | `services/run_environment.py`, `uploader/metadata.go` |
| 8 | **UI**: a Hardware page with Health, Matrix and Performance tabs; the suspect line is the only red one | `frontend/src/features/hardware/` |

Everything reads existing run history; no new tables. API: `GET /api/v1/analytics/hardware`, `/matrix`, `/perf`, `/perf/series`. MCP: `hardware_health`, `test_matrix`, `perf_regressions`. Flags: [Command Reference](../CLI%20Commands/Command%20Reference.md#qasight-hardware). `scripts/demo_storage_lab.py --dir DIR` writes a demo lab (27 runs of a system suite, 27 of a perf suite, a bad `node-07`, a gen3 cell never run, a write-latency regression).

## Consequences

- A result tagged with a node is grouped by its dimensions for flaky detection instead of by the run environment, so flaky counts on mixed-hardware cycles can drop: those tests were hardware-specific.
- Views read up to `--window` runs per cycle and each run's case file; fine for hundreds of runs, not for tens of thousands.
- Not built yet: store-and-forward uploads for sites that lose the link to the server, and per-site lease pools.
