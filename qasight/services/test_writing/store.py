"""Test-writing runs in the run-history database, and the cost and quality curve.

Every ``qasight write-tests`` run is kept (table ``test_writing_run``) with its
tokens, quality and the points scored along the way. :func:`curve` turns them
into what the UI draws and agents read: the median tokens and quality of each
level, the baseline, every run's own line, and a fitted diminishing-returns
curve ``quality = 100 - (100 - baseline) * (1 + tokens / scale) ** -power``
that gets close to 100 and never reaches it.

Records made elsewhere (for example a research probe) can be imported in the
same shape (``qasight write-tests --curve --import FILE.jsonl``); unknown keys
are kept in ``data``.
"""

from __future__ import annotations

import json
import math
import os
import statistics
import uuid
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Final

from .assess import TITLES, WEIGHTS
from .levels import (
    DEFAULT_LEVEL,
    LEVEL_NAMES,
    LEVELS_BY_NAME,
    canonical,
    describe_levels,
    describe_steps,
)

LEVEL_ENV: Final[tuple[str, ...]] = ("QASIGHT_WRITE_TESTS_QUALITY", "TESTO_WRITE_TESTS_QUALITY")
MODEL_ENV: Final[tuple[str, ...]] = ("QASIGHT_WRITE_TESTS_MODEL", "TESTO_WRITE_TESTS_MODEL")
MAX_CURVE_RUNS = 500
MAX_RUN_LINES = 60


class RecordError(ValueError):
    """An imported record without the fields the curve needs."""


def _engine(engine: Any = None) -> Any:
    from qasight.repository.db_config import create_db_and_tables, get_engine

    engine = engine if engine is not None else get_engine()
    create_db_and_tables(engine)
    return engine


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) else None


def _tokens(record: dict[str, Any]) -> int:
    tokens = record.get("tokens")
    if isinstance(tokens, dict):
        total = _num(tokens.get("total"))
        if total is None:
            total = (_num(tokens.get("input")) or 0) + (_num(tokens.get("output")) or 0)
        return int(total)
    return int(_num(tokens) or 0)


def save(record: dict[str, Any], *, engine: Any = None) -> str:
    """Keep one run record; returns its id (made up when it has none)."""
    from sqlmodel import Session

    from qasight.repository.models import GeneratedTestsRun

    target = str(record.get("target") or "").strip()
    if not target:
        raise RecordError("a test-writing record needs a target")
    record = dict(record)
    record.setdefault("id", f"tw_{uuid.uuid4().hex[:12]}")
    created = record.get("created_at")
    try:
        when = datetime.fromisoformat(str(created).replace("Z", "+00:00")) if created else None
    except ValueError:
        when = None
    when = when or datetime.now(tz=UTC)
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    record["created_at"] = when.isoformat(timespec="seconds")
    row = GeneratedTestsRun(
        id=str(record["id"])[:64],
        created_at=when,
        target=target[:1024],
        level=str(record.get("level") or "custom")[:32],
        tokens=_tokens(record),
        quality=_num(record.get("quality")),
        baseline=_num(record.get("baseline")),
        source=str(record.get("source") or "cli")[:16],
        data=record,
    )
    with Session(_engine(engine)) as session:
        session.merge(row)
        session.commit()
    return row.id


def import_records(lines: Iterable[str], *, engine: Any = None) -> tuple[int, list[str]]:
    """Save each JSON line; returns (saved, problems)."""
    saved, problems = 0, []
    for number, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
            if not isinstance(record, dict):
                raise RecordError("not a JSON object")
            record.setdefault("source", "import")
            save(record, engine=engine)
            saved += 1
        except (ValueError, RecordError) as exc:
            problems.append(f"line {number}: {exc}")
    return saved, problems


def load(
    *, target: str | None = None, limit: int = MAX_CURVE_RUNS, engine: Any = None
) -> list[dict[str, Any]]:
    from sqlmodel import Session, col, select

    from qasight.repository.models import GeneratedTestsRun

    query = (
        select(GeneratedTestsRun).order_by(col(GeneratedTestsRun.created_at).desc()).limit(limit)
    )
    if target:
        query = query.where(GeneratedTestsRun.target == target)
    with Session(_engine(engine)) as session:
        return [dict(row.data) for row in session.exec(query).all()]


def targets(*, engine: Any = None) -> list[str]:
    from sqlmodel import Session, select

    from qasight.repository.models import GeneratedTestsRun

    with Session(_engine(engine)) as session:
        return sorted({t for t in session.exec(select(GeneratedTestsRun.target)).all()})


# --- the level picked in the UI ---------------------------------------------


def default_level(env: dict[str, str] | None = None) -> tuple[str, str]:
    """``(level, where it came from)``: environment / ``qasight.yaml``, the UI, else review."""
    env = dict(os.environ if env is None else env)
    for name in LEVEL_ENV:
        value = canonical(env.get(name))
        if value in LEVELS_BY_NAME:
            return value, name
    try:
        from qasight.services.ai.cli_settings import settings_store

        picked = canonical(settings_store().get().test_writing_level)
    except Exception:  # noqa: BLE001 - a broken settings file never stops a run
        picked = ""
    if picked in LEVELS_BY_NAME:
        return picked, "the level picked on the curve in the UI"
    return DEFAULT_LEVEL, "default"


def default_model(env: dict[str, str] | None = None) -> tuple[str | None, str]:
    """``(model, where it came from)``: environment, the model picked in the UI, else none.

    None means the provider's own model (``qasight ai setup``, or Claude Code's default).
    """
    env = dict(os.environ if env is None else env)
    for name in MODEL_ENV:
        value = (env.get(name) or "").strip()
        if value:
            return value, name
    try:
        from qasight.services.ai.cli_settings import settings_store

        picked = settings_store().get().test_writing_model.strip()
    except Exception:  # noqa: BLE001 - a broken settings file never stops a run
        picked = ""
    if picked:
        return picked, "the model picked on the curve in the UI"
    return None, "default"


# --- the curve ----------------------------------------------------------------


def _median(values: list[float]) -> float | None:
    return round(statistics.median(values), 1) if values else None


def fit_curve(baseline: float, points: list[tuple[float, float]]) -> dict[str, float] | None:
    """``scale`` and ``power`` in ``q = 100 - (100 - b) * (1 + t / scale) ** -power``.

    The gap to 100 shrinks fast at first and slowly after, the shape of steps that
    each add less. ``scale`` is searched on a log grid; for each, ``power`` is the
    least-squares fit of the log gap, and the pair with the smallest error in
    quality points wins. One point: ``scale`` is its tokens.
    """
    gap0 = 100.0 - baseline
    if gap0 <= 0:
        return None
    pts = [(t, q) for t, q in points if t > 0 and baseline < q < 100.0]
    if not pts:
        return None

    def power_for(scale: float) -> float | None:
        zs = [math.log1p(t / scale) for t, _ in pts]
        ys = [math.log((100.0 - q) / gap0) for _, q in pts]
        denom = sum(z * z for z in zs)
        power = -sum(z * y for z, y in zip(zs, ys, strict=True)) / denom if denom else 0.0
        return power if power > 0 else None

    if len(pts) == 1:
        scale = pts[0][0]
        power = power_for(scale)
        return {"scale": round(scale, 1), "power": round(power, 4)} if power else None
    best: tuple[float, float, float] | None = None
    for i in range(121):
        scale = 10 ** (2 + i * 0.05)  # 100 .. 10^8 tokens
        power = power_for(scale)
        if power is None:
            continue
        error = sum((q - (100.0 - gap0 * (1 + t / scale) ** -power)) ** 2 for t, q in pts)
        if best is None or error < best[0]:
            best = (error, scale, power)
    if best is None:
        return None
    return {"scale": round(best[1], 1), "power": round(best[2], 4)}


def _summary(runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Baseline, per-level medians, run lines and the fitted curve of *runs*."""
    groups: dict[str, dict[str, list[float]]] = {}
    baselines: list[float] = []
    lines: list[dict[str, Any]] = []
    for record in runs:
        points = [p for p in record.get("points") or [] if isinstance(p, dict)]
        baseline = _num(record.get("baseline"))
        if baseline is not None:
            baselines.append(baseline)
        clean: list[dict[str, Any]] = []
        for index, point in enumerate(points):
            tokens, quality = _num(point.get("tokens")), _num(point.get("quality"))
            if tokens is None or quality is None:
                continue
            level = point.get("level")
            if not level and index == len(points) - 1 and point.get("after") != "baseline":
                level = record.get("level")
            level = canonical(level) if level else level
            clean.append(
                {
                    "tokens": int(tokens),
                    "quality": quality,
                    "after": point.get("after"),
                    "level": level,
                    "cost_usd": _num(point.get("cost_usd")),
                    "overall": _num(point.get("overall")),
                }
            )
            if level and point.get("after") != "baseline":
                group = groups.setdefault(
                    str(level), {"tokens": [], "quality": [], "cost": [], "overall": []}
                )
                group["tokens"].append(tokens)
                group["quality"].append(quality)
                cost = _num(point.get("cost_usd"))
                if cost is not None:
                    group["cost"].append(cost)
                score = _num(point.get("overall"))
                if score is not None:
                    group["overall"].append(score)
                parts = point.get("components")
                if isinstance(parts, dict):
                    for key, value in parts.items():
                        number = _num(value)
                        if number is not None:
                            group.setdefault(f"c:{key}", []).append(number)
        if not clean and _num(record.get("quality")) is not None:
            clean.append(
                {
                    "tokens": _tokens(record),
                    "quality": _num(record.get("quality")),
                    "after": "end",
                    "level": record.get("level"),
                }
            )
        if len(lines) < MAX_RUN_LINES:
            lines.append(
                {
                    "id": record.get("id"),
                    "created_at": record.get("created_at"),
                    "target": record.get("target"),
                    "level": canonical(record.get("level")) or None,
                    "model": model_of(record),
                    "source": record.get("source") or "cli",
                    "quality": _num(record.get("quality")),
                    "tokens": _tokens(record),
                    "doubts": len(record.get("doubts") or []),
                    "points": clean,
                }
            )
    order = {name: i for i, name in enumerate(LEVEL_NAMES)}
    levels: list[dict[str, Any]] = []
    for name in sorted(groups, key=lambda n: (order.get(n, len(order)), n)):
        group = groups[name]
        levels.append(
            {
                "name": name,
                "standard": name in LEVELS_BY_NAME,
                "runs": len(group["quality"]),
                "tokens": int(statistics.median(group["tokens"])),
                "quality": _median(group["quality"]),
                "cost_usd": round(statistics.median(group["cost"]), 4) if group["cost"] else None,
                # The whole-suite score, when every run at this level was assessed.
                "overall": _median(group["overall"])
                if len(group["overall"]) == len(group["quality"])
                else None,
                "components": {
                    key[2:]: _median(values)
                    for key, values in group.items()
                    if key.startswith("c:") and values
                }
                or None,
            }
        )
    baseline = _median(baselines)
    fit = None
    if baseline is not None:
        fit = fit_curve(
            baseline,
            [
                (float(lv["tokens"]), float(lv["quality"]))
                for lv in levels
                if lv["standard"] and lv["quality"] is not None
            ],
        )
    return {
        "runs": len(runs),
        "baseline": baseline,
        "levels": levels,
        "fit": {"baseline": baseline, **fit} if fit else None,
        "lines": lines,
    }


def best_value(models: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The cheapest model and level that reach the best measured quality, and the dearest.

    Over every model's standard level medians: the top quality, the cheapest point
    within 0.5 of it (by API-price cost when every such point has one, else by
    tokens) and the most expensive point at that quality, so the page and the CLI
    can say "the same quality for 1/60 of the price".
    """
    points = [
        {"model": m["model"], **level}
        for m in models
        for level in m.get("levels") or []
        if level.get("standard") and level.get("quality") is not None
    ]
    if not points:
        return None
    # The overall score when every point has one: it keeps ranking once bugs caught tops out.
    metric = "overall" if all(p.get("overall") is not None for p in points) else "quality"
    top = max(float(p[metric]) for p in points)
    near = [p for p in points if float(p[metric]) >= top - 0.5]
    by_cost = all(p.get("cost_usd") for p in near)
    key = (lambda p: float(p["cost_usd"])) if by_cost else (lambda p: float(p["tokens"]))
    cheap, dear = min(near, key=key), max(near, key=key)

    def brief(p: dict[str, Any]) -> dict[str, Any]:
        return {
            "model": p["model"],
            "level": p["name"],
            "quality": p["quality"],
            "overall": p.get("overall"),
            "tokens": p["tokens"],
            "cost_usd": p.get("cost_usd"),
        }

    times = key(dear) / key(cheap) if key(cheap) > 0 else None
    # The best point at half the price or less: what giving up a little quality saves.
    cheaper = [
        p for p in points if (p.get("cost_usd") if by_cost else True) and key(p) <= key(cheap) / 2
    ]
    alternative = max(cheaper, key=lambda p: (float(p[metric]), -key(p))) if cheaper else None
    return {
        "by": "cost" if by_cost else "tokens",
        "metric": metric,
        "top_quality": round(top, 1),
        "cheapest": brief(cheap),
        "dearest": brief(dear) if dear is not cheap else None,
        "times": round(times, 1) if times and dear is not cheap else None,
        "cheaper": brief(alternative) if alternative else None,
    }


def model_of(record: dict[str, Any]) -> str:
    """The model a record was written with (``default`` when the provider picked it)."""
    model = str(record.get("model") or "").strip()
    return model or "default"


def curve(
    *,
    target: str | None = None,
    model: str | None = None,
    engine: Any = None,
    records: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """The curve of every run (or one target's), plus one curve per model.

    ``levels``, ``fit`` and ``lines`` cover the runs of *model* when given, else
    all runs; ``models`` always lists every model with its own levels and fit, so
    a reader can compare them and pick a model and level pair.
    """
    runs = records if records is not None else load(target=target, engine=engine)
    # Other engines (Claude Code, CoverUp, Pynguin) have no levels; test-bench compares them.
    runs = [r for r in runs if str(r.get("engine") or "qasight") == "qasight"]
    by_model: dict[str, list[dict[str, Any]]] = {}
    for record in runs:
        by_model.setdefault(model_of(record), []).append(record)
    models = [
        {"model": name, **{k: v for k, v in _summary(group).items() if k != "lines"}}
        for name, group in sorted(by_model.items())
    ]
    chosen = by_model.get(model, []) if model else runs
    picked, picked_from = default_level()
    picked_model, _model_from = default_model()
    return {
        "target": target,
        "model": model,
        **_summary(chosen),
        "models": models,
        "best": best_value(models),
        "selected": picked,
        "selected_from": picked_from,
        "selected_model": picked_model,
        "level_definitions": describe_levels(),
        "step_definitions": describe_steps(),
        "score_parts": [
            {"id": key, "title": TITLES[key], "weight": weight} for key, weight in WEIGHTS.items()
        ],
    }


def predicted(fit: dict[str, Any] | None, tokens: float) -> float | None:
    """Quality the fitted curve expects at *tokens*."""
    if not fit or not fit.get("scale"):
        return None
    gap0 = 100.0 - float(fit["baseline"])
    return round(100.0 - gap0 * (1 + tokens / float(fit["scale"])) ** -float(fit["power"]), 1)


def read_jsonl(path: Path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()
