"""The test matrix: pass rate per build x hardware (or any two dimensions), with the gaps.

``qasight matrix`` and ``GET /api/v1/analytics/matrix`` answer "did build X pass on
every hardware, protocol and OS we support?". Rows and columns are each one of:

- ``release`` (``--release`` / ``TESTO_RELEASE``), ``branch``, ``commit`` or ``cycle``;
- any dimension key the results carry (``hardware``, ``protocol``, ``node``...;
  :mod:`~qasight.services.dimensions`), from the run or from the test itself.

A cell holds the results of the **latest run of each cycle** that had results in
it, so re-running a red cell replaces it. ``expect`` names column values that must
be there (``nfs3,nfs4,smb,s3``): a row without them shows the cell as missing, which
is how a build that skipped a platform shows up.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from qasight.history.cases import cases_for_run
from qasight.history.views import CompletedRunView
from qasight.services import dimensions
from qasight.services.hardware_health import ordered_keys, recent_runs

RUN_FIELDS = ("release", "branch", "commit", "cycle")
DEFAULT_WINDOW = 50
MAX_ROWS = 20
MAX_COLS = 30
_PASS = "passed"  # nosec B105 - a status, not a password
_FAIL = frozenset({"failed", "broken"})


@dataclass(frozen=True)
class MatrixCell:
    row: str
    col: str
    # "passed" (nothing failed), "failed" or "missing" (no result).
    state: str
    passed: int = 0
    failed: int = 0
    skipped: int = 0
    runs: int = 0
    run_ids: tuple[str, ...] = ()
    latest_at: float = 0.0

    @property
    def pass_rate(self) -> float | None:
        ran = self.passed + self.failed
        return round(100.0 * self.passed / ran, 1) if ran else None


@dataclass(frozen=True)
class MatrixReport:
    rows_by: str
    cols_by: str
    rows: tuple[str, ...]
    cols: tuple[str, ...]
    cells: tuple[MatrixCell, ...]
    cycle: str | None
    where: str
    window: int
    runs_analyzed: int
    # Every dimension key seen, for pickers.
    keys: tuple[str, ...]
    missing: int = 0
    failing: int = 0


def _field(run: CompletedRunView, name: str) -> str:
    if name == "release":
        return run.release or ""
    if name == "branch":
        return run.branch or ""
    if name == "commit":
        return (run.commit or "")[:12]
    if name == "cycle":
        return run.cycle or ""
    return ""


def _axis(run: CompletedRunView, dims: Mapping[str, str], name: str) -> str:
    return _field(run, name) if name in RUN_FIELDS else dims.get(name, "")


def build_matrix(
    *,
    rows: str = "release",
    cols: str = "hardware",
    cycle: str | None = None,
    window: int = DEFAULT_WINDOW,
    where: Mapping[str, Iterable[str]] | None = None,
    expect: Iterable[str] = (),
) -> MatrixReport:
    """The ``rows`` x ``cols`` grid over the last ``window`` runs (see the module docstring)."""
    rows_by, cols_by = rows.strip().lower(), cols.strip().lower()
    window = max(1, int(window))
    where = dict(where or {})
    runs = recent_runs(cycle, window)

    # cell -> cycle -> (run, [statuses]) for the newest run of that cycle in the cell.
    taken: dict[tuple[str, str], dict[str, tuple[CompletedRunView, list[str]]]] = {}
    row_seen: dict[str, float] = {}
    keys: set[str] = set()
    analyzed = 0
    for run in reversed(runs):  # newest first: the first run of a cycle in a cell wins
        cases = cases_for_run(run)
        if not cases:
            continue
        analyzed += 1
        held = dimensions.stage_dims(run)
        here: dict[tuple[str, str], list[str]] = {}
        for case in cases.values():
            dims = dimensions.test_dims(run, case, stages=held)
            keys.update(dims)
            if where and not dimensions.matches(dims, where):
                continue
            row, col = _axis(run, dims, rows_by), _axis(run, dims, cols_by)
            if not row or not col:
                continue
            here.setdefault((row, col), []).append(str(case.get("status") or ""))
        cycle_name = run.cycle or ""
        for cell, statuses in here.items():
            per_cycle = taken.setdefault(cell, {})
            if cycle_name not in per_cycle:
                per_cycle[cycle_name] = (run, statuses)
            row_seen[cell[0]] = max(row_seen.get(cell[0], 0.0), run.created_at)

    row_values = sorted(row_seen, key=lambda r: (-row_seen[r], r))[:MAX_ROWS]
    expected = [e.strip() for item in expect for e in item.split(",") if e.strip()]
    col_values = sorted({c for (_, c) in taken} | set(expected))[:MAX_COLS]

    cells: list[MatrixCell] = []
    for row in row_values:
        for col in col_values:
            found = taken.get((row, col))
            if not found:
                cells.append(MatrixCell(row=row, col=col, state="missing"))
                continue
            statuses = [s for _, ss in found.values() for s in ss]
            passed = sum(1 for s in statuses if s == _PASS)
            failed = sum(1 for s in statuses if s in _FAIL)
            cells.append(
                MatrixCell(
                    row=row,
                    col=col,
                    state="failed" if failed else "passed",
                    passed=passed,
                    failed=failed,
                    skipped=len(statuses) - passed - failed,
                    runs=len(found),
                    run_ids=tuple(r.run_id for r, _ in found.values()),
                    latest_at=max(r.created_at for r, _ in found.values()),
                )
            )
    return MatrixReport(
        rows_by=rows_by,
        cols_by=cols_by,
        rows=tuple(row_values),
        cols=tuple(col_values),
        cells=tuple(cells),
        cycle=cycle,
        where=dimensions.where_label(where),
        window=window,
        runs_analyzed=analyzed,
        keys=ordered_keys(keys),
        missing=sum(1 for c in cells if c.state == "missing"),
        failing=sum(1 for c in cells if c.state == "failed"),
    )


def cell_payload(cell: MatrixCell) -> dict[str, Any]:
    """A cell as JSON, with its pass rate."""
    from dataclasses import asdict

    return {**asdict(cell), "pass_rate": cell.pass_rate}
