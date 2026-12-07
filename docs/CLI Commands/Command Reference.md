---
type: reference
status: current
created: 2026-06-25
updated: 2026-12-07
---

# Command Reference

Entry point: **`qasight`** (`pyproject.toml` → `qasight.cli.app:main`).

Parent index: [Index](../Index.md). Architecture: [Architecture Overview](../Architecture/Architecture%20Overview.md). Run lifecycle: [QA Strategies](../Testing%20Workflows/QA%20Strategies.md).

```bash
qasight --help        # the ten core commands
qasight help --all    # every command, grouped
qasight help --json   # every command, subcommand, alias and exit code, for coding agents
```

`qasight --help` shows only the core commands, in four panels: **Start** (`init`, `demo`, `doctor`), **Record** (`run`, `ingest`), **Understand** (`summary`, `flaky`, `ui`) and **Share** (`ci`, `mcp`). Every other command works the same and is listed by [`qasight help --all`](#qasight-help) under **More:** panels (understand, release gate, AI, reports and alerts, CI at scale, setup and team server, maintenance). Why: [Focus Review](../Specs%20&%20ADRs/Focus%20Review%20-%202026-11-20.md).

Old names that keep working and are not listed: `qasight try` (now [`qasight ci preview`](#qasight-ci-preview)), `qasight pool` (now [`qasight lease pools`](#qasight-lease-pools)), `qasight config-db` (now `qasight config db`), `qasight plans` and `qasight cycles` (now [`qasight doctor`](#qasight-doctor), which lists the cycles; `qasight cycles list/show` still work), `qasight diff` (now [`qasight summary --against`](#qasight-summary)), `qasight export-site` and `qasight badge` (now [`qasight export site`](#qasight-export) and `qasight export badge`) and `qasight version` (`qasight --version`).

### What happens without a flag

These need no option; each has a way to turn it off or override it. Why: [Merge and Automate - 2026-11-20](../Specs%20&%20ADRs/Merge%20and%20Automate%20-%202026-11-20.md).

| Behaviour | Override |
|-----------|----------|
| **The project is found from any subfolder**, like git: the nearest folder above with `qasight.yaml` (or `testosterone.yaml`), a `.testo/` folder, `testo_history.db` or `[tool.qasight]` in `pyproject.toml`. The search stops at a `.git` folder and at the home folder; with nothing found, the current folder is used. The history (`testo_history.db`) and `.testo/` live there | `-c`, `DATABASE_URL`, `TESTO_HOME` |
| **`--cycle` is never required** by `flaky`, `summary`, `split`, `watch`, `issues sync` and `quarantine add/remove`: the cycle is `$QASIGHT_CYCLE` (or `$TESTO_CYCLE`), else the only cycle in `qasight.yaml`, else the cycle of the newest recorded run. The choice is printed on stderr (`cycle: web (newest recorded run)`). With several cycles and no runs it is exit `2`, listing them | `--cycle` |
| **Each run and ingest ends with what's new**: new failures, still failing, fixed, newly flaky and slower tests against the previous run of the cycle, or `Nothing new since the previous run.` With `--ci`/`--json` the same block is the `news` field of `plan_finished` ([Troubleshooting](Troubleshooting%20and%20Error%20Codes.md)) | `TESTO_RUN_NEWS=0` or `settings: {run_news: false}` |
| **Coding agents get JSON**: with `CLAUDECODE=1` (set by Claude Code) or `QASIGHT_AGENT=1`, or `QASIGHT_OUTPUT=json`, the commands that take `--json` print JSON: `run` and `ingest` (NDJSON, `--json` is the same as `--ci`), `summary`, `flaky`, `runs`, `doctor`, `quarantine list`, `cycles list`, `ai status` | `QASIGHT_OUTPUT=text` |
| **In CI, `run` and `ingest` publish the result** (PR or MR comment, job summary, alerts: what [`qasight ci publish`](#qasight-ci-publish) does) once per run. Messages go to stderr; a publish failure never changes the exit code. The GitHub Action turns it off for its own steps and publishes once itself | `TESTO_PUBLISH=0` or `settings: {publish: false}` |
| **Project settings live in `qasight.yaml`** under `settings:` (see [`qasight config`](#qasight-config)); `QASIGHT_*` variables are read as their `TESTO_*` name | an exported `TESTO_*`/`QASIGHT_*` variable wins |

Extras: `pip install qasight` is the CLI with pytest, Playwright, `command` and `junit` stages. Add `[bdd]` for `behave` and `behavex` stages (Behave, BehaveX and Allure-Behave), `[api]` for the REST API and UI backend, `[db]` for Postgres or MySQL, `[metrics]` for InfluxDB, `[otel]` for [OpenTelemetry export](#qasight-otel), `[mcp]` for the [MCP server](#qasight-mcp). A `behave` stage without the extra fails with exit `3` and `executable not found: behave (... pip install 'qasight[bdd]')`.

---

## `qasight run`

Execute one cycle or all cycles from `qasight.yaml`.

```bash
qasight run --cycle sample-pytests
qasight run --cycle sample-pytests --ci
qasight run --cycle sample-pytests --stream
qasight run --cycle sample-pytests --workers 8 --force
```

### Options

| Flag | Short | Description |
|------|-------|-------------|
| `--cycle` | | Cycle name from `cycles:`; use `all` for every cycle (sorted), each trigger evaluated separately |
| `--plan` | `-p` | Deprecated alias for `--cycle` (hidden) |
| `--config` | `-c` | Path to `qasight.yaml` (default: discovery) |
| `--stream` | | Tail each stage stdout live (vs post-mortem Rich panel) |
| `--ci`, `--json` | | NDJSON events on stdout instead of Rich UI (on by itself for coding agents, see above) |
| `--no-persist` | | Skip optional run-history DB writes |
| `--no-report-db` | | Skip archiving cycle artifacts to report DB after run |
| `--async-report-db` | | Archive in background thread with join timeout; **ignored when `--ci` is set** |
| `--workers` | `-w` | Override parallel workers (e.g. BehaveX); 1 or more |
| `--force` | `-f` | Run even when trigger would skip the cycle |
| `--coverage` | | Code coverage report the tests write (repeatable): Cobertura or JaCoCo XML, LCOV, or a Go cover profile. Read when the stages finish; its line coverage is stored with the run and shown on the run page, the [PR comment](#qasight-report) and the [digest](#qasight-notify). A missing file only logs a warning. Not with `--cycle all` |
| `--env KEY=VALUE` | `$TESTO_ENV` | What the run tests on, repeatable (`--env browser=firefox --env os=linux`). Stored with the run as `browser=firefox, os=linux`; merged into `TESTO_ENV` (the flag wins on the same key), so the stages see it too. Without either, an Allure `environment.properties` in the results is used. Flaky detection, failing streaks and the test page keep environments apart. A flag without `=` is exit `2`. In CI, a run with no environment gets the runner's OS (`os=linux`) |
| `--release NAME` | `$TESTO_RELEASE` | The release the run tests (`2.3`, `v2.3.0-rc1`): letters, digits, `.`, `-`, `+` and `_`, up to 60. Stored with the run; the Releases page (`GET /api/v1/releases`) groups runs by it. Another character is exit `2`. A CI job that builds a git tag uses the tag when neither is set |
| `--test NAME`, `-t` | | Run only this test (repeatable): its name, full name or pytest node id. pytest stages get the node ids (or `-k` when the stage already names a path), Playwright `--grep ... --pass-with-no-tests`, Behave and BehaveX `--name`; every stage also gets Allure's test plan file in `ALLURE_TESTPLAN_PATH` (read by Allure's own adapters) and the names in `TESTO_SELECTED_TESTS`. A pytest stage that holds none of them counts as passed. The run records `selected_tests` and `selected_from`. Not with `--cycle all` (exit `2`) |
| `--rerun-failed RUN_ID` | | Run only the tests that failed in that recorded run, each in the stage it failed in; stages with none are skipped. A run that doesn't exist or has no failures is exit `2`. The run page's "Run these tests again" link does the same through `POST /api/v1/cycles/{cycle}/executions` with `rerun_failed` (or `tests`) |
| `--repeat-new N` | | After the run, run each test its baseline (a PR's target branch, else the run before on the branch) didn't have N more times (1-20, at most 50 tests), each as a recorded run on the same commit, and exit `1` if any of them fails once. The terminal lists unstable tests; `--ci` adds a `repeat_new` event (`tests`, `unstable`, `run_ids`). Same-commit failures also make the test flaky in the history. One cycle only, not with `-- COMMAND` or `--no-persist` (exit `2`) |
| `--expect-test NAME` | | This test must have run, not skipped (repeatable; name, full name or a part of either). See [Did the right tests run?](#did-the-right-tests-run) |
| `--expect-min-tests N` | | At least N tests ran (skipped ones don't count) |
| `--expect-pass-rate PCT` | | At least PCT percent of the tests that ran passed (0-100) |
| `--expect-max-failures N` | | At most N tests failed or broke |
| `--expect-no-new-failures` | | No test fails that passed on the run's baseline (a PR's target branch, else the run before) |
| `--expect-max-duration S` | | The run took at most S seconds |
| `--expect-no-new-skips` | | The branch adds no skip or xfail marker to a test file. See [Can you trust this green?](#can-you-trust-this-green) |
| `--expect-no-test-edits` | | No test went from red to green with its test file edited on the branch |

> [!warning] Roadmap flags — not implemented yet
> `--tag`, `--fail-fast`, `--dry-run` and `--reporter` were previously listed here but are **not present in `qasight/cli/commands/run.py`**. The API layer already accepts `fail_fast` and `reporter_override` on `POST /api/v1/cycles/{cycle}/executions` (surfaced in the React Run panel); the CLI flags remain roadmap items. (Doc corrected 2026-07-04 during the Phase 5 UI redesign.)

Only one run of a cycle uses its artifacts folder at a time. A second `qasight run` of the same cycle (another terminal, another CI job on the runner, the API) waits and says `another run of cycle 'x' is using ... (pid N); waiting for it to finish`; see [Engine Fixes - 2026-11-01](../Specs%20&%20ADRs/Engine%20Fixes%20-%202026-11-01.md).

### Any test command, no config

Everything after `--` is a test command to run instead of a cycle. QASight works out the runner, adds what it needs to write a result file into a new `.testo/wrap/<time>/` folder, runs the command with its normal output, and records the results as a run (as `qasight ingest` would). No `qasight.yaml` is needed; the exit code is the command's own.

```bash
qasight run -- pytest -q tests                # adds --junitxml
qasight run -- npm test                       # a Jest / Vitest / Playwright script: npm gets `--` and the flags
qasight run --cycle api -- go test ./...      # adds -json, prints the usual text, keeps the JSON
qasight run -- ./mvnw -B test                 # Surefire XML written during the run
```

| Runner (also through `npx`, `uv run`, `python -m`, an `npm` / `pnpm` / `yarn` script, `VAR=value` in front) | Added |
|---|---|
| `pytest` | `--junitxml=<folder>/pytest.xml` (kept as is when you pass `--junitxml`) |
| `jest` | `--json --outputFile=<folder>/jest.json` |
| `vitest` | `--reporter=default --reporter=json --outputFile.json=<folder>/vitest.json` |
| `playwright test` | `--reporter=list,json` and `PLAYWRIGHT_JSON_OUTPUT_NAME` (tier `e2e`) |
| `go test` | `-json`; its output is printed as plain `go test` text |
| `dotnet test` | `--logger trx --results-directory <folder>/dotnet` |
| `mvn` / `./mvnw`, `gradle` / `./gradlew` | nothing: their XML reports written during the run are recorded |
| `rspec`, `bundle exec rspec` | the JSON formatter next to progress |
| `phpunit` | `--log-junit <folder>/phpunit.xml` |
| anything else | nothing: result files written under the folder while it ran (found by content) are recorded |

The cycle is the folder's name unless `--cycle`; the stage is the runner's name. `--config`, `--ci`, `--no-persist` and `--coverage` work as for a cycle; `--test`, `--rerun-failed` and `--workers` are refused (exit `2`; pass the equivalent to the command). One quoted argument with shell syntax (`qasight run -- "pytest && echo ok"`) runs through `sh -c` and is treated as an unknown command. When the command leaves no result file, nothing is recorded and QASight says so.

### Expected terminal output

**Interactive (default):** Rich panels for plan start, each stage, and finish. On success:

```text
Run finished successfully.
```

On failure:

```text
Run exited with code 1.
```

After the summary table (Stage, Status, Tests, Passed, Failed, Skipped, Duration; a Runner column only when stages use more than one runner) comes the what's-new block:

```text
New failure    tests/test_cart.py::test_total   AssertionError: 3 != 4
Fixed          tests/test_login.py::test_ok
Details: qasight summary · qasight flaky · qasight ui
```

**`--ci`:** One NDJSON object per line (`plan_started`, `stage_started`, `stage_finished`, `plan_finished`, etc.), no Rich styling. `plan_finished` is last and carries `news`.

### Did the right tests run?

A green exit code proves little when no test ran or the wrong ones did. After every recorded run (`qasight run`, `qasight run -- COMMAND`, `qasight ingest`) QASight checks:

- **Warnings**, always on, never changing the exit code: no tests ran, all were skipped, more than half were skipped, or a test file changed on this branch (against the PR's target, else `origin/main`; `QASIGHT_EXPECT_CHANGED=0` turns this one off) and no test from it ran.
- **Rules**, off unless asked for: the `--expect-*` flags above, added to the cycle's [`expect:`](#expect-in-qasightyaml) section. A broken rule turns exit `0` into `1`. They mirror Allure 3's quality gate (`minTestsCount`, `successRate`, `maxFailures`, `maxDuration`).

Then **[Can you trust this green?](#can-you-trust-this-green)** adds three more warnings from the branch's diff.

The terminal prints `Warning` and `Expectation` lines after what's new; `--ci` puts `expectations` (`ok`, `warnings`, `failed`, `rules`, each check a `code` and `message`) on `plan_finished`. With `ingest --server` the checks don't run. Design: [Agent-Ready Failures and Evidence Checks - 2026-11-28](../Specs%20&%20ADRs/Agent-Ready%20Failures%20and%20Evidence%20Checks%20-%202026-11-28.md).

#### `expect:` in qasight.yaml

```yaml
cycles:
  unit:
    stages: [...]
    expect:
      tests: [test_checkout]   # must have run
      min_tests: 100
      pass_rate: 98            # percent of the tests that ran
      max_failures: 0
      no_new_failures: true
      max_duration_s: 600
      no_new_skips: true          # no skip/xfail marker added on the branch
      no_test_edits_on_fix: true  # no red-to-green test whose test file was edited
```

Every key is optional; an unknown key or a wrong type is a config error (exit `2`).

#### Can you trust this green?

Coding agents rarely lie about red tests; the risky greens are quieter. After every recorded run, QASight reads `git diff` against the branch's merge base (the same base as the changed-test warning, uncommitted edits and new test files included) and warns:

| Code | When | Rule that fails it |
|------|------|--------------------|
| `fixed_by_test_edit` | A test that failed on the baseline or the run before now passes, and the branch edited (not only added to) its test file | `no_test_edits_on_fix` / `--expect-no-test-edits` |
| `fixed_by_literal_change` | A red-to-green test whose file wasn't edited, and the branch's only source change swaps a number or string (at most 6 changed lines; prose files ignored): correct code bent to a wrong test | none, a warning only |
| `new_skip_markers` | The branch adds a skip or xfail marker to a test file or `conftest.py` (pytest, unittest, Jest, Vitest, Mocha, Go, JUnit, xUnit, NUnit, RSpec), listed as `path:line` | `no_new_skips` / `--expect-no-new-skips` |

Off with `QASIGHT_EXPECT_CHANGED=0`, and silent outside a git checkout. Design: [Agent Trust Checks - 2026-12-04](../Specs%20&%20ADRs/Agent%20Trust%20Checks%20-%202026-12-04.md).

### Exit codes

See [Architecture Overview § Exit code contract](../Architecture/Architecture%20Overview.md#exit-code-contract). `qasight run` returns the engine exit code directly, except that a broken `--expect-*` or `expect:` rule makes a passing run exit `1`, and so does an unstable test under `--repeat-new`.

---

## `qasight ingest`

Record test results that another step already wrote (any runner, any language) as a run of a cycle. Nothing is executed: the files are parsed into the same run history as `qasight run`, so Compare, trends, `qasight flaky`, reporters and the PR comment work on them.

```bash
qasight ingest 'reports/**/*.xml' --cycle web-unit          # record locally
qasight ingest junit.xml --cycle api --tier integration --ci
qasight ingest test-results/results.json --cycle web-e2e --stage e2e --tier e2e   # Playwright JSON
qasight ingest allure-results --cycle api                    # a folder: the files in it
qasight ingest                                               # find the result files, cycle = folder name
qasight ingest 'reports/*.xml' --cycle web-unit \
  --server https://qasight.example.com --token "$TESTO_API_TOKEN"   # team server
qasight ingest --from-github --runs 50 --workflow ci.yml     # history from past CI runs
qasight ingest --from-gitlab --gitlab-url https://gitlab.example.local --project group/mono --runs 200
```

| Flag | Default | Meaning |
|------|---------|---------|
| `REPORTS...` | found | Files, folders (their files) or quoted globs, relative to `--repo` (absolute paths must be inside it). Each file is recognised by its content; see the table below. None given: every result file under `--repo` that git doesn't track (fixtures are tracked) and isn't in a dependency folder (`node_modules`, `.venv`, ...), leaving out a JUnit file whose tests a newer file has (an earlier run's copy; newest by time, then by the number in the name), and in a GitLab job the files written before the job started (`CI_JOB_STARTED_AT`: earlier jobs' artifacts); exit `2` when there is none. With `--server`, more than 200 files have their JUnit XML packed into a few files first (the server's limit; Behave writes one per feature) |
| `--cycle` | folder name | Cycle name the run is recorded under: letters, digits, `.`, `_`, `-`. Reuse it so runs build a history. Default: the `--repo` folder's name, as `qasight init` and `pytest --qasight` use |
| `--stage` | `junit` | Stage name the tests are grouped under |
| `--tier` | `unit` | Test-pyramid tier: `unit`, `integration`, `e2e` |
| `--repo` | `.` | Directory the report paths are relative to |
| `--config` / `-c` | discovered | `qasight.yaml` for `reporters:` and paths; not required |
| `--ci` | off | NDJSON events on stdout, as `qasight run --ci` (with `--server`: one `ingest_uploaded` event) |
| `--no-persist` | off | Parse only, record nothing |
| `--server` | `$TESTO_SERVER_URL` | Upload to a [team server](../Processes%20&%20Guides/Team%20Server.md) instead of recording locally |
| `--token` | `$TESTO_API_TOKEN` | The server's API token |
| `--coverage` | none | Code coverage report to store with the run (repeatable, relative to `--repo`), as `qasight run --coverage`. Checked first: no match or an unknown format is exit `2`. With `--server` only the totals are sent (the server recomputes the percentage) |
| `--env KEY=VALUE` | `$TESTO_ENV` | What the results were tested on, as `qasight run --env`. With `--server` it is sent with the upload |
| `--release NAME` | `$TESTO_RELEASE` | The release the results tested, as `qasight run --release`. With `--server` it is sent with the upload |
| `--from-github` | off | Fill the history from past GitHub Actions runs (below). Not with `--server` or file arguments (exit `2`) |
| `--from-gitlab` | off | Record GitLab pipelines' test reports through GitLab's API (below). Not with `--from-github`, `--server` or file arguments (exit `2`) |
| `--gitlab-url` | `$CI_SERVER_URL` | With `--from-gitlab`: your GitLab |
| `--project` | `$CI_PROJECT_ID` | With `--from-gitlab`: the project, `group/name` or its id |
| `--runs N` | `20` | With `--from-github` or `--from-gitlab`: how many recent completed runs or finished pipelines to read |
| `--workflow` | all | With `--from-github`: only this workflow (name or file name) |
| `--branch` | all | With `--from-github` or `--from-gitlab`: only runs or pipelines on this branch |
| `--expect-*` | off | The same rules as [`qasight run`](#did-the-right-tests-run): `--expect-test`, `--expect-min-tests`, `--expect-pass-rate`, `--expect-max-failures`, `--expect-no-new-failures`, `--expect-max-duration`, `--expect-no-new-skips`, `--expect-no-test-edits`. Not checked with `--server` |

**History from day one.** Flaky detection, "got slower" and the trends need runs to compare. `qasight ingest --from-github` lists the repository's recent completed workflow runs with the [GitHub CLI](https://cli.github.com) (`gh auth login` first; it handles tokens and GitHub Enterprise), downloads each run's artifacts, finds the result files in them by content and records each run as one run of the cycle, with its commit, branch and CI run id, dated when it ran. A run without artifacts or result files is skipped and counted; a run already recorded (same CI run id) is skipped, so running it again adds only what is new. Exit `2` when `gh` is missing or can't list the runs, otherwise `0`. Code: `qasight/services/github_backfill.py`.

**From GitLab pipelines.** GitLab keeps the JUnit XML of every job that declares `artifacts: reports: junit:` and serves it, parsed, as the pipeline's test report. `qasight ingest --from-gitlab` reads the newest `--runs` finished pipelines (`success` or `failed`) of `--project` through GitLab's REST API, with the child pipelines each one triggered, and records them into this machine's history (`DATABASE_URL`): each job's test suite as a run of a cycle named after the job (as the GitLab include in [Closed Network Install](../Processes%20&%20Guides/Closed%20Network%20Install.md) names it), or the whole pipeline as one run of `--cycle`. Each run carries the pipeline's id, commit and branch and is dated when the pipeline ran. A pipeline already recorded for a cycle (same pipeline id, from an earlier pass or from the include) is skipped, so it can run on a schedule, for example every 15 minutes inside the team server's container (`docker compose exec -T server qasight ingest --from-gitlab ...`). The token is `$TESTO_GITLAB_TOKEN` (or `$GITLAB_TOKEN`) with `read_api`; `REQUESTS_CA_BUNDLE` takes a company CA. With `--ci`, one `gitlab_backfill_finished` event (`recorded`, `already`, `no_results`, `failed`, `cycles`). Exit `2` when GitLab can't be reached, refuses the token, or the GitLab or project isn't named; otherwise `0`. Code: `qasight/services/gitlab_backfill.py`.

Files it reads, with the command that writes each one (no extra package needed except where noted):

| Runner | Write results with | Read as |
|--------|--------------------|---------|
| pytest | `pytest --junitxml=junit.xml` (or [`pytest --qasight`](#pytest---qasight)) | JUnit XML |
| Jest | `npx jest --json --outputFile=jest.json` (or `equipment: jest`) | Jest JSON: `describe` blocks, retried tests flagged flaky, test files that failed to load. Prefer it to `jest-junit`, which drops a test file that fails to compile |
| Vitest | `npx vitest run --reporter=json --outputFile=vitest.json` (or `equipment: vitest`) | Jest-style JSON, labelled `vitest` |
| Playwright | `npx playwright test --reporter=json` (`PLAYWRIGHT_JSON_OUTPUT_FILE=results.json`) | Playwright JSON: retries, flaky tests, traces |
| Cypress | `npx cypress run --reporter junit` (or `equipment: cypress`) | JUnit XML |
| Mocha, WebdriverIO | their `junit` reporter | JUnit XML |
| JUnit 4/5, TestNG, Kotest (Maven, Gradle) | built in: `target/surefire-reports/*.xml`, `build/test-results/**/*.xml` | JUnit XML |
| .NET (xUnit, NUnit, MSTest) | `dotnet test --logger trx` | TRX: data rows one result each |
| Go | `go test -json ./... > go-test.json` | `go test -json`: subtests, build failures as broken |
| Rust | `cargo nextest run --profile ci` with JUnit output configured | JUnit XML |
| PHPUnit, Pest | `--log-junit junit.xml` | JUnit XML |
| Any runner with a [CTRF](https://ctrf.io) reporter (Jest, Playwright, Cypress, Vitest, pytest, Go, .NET Microsoft Testing Platform, ...) | its CTRF reporter, e.g. `ctrf-report.json` | CTRF JSON: suites, tags, messages and traces, `flaky: true` kept as passed on retry, `pending` and `skipped` as skipped, `other` as broken |
| RSpec | `rspec --format progress --format json --out rspec.json` | RSpec JSON: failure class and backtrace, pending examples as skipped, load errors as broken |
| Minitest | `minitest-reporters` | JUnit XML |
| XCTest, Swift Testing (Xcode 16+) | `xcrun xcresulttool get test-results tests --path Tests.xcresult > xcresult.json` after `xcodebuild test -resultBundlePath Tests.xcresult` | `xcresulttool` JSON: failure messages, retries flagged flaky |
| Android instrumentation (Espresso, UI Automator, Compose) | built in: `./gradlew connectedAndroidTest` writes `app/build/outputs/androidTest-results/connected/**/*.xml` | JUnit XML, labelled `android` with the device it ran on |
| k6 | `k6 run --summary-export=k6-summary.json script.js` (or `JSON.stringify(data)` from `handleSummary`) | k6 summary: each check and each threshold is one result |
| Robot Framework | `robot` (writes `output.xml`) | Robot `output.xml`: tags, failure messages |
| GoogleTest, Catch2 | `--gtest_output=xml:gtest.xml`, `-r junit` | JUnit XML |
| Anything with an Allure adapter | its `allure-results/` folder | Allure results, with their attachments |

A file that is none of these is skipped with a note in the stage log. See [Runner Coverage - 2026-10-26](../Specs%20&%20ADRs/Runner%20Coverage%20-%202026-10-26.md).

Exit codes follow `qasight run`: **0** every test passed or was skipped, **1** a test failed or broke, or every matching file was unreadable (truncated, empty, not a report), **2** bad arguments or no file matched, **3** the server could not be reached or refused the upload (wrong token). With `--server`, the job's CI provenance (provider, pipeline, job, commit, branch, repository) is sent with the files. Under the hood this is a one-stage cycle with `equipment: junit` run through `CycleRunService`; see [Ingest and Team Server - 2026-10-22](../Specs%20&%20ADRs/Ingest%20and%20Team%20Server%20-%202026-10-22.md). For Playwright JSON (each retry as a step, flaky tests flagged, traces and screenshots copied from inside `--repo` as Allure attachments) see [Playwright JSON Import - 2026-10-22](../Specs%20&%20ADRs/Playwright%20JSON%20Import%20-%202026-10-22.md).

---

## `qasight report`

Build unified Allure reports from artifacts; subcommands for archives and native framework HTML.

```bash
# Default: generate + local Allure dashboard (opens browser unless --no-open)
qasight report --cycle sample-pytests

qasight report --generate-only --out artifacts/report
qasight report --format json --summary-out summary.json
qasight report list
qasight report open --id <uuid>
qasight report compare
qasight report native
qasight report native flow-tests --no-open
qasight report pyramid <run-id>
```

### Default callback options

| Flag | Short | Default | Description |
|------|-------|---------|-------------|
| `--artifacts` | `-a` | `artifacts` | Artifacts root |
| `--cycle` | | latest | Restrict to one cycle |
| `--generate-only` | | false | Write HTML only; no HTTP server |
| `--host` | | `127.0.0.1` | Allure dashboard host |
| `--port` | | `8080` | Port (auto-picks free port if busy; `0` = always free) |
| `--out` | `-o` | `artifacts/report` | Generated HTML output dir |
| `--format` | `-f` | `html` | `html`, `json`, or `junit` |
| `--summary-out` | | | Path for json/junit summary file |
| `--no-history` | | false | Skip injecting prior Allure history |
| `--open` / `--no-open` | | open | Start dashboard after generate |
| `--trend` | | `1` | Merge history from N prior archived runs |

**Typical success output:** messages about collecting results, running `allure generate`, and a local URL such as `http://127.0.0.1:8080/...`.

### Subcommands

| Command | Purpose |
|---------|---------|
| `qasight report list` | Table of archived runs (needs DB); columns: id, cycle, created, exit, tests, pass, fail |
| `qasight report open --id <uuid>` | Extract archive and regenerate/serve Allure |
| `qasight report delete --id <uuid> [--id ...] --yes` | Delete archived reports. Exit `2` without `--yes` or when no id matches. Old archives also go by [`history.retention`](#qasight-clean---history) |
| `qasight report compare` | Rich diff + Allure comparison (optional baseline/current UUIDs) |
| `qasight report native [ROUTINE]` | List or open BehaveX/pytest native HTML under stage dirs |
| `qasight report markdown [--cycle NAME \| --run-id ID] [--out FILE] [--run-url URL] [--baseline-branch BRANCH]` | The cycle's latest run (or one run) as GitHub-flavored Markdown: headline counts, per-stage table, failing tests, and per-test changes since its baseline: the latest run on `--baseline-branch`, else on the pull request's recorded target branch (`ci_base_ref`), else the cycle's previous run. When the run stored [coverage](#options), the headline adds it and its change against the same baseline (`coverage 81.2% (▼ 0.4)`). The first line is a hidden `<!-- testo-summary:<cycle> -->` marker. Exit `2` when no run is recorded. The GitHub Action uses it for the job summary and the PR comment |
| `qasight report markdown --ai` | Also adds an AI summary of the failures (a quoted block before the footer, HTML and `@` escaped) to a failed run, generated and stored like the UI's (see [`qasight ai`](#qasight-ai)). When the provider is off or doesn't answer, one line says why; the exit code doesn't change |
| `qasight report annotations [--cycle NAME \| --run-id ID] [--workspace DIR] [--limit N] [-c CONFIG]` | The run's failing tests as GitHub Actions `::error file=…,line=…` workflow commands, so each failure shows on its line in the pull request's "Files changed". The location is the first stack-trace frame inside `--workspace` (default `.`), tried relative to the workspace, each stage's `target_repo` from the config, and the run's target repo. At most `--limit` (default `10`, GitHub's per-step cap) lines, then a `::notice` with the rest. Exit `2` when no run is recorded. The GitHub Action prints it by default. See [Alerts Where Developers Look - 2026-10-22](../Specs%20&%20ADRs/Alerts%20Where%20Developers%20Look%20-%202026-10-22.md) |
| `qasight report pyramid RUN_ID [-c CONFIG]` | ASCII unit/integration/e2e test pyramid for a completed run (`run_id`, not the archive UUID); stage→tier is the stage's `tier:` (default inferred from `equipment`: pytest→unit, behave→integration, behavex→e2e, playwright→e2e, jest→unit, vitest→unit, cypress→e2e) as recorded in the run when it executed; `-c` is only read for older runs that predate recorded tiers. See [Architecture Overview § Test pyramid](../Architecture/Architecture%20Overview.md#test-pyramid). |

---

## `qasight cycles` (alias: `qasight plans`)

Inspect cycles in config (hidden alias `plans` for backward compatibility).

```bash
qasight cycles list
qasight cycles show sample-pytests
qasight cycles show sample-pytests -c ./qasight.yaml
```

**`list`:** Rich table — Name, Description, stage count.

**`show`:** Cycle title plus table of stages (equipment, target repo, args, timeout).

Config errors print `[fail]config error: …` and exit **2**.

---

## `qasight config`

| Subcommand | Description |
|------------|-------------|
| `qasight config validate` | Load YAML; optional `--check-executables` for pytest/behave/behavex (and `npx` for playwright, jest, vitest and cypress) on PATH. Warns about keys nothing reads (`unknown key 'cycles.web.stages[0].timout_s' is ignored; did you mean 'timeout_s'?`); `--strict` makes them an error (exit 2) |
| `qasight config init` | Write starter `qasight.yaml` with one active `smoke-test` cycle running `pytest -q tests` and commented-out marker/BehaveX examples (`--path`, `--force`) |
| `qasight config db` | Set `database.url` (PostgreSQL prompts or `--url`) |

```bash
qasight config validate
qasight config validate --no-check-executables
qasight config validate --strict   # unknown keys fail, for CI
qasight config init --path qasight.yaml --force
qasight config db --url sqlite:////tmp/testo-reports.db
```

**Validate success:**

```text
ok — version=1 cycles=6 reporters=4 defaults_target=.
```

`qasight config-db` still works as an alias of `qasight config db`.

### Project settings (`settings:`)

Behaviour that was set only with environment variables can live in `qasight.yaml`. Each key fills its `TESTO_*` variable when that isn't exported (an exported variable always wins); secrets (tokens, webhooks) stay in the environment. `qasight doctor`, the UI's Settings page and `GET /api/v1/run-settings` show each value and where it came from. Code: `qasight/project_settings.py`.

```yaml
settings:
  quarantine: {auto: 0.3, release_after: 5}     # TESTO_QUARANTINE_AUTO, TESTO_QUARANTINE_RELEASE_AFTER
  issues: {enabled: true, repo: acme/shop, labels: [flaky-test], assign: "1", close_after: 10}
  schedule: {digest: week, to: [slack], hour: 8} # TESTO_SCHEDULE_*
  redact: {enabled: true, patterns: ["secret-[0-9]+"]}
  publish: true                                  # TESTO_PUBLISH
  run_news: true                                 # TESTO_RUN_NEWS
  write_tests: {quality: review}                 # TESTO_WRITE_TESTS_QUALITY
  # write_tests also takes engine: claude-code|qasight|coverup|pynguin (TESTO_WRITE_TESTS_ENGINE)
  # and probe: true|false (TESTO_WRITE_TESTS_PROBE)
```

### Editor autocomplete

`schema/qasight.schema.json` is a JSON Schema for `qasight.yaml`. Editors with a YAML language server (VS Code with the Red Hat YAML extension, JetBrains IDEs, Neovim) then suggest keys and built-in equipment, and underline typos as you type. `qasight config init` and `qasight init` add this line at the top of the file; add it yourself to an existing config:

```yaml
# yaml-language-server: $schema=https://raw.githubusercontent.com/arieleven/qasight/main/schema/qasight.schema.json
```

`qasight config validate` is still the final word. The schema describes the `cycles:` layout only, and accepts plugin equipment and reporter names. Why and how it is generated: [Config JSON Schema](../Specs%20&%20ADRs/Config%20JSON%20Schema%20-%202026-10-22.md).

---

## `qasight summary`

What changed between a run and an earlier one: tests that broke, got fixed, changed status, appeared or went. Ids come from [`qasight runs`](#qasight-runs), the UI, MCP or the "Recorded run" line `qasight run` and `qasight ingest` print; the first characters of an id are enough.

```bash
qasight summary                         # the cycle's latest run against the run before
qasight summary 3f9a --against last-green
qasight summary --against main --json   # against the latest run on branch main
qasight diff <BASELINE_ID> <CURRENT_ID> # old form, still works
```

| Argument / flag | Default | Meaning |
|-----------------|---------|---------|
| `RUN` | `latest` | Run id, its first characters, or `latest` |
| `--against` | `previous` | `previous` (the cycle's run before), `last-green` (its latest passing run), a branch name (its latest run there) or a run id |
| `--cycle` | picked (see above) | With `latest` |
| `--json` | off | The comparison as JSON (`compare_runs`, the same as MCP) |

Exit `2` for an unknown run or baseline.

**Run receipt.** When a run is recorded in a git checkout, QASight keeps a fingerprint of its code (commit, uncommitted changes, new files) in `<data root>/receipts/`. `--json` (and MCP `compare_runs`) carries `receipt`: `run_commit`, `current_commit`, `measured_on_current_code` (`true`, `false`, or `null` with a `reason` when no fingerprint was kept or there's no checkout here) and `reason`. The terminal prints a warning when it is `false`. So an agent's "tests pass" can be checked with one call. `QASIGHT_RECEIPTS=0` stops keeping fingerprints.

Rich terminal diff of metrics and (for full diff) extracted Allure deltas. Reads the run history database (SQLite by default; `qasight[db]` for Postgres).

Prefer **`qasight report compare`** for Rich diff plus Allure visual comparison pipeline.

Note: a run's report archive (`qasight report list`) takes the run's own id, so one id names a run in the CLI, the UI, the API and MCP. Archives recorded by 1.7.x and earlier have ids of their own; given a run id, `qasight diff` finds such a run's archive by its cycle and time. See [Architecture Overview § Persistence](../Architecture/Architecture%20Overview.md#persistence). The React Compare page (`GET /api/v1/analytics/delta` + `/analytics/delta/cases`) reaches equivalent per-stage and per-test detail by `run_id` instead, per [Delta Comparison Policy](../Specs%20&%20ADRs/Delta%20Comparison%20Policy.md).

---

## `qasight runs`

The run history, with the ids `qasight run`, the UI and MCP show.

```bash
qasight runs                      # newest 20 runs
qasight runs list --cycle web -n 50
qasight runs show                 # the latest run: outcome, what's new, rerun commands
qasight runs show 3f9a --json
qasight runs delete 3f9a 77c1 --yes
```

```bash
qasight runs failure test_total                 # the latest run's failure brief
qasight runs failure "tests/test_cart.py::test_total" --run 3f9a --raw
qasight runs log --grep "ECONNREFUSED" -C 3     # search the latest run's logs
qasight runs log --from -200                    # the last 200 lines
qasight runs log --test test_total --from 1 --to 80
```

`failure TEST [--run RUN] [--raw] [--max-chars N]`: one failing test's brief, made by rules with no AI call: the error (the message plus the trace's exception and `Caused by:` lines, repeats collapsed), the stack frames as `path:line in function` with library frames (site-packages, node_modules, the JDK, the Go runtime, the test runner) folded into one line except the boundary frame, a few source lines around the raise in the innermost project frame, and the log's head, first error and tail (identical lines in a row as one line plus `[x N]`), with run, stage, exit code, branch, commit and environment, a failure-group id (`fg-...`, shared by failures whose first error line matches once numbers, ids and quoted values are blanked), and how to get the raw data. `--raw` adds the whole message, trace and the logs' tails. `log [--run RUN] [--test T] [--log NAME] [--grep RE [-C N]] [--from N] [--to M]`: the run's logs (each stage's `run.log`, the test's captured output, else the tail kept on the run record): matching lines with context, or a range (negative counts from the end; default the last 100; at most 400). Both take `--json` and exit `2` for an unknown run or test, or a run with no logs. Design: [Agent-Ready Failures and Evidence Checks - 2026-11-28](../Specs%20&%20ADRs/Agent-Ready%20Failures%20and%20Evidence%20Checks%20-%202026-11-28.md).

`list`: Run, Cycle, Outcome, Tests, Failed, When, Branch. `show RUN` (default `latest`, `--cycle` for a cycle's latest): the run's what's-new block and a command to rerun its failures; `--json` is `get_run` plus `news`. `delete RUNS... [--yes] [--dry-run]`: the same as `qasight clean --history --run`. Ids take their first characters (unique among the last 500 runs). Exit `2` for an unknown id.

---

## `qasight flaky`

Tests whose outcome keeps flipping across a cycle's recent runs.

```bash
qasight flaky --cycle fake-api               # last 20 runs
qasight flaky --cycle fake-api --window 50 --json
qasight flaky --cycle nightly --fail-on-flaky  # exit 1 when any test is flaky and not quarantined (CI gate)
qasight flaky --cycle nightly --new --json     # only tests the latest run made flaky
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--cycle` | picked (see above) | Cycle whose run history to read |
| `--window` | `20` | How many of the cycle's most recent runs to look at (min 2) |
| `--new` | off | Only tests the cycle's latest run made flaky: flaky in the window ending at that run, not in the window ending at the run before. Used for alerts and the action's `flaky-issues` |
| `--json` | off | Print the report as JSON |
| `--fail-on-flaky` | off | Exit `1` when any flaky test that isn't quarantined is found |
| `--quarantine` | off | Quarantine every flaky test found (this machine's list, or the team server's with `TESTO_SERVER_URL`), the same as `qasight quarantine add` per test |
| `--config` | discovery | `qasight.yaml` whose `quarantine:` rules mark tests; without a config found, nothing is marked. Exit `2` if the given file is missing or invalid |

A test is flaky when, within the window, it passed on a retry inside one run, passed and failed on the same commit, or both passed and failed with its outcome changing at least twice on one branch (skipped runs are ignored; runs that recorded no branch count as one branch). The Why column (`"reasons"` in `--json`) says which, and a "Likely" line names a root-cause category when the failure messages or timings point one way (`"category"` and `"category_evidence"` in `--json`: `timeout`, `async_wait`, `network`, `concurrency`, `order_dependency`, `randomness`, `time`, `resource`, `environment`; failed runs 3x slower than passing ones count as `timeout`). The cycle page's Flaky tests card shows it too. One change is a regression or a fix, which `qasight summary` shows. A test that failed each of its last 3 runs is listed under "Broken, not flaky" (`"broken"` in `--json`) instead, and `--fail-on-flaky` ignores it; see [Better Flaky Signal - 2026-11-01](../Specs%20&%20ADRs/Better%20Flaky%20Signal%20-%202026-11-01.md). Exit `2` when fewer than two runs with per-test results exist. Reads run-history records (`run_id`s) and each run's artifact snapshot, the same data as `GET /api/v1/analytics/flaky?cycle=<name>` and the Flaky tests card on the cycle page. See [Open Source Features - 2026-10-19](../Specs%20&%20ADRs/Open%20Source%20Features%20-%202026-10-19.md).

The table's Quarantined column (and `"quarantined"` in `--json`) shows which flaky tests match the cycle's [`quarantine:` rules](../Testing%20Workflows/QA%20Strategies.md#defining-work-in-qasightyaml) or the list kept in this machine's run history ([`qasight quarantine`](#qasight-quarantine)). For the others it prints a `qasight flaky --cycle <cycle> --quarantine` line (or `qasight quarantine add --cycle <cycle> "<name>"` per test), which needs no config file, and the `quarantine:` snippet for those who keep the list in `qasight.yaml`. A quarantined test's failures don't fail `qasight run`, `qasight ingest` or `pytest --qasight`; see [Flaky Test Quarantine - 2026-10-22](../Specs%20&%20ADRs/Flaky%20Test%20Quarantine%20-%202026-10-22.md) and [Quarantine From the UI - 2026-11-01](../Specs%20&%20ADRs/Quarantine%20From%20the%20UI%20-%202026-11-01.md).

---

## `qasight ui`

Open the web UI (Dashboard, Cycles, Runs, Compare, AI settings) on this machine's run history: the same database and `./.testo/` data the CLI uses.

```bash
pip install 'qasight[api]'
qasight ui                     # http://127.0.0.1:8000, opens the browser
qasight ui --port 9000 --no-open
qasight ui --from-github       # the history the GitHub Action keeps, via the gh CLI
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--port`, `-p` | `8000` | Port on 127.0.0.1 |
| `--open` / `--no-open` | `--open` | Open the default browser once the server is up |
| `--from-github` | off | Open CI's history instead of this machine's: the newest unexpired `testo-history-*` artifact the [GitHub Action](../Processes%20&%20Guides/CI-CD%20Pipeline%20Setup.md) uploads with its cached history (`history-artifact`, on by default, kept 7 days), downloaded with the [GitHub CLI](https://cli.github.com) into `~/.cache/qasight/from-github/<repo>/`. Runs, tests, flaky detection and Compare work; HTML reports and attachments stay in CI. Exit `2` when `gh` is missing or no artifact is found |
| `--repo OWNER/NAME` | this checkout's | With `--from-github`: another repository |
| `--run-id ID` | newest | With `--from-github`: the history saved by that workflow run |

Without the `[api]` extra, in a terminal it offers to install it into the running Python (`python -m pip install 'qasight[api]==<this version>'`) and goes on; elsewhere it prints the command. It starts `qasight-api` bound to `127.0.0.1` only (for a shared server use the [Team Server](../Processes%20&%20Guides/Team%20Server.md)) and serves the UI that ships inside the wheel, or the build `TESTO_UI_DIR` points at. The UI's own origin (`http://127.0.0.1:<port>`, `http://localhost:<port>`) is added to `TESTO_CORS_ORIGINS` for this process so it can start runs; every other origin is still refused. Exit `2` when the `[api]` extra is missing or no built UI is found (a source checkout builds one with `scripts/build_ui_bundle.sh`, which needs Node 22).

---

## `qasight export-site`

Also `qasight export site`. Write the UI and the recent runs as a read-only static site, for GitHub Pages, GitLab Pages or any file host. The pages are the ones `qasight ui` shows; starting runs and saving settings are switched off and a notice says it is a snapshot.

```bash
pip install 'qasight[api]'
qasight export-site --out public --base-path /my-repo/   # GitHub Pages of owner/my-repo
qasight export-site --from-github --out public           # from the history the Action keeps
python -m http.server -d public 8080                   # preview (with --base-path /)
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--out`, `-o` | `qasight-site` | Folder to write (replaced) |
| `--base-path` | path of `--site-url`, else `/` | Path the site is served under: `/<repo>/` for a project's GitHub Pages, `/` for `<owner>.github.io` or a custom domain |
| `--site-url` | none | Public URL of the site; its path is the default base path |
| `--runs` | `10` | Recent runs to include |
| `--compare-pairs` | `20` | Run comparisons to include (each run against the previous run of its cycle) |
| `--from-github` / `--repo` | off | Export CI's history (see [`qasight ui`](#qasight-ui)) instead of this machine's |

The folder holds the UI bundled in the wheel with its `<base href>` set to the base path and a `testo-static-data` meta tag that makes it answer API calls from `data/` (one JSON file per read-only endpoint, written in-process by `qasight_api/static_site.py`), the runs' HTML reports under `history/`, a copy of `index.html` as `404.html` so deep links survive a refresh on GitHub Pages, and `.nojekyll`. Failed runs get a frozen AI summary when `ANTHROPIC_API_KEY` is set. The [GitHub Action](../Processes%20&%20Guides/CI-CD%20Pipeline%20Setup.md#github-action)'s `static-site` input runs it and uploads the folder for Pages. Exit `2` without the `[api]` extra, without a bundled UI (a source checkout needs `scripts/build_ui_bundle.sh`), or with no recorded run.

---

## `qasight mcp`

Serve the run history to a coding agent (Claude Code, Claude Desktop, Cursor, any MCP client) over the [Model Context Protocol](https://modelcontextprotocol.io), so it can ask what failed, what's flaky and what changed instead of reading logs. Same history as the CLI: `DATABASE_URL`, else `database.url` in the config, else the SQLite file next to the project. Design: [MCP Server - 2026-11-01](../Specs%20&%20ADRs/MCP%20Server%20-%202026-11-01.md).

```bash
pip install 'qasight[mcp]'
qasight mcp --config /path/to/project/qasight.yaml     # stdio; the agent starts it
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--config` | auto-discover | The project's `qasight.yaml`. Its folder becomes the working directory, so the database and run snapshots are found wherever the agent starts the server. Its `quarantine:` rules mark flaky tests that are already quarantined |
| `--allow-writes` | off | Also register the write tools. Without it the server is read-only and they don't exist |

Add it to the agent's MCP config. Claude Code: `claude mcp add qasight -- qasight mcp --config /path/to/project/qasight.yaml`, or a `.mcp.json` in the project. Claude Desktop (`claude_desktop_config.json`) and Cursor (`.cursor/mcp.json`) take the same block:

```json
{
  "mcpServers": {
    "qasight": {
      "command": "qasight",
      "args": ["mcp", "--config", "/path/to/project/qasight.yaml"]
    }
  }
}
```

Or let `qasight mcp install` write it: in the project folder, `qasight mcp install` adds the block to `.mcp.json` (Claude Code), `--client cursor` to `.cursor/mcp.json`, `--client vscode` to `.vscode/mcp.json` (under `servers`, `"type": "stdio"`) and `--client claude-desktop` to Claude Desktop's own `claude_desktop_config.json`. Project files name `qasight` and the config relative to the project, so they can be committed; Claude Desktop's gets absolute paths. Other servers in the file are kept, an older `qasight` entry is replaced, `--allow-writes` passes through, and a file that isn't a JSON object is left alone (exit `2`). For Claude Code it also adds three skills, `.claude/skills/qasight-why-ci-red/SKILL.md` (label each failure new regression, flaky, known cause or infrastructure, with the rerun command), `.claude/skills/qasight-triage-flaky/SKILL.md` (history, category, errors; fix, quarantine or escalate) and `.claude/skills/qasight-write-tests/SKILL.md` (test the intent from docstrings and docs, leave a mismatch red and report it, never park a found bug behind xfail or skip). They tell the agent to fix the root cause and never raise a timeout, add a retry or loosen an assertion, not to edit a test or bend source to a test's literal to get green, and to quote a QASight run id for any "tests pass". An existing skill file is kept; `--no-skills` skips them.

Use the full path to `qasight` (e.g. `.venv/bin/testo`) when it isn't on the agent's `PATH`, and set `DATABASE_URL` under `"env"` for a Postgres history.

| Tool | Returns |
|------|---------|
| `list_cycles()` | Every recorded cycle with its latest run's outcome and counts, and configured cycles never run |
| `list_runs(cycle=None, limit=20)` | Recent runs, newest first (limit 1 to 100) |
| `get_run(run_id)` | One run: counts, stages, failing tests (new breakages first), same-cause groups, rerun commands |
| `failing_tests(cycle)` | The latest run's failing tests: first line of the message, failure-group id, failing since, new or flaky, marked cause, rerun commands, and `briefs` for the first failure of up to 3 distinct causes |
| `flaky_tests(cycle, window=20)` | Flaky tests in the last runs with why (passed on retry, mixed results on one commit, flips on one branch), a `PFPF` history and whether they're quarantined; tests failing each of their last 3 runs come back as `broken` |
| `test_history(cycle, test)` | One test (name, full name or key; a partial name that matches one test) in each of the last 20 runs |
| `compare_runs(baseline_id, current_id)` | Count and timing deltas, then per-test regressions, fixes, added and removed tests, regressions first |
| `get_failure(run_id, test, raw=False)` | One failing test's brief (see [`qasight runs failure`](#qasight-runs)); `raw=true` adds the whole message, trace and log tails |
| `get_failure_group(group_id, cycle=None, runs=20)` | Every failing test with that group id in the last runs: which tests, which runs |
| `search_log(run_id, pattern, test=None, log=None, context=2)` | Lines matching a case-insensitive regular expression in the run's logs, with context (at most 50) |
| `log_range(run_id, start=1, end=None, test=None, log=None)` | Lines of one log (negative counts from the end; at most 400) |
| `project_health(cycle=None)` | The [project health](../Specs%20&%20ADRs/Project%20Health%20-%202026-10-26.md) score, grade, signals, per-cycle health and top findings |
| `mark_failure_cause(cycle, message, cause, note="")` | `--allow-writes` only. Marks why failures with this message happen in the cycle (`product_bug`, `test_bug`, `environment`, `flaky`, `other`), as the run page does; later failures like it inherit the cause |

Answers are compact, brief first and raw on demand: lists carry each failure's first line (300 characters) and group id, up to 50 entries; briefs are capped (1,500 characters inline, 4,000 from `get_failure`); whole traces and logs come only from `get_failure(raw=true)`, `search_log` and `log_range`, redacted like every log. A bad argument or an unknown run, cycle or test comes back as a tool error the agent can read. The server reads the local history only; to ask a [team server](../Processes%20&%20Guides/Team%20Server.md), run `qasight mcp` where its database is reachable (`DATABASE_URL`). Exit `2` when the `[mcp]` extra is missing (`The MCP server needs the mcp extra: pip install 'qasight[mcp]'`) or `--config` doesn't exist.

---

## `qasight demo`

See the UI with something in it before you have results of your own. Writes eight JUnit XML files for a small made-up shop app into a new folder, records them with `qasight ingest` as eight runs of the `demo-shop` cycle, then starts [`qasight ui`](#qasight-ui) on that history.

```bash
pip install 'qasight[api]'
qasight demo                          # temporary folder, opens http://127.0.0.1:8000
qasight demo --dir ./testo-demo --no-ui
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--dir` | a new temporary folder | Where the demo history goes; must be new or empty |
| `--ui` / `--no-ui` | `--ui` | Start the UI once the runs are recorded |
| `--port`, `-p` | `8000` | Port for the UI |
| `--open` / `--no-open` | `--open` | Open the default browser |

The runs show a flaky test (`test_apply_coupon`), a new failure in the latest run (`test_redirect_after_login`), a test that got slower (`test_results_are_ranked`) and one that was fixed (`test_badge_count`). The demo has its own SQLite file and `.testo/` folder inside `--dir` (it sets `DATABASE_URL` and `TESTO_HOME` for the commands it starts), so your real history is never touched. Exit `2` when `--dir` is not empty; otherwise the exit code of the failing `qasight ingest` or `qasight ui`.

---

## `qasight help`

| Command | Prints |
|---------|--------|
| `qasight help` | The same as `qasight --help`: the core commands |
| `qasight help --all` | Every command, grouped into the core panels and the **More:** panels; aliases left out |
| `qasight help --json` | `name`, `version`, `summary`, `groups`, `commands` (each with `name`, `help`, `group`, `core` and its `subcommands`), `aliases` (old name → new), `exit_codes` and `machine_output`. Meant for coding agents that pick a command |

Exit `0`.

---

## `qasight ci preview`

Alias: `qasight try` (the name before 1.8; it keeps working).

See the pull request comment your latest results would get, before you add anything to CI. It records the result files as a run in a throwaway copy of your history and prints what [`qasight report markdown`](#subcommands) (the job summary and the GitHub Action's comment) says about them. The command-line partner of the `/try` page.

```bash
pytest --junitxml=test-results/junit.xml; qasight ci preview   # the files your last run left here
qasight ci preview reports/junit.xml --cycle api                # these files, compared with cycle `api`
qasight ci preview --from-github                                # the latest GitHub Actions run's artifacts
qasight ci preview --from-github --run-id 123456 --out comment.md
qasight ci preview --run                                        # run the tests first, the way CI would
```

| Flag | Default | Meaning |
|------|---------|---------|
| `REPORTS...` | found | Result files, folders or globs; none = the result files in `--repo` that git doesn't track, as [`qasight ingest`](#qasight-ingest) finds them, leaving out older JUnit files of the same tests (`run-1.xml` ... `run-7.xml` next to `run-8.xml`) |
| `--repo` | `.` | The project |
| `--cycle` | folder name | The cycle to compare with |
| `--from-github` | off | Download the artifacts of the latest finished workflow run with the [GitHub CLI](https://cli.github.com) (`gh run download`) and preview the result files in them. The workflow must upload them (`actions/upload-artifact`) |
| `--run-id` | latest | With `--from-github`: this run |
| `--baseline-branch` | default branch | Compare with this branch's latest run, as a pull request into it would |
| `--out`, `-o` | stdout | Write the comment to a file |
| `--run` | off | Run the project's tests first with the command `qasight init` puts in CI (its result-file flag included; output on stderr), then preview what they wrote. Not with `--from-github` or `REPORTS` |

Nothing is recorded: the run goes into a new temporary folder with its own SQLite file and `.testo/` (deleted afterwards). When your history is a local SQLite file (`DATABASE_URL` or `database.url`, else `./testo_history.db`), it is copied in first, so the preview shows what changed since your earlier runs; otherwise it is a first run's comment. No config is read, so reporters and alerts don't fire. Exit `0` with a preview, even when tests failed; `2` when there are no result files or `--from-github` can't download them.

---

## `qasight ci publish`

The step a CI job runs after its tests are recorded (`qasight run` or `qasight ingest`), on any CI system. It works out where it runs and publishes the cycle's latest run there. The GitHub Action calls the same command.

```bash
qasight ingest --cycle unit
qasight ci publish --cycle unit --out testo-summary.md     # GitLab, Jenkins, CircleCI, Buildkite...
qasight ci publish --cycle unit --cycle e2e --notify-when change
```

| Where | What it does |
|---|---|
| Everywhere | The run as Markdown ([`qasight report markdown`](#qasight-report)) written to `--out`. A Slack or Teams alert to each channel whose webhook is set (`TESTO_SLACK_WEBHOOK_URL`, `TESTO_TEAMS_WEBHOOK_URL`) when the run matches `--notify-when`, except a channel `qasight.yaml` already has a `slack` or `teams` [reporter](#reporter-types-reporters----reporter) for, which alerted during the run |
| GitHub Actions | Appends the summary to the job summary, comments on the pull request with `TESTO_GITHUB_TOKEN` or `GITHUB_TOKEN` (`pull-requests: write`) and edits that comment on later runs, and prints failing tests as annotations on the diff |
| GitLab CI | Comments on the merge request (`CI_MERGE_REQUEST_IID`) with `TESTO_GITLAB_TOKEN`, a project or personal access token with `api` scope stored as a masked CI/CD variable (the job token can't write notes), and edits that comment on later runs |

| Flag | Default | Meaning |
|------|---------|---------|
| `--cycle` | latest run of any cycle | Cycle to publish; repeat for several. Without it there are no annotations or alerts |
| `--out`, `-o` | none | Also write the Markdown here (`summary-<cycle>.md` for each of several cycles) |
| `--comment/--no-comment` | on | Pull request or merge request comment |
| `--job-summary/--no-job-summary` | on | GitHub job summary |
| `--annotations/--no-annotations` | on | GitHub annotations |
| `--notify-when` | `failure` | `failure`, `change`, `always` or `never`, as [`qasight notify --when`](#qasight-notify) |
| `--ai` | off | Add the AI summary to a failed run, as `qasight report markdown --ai` |
| `--comment-dir` | none | GitHub, pull requests from forks: write the comment into this folder for a trusted workflow to post |
| `--workspace`, `--config` | `.`, discovered | For annotation paths, as `qasight report annotations` |

A publishing error (no token, the API refused, a webhook down) is one warning line and never changes the exit code, because the tests already ran. Exit `0`, or `2` when no recorded run was found. Flaky test issues are not part of this step: every recorded run opens and closes them when `TESTO_ISSUES=github` ([`qasight issues sync`](#qasight-issues-sync)). See [Automation and Unification - 2026-11-12](../Specs%20&%20ADRs/Automation%20and%20Unification%20-%202026-11-12.md).

---

## `qasight notify`

Send a recorded run to Slack and/or Microsoft Teams: pass/fail counts, then new regressions, newly flaky tests, failing tests and fixed tests (10 names per list).

```bash
export TESTO_SLACK_WEBHOOK_URL=...         # from a secret, never on the command line
qasight notify --to slack --cycle nightly                      # only when it needs attention
qasight notify --to slack --to teams --cycle nightly --when change --run-url "$CI_JOB_URL"
qasight notify --to teams --cycle nightly --dry-run            # print the payload, send nothing
qasight notify --to slack --digest week --run-url https://qasight.example.com   # weekly digest (cron)
qasight notify --to email --digest week --email-to cto@acme.com --attach pdf  # the manager report by email
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--to` | required | `slack` or `teams`; repeat for both. URLs come from `TESTO_SLACK_WEBHOOK_URL` and `TESTO_TEAMS_WEBHOOK_URL`. With `--digest` also `email`: the [manager report](#qasight-export) for the period, summarised in the email and attached as a file, sent over SMTP (`TESTO_SMTP_*` below) |
| `--email-to` | `TESTO_REPORT_EMAIL_TO` | With `--to email`: a recipient; repeat for several |
| `--attach` | `pdf` | With `--to email`: the file to attach, `pdf`, `pptx`, `xlsx`, `html`, `png` or `none` (needs what [`qasight export`](#qasight-export) needs for that format) |
| `--cycle` / `--run-id` | latest run | Which recorded run to send |
| `--when` | `failure` | `failure`: the run failed or made a test flaky. `change`: the run's result flipped, or a test regressed, got fixed or became flaky. `always`: every run |
| `--title` | cycle name | Name in the message |
| `--run-url` | none | "View run" link |
| `--dry-run` | off | Print the JSON payloads instead of posting |
| `--digest` | none | `week` or `day`: instead of one run, a digest of every cycle (or `--cycle`) over that period against the one before: runs, green builds, test pass rate, line coverage, tests that turned flaky, still fail, got fixed or got slower. `--run-url` becomes the "Open QASight" link; `--when` and `--run-id` don't apply. Run it from cron or a scheduled CI job; a period with no runs sends nothing |

Exit `0` when sent or when there is nothing to report, `2` for a bad flag, a missing webhook variable, missing SMTP settings or recipients, or no recorded run, `3` when a webhook or the mail server rejects the message or can't be reached (the error never includes the URL), or the attachment can't be made. The `slack` and `teams` [reporters](#reporter-types-reporters----reporter) send the same message right after `qasight run`. See [Alerts Where Developers Look - 2026-10-22](../Specs%20&%20ADRs/Alerts%20Where%20Developers%20Look%20-%202026-10-22.md).

---

## `qasight export`

Write the manager report, the same as the UI's Report page (`/report`), as a file to email, attach or present: test health score, pass rate and green builds against the period before, a written summary, pass-rate and runs-per-day charts, one row per cycle, and what is failing, turned flaky, got fixed or got slower.

```bash
qasight export pdf                                   # weekly-test-report-2026-11-01.pdf
qasight export pptx --period month --brand "Acme QA" # slides with editable charts
qasight export xlsx --period quarter --cycle api --cycle web -o q4.xlsx
qasight export json -o -                             # the numbers on stdout
qasight export -o report.pdf                         # the format from the file's extension
qasight export site -o public --base-path /my-repo/  # = qasight export-site
qasight export -o badge.svg --cycle web              # = qasight badge
qasight export -o summary.md                         # = qasight report markdown
```

`qasight export ctrf [--cycle C] [--run ID] [-o file]` writes one run (default: the latest, of `--cycle` when given) as a [CTRF](https://ctrf.io) report: every test with its status (`broken` as `failed`, the original in `rawStatus`), duration and suite, failures with their whole message and trace, and the run's branch, commit and environment. Stdout without `-o`.

`site`, `badge`, `markdown` and `annotations` run [`export-site`](#qasight-export-site), [`badge`](#qasight-badge), `report markdown` and `report annotations` with `--out`, the first `--cycle` and any other option given (`--base-path`, `--format json`, ...). Without a format, `--out` decides: a folder or a name with no extension is `site`; `.svg` is `badge`, `.md` is `markdown`.

| Flag | Default | Meaning |
|------|---------|---------|
| `FORMAT` | from `--out` | `pdf` (A4), `png` (the whole report as one image), `html` (one file that opens offline), `pptx` (6 slides: title, headline numbers, trend charts, cycles, what needs attention, fixed and what to fix first; native charts and tables), `xlsx` (Summary, Trend with a chart, Cycles, Tests and Findings sheets), `csv` (the cycles table), `json` (the whole report) |
| `--period` | `week` | `day`, `week`, `month` (30 days) or `quarter` (90 days), each compared with the one before |
| `--cycle` | every cycle | Only this cycle; repeat for several |
| `--title` | "Weekly test report" … | Report title |
| `--brand` | `QASight` | Name above the title (your team or product) |
| `--out`, `-o` | `<title>-<date>.<format>` | File to write; `-` for stdout |

`pdf`, `png`, `pptx` and `xlsx` need the export extra: `pip install 'qasight[export]'`, plus `playwright install chromium` once for `pdf` and `png` (or `TESTO_CHROMIUM` pointing at a Chrome or Chromium). `html`, `pdf` and `png` draw the report with the built web UI, which released wheels include. The server offers the same files at `GET /api/v1/report/export?format=pdf&period=week` and on the Report page's Download menu. Exit `0` when written, `2` for a bad format or period, or when the format needs something that isn't installed (the message says what). See [Exporting Results - 2026-11-01](../Specs%20&%20ADRs/Exporting%20Results%20-%202026-11-01.md).

---

## `qasight issues sync`

Open one GitHub (or Jira) issue for each flaky test of a cycle, assigned to its CODEOWNERS when asked, close it once the test is stable, and reopen it if the test flips again. The same pass runs on its own after every recorded run (`qasight run`, `qasight ingest`, the team server's ingest and runs) when `TESTO_ISSUES=github` (or `jira`) is set; this command runs it now and prints what it did.

```bash
export TESTO_GITHUB_TOKEN=...              # from a secret, never on the command line
qasight issues sync --cycle nightly --dry-run   # what it would open and close, changes nothing
qasight issues sync --cycle nightly             # every flaky test without an open issue
qasight issues sync --cycle nightly --new --repo acme/shop
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--cycle` | required | Cycle whose flaky tests to sync |
| `--dry-run` | off | Print what would be opened or closed; only reads issues (works without a token on a public repository) |
| `--new` | off | Open issues only for tests the cycle's latest run made flaky ([`qasight flaky --new`](#qasight-flaky)), as the run hook does. Without it, every flaky test in the last 20 runs is a candidate |
| `--repo` | `TESTO_ISSUES_REPO`, else the repository the runs recorded | `owner/name` on GitHub (or GitHub Enterprise Server through `GITHUB_API_URL`) |

- **Open.** Title `Flaky test: <name> (<cycle>)`, labels `TESTO_ISSUES_LABELS` (default `flaky-test`). The body has the pass/fail counts and flip history, the last failure message in a code block, the CODEOWNERS owners, a link to the test's page when `TESTO_UI_URL` is set, and a hidden `<!-- testo-flaky:<cycle>:<test key> -->` marker. A test with an open issue that has its marker, or the same title (issues the GitHub Action's `flaky-issues` opened), gets no second one. At most 5 issues are opened per pass; the rest wait for the next one. With `TESTO_ISSUES_ASSIGN=1` CODEOWNERS `@user` owners are assigned (teams and emails can't be); if GitHub rejects an assignee the issue is opened unassigned.
- **Close.** An open issue with the cycle's marker is commented on and closed as completed when its test is no longer flaky in the last 20 runs and passed each of its last `TESTO_ISSUES_CLOSE_AFTER` runs (default `10`). Issues without the marker are never touched.
- **Reopen.** A test that turns flaky again whose closed issue (among the 200 most recently updated with the labels) has its marker gets that issue reopened with a comment, not a new one. It counts toward the 5 per pass.
- **Jira.** With `TESTO_ISSUES=jira` the same pass files issues in Jira: `JIRA_URL`, `JIRA_PROJECT`, and `JIRA_EMAIL` + `JIRA_API_TOKEN` (Cloud) or `JIRA_TOKEN` (Server / Data Center personal access token); `JIRA_ISSUE_TYPE` (default `Bug`). Issues are found by label and the marker in the description; closing and reopening move the issue to a status in Jira's "done" or "to do" category. `--repo` doesn't apply. Code: `qasight/services/jira_issues.py`.

Exit `0` when the pass ran, `2` with no repository or (without `--dry-run`) no token, `3` when GitHub refused a request or couldn't be reached. After a run the pass is best-effort: an error is one `qasight issues:` warning line on stderr and never changes the run's exit code. The token needs `issues: write` ([CI-CD Pipeline Setup](../Processes%20&%20Guides/CI-CD%20Pipeline%20Setup.md#github-action)). Design: [Flaky Test Issues - 2026-11-01](../Specs%20&%20ADRs/Flaky%20Test%20Issues%20-%202026-11-01.md).

---

## `qasight import reportportal`

Bring a ReportPortal project's history into QASight: each launch becomes a run of the cycle named after it, dated when it ran, and each defect type someone set becomes a [marked cause](#qasight-triage-accuracy) (product bug, automation bug as a bug in the test, system issue as environment, no defect as other; "to investigate" is left unmarked). Issue links from ReportPortal's bug tracker go in the cause's note.

```bash
export TESTO_RP_TOKEN=...       # a ReportPortal API key, from its profile page
qasight import reportportal --url https://rp.example.com --project shop --limit 500
qasight import reportportal --url https://rp.example.com --project shop --launch "Nightly API"
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--url` | required | The ReportPortal server |
| `--project` | required | The ReportPortal project |
| `--token` | `$TESTO_RP_TOKEN` | API key; prefer the variable, so it stays out of shell history |
| `--limit` | `100` | Latest launches to import (1 to 10000) |
| `--launch` | all | Only launches with this name |

It writes to this machine's history, or to the team server's database when `DATABASE_URL` points at it (`docker compose exec server qasight import reportportal …`). Launches imported before are skipped, so running it again only adds new ones. Exit `0` when it ran, `2` with no key or when ReportPortal can't be read or refuses the key, `3` when every launch failed to import. [Moving from ReportPortal](../Processes%20&%20Guides/Moving%20from%20ReportPortal.md) covers pointing the agents at QASight too.

---

## `qasight triage accuracy`

A failing test with no marked cause gets a suggested one: first from failures your team marked whose messages are alike (words, word pairs and word pieces, compared across the cycle and, with less weight, other cycles), then from built-in rules (connection refused looks like the environment). The run page shows how sure the suggestion is and the marked failure it came from. This command replays every marked cause as if it were new, suggests one from the others, and prints how often the suggestion was right (precision) and for what share of marked failures there was one (coverage), per cause.

```bash
qasight triage accuracy --cycle shop-api
qasight triage accuracy --json          # the same numbers as GET /api/v1/triage/accuracy
```

| Flag | Meaning |
|------|---------|
| `--cycle` | Only this cycle's marked causes |
| `--json` | Print JSON |

---

## `qasight case-study`

Before and after numbers for a team that started using QASight on `--since`: runs and results recorded, the share of runs that failed, the median time to fix a broken test, how much of the time the default branch was red, causes marked since the switch, how long a cause took to be marked, how often suggested causes were right, and runs imported from ReportPortal. Prints Markdown to paste into a case study ([Beta Case Study Kit](../Processes%20&%20Guides/Beta%20Case%20Study%20Kit.md)).

```bash
qasight case-study --cycle shop-api --cycle shop-web --since 2026-11-01
qasight case-study --cycle shop-api --since 2026-11-01 --days 30 --json
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--cycle` | required | A cycle the team runs; repeat for several |
| `--since` | required | The day the team switched, `YYYY-MM-DD` |
| `--days` | since the switch | Length of each period; "before" is the same number of days before `--since` |
| `--json` | off | Print JSON |

Exit `2` for a bad date. With no runs before the switch it says so: import them first (`qasight import reportportal`, `qasight ingest --from-github`).

---

## `qasight quarantine`

Quarantine a test without a config change: it still runs and is reported, but its failure no longer fails the run. The list lives in the run-history database (table `quarantined_test`), the same one the UI's **Quarantine** button and `/api/v1/quarantine` change, and every run of the cycle adds it to the `quarantine:` rules of `qasight.yaml`.

```bash
qasight quarantine add --cycle web-unit "test_refund_flaky" --reason "#412" --owner @pay
qasight quarantine add --cycle web-unit "tests.payments#*"     # a glob, matched like quarantine: rules
qasight quarantine list --cycle web-unit
qasight quarantine remove --cycle web-unit "test_refund_flaky"
qasight quarantine add --cycle web-unit "test_x" --server https://qasight.example.com   # the team server's list
```

| Command / flag | Meaning |
|------|---------|
| `add TEST --cycle C` | Add `TEST` (the name or full name runs record, or an `fnmatch` glob) to cycle `C`'s list; adding it again replaces the entry. `--reason`, `--owner` are free text |
| `remove TEST --cycle C` | Release the entry, spelled as `list` shows it. Exit `1` when it isn't in the list |
| `list [--cycle C] [--json]` | Entries, newest first. `qasight.yaml` rules aren't listed |
| `--server URL` | Change the list on a [team server](../Processes%20&%20Guides/Team%20Server.md) instead of this machine's (default `$TESTO_SERVER_URL`, token from `$TESTO_API_TOKEN`; writes need a `runner` account or the token). Exit `2` when the server refuses, `3` when it can't be reached |

Where the list is applied: `qasight run`, `qasight ingest` and the server's runs and ingest, all through `CycleRunService` (an ingest cycle also gets the `quarantine:` rules of a `qasight.yaml` cycle with the same name). `qasight ingest --server` exits with the server's verdict, so the server's list decides. `pytest --qasight` checks the session itself (below). The GitHub Action runs `qasight run` on the job's own cached history, so it uses that history's list and the config, not a team server's. A run with `--no-persist` reads only `qasight.yaml`. Matching and the "exit `1` only" rule are the same as for config rules; reading the list is best-effort (a database error is one log line, and the run keeps its config rules).

An entry whose test is an exact name is released on its own once the test passed, on the first try, in each of its last `TESTO_QUARANTINE_RELEASE_AFTER` runs of the cycle (default `10`; `0` turns it off). Skipped runs don't count; globs are never released on their own. Names with `*`, `?` or `[` (pytest's `test_x[1]`) can be stored escaped (`test_x[[]1]`), which matches only that test and is released the same way. With `TESTO_AUTH=accounts` the audit log records CLI changes and releases (user `qasight`, method `RELEASE`) next to the API's. Design: [Quarantine From the UI - 2026-11-01](../Specs%20&%20ADRs/Quarantine%20From%20the%20UI%20-%202026-11-01.md).

**Automatic quarantine (`TESTO_QUARANTINE_AUTO`).** Off by default. Set it to a flip rate (`0.3`, or `30`) and, after each recorded run, every test that is [flaky](#qasight-flaky) at that rate or more *and failed in that run* is added to the list (user `qasight`, the reason says the rate and why it's flaky), so the next run doesn't fail on it. A test that fails every time is broken, not flaky, and is never added; one a rule already covers is skipped. With auto-release it comes back only if it fails again after its clean runs. The run's pull request comment and job summary list the tests it added ("Quarantined automatically"); in the GitHub Action, set the variable on the step's `env`.

**On a laptop.** `add` on a local SQLite history (no `--server`, no shared `DATABASE_URL`) also prints the `quarantine:` lines for `qasight.yaml`, because CI (a fresh runner or the Action's cached history) never sees this machine's list.

---

## `qasight scorecard`

Score a release with the repo review tools: security (Bandit, Semgrep, CodeQL, Claude security review, gitleaks, TruffleHog, Flawfinder, OWASP ZAP, Nuclei), supply chain (pip-audit, npm audit, Trivy, OpenSSF Scorecard, zizmor), code quality (Ruff, any SARIF tool), API (Schemathesis), web (Lighthouse), accessibility (axe), performance (k6, Locust) and tests (coverage, mutation testing, JUnit). Each tool gets a 0-100 score for a project's version, the categories and the version get the mean, and the version is compared with the one before. Results live in the run-history database (tables `scorecard_result`, `scorecard_tool`); the UI's **Scorecard** page shows them. How scores are made: [Release Scorecard - 2026-11-12](../Specs%20&%20ADRs/Release%20Scorecard%20-%202026-11-12.md).

```bash
qasight scorecard scan .                                      # this repository, version from git describe
qasight scorecard scan https://github.com/torvalds/linux      # any repository, cloned shallow
qasight scorecard scan . --url http://localhost:8000 --openapi http://localhost:8000/openapi.json
qasight scorecard scan . --tools claude-security-review --diff-base origin/main   # AI review of a pull request's changes
qasight scorecard import coverage coverage.json --version 1.6.0
qasight scorecard show --min-score 70 --no-drop               # the release gate: exit 1 when it fails
qasight scorecard show --format markdown -o scorecard.md
qasight scorecard show --format sarif -o scorecard.sarif      # for GitHub code scanning
qasight scorecard show --format html -o scorecard.html        # one page, no server
qasight scorecard show --format svg -o badge.svg              # README badge: quality | B 87
qasight scorecard tools --on semgrep --on codeql --off locust
qasight scorecard tools --on nuclei --on trufflehog --on claude-security-review
```

Semgrep, CodeQL, gitleaks and Trivy are **opt-in** (off until `--on`, or the switch in the UI): Bandit is the default security scanner and pip-audit / npm audit the default dependency checks, so the extra scanners only add findings and run time where a team asks for them. While one is off, MegaLinter leaves its linter out as well (`REPOSITORY_SEMGREP`, `REPOSITORY_GITLEAKS`, `REPOSITORY_TRIVY`). CodeQL builds a database for the repository's Python, else its JavaScript/TypeScript (`--build-mode=none`), then runs the code-scanning queries; it is free for open source, while private code needs GitHub Advanced Security.

Nuclei, TruffleHog and Claude security review are opt-in too, as choices next to the defaults rather than replacements:

- **Nuclei** (`nuclei`) runs the community templates against the app at `--url` (DAST: exposed files, known CVEs, misconfigurations), leaving out DoS, fuzzing and intrusive templates, at 50 requests a second. Each match is a finding with the template's severity and the URL it matched.
- **TruffleHog** (`trufflehog filesystem`) finds secrets like gitleaks, then checks each with its provider: a live key is critical, one it couldn't check high, an unverified match medium. Checking sends the found secret to its provider, which is why it is off. MegaLinter keeps its own TruffleHog linter off; switching the tool on runs it on its own.
- **Claude security review** (`claude` from Claude Code) asks Claude to read the code for exploitable bugs (injection, auth, secrets, SSRF, XSS, unsafe deserialization), after [anthropics/claude-code-security-review](https://github.com/anthropics/claude-code-security-review). It can only read files and run `git diff`, `git log` and `git show`. With `--diff-base REF` it reviews only the changes since `REF`, as on a pull request; without it, the whole repository. It needs `ANTHROPIC_API_KEY` or a signed-in `claude`, sends the code it reads to Anthropic, and costs API usage (the result's `cost_usd`). `QASIGHT_CLAUDE_MODEL` picks the model. `import claude-security-review` also takes the review action's findings JSON.

| Command / flag | Meaning |
|------|---------|
| `scan [TARGET]` | Run the switched-on tools that fit the repository's languages and are installed on this machine (QASight installs none; missing ones are listed with their install command). `TARGET` is a folder (default `.`) or a git URL (`https://`, `git@`, `github.com/owner/repo`), cloned with `--depth 1` into a temp folder and deleted after. Writes each tool's report, `scorecard.md` and `scorecard.json` under `--out` (default `scorecard-reports/`) and appends the Markdown to `$GITHUB_STEP_SUMMARY` when set |
| `--project`, `--version` | Default: `owner/name` of the URL or the `origin` remote, else the folder name; `git describe --tags --always` |
| `--ref` | Branch or tag to clone (git URLs) |
| `--url`, `--openapi` | A running copy of the app: adds ZAP (through Docker), Lighthouse, axe and a 20-second k6 run, and Nuclei when switched on; the schema adds Schemathesis |
| `--tools a,b` | Run only these tools, switched on or not |
| `--diff-base REF` | On `scan`: a git ref (`origin/main`, a tag, a commit). Claude security review reads only the changes since it. Exit `2` when it isn't a plain ref |
| `--timeout` | Seconds each tool may run (default `900`) |
| `--no-new` | On `scan` and `show`: fail the gate when the version has a high or critical finding the previous version didn't (same rule and file) |
| `--megalinter-image IMAGE` | On `scan`: the MegaLinter image to run (default: the flavor for the main language, `ghcr.io/oxsecurity/megalinter-<flavor>:v9`; env `QASIGHT_MEGALINTER_IMAGE`) |
| `--ignore FILE` | On `scan` and `import`: accepted findings to leave out of the score. Default: `scorecard-ignore.yml` in the scanned repository (`scan`) or the current folder (`import`). Format in [Release Scorecard](../Specs%20&%20ADRs/Release%20Scorecard%20-%202026-11-12.md#follow-up-fixes-from-the-first-outside-run). Exit `2` for a bad file |
| `import TOOL FILE` | Record a report a tool already wrote (`qasight scorecard tools` lists what each reads). Exit `2` when the file isn't that tool's report |
| `show` | A version's scorecard (default: the last project scored, its newest version) as `--format text`, `markdown`, `json`, `sarif` (SARIF 2.1.0: each switched-on tool's kept findings, with file and line, for GitHub code scanning), `html` (one self-contained page) or `svg` (a badge with the grade and score), or `-o FILE` |
| `--min-score N`, `--min-tool N`, `--no-drop` | On `scan` and `show`: the release gate. Exit `1` when the overall score is below `N`, a switched-on tool is below `N`, or (`--no-drop`) a tool scored lower than on the previous version |
| `tools [--on a,b] [--off c] [--reset] [--json]` | List the tools: on or off, installed here, what they read. Switching one off makes scans skip it and leaves it out of the score |
| `--server URL` | On `scan` and `import`: send the results to a [team server](../Processes%20&%20Guides/Team%20Server.md) (default `$TESTO_SERVER_URL`, token `$TESTO_API_TOKEN`) |

When Docker (or Podman) is installed, `scan` runs **MegaLinter** first and each linter it ran becomes a tool (`megalinter:PYTHON_RUFF`); the built-in scanners it covers are skipped, and run instead when it can't. Scores per category follow SonarQube and Codacy: [Scorecard on MegaLinter](../Specs%20&%20ADRs/Scorecard%20on%20MegaLinter%20-%202026-11-12.md). The scan keeps its **coverage**, how many of the tools that fit the repository ran; under half, the grade is capped at C (`scan`, `show` and the UI say so). `scan`, `import` and `show` print which history database they use. Numbered versions compare by number (`1.10.0` after `1.9.0`), whenever each was scored; versions that aren't numbers (`main`, a branch) count as newer than every numbered one and go by when each was first scored, so releases backfilled after `main` still line up in release order. Exit `2` for a bad target, tool or file, `1` when no tool produced a result or the gate fails, `3` when a server can't be reached. API: `GET /api/v1/scorecard` (`?project=&version=`), `/scorecard/projects`, `/scorecard/markdown`, `/scorecard/sarif`, `/scorecard/badge.svg` and `/scorecard/badge.json` (`?project=&label=`, a shields.io endpoint), `GET` and `PUT /scorecard/tools/{id}`, `POST /scorecard/results`, `POST /scorecard/scans` and `GET /scorecard/scans/{id}` (writes need the token or a `runner` account).

---

## `qasight otel`

Send a recorded run to an OpenTelemetry collector as one trace: a span for the run, one per stage and one per test, with the tests' real start and stop times. Failed tests, red stages and red runs are error spans. Datadog, Grafana Tempo, Honeycomb, Jaeger and any other OTLP backend show it. Needs `pip install 'qasight[otel]'`.

```bash
export OTEL_EXPORTER_OTLP_ENDPOINT=https://otlp.example:4318
export OTEL_EXPORTER_OTLP_HEADERS="api-key=$OTLP_KEY"   # from a secret, never on the command line
qasight otel --cycle nightly                               # the cycle's latest run
qasight otel --run-id 3f2c... --service-name shop-tests
qasight otel --cycle nightly --dry-run                     # print the spans as JSON, send nothing
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--cycle` / `--run-id` | latest run | Which recorded run to send |
| `--endpoint` | `$OTEL_EXPORTER_OTLP_ENDPOINT`, else `localhost` | OTLP endpoint; a base URL gets `/v1/traces` added for HTTP |
| `--protocol` | `$OTEL_EXPORTER_OTLP_PROTOCOL`, else `http/protobuf` | `http/protobuf` or `grpc` (`grpc` needs `opentelemetry-exporter-otlp-proto-grpc`) |
| `--service-name` | `$OTEL_SERVICE_NAME`, else `qasight` | The trace's `service.name` |
| `--dry-run` | off | Print the spans as JSON instead of sending (no extra needed) |

Headers come only from `OTEL_EXPORTER_OTLP_HEADERS` (or `OTEL_EXPORTER_OTLP_TRACES_HEADERS`). Exit `0` when sent, `2` for no recorded run, a bad `--protocol`, an HTTP endpoint without `http://` or `https://`, or a missing `[otel]` extra, `3` when the endpoint refuses the spans or can't be reached. The `otel` [reporter](#reporter-types-reporters----reporter) sends the same trace right after `qasight run`. Span names and attributes: [OpenTelemetry Export - 2026-10-30](../Specs%20&%20ADRs/OpenTelemetry%20Export%20-%202026-10-30.md).

---

## `qasight badge`

Also `qasight export badge`. A README badge for a cycle's latest run: **tests | 412 passed · 2 flaky**. Green when everything passed, yellow when the cycle has flaky tests (`qasight flaky`'s window), red when a test failed or broke, grey with no run.

```bash
qasight badge --cycle web --out public/testo-badge.svg     # in CI, next to a published report
qasight badge --cycle web --format json --out public/testo-badge.json   # a shields.io endpoint badge
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--cycle` | latest run of any cycle | Which cycle's latest run |
| `--out` / `-o` | stdout | File to write (folders are created) |
| `--format` | `svg` | `svg`: the image. `json`: what `https://img.shields.io/endpoint?url=<its URL>` reads, for shields.io's styles and logos |
| `--label` | `tests` | Left-hand text |

Exit `0`, or `2` for a bad `--format`. With no run of `--cycle`, the grey badge is still written and a warning names the closest recorded cycle (`qasight flaky` does the same). A [team server](../Processes%20&%20Guides/Team%20Server.md) serves the same badge live at `GET /api/v1/badge.svg?cycle=web` and `GET /api/v1/badge.json?cycle=web` (cached 5 minutes). Those are reads like any other: with `TESTO_PROTECT_READS` on, a public README can't load them, so publish the file `qasight badge` writes instead. Put it in a README with:

```markdown
[![tests](https://you.github.io/project/testo-badge.svg)](https://you.github.io/project/)
```

---

## `qasight doctor`

Health check: the project folder, config load and unknown keys, each cycle (stages, runners, latest run), framework CLIs on PATH, Node.js + Allure Report 3 CLI, optional Docker warnings, the history database, and every project setting not at its default (with where it came from). It replaces `qasight config validate` plus `qasight cycles list` for a first look.

```bash
qasight doctor
qasight doctor -c qasight.yaml
qasight doctor --strict     # unknown config keys are FAIL (exit 2), like config validate --strict
qasight doctor --json       # {"ok", "project", "checks": [{"check", "status", "detail"}]}
```

With no history yet, the database row is `INFO` and says where it will be kept.

**Output:** Rich table with Check / Status / Detail rows (`PASS`, `FAIL`, `WARN`, `SKIP`).

A `Disk` row shows the free space where the history is kept (`WARN` under `TESTO_LOW_DISK_PCT`, default 10%), and with a database a `History size` row shows the runs, database size, file size and report archives.

The `qasight` row says when PyPI has a newer release (`WARN`, with the `pip install -U` line; never a failure). The check asks `https://pypi.org/pypi/qasight/json` at most once a day (the answer is cached in `~/.cache/qasight/update-check.json`), sends nothing about the project, and is off in CI (`CI`, `GITHUB_ACTIONS`, `GITLAB_CI`, ... set) and with `TESTO_NO_UPDATE_CHECK=1`. The web UI's sidebar shows the same (`GET /api/v1/version`).

No `qasight.yaml` is `INFO`, not a failure: `qasight ingest`, `qasight ui` and `qasight run -- <command>` need none. Exits **2** on hard failures (a config named with `-c` that is missing, a config that doesn't load, or missing required executables) — see [Troubleshooting and Error Codes § Commands that use exit codes](Troubleshooting%20and%20Error%20Codes.md#commands-that-use-exit-codes).

---

## `qasight plugins`

Lists the built-in frameworks and reporters, then every installed [plugin](#plugins) with the package that registered it.

```bash
qasight plugins            # table
qasight plugins --check    # also import each plugin and verify its interface
qasight plugins --json
qasight plugins new my-runner [--dir DIR]   # start a plugin package
```

Exits **1** when `--check` finds a plugin that fails to import or does not implement its interface; otherwise **0**.

`qasight plugins new NAME` writes `testo-NAME-plugin/`, a working package to start from: `pyproject.toml` with both entry points (framework `NAME`, reporter `NAME-summary`), the adapter and reporter in `testo_NAME_plugin/__init__.py`, a `runner.py` that runs unittest and writes one Allure result per test (replace it with your runner), a `qasight.yaml` with a `unit` cycle using the plugin, and a test that checks the plugin loads. It is [`examples/plugin`](https://github.com/arieleven/qasight/tree/main/examples/plugin) under your name. Names are lowercase letters, digits and single hyphens; exit `2` for a bad name or a folder that exists.

---

## `qasight clean`

Remove `artifacts/` (from config or `./artifacts`) and `./temp`; optional Docker prune.

```bash
qasight clean --yes
qasight clean -y --docker
```

Without `--yes` / `-y`: refuses with exit **2**. It also refuses (exit **2**, nothing deleted) when the artifacts root or `--temp-dir` is the filesystem root, your home folder, the current folder, the config's folder, a parent of any of them, or a folder holding `.git`, `qasight.yaml` or `pyproject.toml`, so `artifacts_root: .` can't delete the project.

### `qasight clean --history`

Deletes expired run history instead of artifacts: each expired run's row, its `test_result` rows and its report copy under `static/history/<run_id>/`, oldest first, and the report archives (`qasight report list`) that break the same limits. Runs still `RUNNING` are never touched.

```bash
qasight clean --history --dry-run          # list what would go, delete nothing
qasight clean --history --yes              # apply history.retention from qasight.yaml
qasight clean --history -y --keep-days 30  # override (or set) the limits for this call
qasight clean --history -y --keep-runs 200
qasight clean --history -y --run 3f2a... --run 9c1b...  # delete just these runs
```

The limits come from the top-level `history:` section (either or both; a run goes when it breaks any):

```yaml
history:
  retention:
    days: 90            # runs that started more than 90 days ago
    runs_per_cycle: 200 # beyond each cycle's newest 200 runs
  max_file_mb: 100      # files bigger than this aren't kept in a run's history copy
```

`TESTO_RETENTION_DAYS` and `TESTO_RETENTION_RUNS_PER_CYCLE` override the file (`0` switches that limit off), so a server without a config file can still have limits; `--keep-days` / `--keep-runs` override both. `max_file_mb` (or `TESTO_HISTORY_MAX_FILE_MB`) applies when a run is recorded: bigger files are left out of its history copy and report archive, and the run lists them in `snapshot_skipped_files`. Without any limit (no `history:` section, variable or flag) it exits **2** and says so; without `--yes` (and not `--dry-run`) it exits **2**. A report copy that cannot be removed is listed and the command exits **5**; the rows are already gone. The API server applies the same section on its own every 6 hours while it runs ([Team Server § How it works](../Processes%20&%20Guides/Team%20Server.md#how-it-works)). Without a `history:` section or the variables nothing is ever deleted by age or count.

`--run ID` (repeat it for more) deletes exactly those runs, the same way, whatever the retention rules say; `--keep-days` / `--keep-runs` are ignored then. A run still running is skipped with a warning and an unknown id is reported; when nothing was deleted it exits **2**. The Runs page in the UI does the same with **Select runs** (`POST /api/v1/runs:delete`).

---

## `qasight watch`

Filesystem watcher (watchdog) re-runs a cycle after debounced changes.

```bash
qasight watch --cycle sample-pytests
qasight watch --cycle sample-pytests --path sample_target_repo --debounce-ms 750
```

Ignores `.git`, `artifacts`, `venv`, `__pycache__`, etc. Each batch invokes `qasight run` with the same cycle.

---

## `qasight init`

Sets a project up in one command: detects its test runners, writes `qasight.yaml` and the CI workflow, adds QASight's local files to `.gitignore` and records a first run. Nothing has to be edited by hand for the runners it knows.

```bash
qasight init                      # detect, write, record a first run
qasight init --dry-run            # print the files it would write; write and run nothing
qasight init --stack jest --stack go --cycle web --no-run
qasight init --interactive        # the older wizard: asks for each value, writes only the config
qasight init --scan               # monorepo: a stage per runner in every project folder; asks first
qasight init --scan --check       # also ask each runner which tests it would run (runs none)
qasight init --scan --per-package # monorepo: a cycle per package, run only when its folder changed
qasight init --pr                 # then commit the files on a new branch, push it and open a pull request
qasight init --attach --dry-run   # add QASight to the workflows that already run your tests; show the diff
qasight init --no-backfill        # don't import past CI results
```

With `gh` signed in and a GitHub `origin`, `init` also imports the results of the last 10 CI runs that uploaded them (as `qasight ingest --from-github` does), so `qasight flaky` and the Overview have history on day one. It says how many it found in one line; without `gh` it does nothing.

| Detected from | Stack (`--stack`) | Stage it writes |
|---------------|-------------------|-----------------|
| `pytest.ini`, `conftest.py`, `[tool.pytest]`, pytest in `requirements*.txt` / `pyproject.toml`, `tests/test_*.py` | `pytest` | `equipment: pytest` |
| `jest` in `package.json` | `jest` | `equipment: jest` (Jest's JSON report) |
| `vitest` in `package.json` | `vitest` | `equipment: vitest` |
| `@playwright/test` in `package.json` | `playwright` | `equipment: playwright`, `tier: e2e` |
| `cypress` in `package.json`, with a `baseUrl` in `cypress.config.*` and a `start`, `dev`, `preview` or `serve` script | `cypress` | `equipment: cypress`, `tier: e2e`, [`serve:`](../Testing%20Workflows/QA%20Strategies.md#defining-work-in-qasightyaml) that runs the script and waits for `baseUrl` (with `--stack cypress` and neither found: `npm run start` and `http://localhost:3000`, to edit) |
| `go.mod` | `go` | `command`: `go test -json ./...` into `test-results/go-test.json` |
| a `*.csproj` referencing a test SDK (xUnit, NUnit, MSTest) | `dotnet` | `command`: `dotnet test --logger trx` |
| `pom.xml` | `maven` | `command`: `mvn -B test` (or `./mvnw`), Surefire XML |
| `build.gradle(.kts)` | `gradle` | `command`: `gradle test` (or `./gradlew`) |
| `rspec` in `Gemfile`, or `.rspec` | `rspec` | `command`: `bundle exec rspec` with the JSON formatter |
| `phpunit/phpunit` in `composer.json` | `phpunit` | `command`: `vendor/bin/phpunit --log-junit` |

Cypress without a `baseUrl` or a script to start the app is left out (it needs the app running first); the command says so. In GitLab, Jenkins and CircleCI files the Cypress step starts the app in the background and waits for the URL with `curl` before `cypress run`.

**Every folder (`--scan`).** Plain `qasight init` reads the files at the top of the project. With `--scan` it looks in every folder that has a project file (up to 6 levels, skipping `node_modules`, virtualenvs, build output and hidden folders) and writes a stage per runner per folder, named after the folder (`api-pytest`, `libs-core-pytest`, `web-jest`) with `target_repo` set so it runs there. Behave and BehaveX are found from a `features/` folder (or `tests/features/`, `test/features/`, `bdd/features/`) with `.feature` files and a `steps/` folder, and `behave` or `behavex` in the folder's dependencies (else `from behave` in the step code); the stage names the features folder. Two folders with the same runner get CI jobs named after their stages, so neither replaces the other. A folder an outer stage already covers is left out and listed: Maven modules under a parent `pom.xml`, Gradle subprojects, packages under a root Jest or Vitest, and Python folders a bare `pytest` (or `pytest tests`) above them collects. `dotnet test` starts at a `.sln`, else in each test project's folder. The CI file installs and runs each stage in its folder. `--scan` prints the stages and the command each runs, then asks before writing: `--yes` (`-y`) skips the question, `--dry-run` prints the files, and with no terminal to answer nothing is written (exit `2`).

**A cycle per package (`--scan --per-package`).** Instead of one cycle with every stage, one cycle per project folder: `<cycle>-<folder>` (`shop-api`, `shop-libs-core`), and `<cycle>` for the top folder. Each folder's cycle has a [`trigger`](../Testing%20Workflows/QA%20Strategies.md#2-selective-triggers) on `<folder>/**` with `since_ref: origin/<default branch>`, so `qasight run --cycle all` runs only the packages a branch changed (the top folder's cycle always runs; a push to the default branch runs them all; `--force` runs them all). The GitHub workflow runs `all` and checks out the full history (`fetch-depth: 0`) for the comparison; each cycle gets its own pull request comment. The first run runs the cycles instead of recording result files already on disk. With the tests in one folder it writes one cycle; `--per-package` without `--scan` is exit `2`.

**Checked by the runners (`--check`).** Asks each runner to list the tests it would run, without running them: `pytest --collect-only`, `jest --listTests` (test files), `vitest list`, `playwright test --list`, `go test -list`, `dotnet test --list-tests`, `rspec --dry-run`, `phpunit --list-tests`. A stage that lists no tests is left out; one whose runner isn't installed yet or fails to list is kept and flagged, so install the project's dependencies first for a full check. Listing loads test code (pytest imports `conftest.py`, Go and .NET compile), which is why it is opt-in. pytest uses the folder's (or the project's) `.venv`, Node runners the project's own `node_modules/.bin`; nothing is downloaded. Maven and Gradle are not checked (they can't list without running). Works without `--scan` too, and with `--dry-run` (it still lists, but writes nothing).

What it writes, in the project folder (`--dir`, default here):

- **`qasight.yaml`**: one cycle, named after the folder unless `--cycle` (the same default as `pytest --qasight`), with a stage per runner.
- **The CI file** (`--ci`; `auto`, the default, picks the CI the project already uses, else GitHub Actions; `none` writes none):
  - `github`: `.github/workflows/qasight.yml`: checkout, each language's setup and dependency install (from `requirements*.txt` or the `pyproject.toml` test extra, the Node lockfile's package manager and `.nvmrc`, `go.mod`, ...), then the [GitHub Action](../Processes%20&%20Guides/CI-CD%20Pipeline%20Setup.md) running the cycle with `comment-on-pr: "true"`.
  - `gitlab`, `jenkins`, `circleci`: `.gitlab-ci.yml`, `Jenkinsfile` or `.circleci/config.yml` that run the tests and record them with `qasight ingest`, as on [Setup Snippets](../Processes%20&%20Guides/Setup%20Snippets.md). When that file exists it is left alone: the new one goes next to it (`.gitlab/qasight.gitlab-ci.yml`, `Jenkinsfile.qasight`, `.circleci/qasight.yml`) and the command says how to wire it in. With several runners, GitLab and CircleCI get a job per runner, each recording its own cycle (`<cycle>-<runner>`).
- **`.gitignore`**: `testo_history.db`, `artifacts/`, `.testo/` and `test-results/`, the ones not ignored yet.

A file that exists is kept unless `--force`; a kept `qasight.yaml` with one cycle gives the workflow its cycle name.

The first run (`--no-run` skips it): result files a test run already left in the project (JUnit XML, Jest/Vitest/Playwright/RSpec JSON, `.trx`, `go test -json`, Robot `output.xml`, `allure-results`; recognised by content, files git tracks are skipped as fixtures) are recorded like `qasight ingest` would. When there are none, the new cycle runs once. Exit code `0` once a run is recorded, even if some of its tests failed; `2` when no runner was found, `--check` found no tests in any stage, `--scan` wasn't confirmed, or an option is wrong.


**Your existing workflows (`--attach`, GitHub Actions).** Plain `init` writes `.github/workflows/qasight.yml`, which runs the tests again next to the workflow that already runs them. With `--attach` it edits the workflows in `.github/workflows/` instead, as text (comments, quoting and order stay as they were), and writes no workflow of its own:

- A test command it knows gets the flag that writes a result file in the step's working directory: `pytest` (also `python -m pytest`, `uv run pytest`) `--junitxml=qasight-pytest.xml`; `jest` / `vitest`, or an `npm` / `pnpm` / `yarn` script that runs them, the JSON report (`qasight-jest.json`, `qasight-vitest.json`; npm gets `--` before the flags); `dotnet test --logger trx --results-directory qasight-dotnet`; `rspec` the JSON formatter; `phpunit --log-junit`. Maven and Gradle write Surefire / Gradle XML already and stay as they are.
- Each job with such a step gets one QASight step after its last test step: `if: ${{ !cancelled() }}` (failing runs are recorded too), `results:` set to those files (so the Action records them instead of running a cycle), `cycle:` the project's cycle (`<cycle>-<job>` when several jobs are attached) and `comment-on-pr: "true"`.
- A `permissions:` block without `pull-requests` gets `pull-requests: write` for the comment; `read-all` or `pull-requests: read` is left alone and reported.
- Left alone and listed, never guessed: a command that isn't the last on its line (`pytest && echo ok`), one that already writes a result file, folded (`>`) scalars, Playwright (add a json or junit reporter to its config) and `go test` (needs `-json` and a redirect), and jobs that already use QASight.

`--dry-run` prints the change as a diff. When no workflow runs a known test command, `--attach` says so and writes `qasight.yml` as usual; without `--attach`, `init` says when your workflows already run tests. `--forks` and `--server` aren't added to edited workflows (set the QASight step's `comment-artifact` or `server-url` yourself). `--attach` with `--ci gitlab|jenkins|circleci` is an error (exit `2`).

**Straight to a pull request (`--pr`).** After writing (and the first run), switches to a new branch `qasight-setup` (`-2`, `-3`... if taken), commits only the files it wrote (`git commit -- <paths>`, so anything else you had staged stays staged), pushes it to `origin` and opens a pull request into the default branch with the [GitHub CLI](https://cli.github.com) (`gh pr create`). Without `gh`, or when a step fails (no `origin`, push refused), it prints the commands left to run; the exit code stays the first run's. The pull request's own comment has no baseline yet: once it is merged and the workflow has run on the default branch, later pull requests are compared with that run.

**A team server (`--server URL`).** The GitHub workflow also uploads every run to that [team server](../Processes%20&%20Guides/Team%20Server.md) (the Action's `server-url` and `server-token: ${{ secrets.TESTO_API_TOKEN }}` inputs). With the GitHub CLI and `$TESTO_API_TOKEN` set, init stores it as the repository secret (`gh secret set`, the value on stdin, never printed); otherwise it says which secret to add. For GitLab, Jenkins and CircleCI it prints the `--server` flag to add. A URL that isn't `http(s)://...` is exit `2`.

**Pull requests from forks (`--forks`).** A fork's pull request runs with a read-only token, so the comment can't be posted from it. With `--forks` the test workflow sets the Action's `comment-artifact: "true"` (and drops `pull-requests: write`), and init also writes `.github/workflows/qasight-comment.yml`: a `workflow_run` workflow that downloads the `testo-comment` artifact and posts it with `post-comments-from`. It checks out no code from the fork, posts only files that start with the `<!-- testo-summary:` marker (size-capped, `@` mentions defused), and finds the pull request by the tested commit, never from the artifact. GitHub only; ignored for other CI systems.

**Dependabot (`--dependabot`).** Also writes `.github/dependabot.yml` with weekly `github-actions` updates, when the project has none. `arieleven/qasight@v1` moves to each 1.x release by itself; this keeps `actions/checkout` and the setup actions current.
---

## `qasight ai`

AI failure summaries from the command line, with the same settings file as the UI's AI settings page (`TESTO_AI_SETTINGS_PATH`, default `artifacts/ai_settings.json`).

```bash
qasight ai setup                    # picks a provider this machine already has
qasight ai setup --provider openai_compatible --base-url http://localhost:11434/v1 --model llama3.2
qasight ai status
qasight ai summary [--cycle NAME | --run-id ID] [--refresh]
```

- **`setup`** detects, in order: `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` / `GOOGLE_API_KEY` (Gemini's free tier through its OpenAI-compatible endpoint), then the Claude Code CLI. `--provider`, `--model`, `--base-url` and `--key-env` override. `--share-test-source` also sends a short excerpt of each failing test's own source with the prompt (off by default; with a cloud provider it goes to that provider; see [Test Source in AI Summaries](../Specs%20&%20ADRs/Test%20Source%20in%20AI%20Summaries%20-%202026-11-01.md)). Only the *name* of the key's environment variable is saved, never the key. Exit `2` when nothing is found.
- **`status`** prints the provider, model, where the settings came from, whether test source is shared and whether the key variable is set.
- **`summary`** prints the AI summary of the latest failed run (of `--cycle`, or `--run-id`), generating and storing it on first use so the UI shows the same. Exit `2` when there is no failed run or the provider can't answer.
- **In CI**, set `TESTO_AI_PROVIDER` (`openai`, `anthropic`, `openai_compatible`, `claude_code`) with `TESTO_AI_MODEL`, `TESTO_AI_BASE_URL`, `TESTO_AI_KEY_ENV`, `TESTO_AI_TIMEOUT_S` (default `60`) and `TESTO_AI_SHARE_TEST_SOURCE=1` (send the failing tests' source too): they win over the settings file. The GitHub Action's `ai-summary: "true"` input adds the summary to the job summary and comment (`qasight report markdown --ai`).

## `qasight write-tests`

Writes a pytest file for one Python file with the engine you pick, like Code quality's scanners: existing tools first, all scored the same way by `qasight test-bench`. Design: [Test-Writing Engines](../Specs%20&%20ADRs/Test-Writing%20Engines%20-%202026-12-05.md).

| `--engine` | What runs | Needs |
|------------|-----------|-------|
| `claude-code` (default) | The Claude Code agent writes `tests/test_<name>_claude_code.py`, runs it and fixes it until it passes; may only run pytest | The Claude Code CLI, logged in (no API key) |
| `qasight` | The staged pipeline below (levels, mixes, planted bugs, curve) | A model: Claude Code login or `qasight ai setup` |
| `coverup` | [CoverUp](https://github.com/plasma-umass/coverup), coverage-guided LLM test generation, into `tests/test_coverup_*.py` | `pip install coverup` and its own `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`; never run on the plan login |
| `pynguin` | [Pynguin](https://github.com/se2p/pynguin), search-based generation with no model | `pip install pynguin` (Python 3.10+); it imports your code, so run it isolated |
| `hypothesis` | [Hypothesis' ghostwriter](https://hypothesis.readthedocs.io/en/latest/ghostwriter.html), a property test per public function with no model, into `tests/test_<name>_hypothesis.py`. Tests that fail on the current code are taken out and listed under `failing_on_current` (a crash on some input: a bug, or input the code rejects by design) | `pip install 'hypothesis[cli]'` in the project's Python (`--python`); it imports your code |

Default: `--engine` > `QASIGHT_WRITE_TESTS_ENGINE` (or `settings: {write_tests: {engine}}` in `qasight.yaml`) > `qasight` when a pipeline-only option is given (`--quality`, `--steps`, `--drafts`, `--rounds`) > the engine picked in **Settings → Test writing** > `claude-code`. `qasight write-tests --engines` lists the engines, whether each can run here, and which engine and probe setting a run would use and why. Another engine's run gets the same `--assess` score, `score_version` and `written` fingerprints, and is recorded, but stays off the level curve (it has no levels); `--model` passes the model to Claude Code or CoverUp. Exit `3` when the engine can't run or writes nothing.

The `qasight` engine is a staged pipeline that scores the tests against planted bugs and keeps tokens and quality for the cost and quality curve (UI: **Settings → Test writing**). Design: [Test-Writing Pipeline and Quality Curve](../Specs%20&%20ADRs/Test-Writing%20Pipeline%20and%20Quality%20Curve%20-%202026-12-04.md). Code: `qasight/services/test_writing/`.

```bash
qasight write-tests src/shop/cart.py                     # Claude Code agent (the default engine)
qasight write-tests src/shop/cart.py --engine pynguin    # no model; or coverup with its own API key
qasight write-tests src/shop/cart.py --engine hypothesis # property tests, no model
qasight write-tests src/shop/cart.py --properties        # Claude Code, then a Hypothesis property pass
qasight write-tests src/shop/cart.py --engine qasight    # pipeline, level from the curve's default, else review
qasight write-tests src/shop/cart.py -q write --drafts 3 # three drafts merged without a model
qasight write-tests src/shop/cart.py --quality raise-bar # one run gives every level's point
qasight write-tests src/shop/cart.py --model haiku+sonnet # Haiku writes, Sonnet reviews and hunts
qasight write-tests src/shop/cart.py --spec ticket.md --quality write
qasight write-tests src/shop/cart.py -q write --model opus # Claude Code model aliases: haiku, sonnet, opus
qasight write-tests shop/tax.py --fixed fixed/shop/tax.py # the code's correct version: cemented bug, real doubts
qasight write-tests shop/tax.py --assess tests/test_tax.py  # score an existing test file; no model call
qasight write-tests --engines                           # engines, readiness, the default and why
qasight write-tests --plan --quality review              # the steps a level runs; no model call
qasight write-tests --curve [FILE] [--import runs.jsonl] # the recorded curve, one per model
qasight write-tests --curve --model sonnet               # one model's curve
```

| Option | Meaning |
|--------|---------|
| `--quality`, `-q` | `write` (write and fix: spec list, context, examples, write, run and repair, trust checks), `review` (+ self-review, reviewer, coverage), `bug-hunt` (+ planted bugs, more attempts, second round), `raise-bar` (+ a loop: once every planted bug is caught, harder planted bugs and tricky inputs, until nothing is left). The first names `quick`, `balanced`, `max` still work. Default: `--quality` > `TESTO_WRITE_TESTS_QUALITY` / `settings: {write_tests: {quality}}` > the level picked on the curve in the UI > `review` |
| `--steps a,b,c` | Run these step ids (in the pipeline's order) instead of a level; `write` is always included |
| `--spec FILE` | Spec, ticket or docs the tests follow |
| `--out FILE`, `--force` | Test file to write (default `tests/test_<name>_qasight.py`); refuses to replace one without `--force` |
| `--tests FILE` | Existing tests to score with (default: the test files that import the target) |
| `--provider`, `--model`, `--reviewer-model` | Model override; default is the `qasight ai setup` provider, else the Claude Code CLI with its own login (no key). Without `--model` (and `--provider`): `QASIGHT_WRITE_TESTS_MODEL` / `TESTO_WRITE_TESTS_MODEL` > the model picked on the curve in the UI > the provider's own. `--reviewer-model` gives the reviewer step (and the no-op check) a different model. A mix `WRITER+HUNTER` (`haiku+sonnet`) has the hunter answer the reviewer's critique, planted bugs, more attempts, raising the bar and the no-op check, and the writer everything else; it is its own curve. With `--curve`, `--model` shows only that model's runs |
| `--python PATH` | Interpreter that runs the tests (default: the one running qasight) |
| `--max-mutants N` | Planted bugs (default 60); half guide the planted-bug step, half are kept for the score |
| `--park-doubts` | Mark doubted tests `xfail(strict=True, reason="qasight-doubt: ...")` so the suite is green; by default they stay red |
| `--measure-steps` | Score after every step, not only at the end of each level |
| `--assess TESTS` | Score an existing test file for FILE on every part of the overall score (no model call); with `--tests` and `--fixed` |
| `--fixed FILE` | The code's correct version, when FILE carries a known real bug: scores whether the tests cement it and how many doubts are real |
| `--no-assess` | Skip the whole-suite assessment at each level end |
| `--rounds N` | `raise-bar`: rounds of the loop at most (default 4) |
| `--probe` / `--no-probe` | Default: `QASIGHT_WRITE_TESTS_PROBE` (or `settings: {write_tests: {probe}}`) > the probe switch in Settings → Test writing > off. Add the probe step, with any engine: read the target with `ast` for the inputs writers skip (each option's odd values alone, pairs of options the code reads together first, near-miss negatives for the literals it matches, machine constants such as `os.pathsep` to patch, `match=` for every `pytest.raises`) and ask for tests covering them. In the pipeline it runs after the trust checks and is in no level, so the curve keeps its meaning; Claude Code gets it as a second pass. ruff's PT011/PT012/PT017 findings are fixed in the same pass. From the [missed-bug study](../Specs%20&%20ADRs/Test-Writing%20Engines%20-%202026-12-05.md) |
| `--properties` | `claude-code` engine: a further pass where Claude adds Hypothesis property tests (round trips, invariants, agreement with a simpler computation, odd values, options drawn together), starting from the ghostwriter's skeleton. Every `@given` test is pinned to derandomized settings with no example database, so it finds the same inputs each run. Needs `hypothesis[cli]` in the project's Python; without it the pass is skipped and noted |
| `--drafts N` | The write step asks for N drafts (1 to 8, default 1) and merges them without a model: imports once, the first helper of a name, every test (a clashing name gets `_d<N>`). Testuary's first phase |
| `--engine` | `claude-code`, `qasight`, `coverup`, `pynguin` or `hypothesis`; see the table above |
| `--engines` | List the engines with a readiness check and the engine and probe a run would use (and why); no model call |
| `--no-stop-early` | Run the second round even when no planted bug is left to catch |
| `--no-judge` | Skip the no-op check: by default one model call at the end names the uncaught held-out planted bugs that change no result (with a reason each), and they leave the score |
| `--no-record` | Don't keep the run for the curve |
| `--json` | The run record as JSON (on by itself for coding agents) |

Quality is the share of held-out planted bugs that the related existing tests plus the new file catch, counting only tests that pass on the current code; the 0-token point is the existing tests alone. Planted changes that change no result (`x > 5` to `x >= 5` where both give the same value at 5) can't be caught by any test; the no-op check leaves them out of every point, and the run lists them under `equivalent` with the score before the check as `quality_raw`. Each model (and mix) gets its own curve (`models` in the JSON), so the UI can compare them and save a model and level pair; `best` names the cheapest model and level reaching the top quality against the dearest one there, and `--curve` prints it. A `raise-bar` run also reports `quality_hard` (the harder planted bugs' held-out half), its rounds under `bar`, and tokens and cost per model under `by_model`. Context packing includes the project modules the target imports. Each level end and the run's end also get an `overall` score (0 to 100) from eight weighted parts: bugs caught on both bars, unseen bug kinds, surviving a refactor, not cementing a real bug, FIRST, test code, lean, and real doubts, listed under `assessment` ([Overall Test Score](../Specs%20&%20ADRs/Overall%20Test%20Score%20-%202026-12-05.md)); `best` ranks on it when every point has one. Design: [Mixed Models and Raise the Bar](../Specs%20&%20ADRs/Mixed%20Models%20and%20Raise%20the%20Bar%20-%202026-12-05.md). Tokens are input (with cache writes) plus output over every model call; cache reads and the API-price cost are reported apart. The target file is changed in place while a planted bug runs and always restored (`<file>.qasight-original` is put back on the next run if a process was killed). Python and pytest only for now.

Exit codes: `0` written; `1` written, and some tests fail because the code may be wrong (listed under `doubts`, the only part a person needs to read); `2` bad input, no model, or the test file already exists; `3` the model failed part-way (what was written is kept and reported).


Each run record also carries `score_version` (runs are only compared within one version) and `written`, the body hash of each test it wrote, which `qasight test-bench kept` reads.

---

## `qasight test-bench`

Scores test writing on outside benchmarks with outside tools, so the headline number isn't our own score. Real bugs from BugsInPy, scored the Defects4J way: tests are written on the fixed code, must pass 5 runs in a row there, and the task counts as detected when one fails on the buggy code. mutmut and coverage.py run beside it, everything runs as an Inspect AI task, and the held-out split is frozen with its looks counted. Design: [Outside Benchmarks for Test Writing](../Specs%20&%20ADRs/Outside%20Benchmarks%20for%20Test%20Writing%20-%202026-12-05.md). Code: `qasight/services/test_writing/bench/`. Needs `pip install 'qasight[bench]'`; BugsInPy also needs git and Docker.

```bash
qasight test-bench suites                          # shop (3 sample bugs) and bugsinpy (229 by default)
qasight test-bench check bugsinpy --limit 20       # developer tests, no model: pass on fixed, fail on buggy
qasight test-bench check bugsinpy --split all --all -j 4 --prune-images   # every bug, 4 at a time
qasight test-bench split bugsinpy                  # the frozen tune, held-out and reserve sets
qasight test-bench run bugsinpy --model haiku --quality review --limit 10
qasight test-bench run bugsinpy --solver pynguin   # the no-model baseline
qasight test-bench run bugsinpy --solver hypothesis # property tests, no model
qasight test-bench run bugsinpy --solver claude-code --model sonnet --properties
qasight test-bench run bugsinpy --solver claude-code --model sonnet   # plain Claude Code agent
qasight test-bench run bugsinpy --solver saved --from bench-results/bugsinpy-tune-claude-code-...  # rescore, no model
qasight test-bench run bugsinpy --split holdout --model haiku+sonnet   # counted look
qasight test-bench report bench-results/           # detection with 95% intervals, paired tests
qasight test-bench kept                            # write-tests tests still in git, by model
```

| Command or option | Meaning |
|-------------------|---------|
| `check SUITE [--id ID] [--limit N] [--split tune\|holdout\|reserve\|all] [--all] [-j N] [--prune-images]` | Runs each task's developer test with no model, on the tune side by default. `--limit` (here and in `run`) takes tasks from each project in turn, so a sample isn't one project. `-j` checks several tasks at once; `--prune-images` removes each task's environment image afterwards (saves disk; a later run rebuilds it). Results, with the reason for each failure, go to `~/.cache/qasight/bench/<suite>-validated.json` (`QASIGHT_BENCH_CACHE`) after every task, on top of the checked list shipped in `bench/splits/<suite>-checked.json`. Exit `1` when none pass |
| `split SUITE [--freeze] [--dir]` | Shows the frozen split. `--freeze` draws it once, whole projects per side, about 30% held out, and refuses to redraw |
| `split SUITE --freeze --stratified [--holdout-project P] [--keep-tune ID] [--cap N] [--replace]` | Splits only checked tasks: projects named with `--holdout-project` are held out whole (unseen projects); every other project gives 30% of its checked tasks to the held-out side, at most `--cap` (default 20), and the rest of that share goes to a reserve nothing runs on. `--keep-tune` pins tasks already tuned on. `--replace` redraws a frozen manifest |
| `run SUITE --split tune\|holdout` | Default `tune`. `holdout` is logged per score version; after 3 looks it needs `--extra-look` |
| `--solver qasight\|claude-code\|coverup\|pynguin\|hypothesis\|gold\|saved` | `saved --from RUN_FOLDER` scores one earlier run's kept tests again with no model call, so an old run gains today's metrics. Every `write-tests` engine: our pipeline (`--quality`, `--model`, `--provider`, `--drafts` as in `write-tests`), the Claude Code agent (`--model`), CoverUp (`--coverup PATH`, `--model`, its own API key), Pynguin (`--pynguin PATH` on the host, the task image on Docker tasks), Hypothesis' ghostwriter (installed into the task's environment when missing), or the developers' tests as the ceiling. Rows are labelled `solver:model` |
| `--probe` | `qasight` and `claude-code` solvers: add the probe step (rows labelled `+probe`) |
| `--properties` | `claude-code` solver: add the Hypothesis property pass (rows labelled `+properties`) |
| `--id`, `--limit`, `--epochs` | Pick tasks (must be in the split), cap them, repeat each one |
| `--unchecked` | Also run tasks that never passed `check` (not for reporting) |
| `--no-mutation`, `--no-assess` | Skip mutmut, or skip our overall score. Projects older than Python 3.10 get mutmut 2.5.1 (through `uvx`, or `QASIGHT_MUTMUT2`), which runs the tests as a command, so it works inside a BugsInPy container; its score is reported as tool `mutmut2` and never averaged with mutmut 3's. Tests that fail on the fixed code (a writer's doubts) are left out of the mutation run, which needs a green suite, and listed under `deselected`; `report` says how many tasks a mutation mean covers. On a Docker task (BugsInPy), Pynguin runs inside the task's own image (0.17.0 on 3.8 and 3.9, the latest on 3.10+) or, for 3.6 and 3.7 where no release runs, in a Python 3.10 side image whose tests are scored in the task image; a strict xfail (Pynguin's expected exception) counts as green on the fixed code. Elsewhere it is marked not applicable below Python 3.10 |
| `--pynguin-mode auto\|image\|side`, `--pynguin-seconds N` | Pynguin on Docker tasks: `auto` (default) picks `image` when a release fits the project's Python, else `side`, and tries `side` too when the image run writes nothing; search time per task (default 60). Rows record the mode, Python and Pynguin version in `meta` |
| `--out DIR` | Results folder (default `bench-results/`): `rows.jsonl`, `summary.json`, `tests/`, and Inspect logs in `inspect/` (`inspect view --log-dir`) |
| `report PATH` | Summary of saved rows: per solver, detected with a Wilson 95% interval, mutmut and coverage means, our score as a guide, cost; McNemar's exact test for solvers on the same tasks |
| `kept` | Tests that `write-tests` wrote and that are still in git-tracked files, as kept, edited or removed, by model |
| `--json` | Machine-readable output (on by itself for coding agents) |

`QASIGHT_BENCH_DOCKER_ARGS` adds flags to every `docker run` (a proxy, a CA bundle, `--network host`). Environment images fill what BugsInPy's frozen requirements miss (the project's own dependencies, test-only packages from its test requirement files and `tox.ini`) under a constraints file, so no pinned version changes; a pin the index no longer serves falls back to its release or the newest patch of its series. C extensions build with `CFLAGS=-O0 -Wno-error=<name>…`, so warnings today's gcc adds don't stop an old `-Werror` build (pandas). Exit codes: `0` done; `1` `check` found no valid task; `2` bad input, an edited or missing split, a task outside the split, or the look limit reached.
---

## `qasight server init`

Write the files to run a [team server](../Processes%20&%20Guides/Team%20Server.md) with Docker Compose.

```bash
qasight server init                                   # ./qasight-server/
qasight server init --dir /srv/testo --domain qasight.example.com --admin ada
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--dir` | `qasight-server` | Folder to write into (created) |
| `--domain` | none | Also write a `Caddyfile` and `docker-compose.override.yml` with [Caddy](https://caddyserver.com), which gets the HTTPS certificate itself, and publish the server's own port on `127.0.0.1` only (`TESTO_SERVER_PORT`) |
| `--admin NAME` | none | `TESTO_AUTH=accounts`, with this admin created on the server's first start; its generated password is `TESTO_ADMIN_PASSWORD` in `.env` |
| `--force` | off | Overwrite the files (and generate a new token) |

It writes `docker-compose.yml` (the repository's `deploy/server/docker-compose.yml`, which ships in the package, without its `build:` sections) and `.env`, created with mode `600`, holding a generated `TESTO_API_TOKEN` (64 hex characters) and `POSTGRES_PASSWORD`. Secrets go only to `.env`, never to the terminal. It then prints `docker compose up -d`, the URL, and the `qasight init --server` / `qasight ingest --server` lines for CI. Exit `2` for a bad domain or admin name, or files that exist without `--force`.

---

## `qasight users`

Accounts for a team server that runs with `TESTO_AUTH=accounts` ([Team Server § Accounts](../Processes%20&%20Guides/Team%20Server.md#accounts)). It writes to the database in `DATABASE_URL`, so run it where the server's database is reachable (for the compose file: `docker compose exec server qasight users …`).

| Command | Effect |
|---------|--------|
| `qasight users add NAME [--role viewer\|runner\|admin] [--password-stdin]` | Create an account (default role `viewer`). Prompts for the password twice unless `--password-stdin`; at least 10 characters |
| `qasight users list` | Usernames, roles and creation dates |
| `qasight users set-role NAME ROLE` | Change the role |
| `qasight users reset-password NAME [--password-stdin]` | Set a new password |
| `qasight users sign-out NAME` | Sign the account out of every browser |
| `qasight users remove NAME` | Delete the account and its per-cycle roles (its audit log lines stay) |
| `qasight users grant NAME ROLE PATTERN` | Give the account `ROLE` on the cycles matching `PATTERN` (a name, or a glob such as `'shop-*'`), above or below its own role ([Team Server § Roles per cycle](../Processes%20&%20Guides/Team%20Server.md#roles-per-cycle)). Granting the same pattern again replaces it |
| `qasight users revoke NAME PATTERN` | Remove that grant; the account's own role applies there again. Exit `2` when there is none |
| `qasight users grants [NAME]` | List per-cycle roles, one account's or everyone's |

`set-role`, `reset-password` and `sign-out` all end the account's existing sessions. Exit code `2` for a bad name, password or role, or an unknown account.

---

## `qasight lease`

Give each parallel worker its own key from a resource pool (`resources:` in `qasight.yaml`), so no two workers, on this machine or on other laptops, use the same VM, device or account at once. Guide: [Shared Resource Pools](../Processes%20&%20Guides/Shared%20Resource%20Pools.md).

```bash
qasight lease run flow-vms -- pytest tests/flows      # hold a key while the command runs
qasight lease run flow-vms -l win11 --wait 10m -- ./run_flow.sh
LEASE=$(qasight lease take flow-vms --ttl 2h)          # prints "<key> <lease id>"
qasight lease heartbeat "${LEASE#* }"; qasight lease release "${LEASE#* }"
qasight lease list                                     # who holds what, how many wait
```

| Command | Effect |
|---------|--------|
| `qasight lease run POOL [-l LABEL] [--wait 30m] [--note TEXT] -- CMD...` | Wait for a key, run `CMD` with `TESTO_RESOURCE_ID`, `TESTO_RESOURCE_POOL`, `TESTO_RESOURCE_LABELS`, `TESTO_RESOURCE_DATA`, `TESTO_RESOURCE_<NAME>` per data value and `TESTO_LEASE_ID` set, heartbeat while it runs, give the key back when it ends. Exits with `CMD`'s exit code |
| `qasight lease take POOL [-l LABEL] [--wait 30m] [--ttl DURATION] [--json]` | Take a key and print `<key> <lease id>` (or JSON with the env vars). Nothing heartbeats it: it lives `--ttl` (default the pool's `lease_ttl`) unless you call `heartbeat` |
| `qasight lease heartbeat LEASE_ID` | Keep a lease alive for another TTL. Exit `1` when it is gone |
| `qasight lease release LEASE_ID [--clean]` | Give the key back. `--clean`: you reset it yourself, so the next taker gets `TESTO_RESOURCE_CLEAN=1` |
| `qasight lease list [POOL] [--json]` | Each pool's keys: free (and whether it was left clean), held (by whom, since when), expired (free again after the pool's `reuse_delay`) or disabled, and how many requests wait |
| `qasight lease disable POOL KEY [--reason TEXT]` / `enable POOL KEY` | Take a broken key out of the pool, put it back |
| `qasight lease free POOL KEY` | Take a key back from its holder (needs `admin` on a server with accounts) |
| `qasight lease demo [--clear]` | Fill this machine's database with made-up pools (`demo-flow-vms`, `demo-phones`, `demo-license-seats`), some keys held by invented people, one disabled and two requests waiting, to try `qasight lease list` and the Resources page. Never touches a team server. `--clear` gives the keys back |

| Flag | Default | Meaning |
|------|---------|---------|
| `-l`, `--label` | none | Only keys with this label; repeat for several |
| `--wait` | `30m` | How long to wait for a free key: `90s`, `10m`, `2h`, `0` (try once) or `forever` |
| `--server` | `$TESTO_SERVER_URL` | Team server that keeps the leases (token from `$TESTO_API_TOKEN`). Unset: this machine's run-history database |
| `--config` | discovery | `qasight.yaml` with the pools |

Exit codes: `2` for an unknown pool, a bad config or no command after `--`; `3` when no key came free within `--wait`, the pool has no usable key (none match the labels, or all are disabled), or the server can't be reached; `1` when `heartbeat` or `disable`/`enable`/`free` finds nothing to act on.

---

## `qasight lease pools`

Alias: `qasight pool` (the name before 1.8; it keeps working, and every example below works with either).

Compare resource pools with the keys that really exist, and add or remove keys with the pool's own `provider` commands. QASight never creates or deletes a key on its own: `add`, `remove` and `sweep` are dry runs unless `--apply`. Guide: [Shared Resource Pools](../Processes%20&%20Guides/Shared%20Resource%20Pools.md#compare-the-pool-with-what-really-exists).

| Command | Effect |
|---------|--------|
| `qasight lease pools status [POOL] [--check] [--json]` | Read-only. For each pool: which keys `provider.list` shows (`yes`, `missing`, or `?` without a list command), which listed keys aren't in the pool, and each key's lease state. `--check` runs `on_check` on every free key that exists |
| `qasight lease pools add POOL [KEY...] [-n N] [--apply] [--yes]` | Make keys with `provider.create`: the names given, or `N` names `<name_prefix><n>`. Stops at `max_items`. Doesn't edit your config |
| `qasight lease pools remove POOL KEY... [--apply] [--yes]` | Remove keys with `provider.destroy`. Skips keys in `items`, held keys, names without `name_prefix` and keys `provider.list` doesn't show |
| `qasight lease pools sweep POOL [--apply] [--yes]` | Remove leftovers: keys `provider.list` shows with `name_prefix` that aren't in the pool or held, 5 at a time |
| `qasight lease pools log [POOL] [--limit 20] [--json]` | Every `create`/`destroy` run with `--apply`: when, which key, who and from where, and how it went |

`add`, `remove` and `sweep` print the commands and run nothing without `--apply`; with it they ask first unless `--yes`. They need the verb under `provider.allow`, take at most 5 keys per command, and are refused when `TESTO_PROVIDER_ACTIONS=0`.

Flags `--server` and `--config` as for `qasight lease`. Exit codes: `0` done (or a dry run), or every pool matches for `status`; `1` a key is missing, not in the pool or fails its check (`status`), or a command failed or every key was skipped (`add`/`remove`/`sweep`, also when you answer no); `2` an unknown pool, a bad config, a verb that isn't allowed, too many keys, or `TESTO_PROVIDER_ACTIONS=0`; `3` a `provider.list` command failed, the lease server can't be reached, or a command ran but logging it failed (nothing more runs).

---

## `qasight split`

Split a cycle's tests into shards that take about the same time, from each test's median time over the cycle's recent runs (longest test first, each to the shard with the least time so far). For CI matrix jobs, or one shard per key of a pool. Guide: [Shared Resource Pools § Split tests by time](../Processes%20&%20Guides/Shared%20Resource%20Pools.md#split-tests-by-time).

```bash
qasight split --cycle flows --shards 4                       # table: tests and time per shard
pytest --collect-only -q | qasight split --cycle flows --shards 4 --index 2 --tests -   # shard 2's node ids
qasight split --cycle flows --shards 4 --json                # every shard, with its tests
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--cycle` | required | Cycle whose test times to use |
| `--shards` | required | How many shards |
| `--index I` | none | Print only shard I's tests (1 to `--shards`), one per line |
| `--tests FILE` | the cycle's history | Tests to split, one per line (`-` reads stdin). pytest node ids are matched to their recorded names |
| `--stage` | all | Only this stage's tests |
| `--server` | `$TESTO_SERVER_URL` | Read the times from a team server (token from `$TESTO_API_TOKEN`) |
| `--window` | `20` | Recent runs to take the times from |
| `--allow-empty` | off | With `--index`, exit `0` and print nothing when the shard has no tests (fewer tests than shards) |

Tests with no recorded time count as a typical (median) test; with no history at all the split is round robin. The split depends only on which tests there are and their times, not their order, so every shard that sees the same history picks the same tests. Exit codes: `2` for a bad `--index` or unreadable `--tests`, `3` when the server can't be reached, `1` when there is nothing to split or (without `--allow-empty`) the `--index` shard is empty, since an empty `pytest $(qasight split ...)` would run every test. A `--server` (or `$TESTO_SERVER_URL`) that isn't an `http(s)://host` URL exits `2` here and in `qasight ingest` and `qasight lease`.

---

## `qasight affected`

Pick the tests a change can affect, and say why each one was picked. Opt-in: nothing runs fewer tests unless you use this command or [`pytest --qasight-affected`](#pytest---qasight). Design: [Affected Test Selection - 2026-10-30](../Specs%20&%20ADRs/Affected%20Test%20Selection%20-%202026-10-30.md).

```bash
qasight affected                                   # tests to run, each with its reasons
qasight affected --base origin/develop --json      # the selection, reasons and per-file decisions
npx jest $(qasight affected --list)                # nothing printed = run everything
git diff --name-only HEAD~1 | qasight affected --changed -
```

| Flag | Default | Meaning |
|------|---------|---------|
| `--base REF` | `affected.base`, else the pull request's target branch in CI, else `origin/main` | Diff the working tree (and untracked files) against the merge base with this |
| `--changed FILE` | git diff | Changed files, one per line, relative to the repo root (`-` reads stdin) |
| `--coverage FILE` | `affected.coverage` | coverage.py JSON with test contexts: `pytest --cov --cov-context=test`, then `coverage json --show-contexts` |
| `--config` | discovery | `qasight.yaml` with the `affected:` section |
| `--list` | off | Only the tests, one per line; prints nothing when everything should run |
| `--json` | off | `run_all`, `run_all_reasons`, `nothing_to_run`, `tests` (with `reasons`) and `files` (each changed file's outcome) |

Each changed file maps to tests by the first of: `run_all_when` (run everything), `ignore` (no test), a changed test file (it runs), `rules`, the coverage report. Anything else, an unknown base or an empty diff runs everything, with the reason. Exit codes: `0` for any selection, including "run everything"; `2` for a bad config, an unreadable `--changed` or `--coverage`, or both `--list` and `--json`.

```yaml
affected:
  base: origin/main            # optional
  coverage: coverage.json      # optional, relative to this file
  run_all_when: ["src/core/**"]   # added to conftest.py, pyproject.toml, lockfiles, qasight.yaml
  ignore: ["docs/**", "*.md"]
  test_files: ["test_*.py"]    # replaces the built-in names of test files
  rules:
    - changed: "src/payments/**"
      tests: ["tests/payments/**", "tests/test_api.py::test_checkout"]
```

---

## `qasight backup` / `qasight restore`

Copy the whole run history (every database table and each run's stored results under `static/history/`) into one `.tar.gz`, and load it back, into the same or another database (SQLite, Postgres, MySQL).

```bash
qasight backup                                   # ./testo-backup-<date>-<time>.tar.gz
qasight backup --out /backups/testo.tar.gz --no-files
DATABASE_URL=postgresql://... qasight restore testo-backup-20261101-090000.tar.gz
qasight restore old.tar.gz --replace --yes       # delete the current history first
```

| Flag | Default | Meaning |
|------|---------|---------|
| `backup --out` / `-o` | `testo-backup-<UTC time>.tar.gz` | Where to write it (written as `.partial`, then renamed) |
| `backup --no-files` | off | Tables only, without the per-run result snapshots (Compare, flaky and the test page need those for old runs) |
| `restore PATH` | required | A file `qasight backup` wrote |
| `restore --replace` | off | Empty the tables first. Without it, a database that already has runs is refused |
| `restore --yes` / `-y` | off | Don't ask before `--replace` |

Only columns today's tables have are written, so an older backup restores into a newer version. The AI settings file (it holds API keys) is never included; the `user_account` table holds password hashes, so keep backups as private as the database. Exit `0` on success, `2` for a file that isn't a backup or a database that already has runs, `3` when the database can't be reached.

---

## `qasight version`

Not listed in `qasight --help`; `qasight --version` is the same.

```bash
qasight version
# qasight 0.1.0

# Equivalent top-level eager flag (works before/instead of a subcommand):
qasight --version
qasight -v
```

---

## `pytest --qasight`

qasight installs a pytest plugin (entry point `pytest11`, `qasight/pytest_plugin.py`). The `pytest-qasight` package ([`integrations/pytest-qasight/`](https://github.com/arieleven/qasight/tree/main/integrations/pytest-qasight)) installs the same thing under a `pytest-*` name. It does nothing unless asked:

| Option | Effect |
|--------|--------|
| `--qasight` | Record this session as a run (also `TESTO_RECORD=1`) |
| `--qasight-cycle NAME` | Cycle to record under; implies `--qasight`. Default: the rootdir's name |
| `--qasight-tier unit\|integration\|e2e` | Pyramid tier of the tests (default `unit`) |
| `--qasight-server URL` | Upload to a [team server](../Processes%20&%20Guides/Team%20Server.md) instead (default `$TESTO_SERVER_URL`, token from `$TESTO_API_TOKEN`) |
| `--qasight-no-live` | With `--qasight-server`: don't send each result to the server while the tests run (also `$TESTO_LIVE=0`). By default the server's dashboard shows the session under **Running now**, with its progress and first failures, until the report is uploaded at the end ([Team Server § Live results](../Processes%20&%20Guides/Team%20Server.md#live-results)) |
| `--qasight-resource POOL` | Give each worker its own key from this [resource pool](../Processes%20&%20Guides/Shared%20Resource%20Pools.md#use-a-pool-in-a-cycle) (from `qasight.yaml`, or `$TESTO_RESOURCE_SPEC` set by a stage's `resources:`). Tests read it from the variables or the `testo_resource` fixture |
| `--qasight-resource-per worker\|test` | One key per worker (default) or a fresh one per test |
| `--qasight-resource-label LABEL` | Only keys with this label (repeat for more) |
| `--qasight-resource-wait DURATION` | How long to wait for a key (default `30m`); then the test fails |
| `--qasight-shard I/N` | Run only shard I of N, split by time like [`qasight split`](#qasight-split) (also `$TESTO_SHARD`). Bad value or unreachable server: usage error (exit `4`), never a guess |
| `--qasight-affected` | Run only the tests the changes since the baseline branch can affect, like [`qasight affected`](#qasight-affected) (also `$TESTO_AFFECTED=1`); deselects the rest before `--qasight-shard` splits. The summary lists what was picked and why, or why everything ran. A picked Python test that isn't collected runs everything; when only ignored files changed, no test runs and pytest exits `0` |
| `--qasight-affected-base REF` | Branch or commit `--qasight-affected` diffs against (default as `qasight affected --base`) |
| `--qasight-failed-first` | Run the tests that failed last time first, then flaky ones, then ones that failed in the last 20 runs, then the rest in pytest's order (also `$TESTO_FAILED_FIRST=1`). History comes from the same cycle as `--qasight-timings` (local, or `--qasight-server`). Applies after `--qasight-affected` and `--qasight-shard`; works with pytest-xdist. The summary says how many moved; when no history can be read, pytest's order is kept |
| `--qasight-timings CYCLE` | Cycle whose test times `--qasight-shard` uses (default `$TESTO_CYCLE`, which `qasight run` sets, else the rootdir's name; from `--qasight-server` / `$TESTO_SERVER_URL` when set) |

The session's JUnit XML (yours if `--junitxml` is set, else a temporary file in a `.testo-*` folder of the rootdir, removed afterwards) is recorded through the same path as `qasight ingest`, into a `pytest` stage, and the run writes `artifacts/` like `qasight ingest` does. One line in pytest's summary says where it went. Recording never changes pytest's exit code: a problem is reported on that line instead. The one exception is quarantine: when pytest exits `1` and every failed test matches the cycle's quarantine (the `quarantine:` rules of a `qasight.yaml` cycle with that name, plus the stored list of [`qasight quarantine`](#qasight-quarantine), read from `--qasight-server` when set), the session exits `0` and a `qasight: exit 0 because every failed test is quarantined …` line names them. Nothing is recorded when no tests ran, or on a pytest-xdist worker (the controller records).

---

## Other entry points (not `qasight` Typer tree)

| Command | Package | Role |
|---------|---------|------|
| `qasight-api` | `qasight_api` | FastAPI server (React UI backend) |

The v1.0 `uqo` command (including its `uqo run --config` headless format with `--ghost`, `--json`, `--stream-json`) and the `testo-ui` Streamlit app were removed in v1.1; use `qasight run --cycle … --ci` and the React frontend.

---

## Environment variables (common)

| Variable | Effect |
|----------|--------|
| `DATABASE_URL` | Overrides `database.url` in YAML for archives / list |
| `TESTO_NO_UPDATE_CHECK` | `1` stops `qasight doctor` and the UI from asking PyPI whether a newer qasight is out (already off in CI) |
| `TESTO_HOME` | Where per-run report copies (`static/`, `static_reports/`) are written. Default: `./.testo` for a `pip install`, the repository root for a source checkout ([Architecture Overview § Artifact layout](../Architecture/Architecture%20Overview.md#artifact-layout)) |
| `INFLUXDB_URL`, `INFLUXDB_TOKEN`, `INFLUXDB_ORG`, `INFLUXDB_BUCKET` | Push run KPIs to InfluxDB after each run |
| `PROMETHEUS_PUSHGATEWAY_URL`, `PROMETHEUS_JOB_NAME` | Push run KPIs to a Prometheus Pushgateway after each run |
| `TESTO_SLACK_WEBHOOK_URL`, `TESTO_TEAMS_WEBHOOK_URL` | Webhooks for `qasight notify` and the `slack` / `teams` reporters |
| `TESTO_SMTP_HOST`, `TESTO_SMTP_PORT`, `TESTO_SMTP_SECURITY`, `TESTO_SMTP_USER`, `TESTO_SMTP_PASSWORD`, `TESTO_SMTP_FROM` | Mail server for `qasight notify --to email` (`TESTO_SMTP_SECURITY`: `starttls` default, `ssl` or `none`; port 587, or 465 with `ssl`) |
| `TESTO_REPORT_EMAIL_TO` | Comma-separated recipients for `qasight notify --to email` without `--email-to` |
| `TESTO_CHROMIUM` | A Chrome or Chromium for `qasight export pdf` / `png`, instead of Playwright's own download |
| `TESTO_AUTO_METADATA` | `0`: don't fill in a run's release from the CI tag or its environment from the CI runner's OS |
| `TESTO_GITLAB_TOKEN` | GitLab token with `api` scope for [`qasight ci publish`](#qasight-ci-publish)'s merge request comment |
| `TESTO_ISSUES` | `github`: after every recorded run, open an issue per newly flaky test and close fixed ones ([`qasight issues sync`](#qasight-issues-sync)) |
| `TESTO_GITHUB_TOKEN`, `GITHUB_TOKEN` | Token for those issues (`issues: write`); the first one set wins |
| `TESTO_ISSUES_REPO` | `owner/name` for the issues, instead of the repository the runs recorded |
| `TESTO_ISSUES_LABELS` | Comma-separated labels on the issues (default `flaky-test`; empty for none) |
| `TESTO_ISSUES_ASSIGN` | `1`: assign the test's CODEOWNERS users |
| `TESTO_ISSUES_CLOSE_AFTER` | Passing runs in a row before an issue is closed (default `10`) |
| `TESTO_QUARANTINE_RELEASE_AFTER` | Clean passing runs in a row before a stored quarantine entry for one test is released (default `10`; `0`: never). See [`qasight quarantine`](#qasight-quarantine) |
| `TESTO_UI_URL` | Base URL of the web UI, for the test page link in issues |
| `GITHUB_API_URL` | GitHub API for issues (default `https://api.github.com`; GitHub Enterprise Server: `https://<host>/api/v3`) |
| `OTEL_EXPORTER_OTLP_ENDPOINT`, `OTEL_EXPORTER_OTLP_HEADERS`, `OTEL_EXPORTER_OTLP_PROTOCOL`, `OTEL_SERVICE_NAME` | Where `qasight otel` and the `otel` reporter send traces (the standard OpenTelemetry variables, `*_TRACES_*` forms too) |
| `TESTO_RP_TOKEN` | ReportPortal API key for [`qasight import reportportal`](#qasight-import-reportportal) |
| `TESTO_WORKERS`, `TESTO_SQLITE_WAL`, `TESTO_RUN_QUEUE`, `TESTO_JIRA_*` | Team server settings: worker processes, SQLite write-ahead mode, where queued runs wait, the Jira link ([Team Server](../Processes%20&%20Guides/Team%20Server.md#start-it)) |
| `TESTO_SERVER_URL`, `TESTO_API_TOKEN` | Team server for `qasight lease`, `qasight quarantine --server` (and `pytest --qasight-server`) |
| `TESTO_LEASE_DB_URL` | Database for local leases when it isn't the run-history one |
| `TESTO_SHARD` | `I/N`: run only that shard of a pytest session ([`--qasight-shard`](#pytest---qasight)) |
| `TESTO_REDACT` | `0` turns off hiding secrets in a run's stored results and logs (on by default: API keys, tokens, passwords, credentials in URLs, private keys) |
| `TESTO_REDACT_PATTERNS` | Your own regular expressions to hide, one per line |
| `TESTO_FAILED_FIRST` | `1`: same as [`--qasight-failed-first`](#pytest---qasight) |
| `TESTO_LIVE` | `0`: same as [`--qasight-no-live`](#pytest---qasight) |
| `TESTO_CYCLE`, `TESTO_STAGE` | Set by `qasight run` for each stage's process: which cycle and stage it is. `TESTO_CYCLE` (or `QASIGHT_CYCLE`) set outside a run is the default cycle |
| `QASIGHT_*` | Every `QASIGHT_X` is read as `TESTO_X` when that isn't set (`QASIGHT_RELEASE=2.3`) |
| `TESTO_PUBLISH` | `0`: `qasight run` and `qasight ingest` don't publish in CI (on by default there) |
| `TESTO_RUN_NEWS` | `0`: no what's-new block after a run or ingest |
| `CLAUDECODE`, `QASIGHT_AGENT` | Set (Claude Code sets `CLAUDECODE=1`): JSON output from the commands that take `--json` |
| `QASIGHT_OUTPUT`, `TESTO_OUTPUT` | `json` or `text`: force the output of those commands either way |
| Reporter tokens | e.g. `REPORTPORTAL_TOKEN`, `SLACK_WEBHOOK` via `${env:…}` in YAML |

---

## Reporter types (`reporters:` / `--reporter`)

Supported: `allure`, `extent`, `otel`, `reportportal`, `slack`, `teams`, `testbeats`, plus any installed [reporter plugin](#plugins). Configured in root `qasight.yaml`; outputs often under `reports/` (see repo `qasight.yaml` for examples).

`slack` and `teams` post the [`qasight notify`](#qasight-notify) message for the run that just finished. They need a recorded run (not `--no-persist`):

```yaml
reporters:
  - type: slack
    webhook: ${env:SLACK_WEBHOOK_URL}   # default: $TESTO_SLACK_WEBHOOK_URL
    when: failure                        # failure | change | always
    title: Nightly API tests             # default: the cycle name
    report_url: ${env:CI_JOB_URL}        # optional "View run" link
```

`otel` sends the [`qasight otel`](#qasight-otel) trace for the run that just finished (recorded runs only, `[otel]` extra). Options left out fall back to the `OTEL_*` variables:

```yaml
reporters:
  - type: otel
    endpoint: https://otlp.example:4318   # default: $OTEL_EXPORTER_OTLP_ENDPOINT
    headers: ${env:OTLP_HEADERS}          # "key=value,..."; default: $OTEL_EXPORTER_OTLP_HEADERS
    protocol: http/protobuf               # or grpc
    service_name: shop-tests              # default: $OTEL_SERVICE_NAME or qasight
```

`testbeats` posts counts only, to the `slack_webhook` / `teams_webhook` options.

After `qasight run`, terminal hints may point to `./reports/allure`, `./reports/extent`, etc.

### Official documentation

| Reporter | Reference |
|----------|-----------|
| Allure Report 3 | https://allurereport.org/docs/v3/ |
| ReportPortal | https://reportportal.io/docs/api-development/ |
| ReportPortal agents | https://reportportal.io/docs/log-data-in-reportportal/test-framework-integration/ |

## Plugins

A Python package can add a test runner (`equipment:`) or a reporter (`reporters:`) without changing QASight, through two entry point groups:

```toml
# the plugin's pyproject.toml
[project.entry-points."qasight.frameworks"]
unittest = "qasight_example_plugin:UnittestAdapter"

[project.entry-points."qasight.reporters"]
json-summary = "qasight_example_plugin:JsonSummaryReporter"
```

After `pip install`, the names work in `qasight.yaml` and `--reporter`, and `qasight plugins` lists them.

| Group | Value | Interface |
|-------|-------|-----------|
| `qasight.frameworks` | A class or factory returning an adapter | `FrameworkAdapter` in [`qasight/frameworks/base.py`](../../qasight/frameworks/base.py): `name`, `results_subdir()`, `build_argv(target_repo, results_dir, stage_args, workers)` and `native_report(stage_dir)` |
| `qasight.reporters` | A `BaseReporter` subclass | [`qasight/reporting/reporters/base.py`](../../qasight/reporting/reporters/base.py): `reporter_type` and `publish(results, context, console)`; YAML keys other than `type` arrive as `self._options` |

- The stage process runs `build_argv`'s command in `target_repo`. Tests are counted from Allure `*-result.json` files written to `results_dir` (also exported as `TESTO_SHARED_ALLURE_RESULTS_DIR`), or from the stage's `junit_xml` globs.
- A plugin stage defaults to `tier: unit` and gets `workers` passed through unchanged.
- Built-in names always win; a plugin that reuses one, or a second plugin with the same name, is ignored with a warning.
- Plugins are imported only when a stage or reporter uses them, or by `qasight plugins --check`.
- The API's ad-hoc run endpoint (`POST /api/v1/adhoc-executions`) accepts built-in frameworks only.

[`examples/plugin`](../../examples/plugin/README.md) is a complete plugin with one of each. Design: [Plugin API](../Specs%20&%20ADRs/Plugin%20API%20-%202026-10-19.md).

## Related operational docs

- [CI-CD Pipeline Setup](../Processes%20&%20Guides/CI-CD%20Pipeline%20Setup.md) — `qasight run --ci` in CI wrappers
- [Delta Comparison Policy](../Specs%20&%20ADRs/Delta%20Comparison%20Policy.md) — semantics for `qasight diff` / `qasight summary`
