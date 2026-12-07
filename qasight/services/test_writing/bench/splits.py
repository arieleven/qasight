"""Frozen tune and held-out sets, so the number we report was never tuned on.

A pipeline tuned against the same tasks it is scored on overfits them, and so
does a held-out set that is looked at after every change (adaptive
overfitting, the reason Kaggle hides its private board). Three rules:

* **Split by group.** Tasks of one project all go to the same side, so the
  held-out score is on code the tuning never saw, not on a sibling bug of a
  tuned one.
* **Frozen.** The split is written once to a manifest with a hash of both
  lists; :func:`load` refuses a manifest whose lists were edited.
* **Stratified when the pool is large** (:func:`make_stratified`). Whole
  held-out projects test code the tuning never saw; on top of that every
  other project gives the same share of its checked bugs to the held-out
  side, capped per project so one big project (pandas) can't dominate it.
  What the cap leaves over goes to a **reserve** that nothing runs on, a
  fresh held-out set for when the looks at this one run out. Only tasks that
  passed ``check`` are split, the way SWE-bench and SWT-bench split only
  instances that validate.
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
HOLDOUT_CAP: Final[int] = 20
SPLITS: Final[tuple[str, ...]] = ("tune", "holdout")
SIDES: Final[tuple[str, ...]] = (*SPLITS, "reserve")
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
    groups: dict[str, str] = field(default_factory=dict)  # group -> side ("mixed": both)
    digest: str = ""
    reserve: list[str] = field(default_factory=list)  # held back from both sides
    excluded: dict[str, str] = field(default_factory=dict)  # task -> why it isn't split
    method: str = "groups"  # "groups" (whole projects) or "stratified"
    params: dict[str, Any] = field(default_factory=dict)

    def side(self, task_id: str) -> str | None:
        if task_id in self.tune:
            return "tune"
        if task_id in self.holdout:
            return "holdout"
        if task_id in self.reserve:
            return "reserve"
        return None

    def ids(self, side: str) -> list[str]:
        if side not in SIDES:
            raise SplitError(f"pick a split: {', '.join(SIDES)}")
        return list({"tune": self.tune, "holdout": self.holdout, "reserve": self.reserve}[side])

    def tier(self, task_id: str, group: str) -> str | None:
        """For a held-out task: ``unseen-project`` or ``unseen-bug`` (a tuned project)."""
        if task_id not in self.holdout:
            return None
        return "unseen-project" if self.groups.get(group) == "holdout" else "unseen-bug"


def _digest(tune: Iterable[str], holdout: Iterable[str], reserve: Iterable[str] = ()) -> str:
    sides: dict[str, list[str]] = {"tune": sorted(tune), "holdout": sorted(holdout)}
    if kept := sorted(reserve):  # left out when empty, so older manifests keep their hash
        sides["reserve"] = kept
    body = json.dumps(sides, sort_keys=True)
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


def make_stratified(  # noqa: PLR0913 - one knob per rule
    suite: str,
    tasks: dict[str, str],
    checked: Iterable[str],
    *,
    holdout_groups: Iterable[str] = (),
    pinned_tune: Iterable[str] = (),
    why_excluded: dict[str, str] | None = None,
    seed: int = 20261206,
    holdout_share: float = HOLDOUT_SHARE,
    cap: int = HOLDOUT_CAP,
) -> Split:
    """Split checked ``{task id: group}`` tasks: whole held-out groups, then a capped share of each.

    * Every checked task of a group in *holdout_groups* is held out (unseen projects).
    * Each other group gives ``round(share * its checked tasks)`` to the held-out side,
      at most *cap*; what the cap cuts goes to the reserve. Tasks in *pinned_tune*
      (already tuned on) never leave the tune side.
    * The draw within a group is seeded by the seed and the group's name, so adding or
      dropping one project doesn't reshuffle the others.
    """
    ok = set(checked)
    whole = set(holdout_groups)
    pinned = set(pinned_tune)
    groups: dict[str, list[str]] = {}
    for task_id, group in sorted(tasks.items()):
        if task_id in ok:
            groups.setdefault(group or task_id, []).append(task_id)
    tune: list[str] = []
    holdout: list[str] = []
    reserve: list[str] = []
    sides: dict[str, str] = {}
    for name in sorted(groups):
        members = sorted(groups[name])
        if name in whole:
            holdout += members
            sides[name] = "holdout"
            continue
        want = round(holdout_share * len(members))
        free = [t for t in members if t not in pinned]
        random.Random(f"{seed}:{name}").shuffle(free)  # nosec: B311 - reproducible, not security
        drawn = free[: min(want, len(free))]
        held, spare = drawn[:cap], drawn[cap:]
        holdout += held
        reserve += spare
        tune += [t for t in members if t not in drawn]
        sides[name] = "mixed" if held else "tune"
    reasons = why_excluded or {}
    excluded = {
        t: (reasons.get(t) or "did not pass check") if t in reasons else "not checked"
        for t in sorted(tasks)
        if t not in ok
    }
    tune.sort()
    holdout.sort()
    reserve.sort()
    return Split(
        suite=suite,
        seed=seed,
        created_at=datetime.now(tz=UTC).isoformat(timespec="seconds"),
        tune=tune,
        holdout=holdout,
        groups=sides,
        digest=_digest(tune, holdout, reserve),
        reserve=reserve,
        excluded=excluded,
        method="stratified",
        params={
            "holdout_share": holdout_share,
            "cap": cap,
            "holdout_groups": sorted(whole),
            "pinned_tune": sorted(pinned),
        },
    )


def checked_path(suite: str, folder: Path | None = None) -> Path:
    """The checked-task list shipped beside the manifest (``check`` results, with reasons)."""
    return (folder or MANIFEST_DIR) / f"{suite}-checked.json"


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
    if _digest(split.tune, split.holdout, split.reserve) != split.digest:
        raise SplitError(f"{path} was edited after it was frozen (its hash doesn't match)")
    if set(split.tune) & set(split.holdout) or set(split.reserve) & (
        set(split.tune) | set(split.holdout)
    ):
        raise SplitError(f"{path} puts a task on two sides")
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
