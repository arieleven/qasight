---
type: spec
status: current
created: 2026-12-05
updated: 2026-12-05
---

# Mixed Models and Raise the Bar - 2026-12-05

Builds on [Test-Writing Pipeline and Quality Curve](Test-Writing%20Pipeline%20and%20Quality%20Curve%20-%202026-12-04.md).

## Context

The first real runs (2026-12-04) put all three Claude models at the same quality on an 80-line pricing module (93.1), with Haiku at 0.08 USD and Opus at 4.97 USD for the full pipeline. The probe found Haiku with the test rules catching every planted bug, like Sonnet, at about 1/8 of the cost. Two questions followed: why pay for a strong model on every step if the cheap one writes as well, and why stop below 100 instead of making the bar harder once it is reached. The chart also hid the gap: on a tokens axis the three models sit close together, while their price differs about 60 times.

## Decision

- **Mixed models.** `--model haiku+sonnet` means Haiku writes and Sonnet hunts. The hunter answers the steps that look for what the tests miss: the reviewer's critique, planted bugs, more attempts, raising the bar and the no-op check (`HUNT_STEPS` in `pipeline.py`). The writer answers the spec, the writing, repairs, the trust fixes, self-review, coverage and applying the review. The record's `model` is the pair's label (`haiku+sonnet`), so a mix is its own curve and can be saved as the default on the curve like a single model. Tokens and API-price cost are kept per model (`by_model`).
- **New level `raise-bar`**, after `bug-hunt` and still a prefix of the one step order, adds the step `raise_bar`: a loop of at most `--rounds` (default 4) rounds. Each round adds tests for the guide planted bugs still caught by nothing. When none are left, or a round catches no more of them (those are likely changes that change nothing and are set aside), the bar rises to a harder set of planted bugs (`make_hard_mutants`: a boundary moved the other way, `min`/`max` and `floor`/`ceil` swapped, `round`/`abs`/`strip` dropped, `int` turned into `round`, `/` into `//`, `+=` into `-=`, `a or b` into `a`, a comprehension filter or an `if` branch switched off). When a round makes no progress at the harder bar, the hunter is asked once for tricky inputs (rounding halves, floats that can't be held exactly, empty, huge, negative, each threshold and its neighbours). The loop stops when nothing is left to catch or a round adds nothing.
- **The score stays the same yardstick.** `quality` still counts the held-out half of the first set, so every level and model is compared on the same bugs. The harder set has its own held-out half and gives `quality_hard`, so a file at 100 still shows how far the harder bar is. The no-op check judges both. Only guide halves are ever shown to a writing step.
- **Stop early.** `second_round` is skipped when no guide bug is left to catch (`--no-stop-early` runs it anyway); the planted-bug and attempts steps already skipped themselves.
- **Multi-file code.** Context packing adds the project modules the target imports (up to 4, 8,000 characters each), so tests of a module that leans on its siblings know what those return.
- **Best value, on the curve and in the CLI.** The curve response has `best`: the cheapest model and level within 0.5 of the top measured quality, and the dearest one there, by API-price cost when every such point reports one, else by tokens, with the ratio (`times`). `qasight write-tests --curve` prints it as one line.
- **UI.** Settings → Test writing puts cost on the x axis (log scale) whenever every level has a cost, with a Cost / Tokens switch; the best-value point gets a ring and a "best value" label, and a note above the chart names it against the dearest point at that quality, with "Pick it". The level tables show cost too.
- **Benchmark target.** `examples/write-tests-bench/` is a four-file shop package (money in cents with half-up and banker's rounding, quantity tiers and coupons, regional tax with a per-item clothing limit, a cart with shipping and a split), with docstrings that settle the edge cases, for runs on harder multi-file code.

## Consequences

- Hunting costs the strong model's price only on a few calls; the writer's many repair calls stay cheap. Whether the mix beats a single model depends on the code; the curve shows it per project.
- `raise-bar` scores the harder set at every checkpoint too, which roughly doubles scoring time (not tokens).
- The harder set is still small syntactic changes. Logic a planted change can't reach (a wrong formula from the start) is caught only by the spec and review steps and by the doubts.
- The demo shows a made-up mix curve with costs in the same ratios as the real runs.
