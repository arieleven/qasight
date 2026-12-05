---
type: spec
status: current
created: 2026-12-05
updated: 2026-12-05
---

# Test-Writing Engines - 2026-12-05

Builds on [Outside Benchmarks for Test Writing](Outside%20Benchmarks%20for%20Test%20Writing%20-%202026-12-05.md) and [Test-Writing Pipeline and Quality Curve](Test-Writing%20Pipeline%20and%20Quality%20Curve%20-%202026-12-04.md).

## Context

Free tools already write strong tests. Plain Claude Code with Opus 5.5 scores 87.8% on SWT-bench Verified, CoverUp (Apache-2.0) is the open coverage-guided writer that later papers compare against, and Pynguin writes tests with no model at all. Testuary (arXiv 2610.14808) reports near-total coverage on TestGenEval but released no code. Building our own writer first and calling it the product would compete with tools users already have for free. Code quality solved the same problem by running existing scanners (Bandit, Semgrep, CodeQL and others) as optional engines and scoring their output one way.

## Decision

- `qasight/services/test_writing/engines.py` lists the engines: `claude-code` (default, the user's Claude Code login, no key), `qasight` (our staged pipeline, one engine among the others), `coverup` (only with its own `ANTHROPIC_API_KEY` or `OPENAI_API_KEY`) and `pynguin`. Each entry carries what it needs and its license.
- `qasight write-tests --engine` picks one. A pipeline-only option (`--quality`, `--steps`, `--drafts`, `--rounds`) implies `qasight`, so existing commands keep their meaning. `QASIGHT_WRITE_TESTS_ENGINE` sets the default.
- The Claude Code engine runs `claude --print` with only file tools and `python -m pytest` allowed, no MCP servers and no saved session, and writes one test file. It never edits source.
- Every engine's output gets the same score: `--assess`, `score_version`, and the `written` fingerprints that `qasight test-bench kept` reads. `qasight test-bench run --solver` takes every engine, so they are compared on the same frozen BugsInPy split with the same Defects4J protocol, mutmut and coverage.
- Third-party tools never run on the Claude plan login through an API-shaped wrapper; CoverUp needs a key of its own.
- From Testuary, only the step no engine provides is copied: `--drafts N` asks the write step for several drafts and merges them without a model (`merge.py`: imports once, first helper of a name, every test, clashes renamed `_d<N>`).
- Other engines' runs are recorded but kept off the level curve, which only describes the pipeline's levels.

## Consequences

- `qasight write-tests FILE` with no options now runs the Claude Code agent instead of the pipeline. Set `QASIGHT_WRITE_TESTS_ENGINE=qasight` or pass `--quality` to keep the pipeline.
- The headline comparison is engines on the held-out split; our pipeline earns a place only where it beats plain Claude Code there. Gaps found that way are what QASight builds next.
- A new engine is an `Engine` entry, a function returning `EngineRun`, and a branch in `_run_engine` and `bench/solve.py`.

## First run (2026-12-05, tune split, 12 BugsInPy bugs from tqdm and thefuck)

- Developers' tests: 12 of 12 detected (the ceiling).
- Claude Code + Haiku: 5 of 12 (95% interval 19 to 68%) at 95.6% line and 89.9% branch coverage, overall 80, $0.32. High coverage and a good internal score still missed 7 real bugs, which is why detection is the headline.
- The run exposed bench gaps fixed in the same day: the macOS temp-folder symlink, `check` picking held-out bugs, no mutation score before Python 3.10 (now mutmut 2), coverage 5 flags, no coverage for node-id tests, and labels without the model.

## Next

- Run the engines on the checked BugsInPy tune bugs (on the Mac, after asking: model runs share the plan's usage limit).
- A Settings → Test writing engine picker, like Code quality's tool toggles.
- More engines worth adding once they run without a paid key: open SWT-bench agents (ReProAgent and others).
