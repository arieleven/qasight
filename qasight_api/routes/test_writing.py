"""The cost and quality curve of ``qasight write-tests``, and the level picked on it.

``GET /api/v1/ai/test-writing/curve`` returns what the CLI's ``--curve`` prints
(:func:`qasight.services.test_writing.store.curve`). ``PUT
/api/v1/ai/test-writing/level`` saves the level (and model) picked on the curve
with the other AI settings, where ``qasight write-tests`` reads them when no
``--quality`` or ``--model`` is given. It sits under ``/api/v1/ai/`` so, like
the other AI settings, only an admin can change it.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from qasight.services.ai.integration_settings import InMemoryAiSettingsStore
from qasight.services.test_writing.levels import canonical
from qasight_api.dependencies import get_ai_settings_store
from qasight_api.models import WriteTestsCurveResponse, WriteTestsLevelRequest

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
