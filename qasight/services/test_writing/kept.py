"""Did people keep the tests? The real-use signal behind every other score.

Meta judges its test generators (TestGen-LLM, ACH) by how many generated
tests engineers accept and land, not by a score: 73% for TestGen-LLM, 73% in
ACH's privacy test-a-thons. Here the same signal comes from the repository:
each ``write-tests`` run records a fingerprint of every test it wrote, and
:func:`check` later compares them with the file as it is now:

``kept``     the test is there, unchanged
``edited``   there, but someone changed it (kept, with work)
``removed``  gone (or its file is gone)
``committed``  the file is in git (not just left in the working tree)

The kept rate is ``(kept + edited) / written`` over committed files: a test
that never reached git wasn't accepted yet.
"""

from __future__ import annotations

import ast
import hashlib
import subprocess
from collections.abc import Iterable
from pathlib import Path
from typing import Any


def _body_hash(node: ast.AST) -> str:
    return hashlib.sha256(ast.dump(node, include_attributes=False).encode()).hexdigest()[:12]


def fingerprints(source: str) -> dict[str, str]:
    """``{test name: body hash}`` for each test function (``Class::test`` for methods)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return {}
    found: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and node.name.startswith(
            "test"
        ):
            found[node.name] = _body_hash(node)
        elif isinstance(node, ast.ClassDef) and node.name.startswith("Test"):
            for item in node.body:
                if isinstance(
                    item, ast.FunctionDef | ast.AsyncFunctionDef
                ) and item.name.startswith("test"):
                    found[f"{node.name}::{item.name}"] = _body_hash(item)
    return found


def _tracked(root: Path, rel: str) -> bool | None:
    try:
        done = subprocess.run(  # nosec: B603, B607 - fixed argv, git from PATH
            ["git", "-C", str(root), "ls-files", "--error-unmatch", rel],
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if "not a git repository" in done.stderr:
        return None
    return done.returncode == 0


def check_record(record: dict[str, Any], root: Path) -> dict[str, Any] | None:
    written = record.get("written")
    out = record.get("out")
    if not isinstance(written, dict) or not written or not out:
        return None
    path = root / str(out)
    now = fingerprints(path.read_text(encoding="utf-8")) if path.is_file() else {}
    kept = [n for n, h in written.items() if now.get(n) == h]
    edited = [n for n, h in written.items() if n in now and now[n] != h]
    removed = [n for n in written if n not in now]
    return {
        "id": record.get("id"),
        "target": record.get("target"),
        "out": out,
        "model": record.get("model"),
        "level": record.get("level"),
        "created_at": record.get("created_at"),
        "written": len(written),
        "kept": len(kept),
        "edited": len(edited),
        "removed": len(removed),
        "file_exists": path.is_file(),
        "committed": _tracked(root, str(out)) if path.is_file() else False,
    }


def check(records: Iterable[dict[str, Any]], root: Path) -> dict[str, Any]:
    """Kept rate over every run that recorded what it wrote."""
    runs = [r for r in (check_record(rec, root) for rec in records) if r]
    committed = [r for r in runs if r["committed"]]
    written = sum(r["written"] for r in committed)
    kept = sum(r["kept"] + r["edited"] for r in committed)
    by_model: dict[str, dict[str, int]] = {}
    for r in committed:
        entry = by_model.setdefault(str(r["model"]), {"written": 0, "kept": 0})
        entry["written"] += r["written"]
        entry["kept"] += r["kept"] + r["edited"]
    return {
        "runs": len(runs),
        "committed_runs": len(committed),
        "written": written,
        "kept": kept,
        "kept_pct": round(100 * kept / written, 1) if written else None,
        "by_model": {
            m: {**v, "kept_pct": round(100 * v["kept"] / v["written"], 1) if v["written"] else None}
            for m, v in sorted(by_model.items())
        },
        "details": runs,
    }
