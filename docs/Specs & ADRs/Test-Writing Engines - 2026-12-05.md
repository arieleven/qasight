---
type: spec
status: current
created: 2026-12-05
updated: 2026-12-06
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

| Engine | Detected | mutmut 2 | Line / branch | Cost (API price) | Time |
|---|---|---|---|---|---|
| Developers' tests | 12/12 | 17.0 | 52.7 / 29.9 | 0 | 1 min |
| Claude Code + Haiku | 5/12 | 70.9 | 90.8 / 83.9 | $0.32 | 35 min |
| Claude Code + Sonnet | 7/12 | 78.7 | 95.5 / 92.1 | $2.70 | 42 min |
| QASight pipeline, Haiku, review | 6/12 | (1 task) | 92.5 / 87.2 | $1.28 | 2 h 20 |
| QASight pipeline, Haiku+Sonnet, bug-hunt | 7/12 | (3 tasks) | 97.0 / 92.8 | $10.02 | 2 h 46 |
| Pynguin | 1/12 | (not applicable on 3.7) | 58.5 / 39.5 | 0 | 28 min |

- High coverage and mutation scores did not predict catching real bugs: the developers' tests have the lowest of both and catch all 12. Detection stays the headline.
- No two AI engines differ significantly (McNemar p >= 0.5 with 12 tasks). Plain Claude Code + Sonnet ties the best pipeline level at about a quarter of the cost and time, so the pipeline has not yet earned its place over the default engine.
- The run exposed bench gaps fixed in the same day: the macOS temp-folder symlink, `check` picking held-out bugs, no mutation score before Python 3.10 (now mutmut 2), coverage 5 flags, no coverage for node-id tests, and labels without the model.

## Missed-bug study and the probe step (2026-12-06)

Of the 23 misses by AI engines on the 8 bugs some engine missed, 21 called the right function with ordinary inputs and 2 had weak assertions; none skipped the changed code, and none found the bug and dropped it. The triggers: one odd value (a `+` in a word, an apostrophe), two options together (`unit_scale` with `total=None`, a disabled bar on a generator), a near-miss negative for a matcher, a machine constant (`os.pathsep`) and `pytest.raises` without `match=`. The same model found tqdm-4 as a side finding elsewhere, so the skill is there but unreliable.

Close published work: arXiv 2606.08588 (BugsInPy tests with the bug diff given, so not comparable), arXiv 2607.22883 (buggy code misleads test writers; a spec-first prompt helps), arXiv 2607.10277 (oracles from requirements). None probes inputs this way.

`probe.py` builds the brief from the code with `ast` and no model: options and required inputs with odd values, pairs of options read together in one condition or expression first (then the rest, two options at a time; all-pairs rows that change many at once were rejected because one rejected value hides the pair), matched literals, machine constants, raised errors; ruff's PT011/PT012/PT017 (every exception type needs `match=`) flag weak raises. `--probe` adds it to any engine. It was shaped on the tune bugs only; the held-out `black` bugs decide whether it works.

## Engine picker (2026-12-06)

**Settings → Test writing** now opens with an **Engine** card: the four engines with what each needs, a quick "ready on this machine" check (`engines.readiness`: the Claude Code CLI on the path; `coverup` installed and its own key set; `pynguin` installed), and a **probe pass** switch. The pick is saved with the AI settings (`test_writing_engine`, `test_writing_probe`) that the CLI reads too, so the UI never holds a setting the CLI can't express. The card shows the matching `--engine ... --probe` line and the `qasight.yaml` block, and warns when the environment overrides the pick.

- Order for the engine: `--engine` > `QASIGHT_WRITE_TESTS_ENGINE` (or `settings: {write_tests: {engine}}` in `qasight.yaml`) > a pipeline-only option (`qasight`) > the UI pick > `claude-code`. A saved pick never overrides `--quality`, so existing pipeline commands keep their meaning.
- Order for the probe: `--probe` / `--no-probe` > `QASIGHT_WRITE_TESTS_PROBE` (or `settings: {write_tests: {probe}}`) > the UI switch > off. `qasight test-bench --probe` ignores the saved switch, so a benchmark is always explicit.
- `qasight write-tests --engines` prints the same list, choice and reason (JSON for agents); `GET`/`PUT /api/v1/ai/test-writing/engine` serve the UI (admin-only writes, like other AI settings). Both go through `engines.describe()`.

## Hypothesis engine and property pass (2026-12-06)

The missed-bug study's triggers (an odd value, two options at once) are what property-based testing searches for, and Hypothesis (MPL-2.0) is the free standard for it in Python, so it joins as an engine instead of QASight growing its own input generator.

- `hypothesis` engine, no model: `hypothesis.extra.ghostwriter.magic` on the target module (run with the project's Python, since it imports the code). Tests that fail on the current code are taken out and listed as `failing_on_current`: each crashed on some input, a bug or an input rejected by design. The ghostwriter's oracles are weak (no crash, round trips it spots), so this is the no-model property baseline, as Pynguin is the no-model search baseline.
- `claude-code --properties`: a further Claude Code pass adds property tests with real oracles (round trips, invariants, agreement with a simpler computation, metamorphic changes), strategies that reach odd values, and options drawn together, starting from the ghostwriter's skeleton. The model knows what should hold; Hypothesis finds the input that breaks it. Composes with `--probe` (label `+probe+properties`).
- Every `@given` test gets a pinned `settings` decorator (`derandomize=True`, `database=None`, no deadline), per test rather than a loaded profile so the project's other suites keep theirs. The same file then finds the same inputs on every run, which keeps the Defects4J protocol's five stability runs and the buggy/fixed comparison fair, and writes nothing to `.hypothesis/`.
- The benchmark installs `hypothesis[cli]` into a task's throwaway container when missing; `write-tests` never installs into a user's environment and says what to install instead. Code: `qasight/services/test_writing/properties.py`.
- Not added to the `qasight` pipeline: it hasn't beaten plain Claude Code yet (table above), so the new pass goes on the default engine first.

## Next

- Run the engines on the checked BugsInPy tune bugs (on the Mac, after asking: model runs share the plan's usage limit). Next comparison: `hypothesis` and `claude-code --properties` against plain Claude Code on the tune split.
- More engines worth adding once they run without a paid key: open SWT-bench agents (ReProAgent and others).
