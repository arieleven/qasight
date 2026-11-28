"""Convert CTRF (Common Test Report Format) JSON into Allure ``*-result.json`` dicts.

CTRF is an open JSON test-report format (https://ctrf.io) with reporters for Jest,
Playwright, Cypress, Vitest, pytest, Go, .NET (Microsoft Testing Platform) and more.
A report is ``{"reportFormat": "CTRF", "results": {"tool", "summary", "tests"}}``;
older reports have no ``reportFormat``, so a report is recognised by ``results.tool``
and a ``results.tests`` list.

Status mapping:

    passed           -> passed
    failed           -> failed
    skipped, pending -> skipped
    other            -> broken

``flaky: true`` (passed after retries) is kept, so flaky detection counts it as
"passed on retry". ``full_name`` is ``filePath › suite › name`` when those exist.
"""

from __future__ import annotations

from typing import Any

from qasight.reporting.imported_results import make_result

_STATUS = {
    "passed": "passed",
    "failed": "failed",
    "skipped": "skipped",
    "pending": "skipped",
    "other": "broken",
}


def is_ctrf_report(data: Any) -> bool:
    if not isinstance(data, dict):
        return False
    results = data.get("results")
    if not isinstance(results, dict) or not isinstance(results.get("tests"), list):
        return False
    return str(data.get("reportFormat") or "").upper() == "CTRF" or isinstance(
        results.get("tool"), dict
    )


def _ms(value: Any) -> int:
    try:
        return max(0, int(float(value or 0)))
    except (TypeError, ValueError, OverflowError):
        return 0


def _suite(test: dict[str, Any]) -> str:
    suite = test.get("suite")
    if isinstance(suite, list):
        return " › ".join(str(s) for s in suite if str(s).strip())
    return str(suite or "").replace(" > ", " › ").strip()


def ctrf_results_for_report(
    data: dict[str, Any], *, tool: str, fallback_ms: int
) -> list[dict[str, Any]]:
    results_block = data["results"]
    tool_info = results_block.get("tool") if isinstance(results_block.get("tool"), dict) else {}
    framework = str(tool_info.get("name") or "ctrf").strip().lower() or "ctrf"
    summary = results_block.get("summary") if isinstance(results_block.get("summary"), dict) else {}
    clock = _ms(summary.get("start")) or fallback_ms
    out: list[dict[str, Any]] = []
    for test in results_block["tests"]:
        if not isinstance(test, dict):
            continue
        name = str(test.get("name") or "(unnamed)")
        status = _STATUS.get(str(test.get("status") or "").lower(), "broken")
        duration = _ms(test.get("duration"))
        if not duration and test.get("start") and test.get("stop"):
            duration = max(0, _ms(test.get("stop")) - _ms(test.get("start")))
        start = _ms(test.get("start")) or clock
        suite = _suite(test)
        path = str(test.get("filePath") or "").strip()
        full_name = " › ".join(p for p in (path, suite, name) if p)
        labels: list[dict[str, str]] = []
        for tag in test.get("tags") or []:
            if str(tag).strip():
                labels.append({"name": "tag", "value": str(tag).strip()[:100]})
        if test.get("line"):
            labels.append({"name": "line", "value": str(test["line"])})
        if test.get("browser"):
            labels.append({"name": "browser", "value": str(test["browser"])[:100]})
        trace = test.get("trace")
        out.append(
            make_result(
                tool=tool,
                framework=framework,
                language=str(tool_info.get("language") or ""),
                name=name,
                full_name=full_name,
                status=status,
                start_ms=start,
                duration_ms=duration,
                suite=suite or path or framework,
                message=str(test.get("message") or "") or None,
                trace=str(trace) if trace else None,
                labels=labels,
                flaky=bool(test.get("flaky")) and status == "passed",
            )
        )
        clock = start + duration
    return out
