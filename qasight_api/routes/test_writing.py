"""The cost and quality curve of ``qasight write-tests``, and the level picked on it.

``GET /api/v1/ai/test-writing/curve`` returns what the CLI's ``--curve`` prints
(:func:`qasight.services.test_writing.store.curve`). ``PUT
/api/v1/ai/test-writing/level`` saves the level (and model) picked on the curve
with the other AI settings, where ``qasight write-tests`` reads them when no
``--quality`` or ``--model`` is given. It sits under ``/api/v1/ai/`` so, like
the other AI settings, only an admin can change it.

``GET /api/v1/ai/test-writing/engine`` lists the engines (``--engine``) with a
quick check of whether each can run on this machine, and ``PUT`` saves the engine
and the probe switch (``--probe``) that ``qasight write-tests`` uses when neither
a flag nor ``QASIGHT_WRITE_TESTS_ENGINE`` / ``QASIGHT_WRITE_TESTS_PROBE`` says.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from qasight.services.ai.integration_settings import InMemoryAiSettingsStore
from qasight.services.test_writing.levels import canonical
from qasight_api.dependencies import get_ai_settings_store
from qasight_api.models import (
    WriteTestsCurveResponse,
    WriteTestsEngineRequest,
    WriteTestsEngineResponse,
    WriteTestsLevelRequest,
)

router = APIRouter(prefix="/api/v1/ai/test-writing", tags=["ai"])


def _curve(
    target: str | None, model: str | None, store: InMemoryAiSettingsStore
) -> WriteTestsCurveResponse:
    from qasight.services.test_writing import store as tw_store

    data = tw_store.curve(target=target or None, model=model or None)
    settings = store.get()
    picked = canonical(settings.test_writing_level)
    if data["selected_from"] in ("default",) and picked:
        data["selected"], data["selected_from"] = picked, "the level picked on the curve in the UI"
    if settings.test_writing_model:
        data["selected_model"] = settings.test_writing_model
    data["targets"] = tw_store.targets()
    return WriteTestsCurveResponse.model_validate(data)


@router.get("/curve", response_model=WriteTestsCurveResponse)
def get_curve(
    target: str | None = Query(None, max_length=1024, description="Only runs on this file."),
    model: str | None = Query(None, max_length=200, description="Only runs with this model."),
    store: InMemoryAiSettingsStore = Depends(get_ai_settings_store),
) -> WriteTestsCurveResponse:
    return _curve(target, model, store)


@router.put("/level", response_model=WriteTestsCurveResponse)
def put_level(
    body: WriteTestsLevelRequest,
    target: str | None = Query(None, max_length=1024),
    model: str | None = Query(None, max_length=200),
    store: InMemoryAiSettingsStore = Depends(get_ai_settings_store),
) -> WriteTestsCurveResponse:
    changes: dict[str, str] = {"test_writing_level": canonical(body.level)}
    if body.model is not None:
        changes["test_writing_model"] = "" if body.model == "default" else body.model.strip()
    store.update(**changes)
    return _curve(target, model, store)


def _engines(store: InMemoryAiSettingsStore) -> WriteTestsEngineResponse:
    from qasight.services.test_writing import engines

    data = engines.describe(store.get())
    return WriteTestsEngineResponse.model_validate(data)


@router.get("/engine", response_model=WriteTestsEngineResponse)
def get_engine(
    store: InMemoryAiSettingsStore = Depends(get_ai_settings_store),
) -> WriteTestsEngineResponse:
    return _engines(store)


@router.put("/engine", response_model=WriteTestsEngineResponse)
def put_engine(
    body: WriteTestsEngineRequest,
    store: InMemoryAiSettingsStore = Depends(get_ai_settings_store),
) -> WriteTestsEngineResponse:
    changes: dict[str, str | bool] = {}
    if body.engine is not None:
        changes["test_writing_engine"] = "" if body.engine == "default" else body.engine
    if body.probe is not None:
        changes["test_writing_probe"] = body.probe
    if changes:
        store.update(**changes)
    return _engines(store)
