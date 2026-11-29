"""What a test result ran on: hardware, cluster, node, protocol... as one flat dict.

A run's environment (``--env hardware=gen4``, ``TESTO_ENV``; see
:mod:`~qasight.services.run_environment`) says what the whole run ran on. System
tests often need more: one run spreads its tests over several nodes or devices, so
a single test can say where it ran too. A test result's **dimensions** are, later
ones winning on the same key:

1. the run's environment;
2. the key a ``qasight.yaml`` stage held with ``resources: {per: stage}``, as
   ``<pool>=<item>`` (recorded on the stage, :mod:`qasight.engine.executor`);
3. the test's own labels named in :data:`HARDWARE_LABELS` (``hardware``, ``node``,
   ``cluster``, ...) or starting with ``env.`` (``env.protocol=nfs4`` is
   ``protocol=nfs4``). JUnit writers put them in a ``<testcase>``'s
   ``<properties>``: pytest's ``record_property("node", "node-07")``, and the
   pytest plugin adds ``env.<pool>=<item>`` for a key leased ``per: test`` or
   ``per: worker``.

Every view that splits results by what they ran on (flaky detection, the
hardware report, the matrix, performance baselines) reads them here, so they
agree. ``--where KEY=VALUE`` filters use :func:`parse_where` and :func:`matches`.
"""

from __future__ import annotations

import fnmatch
from collections.abc import Iterable, Mapping
from typing import Any

from qasight.history.views import CompletedRunView
from qasight.services import run_environment

# Test labels that say which machine a test ran on. Lower-case; ``env.*`` labels count too.
HARDWARE_LABELS = frozenset(
    {
        "hardware",
        "cluster",
        "node",
        "machine",
        "server",
        "device",
        "rack",
        "gpu",
        "nic",
        "disk",
        "drive",
        "firmware",
        "hw",
    }
)
ENV_LABEL_PREFIX = "env."
_MAX_DIMS = 16


class InvalidWhere(ValueError):
    """A ``--where`` filter that can't be read (no ``=``, or an empty key)."""


def case_dims(case: Mapping[str, Any]) -> dict[str, str]:
    """The dimensions a test result's own labels name (``node``, ``env.protocol``...)."""
    out: dict[str, str] = {}
    for label in case.get("labels") or ():
        if not isinstance(label, Mapping):
            continue
        name = str(label.get("name") or "").strip().lower()
        value = str(label.get("value") or "").strip()
        if not name or not value:
            continue
        if name.startswith(ENV_LABEL_PREFIX):
            name = name[len(ENV_LABEL_PREFIX) :]
        elif name not in HARDWARE_LABELS:
            continue
        pairs = run_environment.from_pairs([f"{name}={value}"])
        out.update(pairs)
    return out


def stage_dims(run: CompletedRunView) -> dict[str, dict[str, str]]:
    """``stage name -> {pool: item}`` for the stages that held a resource key."""
    out: dict[str, dict[str, str]] = {}
    for stage in run.stage_health or ():
        resource = stage.get("resource")
        if not isinstance(resource, Mapping):
            continue
        pool, item = str(resource.get("pool") or ""), str(resource.get("item") or "")
        if pool and item and (pairs := run_environment.from_pairs([f"{pool}={item}"])):
            out[str(stage.get("name") or "")] = pairs
    return out


def run_dims(run: CompletedRunView) -> dict[str, str]:
    """What the whole run ran on: its environment plus the keys its stages held."""
    dims = run_environment.parse(run.environment)
    for pairs in stage_dims(run).values():
        for key, value in pairs.items():
            dims.setdefault(key, value)
    return dims


def test_dims(
    run: CompletedRunView,
    case: Mapping[str, Any],
    *,
    stages: Mapping[str, Mapping[str, str]] | None = None,
) -> dict[str, str]:
    """Everything one test result ran on (see the module docstring for the order)."""
    dims = run_environment.parse(run.environment)
    held = stages if stages is not None else stage_dims(run)
    dims.update(held.get(str(case.get("stage") or ""), {}))
    dims.update(case_dims(case))
    return dict(sorted(dims.items())[:_MAX_DIMS])


def canonical(dims: Mapping[str, str]) -> str:
    """``"hardware=gen4, node=node-07"``: keys sorted, so equal dims compare equal as strings."""
    return ", ".join(f"{k}={v}" for k, v in sorted(dims.items()))


def parse_where(pairs: Iterable[str]) -> dict[str, tuple[str, ...]]:
    """``["hardware=gen4,gen5", "node=node-0*"]`` as ``{key: (allowed values or globs)}``.

    Values after ``=`` split on commas (any of them matches); ``*`` and ``?`` are
    globs. Raises :class:`InvalidWhere` for a pair without ``=`` or a key.
    """
    out: dict[str, tuple[str, ...]] = {}
    for pair in pairs:
        key, sep, value = pair.partition("=")
        key = key.strip().lower()
        if key.startswith(ENV_LABEL_PREFIX):
            key = key[len(ENV_LABEL_PREFIX) :]
        values = tuple(v.strip() for v in value.split(",") if v.strip())
        if not sep or not key or not values:
            raise InvalidWhere(f"expected KEY=VALUE, got {pair!r}")
        out[key] = out.get(key, ()) + values
    return out


def parse_where_query(raw: str | None) -> dict[str, tuple[str, ...]]:
    """An API ``where`` query value: ``"hardware=gen4;node=node-07"`` (``;`` between keys)."""
    text = (raw or "").strip()
    return parse_where([p for p in text.split(";") if p.strip()]) if text else {}


def matches(dims: Mapping[str, str], where: Mapping[str, Iterable[str]]) -> bool:
    """True when ``dims`` has every key in ``where`` with one of its values (globs allowed)."""
    for key, allowed in where.items():
        value = dims.get(key)
        if value is None:
            return False
        if not any(fnmatch.fnmatchcase(value.lower(), a.lower()) for a in allowed):
            return False
    return True


def where_label(where: Mapping[str, Iterable[str]]) -> str:
    """``"hardware=gen4,gen5; node=node-07"`` for headings and JSON."""
    return "; ".join(f"{k}={','.join(v)}" for k, v in where.items())


def run_matches(run: CompletedRunView, where: Mapping[str, Iterable[str]]) -> bool:
    """True when the run ran where ``where`` says, or at least one of its tests did.

    The run's own environment and stage keys decide when they name every key in
    ``where``; otherwise (``node`` is recorded per test) its tests are read.
    """
    if not where:
        return True
    dims = run_dims(run)
    if all(key in dims for key in where):
        return matches(dims, where)
    from qasight.history.cases import cases_for_run

    held = stage_dims(run)
    return any(
        matches(test_dims(run, case, stages=held), where) for case in cases_for_run(run).values()
    )
