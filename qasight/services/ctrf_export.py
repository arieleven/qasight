"""One recorded run as a CTRF report (https://ctrf.io), for tools that read CTRF.

``qasight export ctrf`` writes it. The tests come from the run's ``test_result`` rows
(:mod:`qasight.history.cases`), with each failure's whole message and trace read from
the run's snapshot when it is still there. Statuses map back the way
:mod:`qasight.reporting.ctrf_import` reads them (``broken`` becomes ``failed``, since
CTRF has no "broken"; ``rawStatus`` keeps the original).
"""

from __future__ import annotations

from typing import Any

from qasight.history.views import CompletedRunView
from qasight.security.redaction import redact_text

_STATUS = {"passed": "passed", "failed": "failed", "broken": "failed", "skipped": "skipped"}


def run_to_ctrf(run: CompletedRunView) -> dict[str, Any]:
    from qasight.history.cases import cases_for_run
    from qasight.services.failure_lookup import _result_json

    start = int((run.created_at or 0) * 1000)
    tests: list[dict[str, Any]] = []
    counts = {"passed": 0, "failed": 0, "skipped": 0, "pending": 0, "other": 0}
    frameworks: set[str] = set()
    for key, case in sorted(cases_for_run(run).items(), key=lambda kv: str(kv[1].get("name"))):
        raw = str(case.get("status") or "unknown")
        status = _STATUS.get(raw, "other")
        counts[status] += 1
        if case.get("framework"):
            frameworks.add(str(case["framework"]))
        test: dict[str, Any] = {
            "name": str(case.get("name") or key),
            "status": status,
            "duration": int(case.get("duration_ms") or 0),
            "rawStatus": raw,
        }
        if case.get("group"):
            test["suite"] = str(case["group"])
        if case.get("full_name"):
            test["extra"] = {"fullName": str(case["full_name"]), "key": key}
        if case.get("retried"):
            test["flaky"] = status == "passed"
        tags = [
            str(lab.get("value"))
            for lab in case.get("labels") or ()
            if isinstance(lab, dict) and lab.get("name") == "tag"
        ]
        if tags:
            test["tags"] = tags
        if status == "failed":
            details = (_result_json(run, key) or {}).get("statusDetails") or {}
            test["message"] = redact_text(str(details.get("message") or case.get("message") or ""))
            if details.get("trace"):
                test["trace"] = redact_text(str(details["trace"]))
        tests.append(test)
    duration = int(run.wall_duration_ms or 0)
    environment: dict[str, Any] = {
        k: v
        for k, v in (
            ("branchName", run.branch),
            ("commit", run.commit),
            ("repositoryName", run.repository),
            ("testEnvironment", run.environment),
        )
        if v
    }
    return {
        "reportFormat": "CTRF",
        "specVersion": "0.0.0",
        "results": {
            "tool": {"name": ", ".join(sorted(frameworks)) or "qasight"},
            "summary": {
                "tests": len(tests),
                **counts,
                "start": start,
                "stop": start + duration,
            },
            "tests": tests,
            **({"environment": environment} if environment else {}),
            "extra": {"generatedBy": "qasight", "runId": run.run_id, "cycle": run.cycle},
        },
    }
