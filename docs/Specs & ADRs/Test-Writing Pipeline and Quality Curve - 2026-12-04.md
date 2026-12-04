---
type: spec
status: current
created: 2026-12-04
updated: 2026-12-04
---

# Test-Writing Pipeline and Quality Curve - 2026-12-04

## Context

Agents now write most new tests, and a test written by reading the code asserts whatever the code does today, bugs included ([Agent Trust Checks](Agent%20Trust%20Checks%20-%202026-12-04.md)). A better prompt helps, and a pipeline of steps around the prompt helps more, but every step costs tokens and adds less than the one before. The person should see that trade and pick a point on it: cheap for every commit, more before a release. It must run without an API key, through the person's own Claude Code login, and lead with the CLI and JSON, since agents run it.

## Decision

`qasight write-tests FILE --quality write|review|bug-hunt` ([Command Reference](../CLI%20Commands/Command%20Reference.md#qasight-write-tests)) runs a fixed order of steps; each level is a prefix of it, named for what it adds (until 2026-12-04 they were `quick`, `balanced` and `max`, which still work):

| Level | Adds | Steps |
|-------|------|-------|
| write | write and fix | spec list, context packing, examples, write, run and repair, trust checks |
| review | a review and coverage | + self-review, reviewer model, coverage |
| bug-hunt | planted-bug passes | + planted bugs, more attempts, second round |

- **Human gate is the output, not a step.** A failing test that the repair step judges to show a code bug stays red and is listed under `doubts` (exit `1`). `--park-doubts` marks them `xfail(strict=True, reason="qasight-doubt: ...")` instead. Same rule as the `qasight-write-tests` skill: never hide a bug.
- **One yardstick for quality.** Quality is the share of planted bugs (AST mutants of the target: comparisons, arithmetic, `and`/`or`, constants, `return None`) caught by the related existing tests plus the new file, counting only tests that pass on the current code. The mutants are split in two halves by a hash: the planted-bug step sees only the guide half, the score counts only the held-out half, so the pipeline can't learn the score's answers. The 0-token point is the existing tests alone.
- **Changes that change nothing leave the score.** Some planted bugs keep the behaviour (`> 5` to `>= 5` where both branches give the same value at 5), so no test can catch them and the score could never reach 100. After the last step, one model call sees only the held-out bugs still uncaught and names those that change no result, with a reason; they leave the denominator of every point, the baseline too. Nothing is written after it, so the held-out half still never reaches a writing step. Its tokens are reported apart (`judge_tokens`), the raw score is kept (`quality_raw`), and `--no-judge` turns it off.
- **One curve per model.** `--model` picks the writer (`haiku`, `sonnet`, `opus` through Claude Code). The curve API returns one curve per model under `models`, the UI draws them in their own colours, and "make default" saves a model and level pair (`test_writing_model` next to `test_writing_level`), which the CLI uses when no `--model` is given.
- **Levels are prefixes, so one `bug-hunt` run gives the whole curve** for a file: it is scored at the end of each level (`--measure-steps`: after every step).
- **Tokens** are input plus cache writes plus output, over every model call; cache reads and the API-price cost (`cost_usd`, which Claude Code reports) are kept apart.
- **A failed step after the write is skipped, not fatal.** A timeout or a refused answer in a step that improves an existing file is noted and the run goes on; only `spec` and `write` stop it. Each model call may take up to 30 minutes (one Opus review took more than 10).
- **Model:** the provider from `qasight ai setup`, else the Claude Code CLI found on `PATH` (`claude -p` with no tools: QASight packs the context, writes the file and runs the tests itself). `--reviewer-model` gives the reviewer step a different model.
- **Records** go to the run history (table `test_writing_run`, migration `0010`). `GET /api/v1/ai/test-writing/curve` returns medians per level, every run's line and a fitted curve `q = 100 - (100 - baseline) * (1 + tokens / scale) ** -power`; `PUT /api/v1/ai/test-writing/level` (admin, like the other AI settings) saves the default level with the AI settings, where the CLI reads it. `--curve --import FILE.jsonl` loads records made elsewhere in the same shape, such as the prompt-optimizer probe's.
- **UI:** Settings → Test writing shows the curve (tokens on x, quality on y, dashed line at 100), the level points as buttons, what each level runs, and "make default". It is a settings tab, not a menu page: the focus rule puts it in the outer ring ([Focus Review](Focus%20Review%20-%202026-11-20.md)).

Code: `qasight/services/test_writing/` (`levels.py`, `context.py`, `prompts.py`, `runner.py`, `mutation.py`, `checks.py`, `pipeline.py`, `store.py`), `qasight/cli/commands/write_tests.py`, `qasight_api/routes/test_writing.py`, `frontend/src/features/settings/TestWritingPage.tsx`.

## Consequences

- Python and pytest only. Another language needs its own runner and mutant maker behind the same steps.
- A planted bug changes the target file in place while its tests run; the original is always written back, and a copy left by a killed process is restored on the next run. Byte code goes to a private `PYTHONPYCACHEPREFIX` and is dropped for rewritten files before each run, so a same-size change can't hide behind a stale `.pyc`.
- The quality score can't see a bug that is already in the code and locked in by a test: such a test passes and still catches mutants. The probe in the prompt-optimizer study measures that separately (a hidden bug and a clean twin per task); its records can be imported next to these.
- Scoring costs time, not tokens: one pytest run per held-out mutant per checkpoint.
- First real runs (Claude Code, Haiku 5.5, 2026-12-04). An 80-line pricing module: existing tests 9.7, quick 83.9 at 41k tokens, balanced 87.1 at 129k, max 87.1 at 254k (about 0.10 USD at API prices, 12 minutes), with five doubts, among them a real rounding bug for negative amounts. A 20-line file reached 100 after the write step, so balanced and max spent tokens for nothing. Stopping early when nothing is left to catch is the obvious next step.
- Three models on the same pricing module, with the no-op check (2026-12-04). Two of the four planted bugs that survived every level change no result and left the score; the other two differ only at float edge cases (`x // 10` against `int(x / 10)` at 39.99999999999999). Quality, tokens and API-price cost at quick / balanced / max: Haiku 93.1 at 47k / 93.1 at 128k / 93.1 at 230k (0.08 USD); Sonnet 89.7 at 25k / 93.1 at 69k / 93.1 at 152k (1.00 USD); Opus 93.1 at 26k / 93.1 at 41k / 93.1 at 354k (4.97 USD, 40 minutes). Opus refused the reviewer step twice (a false safeguard flag), which is why a failed step after the write is now skipped instead of stopping the run.
