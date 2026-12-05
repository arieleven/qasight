"""Frozen tune and held-out sets, so the number we report was never tuned on.

A pipeline tuned against the same tasks it is scored on overfits them, and so
does a held-out set that is looked at after every change (adaptive
overfitting, the reason Kaggle hides its private board). Three rules:

* **Split by group.** Tasks of one project all go to the same side, so the
  held-out score is on code the tuning never saw, not on a sibling bug of a
  tuned one.
* **Frozen.** The split is written once to a manifest with a hash of both
  lists; :func:`load` refuses a manifest whose lists were edited.
* **Counted looks.** Each scored run on the held-out set is logged with the
  score version and pipeline; past :data:`MAX_LOOKS` per score version the
  run needs ``--extra-look`` and its report says how many looks came before.
"""

from __future__ import annotations

import hashlib
import json
import random
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

HOLDOUT_SHARE: Final[float] = 0.3
MAX_LOOKS: Final[int] = 3
SPLITS: Final[tuple[str, ...]] = ("tune", "holdout")
MANIFEST_DIR: Final[Path] = Path(__file__).parent / "splits"


class SplitError(ValueError):
    """The manifest is missing, edited, or a run asks for tasks across the line."""


@dataclass
class Split:
    suite: str
    seed: int
    created_at: str
    tune: list[str]
    holdout: list[str]
    groups: dict[str, str] = field(default_factory=dict)  # group -> side
    digest: str = ""

    def side(self, task_id: str) -> str | None:
        if task_id in self.tune:
            return "tune"
        if task_id in self.holdout:
            return "holdout"
        return None

    def ids(self, side: str) -> list[str]:
        if side not in SPLITS:
            raise SplitError(f"pick a split: {', '.join(SPLITS)}")
        return list(self.tune if side == "tune" else self.holdout)


def _digest(tune: Iterable[str], holdout: Iterable[str]) -> str:
    body = json.dumps({"tune": sorted(tune), "holdout": sorted(holdout)}, sort_keys=True)
    return hashlib.sha256(body.encode()).hexdigest()


def make(
    suite: str,
    tasks: dict[str, str],
    *,
    seed: int = 20261205,
    holdout_share: float = HOLDOUT_SHARE,
) -> Split:
    """Split ``{task id: group}`` by group: whole groups go to one side.

    Groups are shuffled with *seed* and added to the held-out side until it
    holds at least *holdout_share* of the tasks. With a single group, tasks
    are split one by one instead (and the report says so).
    """
    groups: dict[str, list[str]] = {}
    for task_id, group in sorted(tasks.items()):
        groups.setdefault(group or task_id, []).append(task_id)
    rng = random.Random(seed)  # nosec: B311 - a reproducible split, not security
    names = sorted(groups)
    if len(names) == 1:
        groups = {task_id: [task_id] for task_id in sorted(tasks)}
        names = sorted(groups)
    rng.shuffle(names)
    want = max(1, round(holdout_share * len(tasks)))
    holdout: list[str] = []
    sides: dict[str, str] = {}
    for name in names:
        if len(holdout) < want and len(names) - len(sides) > 1:
            holdout.extend(groups[name])
            sides[name] = "holdout"
        else:
            sides[name] = "tune"
    tune = sorted(t for n, s in sides.items() if s == "tune" for t in groups[n])
    holdout.sort()
    return Split(
        suite=suite,
        seed=seed,
        created_at=datetime.now(tz=UTC).isoformat(timespec="seconds"),
        tune=tune,
        holdout=holdout,
        groups=dict(sorted(sides.items())),
        digest=_digest(tune, holdout),
    )


def manifest_path(suite: str, folder: Path | None = None) -> Path:
    return (folder or MANIFEST_DIR) / f"{suite}.json"


def save(split: Split, folder: Path | None = None, *, replace: bool = False) -> Path:
    path = manifest_path(split.suite, folder)
    if path.exists() and not replace:
        raise SplitError(f"{path} exists: a frozen split is never redrawn (pass replace to force)")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(asdict(split), indent=2) + "\n", encoding="utf-8")
    return path


def load(suite: str, folder: Path | None = None) -> Split:
    path = manifest_path(suite, folder)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError:
        raise SplitError(
            f"no frozen split for {suite!r}: run qasight test-bench split {suite} --freeze"
        ) from None
    split = Split(**data)
    if _digest(split.tune, split.holdout) != split.digest:
        raise SplitError(f"{path} was edited after it was frozen (its hash doesn't match)")
    if set(split.tune) & set(split.holdout):
        raise SplitError(f"{path} puts a task on both sides")
    return split


# --- looks at the held-out set ----------------------------------------------


def looks_path(state_dir: Path) -> Path:
    return state_dir / "holdout-looks.jsonl"


def looks(state_dir: Path, suite: str, score_version: str) -> list[dict[str, Any]]:
    path = looks_path(state_dir)
    if not path.is_file():
        return []
    found = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if entry.get("suite") == suite and entry.get("score_version") == score_version:
            found.append(entry)
    return found


def record_look(state_dir: Path, entry: dict[str, Any]) -> int:
    """Log one held-out run; returns how many looks (this one included) there are now."""
    path = looks_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    entry = {"at": datetime.now(tz=UTC).isoformat(timespec="seconds"), **entry}
    with path.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, sort_keys=True) + "\n")
    return len(looks(state_dir, str(entry.get("suite")), str(entry.get("score_version"))))


def check_look(state_dir: Path, suite: str, score_version: str, *, extra: bool) -> int:
    """How many looks came before; raises past :data:`MAX_LOOKS` unless *extra*."""
    before = len(looks(state_dir, suite, score_version))
    if before >= MAX_LOOKS and not extra:
        raise SplitError(
            f"the {suite} held-out set was already scored {before} times with score "
            f"{score_version}; each look tunes on it a little. Pass --extra-look to go on "
            "(the report will say so), or score the tune set instead."
        )
    return before
