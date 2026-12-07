---
type: spec
status: current
created: 2026-12-05
updated: 2026-12-06
---

# Outside Benchmarks for Test Writing - 2026-12-05

Builds on [Overall Test Score](Overall%20Test%20Score%20-%202026-12-05.md) and [Mixed Models and Raise the Bar](Mixed%20Models%20and%20Raise%20the%20Bar%20-%202026-12-05.md).

## Context

The test-writing pipeline was tuned on a score we wrote (planted-bug quality, then the overall score) and judged with that same score. That is Goodhart's law: once a measure is the target it stops measuring. In AI work it shows up as overfitting to your own benchmark. A higher number may come from tuning to our scorer, from a changed scorer, or from tasks the model has seen, not from better tests. Taltal asked (2026-12-05) for every field-standard fix, and for existing tools to be used where they exist instead of built here.

## Decision

`qasight test-bench` scores test writing on outside benchmarks with outside tools. Our overall score stays as an internal guide.

| Fix | How it is done here | Standard it follows |
|-----|---------------------|---------------------|
| Real bugs, not ours | BugsInPy: 501 real bugs from 17 Python projects, each with the developer's fix and bug-revealing test. The default set has 229 bugs from 12 pure-Python projects. | Widen et al., FSE 2020 |
| Real-fault detection as the headline | Tests are written on the **fixed** code. They count only if they pass 5 runs in a row there. The task is **detected** when one of them fails on the **buggy** code. The buggy version is the fixed tree with only the source patch undone. The developer's bug-revealing test files are put back to their buggy-commit text so the model can't see the answer. | Defects4J studies of generated tests (Shamshiri et al., ASE 2015); Meta TestGen-LLM's 5-run flakiness filter |
| Standard metrics | mutmut 3.10 mutation score (`killed + timeout` over `total - skipped`), coverage.py line and branch coverage, 5-run stability. | mutmut, coverage.py; what TestGenEval reports |
| Valid tasks only | `test-bench check` runs the developer's own test with no model: it must pass on fixed and fail on buggy in our environment. Only tasks that pass are run. | SWT-bench and SWE-bench gold validation |
| Frozen held-out set | `bench/splits/<suite>.json` is drawn once and a hash of its lists catches edits. BugsInPy was first split by project (157 tune, 72 held out of 229); since 2026-12-06 it is split from the checked list, stratified with a per-project cap and a reserve: [BugsInPy Full Check and Split - 2026-12-06](BugsInPy%20Full%20Check%20and%20Split%20-%202026-12-06.md). | Held-out test sets, with grouped splits to avoid leakage |
| Counted looks | Each held-out run is logged per score version (`~/.cache/qasight/bench/holdout-looks.jsonl`). After 3 looks, a run needs `--extra-look` and the report says how many looks came before. | Adaptive overfitting; the reason Kaggle hides its private leaderboard |
| Versioned score | `score_version.py`: every record carries `score_version`. A unit test pins the fingerprint of the scoring code (`assess.py`, `mutation.py`, `checks.py`, with comments and docstrings dropped). Changing how scoring works fails CI until the version is bumped. A local edit stamps `+dev.<hash>`. | Freeze the metric before tuning |
| Honest error bars | Wilson 95% interval on every detection rate. Paired solvers are compared with McNemar's exact test. Inspect AI reports the standard error. | Small-sample reporting |
| Baselines | `--solver pynguin`: Pynguin 0.48, the standard search-based generator, with no model. `--solver gold`: the developers' tests, as the ceiling and a check of the pipeline. | Pynguin (se2p) |
| Standard harness | Each run is an Inspect AI task: one `.eval` log per run (open it with `inspect view`), epochs, and scorers for detected, mutation, coverage and overall. Our pipeline keeps its own providers (Claude Code login, no API key); Inspect gets a placeholder model. | Inspect AI (UK AISI) |
| Real use | Each `write-tests` record stores a body hash of every test it wrote (`written`). `test-bench kept` counts tests kept, edited or removed in git-tracked files. | Meta's acceptance rate (TestGen-LLM 73%, ACH 73%) |

### Environments

Each BugsInPy task runs in `python:<version>` (3.6 to 3.8), built once and committed as `qasight-bench/bugsinpy:<task>`. Requirements are installed as the exact freeze with `--no-deps`. Resolving them again pulls new versions that break old code, for example markupsafe 2.1 removing `soft_unicode` under old Jinja. The project is installed from the workspace in develop mode, and the project's `addopts` are cleared (`-o addopts=`). The pipeline and scorers stay on the host and call a `python` wrapper that runs `docker exec`. The temp folder is mounted at the same path inside the container, so paths mean the same on both sides. `QASIGHT_BENCH_DOCKER_ARGS` adds site flags such as a proxy, a CA bundle or `--network host`.

### What was checked with no model (2026-12-05)

- Shop suite: the developers' tests catch 3 of 3 bugs. On the 2 tune tasks, Pynguin catches 1 of 2 with 97.8% line coverage, 87.5% branch coverage and mutmut 54.0. The gold tests catch 2 of 2 with mutmut 14.3 and 52.4% line coverage. Detection, mutation score and coverage measure different things, which is why all three are reported.
- BugsInPy gold check on a sample: see the PR. Bugs that fail are environment rot (missing test-only packages, removed APIs) and are left out until fixed, never counted against a solver.

## Consequences

- The headline number for test writing is BugsInPy held-out detection with its interval, next to mutmut and coverage. Our overall score is shown as "guide only".
- Tuning (next: GEPA through `claude -p`, see below) may only read the tune split.
- A new scoring change means a new `score_version`. Curves and reports never mix versions.
- `pip install 'qasight[bench]'` adds Inspect AI and mutmut. Running BugsInPy needs git and Docker.

## Next

- **PR 2:** SWT-bench and TestGenEval through their own harnesses. Their datasets come from Hugging Face, which the cloud machine can't reach, so they are validated on the Mac. Also a fresh SWE-bench-Live slice with only issues filed after the models' training cutoff, against contamination, since BugsInPy's bugs predate 2021 and models may have seen them.
- **Fresh hard tasks:** SWE-smith's procedural bug generation (no model needed) on new repositories.
- **PR 3:** prompt tuning with GEPA, whose `claude -p` mode runs on the Claude plan, on the tune split only, then one look at the held-out split.
