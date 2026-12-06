"""Roll task scores into the numbers we report, with honest error bars.

A detection rate from 30 tasks is not a point, it is a range. Each solver's
rate comes with its Wilson 95% interval (the usual one for small samples:
it never leaves 0 to 100 and isn't too narrow near the edges). Two solvers on
the same tasks are compared pairwise (McNemar's exact test on the tasks where
they disagree), since a paired test needs fewer tasks to see a real gap.
"""

from __future__ import annotations

import json
import math
import statistics
from collections.abc import Iterable
from pathlib import Path
from typing import Any

Z95 = 1.959963984540054


def wilson(successes: int, n: int, z: float = Z95) -> tuple[float, float] | None:
    """The Wilson score interval for successes out of n, in percent."""
    if n <= 0:
        return None
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return round(100 * max(0.0, centre - half), 1), round(100 * min(1.0, centre + half), 1)


def mcnemar_exact(only_a: int, only_b: int) -> float:
    """Two-sided exact McNemar p-value from the discordant pairs."""
    n = only_a + only_b
    if n == 0:
        return 1.0
    k = min(only_a, only_b)
    tail = sum(math.comb(n, i) for i in range(k + 1)) / 2**n
    return round(min(1.0, 2 * tail), 4)


def _mean(values: Iterable[float | None]) -> float | None:
    found = [v for v in values if v is not None]
    return round(statistics.fmean(found), 1) if found else None


def _get(row: dict[str, Any], *path: str) -> float | None:
    cur: Any = row
    for key in path:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(key)
    return float(cur) if isinstance(cur, int | float) else None


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Per solver: tasks, detected (with interval), standard metrics, cost; then pairs."""
    by_solver: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_solver.setdefault(str(row.get("solver")), []).append(row)
    solvers = []
    for name, group in sorted(by_solver.items()):
        n = len(group)
        hits = sum(1 for r in group if r.get("detected"))
        costs = [float(r["cost_usd"]) for r in group if isinstance(r.get("cost_usd"), int | float)]
        solvers.append(
            {
                "solver": name,
                "tasks": n,
                "detected": hits,
                "detected_pct": round(100 * hits / n, 1) if n else None,
                "detected_ci95": wilson(hits, n),
                "errors": sum(1 for r in group if r.get("error")),
                "only_errors": sum(
                    1
                    for r in group
                    if r.get("detected") and (r.get("fault") or {}).get("only_errors")
                ),
                "not_applicable": sum(
                    1 for r in group if (r.get("meta") or {}).get("not_applicable")
                ),
                "mutation_mean": _mean(_get(r, "standard", "mutation", "score") for r in group),
                # A mean over fewer tasks than the others' isn't comparable: say how many.
                "mutation_tasks": sum(
                    1 for r in group if _get(r, "standard", "mutation", "score") is not None
                ),
                "line_coverage_mean": _mean(
                    _get(r, "standard", "coverage", "lines_pct") for r in group
                ),
                "branch_coverage_mean": _mean(
                    _get(r, "standard", "coverage", "branches_pct") for r in group
                ),
                "overall_mean": _mean(_get(r, "overall", "overall") for r in group),
                "tokens": sum(int(r.get("tokens") or 0) for r in group),
                "cost_usd": round(sum(costs), 4) if costs else None,
                "score_versions": sorted(
                    {
                        str((r.get("overall") or {}).get("score_version"))
                        for r in group
                        if r.get("overall")
                    }
                ),
            }
        )
    pairs = []
    names = sorted(by_solver)
    for i, a in enumerate(names):
        for b in names[i + 1 :]:
            ra = {(r.get("task"), r.get("epoch")): bool(r.get("detected")) for r in by_solver[a]}
            rb = {(r.get("task"), r.get("epoch")): bool(r.get("detected")) for r in by_solver[b]}
            shared = ra.keys() & rb.keys()
            if not shared:
                continue
            only_a = sum(1 for k in shared if ra[k] and not rb[k])
            only_b = sum(1 for k in shared if rb[k] and not ra[k])
            pairs.append(
                {
                    "a": a,
                    "b": b,
                    "tasks": len(shared),
                    "only_a": only_a,
                    "only_b": only_b,
                    "p_value": mcnemar_exact(only_a, only_b),
                }
            )
    return {"solvers": solvers, "pairs": pairs}


def read_rows(path: Path) -> list[dict[str, Any]]:
    rows = []
    files = sorted(path.glob("*.jsonl")) if path.is_dir() else [path]
    for file in files:
        for line in file.read_text(encoding="utf-8").splitlines():
            if line.strip():
                try:
                    rows.append(json.loads(line))
                except ValueError:
                    continue
    return rows


def text(summary: dict[str, Any], *, title: str = "") -> str:
    lines = [title] if title else []
    for s in summary["solvers"]:
        ci = s["detected_ci95"]
        band = f" (95% CI {ci[0]}-{ci[1]})" if ci else ""
        lines.append(
            f"  {s['solver']}: real faults detected {s['detected']}/{s['tasks']}"
            f" = {s['detected_pct']}%{band}"
        )
        extra = []
        if s["mutation_mean"] is not None:
            on = s.get("mutation_tasks")
            part = f" on {on} of {s['tasks']} tasks" if on is not None and on < s["tasks"] else ""
            extra.append(f"mutmut {s['mutation_mean']}{part}")
        if s["line_coverage_mean"] is not None:
            extra.append(f"lines {s['line_coverage_mean']}%")
        if s["branch_coverage_mean"] is not None:
            extra.append(f"branches {s['branch_coverage_mean']}%")
        if s["overall_mean"] is not None:
            extra.append(f"our overall {s['overall_mean']} (guide only)")
        if s["cost_usd"] is not None:
            extra.append(f"${s['cost_usd']}")
        na = s.get("not_applicable") or 0
        if s["errors"] - na > 0:
            extra.append(f"{s['errors'] - na} broke")
        if na:
            extra.append(f"{na} not applicable")
        if extra:
            lines.append("    " + ", ".join(extra))
    for p in summary["pairs"]:
        lines.append(
            f"  {p['a']} vs {p['b']}: {p['only_a']} vs {p['only_b']} tasks only one caught,"
            f" McNemar p={p['p_value']}"
        )
    return "\n".join(lines)
