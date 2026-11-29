"""``qasight mcp``: a Model Context Protocol server over the run history.

Coding agents (Claude Code, Claude Desktop, Cursor, ...) start it over stdio and ask
what failed, what's flaky and what changed, instead of scraping logs. Every tool is a
thin wrapper over a service the CLI and the API already use (run failures, flaky
detection, test history, Compare, project health, triage), so there is one read path.

The tool functions live on :class:`HistoryTools` and return plain JSON-able dicts with
capped sizes: lists of failures carry each failure's first line, its failure-group id
and, for the first few distinct causes, a rule-based brief
(:mod:`qasight.services.failure_brief`); lists stop at :data:`MAX_ITEMS`. The full
story is one call away, brief first and raw on demand: ``get_failure`` (one failure's
brief, ``raw=true`` for the whole message, trace and logs), ``get_failure_group`` (every
test that failed the same way, across runs), ``search_log`` and ``log_range``
(:mod:`qasight.services.failure_lookup`). They need no MCP SDK; only
:func:`build_server` imports it (the ``mcp`` extra), so ``import qasight`` never does.

Write tools (``mark_failure_cause``) are registered only with ``allow_writes``.
"""

from __future__ import annotations

import functools
import importlib
import logging
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    from qasight.config.schema import QuarantineRule
    from qasight.history.views import CompletedRunView

SERVER_NAME = "qasight"
# Longest list any tool returns (tests, runs, changes, history points).
MAX_ITEMS = 50
MAX_RUNS = 100
MAX_WINDOW = 100
# Failure messages: first line only, at most this many characters.
MAX_MESSAGE = 300
# Briefs sent inline with a list of failures: one per distinct cause, this many, this long.
INLINE_BRIEFS = 3
INLINE_BRIEF_CHARS = 1_500
_FAILED = frozenset({"failed", "broken"})

READ_TOOLS = (
    "list_cycles",
    "list_runs",
    "get_run",
    "failing_tests",
    "flaky_tests",
    "test_history",
    "compare_runs",
    "project_health",
    "get_failure",
    "get_failure_group",
    "search_log",
    "log_range",
    "hardware_health",
    "test_matrix",
    "perf_regressions",
)
WRITE_TOOLS = ("mark_failure_cause",)


class ToolInputError(ValueError):
    """A bad argument or an unknown run, cycle or test; the agent sees the message."""


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, tz=UTC).isoformat(timespec="seconds") if ts else None


def _short(message: str | None) -> str:
    first = (message or "").strip().splitlines()[0] if (message or "").strip() else ""
    return first if len(first) <= MAX_MESSAGE else first[: MAX_MESSAGE - 1] + "…"


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, int(value)))


def _outcome(run: CompletedRunView) -> str:
    """``passed`` / ``failed`` the way the run list and project health judge a run."""
    status = getattr(run.status, "value", run.status)
    if status in ("PENDING", "RUNNING"):
        return "running"
    return "failed" if run.returncode != 0 or status == "FAILED" else "passed"


def _run_summary(run: CompletedRunView) -> dict[str, Any]:
    return {
        "run_id": run.run_id,
        "cycle": run.cycle,
        "outcome": _outcome(run),
        "exit_code": run.returncode,
        "created_at": _iso(run.created_at),
        "duration_s": round(run.wall_duration_ms / 1000.0, 2),
        "branch": run.branch,
        "commit": run.commit,
        "tests": run.total_tests,
        "passed": run.passed,
        "failed": run.failed,
        "broken": run.broken,
        "skipped": run.skipped,
    }


def _where(raw: str | None) -> dict[str, tuple[str, ...]]:
    """A tool's ``where`` argument ("hardware=gen4;node=node-07") as a filter."""
    from qasight.services.dimensions import InvalidWhere, parse_where_query

    try:
        return parse_where_query(raw)
    except InvalidWhere as exc:
        raise ToolInputError(f"where: {exc}") from exc


class HistoryTools:
    """The MCP tools, callable directly (tests) or through :func:`build_server`.

    ``quarantine`` maps a cycle to its ``quarantine:`` rules from the config, so
    ``flaky_tests`` can say which flaky tests are already quarantined.
    """

    def __init__(self, quarantine: dict[str, tuple[QuarantineRule, ...]] | None = None) -> None:
        self._quarantine = quarantine or {}

    # -- helpers ---------------------------------------------------------------

    @staticmethod
    def _require_run(run_id: str) -> CompletedRunView:
        from qasight.history.read_model import get_run

        cleaned = str(run_id or "").strip()
        if not cleaned:
            raise ToolInputError("run_id is required (see list_runs)")
        run = get_run(run_id=cleaned)
        if run is None:
            raise ToolInputError(f"no run {cleaned!r} in the run history (see list_runs)")
        return run

    @staticmethod
    def _latest(cycle: str) -> CompletedRunView:
        from qasight.history.read_model import latest_run_per_cycle

        name = str(cycle or "").strip()
        latest = latest_run_per_cycle()
        if name not in latest:
            known = ", ".join(sorted(latest)[:20]) or "none recorded yet"
            raise ToolInputError(f"no recorded run of cycle {name!r}; cycles: {known}")
        return latest[name]

    @staticmethod
    def _failures(run: CompletedRunView, limit: int = MAX_ITEMS) -> dict[str, Any]:
        from qasight.history.cases import cases_for_run
        from qasight.services.failure_brief import group_id
        from qasight.services.failure_lookup import brief_for
        from qasight.services.run_failures import load_run_failures

        result = load_run_failures(run.run_id)
        if result is None:  # deleted between the lookup and now
            raise ToolInputError(f"no run {run.run_id!r} in the run history")
        tests = [
            {
                "name": t.name,
                "full_name": t.full_name,
                "group": t.group,
                "stage": t.stage,
                "status": t.status,
                "message": _short(t.message),
                "group_id": group_id(t.message),
                "new": t.new,
                "failing_runs": t.failing_runs,
                "failing_since_run_id": t.failing_since_run_id,
                "flaky": t.flaky,
                "cause": t.triage.cause if t.triage else None,
                "cause_note": t.triage.note if t.triage else None,
            }
            for t in result.tests[:limit]
        ]
        # A brief for the first failure of each of the first few causes: the agent often
        # needs nothing more, and get_failure has the rest.
        briefs: list[dict[str, Any]] = []
        seen: set[str] = set()
        cases = cases_for_run(run) if result.tests else {}
        for t in result.tests:
            gid = group_id(t.message) or t.key
            if gid in seen or len(briefs) >= INLINE_BRIEFS:
                continue
            seen.add(gid)
            case = cases.get(t.key)
            if case is None:
                continue
            try:
                brief = brief_for(run, t.key, case, max_chars=INLINE_BRIEF_CHARS)
            except Exception:  # noqa: BLE001 - a missing brief must never hide the list
                logger.debug("no failure brief for %s", t.key, exc_info=True)
                continue
            briefs.append({"test": t.full_name or t.name, "group_id": gid, "brief": brief.render()})
        return {
            "failing": len(result.tests),
            "new_failures": result.new_failures,
            "baseline_run_id": result.baseline_run_id,
            "baseline_branch": result.baseline_branch,
            "tests": tests,
            "truncated": len(result.tests) > limit,
            "same_cause_groups": [
                {"message": _short(g.message), "count": g.count, "group_id": group_id(g.message)}
                for g in result.groups[:MAX_ITEMS]
            ],
            "briefs": briefs,
            "rerun_commands": list(result.rerun_commands),
        }

    # -- read tools ------------------------------------------------------------

    def list_cycles(self) -> dict[str, Any]:
        """Every cycle with a recorded run, newest first, with its latest run's outcome and counts."""
        from qasight.history.read_model import latest_run_per_cycle

        cycles = [_run_summary(run) for run in latest_run_per_cycle().values()]
        recorded = {c["cycle"] for c in cycles}
        never_run = sorted(set(self._quarantine) - recorded)
        return {"cycles": cycles[:MAX_RUNS], "configured_never_run": never_run[:MAX_RUNS]}

    def list_runs(
        self, cycle: str | None = None, limit: int = 20, where: str | None = None
    ) -> dict[str, Any]:
        """Recent runs, newest first, optionally of one cycle (limit 1-100).

        `where` keeps runs that ran on matching hardware, or have a test that did:
        "hardware=gen4;node=node-07" (commas for any of several values, * globs).
        """
        from qasight.history.read_model import list_recent_runs
        from qasight.services.dimensions import run_matches

        limit = _clamp(limit, 1, MAX_RUNS)
        name = (cycle or "").strip()
        filters = _where(where)
        runs = list_recent_runs(limit=500 if (name or filters) else limit)
        if name:
            runs = [r for r in runs if r.cycle == name]
        if filters:
            runs = [r for r in runs if run_matches(r, filters)]
        return {
            "cycle": name or None,
            "where": where or None,
            "runs": [_run_summary(r) for r in runs[:limit]],
        }

    def hardware_health(
        self,
        by: str | None = None,
        cycle: str | None = None,
        window: int = 50,
        where: str | None = None,
    ) -> dict[str, Any]:
        """Pass rate, failures and flaky tests per value of `by` (hardware, node, site, protocol...).

        Values that fail shared tests far more than the others are marked suspect, and
        tests that fail only on one value are listed apart (hardware-specific, not flaky).
        `by` defaults to hardware, else the first machine-like key; `cycle` to every cycle.
        """
        from qasight.services.hardware_health import hardware_report

        report = hardware_report(
            key=by,
            cycle=(cycle or "").strip() or None,
            window=_clamp(window, 1, 500),
            where=_where(where),
        )
        return {
            "by": report.key,
            "keys": list(report.keys),
            "cycle": report.cycle,
            "where": report.where or None,
            "runs_analyzed": report.runs_analyzed,
            "untagged_results": report.untagged,
            "values": [
                {
                    "value": v.value,
                    "pass_rate": v.pass_rate,
                    "passed": v.passed,
                    "failed": v.failed,
                    "flaky": v.flaky,
                    "runs": v.runs,
                    "tests": v.tests,
                    "suspect": v.suspect,
                    "suspect_reason": v.suspect_reason,
                    "failing_tests": list(v.failing_tests),
                }
                for v in report.values[:MAX_ITEMS]
            ],
            "fails_only_on_one": [
                {
                    "test": o.name,
                    "cycle": o.cycle,
                    "value": o.value,
                    "failed_there": f"{o.failed_here}/{o.ran_here}",
                    "passed_elsewhere": f"{o.passed_elsewhere}/{o.ran_elsewhere}",
                    "message": _short(o.message),
                }
                for o in report.only_here[:MAX_ITEMS]
            ],
        }

    def test_matrix(
        self,
        rows: str = "release",
        cols: str = "hardware",
        cycle: str | None = None,
        expect: str | None = None,
        where: str | None = None,
    ) -> dict[str, Any]:
        """Pass rate per `rows` x `cols` (release, branch, commit, cycle or any environment key).

        Each cell is the latest run of each cycle in it: "passed", "failed" or "missing".
        `expect` lists column values every row must have ("gen3,gen4,gen5").
        """
        from qasight.services.matrix import build_matrix

        report = build_matrix(
            rows=rows,
            cols=cols,
            cycle=(cycle or "").strip() or None,
            where=_where(where),
            expect=[expect] if expect else (),
        )
        return {
            "rows_by": report.rows_by,
            "cols_by": report.cols_by,
            "rows": list(report.rows),
            "cols": list(report.cols),
            "missing": report.missing,
            "failing": report.failing,
            "keys": list(report.keys),
            "cells": [
                {
                    "row": c.row,
                    "col": c.col,
                    "state": c.state,
                    "pass_rate": c.pass_rate,
                    "failed": c.failed,
                    "run_ids": list(c.run_ids),
                }
                for c in report.cells
            ],
        }

    def perf_regressions(
        self,
        cycle: str,
        run_id: str | None = None,
        threshold_pct: float = 10.0,
        where: str | None = None,
    ) -> dict[str, Any]:
        """Performance numbers (metric.* test properties, fio jobs) that got worse or better.

        Each number is compared with earlier releases on the same hardware and environment;
        it counts when it moved more than `threshold_pct` and more than the usual spread.
        """
        from qasight.services.perf_metrics import perf_report

        name = str(cycle or "").strip()
        if not name:
            raise ToolInputError("cycle is required (see list_cycles)")
        report = perf_report(
            cycle=name,
            run_id=run_id or None,
            threshold_pct=max(0.0, float(threshold_pct)),
            where=_where(where),
        )
        moved = [i for i in report.items if i.verdict not in ("ok", "new")]
        return {
            "cycle": report.cycle,
            "release": report.release,
            "numbers": len(report.items),
            "regressions": report.regressions,
            "improvements": report.improvements,
            "items": [
                {
                    "test": i.name,
                    "metric": i.metric,
                    "unit": i.unit,
                    "environment": i.environment,
                    "value": i.value,
                    "baseline": i.baseline,
                    "change_pct": i.change_pct,
                    "verdict": i.verdict,
                }
                for i in moved[:MAX_ITEMS]
            ],
        }

    def get_run(self, run_id: str) -> dict[str, Any]:
        """One run: outcome, counts, stages, and its failing tests (new breakages first) with rerun commands."""
        run = self._require_run(run_id)
        stages = [
            {
                "name": s.get("name"),
                "framework": s.get("framework"),
                "returncode": s.get("returncode"),
                "duration_s": s.get("duration_s"),
                "quarantined": list(s.get("quarantined") or [])[:MAX_ITEMS],
            }
            for s in run.stage_health[:MAX_ITEMS]
        ]
        return {
            **_run_summary(run),
            "base_branch": run.base_branch,
            "repository": run.repository,
            "stages": stages,
            "failures": self._failures(run),
        }

    def failing_tests(self, cycle: str) -> dict[str, Any]:
        """The failing tests of a cycle's latest run: message, since when, flaky or new, cause, rerun command."""
        run = self._latest(cycle)
        return {"run": _run_summary(run), **self._failures(run)}

    def flaky_tests(self, cycle: str, window: int = 20, where: str | None = None) -> dict[str, Any]:
        """Flaky tests in the cycle's last `window` runs (2-100), each with why; broken tests listed apart.

        Flaky: passed on a retry, passed and failed on one commit, or flipped twice on one branch.
        Broken: failed each of its last 3 runs (a real failure, not flakiness).
        `where` keeps results from matching hardware only: "hardware=gen4;node=node-07".
        """
        from qasight.engine.quarantine import matching_rule
        from qasight.services.flaky_service import find_flaky_tests

        name = str(cycle or "").strip()
        if not name:
            raise ToolInputError("cycle is required (see list_cycles)")
        report = find_flaky_tests(
            cycle=name, window=_clamp(window, 2, MAX_WINDOW), where=_where(where)
        )
        rules = self._quarantine.get(name, ())
        flaky = [
            {
                "name": t.name,
                "full_name": t.full_name,
                "group": t.group,
                "runs": t.runs,
                "passed": t.passed,
                "failed": t.failed,
                "flips": t.flips,
                "flip_rate": round(t.flip_rate, 3),
                "last_status": t.last_status,
                "history": "".join(
                    "P" if s == "passed" else "F" if s in _FAILED else "." for s in t.history
                ),
                "quarantined": bool(rules)
                and matching_rule(rules, name=t.name, full_name=t.full_name) is not None,
                "reasons": list(t.reasons),
                "category": t.category,
                "category_evidence": t.category_evidence,
            }
            for t in report.flaky[:MAX_ITEMS]
        ]
        broken = [
            {
                "name": b.name,
                "full_name": b.full_name,
                "group": b.group,
                "failing_runs": b.failing_runs,
                "message": _short(b.message),
            }
            for b in report.broken[:MAX_ITEMS]
        ]
        return {
            "cycle": report.cycle,
            "window": report.window,
            "runs_analyzed": report.runs_analyzed,
            "tests_analyzed": report.tests_analyzed,
            "flaky_count": len(report.flaky),
            "flaky": flaky,
            "broken": broken,
            "history_legend": "oldest to newest; P passed, F failed, . skipped or unknown",
        }

    def test_history(self, cycle: str, test: str) -> dict[str, Any]:
        """One test's outcome, duration and message in each of the cycle's last 20 runs, newest first.

        `test` is the test's name, full name or key; a partial name works when it matches one test.
        """
        from qasight.services.test_history import list_cycle_tests, load_test_history

        name, needle = str(cycle or "").strip(), str(test or "").strip()
        if not name or not needle:
            raise ToolInputError("cycle and test are required")
        tests = list_cycle_tests(name, query=needle).tests
        exact = [t for t in tests if needle in (t.key, t.name, t.full_name)]
        matches = exact or list(tests)
        if not matches:
            raise ToolInputError(f"no test matching {needle!r} in cycle {name!r}'s recent runs")
        if len(matches) > 1:
            return {
                "cycle": name,
                "ambiguous": True,
                "candidates": [
                    {"name": t.name, "full_name": t.full_name, "key": t.key}
                    for t in matches[:MAX_ITEMS]
                ],
            }
        history = load_test_history(name, matches[0].key)
        if history is None:
            raise ToolInputError(f"no history for {needle!r} in cycle {name!r}")
        s = history.summary
        return {
            "cycle": name,
            "test": {
                "name": s.name,
                "full_name": s.full_name,
                "key": s.key,
                "group": s.group,
                "stage": s.stage,
                "runs": s.runs,
                "passed": s.passed,
                "failed": s.failed,
                "last_status": s.last_status,
                "flaky": s.flaky,
                "median_duration_ms": s.median_duration_ms,
                "slowdown_ms": s.slowdown_ms,
            },
            "points": [
                {
                    "run_id": p.run_id,
                    "created_at": _iso(p.created_at),
                    "status": p.status,
                    "duration_ms": p.duration_ms,
                    "branch": p.branch,
                    "message": _short(p.message),
                }
                for p in history.points[:MAX_ITEMS]
            ],
        }

    def compare_runs(self, baseline_id: str, current_id: str) -> dict[str, Any]:
        """What changed from `baseline_id` to `current_id`: count and timing deltas, then per-test regressions, fixes, added and removed tests."""
        import tempfile
        from pathlib import Path

        from qasight.services.delta_service import (
            DeltaComparisonError,
            DeltaComparisonService,
        )
        from qasight.services.run_snapshot_diff import diff_run_snapshots

        baseline = self._require_run(baseline_id)
        current = self._require_run(current_id)
        try:
            delta = DeltaComparisonService().compare_runs(
                current_run_id=current.run_id, baseline_run_id=baseline.run_id
            )
        except DeltaComparisonError as exc:
            raise ToolInputError(str(exc)) from exc
        with tempfile.TemporaryDirectory(prefix="testo-mcp-diff-") as td:
            snapshot_changes = diff_run_snapshots(baseline=baseline, current=current, tmp=Path(td))
        order = {"regression": 0, "fix": 1, "status_change": 2, "added": 3, "removed": 4}
        snapshot_changes.sort(key=lambda c: (order.get(c.kind, 9), c.name))
        changes = [
            {
                "name": c.name,
                "group": c.group,
                "kind": c.kind,
                "baseline_status": c.baseline_status,
                "current_status": c.current_status,
                "duration_delta_ms": c.duration_delta_ms,
            }
            for c in snapshot_changes
        ]
        if not changes:
            # No per-test report files kept (``run -- <command>``, ``--no-report-db``):
            # the run history's own per-test rows still say what changed.
            from qasight.services.run_news import case_changes

            changes = case_changes(baseline, current)
        counts: dict[str, int] = {}
        for c in changes:
            kind = str(c["kind"])
            counts[kind] = counts.get(kind, 0) + 1
        return {
            "baseline": _run_summary(baseline),
            "current": _run_summary(current),
            "highlights": list(delta.highlights),
            "metrics": [
                {
                    "metric": m.metric_key,
                    "baseline": m.baseline_value,
                    "current": m.current_value,
                    "delta": m.absolute_delta,
                    "classification": m.classification,
                }
                for m in delta.metrics
            ],
            "test_changes": counts,
            "changes": changes[:MAX_ITEMS],
            "truncated": len(changes) > MAX_ITEMS,
        }

    def project_health(self, cycle: str | None = None) -> dict[str, Any]:
        """The project's health score (0-100, graded A-F), its signals, per-cycle health and top findings."""
        from qasight.services.project_health import project_health

        health = project_health(cycle=(cycle or "").strip() or None)
        data = asdict(health)
        data["latest_run_at"] = _iso(health.latest_run_at)
        data["by_cycle"] = [
            {**c, "created_at": _iso(c["created_at"])} for c in data["by_cycle"][:MAX_RUNS]
        ]
        return data

    def get_failure(self, run_id: str, test: str, raw: bool = False) -> dict[str, Any]:
        """One failing test's brief: the error, its frames (library frames folded), the source at the raise and the log's head, first error and tail.

        `test` is the test's name, full name or key (a unique part works). With `raw`,
        also the whole message, trace and the logs' tails. Ask for raw only when the
        brief isn't enough.
        """
        from qasight.services.failure_lookup import FailureLookupError, get_failure

        try:
            return get_failure(str(run_id or "").strip(), test, raw=bool(raw))
        except FailureLookupError as exc:
            raise ToolInputError(str(exc)) from exc

    def get_failure_group(
        self, group_id: str, cycle: str | None = None, runs: int = 20
    ) -> dict[str, Any]:
        """Every failing test whose first error line matches `group_id` (from failing_tests or get_failure), across the last `runs` runs (1-100), optionally of one cycle."""
        from qasight.services.failure_lookup import FailureLookupError, failure_group

        try:
            return failure_group(group_id, cycle=(cycle or "").strip() or None, runs=runs)
        except FailureLookupError as exc:
            raise ToolInputError(str(exc)) from exc

    def search_log(
        self,
        run_id: str,
        pattern: str,
        test: str | None = None,
        log: str | None = None,
        context: int = 2,
    ) -> dict[str, Any]:
        """Lines matching `pattern` (a case-insensitive regular expression) in a run's logs, with `context` lines around each (0-10).

        With `test`, that test's captured output and its stage's log come first; `log`
        picks one log by name (the result lists them).
        """
        from qasight.services.failure_lookup import FailureLookupError, search_log

        try:
            return search_log(
                str(run_id or "").strip(),
                pattern,
                test=(test or "").strip() or None,
                log=(log or "").strip() or None,
                context=context,
            )
        except FailureLookupError as exc:
            raise ToolInputError(str(exc)) from exc

    def log_range(
        self,
        run_id: str,
        start: int = 1,
        end: int | None = None,
        test: str | None = None,
        log: str | None = None,
    ) -> dict[str, Any]:
        """Lines `start` to `end` (1-based, inclusive; negative counts from the end, so -50 is the last 50) of one of a run's logs, at most 400."""
        from qasight.services.failure_lookup import FailureLookupError, log_range

        try:
            return log_range(
                str(run_id or "").strip(),
                start,
                end,
                test=(test or "").strip() or None,
                log=(log or "").strip() or None,
            )
        except FailureLookupError as exc:
            raise ToolInputError(str(exc)) from exc

    # -- write tools -----------------------------------------------------------

    def mark_failure_cause(
        self, cycle: str, message: str, cause: str, note: str = ""
    ) -> dict[str, Any]:
        """Record why failures with this message happen in a cycle; later failures like it inherit the cause.

        `cause` is one of product_bug, test_bug, environment, flaky, other. Numbers, ids and
        quoted values in `message` are ignored when matching.
        """
        from qasight.services.triage import CAUSES, TriageError, TriageStore

        if cause not in CAUSES:
            raise ToolInputError(f"cause must be one of {', '.join(CAUSES)}")
        try:
            marked = TriageStore().mark(
                cycle=str(cycle or "").strip(),
                message=str(message or ""),
                cause=cause,
                note=note,
                marked_by="mcp",
            )
        except TriageError as exc:
            raise ToolInputError(str(exc)) from exc
        return {
            "cycle": marked.cycle,
            "cause": marked.cause,
            "cause_label": CAUSES[marked.cause],
            "note": marked.note,
            "signature": marked.signature,
            "marked_at": marked.marked_at.isoformat(timespec="seconds"),
        }


def quarantine_rules(config: Any) -> dict[str, tuple[QuarantineRule, ...]]:
    """``cycle -> quarantine rules`` from a loaded config (every configured cycle is a key)."""
    if config is None:
        return {}
    return {name: tuple(plan.quarantine) for name, plan in config.cycles.items()}


def build_server(tools: HistoryTools, *, allow_writes: bool = False) -> Any:
    """An MCP server with ``tools`` registered; needs the ``mcp`` extra.

    Works with the SDK's 2.x ``MCPServer`` and the 1.x ``FastMCP`` it was renamed from.
    """
    # By name, so type checking passes whichever major version is installed.
    try:  # mcp >= 2
        server_cls: Any = importlib.import_module("mcp.server.mcpserver").MCPServer
        tool_error: Any = importlib.import_module("mcp.server.mcpserver.exceptions").ToolError
    except ImportError:  # mcp 1.x
        server_cls = importlib.import_module("mcp.server.fastmcp").FastMCP
        tool_error = importlib.import_module("mcp.server.fastmcp.exceptions").ToolError
    from mcp.types import ToolAnnotations

    def tool(name: str) -> Callable[..., Any]:
        fn = getattr(tools, name)

        @functools.wraps(fn)
        def call(*args: Any, **kwargs: Any) -> Any:
            try:
                return fn(*args, **kwargs)
            except ToolInputError as exc:
                # The SDK's own error type: the agent reads the message, no traceback logged.
                raise tool_error(str(exc)) from exc

        return call

    server = server_cls(
        SERVER_NAME,
        instructions=(
            "This project's QASight test run history: cycles, runs, failing tests with "
            "rerun commands, flaky tests, one test's history, run comparisons and project "
            "health. Start with list_cycles or failing_tests; get_failure gives one "
            "failure's brief (raw=true for everything), get_failure_group the tests that "
            "failed the same way, search_log and log_range the logs. hardware_health, "
            "test_matrix and perf_regressions split results by hardware, node, site or "
            "protocol and find slower numbers."
            + (
                " mark_failure_cause records why a failure happens."
                if allow_writes
                else " Read-only."
            )
        ),
    )
    read_only = ToolAnnotations.model_validate(
        {"readOnlyHint": True, "idempotentHint": True, "openWorldHint": False}
    )
    for name in READ_TOOLS:
        server.add_tool(tool(name), name=name, annotations=read_only)
    if allow_writes:
        writes = ToolAnnotations.model_validate(
            {"readOnlyHint": False, "destructiveHint": False, "idempotentHint": True}
        )
        for name in WRITE_TOOLS:
            server.add_tool(tool(name), name=name, annotations=writes)
    return server
