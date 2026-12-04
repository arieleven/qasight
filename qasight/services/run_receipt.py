"""Was this run measured on the code that is here now? A receipt for a green claim.

A coding agent that can't (or doesn't) run the tests may still say "tests pass": in a
pilot, one model did so from reasoning alone in 7 of 42 runs without a shell. The
check is cheap: when a run is recorded, keep a fingerprint of its checkout (commit,
uncommitted changes and new files); ``qasight summary --json`` and the MCP
``compare_runs`` tool then say whether the run's code is the code in the checkout
now (``receipt.measured_on_current_code``). An agent quotes the run id; a reviewer
or another agent checks it with one call.

The fingerprint is a SHA-256 over ``HEAD``, ``git diff HEAD --binary`` and the
untracked files (path and content), kept in ``<data root>/receipts/<run id>.json``.
Nothing is stored for runs outside a git checkout; their receipt says why.
"""

from __future__ import annotations

import hashlib
import json
import os
import subprocess  # nosec B404 - git with a fixed argv, no shell
from pathlib import Path
from typing import Any

from qasight import paths
from qasight.history.views import CompletedRunView

_GIT_TIMEOUT_S = 30
# Bigger untracked files are fingerprinted by size and mtime, not read.
_MAX_READ_BYTES = 5 * 1024 * 1024


def _git(argv: list[str], root: Path) -> bytes | None:
    try:
        proc = subprocess.run(  # noqa: S603  # nosec B603 B607 - argv list, no shell; git from PATH
            ["git", "-c", "core.quotePath=false", *argv],  # noqa: S607
            cwd=str(root),
            capture_output=True,
            timeout=_GIT_TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout if proc.returncode == 0 else None


def _root(run: CompletedRunView | None) -> Path | None:
    start = Path(run.target_repo) if run is not None and run.target_repo else Path.cwd()
    if not start.is_dir():
        return None
    out = _git(["rev-parse", "--show-toplevel"], start)
    return Path(out.decode().strip()).resolve() if out else None


def fingerprint(root: Path) -> dict[str, str] | None:
    """``{"commit", "code"}`` for the checkout at ``root``; ``None`` outside git."""
    head = _git(["rev-parse", "HEAD"], root)
    if head is None:
        return None
    diff = _git(["diff", "HEAD", "--binary", "--no-color", "--no-ext-diff"], root)
    untracked = _git(["ls-files", "--others", "--exclude-standard", "-z"], root)
    if diff is None or untracked is None:
        return None
    digest = hashlib.sha256()
    digest.update(head.strip())
    digest.update(b"\0diff\0")
    digest.update(diff)
    for name in sorted(p for p in untracked.decode(errors="replace").split("\0") if p):
        target = root / name
        digest.update(b"\0file\0" + name.encode())
        try:
            stat = target.stat()
            if stat.st_size > _MAX_READ_BYTES:
                digest.update(f"{stat.st_size}:{stat.st_mtime_ns}".encode())
            else:
                digest.update(target.read_bytes())
        except OSError:
            continue
    return {"commit": head.decode().strip(), "code": digest.hexdigest()}


def _path(run_id: str) -> Path:
    return paths.safe_child_path(paths.ORCHESTRATOR_ROOT / "receipts", f"{run_id}.json")


def record(run: CompletedRunView) -> None:
    """Keep the fingerprint of the checkout ``run`` was measured on (best effort)."""
    if os.environ.get("QASIGHT_RECEIPTS", "").strip().lower() in {"0", "false", "no", "off"}:
        return
    root = _root(run)
    if root is None:
        return
    got = fingerprint(root)
    if got is None:
        return
    target = _path(run.run_id)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps({"run_id": run.run_id, **got}), encoding="utf-8")


def receipt(run: CompletedRunView) -> dict[str, Any]:
    """Whether ``run`` was measured on the checkout as it is now.

    ``measured_on_current_code`` is ``True`` or ``False``, or ``None`` with a ``reason``
    when it can't be told (no fingerprint kept, or no git checkout here).
    """
    out: dict[str, Any] = {
        "run_id": run.run_id,
        "run_commit": run.commit,
        "current_commit": None,
        "measured_on_current_code": None,
        "reason": None,
    }
    try:
        kept = json.loads(_path(run.run_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        kept = None
    root = _root(run)
    now = fingerprint(root) if root is not None else None
    if now is not None:
        out["current_commit"] = now["commit"]
    if kept is None:
        out["reason"] = "No fingerprint was kept for this run (recorded elsewhere or before 1.9)."
        return out
    if now is None:
        out["reason"] = "Not in a git checkout, so the code here can't be compared."
        return out
    out["run_commit"] = kept.get("commit") or run.commit
    same = kept.get("code") == now["code"]
    out["measured_on_current_code"] = same
    if not same:
        out["reason"] = (
            "The commit changed since this run."
            if kept.get("commit") != now["commit"]
            else "Files changed since this run (uncommitted edits or new files)."
        )
    return out
