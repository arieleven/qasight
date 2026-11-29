"""Per-stage and plan-level result dataclasses.

These are intentionally plain dataclasses (no Rich, no Pydantic) so any
consumer — CLI renderer, exporter, FastAPI route — can pass them around
without circular imports.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from qasight.engine.exit_codes import EngineExitCode


@dataclass(frozen=True)
class StageResult:
    """Outcome of a single stage subprocess."""

    stage_name: str
    framework: str
    returncode: int
    started_at: float
    finished_at: float
    duration_s: float
    log_path: Path | None
    artifacts_dir: Path
    command: tuple[str, ...]
    output_tail: str
    timed_out: bool = False
    error: str | None = None
    internal_failure: bool = False
    # Test-pyramid tier the stage was configured with when it ran. Persisted in the
    # run record so `/runs/{id}/pyramid` doesn't depend on today's YAML.
    tier: str | None = None
    target_repo: Path | None = None
    # Failed tests that matched a ``quarantine:`` rule (qasight/engine/quarantine.py).
    quarantined: tuple[str, ...] = ()
    # The process's own returncode when quarantine waived it (``returncode`` is then 0).
    waived_returncode: int | None = None
    # A failed stage's stack overflow or crash, from its output or exit status
    # (qasight/engine/crash_signatures.py): "stack_overflow" | "crash", and the evidence line.
    crash_kind: str | None = None
    crash_detail: str | None = None
    # The resource key the stage held (``resources: {per: stage}``): ``(pool, item)``.
    # Its tests are counted as having run there (qasight/services/dimensions.py).
    resource: tuple[str, str] | None = None


@dataclass(frozen=True)
class PlanResult:
    """Outcome of one :func:`qasight.engine.orchestrator.run_plan` call."""

    plan_name: str
    started_at: float
    finished_at: float
    duration_s: float
    stages: tuple[StageResult, ...]
    aggregate_returncode: int
    exit_code: EngineExitCode
    error: str | None = None
    failure_type: str | None = None
    extra: dict[str, object] = field(default_factory=dict)
    target_repo: Path | None = None
