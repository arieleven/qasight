"""One failure in full, on demand: the brief first, the raw message, trace and logs after.

What ``qasight runs failure`` / ``qasight runs log`` and the MCP tools ``get_failure``,
``get_failure_group``, ``search_log`` and ``log_range`` return. Lists stay short
(:mod:`qasight.services.run_failures` sends one line per failure); an agent that wants
the cause asks for one failure's :mod:`~qasight.services.failure_brief`, and for the
raw text only when the brief isn't enough: progressive disclosure.

Where the text comes from:

* message and trace: the test's Allure ``*-result.json`` in the run's snapshot (the
  ``test_result`` row only keeps the first 300 characters of the message);
* logs: the run's ``*.log`` files in its snapshot (each stage's ``run.log``), the test's
  own text attachments (captured stdout and stderr), and the ``log_tail`` stored on the
  run record when the files are gone.

Everything is redacted (:mod:`qasight.security.redaction`) before it leaves here, and
every size is capped.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from qasight import paths
from qasight.history.views import CompletedRunView
from qasight.security.redaction import redact_text
from qasight.services.failure_brief import (
    DEFAULT_BRIEF_CHARS,
    FailureBrief,
    SourceReader,
    build_brief,
    group_id,
    strip_ansi,
)

_FAILED = frozenset({"failed", "broken"})
# The most raw text one call returns, per field.
MAX_RAW_CHARS = 100_000
# A log file bigger than this is read from its end only.
MAX_LOG_BYTES = 5_000_000
MAX_MATCHES = 50
MAX_RANGE_LINES = 400
MAX_GROUP_ITEMS = 50


class FailureLookupError(ValueError):
    """An unknown run or test, or a bad argument; the message says which."""


@dataclass(frozen=True)
class LogSource:
    name: str
    text: str


def _snapshot(run: CompletedRunView) -> Path | None:
    if not run.snapshot_dir:
        return None
    base = (paths.ORCHESTRATOR_ROOT / run.snapshot_dir).resolve()
    root = paths.ORCHESTRATOR_ROOT.resolve()
    if root not in base.parents or not base.is_dir():
        return None
    return base


def find_test(run: CompletedRunView, needle: str) -> tuple[str, dict[str, Any]]:
    """``(key, case)`` of the test ``needle`` names in ``run``: key, name, full name or a unique part.

    Failing tests win a tie, so ``test_total`` finds the failing one of two.
    """
    from qasight.history.cases import cases_for_run

    text = str(needle or "").strip()
    if not text:
        raise FailureLookupError("test is required (its name, full name or key)")
    cases = cases_for_run(run)
    if not cases:
        raise FailureLookupError(f"run {run.run_id} has no per-test results")
    exact = [
        (k, c)
        for k, c in cases.items()
        if text in (k, str(c.get("name") or ""), str(c.get("full_name") or ""))
    ]
    matches = exact or [
        (k, c)
        for k, c in cases.items()
        if text.lower() in f"{k} {c.get('name') or ''} {c.get('full_name') or ''}".lower()
    ]
    failing = [(k, c) for k, c in matches if c.get("status") in _FAILED]
    matches = failing or matches
    if not matches:
        raise FailureLookupError(f"no test matching {text!r} in run {run.run_id}")
    if len(matches) > 1:
        names = ", ".join(str(c.get("full_name") or c.get("name") or k) for k, c in matches[:10])
        raise FailureLookupError(f"{len(matches)} tests match {text!r}: {names}")
    return matches[0]


def _result_json(run: CompletedRunView, key: str) -> dict[str, Any] | None:
    from qasight.reporting.allure_cases import case_key

    snapshot = _snapshot(run)
    if snapshot is None:
        return None
    for path in snapshot.rglob("*-result.json"):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and case_key(data)[:200] == key:
            data["_path"] = str(path)
            return data
    return None


def _read_tail(path: Path) -> str:
    try:
        size = path.stat().st_size
        with path.open("rb") as fh:
            if size > MAX_LOG_BYTES:
                fh.seek(size - MAX_LOG_BYTES)
            raw = fh.read()
    except OSError:
        return ""
    return raw.decode("utf-8", errors="replace")


def _text_attachments(result: dict[str, Any] | None) -> list[LogSource]:
    if not result or not result.get("_path"):
        return []
    folder = Path(str(result["_path"])).parent
    out: list[LogSource] = []

    def walk(node: dict[str, Any]) -> None:
        for att in node.get("attachments") or []:
            if not isinstance(att, dict):
                continue
            kind = str(att.get("type") or "")
            source = str(att.get("source") or "")
            if not source or not (kind.startswith("text/") or source.endswith((".txt", ".log"))):
                continue
            path = (folder / source).resolve()
            if folder.resolve() in path.parents and path.is_file():
                out.append(LogSource(f"attachment:{att.get('name') or source}", _read_tail(path)))
        for step in node.get("steps") or []:
            if isinstance(step, dict):
                walk(step)

    walk(result)
    return out


def logs_for(
    run: CompletedRunView, *, key: str | None = None, stage: str | None = None
) -> list[LogSource]:
    """The run's logs, redacted: the test's text attachments, then stage logs, then the stored tail.

    With ``stage``, that stage's ``run.log`` comes first.
    """
    from qasight.history.read_model import get_run_metadata

    out: list[LogSource] = []
    if key:
        out += _text_attachments(_result_json(run, key))
    snapshot = _snapshot(run)
    if snapshot is not None:
        files = sorted(p for p in snapshot.rglob("*.log") if p.is_file())
        if stage:
            files.sort(key=lambda p: stage not in p.parts)
        out += [LogSource(p.relative_to(snapshot).as_posix(), _read_tail(p)) for p in files]
    if not any(not s.name.startswith("attachment:") for s in out):
        meta = get_run_metadata(run_id=run.run_id) or {}
        for name in ("log_tail", "error_message"):
            text = meta.get(name)
            if isinstance(text, str) and text.strip():
                out.append(LogSource(f"run:{name}", text))
                break
    return [LogSource(s.name, redact_text(strip_ansi(s.text))) for s in out if s.text.strip()]


def _require_run(run_id: str) -> CompletedRunView:
    from qasight.history.read_model import get_run

    cleaned = str(run_id or "").strip()
    if not cleaned:
        raise FailureLookupError("run_id is required")
    run = get_run(run_id=cleaned)
    if run is None:
        raise FailureLookupError(f"no run {cleaned!r} in the run history")
    return run


def _source_reader(run: CompletedRunView) -> SourceReader | None:
    """A reader of the run's checkout for the brief, with failure_source's safety rules."""
    from qasight.services.failure_source import (
        SourceBudget,
        _inside,
        _read_text,
        checkout_of,
        is_secret_looking,
    )

    repo = checkout_of(run)
    if repo is None or not repo.is_dir():
        return None
    root = repo.resolve()
    budget = SourceBudget()

    def read(path: str) -> list[str] | None:
        found = _inside(root, path)
        if found is None or is_secret_looking(found[0]):
            return None
        lines = _read_text(found[1], budget)
        return [redact_text(ln) for ln in lines] if lines is not None else None

    return read


def _test_label(key: str, case: dict[str, Any]) -> str:
    return str(case.get("full_name") or case.get("name") or key)


def brief_for(
    run: CompletedRunView, key: str, case: dict[str, Any], *, max_chars: int = DEFAULT_BRIEF_CHARS
) -> FailureBrief:
    """The brief of test ``key`` in ``run``."""
    result = _result_json(run, key)
    details = (result or {}).get("statusDetails") or {}
    message = redact_text(str(details.get("message") or case.get("message") or ""))
    trace = redact_text(str(details.get("trace") or ""))
    stage = str(case.get("stage") or "")
    logs = logs_for(run, key=key, stage=stage or None)
    log = logs[0].text if logs else ""
    env = run.environment or ""
    context = {
        "run": run.run_id,
        "cycle": run.cycle or "",
        "stage": stage,
        "exit_code": str(run.returncode),
        "branch": run.branch or "",
        "commit": (run.commit or "")[:12],
        "env": env,
    }
    label = _test_label(key, case)
    return build_brief(
        test=label,
        status=str(case.get("status") or ""),
        message=message,
        trace=trace,
        log=log,
        context=context,
        raw={
            "mcp": f'get_failure(run_id="{run.run_id}", test="{label}", raw=true)',
            "cli": f'qasight runs failure "{label}" --run {run.run_id[:8]} --raw',
            "log": (f"log: {logs[0].name}" if logs else ""),
        },
        max_chars=max_chars,
        read_source=_source_reader(run),
    )


def get_failure(
    run_id: str, test: str, *, raw: bool = False, max_chars: int = DEFAULT_BRIEF_CHARS
) -> dict[str, Any]:
    """One failing test's brief; with ``raw``, also its whole message, trace and log sources."""
    run = _require_run(run_id)
    key, case = find_test(run, test)
    brief = brief_for(run, key, case, max_chars=max_chars)
    data: dict[str, Any] = {"key": key, "brief": brief.to_dict()}
    if raw:
        result = _result_json(run, key)
        details = (result or {}).get("statusDetails") or {}
        data["raw"] = {
            "message": redact_text(str(details.get("message") or case.get("message") or ""))[
                :MAX_RAW_CHARS
            ],
            "trace": redact_text(str(details.get("trace") or ""))[:MAX_RAW_CHARS],
            "logs": [
                {"name": s.name, "lines": s.text.count("\n") + 1, "tail": s.text[-MAX_RAW_CHARS:]}
                for s in logs_for(run, key=key, stage=str(case.get("stage") or "") or None)
            ],
        }
    return data


def failure_group(gid: str, *, cycle: str | None = None, runs: int = 20) -> dict[str, Any]:
    """Every failing test whose first error line has group id ``gid``, across recent runs."""
    from qasight.history.cases import cases_for_run
    from qasight.history.read_model import list_cycle_runs, list_recent_runs

    wanted = str(gid or "").strip()
    if not wanted:
        raise FailureLookupError("group_id is required (from failing_tests or get_failure)")
    runs = max(1, min(100, int(runs)))
    recent = list_cycle_runs(cycle, limit=runs) if cycle else list_recent_runs(limit=runs)
    items: list[dict[str, Any]] = []
    tests: set[str] = set()
    message = ""
    run_ids: set[str] = set()
    for run in recent:
        for key, case in cases_for_run(run).items():
            if case.get("status") not in _FAILED:
                continue
            if group_id(str(case.get("message") or "")) != wanted:
                continue
            message = message or str(case.get("message") or "")
            tests.add(key)
            run_ids.add(run.run_id)
            if len(items) < MAX_GROUP_ITEMS:
                items.append(
                    {
                        "run_id": run.run_id,
                        "cycle": run.cycle,
                        "branch": run.branch,
                        "created_at": run.created_at,
                        "test": _test_label(key, case),
                        "status": case.get("status"),
                    }
                )
    return {
        "group_id": wanted,
        "message": redact_text(message)[:500],
        "runs_searched": len(recent),
        "runs_with_it": len(run_ids),
        "tests": len(tests),
        "occurrences": items,
        "truncated": len(items) >= MAX_GROUP_ITEMS,
    }


def _logs_or_fail(run_id: str, test: str | None) -> tuple[CompletedRunView, list[LogSource]]:
    run = _require_run(run_id)
    key, stage = None, None
    if test:
        key, case = find_test(run, test)
        stage = str(case.get("stage") or "") or None
    logs = logs_for(run, key=key, stage=stage)
    if not logs:
        raise FailureLookupError(f"run {run.run_id} kept no logs")
    return run, logs


def _pick(logs: list[LogSource], name: str | None) -> LogSource:
    if not name:
        return logs[0]
    for s in logs:
        if s.name == name or s.name.endswith(name):
            return s
    raise FailureLookupError(f"no log {name!r}; logs: {', '.join(s.name for s in logs[:20])}")


def search_log(
    run_id: str,
    pattern: str,
    *,
    test: str | None = None,
    log: str | None = None,
    context: int = 2,
    max_matches: int = 20,
) -> dict[str, Any]:
    """Lines matching ``pattern`` (a regular expression, case-insensitive) in the run's logs."""
    text = str(pattern or "")
    if not text.strip():
        raise FailureLookupError("pattern is required")
    try:
        rx = re.compile(text, re.IGNORECASE)
    except re.error as exc:
        raise FailureLookupError(f"bad pattern: {exc}") from exc
    run, logs = _logs_or_fail(run_id, test)
    sources = [_pick(logs, log)] if log else logs
    context = max(0, min(10, int(context)))
    max_matches = max(1, min(MAX_MATCHES, int(max_matches)))
    matches: list[dict[str, Any]] = []
    total = 0
    for source in sources:
        lines = source.text.splitlines()
        for i, line in enumerate(lines):
            if not rx.search(line):
                continue
            total += 1
            if len(matches) >= max_matches:
                continue
            lo, hi = max(0, i - context), min(len(lines), i + context + 1)
            matches.append(
                {
                    "log": source.name,
                    "line": i + 1,
                    "text": line[:1000],
                    "context": [f"{n + 1}: {lines[n][:1000]}" for n in range(lo, hi)],
                }
            )
    return {
        "run_id": run.run_id,
        "logs": [s.name for s in logs],
        "matches": matches,
        "total_matches": total,
        "truncated": total > len(matches),
    }


def log_range(
    run_id: str,
    start: int = 1,
    end: int | None = None,
    *,
    test: str | None = None,
    log: str | None = None,
) -> dict[str, Any]:
    """Lines ``start`` to ``end`` (1-based, inclusive; negative counts from the end) of one log."""
    run, logs = _logs_or_fail(run_id, test)
    source = _pick(logs, log)
    lines = source.text.splitlines()
    n = len(lines)
    lo = int(start)
    lo = n + lo + 1 if lo < 0 else lo
    hi = int(end) if end is not None else lo + 99
    hi = n + hi + 1 if hi < 0 else hi
    lo, hi = max(1, lo), min(n, hi)
    if hi - lo + 1 > MAX_RANGE_LINES:
        hi = lo + MAX_RANGE_LINES - 1
    return {
        "run_id": run.run_id,
        "log": source.name,
        "logs": [s.name for s in logs],
        "total_lines": n,
        "start": lo,
        "end": hi,
        "lines": [f"{i}: {lines[i - 1][:2000]}" for i in range(lo, hi + 1)] if hi >= lo else [],
    }
