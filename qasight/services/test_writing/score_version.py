"""The score's version: a run is only compared with runs scored the same way.

Tuning a pipeline against a score that keeps changing proves nothing: a
better number may come from the new score, not from better tests (Goodhart's
law). So every record carries ``score_version``, and :func:`fingerprint`
hashes the code that scores (:mod:`.assess`, :mod:`.mutation`, :mod:`.checks`)
with comments and docstrings dropped. A unit test pins the fingerprint of the
current :data:`SCORE_VERSION`: change how scoring works and that test fails
until the version is bumped, so an old curve point is never silently mixed
with a new one.
"""

from __future__ import annotations

import ast
import functools
import hashlib
from pathlib import Path
from typing import Any, Final

SCORE_VERSION: Final[str] = "2026.12.1"
# The scoring code's fingerprint for each version this build knows.
KNOWN: Final[dict[str, str]] = {
    "2026.12.1": "2d11842d7e7b4c80",
}
SCORING_MODULES: Final[tuple[str, ...]] = ("assess.py", "mutation.py", "checks.py")


def _strip_docstrings(tree: ast.AST) -> ast.AST:
    for node in ast.walk(tree):
        if isinstance(node, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
            body = node.body
            if (
                body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                node.body = body[1:] or [ast.Pass()]
    return tree


def fingerprint(folder: Path | None = None) -> str:
    """A short hash of what the scoring code does (not how it is commented)."""
    return _fingerprint(folder or Path(__file__).parent)


@functools.lru_cache(maxsize=4)
def _fingerprint(folder: Path) -> str:
    digest = hashlib.sha256()
    for name in SCORING_MODULES:
        tree = _strip_docstrings(ast.parse((folder / name).read_text(encoding="utf-8")))
        digest.update(name.encode())
        digest.update(ast.dump(tree, annotate_fields=False, include_attributes=False).encode())
    return digest.hexdigest()[:16]


def stamp() -> dict[str, Any]:
    """What a record carries so it can be compared only with its own kind."""
    found = fingerprint()
    data: dict[str, Any] = {"score_version": SCORE_VERSION, "score_fingerprint": found}
    if KNOWN.get(SCORE_VERSION) != found:
        # Scoring code changed without a version bump (a local edit): never compare it.
        data["score_version"] = f"{SCORE_VERSION}+dev.{found[:8]}"
    return data


def same_score(record: dict[str, Any]) -> bool:
    """The record was scored by this build's score."""
    return record.get("score_version") == stamp()["score_version"]
