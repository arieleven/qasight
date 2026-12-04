"""The test-writing pipeline: run the chosen steps, count tokens, score the tests.

One :class:`Pipeline` writes one test file for one Python file. Each step that
changes the file is followed (when ``run_repair`` is on) by a run of the tests
and a repair round, so a step never leaves broken tests for the next one.

Quality is the same yardstick at every point, whatever steps ran: the share
of *held-out* planted bugs (see :mod:`.mutation`) that the related existing
tests plus the new file catch, counting only tests that pass on the current
code. The baseline point (0 tokens) is the existing tests alone. A run is
scored at the end of each level it reaches, so a ``max`` run gives the
``write``, ``review`` and ``bug-hunt`` points of the cost and quality curve.
"""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from qasight.services.ai.provider_base import AiGenerationRequest, AiProvider, AiProviderError

from . import checks, prompts
from .context import (
    Context,
    Target,
    default_out_path,
    extract_code,
    fenced,
    find_related_tests,
    load_target,
    pick_examples,
    public_names,
)
from .levels import LEVEL_ENDS
from .mutation import (
    DEFAULT_MAX_MUTANTS,
    Mutant,
    make_mutants,
    mutant_diff,
    planted,
    restore_leftover,
)
from .runner import PASSING, Runner, RunResult

MAX_OUTPUT_TOKENS = 16_000
REPAIR_ROUNDS = 2
MAX_PROMPT_SURVIVORS = 12
MAX_PROMPT_MISSING = 40


class PipelineError(RuntimeError):
    """The pipeline can't start (target, output file) or the model gave nothing usable."""


@dataclass
class Usage:
    input: int = 0
    output: int = 0
    cache_read: int = 0
    cost_usd: float | None = None
    calls: int = 0

    @property
    def total(self) -> int:
        return self.input + self.output

    def add(self, other: Usage) -> None:
        self.input += other.input
        self.output += other.output
        self.cache_read += other.cache_read
        self.calls += other.calls
        if other.cost_usd is not None:
            self.cost_usd = (self.cost_usd or 0.0) + other.cost_usd

    def to_dict(self) -> dict[str, Any]:
        return {
            "input": self.input,
            "output": self.output,
            "cache_read": self.cache_read,
            "total": self.total,
        }


@dataclass
class Score:
    quality: float | None
    caught: int
    mutants: int
    tests: int
    passing: int


@dataclass
class Point:
    after: str  # "baseline" or a step id
    level: str | None
    tokens: int
    quality: float | None
    cost_usd: float | None = None
    caught: int | None = None


@dataclass
class StepRun:
    id: str
    calls: int = 0
    tokens: int = 0
    seconds: float = 0.0
    note: str = ""


@dataclass
class Options:
    target: str
    root: Path
    level: str
    steps: tuple[str, ...]
    spec_text: str | None = None
    out: str | None = None
    force: bool = False
    max_mutants: int = DEFAULT_MAX_MUTANTS
    park_doubts: bool = False
    measure_steps: bool = False
    tests: tuple[str, ...] = ()
    # Ask the model, once at the end, which uncaught held-out bugs change nothing.
    judge: bool = True


@dataclass
class Result:
    id: str
    created_at: str
    target: str
    out: str
    level: str
    steps: list[str]
    provider: str
    model: str
    reviewer_model: str | None
    usage: Usage
    quality: float | None
    baseline: float | None
    points: list[Point]
    score: dict[str, Any]
    doubts: list[dict[str, str]]
    steps_run: list[StepRun]
    duration_s: float
    error: str | None = None
    notes: list[str] = field(default_factory=list)
    equivalent: list[dict[str, Any]] = field(default_factory=list)
    quality_raw: float | None = None
    judge_usage: Usage | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "created_at": self.created_at,
            "target": self.target,
            "out": self.out,
            "level": self.level,
            "steps": self.steps,
            "provider": self.provider,
            "model": self.model,
            "reviewer_model": self.reviewer_model,
            "tokens": self.usage.to_dict(),
            "cost_usd": None if self.usage.cost_usd is None else round(self.usage.cost_usd, 4),
            "calls": self.usage.calls,
            "quality": self.quality,
            "baseline": self.baseline,
            "points": [asdict(p) for p in self.points],
            "score": self.score,
            "doubts": self.doubts,
            "steps_run": [asdict(s) for s in self.steps_run],
            "duration_s": round(self.duration_s, 1),
            "source": "cli",
            "error": self.error,
            "notes": self.notes,
            "quality_raw": self.quality_raw,
            "equivalent": self.equivalent,
            "judge_tokens": self.judge_usage.to_dict() if self.judge_usage else None,
        }


def _usage(result: Any) -> Usage:
    return Usage(
        input=int(getattr(result, "usage_input_tokens", 0) or 0)
        + int(getattr(result, "usage_cache_write_tokens", 0) or 0),
        output=int(getattr(result, "usage_output_tokens", 0) or 0),
        cache_read=int(getattr(result, "usage_cache_read_tokens", 0) or 0),
        cost_usd=getattr(result, "cost_usd", None),
        calls=1,
    )


# Steps whose failure stops the run: without them there is no test file to improve.
REQUIRED_STEPS = frozenset({"spec", "write"})


def _pct(caught: int, total: int) -> float | None:
    return round(100.0 * caught / total, 1) if total else None


class Pipeline:
    def __init__(
        self,
        options: Options,
        *,
        writer: AiProvider,
        reviewer: AiProvider | None = None,
        runner: Runner,
        progress: Callable[[str], None] | None = None,
    ) -> None:
        self.options = options
        self.writer = writer
        self.reviewer = reviewer
        self.runner = runner
        self.progress = progress or (lambda _msg: None)
        self.usage = Usage()
        self.points: list[Point] = []
        self.steps_run: list[StepRun] = []
        self.notes: list[str] = []
        self.doubts: dict[str, str] = {}
        self.spec_list: str | None = None
        self.tests: str | None = None
        self._current: StepRun | None = None
        self._changed_since_score = True
        self._last_score: Score | None = None
        self.equivalent: dict[int, str] = {}
        self.judge_usage = Usage()

    # --- model calls -----------------------------------------------------

    def _ask(self, prompt: str, *, provider: AiProvider | None = None) -> str:
        result = (provider or self.writer).generate(
            AiGenerationRequest(prompt=prompt, max_output_tokens=MAX_OUTPUT_TOKENS, temperature=0.2)
        )
        usage = _usage(result)
        self.usage.add(usage)
        if self._current is not None:
            self._current.calls += 1
            self._current.tokens += usage.total
        return result.text

    def _ask_file(self, prompt: str) -> str | None:
        """Ask for a whole test file; save it when it parses, else keep the current one."""
        answer = self._ask(prompt)
        code = extract_code(answer)
        if code is None or checks.count_tests(code) == 0:
            self.notes.append(
                f"{self._step_id()}: the answer held no usable test file; kept the previous one"
            )
            return answer
        self._save(code)
        return answer

    def _note(self, text: str) -> None:
        if self._current is not None:
            self._current.note = text

    def _step_id(self) -> str:
        return self._current.id if self._current else "?"

    # --- files and runs --------------------------------------------------

    def _save(self, code: str) -> None:
        self.tests = code
        self.out.parent.mkdir(parents=True, exist_ok=True)
        self.out.write_text(code, encoding="utf-8")
        self._changed_since_score = True

    def _run_new(self) -> RunResult:
        return self.runner.run([self.out])

    def _failures(self, run: RunResult) -> list[tuple[str, str]]:
        if not run.reported:
            return [("<run>", run.output or "pytest did not report (crash or timeout)")]
        return [
            (o.name if not o.nodeid.startswith("<collect>") else "<import>", o.message)
            for o in run.failing()
        ]

    def _settle(self) -> None:
        """Run the new tests; repair the failing ones; anything left is a doubt."""
        if "run_repair" not in self.options.steps or self.tests is None:
            return
        for _ in range(REPAIR_ROUNDS):
            failures = [
                (name, msg)
                for name, msg in self._failures(self._run_new())
                if name not in self.doubts
            ]
            if not failures:
                return
            answer = self._ask(
                prompts.repair(self.ctx, self.out_rel, self.tests, failures, self.spec_list)
            )
            for match in fenced(answer, "json"):
                try:
                    listed = json.loads(match).get("doubts") or []
                except (ValueError, AttributeError):
                    continue
                for item in listed:
                    if isinstance(item, dict) and item.get("test"):
                        self.doubts[str(item["test"])] = str(item.get("reason") or "")[:300]
            code = extract_code(answer)
            if code is not None and checks.count_tests(code):
                self._save(code)
        for name, _msg in self._failures(self._run_new()):
            self.doubts.setdefault(
                name, "still fails after repair; the model couldn't tell test from code"
            )

    # --- scoring ---------------------------------------------------------

    def _suite(self) -> list[Path]:
        files = list(self.related)
        if self.tests is not None and self.out.is_file():
            files.append(self.out)
        return files

    def _kills(
        self,
        files: Sequence[Path],
        deselect: Sequence[str],
        mutants: Sequence[Mutant],
        budget_s: float,
    ) -> list[bool]:
        caught: list[bool] = []
        timeout = max(15.0, budget_s * 5)
        for mutant in mutants:
            with planted(self.target.path, mutant.source):
                run = self.runner.run(
                    files, deselect=deselect, first_failure=True, timeout_s=timeout
                )
            caught.append(run.any_failed)
        return caught

    def _healthy(self, files: Sequence[Path]) -> tuple[list[Path], list[str], RunResult | None]:
        """The files that import, and the tests to leave out (failing on current code)."""
        if not files:
            return [], [], None
        run = self.runner.run(files)
        broken = {o.nodeid.removeprefix("<collect> ") for o in run.collect_errors()}
        keep = [f for f in files if self._rel(f) not in broken]
        deselect = [
            o.nodeid
            for o in run.outcomes
            if o.status not in PASSING and not o.nodeid.startswith("<collect>")
        ]
        if broken and keep:
            run = self.runner.run(keep)
            deselect = [o.nodeid for o in run.outcomes if o.status not in PASSING]
        return keep, deselect, run

    def _rel(self, path: Path) -> str:
        return path.relative_to(self.target.root).as_posix()

    def score(self, mutants: Sequence[Mutant] | None = None) -> Score:
        mutants = self.held_out if mutants is None else mutants
        files, deselect, run = self._healthy(self._suite())
        passing = len(run.passing()) if run else 0
        tests = len([o for o in run.outcomes if not o.nodeid.startswith("<collect>")]) if run else 0
        if not files or passing == 0 or not mutants:
            return Score(
                _pct(0, len(mutants)) if mutants else None, 0, len(mutants), tests, passing
            )
        caught = sum(self._kills(files, deselect, mutants, run.duration_s if run else 5.0))
        return Score(_pct(caught, len(mutants)), caught, len(mutants), tests, passing)

    def survivors(
        self, mutants: Sequence[Mutant], files: Sequence[Path] | None = None
    ) -> list[Mutant]:
        files, deselect, run = self._healthy(list(files) if files is not None else self._suite())
        if not files or run is None or not run.passing():
            return list(mutants)
        kills = self._kills(files, deselect, mutants, run.duration_s)
        return [m for m, k in zip(mutants, kills, strict=True) if not k]

    def _checkpoint(self, after: str, level: str | None) -> None:
        if not self._changed_since_score and self.points:
            last = self.points[-1]
            self.points.append(
                Point(
                    after, level, self.usage.total, last.quality, self.usage.cost_usd, last.caught
                )
            )
            return
        self.progress(f"scoring after {after} ({len(self.held_out)} planted bugs)...")
        result = self.score()
        self.points.append(
            Point(
                after, level, self.usage.total, result.quality, self.usage.cost_usd, result.caught
            )
        )
        self._last_score = result
        self._changed_since_score = False

    # --- steps -----------------------------------------------------------

    def step_spec(self) -> None:
        self.spec_list = self._ask(
            prompts.spec(self.ctx, self.out_rel, self.options.spec_text)
        ).strip()

    def step_context(self) -> None:
        self.ctx.public_names = public_names(self.target.source)
        self._note(f"{len(self.related)} related test file(s)")

    def step_examples(self) -> None:
        self.ctx.examples = pick_examples(self.target, self.related, exclude=self.out)
        self._note(", ".join(path for path, _ in self.ctx.examples) or "none found")

    def step_write(self) -> None:
        use_examples = "examples" in self.options.steps
        self._ask_file(
            prompts.write(self.ctx, self.out_rel, self.spec_list, use_examples=use_examples)
        )
        if self.tests is None:
            raise PipelineError("the model did not answer with a test file")

    def step_run_repair(self) -> None:
        self._settle()

    def step_trust(self) -> None:
        problems = checks.find_problems(self.tests or "")
        if not problems:
            self._note("nothing found")
            return
        listed = [f"{p.test} (line {p.line}) {p.problem}" for p in problems]
        self._note(f"{len(problems)} found")
        self._ask_file(prompts.trust_fix(self.ctx, self.out_rel, self.tests or "", listed))
        self._settle()

    def step_self_review(self) -> None:
        self._ask_file(
            prompts.self_review(self.ctx, self.out_rel, self.tests or "", self.spec_list)
        )
        self._settle()

    def step_reviewer(self) -> None:
        critique = self._ask(
            prompts.reviewer(self.ctx, self.out_rel, self.tests or "", self.spec_list),
            provider=self.reviewer or self.writer,
        )
        self._ask_file(prompts.apply_review(self.ctx, self.out_rel, self.tests or "", critique))
        self._settle()

    def step_coverage(self) -> None:
        report = self.runner.coverage(self._suite(), self.target.path)
        if report is None:
            self._note("skipped: coverage is not installed for this Python")
            return
        lines = self.target.source.splitlines()
        missing = [
            f"line {n}: {lines[n - 1].strip()}" for n in report.missing_lines if 0 < n <= len(lines)
        ]
        missing += [f"branch line {a} -> {b}" for a, b in report.missing_branches][:10]
        self._note(f"{report.percent}% covered")
        if not missing:
            return
        self._ask_file(
            prompts.coverage(self.ctx, self.out_rel, self.tests or "", missing[:MAX_PROMPT_MISSING])
        )
        self._settle()

    def step_mutation(self) -> None:
        left = self.survivors(self.guide)
        self._note(f"{len(left)} of {len(self.guide)} guide bugs not caught")
        if not left:
            return
        listed = [mutant_diff(self.target.source, m) for m in left[:MAX_PROMPT_SURVIVORS]]
        self._ask_file(prompts.mutation(self.ctx, self.out_rel, self.tests or "", listed))
        self._settle()

    def step_attempts(self) -> None:
        left = self.survivors(self.guide)
        if not left:
            self._note("nothing left to catch")
            return
        use_examples = "examples" in self.options.steps
        merged = 0
        for attempt in (2, 3):
            alt = self.out.with_name(f"{self.out.stem}_alt{attempt}.py")
            self.runner.volatile.add(alt)
            prompt = prompts.write(
                self.ctx, self.out_rel, self.spec_list, use_examples=use_examples
            )
            code = extract_code(
                self._ask(
                    prompt
                    + f"\n\n(Attempt {attempt}: take a different angle from a first attempt.)"
                )
            )
            if code is None:
                continue
            try:
                alt.write_text(code, encoding="utf-8")
                left_alt = self.survivors(left, files=[alt])
                catches = [m for m in left if m not in left_alt]
            finally:
                alt.unlink(missing_ok=True)
            if not catches:
                continue
            listed = [mutant_diff(self.target.source, m) for m in catches[:MAX_PROMPT_SURVIVORS]]
            self._ask_file(prompts.merge(self.ctx, self.out_rel, self.tests or "", code, listed))
            self._settle()
            merged += len(catches)
            left = self.survivors(self.guide)
            if not left:
                break
        self._note(f"merged tests for {merged} more guide bug(s)")

    def step_second_round(self) -> None:
        self.step_reviewer()
        self.step_coverage()
        self.step_mutation()
        self._note("reviewer, coverage and planted bugs again")

    # --- equivalent planted bugs ------------------------------------------

    def judge_equivalents(self) -> None:
        """Ask which held-out bugs no test catches because they change nothing.

        Some planted changes keep the behaviour (``> 5`` to ``>= 5`` where both
        branches give the same result at 5), so no test can catch them and the
        score could never reach 100. Once the pipeline is done writing, the model
        sees only the held-out bugs that survived and names the ones that change no
        result, with the reason; those leave the score's denominator at every
        point. Nothing is written after this, so the held-out half stays unseen by
        the steps that write tests. The raw score is kept as ``quality_raw``.
        """
        last = self._last_score
        if last is None or last.quality is None or last.caught >= len(self.held_out):
            return
        alive = self.survivors(self.held_out)
        if not alive:
            return
        self.progress(f"checking {len(alive)} uncaught planted bug(s) for no-op changes...")
        before = Usage()
        before.add(self.usage)
        listed = [(m.index, mutant_diff(self.target.source, m)) for m in alive]
        try:
            answer = self._ask(
                prompts.equivalent(self.ctx, listed), provider=self.reviewer or self.writer
            )
        except Exception as exc:  # noqa: BLE001 - the raw score stands
            self.notes.append(f"no-op check skipped: {exc}")
            return
        finally:
            self.judge_usage = Usage(
                input=self.usage.input - before.input,
                output=self.usage.output - before.output,
                cache_read=self.usage.cache_read - before.cache_read,
                cost_usd=None
                if self.usage.cost_usd is None
                else self.usage.cost_usd - (before.cost_usd or 0.0),
                calls=self.usage.calls - before.calls,
            )
            # The check measures; it doesn't write tests, so its tokens stay off the curve.
            self.usage = before
        ids = {m.index for m in alive}
        for match in fenced(answer, "json"):
            try:
                listed_json = json.loads(match).get("equivalent") or []
            except (ValueError, AttributeError):
                continue
            for item in listed_json:
                if not isinstance(item, dict):
                    continue
                try:
                    index = int(item.get("id", ""))
                except (TypeError, ValueError):
                    continue
                if index in ids and item.get("reason"):
                    self.equivalent[index] = str(item["reason"])
        if not self.equivalent:
            return
        total = len(self.held_out) - len(self.equivalent)
        for point in self.points:
            if point.caught is not None:
                point.quality = _pct(point.caught, total)
        self._last_score = Score(
            _pct(last.caught, total), last.caught, total, last.tests, last.passing
        )

    # --- the run ---------------------------------------------------------

    def _prepare(self) -> None:
        opts = self.options
        self.target: Target = load_target(opts.root, opts.target)
        if restore_leftover(self.target.path):
            self.notes.append(f"restored {self.target.rel} from a run that was stopped mid-way")
        if opts.out:
            given = Path(opts.out)
            self.out = (given if given.is_absolute() else self.target.root / given).resolve()
        else:
            self.out = default_out_path(self.target)
        if self.out.exists() and not opts.force:
            raise PipelineError(
                f"{self._rel(self.out)} already exists; pass --force to replace it or --out"
            )
        self.out_rel = self._rel(self.out)
        self.runner.volatile.update({self.target.path, self.out})
        if opts.tests:
            self.related = [(self.target.root / t).resolve() for t in opts.tests]
        else:
            self.related = find_related_tests(self.target, exclude=self.out)
        self.ctx = Context(target=self.target)
        mutants = make_mutants(
            self.target.source, max_mutants=opts.max_mutants, salt=self.target.rel
        )
        self.held_out = [m for m in mutants if m.held_out]
        self.guide = [m for m in mutants if not m.held_out]
        if opts.spec_text and "spec" not in opts.steps:
            self.spec_list = opts.spec_text

    def run(self) -> Result:
        started = time.monotonic()
        run_id = f"tw_{uuid.uuid4().hex[:12]}"
        created = datetime.now(tz=UTC).isoformat(timespec="seconds")
        self._prepare()
        error: str | None = None
        self.progress(
            f"{self.target.rel}: {len(self.related)} related test file(s), "
            f"{len(self.held_out) + len(self.guide)} planted bugs ({len(self.held_out)} kept for the score)"
        )
        self._checkpoint("baseline", None)
        self.baseline = self.points[0].quality
        try:
            for step in self.options.steps:
                self._current = StepRun(step)
                self.steps_run.append(self._current)
                step_started = time.monotonic()
                self.progress(f"{step}...")
                try:
                    getattr(self, f"step_{step}")()
                except AiProviderError as exc:
                    # A step that adds to a working file can fail alone (a timeout, a refused
                    # answer): keep the file and go on. Without a file there is nothing to add to.
                    if step in REQUIRED_STEPS or self.tests is None:
                        raise
                    self._current.note = f"skipped: {exc}"
                    self.notes.append(f"{step} skipped: {str(exc)[:200]}")
                    self.progress(f"{step} skipped: {exc}")
                self._current.seconds = round(time.monotonic() - step_started, 1)
                self.progress(
                    f"{step}: {self._current.calls} call(s), {self._current.tokens:,} tokens"
                )
                self._current = None
                level = LEVEL_ENDS.get(step) if self.options.level != "custom" else None
                if level or self.options.measure_steps:
                    self._checkpoint(step, level)
        except Exception as exc:  # noqa: BLE001 - reported with the partial result
            error = f"{type(exc).__name__}: {exc}"
            if self._current is not None:
                self._current.note = f"stopped: {exc}"
                self._current = None
        if self.tests is not None and (
            not self.points or self.points[-1].after != self.options.steps[-1]
        ):
            self._checkpoint(self.options.steps[-1] if error is None else "stopped", None)
        raw = self.points[-1].quality if len(self.points) > 1 else None
        if self.options.judge and error is None and self.tests is not None:
            self.judge_equivalents()
        final = self._final(error)
        return Result(
            id=run_id,
            created_at=created,
            target=self.target.rel,
            out=self.out_rel,
            level=self.options.level,
            steps=list(self.options.steps),
            provider=str(getattr(self.writer, "provider_name", "")),
            model=str(getattr(self.writer, "model", "") or "default"),
            reviewer_model=str(getattr(self.reviewer, "model", "") or "default")
            if self.reviewer
            else None,
            usage=self.usage,
            quality=self.points[-1].quality if len(self.points) > 1 else None,
            baseline=self.points[0].quality if self.points else self.baseline,
            points=self.points,
            score=final["score"],
            doubts=final["doubts"],
            steps_run=self.steps_run,
            duration_s=time.monotonic() - started,
            error=error,
            notes=self.notes,
            equivalent=[
                {"change": mutant_diff(self.target.source, m), "reason": self.equivalent[m.index]}
                for m in self.held_out
                if m.index in self.equivalent
            ],
            quality_raw=raw,
            judge_usage=self.judge_usage if self.judge_usage.calls else None,
        )

    def _final(self, error: str | None) -> dict[str, Any]:
        doubts: dict[str, str] = {}
        coverage_pct: float | None = None
        passing = 0
        if self.tests is not None and self.out.is_file():
            run = self._run_new()
            passing = len(run.passing())
            for name, _msg in self._failures(run):
                doubts[name] = self.doubts.get(name) or "fails on the current code"
            for doubt in checks.doubts(self.tests):
                doubts.setdefault(doubt.test, doubt.reason)
            if self.options.park_doubts and doubts:
                self._save(checks.park(self.tests, doubts))
            report = self.runner.coverage(self._suite(), self.target.path)
            coverage_pct = report.percent if report else None
        last = self._last_score
        return {
            "score": {
                "mutants": len(self.held_out) - len(self.equivalent),
                "equivalent": len(self.equivalent),
                "caught": last.caught if last else 0,
                "coverage_pct": coverage_pct,
                "tests": checks.count_tests(self.tests or ""),
                "passing": passing,
                "doubts": len(doubts),
            },
            "doubts": [{"test": name, "reason": reason} for name, reason in doubts.items()],
        }
