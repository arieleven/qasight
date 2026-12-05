---
type: spec
status: current
created: 2026-12-05
updated: 2026-12-05
---

# Overall Test Score - 2026-12-05

Builds on [Mixed Models and Raise the Bar](Mixed%20Models%20and%20Raise%20the%20Bar%20-%202026-12-05.md).

## Context

The quality score counts one thing: planted bugs caught. Once two models both catch every one, it can't tell their tests apart, so "best value" picks the cheaper one even when a senior engineer would prefer the other's tests: ones that survive a refactor, read well, stay independent and don't cement a real bug. Taltal asked (2026-12-05) what else makes a good test and chose to build all of it.

## Decision

`qasight/services/test_writing/assess.py` scores a written test file on eight parts, 0 to 100 each, and rolls them into `overall`, the weighted mean of the parts that could be measured (weights sum to 100). Nothing calls a model; everything runs tests or reads the test file.

| Part | Weight | What it measures |
|------|--------|------------------|
| `strength` | 30 | Held-out planted bugs caught, the first and the harder set together, so 100 on the easy set isn't the top |
| `unseen` | 15 | A third set of bug kinds no step plants or shows: swapped arguments, the wrong exception, `range` off by one, a lost `.get` default, comparison sides swapped |
| `refactor` | 15 | The new tests still pass when the code is reformatted, its functions reordered, its private names and private parameters renamed |
| `lock_in` | 10 | With `--fixed` (the code's correct version): a test fails on the real bug (100), misses it (25), or passes on the bug and fails on the fix (0) |
| `first` | 10 | FIRST: Fast (median test time, 10 ms to 1 s log scale), Independent (same results reversed and shuffled), Repeatable (same results twice more), Self-checking (every test asserts) |
| `code` | 10 | Test code: at most 4 asserts per test, no loops or ifs, no private names, no sleep, network or real clock, a name of 3+ words, real assertions (not only `is not None`), no tests that differ only in their values (should be one parametrized test) |
| `lean` | 5 | Share of the new tests that catch at least one planted bug of any set |
| `doubts` | 5 | With `--fixed`: share of the doubted tests that pass on the fixed code (real bugs) |

- **Where it runs.** At the end of each level of a `write-tests` run (`points[].overall`, `points[].components`) and once more at the end with the doubts known (`assessment` in the run record, before `--park-doubts` edits the file). `--no-assess` turns it off. `qasight write-tests --assess TESTS FILE [--fixed FIXED] [--tests ...]` scores any existing test file ([Command Reference](../CLI%20Commands/Command%20Reference.md#qasight-write-tests)).
- **The curve.** Level medians carry `overall` (only when every run at that level was assessed) and the median of each part; `score_parts` lists titles and weights. `best` ranks on `overall` when every point has one (`metric`), and adds `cheaper`: the best point at half the price or less, since the top is now usually a single point.
- **UI.** Settings → Test writing gets an Overall score / Bugs caught switch (overall by default when measured), and a "What the score is made of" card with one bar per part for the picked model and level.
- **Benchmark.** `examples/write-tests-bench/` now carries three real bugs its docs contradict (`tax.py`, `money.py`, `cart.py`), with the correct versions in `fixed/`; `pricing.py` stays clean as a control.

## Consequences

- An assessment costs pytest runs, not tokens: every planted bug of the three sets once without stopping at the first failure, four rewrites, five FIRST runs. On the benchmark files that is about a minute per checkpoint.
- The weights are a judgement; the parts are reported apart so a reader can weigh them differently.
- Without `--fixed`, two parts are not measured and their weight goes to the rest.
- The code checks are counted, not judged. A model-judged readability score (by a different model from the writer) is left for later, shown beside the overall score rather than in it.
