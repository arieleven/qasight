# Changelog

All notable changes to `qasight` (named Testosterone and `testo-core` until 1.5.0) will be documented in this file.

This project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

---

## [Unreleased]

### Added

- "Can you trust this green?": after every recorded run, warnings when a red-to-green test had its test file edited on the branch (`fixed_by_test_edit`), when the branch's only source change swaps a literal (`fixed_by_literal_change`), and when the branch adds skip or xfail markers (`new_skip_markers`). `expect: {no_new_skips, no_test_edits_on_fix}` and `--expect-no-new-skips` / `--expect-no-test-edits` fail the run on them.
- Run receipt: `qasight summary --json` and MCP `compare_runs` say whether the run measured the code in the checkout now (`receipt.measured_on_current_code`).
- `qasight write-tests FILE --quality write|review|bug-hunt` (named for what each level adds; the first names `quick`, `balanced`, `max` still work): a staged test-writing pipeline (spec list, context, examples, write, run and repair, trust checks, self-review, reviewer model, coverage, planted bugs, more attempts, second round) that runs on your Claude Code login with no API key, scores the tests by the planted bugs they catch, lists tests that may show a real bug as `doubts`, and records tokens and quality. Planted changes that change no result are named by one model call at the end and left out of the score (`--no-judge` skips it). `--model haiku|sonnet|opus` picks the writer, and Settings → Test writing draws one tokens-against-quality curve per model and saves a model and level pair as the default. The chart zooms onto the range where levels and models differ (log tokens, quality from just under the lowest level), with "Show from 0" for the full view. The demo shows made-up curves for three models. The run history adds the `test_writing_run` table (migration `0010`)
- `qasight write-tests` gives every level an overall test score from eight parts: bugs caught on both bars, bug kinds it never saw, surviving a refactor, not cementing a real bug (`--fixed`), FIRST (fast, independent, repeatable, self-checking), test code checks, lean, and real doubts. `--assess TESTS FILE` scores any test file without a model. Settings → Test writing switches between the overall score and bugs caught, shows what the score is made of, and ranks best value on it. The benchmark package now carries three real bugs with their fixed versions.
- `qasight write-tests --model haiku+sonnet` mixes models: the cheap one writes, the strong one reviews and hunts for bugs; tokens and cost are kept per model and a mix is its own curve. New level `raise-bar`: once every planted bug is caught, it plants harder ones (boundaries, `min`/`max`, rounding, fallbacks, filters, branches) and asks for tricky inputs, until nothing is left to catch (`--rounds`, `quality_hard`). The second round is skipped when nothing is left (`--no-stop-early`). Tests of multi-file code see the project modules the target imports. Settings → Test writing puts cost on the x axis and marks the best value (the cheapest model and level reaching the top quality, against the dearest); `--curve` prints it. `examples/write-tests-bench/` is a four-file benchmark package.
- `qasight test-bench` scores test writing on outside benchmarks instead of our own score. BugsInPy real bugs are scored the Defects4J way: tests are written on the fixed code, pass 5 runs in a row, and detect the bug when one fails on the buggy code. Each task runs in its own Docker image with the project's Python and pinned packages. mutmut mutation score and line and branch coverage are reported beside it, and Pynguin and the developers' own tests serve as baselines. Runs go through Inspect AI with one log per run. The held-out split is frozen by project, and its looks are counted and capped. Reports carry 95% intervals and paired McNemar tests. `check` keeps only tasks whose developer test passes on fixed and fails on buggy. `kept` counts how many written tests are still in git. Every `write-tests` record now carries `score_version`, which changes whenever the scoring code does, and the tests it wrote. New extra: `pip install 'qasight[bench]'` (Inspect AI, mutmut)
- `qasight write-tests --engine claude-code|qasight|coverup|pynguin`: existing test writers plug in like Code quality's scanners. The default is now the Claude Code agent on your own login (it writes the file, runs it and fixes it until it passes); `--quality` or `--steps` still runs our pipeline, and `QASIGHT_WRITE_TESTS_ENGINE` sets the default. CoverUp runs only with its own API key, Pynguin needs no model. Every engine gets the same score and record, and `qasight test-bench run --solver` compares them on the same frozen bugs. `--drafts N` has the pipeline's write step merge several drafts without a model.
- `qasight mcp install` adds a `qasight-write-tests` skill; `qasight-why-ci-red` now tells agents not to edit tests or bend source to a test's literal, and to quote a run id for any "tests pass".

### Fixed

- `qasight test-bench`: tests that fail on the fixed code (doubts) no longer stop the mutation run, they are left out and listed; the report says how many tasks each mutation mean covers; Pynguin on a project below Python 3.10 is "not applicable" instead of a crash.
- `qasight test-bench` on old projects: mutation scores come from mutmut 2 where mutmut 3 can't run (Python before 3.10, all of BugsInPy), coverage works with coverage 4 and 5 (`COVERAGE_FILE` instead of `--data-file`, no `-q`), the developers' tests get coverage and mutation too (they are named by node id), and each row's solver label carries the model (`claude-code:haiku`), so two models' runs no longer merge in a report. New `--solver saved --from RUN_FOLDER` scores a run's kept tests again without a model call.
- `qasight test-bench` on macOS: the pytest probe was written under `/var/folders`, a symlink the BugsInPy container doesn't mount, so every task failed with "tests did not run". The runner and mutmut scratch folders now use the real path. `test-bench check` checks the tune side by default (`--split`), and `--limit` takes tasks from each project in turn instead of the first N, which were all one held-out project.
- The `api` and `otel` extras cap OpenTelemetry below 1.46: with opentelemetry-api 1.46.0, FastAPI's built-in telemetry fails every API request (`get_logger()` TypeError).

## [1.8.0] - 2026-11-29

### Upgrading
- 1.7.0 never reached PyPI, so `pip install -U qasight` goes from 1.6.0 straight to 1.8.0: read the 1.7.0 notes below too
- Nothing to change by hand. The run history and the team server database add the `live_session`, `rp_launch`, `rp_item`, `rp_log` and `project_role` tables (migration `0009`) the first time 1.8.0 opens them, and keep every run
- `qasight run` and `qasight ingest` print the run id the web UI, API and MCP use instead of the report archive's id, and `qasight diff` takes those ids; a script that read the old id should use the new one
- `qasight --help` lists the ten core commands; `qasight help --all` lists the rest, which work as before
- `qasight-api` and `qasight ui` record uploads in a worker process (`TESTO_INGEST_PROCESS=0` keeps the old in-process recording). `TESTO_WORKERS` runs several API workers; live runs are now kept in the database so every worker sees them
- Code quality: Semgrep, gitleaks and Trivy are opt-in now (`qasight scorecard tools --on <tool>`); Bandit stays on
- Jira: the run page's "File in Jira" button reads `TESTO_JIRA_*`, and flaky-test issues (`TESTO_ISSUES=jira`) read `JIRA_*`; the button falls back to the `JIRA_*` names, so one set is enough
- Pushing metrics to InfluxDB or a Prometheus Pushgateway is deprecated in favor of OpenTelemetry; it keeps working until 2.0

### Added
- ReportPortal agents (pytest, Playwright, JUnit 5, TestNG, Cypress, WebdriverIO, .NET) can report to a QASight server: `/api/v1/{project}/…` and `/api/v2/{project}/…` answer their calls, each launch shows under Running now and becomes a run with steps, logs, attachments, labels and retries; guide: Moving from ReportPortal
- `qasight import reportportal` brings a ReportPortal project's launches in as dated runs and its defect types in as marked causes, with issue links
- Cause suggestions learn from the failures your team marked: the run page shows how sure a suggestion is and the marked failure it looks like; `qasight triage accuracy` and `GET /api/v1/triage/accuracy` measure how often they are right
- `TESTO_WORKERS` runs the API with several worker processes; live sessions are kept in the database, and SQLite waits for locks and uses write-ahead mode with several workers
- `scripts/benchmark.py` stores a million results and times agents and pages; results in the Benchmark guide
- Roles per cycle: `qasight users grant NAME ROLE PATTERN`, `revoke` and `grants`
- File a failing test in Jira Cloud or Data Center from the run page (`TESTO_JIRA_*`, `POST /api/v1/jira/issues`); its cause is marked as a product bug with the issue link, and links in cause notes are clickable
- `qasight case-study` prints before and after numbers for a team that switched, with a Beta Case Study Kit guide
- CI: `no-bot-authors` check fails a pull request whose commits are authored by, or co-authored by, Claude, Cursor or Dependabot, so they stay off the Contributors list
- Failure briefs for agents: `qasight runs failure TEST` (and MCP `get_failure`) gives one failure's error, stack frames with library frames folded, the source at the raise and the log's head, first error and tail, made by rules with no AI call; `--raw` for everything. Run JSON (`plan_finished.news.briefs`) and MCP `failing_tests` carry briefs and a failure-group id. The AI summary prompt keeps the log's error and tail instead of its first characters
- MCP tools `get_failure`, `get_failure_group`, `search_log` and `log_range`, and `qasight runs log --grep / --from / --to`
- "Did the right tests run?": every run warns when no tests ran, all or most were skipped, or a changed test file had no test in the run; `--expect-test`, `--expect-min-tests`, `--expect-pass-rate`, `--expect-max-failures`, `--expect-no-new-failures`, `--expect-max-duration` on `run` and `ingest`, and `expect:` per cycle in `qasight.yaml`, make a passing run exit 1 when broken
- `qasight run --repeat-new N` runs the tests a change adds N more times and exits 1 if any fails once
- `qasight mcp install` adds "why is CI red" and "triage this flaky test" skills for Claude Code
- Flaky tests get a likely root-cause category (timeout, network, concurrency, ...) in `qasight flaky`, MCP and the cycle page
- CTRF reports are read by `qasight ingest`, and `qasight export ctrf` writes a run as CTRF
- Flaky-test issues reopen when a test flips again, and `TESTO_ISSUES=jira` files them in Jira
- Closed networks, same day: the offline bundle has `quickstart.sh` and `site.env.example`. Fill `site.env` before you go in, then one command checks the GitLab token and test reports (`--check`), installs, starts the team server, records past pipelines with `ingest --from-gitlab` and schedules it every 15 minutes, with no change to any job
- Monorepos on GitLab: `ci/gitlab/qasight-every-job.gitlab-ci.yml`, one include that records every job's test results on the team server (also in the offline bundle)
- `qasight init --scan` finds Behave and BehaveX suites
- `qasight ingest --from-gitlab` records GitLab pipelines' test reports through GitLab's API: each job a cycle, dated when it ran, child pipelines included, already-recorded pipelines skipped; no change to jobs that declare `artifacts: reports: junit:`
- `qasight-upload`: a one-file uploader for CI jobs without Python (Go, no dependencies). Download it from the release and run `qasight-upload --cycle web-unit 'reports/**/*.xml'`; it sends the same upload as `qasight ingest --server`, with the same CI metadata, exit codes and `--json` event, and retries only when that can't record a run twice. Binaries for Linux, macOS and Windows (amd64, arm64) with checksums and a build provenance attestation are attached to each release; guide: Upload Without Python
- `qasight export -o report.pdf` takes the format from the file's extension
- CI runs the CLI end to end the way a coding agent calls it (`scripts/cli_e2e.py`): `qasight doctor` with no config, `try`, `ingest`, `qasight mcp` over stdio, `diff` and `export` in every format
- Closed networks: `scripts/offline/bundle.sh` packs the wheels, Docker images and GitLab template into one file for a network with no internet, and `install.sh` installs it there (and pushes the images to your registry); guide: Closed Network Install
- The team server compose files read `TESTO_REGISTRY` and `TESTO_POSTGRES_IMAGE`, and pass `TESTO_NO_UPDATE_CHECK` and the `TESTO_AI_*` settings to the server, so an AI model inside your network can be set from `.env`
- The GitLab template takes `TESTO_IMAGE` and `TESTO_INSTALL` (`auto`: install only when the image has no `qasight`)
- Code quality: CodeQL as a scorecard tool (Python, or JavaScript/TypeScript), opt-in
- Code quality: three more opt-in scanners. Nuclei scans the running app at `--url` with the community templates (no DoS, fuzzing or intrusive ones); TruffleHog finds secrets and checks which are live; Claude security review has Claude Code read the code for exploitable bugs, or only a pull request's changes with the new `qasight scorecard scan --diff-base REF`

- `qasight help --all` lists every command, grouped; `qasight help --json` describes every command, subcommand, alias and exit code for coding agents
- `qasight ci preview`, `qasight lease pools` and `qasight config db`: the new homes of `qasight try`, `qasight pool` and `qasight config-db`, which keep working as aliases
- `qasight run` and `qasight ingest` end with what's new since the previous run (new failures, still failing, fixed, newly flaky, slower); with `--ci` it is the `news` field of `plan_finished`
- The project and its history are found from any subfolder, like git; `--cycle` is never required (the only cycle, or the newest run's)
- Coding agents get JSON without asking (`CLAUDECODE=1`, `QASIGHT_AGENT=1`, `QASIGHT_OUTPUT=json`); `run` and `ingest` take `--json` as well as `--ci`; `doctor`, `runs`, `cycles list` and `ai status` take `--json`
- In CI, `qasight run` and `qasight ingest` publish the result themselves (job summary, PR comment, alerts); `TESTO_PUBLISH=0` turns it off
- `qasight summary [RUN] --against previous|last-green|<branch>|<id>`, and `qasight runs` to list, show and delete recorded runs
- `qasight export site|badge|markdown|annotations`, or the format from `--out` (`-o public`, `-o badge.svg`, `-o summary.md`)
- A `settings:` section in `qasight.yaml` for quarantine, flaky issues, schedules, redaction, publishing and the what's-new block; every `QASIGHT_*` variable is read as its `TESTO_*` name
- `qasight init` imports the last 10 CI runs' results from GitHub (`--no-backfill` to skip)
- `qasight doctor` checks the project folder, unknown config keys (`--strict`), each cycle and the settings in effect; `qasight flaky --quarantine` quarantines what it finds
- UI: one Settings entry with Project, AI and Resources tabs; the Overview's Test health score opens in place with what drives it, what to fix and each cycle's score

### Fixed
- QASight's own Code quality score is back to 100 (twelve low Bandit findings in new code and the benchmark and end-to-end scripts), and the release gate now fails a release below 100
- `qasight-upload` release binaries are built with Go 1.26.11 instead of Go 1.22, whose standard library has known vulnerabilities
- The Closed Network Install guide and `install.sh` showed `qasight server init <folder>`; it is `--dir <folder>`
- The team server reads the `TESTO_AI_*` settings from its environment (`.env`), as the closed network guide and the compose files already said; before, it ignored them and AI stayed off
- `qasight init --ci gitlab|circleci`: two folders with the same runner no longer get the same job name, and the GitLab artifacts path includes the folder
- `qasight ingest` with no files: finds results past a large checkout's first 20,000 files, and in a GitLab job leaves out earlier jobs' artifacts
- `qasight ingest --server` packs more than 200 JUnit files (one per Behave feature) into a few, under the server's limit
- `qasight diff` takes the run ids the UI, MCP and `qasight run` / `qasight ingest` show. A run's report archive now takes the run's id, so one id names a run everywhere; for older runs `qasight diff` finds the archive by cycle and time
- `qasight try` and `qasight ingest` with no files leave out older JUnit files of the same tests (`run-1.xml` ... next to `run-8.xml`, or a results folder nobody cleans) instead of recording them all as one run with every test counted once per file, and say which they left out
- `qasight doctor` with no `qasight.yaml` reports it as INFO and exits 0, since `ingest`, `ui` and `run -- <command>` need none; a config named with `-c` that is missing, or one that doesn't load, still fails
- Code quality: a tool's summary says how many findings were in tests, vendored, generated code or docs and not counted, instead of "No lint issues" alone
- Code quality: a repository checked out under a folder named `build`, `out`, `test`, `docs` or `vendor` (`/build/app` in Docker, `~/test/proj`) no longer has its Ruff findings dropped as generated or test code, which scored it 100. Findings are read relative to the scanned repository, so their fingerprints also stay the same between checkouts and `--no-new` stops flagging old findings as new
- `qasight run` and `qasight ingest` print the run id the web UI, the API, MCP and `qasight ai summary --run-id` know, instead of the report archive's id, which none of them found
- Team server: `POST /api/v1/ingest` checks the 100 MB total and the 200-file limit while it reads the upload, instead of after, so an upload of many files just under 20 MB each is refused before it is held in memory (one 475 MB request took the server to 590 MB)
- `qasight doctor` checks the database from `DATABASE_URL` when there is no `qasight.yaml` (zero-config use) instead of skipping it
- Code quality: Bandit skips folders git ignores, so a clone of another project inside the repository (the Pages demo keeps fake-api in `.demo/`) no longer counts against it
- Team server: `POST /api/v1/live-runs` refuses a `total` above 100,000,000 with 422 instead of answering 500 when the number doesn't fit the database (found by the release gate)
- Overview: the Needs attention card holds its place while it loads, so on a phone the latest run's card no longer jumps down when it arrives

### Performance
- Team server: `qasight-api` and `qasight ui` record uploads in a worker process (`TESTO_INGEST_PROCESS`, on by default there), so uploads and page requests no longer take turns in one process. Eight 5,000-test uploads next to four clients reading non-stop took over 10 minutes; now 51 s, with reads at 15 ms
- Recording a run is faster on big suites: per-test rows go in with one bulk insert, the run's stage health is worked out once for both stores, redaction skips re-checking JSON it didn't change, and the report archive uses fast compression (a 50,000-test upload: 43 s to 36 s)
- Team server: a run's failures and a test's page read only those tests' history instead of every test of the last 20 runs, recorded runs' tests stay in memory (`TESTO_CASE_CACHE_ROWS`), and flaky tests and the test list are kept until a run lands. At 20 runs x 5,000 tests: failures 0.9 s to 0.02 s, a test's page 0.9 s to 0.05 s, flaky tests 1.3 s to 0.5 s the first time after a run and instant after
- Team server: a run's failures, flaky tests and test search no longer slow to minutes when several people open them at once on SQLite. Eight at once took 190 s each (2 s alone), because the sqlite3 module hands the interpreter lock over on every row; reads of a run's rows now take turns, and come back as plain rows instead of model objects (eight at once: 4 s)

### Changed
- `qasight init` CI jobs skip installing uv and qasight when the image already has `qasight`
- Code quality: Semgrep, gitleaks and Trivy are opt-in like CodeQL; Bandit stays the default security scanner. While one is off, MegaLinter leaves its linter out too. Switch them on with `qasight scorecard tools --on <tool>` or in the UI
- Code quality: numbered versions sort by number whatever order they were scored in, and names such as `main` sit above them, so releases scored after `main` still line up on the Versions strip
- The Pages demo's Code quality page shows every release since 1.0.0, and fake-api now has real findings to show
- `qasight --help` leads with one promise and shows the ten core commands (init, demo, doctor, run, ingest, summary, flaky, ui, ci, mcp); every other command works the same and is listed by `qasight help --all`
- The README is a short start page: what QASight answers, three commands, and one table of optional features; the details moved to the docs
- The Overview leads with Needs attention and the latest run, shows Code quality only once a scorecard has run, and leaves delivery numbers to the Report page; Ask appears in the menu once an AI provider is set up and Resources once a resource pool exists

### Deprecated
- Pushing run metrics to InfluxDB (`INFLUXDB_*`) or a Prometheus Pushgateway (`PROMETHEUS_PUSHGATEWAY_URL`): use OpenTelemetry (an `otel` reporter or `qasight otel`). It keeps working until 2.0 and logs a warning once per process

### Security
- QASight's own scan is clean (Bandit, pip-audit, npm audit, zizmor, Ruff): asserts in shipped code are explicit errors, storage counts use SQLAlchemy instead of f-string SQL, the GitHub Action checks its API URL's scheme, Allure's glob and minimatch and the frontend's eslint minimatch are overridden to fixed versions, and Dependabot waits 7 days before offering a new release

## [1.7.0] - 2026-11-13

### Upgrading
- Nothing to change by hand. The run history and the team server database add the scorecard tables (migrations `0007` and `0008`) the first time 1.7.0 opens them, and keep every run
- New dependencies: `defusedxml` (always) and `pyjwt[crypto]` (in the `api` extra, for single sign-on); `pip install -U qasight` and the Docker images bring them
- The web UI's Project health page is now Test health (`/test-health`) and the Scorecard page is Code quality (`/code-quality`); old links and bookmarks redirect
- `uses: arieleven/qasight@v1` moves to 1.7.0 on its own. Its after-run work (summary, pull request comment, alerts) now goes through `qasight ci publish`, the same step the GitLab, Jenkins and CircleCI templates from `qasight init` use
- The weekly digest now uses the Flaky page's rule, so it can list fewer newly flaky tests than before

### Added
- Set QASight up without a terminal: commit the one-time `qasight-setup.yml` workflow from Getting Started (its button opens GitHub's editor with the file filled in) and the Action's new `setup: "true"` mode runs `qasight init --scan --attach --pr` and opens the setup pull request. When a pull request can't be opened (no `gh`, or a token that may not), `qasight init --pr` prints the GitHub link that opens it in one click
- `qasight init --attach` adds QASight to the GitHub workflows that already run your tests instead of writing a second workflow that runs them again: the test command gets a result-file flag (pytest, Jest, Vitest, npm/pnpm/yarn scripts, dotnet test, RSpec, PHPUnit; Maven and Gradle need none), each job gets one QASight step after its last test step that records those files, and a `permissions:` block gets `pull-requests: write`. Edited as text, so comments and formatting stay; `--dry-run` shows the diff, and commands it can't extend safely are listed, not guessed
- `qasight run -- <command>` runs any test command and records what it ran, with no `qasight.yaml`: it recognises pytest, Jest, Vitest, Playwright, `go test`, `dotnet test`, Maven, Gradle, RSpec and PHPUnit (also through `npx`, `uv run`, `python -m` and npm/pnpm/yarn scripts), adds the flag that writes a result file, keeps the command's output and exit code, and records unknown commands from the result files they wrote
- `qasight ingest --from-github` fills the history from past GitHub Actions runs: it downloads each run's artifacts with the GitHub CLI, records the result files in them as one run each (commit, branch, CI run id) dated when it ran, and skips runs already recorded. `--runs`, `--workflow` and `--branch` narrow it
- `qasight init --scan --per-package` writes one cycle per monorepo package, each triggered by changes to its folder, so `qasight run --cycle all` (and the generated GitHub workflow) runs only the packages a branch touched
- A stage's `serve: {command, url, timeout_s}` starts the app its tests need, waits until the URL answers and stops it after the stage, so end-to-end suites run with `qasight run` alone. `qasight init` now adds Cypress when it finds a `baseUrl` in `cypress.config.*` and a start, dev, preview or serve script, with `serve:` set up to start the app
- `npx qasight ...` for projects without Python: a small npm package (`integrations/npm-qasight/`) runs the CLI through uv and installs uv into its own cache when there is none. Published by hand with `publish-npm-qasight.yml`
- Release scorecard: `qasight scorecard scan` runs the repo review tools (Bandit, Semgrep, gitleaks, Flawfinder, OWASP ZAP, pip-audit, npm audit, Trivy, OpenSSF Scorecard, zizmor, Ruff, Schemathesis, Lighthouse, axe, k6) on any folder or git URL (`qasight scorecard scan https://github.com/torvalds/linux`), scores each 0-100 for the project's version, rolls them up by category and compares the version with the one before. `qasight scorecard import` records a report you ran yourself (coverage, mutmut or Stryker, Locust, any SARIF or JUnit file), `qasight scorecard show --min-score/--min-tool/--no-drop` is the release gate and writes a Markdown summary, and `qasight scorecard tools` switches tools on and off. A new Scorecard page shows the score, the change since the last version, a bar per version, every tool with its logo (where the tool has one) and an on/off switch, and a form to scan a repository. `release-gate.yml` scores the last release and the commit. API under `/api/v1/scorecard`. See `docs/Specs & ADRs/Release Scorecard - 2026-11-12.md`
- Release scorecard: the scorecard shows how many of the tools that fit the repository ran and caps the grade at C when fewer than half did; gitleaks leaves out test and fixture files, counts each secret once and ranks it by rule; a failed tool says why; `scorecard-ignore.yml` (or `--ignore`) accepts known false positives; each tool is listed once under "Not run"; `scan`, `import` and `show` print the history database they use
- Release gate: before a release, `release-gate.yml` runs Schemathesis, OWASP ZAP and a load test against a running API, Lighthouse CI on the demo site, fuzzing of every report importer and mutation testing, and the PyPI publish stops without a pass. Every pull request now also runs gitleaks, Bandit, pip-audit and `npm audit`. See `docs/Specs & ADRs/Release Gate - 2026-11-12.md`
- Release scorecard on MegaLinter: when Docker is available, `qasight scorecard scan` runs MegaLinter on the repository (any of its 50+ languages) and scores each linter it ran; Bandit, Semgrep, gitleaks and the other built-in scanners it covers run only as a fallback. Security and supply chain are rated by the worst finding (like SonarQube), code quality by issues per 1,000 source lines (like Codacy); tests, vendored and generated code and docs don't count; linters that repeat the project's own choice on default rules are shown but not scored. Each tool shows its new findings since the previous version, and `--no-new` fails the gate on a new high or critical one. `--megalinter-image` picks the image. See `docs/Specs & ADRs/Scorecard on MegaLinter - 2026-11-12.md`
- A CI job that builds a git tag records the tag as the run's release, and a CI run with no environment gets the runner's OS (`os=linux`), so the Releases page and an OS matrix work with no setup. `TESTO_AUTO_METADATA=0` turns it off.
- Single sign-on for the team server with any OpenID Connect provider (Google Workspace, Microsoft Entra ID, Okta, Keycloak, ...): with `TESTO_AUTH=accounts`, set `TESTO_OIDC_ISSUER`, `TESTO_OIDC_CLIENT_ID` and `TESTO_OIDC_CLIENT_SECRET` and `/login` shows a "Sign in with SSO" button. The first sign-in creates an account named after the verified email (`TESTO_OIDC_DEFAULT_ROLE`, default `viewer`); `TESTO_OIDC_ALLOWED_DOMAINS` limits it to your email domains. The `api` extra now installs `pyjwt[crypto]`
- One-click hosting: a Deploy to Render button (`render.yaml`: the server image, Postgres, a disk and a generated token) and a Helm chart in `deploy/helm/qasight`. `DATABASE_URL` accepts the bare `postgres://` and `postgresql://` URLs that hosts hand out
- Live results: `pytest --qasight-server` sends each result to the team server while the tests run, and the dashboard shows the session under **Running now** with its progress and first failures until the report is uploaded. `--qasight-no-live` / `TESTO_LIVE=0` turns it off. API: `GET/POST /api/v1/live-runs`, `POST /api/v1/live-runs/{id}/results` and `/finish`
- Scorecard in pull requests: the GitHub Action's `scorecard` input (`true` after the tests, `only` instead) scores the repository, writes the scorecard to the job summary and one pull request comment, and gates with `scorecard-min-score` and `scorecard-no-new`. `qasight scorecard show --format sarif|html|svg` writes SARIF for GitHub code scanning (the Action's `scorecard_sarif` output), a self-contained HTML page and a README badge; a team server serves the badge at `/api/v1/scorecard/badge.svg` (and `badge.json` for shields.io) and SARIF at `/api/v1/scorecard/sarif`
- Every release carries CycloneDX SBOMs (`qasight-<version>-python.cdx.json` and `-ui.cdx.json` on the GitHub release), and the Docker images carry signed SLSA provenance and an SPDX SBOM. The web UI is checked against WCAG 2.1 AA with axe on every page in the frontend tests. See `docs/Specs & ADRs/Standards Compliance - 2026-11-12.md`
- A [stability and deprecation policy](docs/Processes%20&%20Guides/Stability%20and%20Deprecation%20Policy.md): what stays stable in 1.x and how much warning a change gets
- `qasight ci publish`: the after-run step for any CI. It writes the summary, comments on the GitHub pull request or GitLab merge request (`TESTO_GITLAB_TOKEN`) and edits it on later runs, adds GitHub annotations and sends the Slack or Teams alert. The GitHub Action and the GitLab, Jenkins and CircleCI templates from `qasight init` use it, and the Action's `flaky-issues` input now uses the run's own issue sync, which also closes fixed issues. It skips a Slack or Teams channel that `qasight.yaml` already has a reporter for, so a project that set up both gets each alert once.
- The team server sends the weekly or daily digest and the manager report email on its own schedule (`TESTO_SCHEDULE_DIGEST`, `TESTO_SCHEDULE_TO`, `TESTO_SCHEDULE_HOUR`), with no cron job.
- The run page suggests a cause for failures with a well-known message (a refused connection, DNS, a full disk, a missing module or fixture...), and one click accepts it.
- `integrations/github-action/action.yml` is generated from the root `action.yml` by `scripts/sync_action_copy.py`.

### Security
- The API sends `Referrer-Policy: strict-origin-when-cross-origin` on every response and `Strict-Transport-Security` over HTTPS (OWASP ASVS level 1)
- Uploaded and stage JUnit, TRX, Robot Framework and coverage XML, and the XML reports `qasight scorecard` reads, are parsed with `defusedxml`: a file that declares entities is reported as unreadable instead of being expanded. `defusedxml` is a new dependency
- GitHub Actions hardening: every third-party action is pinned to a commit SHA, checkouts no longer keep the job token unless the workflow pushes, the PyPI release build no longer restores the npm cache, and branch names reach shell scripts through `env:`. CI now runs zizmor on the workflows, and a weekly OpenSSF Scorecard workflow reports to code scanning (results are not published). See `docs/Specs & ADRs/External Audit Tools - 2026-11-11.md`
- The web UI sends a full Content Security Policy (everything from its own origin, no plugins, no foreign forms). The Plus Jakarta Sans font is bundled with the app instead of loaded from Google Fonts

### Fixed
- A resource lease with a TTL under 3 seconds is now heartbeated three times per TTL instead of once a second, so a busy machine no longer loses it
- The weekly digest and the run page's failing tests judge flakiness with the Flaky page's rule (per branch, commit and environment); the digest listed a pull request that broke and fixed a test as newly flaky.
- A cycle's `trigger.paths` pattern with `**` now spans folders: `api/**` matches `api/src/app.py` and `**/*.py` matches a top-level file (before, `**` matched a single folder)
- API: a `config_path` or `artifacts_root` that is not a usable path (a NUL byte, an unknown `~user`) answers 400 instead of 500. Found by the first full run of the release gate.
- The API answers a dashboard `limit` / `recent_limit` too large for the database, and a request body it cannot parse, with a 422 instead of a 500 (found by Schemathesis)
- Needs attention and project health count a run marked failed as red even when its exit code is 0
- A JSON report with a wrong-typed field says which format it looked like and that a field is missing or has an unexpected type, instead of a bare `TypeError`
- The single-file HTML report (`qasight report --html`) works again with the on-demand page loading
- Accessibility (found by axe): Compare and the test page keep their heading while loading or empty, the report's small print has 4.8:1 contrast instead of 2.6:1, and its wide tables scroll from the keyboard
- On laptop-width screens the dashboard's eye art no longer covers the latest run's headline

### Performance
- The API keeps the manager report, Needs attention and project health in memory until a run is added, finishes or is deleted (`TESTO_READ_CACHE_S`, default 60 s, `0` off). With 50 users the API answers 5.7 times as many requests, median 0.16 s instead of 2.6 s
- The web UI loads each page other than the dashboard on demand (the first download is 344 kB instead of 610 kB), and the dashboard no longer jumps while the demo notice and the first data load. The page has a meta description

### Changed
- Web UI menu grouped by question: Overview (was Dashboard; shows Test health and Code quality side by side), Tests (Runs, Cycles, Test health), Releases (test results and Code quality as two tabs), Share (Report, Ask) and Settings (Resources, AI settings). Project health is now Test health (`/test-health`) and the Scorecard page is Code quality (`/code-quality`); the old addresses redirect. Compare and Quick run are buttons on Runs and Cycles, Try a file is on the welcome page and in the footer. See `docs/Specs & ADRs/Menu by Question - 2026-11-12.md`
- New accent colour: the web UI's blue is now the green of the logo's eye (navy stays), and primary buttons use dark text on green for contrast. The docs site follows: green on white in light mode, green on the app's navy in dark mode (it was deep orange)
- Dashboard redesign: a hero card for the latest run (pass rate in big type, three small stats, and QASight's eye drawn as a glowing iris split like a pie into the run's passed, failed, broken and skipped tests), a big gauge for project health, uneven columns instead of rows of equal boxes, and a bar per recent run (pass rate and result) on Recent runs
- Web UI polish: cards have a soft light edge, the Last 7 days numbers sit in darker tiles, list rows are split by fading lines, the desktop top bar sticks and turns to glass as you scroll, the sidebar has a "Need help?" card, every page ends with Docs, GitHub and Report an issue links, and the version under the sidebar says "made by arieleven" with a link to the author's GitHub. See `docs/Specs & ADRs/UI Polish - 2026-11-08.md`
- Tidier pages: Needs attention and Recent runs on the dashboard open and close on click, and long lists (recent runs, failing, flaky and broken tests, release tests) show 3 rows with "Show all". The run page's Test mix, Details and Artifacts and the cycle page's Stages start closed. A card you close stays closed in that browser
- The live demo shows made-up examples, each marked "Fake example for the live demo", where it has nothing of its own: an AI failure summary per failed run, an AI review, an Ask conversation and two pretend releases. Only the demo export does this; `qasight export-site` does not

## [1.6.0] - 2026-11-05

### Renamed
- Testosterone is now **QASight**. The package is `qasight` (`pip install qasight`), the command is `qasight`, the Python modules are `qasight` and `qasight_api`, the config file is `qasight.yaml`, the pytest flags are `--qasight...`, plugin entry points are `qasight.frameworks` / `qasight.reporters`, and the Docker images are `qasight-runner`, `qasight-server` and `qasight-runner-service`. Everything from before keeps working: the `testo` command, `testosterone.yaml` / `testosterone.yml` and `[tool.testosterone]`, `pytest --testo...`, the `testo.*` entry point groups, and every `TESTO_*` setting (which `QASIGHT_*` can now also set). `testo-core` is still released at the same version: it installs `qasight` and keeps `import testo_core` / `import testo_api` working with a deprecation warning, so `pip install -U testo-core` upgrades too. Files the tool writes keep their names (`.testo/`, `testo_history.db`, `testo-summary.md`), and the team server's Postgres user and database stay `testo`. See [Rename to QASight](docs/Specs%20&%20ADRs/Rename%20to%20QASight%20-%202026-11-04.md)

### Added
- Storage limits: report archives (`qasight report list`) now follow `history.retention` like runs, and `qasight report delete --id` removes them by hand. `TESTO_RETENTION_DAYS` and `TESTO_RETENTION_RUNS_PER_CYCLE` set (or override) the limits without a `qasight.yaml`, so the Docker team server can be limited by its environment. `history.max_file_mb` / `TESTO_HISTORY_MAX_FILE_MB` leaves big files (videos, traces) out of a run's history copy and report archive. `qasight server init` sets 180 days and 100 MB for new servers; existing servers keep everything until a limit is set
- Storage visibility: the Runs page shows how many runs there are, the database and file sizes, report archives and free disk, and warns when the disk is getting full (`GET /api/v1/storage`, `TESTO_LOW_DISK_PCT`). `/api/v1/health/ready` has a `disk` check, and `qasight doctor` prints `Disk` and `History size` rows
- A run that dies mid-way (`kill -9`, out of memory, a crashed server) is recorded as a failed run ("stopped without finishing") when its cycle next runs or the API server starts, instead of leaving no trace
- Token rotation: `TESTO_API_TOKEN_PREVIOUS` is accepted next to a new `TESTO_API_TOKEN` while CI secrets are updated, and `TESTO_SESSION_KEY` signs sign-in cookies instead of the token so a new token keeps people signed in. `qasight server init` generates a session key
- `qasight export-site` writes the web UI and recent runs as a read-only static site for GitHub Pages or any file host, and the GitHub Action's `static-site: "true"` uploads it for an `actions/deploy-pages` job. The UI bundled in the wheel now works under any path, so one build serves `qasight ui` and the site. The `api` extra adds `httpx`
- Delete chosen runs: the Runs page has **Select runs**, then a checkbox per finished run and **Delete selected** (with a confirm). The CLI does it with `qasight clean --history --run ID` (repeatable), and the API with `POST /api/v1/runs:delete` (`{"run_ids": [...]}`; an admin's call in accounts mode). Like retention, a run's row, its per-test rows and its report copy go together, and a running run is skipped
- Stop a run: the cycle page and Quick run show a **Stop** button while a run is going (press again to kill stages that ignore the first stop). Only that run's stages are stopped, the rest of its stages are skipped, and it is still recorded, as stopped. A queued run is dropped before it starts. API: `POST /api/v1/cycle-executions/{id}/cancel`; the execution's status becomes `cancelled`
- The Runs page says how long runs are kept (`history.retention`) and the default stage time limit (`timeout_s`), from `GET /api/v1/run-settings`
- Report: where failures concentrate (the few tests behind most failures, the most repeated errors), retry rate and line coverage by day, tests with unstable timing, when failures happen (by hour, weekday and environment, with a sentence when one fails far more often), and tests that caught real bugs against tests that only raised false alarms. The test page shows each test's slowest-runs time and flags unstable timing
- Report: a By team table (each CODEOWNERS owner or `owner` label: tests, failing, open failures and the oldest, time to fix, flaky tests and their cost) and the suite's size against the period before with the tests added and removed, tests skipped in every run, and slow tests that never failed
- Report: why runs were red and what flakiness costs. The `/report` page counts the period's red runs by cause (real bug, bug in the test, environment, flaky tests, crash or setup, not marked yet) from the causes marked on failures and the flaky classification, with the share that was noise, and shows the CI minutes flaky tests cost (their retries plus the red runs only they caused), the branches they held up and the most costly tests. The cycle page's flaky tests show their cost and are sorted most costly first
- Report and dashboard: how long failing tests stay red and what the suite costs. The `/report` page has a Speed and stability section (median time to fix failing tests, open failures by age with the oldest listed, the share of the period the default branch was red and its longest red spell, CI minutes, first-try green rate of pull request commits), a Suite time by day chart, and a per-cycle table with suite time, slowest 10% and the stage that grew most. The dashboard has a Last 7 days card with the same numbers (`GET /api/v1/dashboard/delivery`). Flaky tests and reruns of the same commit are left out of time to fix
- Issues with red tests: the cycle page's new "Issues" card groups tests by the issue they point at (issue links and `issue` labels from N1's labels and links) and lists the issues with a failing test first, with links to the tracker and to the failing tests. API: `GET /api/v1/analytics/issues?cycle=`
- Releases: record the release a run tests with `qasight run --release 2.3` (also `qasight ingest --release`, `TESTO_RELEASE`, and the GitHub Action's `release` input). A new Releases page lists every release with its pass rate, and each release's page shows its cycles, failing tests (with the ones new since the release before), flaky tests and what it fixed. API: `GET /api/v1/releases` and `GET /api/v1/releases/{release}`; `release` on run items and the run detail
- Run a chosen set of tests: `qasight run --test NAME` (repeatable) and `qasight run --rerun-failed RUN_ID`, with pytest node ids or `-k`, Playwright `--grep` and Behave `--name`, plus Allure's test plan file (`ALLURE_TESTPLAN_PATH`) for other runners. The run page has "Run these tests again", and the cycle page's label filter has "Run these". API: `tests` and `rerun_failed` on `POST /api/v1/cycles/{cycle}/executions`
- Environments: `qasight run --env browser=firefox --env os=linux` (also `qasight ingest`, the `TESTO_ENV` variable, Allure's `environment.properties`, and the GitHub Action's new `environment` input) records what a run tested on. Flaky detection and failing streaks keep environments apart, so a test that always fails on one browser is a failure there, not flaky. The run page and runs list show the environment, and the test page has a "By environment" card ("Fails only on browser=firefox")
- Test labels and issue links: each test keeps what it is about (feature, story, epic, severity, owner, tags and custom labels) and its issue links, read from Allure results, allure-pytest markers, Playwright tags and annotations, Behave tags and a JUnit test case's own `<properties>` (`record_property("feature", "Checkout")`). The run page and the test page show them as chips; the cycle page has a "By label" card ("Checkout: 12 tests, 3 failing") and filters its tests with `?label=`. API: `GET /api/v1/analytics/labels?cycle=`, and `label=` on `GET /api/v1/analytics/tests`. Migration `0006` adds the `labels` and `links` columns to `test_result`, run automatically
- `qasight export pdf|pptx|xlsx|png|html|csv|json` writes the manager report as a file, and the Report page's Download menu gets the same files from the server (`GET /api/v1/report/export`). PowerPoint has six slides with native, editable charts and tables; Excel has Summary, Trend (with a chart), Cycles, Tests and Findings sheets; HTML is one file that opens offline; PDF and PNG are drawn by headless Chromium. PDF, PNG, PowerPoint and Excel need the new `export` extra (`pip install 'qasight[export]'`, then `playwright install chromium` for PDF and PNG). The team server image includes PowerPoint and Excel, and PDF with `--build-arg TESTO_REPORT_PDF=1`
- `qasight notify --digest week --to email` emails the manager report over SMTP (`TESTO_SMTP_*`): a summary in the body and the report attached (`--attach pdf|pptx|xlsx|html|png|none`, recipients from `--email-to` or `TESTO_REPORT_EMAIL_TO`)
- A Report page (`/report`) for managers: test health score, pass rate and green builds against the period before, a short written summary, pass-rate and runs-per-day charts, a table per cycle, and what is failing, turned flaky, got fixed or got slower, for the last day, 7, 30 or 90 days and all cycles or one. "Save as PDF" prints it as a clean white document (any page now prints without the app's navigation and dark background). The data is `GET /api/v1/report`
- Every card in the UI has a Copy menu: copy as text, copy as a table that pastes into email, Slack, Confluence, Notion or a spreadsheet, download CSV, copy or download a chart as a PNG, and a link to the card. The run page has "Copy summary", the run as Markdown (`GET /api/v1/runs/{id}/markdown`, the `qasight report markdown` text)
- AI failure summaries can read the failing test's own source: an opt-in switch on the AI settings page ("Let the AI read the failing test's source"), `qasight ai setup --share-test-source` or `TESTO_AI_SHARE_TEST_SOURCE=1`. Off by default. It sends only the test's definition and a few lines around the failing line, from files inside the run's checkout, at most 3 files and 4,000 characters, redacted, never `.env` files, keys or certificates. With a cloud provider the page warns that the excerpt goes to it; with Claude Code it goes through your own login. Run Details says when a summary read test source
- `qasight plugins new NAME` writes a working plugin package (framework adapter, reporter, entry points, a cycle and a test) to start a runner or reporter from
- `qasight server init [--domain testo.example.com] [--admin NAME]` writes a team server's `docker-compose.yml` and a private `.env` with a generated token; `--domain` adds Caddy for automatic HTTPS, `--admin` turns on accounts. A server with `TESTO_AUTH=accounts` and no accounts creates `TESTO_ADMIN_USER` / `TESTO_ADMIN_PASSWORD` as its first admin when it starts
- `qasight doctor` and the web UI's sidebar say when a newer qasight is on PyPI (asked at most once a day, never in CI, off with `TESTO_NO_UPDATE_CHECK=1`); new `GET /api/v1/version`
- A missing optional dependency prints one line naming the extra to install (`pip install 'qasight[api]'`), or a reinstall for a broken environment, instead of a traceback; `qasight ui` without the `api` extra offers to install it when run in a terminal
- `qasight ui --from-github [--repo owner/name] [--run-id ID]` opens the UI on the history the GitHub Action keeps in CI, so nobody needs a server to browse it. The Action now also uploads its cached history as a `testo-history-*` artifact (kept 7 days, `history-artifact: false` turns it off), which this downloads with the GitHub CLI
- `TESTO_QUARANTINE_AUTO=0.3` quarantines, after each recorded run, the tests that are flaky at that flip rate or more and failed in that run (never ones that always fail), and the pull request comment lists them. Off by default. Escaped names (`test_x[[]1]`) let parametrized tests be quarantined and released like any exact name
- `qasight quarantine add` on a local SQLite history also prints the `quarantine:` lines for `qasight.yaml`, since CI never sees this machine's list
- `qasight mcp install [--client claude-code|cursor|vscode|claude-desktop]` adds `qasight mcp` to the agent's MCP config file, keeping the other servers in it
- Team server: the compose file's `backup` service runs `qasight backup` daily and keeps the newest 7 (`TESTO_BACKUP_KEEP`, `TESTO_BACKUP_EVERY_S`)
- `qasight ai setup` turns on AI failure summaries with a provider this machine already has (`OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY` for Gemini's free tier, or the Claude Code CLI) and saves it where the UI's AI settings page reads it; `qasight ai status` and `qasight ai summary` (the latest failed run's summary). In CI, `TESTO_AI_PROVIDER` and friends set the provider from the environment. `qasight report markdown --ai` and the Action's `ai-summary: "true"` add the summary to the job summary and pull request comment
- Pull requests from forks get the comment too: the Action's `comment-artifact` input uploads it as an artifact instead of posting it with the fork's read-only token, and `post-comments-from` posts it from a `workflow_run` workflow (no fork code checked out, marker-prefixed files only, pull request found by the tested commit). `qasight init --forks` writes both workflows
- GitHub Action: `server-url` and `server-token` also upload each recorded run to a team server (the result files, or each stage's results for a cycle it ran), and the job summary says when the Actions cache had no earlier history to compare with. `qasight init --server URL` writes those inputs and, with `gh` and `$TESTO_API_TOKEN`, stores the secret
- `qasight init --pr` commits the files it wrote on a new branch, pushes it and opens a pull request with the GitHub CLI (or prints the commands left without it); `qasight init --dependabot` also writes `.github/dependabot.yml` for weekly GitHub Actions updates
- `qasight try --run` runs the project's tests first, the way the CI file `qasight init` writes does, then previews the comment
- `qasight init --scan` sets up a monorepo: it looks in every project folder and writes a stage per runner per folder (with `target_repo`), skipping folders an outer stage already covers, then shows the stages and asks before writing (`--yes` skips the question). `--check` asks each runner to list its tests without running them (`pytest --collect-only`, `jest --listTests`, `go test -list`, ...) and leaves out stages with none
- Ask about your tests: an Ask page where you type a question ("what broke, and is it new?", "which tests got slower?") and your AI provider answers from the recorded runs (results, failure messages, flaky and slow tests, test names, never source code), with follow-up questions in the same conversation. New endpoint `POST /api/v1/ask`; nothing is stored on the server
- AI failure summaries and the project health AI review can use the Claude Code CLI already installed and signed in on your machine: pick "Claude Code on this machine" (`provider: claude_code`) on the AI settings page and no API key is needed. It runs `claude -p` with no tools, the prompt on stdin and a 120-second timeout; `TESTO_CLAUDE_CLI` points at the binary when it is not on `PATH`. Opt-in; the default provider is unchanged. A summary that fails because the provider is misconfigured now says why in its limitations
- `qasight try`: prints the pull request comment (job summary) your latest results would get, from the result files a test run left in the project, files you name, or the latest GitHub Actions run's artifacts (`--from-github`, `--run-id`, via the `gh` CLI). The run is recorded in a throwaway copy of the history (a local SQLite history is copied in, so the preview shows what changed since your earlier runs) and nothing is kept; `--baseline-branch`, `--cycle`, `--out`
- Docs: a Setup Snippets page (`docs/Processes & Guides/Setup Snippets.md`) with copy-paste CI setup for pytest, Jest, Vitest, Playwright, Go, .NET, Maven, Gradle, RSpec and PHPUnit on GitHub Actions, GitLab CI, Jenkins and CircleCI, generated from the templates `qasight init` uses (`scripts/export_setup_snippets.py`; a test fails when the page is stale). `qasight init --ci gitlab|jenkins|circleci` writes the same files, next to an existing pipeline file instead of over it, and `--ci auto` picks the CI the project already uses
- GitHub Action with no config file: when the workspace has no `qasight.yaml` (or the new `results` input names files) it records the results an earlier step wrote with `qasight ingest` instead of running a cycle, finding them itself when `results` is empty, and comments on the pull request (`comment-on-pr` now defaults to `auto`: on in this mode, still off for configured cycles). New `history` input (default `auto`): the run history's SQLite file is kept in the Actions cache between runs, so the summary and comment compare with earlier runs and a pull request with its target branch; skipped when `DATABASE_URL` or `database.url` is set
- `qasight ingest` with no file arguments finds the result files under `--repo` itself (by content; files git tracks and dependency folders are skipped), and `--cycle` defaults to the folder's name
- Stack overflow and crash detection: a failed stage or test that died of a stack overflow (Python `RecursionError`, Java/Kotlin `StackOverflowError`, JavaScript `Maximum call stack size exceeded`, Go, Rust, .NET, Ruby, AddressSanitizer) or a crash (`Segmentation fault`, killed by `SIGSEGV`/`SIGABRT`/..., Windows crash codes) gets a red "Stack overflow" or "Crashed" badge on the run page, a note in the PR comment, a `crash:` line in the CLI stage panel, and a hint in the AI summary. Works for imported results too, from the failing test's message and trace. New `crash_kind` / `crash_detail` on stages (`stage_finished`, `plan_result.json`, `GET /api/v1/runs/{id}`) and `crash_kind` on `GET /api/v1/runs/{id}/failures` tests
- `qasight init` sets a project up in one command: it detects the test runners (pytest, Jest, Vitest, Playwright, `go test`, `dotnet test`, Maven, Gradle, RSpec, PHPUnit) from the project's files, writes `qasight.yaml` with a stage for each, writes `.github/workflows/qasight.yml` (language setup, dependency install, the Action with the pull request comment), adds QASight's local files to `.gitignore`, and records a first run from the result files already in the project or by running the new cycle once. `--dry-run` prints the files, `--stack`, `--cycle`, `--ci`, `--no-run` and `--force` adjust it. The old question-by-question wizard is `qasight init --interactive`
- `pytest-qasight`, a second PyPI package (`integrations/pytest-qasight/`) that only depends on `qasight`, so `pytest --qasight` shows up in pytest's plugin list, which lists `pytest-*` names only. It is released by hand with the new `publish-pytest-qasight.yml` workflow (builds, installs with qasight from PyPI, records a one-test `pytest --qasight` run, then uploads)
- `qasight demo`: records eight sample runs of a made-up shop app (a flaky test, a new failure in the latest run, a test that got slower, one that was fixed) into a new folder with its own SQLite history, then opens `qasight ui` on it, so a first-time user sees what the UI finds before recording their own results (`--dir`, `--no-ui`, `--port`, `--no-open`)
- History retention: a top-level `history.retention` section in `qasight.yaml` (`days`, `runs_per_cycle`, either or both) says when stored runs expire. `qasight clean --history` deletes the expired runs' rows, per-test rows and `static/history/<run_id>/` report copies together (`--dry-run` lists them; `--keep-days` / `--keep-runs` override the file), and the API server applies the same section at startup and every 6 hours. Without the section nothing is deleted, as before
- Web UI: Compare lists which tests regressed, were fixed, added or removed right under the summary (open by default; the regression and improvement counts open the matching filter, each test links to its history, and the duplicate "Test time (sum)" row is dropped for single-stage runs); the test page's duration bars fill the card and open their run, flakiness is a line of flip rate over time, and outcomes use the same pills as runs; Test mix is shown only for runs with two or more tiers, an empty Reports card is a row in Details, and a recorded-only cycle has no Stages card
- Web UI: each card on the Cycles page shows the cycle's latest result (status, pass rate, failing count, branch and commit, and a link to the run), and run labels on the Dashboard and Runs pages say when the run happened ("3 h ago") and which branch and commit it ran from; `GET /api/v1/cycles` items carry `latest_run`, and run items carry `commit`
- Flaky detection is stricter and finds more: a test that passed on a retry inside one run, or passed and failed on the same commit, is flaky; flips are counted per branch, so a pull request that broke a test and fixed it no longer makes it flaky; a test failing every one of its last 3 runs is listed as broken, not flaky. `qasight flaky`, the API and the cycle page say why each test is flaky
- Python 3.14 is tested in CI and listed in the package classifiers
- Quarantine without a config change: a Quarantine button (and Release) on the cycle page's flaky tests and on the test page, `qasight quarantine list|add|remove --cycle C [TEST]` (locally or `--server`), and `GET/PUT/DELETE /api/v1/quarantine` (writes need a `runner` account or the token). The list lives in the run history and applies to `qasight run`, `qasight ingest` (also `--server`, whose exit code is the server's verdict) and `pytest --qasight`, which now exits 0 when every failed test is quarantined. An exact-name entry is released after `TESTO_QUARANTINE_RELEASE_AFTER` clean runs in a row (default 10, 0 off). `qasight flaky` marks stored entries and suggests `qasight quarantine add` instead of only a yaml snippet; an ingest cycle also gets the `quarantine:` rules of a config cycle with the same name
- Flaky test issues: with `TESTO_ISSUES=github` every recorded run opens one GitHub issue per test it made flaky (found again by a hidden marker, so never twice; CODEOWNERS users assigned with `TESTO_ISSUES_ASSIGN=1`) and closes it once the test passed its last `TESTO_ISSUES_CLOSE_AFTER` runs (default 10). `qasight issues sync --cycle C [--dry-run]` runs the same pass by hand. Best-effort: a GitHub error is one warning and never fails the run
- `qasight mcp`: the run history as an MCP server for coding agents (Claude Code, Claude Desktop, Cursor) over stdio. Tools list cycles and runs, a run's failing tests with rerun commands, flaky tests, one test's history, run comparisons and project health; `--allow-writes` adds `mark_failure_cause`. Needs the new `[mcp]` extra
- Code coverage with each run: `qasight run --coverage FILE` and `qasight ingest --coverage FILE` read Cobertura or JaCoCo XML, LCOV or a Go cover profile and store the run's line coverage; the run page shows it, and the job summary and PR comment show it with its change against the baseline (`coverage 81.2% (▼ 0.4)`). The GitHub Action has a `coverage` input
- `qasight notify --digest week` (or `day`): one Slack or Teams message per period with every cycle's runs, green builds, pass rate and coverage against the period before, plus tests that turned flaky, still fail, got fixed or got slower. Run it from cron or a scheduled CI job
- `qasight backup` and `qasight restore`: the whole run history (every table plus each run's stored results) in one `.tar.gz` that restores into SQLite, Postgres or MySQL; restore refuses a database that already has runs unless `--replace`
- `pytest --qasight-failed-first` (or `TESTO_FAILED_FIRST=1`): tests that failed last time run first, then flaky ones, then recent failures, using the shared run history (local or `--qasight-server`); works with pytest-xdist

### Changed
- The team server compose file keeps backups in their own `testo_backups` volume at `/backups` (was `/data/backups` in the data volume) and removes `.partial` files left by a backup cut short. Copy any backups you want to keep out of `/data/backups` after updating the compose file
- A run whose result files couldn't be copied into the history (a full disk) is still recorded, the half copy is removed, and the run notes `snapshot_error`
- Web UI: the logo is now an eye instead of the flexed arm. On the Project health page its iris takes the health score colour (green, amber or red), it blinks when you hover it, and its pupil spins while the UI is loading data (no motion with reduced-motion settings)
- The README (and so the PyPI page), the docs site logo and favicon, and the social preview show the eye and the QASight name instead of the Testosterone arm, and the README screenshots are retaken with the QASight name. The README, social preview and PyPI summary say what QASight does in one line (run, track, compare and export test results, catch flaky tests, AI insight with your own model) instead of listing frameworks by name. `scripts/render_logo.js` renders the logo files
- Compare, `qasight diff`, `qasight try` and the pull request comment match a test recorded two different ways (`qasight run`, then `pytest --qasight` or `qasight ingest` of the same suite) by its name, instead of listing it as removed and added. The comment also says when the cycle's stages changed since the run it is compared with
- `qasight init` is now the first thing the README, Getting Started, the Setup Prompts (new prompt 0), the dashboard's first-run guide and the `/try` page suggest; they also show how to run it without a virtualenv (`uvx --from qasight qasight init`). Getting Started has an Upgrading section
- Docs: [New User Journey Audit](docs/Roadmap%20&%20Strategy/New%20User%20Journey%20Audit%20-%202026-11-01.md) lists what a new user still does by hand at each step, from finding QASight to a team server, with ranked proposals to automate it
- Contributors: the nightly external suite (`nightly-external.yml`) no longer runs on a schedule; start it by hand from the Actions tab, or uncomment its `schedule:` lines to bring the nightly run back
- README: the no-install `/try` page is the first link, the release-by-release "What's new" list is one short paragraph (the rest is in this file), and a "Who it's for" section says when another tool fits better. The package is classified `Development Status :: 5 - Production/Stable`
- Docker images build on `python:3.14-slim-trixie` (Debian 13, was `python:3.11-slim-bookworm`), and the UI stage of the server image on `node:26-trixie-slim`. Python 3.15 waits until `minify-html`, which BehaveX needs, ships wheels for it. Dependabot now opens weekly PRs for the Dockerfile base images and the compose files' Postgres (minor updates; Postgres majors stay manual). The development `docker-compose.yml` uses Postgres 16 like the team server: an existing local `postgres_data` volume from Postgres 15 must be dumped and restored, or dropped with `docker compose down -v`
- Contributors: the nightly external suite runs only when the repository variable `TESTO_E2E_ENABLED` is `true` (plus its `TESTO_E2E_*` secrets); until then GitHub shows it as skipped instead of a green run that tested nothing
- Contributors: CI runs the fast suite with `pytest -n auto` (`pytest-xdist` joins the `dev` extra), and ruff is pinned to one version in the `dev` extra and the pre-commit hook, with a test that keeps them equal
- Contributors: CI's `format` job runs `lint-imports` (import-linter) with six layer contracts from `pyproject.toml`, so `qasight` importing `qasight_api`, the engine or storage importing `services/` or `cli/`, or the write side (`persistence/`) and read side (`history/`) importing each other fails the build instead of waiting for a review. `safe_child_path()` and `plan_artifacts_dir()` moved from `qasight/reporting/paths.py` to `qasight/paths.py` (the old names still import)
- Each test's outcome is a row of the new `test_result` table (one per test per run, written when the run is saved), and flaky detection, per-test history, "got slower", run failures, the PR comment and run alerts read those rows instead of re-parsing every run's Allure result files from disk. Runs recorded before this version are filled in from their snapshot the first time something reads them, so no command to run; snapshots stay for attachments, traces and the report copies
- Run history has real, indexed columns for the fields every list filters on (cycle, health, exit code, branch, commit, source, snapshot), filled from the stored JSON for existing runs by the migration. One cycle's runs are a SQL query instead of a scan of the newest 500 runs across all cycles, so a busy cycle no longer hides a quiet one's history on the cycle page, in flaky detection, per-test history, the PR comment and the dashboard
- The run history database schema is now owned by Alembic migrations (`qasight/repository/migrations/`), run automatically when the CLI, the API or a store first opens the database. A database from 1.5.0 or earlier is adopted in place: missing tables and columns are added, nothing is dropped, no command to run. `alembic` becomes a core dependency. Contributors: a model change ships with a revision (`python scripts/db_revision.py "what changed"`); a test fails when models and migrations differ
- `qasight run` warns, before a pytest stage fails with `unrecognized arguments: --alluredir`, when the `pytest` on PATH can't load allure-pytest (typical after `pipx install qasight` or `uv tool install`) and says how to fix it
- Docs: an engineering health review (`docs/Specs & ADRs/Engineering Health Review - 2026-10-31.md`) of the test suite, CI, docs accuracy and dependencies, with what was fixed and ranked proposals; linked from the docs site menu
- Docs: the README, Getting Started and Team Server examples record Jest through its own `--json` report instead of `jest-junit`, which drops a test file that fails to compile
- Result importers: a test listed more than once in one JUnit suite (pytest's teardown error before pytest 8) or run more than once in one `go test -json` file (`-count=N`) is now one result. A failure followed by a pass is flaky; otherwise the worst attempt wins. Totals for those reports go down. A suite that claims more tests than it lists now logs a note
- Docs: an importer and integration bug hunt (`docs/Specs & ADRs/Importer and Integration Bug Hunt - 2026-10-31.md`) ranks what was found and fixed, with proposals for the rest
- UI polish from the design review: Compare and dashboard highlights read as plain sentences ("Wall duration up 6.9 s", "1 more test passed", "Pass rate up 3.8 points"; no duplicate line when the metrics duration moved as much as the wall duration), the breadcrumb names the cycle, test or run on its page and says QASight, the Runs list says "96% passed" instead of "health 96%", the Compare filter chips read "Status change", the phone menu is opaque, and the 404 page has a page heading
- Docs: a UI design review (`docs/Specs & ADRs/UI Design Review - 2026-10-31.md`) ranks 14 design and UX findings on the web UI with annotated screenshots and proposes fixes; linked from the Index and the docs site menu
- Docs: an architecture review (`docs/Specs & ADRs/Architecture Review - 2026-10-31.md`) ranks the codebase's structural pressure points and proposes next steps; linked from the docs site menu

### Fixed
- The web UI's sidebar, the first-run dashboard, report titles and Slack/Teams message headers still said "Testo"; they now say QASight
- `qasight plugins new NAME` writes `qasight-NAME-plugin` (was `testo-NAME-plugin`); the example plugin, example server domains (`qasight.example.com`) and example VM names in the docs use the new name too
- Web UI: the molecule, vials and syringe line art behind every page is gone; the background is plain
- Contributors: the Pages demo export (`scripts/export_static_site.py`) reads each run's test results once instead of once per test page, so it no longer runs past the 30-minute job limit (about 7x faster on a 5-run history, and it stops growing with the number of runs). It also prints progress as it goes
- AI settings: with Claude Code (or any provider) found but "Enable AI failure summaries" unticked, the Ask page and the AI review said "AI is not set up yet ... add a provider". They now say AI is switched off and how to turn it on, and picking a provider in AI settings ticks Enable for you
- The docs link `qasight init` writes at the top of `qasight.yaml` pointed at a page that doesn't exist (`docs/CLI%20Commands/...`); it now goes to the Command Reference, and a test checks every docs link that generated files carry
- Contributors: `import qasight` no longer loads the config and engine modules (they resolve on first use, like the database names), so pytest-cov, which starts after the `pytest11` plugin, now measures `config/schema.py`, `engine/events.py` and `engine/result.py` instead of reporting them at 0%
- A first `qasight run` of a pytest stage no longer warns `workers=4 ignored, pytest-xdist is not installed` when nobody set `workers`: on the built-in default it runs serially without a word. Setting `workers` on the stage, in `defaults:` or with `--workers` still warns
- The run page said "Couldn't load this run" for any run older than the newest 200: `GET /api/v1/runs/{id}/reports` looked the run up in the recent list. It also no longer reads every artifact file into memory just to list their names
- A stage that crashed before its tests (say a `conftest.py` import error) left no way to see why in the UI. Each stage on the run page now links its log, the Artifacts list links every file (`artifacts_url` on the reports response), and `.log` files open in the browser instead of downloading
- Web UI: a missing run or test (any 4xx) shows its message at once instead of after about 7 seconds of retries; the dashboard says a red cycle with no failing test "failed outside its tests" instead of "0 tests failing"; a run with no test results says so instead of "Pass rate 0%"
- After a run started from the UI finishes, the cycle's Recent runs, the Runs page and the dashboard show it without a reload
- The dashboard's Needs attention card loads faster on big suites: reading a run's results no longer works out each result file's stage separately (about 35% less time with 1,500 tests a run)
- Project health findings write slowdowns like the rest of the UI ("Got slower by 13.9 s (+644%)", not "13929 ms (+644.0%)") and say a red cycle with no failing test failed outside its tests
- The Runs page showed only the newest 30 runs while saying "Every recorded run": it now has "Show older runs", and Compare offers the last 200 runs to pick from. `GET /api/v1/runs?limit=` is capped at 500. Each run's percentage reads "96% passed" (it said "health 96%", the old name for pass rate)
- Every page of the web UI had the same browser tab title; each now names its page ("Runs · QASight", a run's cycle and time, a test's name), and the 404 page has a top-level heading
- Keyboard: "Back to runs", "Compare latest two", "Browse cycles" and "Go to dashboard" were a button inside a link, two tab stops for one control; they are plain links styled as buttons now
- Web UI on phones: a long test name in Flaky tests or a long stage path on the cycle page no longer makes the whole page scroll sideways, and the Flaky tests card shows the worst 10 with "Show all" instead of every flaky test at once
- Two runs of one cycle at once no longer overwrite each other's results and logs: a second `qasight run` of a cycle that is already running (another terminal, another CI job on the runner, the API) waits for the first and says so. The lock is `<artifacts>/<cycle>/.lock`; other cycles never wait
- OpenTelemetry export: each case of a parametrized test gets its own `test.case.name` (`tests.test_math#test_add[1-2]`; they all had the same one), and an HTTP endpoint without a scheme (`collector:4318`) is reported as bad input (exit `2`) instead of a failed send (exit `3`)
- GitHub Action: `cycle: all` publishes a job summary, PR comment, annotations and alert for every cycle (it did only the last one), and `package` accepts several requirements separated by spaces (`qasight pytest-xdist`)
- A run's reports, archive metrics and history snapshot only count the stages that run ran. A stage removed from the config, renamed, or skipped by `if:` or `fail_fast` used to keep its old folder under `artifacts/<cycle>/`, so a passing run could be archived with an old failure in it; those folders are now removed when the run ends
- Result importers no longer crash or silently drop results on odd files. A file with unexpected field types (Jest, Playwright, RSpec, k6) or a JUnit `time="inf"` used to crash the whole import and lose every other file's results; now that one file is skipped and logged. A `<testsuite>` nested in a root `<testsuite>` is read (it counted 0 tests), UTF-16 XML is read, XML that isn't JUnit (an HTML error page) is reported instead of counting 0 tests, a report whose name contains `-attachment` is no longer skipped as an Allure attachment, Maven Surefire reruns (`flakyFailure`, `rerunFailure`) mark the test flaky, and a JUnit failure message is capped like its trace
- Two stages with the same name in one cycle (or names that differ only in case) are a config error: the second stage wiped the first one's results, so a failed test could disappear from the run. Each stage's `run.log` now holds only the latest run instead of growing with every run (it was copied whole into every run's history snapshot)
- Robot Framework: a failed suite teardown fails that suite's passed tests, as `robot` reports them ("Parent suite teardown failed"); `output.xml` keeps their own PASS, so they counted as passed
- A run's pass rate was labelled "health" on the Runs list, in Compare ("Per-stage health", now "Pass rate by stage") and in the pull request comment, next to the dashboard's separate Project health score. It now says "passed" or "pass rate"
- Compare's summary badges counted metrics but read like tests ("0 regressions · 9 unchanged" for a 4-test run). They now say "metrics worse" and "better", and hide "unknown" when there are none
- The test pyramid called a project with only unit tests (or none at end-to-end level) "not a clean pyramid"
- CLI wording: `qasight run` and `qasight ingest` end with "Recorded run <id> (see it with `qasight ui`)" instead of "Archived cycle report"; `qasight summary` says "sum of test times" instead of "Allure Σ (per-test)"; `qasight report` without the Allure CLI says how to open the report without it; the dashboard says "Your cycle passed its latest run." when there's one
- The PR comment's baseline is never another branch's run: a push to the default branch compares with the previous run on that branch (it took the newest run on any branch), and a pull request whose target branch has no run yet compares with its own previous run instead of another pull request's
- `timeout_s`, `workers` and `version` in `qasight.yaml` are checked the way the JSON Schema says: `timeout_s: abc` gives a config error instead of a traceback, `timeout_s: 0` or `-1` (which timed every stage out at once) and `workers: 0` are config errors, and an unknown `version` is refused; `qasight run --workers 0` is refused too. A stage whose `target_repo` doesn't exist says so instead of "executable not found"
- The run summary no longer says "No test changed outcome" when the previous run has no stored test results; it says there is nothing to compare with
- A stage timeout now stops everything the stage started (each stage runs in its own process group), not just the direct child. Ctrl-C or SIGTERM (a CI cancel button) during `qasight run` stops the running stages, skips the rest, records the run as failed with `interrupted_by` in its metadata, and exits 130 or 143 (new `EngineExitCode` values `INTERRUPTED` and `TERMINATED`); it used to leave the tests running and record nothing
- GitHub Action: when `qasight run` stops before recording a run (bad config, crash), the action no longer publishes the previous job's run (restored from the cache) as this job's summary, PR comment, annotations and alert, and `summary_json` now carries the `error` event's message
- `qasight run` without `--cycle` on a config with several cycles says to pick one with `--cycle` instead of "cycle '<unspecified>' not found"
- Plugins: one reporter plugin that fails to import or to start no longer turns off every reporter (Slack, Teams, Allure, ...); it is reported as a failed reporter and the others run. A plugin adapter or reporter whose constructor raises is now a clear `PluginError` instead of a traceback that changed `qasight run`'s exit code after the cycle finished
- Keys in `qasight.yaml` that nothing reads are no longer ignored silently: `qasight run` and `qasight config validate` warn about each one with a guess (`unknown key 'defaults.timeout' is ignored; did you mean 'timeout_s'?`), and `qasight config validate --strict` exits 2 on them
- Affected-test selection: a rule's folder glob (`tests/payments/**`) picks only test files, so `__init__.py` and helpers no longer make `pytest --qasight-affected` run everything; test files with non-ASCII names are no longer missed (git quoted their paths)
- Engine runs record their real start and end time in the run history (`start_time` was the moment the run was saved and `end_time` was empty). `qasight ingest` of an Allure results folder no longer copies an attachment that is a symlink to a file outside the folder. Jest/Vitest reports made on Windows (`C:\ci\repo\src\a.test.js`) get the same test ids when read on Linux or macOS, and a JUnit or other XML report with whitespace or a blank line before `<?xml` is read instead of being reported unreadable
- `qasight users add` checks the name, the role and whether the account already exists before asking for the password (twice), and `qasight users reset-password` checks the account exists first. `qasight report` with no results no longer shows reStructuredText backticks in its hint
- A red run is no longer recorded as green when the failure is outside any single test. `qasight ingest` (and `junit_xml` imports) now record a `broken` result for: a Go 1.24+ build failure (`build-output` events, which made the whole `go test -json` file unreadable before), a Go test that never finished (timeout or crash), a Jest/Vitest file whose `beforeAll`/`afterAll` hook threw while its tests show passed or skipped, a Playwright spec that fails to load or a failing `globalSetup` (top-level `errors`), a TRX run whose test host crashed (`RunInfo outcome="Error"`), and a JUnit `<testsuite>` that claims failures or errors no `<testcase>` carries. `qasight ingest` also exits 1 when every matching file was unreadable (truncated, empty, not a report) instead of recording a passing run with 0 tests
- `on_release` no longer resets a key someone else now holds: right before it runs, the lease is checked once more, and the hook is skipped (with a warning) if the lease lapsed between heartbeats
- `extra_env` values: YAML `true` / `false` reach the process as `true` / `false` (not `True` / `False`), `null` as an empty string (not `None`), and a list or mapping is a config error
- A stage's `if:` no longer misreads an environment value that contains `==`, and `and` / `or` / `not`, parentheses or two comparisons are a config error instead of being compared as one long string
- Database engines are closed when the engine cache is reset, and `qasight doctor` / `qasight config-db` close their connection probe, so no SQLite or Postgres connections are left open (the test suite showed 110 "unclosed database" warnings)
- `qasight split --index` exits 1 with "nothing to run on shard ..." when the shard has no tests (fewer tests than shards), since an empty `pytest $(qasight split ...)` ran every test; `--allow-empty` exits 0. A `--server` that isn't an `http(s)://host` URL is a usage error (exit `2`) in `qasight split`, `qasight ingest` and `qasight lease` instead of a connection failure, and `qasight badge` / `qasight flaky` for a cycle with no runs name the closest recorded cycle
- A mistyped command or option (`qasight runn`, `qasight run --bogus`), or `qasight` with no arguments, printed a Python traceback with newer Typer releases. It now prints the error and a hint (or the help), and exits `2`
- Report imports: a `<testcase>` directly under `<testsuites>` is counted instead of dropped; a report file whose name has `[` in it, or `environment.xml` outside an Allure results folder, is read instead of skipped; an xcresult or Playwright JSON duration like `1.2.3s` or `inf`, or a Playwright JSON with a UTF-8 BOM, no longer stops the import
- `qasight clean --yes` refuses to delete a folder that is the project (`artifacts_root: .`), the current, home or root folder, the config's folder or a parent of any of them, or a folder holding `.git`, `qasight.yaml` or `pyproject.toml`. Before, `artifacts_root: .` deleted the whole project

### Security
- Secrets are hidden in a run's stored results and logs before it is recorded (API keys, cloud and GitHub/GitLab/Slack tokens, JWTs, bearer tokens, `password=`, credentials in URLs, private keys), for `qasight run`, `qasight ingest`, uploads and `pytest --qasight`. Add patterns with `TESTO_REDACT_PATTERNS` (one regular expression per line); `TESTO_REDACT=0` turns it off
- With `TESTO_RUNNER=container`, a `per: stage` resource pool with `on_take` / `on_check` / `on_release` is refused: those hooks ran in the API server's own process, outside the stage's container, so a runner could run commands on the server. `per: test` hooks keep working (they run inside the container)
- The GitHub Action pins `actions/setup-python` to a commit SHA, and the publish and commitlint workflows pin their third-party actions the same way
- Accounts: removing a user and adding the same name again no longer revives the old person's session cookies (cookies now carry the account's creation time). Existing account sessions sign in again once after the upgrade
- Failure evidence redaction (before storage and before an AI provider sees it) now also catches GitHub, GitLab, npm, Slack, AWS and Google tokens, JWTs, `Basic` credentials, passwords in URLs (`scheme://user:***@host`), `password=` values, quoted JSON keys and private key blocks, and masks `password`, `DATABASE_URL`, `privateKey` and `cookie` fields
- AI provider requests no longer follow HTTP redirects, which resent the `Authorization` / `x-api-key` header to the redirect's host
- With `TESTO_RUNNER=container`, `${env:...}` in a stage's `args` or `env:` no longer reads the server's own secrets (`TESTO_*`, `DATABASE_URL`, `POSTGRES_*`, `*_API_KEY`, `*_TOKEN`, `*_SECRET`, `*_PASSWORD`, `*_DB_URL`). Before, a runner could copy `TESTO_API_TOKEN` (the admin credential) into a throwaway container with `${env:TESTO_API_TOKEN}`
- The development `docker-compose.yml` publishes Postgres (default password `admin`) on `127.0.0.1` only, not on every network interface
- A token-less API (the local default and `qasight ui`) answers only requests addressed to `localhost`, `127.0.0.1` or `::1`, so a web page using DNS rebinding can no longer read runs, logs and reports from it. `TESTO_ALLOWED_HOSTS` adds names; a token or `TESTO_ALLOW_UNAUTHENTICATED=1` lifts the check
- `TESTO_CORS_ORIGINS=*` no longer lets any web page start runs on a token-less API; `*` waives the Origin check only when a token is required anyway
- Uploaded Allure attachments can no longer run script on the API's origin: `qasight ingest` stores each one under a `<uuid>-attachment` name, and every file under a raw `allure-results/` folder is served in a CSP sandbox. Before, an upload with an attachment named `page.html` was served as a normal page
- GitHub Action: inputs reach its shell steps as environment variables instead of being pasted into the script, so a `"` or `$(...)` in an input (`cycle: ${{ github.head_ref }}`) can no longer run commands
- PR comment and job summary: a backtick in a test name (which in a fork's pull request its author controls) ended the code span, so `@user` mentions and HTML after it rendered live. Names are now fenced so nothing inside can close them, and stage, runner and branch cells are plain text. A cycle name with `-->` can no longer end the comment marker

## [1.5.0] - 2026-10-31

### Added
- OpenTelemetry export: a run, its stages and its tests as one trace over OTLP, so test runs show up in Datadog, Grafana Tempo, Honeycomb, Jaeger or any other OTLP backend. Tests keep their real start and stop times; failures are error spans with the message. The `otel` reporter sends it after `testo run`, and `testo otel --cycle/--run-id` sends any recorded run (`--dry-run` prints the spans). Configured with the standard `OTEL_EXPORTER_OTLP_*` variables; off unless configured. Needs the new `[otel]` extra (`pip install 'testo-core[otel]'`)
- Affected-test selection, off unless asked: `testo affected` lists the tests the changes since the baseline branch can affect, each with why it was picked (`--json`, or `--list` for any runner's command line), and `pytest --testo-affected` runs only those. Changed files map to tests through `affected.rules` globs in `testosterone.yaml`, changed test files, and a coverage.py report with test contexts; a change nothing maps, a lockfile or `conftest.py`, or a git problem runs everything and says why
- `testo pool add`, `remove` and `sweep` run a pool's own `provider.create` / `provider.destroy` commands, when a person types them: dry run unless `--apply` (which asks unless `--yes`), only verbs listed under `provider.allow`, at most 5 keys per command, `max_items` and `name_prefix` limits, never a key in `items` or one someone holds, and `TESTO_PROVIDER_ACTIONS=0` turns them off. Every command run is logged with who, where and how it went: `testo pool log`, a "Provider commands" card on the Resources page, `GET`/`POST /api/v1/resources/actions`. New table `resource_action`
- `testo pool status`: compare each resource pool with the keys that really exist. A pool's new `provider.list` is your own read-only command that prints them; the report shows keys that are missing, VMs outside the pool (leftovers) and, with `--check`, free keys that fail `on_check`. Exits `1` when something needs a look. Testosterone never creates or deletes a key on its own: only `testo pool`, typed by a person, runs provider commands, and a test checks that runs, leases, stages and the API never reach them

### Changed
- The PyPI page's Documentation link goes to the docs site instead of the GitHub wiki, and README links to guides open the rendered docs site pages

## [1.4.0] - 2026-10-30

### Added
- The GitHub Action at the repository root, ready for the GitHub Marketplace: `uses: arieleven/qasight@v1` (name "Testosterone Test History", with an icon). `arieleven/qasight/integrations/github-action@v1` keeps working; a test keeps the two copies the same
- `testo badge`: a README badge for a cycle's latest run ("tests | 412 passed · 2 flaky", green, yellow or red), as an SVG or a shields.io endpoint JSON. A team server serves it live at `GET /api/v1/badge.svg` and `GET /api/v1/badge.json` (`?cycle=`)
- `testo lease demo` fills the Resources page with made-up pools, holders, a disabled key and a queue, to try it out (`--clear` undoes it); the live demo shows them too.
- `testo ingest`, `junit_xml` globs and `POST /api/v1/ingest` also read RSpec JSON (`rspec --format json`), k6 summaries (`--summary-export` or `handleSummary` JSON: each check and threshold is one result) and Xcode test results exported by `xcrun xcresulttool get test-results tests` (XCTest and Swift Testing, retries flagged flaky). Android instrumentation JUnit XML (Espresso, `connectedAndroidTest`) is labelled `android` with its device. "Rerun these tests" adds `rspec <files> -e` and `./gradlew connectedAndroidTest` with the failing classes and methods
- Resource pools: an `on_check` hook (run after `on_take`; a key that fails it is taken out of the pool and another is tried), `TESTO_RESOURCE_CLEAN=1` when the last holder gave the key back after a successful `on_release` (or `testo lease release --clean`), so `on_take` can skip a reset it doesn't need, and `reuse_delay` (default `lease_ttl / 3`): an expired lease keeps its key out of the pool that much longer, so a frozen holder notices before anyone else gets it. `testo lease list` and the Resources page show such keys as expired. New columns `resource_item.clean` and `resource_lease.reuse_delay_s`, added to existing databases automatically
- "Rerun these tests" covers more runners: Jest and Vitest (`-t` on the `describe` path), `go test -run`, `dotnet test --filter`, `robot --test`, and Maven (`-Dtest=Class#method`) or Gradle (`--tests`) for JUnit XML from a JVM build whose `pom.xml` or Gradle build is in the run's target repo. Dotted JUnit names are only offered as pytest tests when they point at a `test_*.py` or `*_test.py` file
- Equipment `jest`, `vitest` and `cypress`: `args` go to `npx jest`, `npx vitest run` or `npx cypress run`, and the stage adds the report Testosterone reads (Jest's and Vitest's own JSON, Cypress's built-in JUnit reporter) with no extra package. Jest and Vitest take `--maxWorkers` from `workers`
- `testo ingest`, `junit_xml` globs and `POST /api/v1/ingest` read runners' own result files, recognised by content, so these suites need no JUnit reporter package: Jest and Vitest JSON (`jest --json`, `vitest --reporter=json`; `describe` blocks, retried tests flagged flaky, files that failed to load), .NET TRX (`dotnet test --logger trx`), `go test -json` output (subtests, build failures), Robot Framework `output.xml` (tags, messages) and Allure results (`testo ingest allure-results/`, with attachments). A folder argument stands for the files in it
- Shards by time: `pytest --testo-shard I/N` (or `TESTO_SHARD=I/N testo run ...`) runs one of N shards that take about the same time, from the recorded test times; `testo split` prints a shard's tests for other runners. `testo run` sets `TESTO_CYCLE` and `TESTO_STAGE` for each stage.
- Stages can ask for keys: `resources: POOL` on a stage gives each pytest worker (`per: worker`), each test (`per: test`) or the stage (`per: stage`) its own key, and `workers: auto` starts one worker per free key. In plain pytest: `--testo-resource POOL` and the `testo_resource` fixture.
- Resource pools for parallel runs: list keys (VMs, devices, test accounts, seats) under `resources:` in `testosterone.yaml`, and `testo lease run POOL -- CMD` gives each worker its own key in `TESTO_RESOURCE_ID`. Leases are rows with a heartbeat and a TTL, so a crashed worker frees its key; requests wait in a fair queue; failing `on_take`/`on_release` hooks take a key out of the pool. With `TESTO_SERVER_URL` the leases live on the team server, so developers on different laptops share one pool. Also `testo lease take/heartbeat/release/list/disable/enable/free`, `/api/v1/resources` and a Resources page in the UI. New tables `resource_item`, `resource_lease`, `resource_waiter`
- A Project health page (`/health`): a 0-100 test health score for the project you test, from pass rate, green builds, flaky tests, tests that got slower, skipped and quarantined tests and the test pyramid, with what to fix first and a score per cycle. An optional AI review scores the tests with checks you switch on and off (why tests are flaky, related failures, test strategy gaps, test debt, slow tests, test churn, test names), each expandable to what it checks and reads. It uses your AI provider, never reads source code and is labelled an AI estimate. New endpoints `GET /api/v1/project-health`, `GET /api/v1/project-health/skills` and `GET`/`POST /api/v1/project-health/ai-review`. On the read-only demo the checks are listed but the review can't be run
- A cycle's run history: the cycle page has a "Recent runs" card (pass rate, one square per run, the latest three), and Runs filters by cycle (`/runs?cycle=web`, backed by `GET /api/v1/runs?cycle=`) with the same pass-rate line
- Docs: "Compared with other tools", where Testosterone fits next to Allure, ReportPortal, Currents, Trunk and Datadog, and when to pick one of them instead
- Triage memory: on a failed run's page, "Mark the cause" of a failing test (bug in the product, bug in the test, environment, flaky, other, plus a note). Later failures in the same cycle with the same message (numbers, ids and quoted values aside) show that cause too, with where it was marked. New table `failure_triage`, endpoints `GET`/`PUT`/`DELETE /api/v1/triage`, and a `triage` field on each test of `GET /api/v1/runs/{run_id}/failures`
- "Flakiness over time" on the test page: the share of outcome changes over the five runs ending at each run, and how it compares with five runs before. Test-history points add `flip_rate`
- The test page shows what the last failing run kept: screenshots and videos in place, the Playwright trace as a download with the command that opens it. `GET /api/v1/analytics/test-history` adds `last_failure_attachments`
- `pytest --testo` (or `--testo-cycle NAME`): a pytest plugin, installed with testo-core and inert without the flag, that records each session as a run the way `testo ingest` does, with the checkout's branch and commit. `--testo-server` uploads to a team server instead
- The dashboard leads with "Needs attention": red cycles (failing and new-failure counts, red for how many runs), tests that just started flaking and tests that got slower, each linking to its page. New endpoint `GET /api/v1/dashboard/attention`. The rollup and quick-links cards and the KPI icons are gone, and the no-runs page explains `testo ingest`, `testo config init` / `testo run` and the try-it page
- The run page has a "Rerun these tests" command per runner (pytest node ids, `npx playwright test --grep`, `behave --name`) with a Copy button, from the new `rerun_commands` field of `GET /api/v1/runs/{run_id}/failures`
- Compare opens on the latest run against the one before it in its cycle, and each run in the pickers shows its branch (`GET /api/v1/runs` adds `branch`)
- The run page shows the branch, pull request target and commit the run tested (linked on GitHub), and `GET /api/v1/runs/{run_id}` returns them
- Cycles recorded with `testo ingest` (or by another machine) have a cycle page: `GET /api/v1/cycles` lists them after the config's cycles with `source: "history"`, and their page shows the test search, slowest tests and flaky card without a Run panel. `testo ui` in a folder with no `testosterone.yaml` lists recorded cycles instead of an error
- Docs: second pass of the product review ([docs/product-review.md](docs/product-review.md)): 6.5 to 7.5, what a 10 needs in each area, and new findings, chiefly that cycles created by `testo ingest` have no cycle page
- A try-it page (`/try`, "Try a file" under Tools, also on the static demo): drop JUnit XML files, or use the sample, and see the run the way Testosterone shows one (verdict, failing tests with shared causes grouped, slowest tests), read in the browser with nothing uploaded

### Changed
- Claude Code on the web sessions install `.[dev]` into `.venv` at startup (`.claude/hooks/session-start.sh`), since the container's system pip can't build csscompressor
- One health score: the dashboard's Health card now shows the Project health score (same number as `/health`) and opens that page. A run's own pass percentage is labelled "Pass rate" on the run page and in Compare, and "passed" in the dashboard's recent runs
- The test page's duration chart shows its scale (longest run and zero); slowdown percentages read the same on the dashboard and the cycle page; the dashboard says "All 3 cycles are red." when none passed; Runs says "Every recorded run" instead of "archived cycle run"
- Charts have text alternatives: the test page's duration chart reads its values, and the flaky card's outcome strip is announced
- UI accessibility and copy: the skip link is inside a landmark; the demo notice's close button, the demo badge and list links meet the 24 px target size; "Generate AI summary"; trends read "Better than last run" / "Worse than last run" / "No change"; the test pyramid uses plain labels and sentences (also in the API's pyramid `message`); health shows whole-number percentages. The default OpenAI model is `gpt-4.1-mini`. `testo config init --help` and `testo config-db --help` no longer show broken markup
- A failing test is "New" on the run page when it isn't failing on the run's baseline: the latest run on a pull request's target branch, else the run before on the same branch, as in the PR comment. The card says "new since main" and marks tests that also fail on main; streaks follow the run's own branch. `GET /api/v1/runs/{run_id}/failures` adds `new`, `baseline_run_id` and `baseline_branch`

## [1.3.0] - 2026-10-25

### Added
- Flaky tests and the per-test page show the test's owners from CODEOWNERS and an "Open an issue" link (GitHub's new-issue form, prefilled with the test, cycle, last failure and owners). Runs record their `repository` (`owner/name`) from CI variables or a github.com `origin` remote
- A page for each test (`/cycles/<cycle>/test?key=`): pass rate, flaky or not, last failure, duration per run and every run with its branch. The cycle page can search its tests and lists the slowest tests and the ones that got slower. New endpoints `GET /api/v1/analytics/tests` and `GET /api/v1/analytics/test-history`
- Pull request comments and `testo report markdown` compare a PR's run with the latest run on its target branch (new `--baseline-branch` overrides), not with whichever run came before, and say which baseline they used. Runs record the PR's target branch (`ci_base_ref`, also accepted by `testo ingest`), the PR's own branch on GitHub, and the local git branch and commit outside CI
- `testo ui`: the web UI ships inside the wheel, so `pip install 'testo-core[api]' && testo ui` opens the dashboard on this machine's run history (http://127.0.0.1:8000) with no checkout or Node. `testo-api` also serves the bundled UI when `TESTO_UI_DIR` isn't set
- UI accessibility and copy pass: stronger primary-button contrast, a visible keyboard focus ring, a skip link, h1 → h2 headings, a 44px mobile menu button, AI settings fits a phone, load errors say what to check, sentence-case titles, "Advanced" is now "Tools" with a plain Docs link, and the dashboard hides unknown trends and missing reports. `testo --help` has the README's tagline and no RST double backticks
- The run page leads with its failing tests: each with its failure message, stage, "New" or "Failing for N runs", and a flaky badge, and failures that share a message are grouped ("2 tests: ConnectionRefusedError ..."). A one-line verdict sits under the title; the run id, exit code (now explained, e.g. "1 (tests failed)") and duration moved to a Details card. New endpoint `GET /api/v1/runs/{run_id}/failures`
- Compare and the dashboard ignore timing noise: a duration change under 5% of the baseline, or under 100 ms (5 ms for the per-test average), is "Within noise" instead of a red regression or a green improvement
- Docs: a product review ([docs/product-review.md](docs/product-review.md)) scoring positioning, onboarding, the red-build workflow, design, accessibility and copy against Allure, ReportPortal, Currents and Trunk, with a Now / Next / Later roadmap
- Opt-in throwaway containers for runs started on a team server: with `TESTO_RUNNER=container` each stage runs in a fresh container started by a separate runner service (`testo-runner-service`, `Dockerfile.testo-runner-service`, `deploy/server/docker-compose.runner.yml`), with no Linux capabilities, a process limit, fixed mounts and only the stage's own variables. The API never gets the Docker socket. Default `host` (unchanged)
- Sign-in throttling with `TESTO_AUTH=accounts`: after `TESTO_LOGIN_MAX_FAILURES` (default 5) wrong passwords for a name in 15 minutes, or four times that from one address, `/login` answers `429` until the window slides
- `TESTO_REPORTS_ORIGIN` serves report pages from a second hostname, so script in a report can't act with the viewer's session on the API's origin. Off by default
- Per-user accounts for the team server, off by default: with `TESTO_AUTH=accounts` people sign in with their own username and password, roles `viewer` / `runner` / `admin` decide who can start runs or change settings, every write and sign-in is in an audit log (`GET /api/v1/audit`), and `testo users` manages accounts. The UI shows who is signed in. The API token keeps working as an admin for CI
- `TESTO_RUN_QUEUE=db` keeps API runs that are waiting for a worker in the database, and the server queues them again on startup, so a restart or upgrade no longer drops them. Default `memory` (unchanged)
- Opt-in parallel stages: a cycle with `max_parallel_stages: N` runs up to N stages at once (default `1`, unchanged). Events and the renderer stay on one thread, results keep config order, `fail_fast` starts no new stages after a failure, and stage names must be unique in a parallel cycle
- The API runs at most `TESTO_MAX_CONCURRENT_RUNS` executions at once (default `2`) on a fixed worker pool; further runs wait as `queued` instead of each starting its own thread
- Team server sign-in: `TESTO_PROTECT_READS=1` makes every read (API, `/history` report files, the UI, the live run stream) need the API token, and a `/login` page trades the token for an HttpOnly session cookie that also authorizes writes. On in `deploy/server/docker-compose.yml`; the UI it serves redirects to `/login` when the session is missing. Off by default elsewhere, so local use is unchanged
- Frontend lint: ESLint with `typescript-eslint` and the React hook rules (`frontend/eslint.config.js`, `npm --prefix frontend run lint`), blocking in CI's `frontend` job
- Unit tests for the TestBeats and ReportPortal reporter payloads, the Anthropic provider, and the `testo config` and `testo report` commands (coverage 80% to 83%)
- Frontend tests for the loading, error and empty states of the run detail and Compare pages

- Unit tests for the Allure report wrapper, the local report server, the Behave adapter's argument building, the BehaveX-to-Allure export and `testo watch`'s debounced re-runs (each module now at 92% or more; total coverage 84% to 86%)
### Changed
- Internal split of the three largest modules: run event streaming moved to `testo_api/execution_events.py`, config section parsing to `testo_core/config/sections.py`, and `testo report list` / `open` to `testo_core/cli/commands/report_archive.py`. No behaviour change
- The release workflow's "Verify install from PyPI" step retries for up to five minutes instead of one 30-second wait, so a slow PyPI index no longer marks a published release as failed
- The `testo-server` image sets `TESTO_PROTECT_READS=1`, so a plain `docker run` protects reads too, not only `deploy/server/docker-compose.yml`. Set it to `0` to open reads on a trusted network
- Frontend on React 19 (`react`, `react-dom` and their types together), `@testing-library/jest-dom` 7 and the latest TanStack Query and PostCSS patches; replaces Dependabot #132, #133 and #135, which bumped `react` without `react-dom`
- The pixel mascot's frame source moved from `testo_core/mascot/` to `scripts/mascot/`, so it no longer ships in the wheel; the UI animations are unchanged. Play it with `python -m scripts.mascot flex`, regenerate the frontend frames with `python -m scripts.mascot.export_ts`
- Frontend toolchain: Vite 8 (Rolldown) and Vitest 5, replacing Vite 5 and Vitest 2; clears the six dev-only `npm audit` advisories (esbuild dev server, Vitest mocker, tinypool). `vite.config.ts` takes `defineConfig` from `vitest/config`, and the `EventSource` test mocks are constructor functions, which Vitest 4+ requires

### Fixed
- An API run that raised `SystemExit` (say, a reporter plugin calling `sys.exit()`) took its worker thread down for good, shrinking the pool until queued runs never started; the worker now survives it and dead workers are replaced
- The API sends `X-Content-Type-Options: nosniff` and `frame-ancestors 'self'` on every response, and serves report attachments under `/history` with `Content-Security-Policy: sandbox`, so an uploaded HTML attachment can no longer run script on the team server's origin
- `test_python_build_module_available` skips when `build` is not installed, and the pytest rootdir test runs `python -P -m pytest` with the suite's own interpreter, so a contributor's first local run is green
- `testo config init` generates a `smoke-test` cycle that runs ordinary pytest tests in `tests/` without a marker filter. Marker-based pytest and BehaveX configurations remain as commented-out examples, so a new pytest project does not require smoke markers or BDD features (#100, thanks @evidentart)

## [1.2.0] - 2026-10-24

### Added
- `testo ingest`: record JUnit XML that any runner already wrote (Jest, Vitest, `go test`, JUnit5, ...) as a run of a cycle, with no `testosterone.yaml` needed. Ingested runs get the same history, Compare, `testo flaky`, reporters and PR comment as `testo run`. Backed by a new `equipment: junit` that runs no process and fails the stage when a test failed or no report matched
- Team server: `POST /api/v1/ingest` records uploaded JUnit XML, and `testo ingest --server URL --token` uploads with the CI job's provenance (provider, pipeline, job, commit, branch, repository). The API serves the built web UI when `TESTO_UI_DIR` is set. New `testo-server` Docker image (`Dockerfile.testo-server`, published with `testo-runner`) and `deploy/server/docker-compose.yml` with Postgres. Guide: `docs/Processes & Guides/Team Server.md`
- Playwright JSON reports: `testo ingest results.json` (and any `junit_xml` glob that matches a `.json` file) reads Playwright's `json` reporter output, keeping what JUnit loses: every retry as a step with its own error, flaky tests (passed on retry) flagged, and traces, screenshots, videos and `testInfo.attach()` files copied as Allure attachments. `testo ingest --server` uploads `.json` reports too. See `docs/Specs & ADRs/Playwright JSON Import - 2026-10-22.md`
- Unit tests for the Extent, ReportPortal and TestBeats reporters, the reporter factory, reporter config parsing and Docker results collection (recovered from an old branch)
- AI failure summaries without a paid key: an `openai_compatible` provider with a base URL, so Gemini, Groq, OpenRouter (free keys) or a local Ollama (no key) work. The settings page offers presets for them
- Flaky test detection: `testo flaky --cycle <name>` (`--window`, `--json`, `--fail-on-flaky`), `GET /api/v1/analytics/flaky` and a Flaky tests card on the cycle page (also in the Pages demo). A test is flaky when it both passed and failed and flipped at least twice in the cycle's last runs (`testo_core/services/flaky_service.py`)
- GitHub Action run summary: after a persisted run the action writes the results, failing tests and per-test changes since the previous run to the job summary, and with `comment-on-pr: "true"` keeps one comment per cycle on the pull request (edited in place). New inputs `job-summary`, `comment-on-pr`, `github-token` and `package`. The text comes from the new `testo report markdown` command. This repository's CI runs the action on its own checkout and comments on its own pull requests
- Plugin API: a package can add a test runner or a reporter through the `testo.frameworks` and `testo.reporters` entry point groups (`testo_core/plugins.py`), with no change to Testosterone. `testo plugins` lists built-ins and installed plugins (`--check` imports and verifies them, `--json`), and `examples/plugin/` is a complete plugin with a `unittest` adapter and a `json-summary` reporter
- `equipment: playwright`: runs `npx playwright test` with its JUnit and HTML reporters wired in, so Playwright tests count in summaries, diffs and the UI with no `junit_xml` setup, the HTML report is kept per run as the native report, and `workers` becomes `--workers`. Also offered on the Quick Run page
- Docs site: the `docs/` vault built with MkDocs Material (`mkdocs.yml`, `scripts/mkdocs_hooks.py`, `[docs]` extra) and published at <https://arieleven.github.io/qasight/docs/> by the Pages demo workflow. A new `docs_site` CI job builds it with `--strict`
- JSON Schema for `testosterone.yaml` (`schema/testosterone.schema.json`, generated by `scripts/export_config_schema.py` and checked in CI) so VS Code and other editors autocomplete and validate the config. `testo config init` and `testo init` add the `# yaml-language-server: $schema=...` line
- Flaky test quarantine: a `quarantine:` list in `testosterone.yaml` (top-level and per cycle; test name globs, optional `reason` and `owner`). A stage that exits `1` passes when every failed test is quarantined; the failures are still reported everywhere and recorded per stage as `quarantined` (CLI summary, `--ci` NDJSON, run record, `testo report markdown`). `testo flaky` marks quarantined tests, prints a snippet for the rest, and `--fail-on-flaky` ignores quarantined ones (`testo_core/engine/quarantine.py`)
- `docs/project-review.md`: a whole-repo review scorecard (architecture, code quality, tests, security, docs, CI) with findings and a remediation plan, linked from the docs index and site nav
- `docs/Getting Started.md`: from `pip install testo-core` to a regression in `testo summary` and the GitHub Action, with the same project in `examples/getting-started/`. A new `getting_started` CI job runs that example through the GitHub Action

- Alerts where developers look: `slack` and `teams` reporters and a `testo notify --to slack|teams` command post a run's failing tests, new regressions, newly flaky tests and fixes to an incoming webhook (URL from `TESTO_SLACK_WEBHOOK_URL` / `TESTO_TEAMS_WEBHOOK_URL` or a `${env:…}` option; `--when failure|change|always`). `testo report annotations` prints failing tests as GitHub `::error` annotations on their file and line, and `testo flaky --new` lists tests the latest run made flaky. The GitHub Action gains `annotations` (on by default), `slack-webhook`, `teams-webhook`, `notify-when` and `flaky-issues` (opens one issue per newly flaky test)

### Changed
- `testo-api` refuses to start on a non-loopback host without `TESTO_API_TOKEN` (exit 2) instead of only warning; set `TESTO_ALLOW_UNAUTHENTICATED=1` to start anyway on a trusted network
- The `?config_path=` on read routes (`GET /api/v1/cycles`, `/cycles/{cycle}`, `/runs/{run_id}/pyramid`) only loads files named `testosterone.yaml`, `testosterone.yml` or `pyproject.toml` and returns `400` for anything else. Reads need no token, so an arbitrary path let anyone probe the server's files and read fragments of them in parse errors
- The API reports the installed package version instead of a hard-coded one
- CI: a `test (python 3.12)` / `test (python 3.13)` job runs the fast suite on the other Python versions `pyproject.toml` lists; BehaveX tests skip without the `bdd` extra
- CI: `trivy-action` and `claude-code-base-action` pinned to commit SHAs instead of `@master` / `@beta`; `commitlint`, `pr-heavy` and `release-gate` workflows get a read-only `permissions:` block
- AI settings (never the key) are saved to `artifacts/ai_settings.json` and survive an API restart (`TESTO_AI_SETTINGS_PATH` moves it; empty keeps them in memory). The settings page resets the model when the provider changes, names the missing environment variable and refuses a key pasted as a variable name. The summary prompt asks for a short plain-text `What failed` / `Likely cause` / `Next steps` reply, and the Run Details card shows provider errors in words
- `equipment: playwright` uses Playwright's `json` reporter instead of `junit` (`--reporter=list,json,html`, written to `test-results/testo-results.json`), so `testo run` gets the same retries, flaky flags and traces. A stage that sets its own `--reporter=junit` is still imported from `test-results/testo-junit.xml`
- **Behave and BehaveX are now an extra.** `pip install testo-core` no longer installs `behave`, `behavex` and `allure-behave` (35 packages instead of 47). **Migration:** if a cycle has `behave` or `behavex` stages, install `testo-core[bdd]`; in the GitHub Action pass `package: "testo-core[bdd]"`, and in the GitLab template set `TESTO_PACKAGE: "testo-core[bdd]"` (new variable). The `testo-runner` image and the `dev` extra include it. Without it a Behave stage fails with exit 3 and the stage error names the extra, which the CLI stage panel now shows (the `--ci` stream keeps it in the artifact event mirror, as before)
- README and PyPI description lead with what the project answers on every run (what broke, what's flaky, what got slower) and with `testo ingest` for any runner, next to running cycles; new PyPI keywords
- Web UI restyled after the Vision UI dashboard look: navy palette, glass cards over a blue glow, Plus Jakarta Sans, a desktop sidebar with icon tiles and a docs card, and icon tiles on the Dashboard KPI cards. Faint line art of the testosterone molecule and of vials with a syringe sits behind the pages. Phones keep the top bar and menu. See `docs/Specs & ADRs/UI Restyle - 2026-10-19.md`
- `publish.yml` publishes straight to PyPI (the Test PyPI step is gone; the build, metadata and clean-install checks still run before the upload) and can be run by hand for an existing release tag
- Runner image: `Dockerfile.testo-runner` uses the floating `python:3.11-slim-bookworm` base (the `3.11.9` pin carried 9 fixable CRITICAL Debian CVEs that failed the v1.1.1 image scan), and `docker-publish.yml` scans and smoke-runs the image before pushing it and can be run by hand for an existing release tag
- Setup prompts install `testo-core` from PyPI instead of the GitHub zip
- `move-major-tag.yml` keeps the moving `v1` tag on the latest stable release (and can be run by hand for an existing tag)
- README: a "What's new" section for the changes since 1.1.1, new screenshots and UI walkthrough of the restyled UI on real self-test and fake-api runs (including the flaky tests card), a terminal recording of `testo flaky`, `testo report markdown` and `testo plugins`, and the Playwright equipment, plugins, `testo report markdown`, `testo summary` and PR comments in the reference sections

### Fixed
- BehaveX stages get BehaveX's own HTML report again. The adapter passed BehaveX's Allure `--formatter`, and BehaveX skips `report.html` whenever a formatter is set, so the report Testo showed was re-rendered afterwards without scenario logs. BehaveX now runs plain and the executor converts its `report.json` to Allure results after the stage (`testo_core/reporting/behavex_allure.py`). A `--formatter` in a stage's `args` is still passed through
- New run-history records include the repository used by a run when its attempted stages have one resolved target; runs using multiple repositories leave it unknown.

### Removed
- Unused report helpers left from the Streamlit UI (removed in v1.1): `start_report_server`, `start_static_server`, `ReportServer`, `url_for`, `sync_all_reports_to_static` and `collect_behavex_native_report` in `testo_core/reporting/report_generator.py`, and a stray `actionlint_py` tarball at the repo root

## [1.1.1] - 2026-10-19

First release meant for PyPI (`pip install testo-core`).

### Added
- Open-source community files: `SECURITY.md` (private vulnerability reporting), `CODE_OF_CONDUCT.md` (Contributor Covenant 2.1), `CITATION.cff`, issue forms (`.github/ISSUE_TEMPLATE/*.yml`, blank issues off, links to Discussions and the security form) and `.github/dependabot.yml` (weekly grouped updates for pip, npm and GitHub Actions, `chore(deps)` commits with the `no-changelog` label; `commitlint.config.js` skips Dependabot's long commit bodies). `CONTRIBUTING.md` gains "Finding something to work on" and a note on the AI-agent files, and its Quickstart link is fixed
- README: animated walkthroughs of the web UI and of the CLI (`docs/assets/demo/`)
- `docs/Prompts & Snippets/Setup Prompts.md`: copy-paste prompts for an AI coding assistant to install Testosterone in another project, write its `testosterone.yaml`, run it in GitHub Actions or GitLab CI, open the web UI and troubleshoot. They install from GitHub until `testo-core` is on PyPI. Command Reference no longer calls `doctor`, `clean`, `watch` and `init` unimplemented

### Fixed
- A `pip install`ed `testo-core` no longer writes run data (`static/history/`, `static_reports/`) into `site-packages`: it goes to `./.testo/` in the working directory, or `$TESTO_HOME`. Source checkouts keep the repository root. The `package` CI job now fails if anything lands in `site-packages`
- `pip install testo-core` followed by `testo run` crashed with `ModuleNotFoundError: No module named 'sqlalchemy'`: run history is always saved (SQLite by default) but `sqlmodel` was only in the `[db]` extra. It is now a core dependency; `[db]` keeps the Postgres driver and `tomli-w`. A new `package` CI job (`scripts/package_smoke.sh`) installs the built wheel with no extras and runs a cycle, and the publish workflow runs the same check before uploading
- Compare showed "n/a" / "Unknown" for "Test time (sum)" and "Avg per test" on every run because nothing stored them. Both persistence backends now write `metrics_duration_ms` (sum of per-test Allure durations) and `avg_case_ms` (that sum over the test count, `null` with no tests), plus `test_time_ms` per stage. Runs saved earlier still show "n/a". A new contract test fails when `history/views.py` reads a run metadata key that persistence never writes

### Changed
- Package metadata for PyPI: description, MIT license expression, author, keywords, classifiers and project links (homepage, docs, demo, issues, changelog). The README shown on PyPI has its relative images and links rewritten to GitHub URLs at build time (`hatch-fancy-pypi-readme`), and the sdist now carries only the Python package, its tests and the top-level docs (about 260 KB instead of 3.5 MB)
- `publish.yml` fails before uploading when the release tag does not match `pyproject.toml`'s version, and runs `twine check --strict`
- README: PyPI badge and a `pip install testo-core` quickstart
- Pages demo: the read-only notice is now a dismissible alert with a × button, remembered across reloads, and a "Read-only demo" badge in the header reopens it
- Detailed architecture diagram (`docs/assets/testosterone-architecture-detailed-{dark,light}.png`, drawn by `scripts/render_architecture_diagram.js`) showing `CycleRunService`, the `history/` read side and the repository; it replaces the six-box picture in the README and leads `docs/Architecture/System Diagram.md`
- Docs vault: the architecture diagram now has its own note (`docs/Architecture/System Diagram.md`) so it shows in Obsidian and the GitHub wiki, not only the README; Architecture Overview's text sketch is a Mermaid flowchart. New decision note for the vault and wiki sync, the second wave of the 2026-10-07 interview fixes, and this repo's workflows in CI-CD Pipeline Setup. `scripts/docs_vault.py lint --base` accepts a second edit to a note already dated today

## [1.1.0] - 2026-10-07

One engine behind every surface. The Docker-based second execution stack, the Streamlit UI, MinIO and the `uqo` command are gone; the CLI, the API and CI all run cycles through `CycleRunService`. The release also adds an API security model, a type-checked API, same-cycle run comparison and a read-only demo on GitHub Pages. Upgrading from 1.0: see "Migrating from v1.0" in the README.

### Added
- Docs vault rules: `docs/CLAUDE.md` (schema), `docs/log.md`, frontmatter on every note, and `scripts/docs_vault.py lint` (frontmatter, broken links, wikilinks, orphans, `updated` date on edited notes) as a `docs_vault` CI job and a contract test. `.github/workflows/wiki-sync.yml` regenerates the GitHub wiki from `docs/` on every push to `main` that touches the vault. The root `CLAUDE.md` gains the six second-brain rules, and `docs/Specs & ADRs/` gains decision notes for the 2026-10-06 architecture consolidation and the 2026-10-07 interview fixes
- Pages demo on GitHub and GitLab: `.github/workflows/pages-demo.yml` (GitHub Pages, `https://<owner>.github.io/<repo>/`) and `.gitlab-ci.yml` (GitLab Pages) each run testosterone's own suite (`self-test` cycle) and the deliberately broken [fake-api](https://github.com/arieleven/fake-api) app (`fake-api` cycle), then publishes the React UI as a read-only snapshot of those runs (`scripts/export_static_site.py` freezes the API's own responses; `frontend/src/lib/static-backend.ts` serves them to the unchanged pages). Run history is cached between pipelines. `.github/workflows/mirror-to-gitlab.yml` mirrors `main` to GitLab, inert until configured
- `frontend` CI job in `ci.yml`: runs the React dashboard's typecheck, vitest suite and production build on every PR (the frontend had no CI coverage)
- `POST /api/v1/adhoc-executions`: run one framework (`pytest`, `behave`, `behavex`, `command`) against a repo without defining a cycle. It runs as a one-stage `adhoc` cycle through `CycleRunService`, with status and SSE events under `/api/v1/cycle-executions/{id}`
- Quick Run page in the React frontend (`/quick-run`, under Advanced) built on that endpoint; it replaces the Legacy Execution page
- Engine run records now store failure evidence for failed runs (failing cases, first traceback, log tail, timeout flag; all redacted) for the AI failure summary, and CI provenance (`ci_provider`, `ci_pipeline_id`, `ci_job_id`, `ci_commit_sha`, `ci_ref_name`) when run in CI
- After every cycle run, test KPIs are pushed to InfluxDB and/or a Prometheus Pushgateway when `INFLUXDB_*` / `PROMETHEUS_PUSHGATEWAY_URL` are set

### Changed
- Loose `testo_core` root modules moved into their subpackages (no compatibility shims): `db.py` → `repository/db.py`, `db_config.py` → `repository/db_config.py`, `report_generator.py` / `metrics.py` / `metrics_extractor.py` / `integrations.py` → `reporting/`, `triggers.py` → `config/triggers.py`. Only the cross-cutting `paths.py` stays at the root
- CI type-checks `testo_api` as well as `testo_core` (`mypy testo_core testo_api`, blocking). The AI config routes validate their status payload through Pydantic, and report diffs type the change kind as a `Literal`
- Pages demo explains itself: the banner says it shows testosterone's self-test and fake-api (whose red is deliberate), only cycles that ran are exported and their Run buttons are disabled with the local `testo run` command, the read-only message no longer names GitLab, and with an optional `ANTHROPIC_API_KEY` the export freezes an AI failure summary per failed run (otherwise the card says summaries are generated live)
- API access control: CORS now allows only the Vite dev/preview servers by default (`TESTO_CORS_ORIGINS`; credentials only for an explicit origin list, never with `*`) and mutating requests from other browser origins get `403`, optional `TESTO_API_TOKEN` requires a bearer token on mutating requests (the frontend sends `VITE_TESTO_API_TOKEN`), and `testo-api` warns when bound beyond loopback without a token. `ARCHITECTURE.md` gains "Security model" and "Trade-offs and known limits" sections
- Running a cycle (trigger gate, engine, reporters, native report snapshot, report archive, trigger snapshot) now lives in one application service, `testo_core/services/cycle_run.py` (`CycleRunService`). `testo run` and `POST /api/v1/cycles/{cycle}/executions` both call it, so the API no longer imports private helpers from `testo_core/cli/runner.py`
- API cycle executions now save the trigger snapshot after a successful triggered run, as `testo run` already did; before, a cycle with `trigger:` started from the dashboard never advanced its snapshot
- Frontend API types are now generated from FastAPI's OpenAPI schema (`frontend/openapi.json` → `frontend/src/lib/api-schema.ts`) instead of being hand-written; CI's `frontend` job runs `tsc` and fails on a stale schema or generated file
- `ARCHITECTURE.md` and `README.md` now describe the single execution engine (config → `CycleRunService` → engine → framework adapters → reporting/persistence) with a system diagram, layer table and the typed Pydantic-to-React contract
- `testo_core/run_history.py` is replaced by the `testo_core/history/` package: `views` (typed run views), `read_model` (queries), `report_links`, `snapshots` and `maintenance`. All of it goes through the run repository, which gains `merge_run_metadata()`; `STATIC_HISTORY_ROOT` moves to `testo_core.paths`
- GitHub Action and GitLab template now run `testo run --ci` (they called `uqo run --config … --ghost`, which v1.0's `uqo` alias no longer accepted). Action inputs are `config-path`, `cycle`, `ci-mode`, `persist`, `python-version`; `ghost-mode`, `stream-json`, `runner-image`, `runner-prebuilt` and the `run_id` output are gone. GitLab variables are now `TESTO_CONFIG_PATH`, `TESTO_CYCLE`, `TESTO_PERSIST`
- The React UI names runs by cycle and start time (`fake-api · Oct 7 03:21`) with the short run id as secondary text, on the Dashboard, Runs, Run detail and Compare pages; `GET /api/v1/dashboard/runs/recent` items now include `cycle`. Compare shows Reliability/Performance as tables with coloured deltas and state badges instead of raw `key=value` strings, and its run pickers are grouped and filterable by cycle
- CI's `format` job now blocks on `mypy testo_core` and `ruff format --check` (both were advisory); the codebase was reformatted once with `ruff format`, and a `ruff-format` pre-commit hook was added
- A stage's `workers` now does what it says, or says it doesn't: pytest stages get `-n <workers>` when pytest-xdist is installed for the `pytest` on PATH (otherwise one warning and a serial run), `workers:` on a behave or command stage logs a warning, and the API/UI only show workers for frameworks that use them
- CI's `test` job now enforces coverage (it ran `--no-cov`): `pytest.ini` measures `testo_core` and `testo_api` with branch coverage and fails below 65% (was 50%, `testo_core` only), and `coverage.xml` is uploaded as an artifact. `nightly-external`, `release-gate` and `pr-heavy` pass `--no-cov`: their few marker-selected tests could never meet that project-wide gate, which is why `nightly-external` failed every night. `nightly-external` also reads `TESTO_E2E_*` secrets instead of `UQO_E2E_*` and skips with a notice when none are set
- Renamed the remaining UQO names in code and UI to Testosterone: tab title, OpenAPI title (`Testosterone API`), and env vars `UQO_*` → `TESTO_*` (`TESTO_SHARED_ALLURE_RESULTS_DIR`, `TESTO_ARTIFACTS_ROOT`, `TESTO_LAST_TEST_TYPE`, `TESTO_RUN_ID`, `TESTO_E2E_*`, runner image build args) with no aliases for the old names. Defaults changed too: `PROMETHEUS_JOB_NAME` is `testo`, metrics are `testo_*` / `testo_test_run`, the default SQLite history file is `testo_history.db`, and the compose Postgres is `testo-postgres` / `testo_admin` / `testo_history`

### Removed
- MinIO support: the `s3` readiness check (`/api/v1/health/ready` reported "degraded" without MinIO credentials), `testo_core/s3_client.py`, `history/s3_snapshots.py` (pre-v1.1 snapshot reads), the pre-v1.1 record shape in `history/views.py`, the `boto3` dependency, and the `minio`, `minio-init`, `allure-sync` and `allure` compose services. `docker-compose.yml` now only provides Postgres
- The second, Docker-based execution stack: `HeadlessEngineService`, `testo_core/runners.py`, `command_builders.py`, `multi_run.py`, `event_drain.py`, `config_loader.py`, `audit_service.py`, `ghost_policy.py`, `result_management.py`, and the pluggy `orchestrator.py` / `specs.py` / `plugins_builtin.py`. Every run now goes through the cycle engine
- The v1.0 `uqo run --config <runs.yaml>` contract (`--ghost`, `--no-ghost`, `--json`, `--stream-json`, summary JSON); use `testo run --cycle <name> --ci`
- The `uqo` console script (`testo_core/cli/deprecated.py`) and the frontend's legacy route redirects (`/history`, `/runner`, `/execution`, `/advanced/execution`); use `testo` and the current routes. Unknown frontend paths now show a not-found page
- `POST /api/v1/executions`, `GET /api/v1/executions/{id}` and `GET /api/v1/executions/{id}/events`; use `POST /api/v1/adhoc-executions` or `POST /api/v1/cycles/{cycle}/executions`
- The Streamlit UI (`testo_ui/`, `testo-ui` script, `ui` extra), as scheduled in 1.0.0
- The `docker` extra and the `pluggy` runtime dependency
- Run-history writer functions in `run_history.py` (`create_run`, `record_completed_run`, MinIO uploads), the unused `compare_latest_two()` and the `db_path` arguments on history queries
- Generated run output that was committed by mistake (`artifacts/allure-report*`, `artifacts/allure-results-archive/`, `artifacts/metrics.json`); these paths are now ignored
- `testo_core/reporting/allure_delta_transform.py`, `allure_history_serve.py` and `allure_summary_widgets.py`: unreferenced modules that could not be imported (they depended on functions no longer in `services/report_archive_diff.py`)
- Dead code and test-failure injection: `.streamlit/`, `drop_in_hooks/`, `requirements.txt`, `deploy/nginx/`, `examples/gitlab/`, the unused GitLab tier templates, `sample_target_repo/random_fail.py` and the `sample-all-frameworks-stochastic` cycle, and the `UQO_FLAKY_DEMO` / `SANDBOX_API_FLAKY_P` switches in testosterone's own suite. `testo_core/sandbox_api.py` (a uvicorn launcher for the sample mock API, used only by one black-box test on a fixed port) is gone with that test, so it no longer ships in the wheel

### Fixed
- Dashboard and Compare badges say "1 improvement" / "1 regression" instead of "1 improvements"
- `release-gate.yml` reads the `TESTO_E2E_*` repository secrets, matching the nightly job, instead of the old `UQO_E2E_*` names
- Errors in I/O and reporting paths are no longer swallowed silently: `except Exception: pass` sites in `testo_core/` and `testo_api/` now catch the specific exceptions they expect and log with the module logger, and the deliberate catch-alls (orchestrator, reporter factory, API routes) log with a traceback. A failed BehaveX HTML report now sets the stage's `error` and is written to `run.log`, and a failed Git trigger evaluation logs a warning and says so in the trigger `reason` (exit codes unchanged)
- The frontend's top nav overflowed the page at phone width. Below 640px the nav links and the Advanced menu now collapse into a menu button (`aria-expanded`, closes on navigation and Escape), and page gutters shrink to 16px; no page of the demo scrolls sideways at 390px any more
- Dashboard trends and "Compare latest two" (dashboard and Runs page) compared the latest run with whatever ran before it, even another cycle; the baseline is now the previous run of the same cycle, and the dashboard names it. A cycle whose stage crashed without producing results no longer reports the other stages' pass rate (often 100%) as its health
- The API's execution registry kept every execution in memory forever and each SSE viewer held a worker thread while polling `events.ndjson` every 0.2 s. Finished executions beyond `TESTO_MAX_FINISHED_EXECUTIONS` (default 200) are now evicted (their status/events endpoints return 404 pointing to `/api/v1/runs`); the SSE tail is an async generator with poll backoff (0.1 s to 2 s) that closes right after the run's own last event (not the next run's, which shares `events.ndjson`) or when the client disconnects, and no longer drops a line caught mid-write
- The test pyramid (`testo report pyramid`, `/api/v1/runs/{id}/pyramid`) bucketed a run by the tiers in the *current* `testosterone.yaml`, so renaming a stage re-counted old runs as "unit". Run records now store each stage's `tier`; only older records without one fall back to the YAML
- A `command` stage's `junit_xml:` reports were never imported by `testo run` or the API, so the stage showed 0 tests and PASS. Cycle resolution and the `--workers` override rebuilt each stage without its `junit_xml` and `tier`; they now copy the stage with `dataclasses.replace`
- Pytest stages ignored the target repo's own pytest config (`pythonpath`, markers) when the target sat inside another pytest project, such as a repo cloned into the testosterone checkout in CI, so tests failed to import the target's code. The adapter passed `--alluredir <path>` as two tokens, and pytest counted the results path when choosing its rootdir; it now passes `--alluredir=<path>`
- Compare's test-level changes were always empty for two runs of the same cycle, and a run's artifact download returned whichever run of that cycle came last. Run records pointed `snapshot_dir` at the shared `artifacts/<cycle>/` tree, which every run overwrites; each run now keeps its own copy at `static/history/<run_id>/artifacts/`
- Frontend typecheck errors surfaced by the generated types: `/health/ready` is typed `"ready" | "degraded"` as the API returns, and `StatusPill` handles a `null` status
- `mypy testo_core` reports 0 errors, down from 59: reporters take a typed Rich `Console`, `testo report` narrows its optional open path before use, and the persistence, repository and CLI UI code is fully annotated
- `equipment: behavex`: every BehaveX stage failed at startup with `OSError: AF_UNIX path too long`, because BehaveX points `TEMP` at its output folder and the multiprocessing socket landed there; the adapter now pins `TMPDIR` to the system temp dir
- API errors surfaced in the UI as `API error <status>`; the client now shows the message the API returned, and the Run detail page reports a failed AI-summary request instead of swallowing it
- Run detail, dashboard and compare showed a wall duration of 0 ms for every cycle run; engine-sourced records store `duration_s`, which the history view now falls back to

---

## [1.0.0] - 2026-09-27

First public release. Published to PyPI (`testo-core`), GHCR (`testo-runner`), and JFrog Artifactory.

### Deprecated
- `testo-ui` / Streamlit interface: prints a deprecation notice on stderr and is scheduled for removal in v1.1. The React frontend (`frontend/`) is the official UI.
- `uqo` CLI alias: continues to forward to `testo`; removal in a future release.

### Added
- `.pre-commit-config.yaml`: local `ruff`, changelog-format, and whitespace/YAML/TOML hooks (`pre-commit install` to enable)
- `mypy` type-check tooling: `[tool.mypy]` config in `pyproject.toml`, advisory step in `ci.yml`'s `format` job
- Extended `[tool.ruff.lint]` selection (added `UP`, `B`) and made `ruff check` blocking in `ci.yml` now that the tree is clean
- `changelog_required` CI gate in `ci.yml`: fails PRs with non-doc changes that don't touch `CHANGELOG.md` (escape hatch: `no-changelog` label)
- `commitlint` CI check (`.github/workflows/commitlint.yml`, `commitlint.config.js`) enforcing Conventional Commits on PR commit messages
- `changelog-on-main.yml`: AI-drafted `CHANGELOG.md [Unreleased]` entries on push to `main`, gated by `scripts/check_changelog_format.py` — see `docs/changelog_automation_policy.md` for the review-step tradeoff and required secrets/branch-protection setup
- `CONTRIBUTING.md`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/ISSUE_TEMPLATE/` (bug report, feature request), and `CODEOWNERS`
- Root-level `CLAUDE.md` pointing any directly-invoked AI agent at `docs/Index.md` and the Agent Context Guide
- Persistence module with `PersistenceBackend` protocol, JSON and DB backends
- Single-sourced `EngineExitCode` across modern and legacy execution stacks
- Contract tests asserting exit code consistency between stacks
- Execution stack boundary documentation in Architecture Overview
- `_SENSITIVE_KEY_PATTERN` in `redaction.py` to detect sensitive mapping keys (#35)
- `_redacted_context_text()` in `failure_context_builder.py` for structured metadata redaction (#35)
- Allure failure context wiring in `record_completed_run()` for run recording (#35)
- `equipment: command`: run any test runner (Jest, Playwright, Maestro, `go test`, ...) as a stage. `args` is the full argv
- Stage key `junit_xml` (glob or list, relative to `target_repo`): JUnit XML written by the stage is converted into Allure results after it exits, so non-Allure runners count in summaries, health % and every reporter (`testo_core/reporting/junit_import.py`)
- `artifactory-publish.yml`: mirrors the release to JFrog Artifactory (PyPI + Docker repos), inert until `ARTIFACTORY_URL` is set — see `docs/Processes & Guides/Publishing to Artifactory.md`

### Changed
- `--no-persist` / `--persist` CLI flags with clarified semantics
- `classify_exit_code` consolidated into `engine/exit_codes.py`
- Literal exit code constants in CLI replaced with `EngineExitCode` enum

### Fixed
- Sprint 2 release gate execution across all 4 phases
- Contract test assertion mismatch (`--plan` vs `--cycle`)
- Allure CLI unit test mock for `resolve_allure_command`
- `publish.yml`: post-publish verification installed `testo-core==v1.0.0` from the raw git tag, which is not a valid version specifier; the leading `v` is now stripped
- `docker-publish.yml`: Trivy scan and verify steps referenced an image tag that never existed (`docker/metadata-action` strips the `v`); both now use the resolved metadata version
- `docker-publish.yml`: the `latest` tag was gated on `is_default_branch`, which is never true for a release event, so `latest` would never have been published
- `.gitattributes`: GitHub reported the repository as HTML because the generated 3.2 MB `artifacts/allure-report/index.html` outweighed all authored Python and TypeScript; generated and vendored paths are now excluded from language statistics
- `Dockerfile.testo-runner`: the image ran as root, which fails the release workflow's blocking Trivy config scan (DS002, HIGH); it now runs as an unprivileged `testo` user, and the entrypoint is `testo` instead of the deprecated `uqo` alias

---

## [0.1.0] — Phase 1–4 Feature Complete

### Phase 4: BYOK AI Failure Summaries

*AI-powered test failure analysis with bring-your-own-key provider support.*

#### Added
- `testo_core/services/failure_analysis_service.py` — context-aware AI failure summary generation
- `PUT /api/v1/ai/config` — runtime AI provider/model configuration (memory-only key storage)
- `GET /api/v1/runs/{run_id}/ai-summary` — cached AI summary retrieval
- `POST /api/v1/runs/{run_id}/ai-summary:generate` — on-demand summary generation for failed runs
- `GET /api/v1/ai/config/status` — non-secret AI configuration status endpoint
- React AI Settings page (`/settings/ai`) — provider config, key management, model selection
- AI summary display on Run Detail page (`/runs/:runId`)
- AI summary caching — generate once, retrieve cached on refresh
- AI failure context capture tests
- Passing-run AI summary skip regression test

#### Security
- Raw API keys never returned by backend responses
- Runtime key input memory-only by default (not persisted to DB/files)
- Token-like values redacted from internal error surfaces before transport
- AI integration explicit opt-in (`enabled=false` by default)

#### Fixed
- AI summary refresh data loss on forced refresh failure (#32)
- AI failure summary and context builder regression coverage (#33, #34)

---

### Phase 3: Unified Dashboard, Delta Engine, Frontend Migration

*React frontend, run comparison analytics, and unified dashboard.*

#### Added
- FastAPI backend (`testo_api/`) — thin adapter over `HeadlessEngineService`
- React frontend (`frontend/`) — Vite + React + Tailwind dashboard
- Dashboard overview page (`/`) — KPI cards, trend badges, drill-down links
- Delta comparison engine (`testo_core/services/delta_service.py`) — regression/improvement classification
- Compare page (`/compare`) — run selection and delta visualization
- SSE client (`frontend/src/lib/sse-client.ts`) — real-time execution log streaming
- `GET /api/v1/dashboard/overview` — unified dashboard payload endpoint
- `GET /api/v1/analytics/delta` — core-owned run delta comparison endpoint
- `POST /api/v1/executions` — create run execution job endpoint
- `GET /api/v1/executions/{id}/events` — SSE stream for log/result/summary events
- Health probes: `GET /api/v1/health/live`, `GET /api/v1/health/ready`
- Degraded-data behavior (n/a display, degraded banner, missing report links)
- Report DB archives, diff CLI, Allure history, hybrid cycles
- Report archive extraction path hardening (#28, #30)
- Report archive diff regression tests (#27, #29)
- Execution accepted-status regression test (#26)
- Frontend unit tests (Vitest) and E2E test harness

#### Fixed
- Race condition in 202 Accepted response status for `/executions`

---

### Phase 2: CI Integrations, Ghost Mode, Runner Image

*CI wrappers, headless ghost execution, and prebuilt Docker runner.*

#### Added
- GitHub Action wrapper (`ariel-evn/uqo-action@v1`) with typed inputs/outputs
- GitLab CI template (`ci/gitlab/testo.gitlab-ci.yml`)
- Ghost mode — CI auto-detection for GitHub, GitLab, Buildkite, CircleCI, Jenkins, Azure Pipelines
- `--ghost` / `--no-ghost` / `--ci` CLI flags with precedence rules
- `Dockerfile.testo-runner` — prebuilt runner image for CI execution
- Configurable runner image path (`UQO_RUNNER_IMAGE`)
- NDJSON event streaming (`--stream-json`) for CI log consumption
- Ghost summary and NDJSON contract tests
- CI provenance unit tests
- GitHub Action and GitLab wrapper contract tests

#### Changed
- Renamed `uqo`-prefixed CI files to `testo`-prefixed

---

### Phase 1: Foundation

*Core engine, CLI, packaging, database adapters, Allure reporting.*

#### Added
- `testo_core/` — config-driven orchestration engine reading `testosterone.yaml`
- `testo` CLI entrypoint (via Typer) with `run`, `report`, `cycles`, `config` subcommands
- `uqo` legacy CLI alias (deprecated)
- Framework adapters: `PytestAdapter`, `BehaveAdapter`, `BehaveXAdapter`
- Repository pattern (`testo_core/repository/`) — SQLite default, Postgres/MySQL optional
- Allure reporting pipeline with per-framework isolation and unified reports
- MinIO S3 artifact storage (`testo_core/s3_client.py`)
- Docker-based ephemeral test execution (`testo_core/runners.py`)
- Dockerless local fallback when Docker is unavailable
- Streamlit UI (`testo_ui/`) for interactive execution and history
- Pluggy-based plugin system for drop-in runner extensions
- Shared headless engine service (`testo_core/services/headless_engine.py`)
- Hatchling-based packaging (`pyproject.toml`) with extras: `ui`, `api`, `db`, `docker`, `metrics`, `dev`
- Stable exit codes: 0 (success), 1 (test failure), 2 (invalid input), 3 (infra failure), 4 (internal error)
- Crash recovery: orphaned `RUNNING` rows auto-marked `FAILED` on startup
- Container timeout safety net (`UQO_CONTAINER_TIMEOUT_S`)
- Docker Compose infrastructure: Postgres, MinIO, Allure static host, Allure sync

#### Fixed
- Docker runner path mapping
- Mock API and built-in Pluggy hooks restoration
- Multi-run batch locking until complete
- Multi-run polling active until batch ends

---

[Unreleased]: https://github.com/arieleven/qasight/compare/v1.8.0...HEAD
[1.8.0]: https://github.com/arieleven/qasight/compare/v1.7.0...v1.8.0
[1.7.0]: https://github.com/arieleven/qasight/compare/v1.6.0...v1.7.0
[1.6.0]: https://github.com/arieleven/qasight/compare/v1.5.0...v1.6.0
[1.5.0]: https://github.com/arieleven/qasight/compare/v1.4.0...v1.5.0
[1.4.0]: https://github.com/arieleven/qasight/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/arieleven/qasight/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/arieleven/qasight/compare/v1.1.1...v1.2.0
[1.1.1]: https://github.com/arieleven/qasight/compare/v1.1.0...v1.1.1
[1.1.0]: https://github.com/arieleven/qasight/compare/v1.0.0...v1.1.0
[1.0.0]: https://github.com/arieleven/qasight/compare/v0.1.0...v1.0.0
[0.1.0]: https://github.com/arieleven/qasight/releases/tag/v0.1.0
