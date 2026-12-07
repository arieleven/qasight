---
type: spec
status: current
created: 2026-12-06
updated: 2026-12-06
---

# BugsInPy Full Check and Split - 2026-12-06

Builds on [Outside Benchmarks for Test Writing](Outside%20Benchmarks%20for%20Test%20Writing%20-%202026-12-05.md) and [Test-Writing Engines](Test-Writing%20Engines%20-%202026-12-05.md).

## Context

The first engine comparison ran on 12 tune bugs (tqdm-1..6, thefuck-1..6), and no difference between engines was significant (p >= 0.5). With 12 paired tasks, McNemar's test only sees a gap of about 45 points. Seeing a 10-point gap at 80% power needs about 200 tasks, if about a quarter of them disagree between engines. So the bench needs all of BugsInPy (500 bugs with a fixed commit, 17 projects), not 229 from 12 projects. Each bug also has to be checked, because a task whose developer test doesn't fail on buggy and pass on fixed measures the environment, not the tests.

Published per-bug results we could reuse as a baseline were searched for first. None exist for test generation on BugsInPy:

| Source | What it has | Use here |
|--------|-------------|----------|
| [LLM vs. Human Unit Tests](https://arxiv.org/abs/2606.08588) | 20 of 29 BugsInPy bugs detected; totals only, no bug ids; the model saw the fix diff | Not comparable |
| [RTED](https://arxiv.org/abs/2507.02318) ([code](https://github.com/chenyangyc/RTED)) | 69 type errors from BugsInPy and TypeBugs; repo holds inputs, not per-bug outcomes | None |
| [Tests4Py](https://github.com/smythi93/Tests4Py) | 73 BugsInPy bugs as a system-test benchmark; no generator results | None |
| TestGenEval, SWT-bench, TDD-Bench | Built on SWE-bench repositories: no overlap with BugsInPy | None |
| [EvalAndMitigate](https://github.com/drixs2050/EvalAndMitigate) (arXiv 2607.22883) | Defects4J (Java) | None |
| [Reproducing and Improving BugsInPy](https://github.com/reproducing-research-projects/BugsInPy) (Aguilar et al., SCAM 2023) | Reproduced 477 of 501 bugs, per-bug pass/fail CSV | Cross-check of our environment, below |

## Decision

### 1. Check every bug, fix the bench where it was at fault

`qasight test-bench check bugsinpy --split all --all -j 4 --prune-images` ran every bug in the cloud container (Docker through a mirror, 4 at a time). Each failure was compared with Aguilar et al.'s CSV. Where they reproduced a bug we didn't, the cause was found and fixed in the bench, not forced per bug:

| Fault | Fix |
|-------|-----|
| pytest older than 3.3 reads `-o` as taking many values, so `-o addopts=` swallowed the test ids after it (httpie) | One token: `--override-ini=addopts=` |
| BugsInPy's freeze misses packages that `setup.py develop` would pull (cookiecutter needs `future`) | The project's `install_requires`, read from `setup.py egg_info` without building it |
| Test-only packages aren't in the freeze (pytest-mock, python_toolbox) | Read from the project's test requirement files, `tox.ini` `deps` and declared test extras; lint and release tools skipped |
| Installing those could downgrade a pin that works (keras wants keras_applications 1.0.4; TensorFlow 1.15 needs the frozen 1.0.8) | Everything added goes in under a constraints file from `pip freeze`: no pinned version changes; a clash is skipped |
| Yanked releases (keras pins `numpy==1.19.0rc2`, luigi pins `mysql-connector-python==8.0.20`) | The pin pip names is set aside and the rest install in one call; the set-aside pin falls back to its release, then the newest patch of its series |
| One dead pin sent every line through its own pip call, and the project was rebuilt up to 3 times (pandas' C build takes minutes) | One pip call per round, the shared pip cache can be mounted, and the project is built once |
| pip's whole error (30 KB for one yanked pin) was cut before the pin's name | Read in full from `docker exec`, not from the error text |
| Source-only releases that no longer build (spacy's `preshed`) and Cython 3 | `--prefer-binary`; Cython and importlib_metadata capped below the major release after BugsInPy (`cython<3`, `importlib-metadata<5`, since spacy reads the old dict-like `entry_points()`) |
| Old C code built with `-Werror` stops on warnings gcc 12 added (every pandas bug) | `CFLAGS` carries `-Wno-error=<name>` for those warnings; a specific flag wins over a later `-Werror` |
| Test requirement files pulled pytest plugins written for a newer pytest (pandas got pytest-xdist 3.6 under pytest 5.4) | `pip check` after install: a plugin needing another pytest is reinstalled under fresh constraints, and missing pytest-family dependencies are added; whole dev requirement files are no longer read |
| pytest-cov too old for scrapy's pytest | `-p no:pytest_cov` on every run, and pytest-cov never installed (coverage is measured separately) |
| thefuck reads its shell from the parent process, and `python` had none in `docker exec` | The wrapper starts python through `sh` |
| `tornado.test.web_test` and unittest helpers (`_get_spiderargs`) didn't map to pytest ids | Module part found by file or by test-module name; only `test*` methods are kept |
| BugsInPy's patch doesn't fit its own fixed commit (pandas-17, scrapy-33) | The buggy commit's file is used for the buggy side |
| A failed check gave no reason | `check` records why: gold fails on fixed, passes on buggy, or what stopped the tests |

### 2. Split only checked bugs, stratified, with a reserve

`bench/splits/bugsinpy.json` is redrawn with `split bugsinpy --freeze --stratified` from the checked list (`bench/splits/bugsinpy-checked.json`, shipped in the package and merged under each machine's own checks):

- **Unseen projects** (held out whole): black, cookiecutter, httpie, scrapy, the projects already on the held-out side. They show whether a change generalises to code the tuning never saw.
- **Unseen bugs**: every other project gives 30% of its checked bugs to the held-out side, drawn with a seed per project, so no project is only in tune and adding a project doesn't reshuffle the others.
- **Cap of 20 per project.** pandas has a third of BugsInPy; uncapped it would be a third of the held-out score. What the cap cuts goes to a **reserve** that nothing runs on: a fresh held-out set for when the looks at this one run out (3 per score version).
- **Pinned tune**: tqdm-1..6 and thefuck-1..6 were tuned on, so they stay in tune.
- Reports can show the two tiers apart with `Split.tier()` (`unseen-project`, `unseen-bug`).

## Results

| Project | Bugs | Verified | Not reproduced | Aguilar et al. |
|---|---:|---:|---:|---:|
| ansible | 18 | 17 | 1 | 18 |
| black | 23 | 22 | 1 | 22 |
| cookiecutter | 4 | 3 | 1 | 4 |
| fastapi | 16 | 16 | 0 | 16 |
| httpie | 5 | 4 | 1 | 5 |
| keras | 44 | 43 | 1 | 40 |
| luigi | 33 | 33 | 0 | 27 |
| matplotlib | 30 | 28 | 2 | 26 |
| pandas | 169 | 162 | 7 | 165 |
| PySnooper | 3 | 1 | 2 | 1 |
| sanic | 5 | 3 | 2 | 5 |
| scrapy | 40 | 35 | 5 | 38 |
| spacy | 10 | 10 | 0 | 9 |
| thefuck | 32 | 32 | 0 | 32 |
| tornado | 16 | 16 | 0 | 16 |
| tqdm | 9 | 9 | 0 | 9 |
| youtube-dl | 43 | 43 | 0 | 43 |
| **Total** | **500** | **477** | **23** | **476** |

477 of 500 verified. Aguilar et al.'s CSVs also have 477 bugs that pass on fixed and fail on buggy, but not the same ones: we verify 15 they don't (6 luigi, 3 keras, 3 matplotlib), and they have 15 we don't (most are marked "yes" below).

Bugs we couldn't reproduce, and why (left out of every split, never forced):

| Bug | Why | Aguilar et al. reproduced it |
|-----|-----|------------------------------|
| ansible-16 | no test passed all runs on the fixed code | yes |
| black-21 | gold test passes on the buggy code too | no |
| cookiecutter-1 | gold test passes on the buggy code too | yes |
| httpie-4 | no test passed all runs on the fixed code | yes |
| keras-15 | gold test passes on the buggy code too | no |
| matplotlib-8 | no test passed all runs on the fixed code | yes |
| matplotlib-18 | no test passed all runs on the fixed code | no |
| pandas-5 | gold test fails on the fixed code: `test_ops_not_as_index[ngroup]` and similar cases (every listed case must pass on fixed) | yes |
| pandas-14 | gold test fails on the fixed code: `TestTimedeltaArraylikeAddSubOps::test_td64arr_add_offset_index[names0-DataFrame]` and similar cases (every listed case must pass on fixed) | yes |
| pandas-15 | gold test passes on the buggy code too | no |
| pandas-93 | gold test passes on the buggy code too | no |
| pandas-113 | gold test passes on the buggy code too | yes |
| pandas-120 | gold test fails on the fixed code: `test_series_groupby_on_2_categoricals_unobserved[ngroup-False]` and similar cases (every listed case must pass on fixed) | yes |
| pandas-149 | no test passed all runs on the fixed code | no |
| PySnooper-1 | gold test passes on the buggy code too | no |
| PySnooper-2 | no test passed all runs on the fixed code | no |
| sanic-2 | gold test passes on the buggy code too | yes |
| sanic-4 | requests-async 0.5.0, which it pins, was removed from PyPI | yes |
| scrapy-1 | no test passed all runs on the fixed code | yes |
| scrapy-7 | gold test passes on the buggy code too | yes |
| scrapy-11 | gold test passes on the buggy code too | no |
| scrapy-26 | gold test is in a package `__init__.py`, which pytest 5.4 cannot select by id | yes |
| scrapy-36 | no test passed all runs on the fixed code | yes |

The frozen split (`bench/splits/bugsinpy.json`, digest `818b51018e1d`): **288 tune, 160 held out, 29 in the reserve**, 23 left out (not reproduced, or not checked). Held out whole: black, cookiecutter, httpie, scrapy. Every other project with at least two checked bugs is split 30/70 (capped at 20 held out); PySnooper's one checked bug is in tune. Only pandas hits the cap: 113 tune, 20 held out, and the other 29 of its 30% in the reserve. Held out per project: scrapy 35, black 22, pandas 20, keras 13, youtube-dl 13, luigi 10, thefuck 10, matplotlib 8, and 5 or fewer for the rest.

### Cost of an AI engine run

From the first comparison (12 tune bugs, API-equivalent prices on the plan login), scaled to the 477 checked bugs:

| Engine | Per bug | Whole checked set (477) | Held-out look (160) | Tune (288) |
|---|---:|---:|---:|---:|
| Claude Code, Haiku | $0.027 | $13 | $4 | $8 |
| Claude Code, Sonnet | $0.225 | $107 | $36 | $65 |
| qasight review level, Haiku | $0.107 | $51 | $17 | $31 |
| qasight bug-hunt, Haiku + Sonnet | $0.835 | $398 | $134 | $240 |

Time matters as much as money: the qasight review level took about 12 minutes a bug, so the whole set would take about 95 hours on one machine. AI runs on this set are Taltal's call (plan limits); model-free engines (Pynguin, Hypothesis) can run in the cloud.

## Consequences

- **black is no longer pristine.** It had held-out looks on 2026-12-06 (Claude Code Sonnet with and without the probe). It stays held out, but the untouched number is the rest of the held-out set and the reserve.
- The old split (whole projects, 157 tune / 72 held out of the 229 default bugs) is replaced; its looks log stays, and looks keep counting per score version.
- Running the check again needs Docker; in the cloud container Docker Hub rate-limits pulls, so dockerd uses `mirror.gcr.io` and `QASIGHT_BENCH_DOCKER_ARGS` passes `--network host`, the proxy and its CA bundle. With 4 CPUs, `check -j 4 --prune-images` does about 3 light bugs a minute; a pandas bug takes about 5 minutes (its C build).
- Bugs that fail stay failed with their reason in the checked list; none is forced or patched by hand. Of the ones Aguilar et al. reproduced and we didn't, the causes are: a fix that also changed test data (ansible-16), a locale the buggy code only fails under (cookiecutter-1), a gold test pytest 5.4 can't select (scrapy-26), a release removed from PyPI (sanic-4), lint plugins in scrapy's conftest (scrapy-1, scrapy-36), and a stricter rule: every bug-revealing case BugsInPy lists must pass on the fixed code, where a few parametrised pandas cases fail in today's environment (pandas-5, -14, -120).
- Environment images built before this change don't get the new dependency handling until they are rebuilt (`docker rmi qasight-bench/bugsinpy:<task>`).
