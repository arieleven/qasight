"""``qasight write-tests``: levels, planted bugs, trust checks, the pipeline and the curve."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from sqlalchemy import create_engine
from typer.testing import CliRunner

from qasight.services.ai.provider_base import AiGenerationRequest, AiGenerationResult
from qasight.services.test_writing import checks, levels, store
from qasight.services.test_writing.context import (
    TargetError,
    extract_code,
    fenced,
    find_related_tests,
    imported_modules,
    load_target,
)
from qasight.services.test_writing.mutation import (
    BACKUP_SUFFIX,
    make_hard_mutants,
    make_mutants,
    planted,
    restore_leftover,
)
from qasight.services.test_writing.pipeline import Options, Pipeline
from qasight.services.test_writing.runner import Runner

pytestmark = pytest.mark.tier_fast

CART = '''"""A tiny cart."""


def line_total(price: float, qty: int) -> float:
    """Price times quantity; quantity must be at least 1."""
    if qty < 1:
        raise ValueError("qty must be >= 1")
    return price * qty


def is_free_shipping(total: float) -> bool:
    """Free shipping from 100 up."""
    return total >= 100
'''

FIRST = """import pytest

from shop.cart import is_free_shipping, line_total


def test_line_total():
    assert line_total(2.5, 2) == 5.0


def test_zero_qty():
    with pytest.raises(ValueError):
        line_total(1.0, 0)


def test_free_shipping_wrong():
    assert is_free_shipping(100) is False
"""

FIXED = FIRST.replace(
    "assert is_free_shipping(100) is False",
    "assert is_free_shipping(100) is True\n    assert is_free_shipping(99.99) is False",
)


class FakeModel:
    """Answers each prompt by its first words, like the real model would for that step."""

    provider_name = "claude_code"
    model = "fake"

    def __init__(self) -> None:
        self.prompts: list[str] = []

    def generate(self, request: AiGenerationRequest) -> AiGenerationResult:
        prompt = request.prompt
        self.prompts.append(prompt)
        if prompt.startswith("List the behaviours"):
            text = "1. line_total(2, 3) == 6\n2. free shipping from 100"
        elif prompt.startswith("These tests fail"):
            text = '```json\n{"doubts": []}\n```\n\n```python\n' + FIXED + "```"
        elif prompt.startswith("You are reviewing"):
            text = "- nothing checks a quantity of exactly 1"
        elif prompt.startswith("Write a pytest"):
            text = "Here you go:\n```python\n" + FIRST + "```"
        elif prompt.startswith("Each change below was planted, one at a time"):
            # The no-op check: call every uncaught change equivalent.
            ids = re.findall(r"^\[(\d+)\]", prompt, flags=re.M)
            listed = [{"id": int(i), "reason": "same result for every input"} for i in ids]
            text = "```json\n" + json.dumps({"equivalent": listed}) + "\n```"
        else:
            text = "```python\n" + FIXED + "```"
        return AiGenerationResult(
            text=text,
            provider="claude_code",
            model="fake",
            usage_input_tokens=100,
            usage_output_tokens=50,
            usage_cache_write_tokens=10,
            usage_cache_read_tokens=1000,
            cost_usd=0.002,
        )


@pytest.fixture
def project(tmp_path: Path) -> Path:
    (tmp_path / "shop").mkdir()
    (tmp_path / "shop" / "__init__.py").write_text("")
    (tmp_path / "shop" / "cart.py").write_text(CART)
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_cart_old.py").write_text(
        "from shop.cart import line_total\n\n\ndef test_old():\n    assert line_total(2.0, 3) == 6.0\n"
    )
    (tmp_path / "pyproject.toml").write_text('[tool.pytest.ini_options]\npythonpath = ["."]\n')
    return tmp_path


# --- levels -------------------------------------------------------------------


def test_levels_are_prefixes_of_one_order() -> None:
    quick, balanced, maxed = (
        levels.LEVELS_BY_NAME[n].steps for n in ("write", "review", "bug-hunt")
    )
    assert balanced[: len(quick)] == quick and maxed[: len(balanced)] == balanced
    raised = levels.LEVELS_BY_NAME["raise-bar"].steps
    assert raised[: len(maxed)] == maxed and raised == levels.LEVEL_STEP_IDS
    assert raised[-1] == "raise_bar" not in maxed
    assert "probe" in levels.STEP_IDS and "probe" not in raised
    assert levels.LEVEL_ENDS == {
        "trust": "write",
        "coverage": "review",
        "second_round": "bug-hunt",
        "raise_bar": "raise-bar",
    }


def test_resolve_steps() -> None:
    assert levels.resolve_steps("Quick", None) == ("write", levels.LEVELS_BY_NAME["write"].steps)
    assert levels.resolve_steps(None, None)[0] == "review"
    # The first names still work.
    assert levels.resolve_steps("max", None)[0] == "bug-hunt"
    assert levels.canonical("balanced") == "review" and levels.canonical("L3") == "L3"
    # --steps keeps the pipeline's order and always writes.
    assert levels.resolve_steps("max", "mutation,spec") == ("custom", ("spec", "write", "mutation"))
    with pytest.raises(levels.LevelError, match="unknown quality level"):
        levels.resolve_steps("ultra", None)
    with pytest.raises(levels.LevelError, match="unknown step"):
        levels.resolve_steps(None, "spec,magic")


# --- planted bugs ---------------------------------------------------------------


def test_mutants_are_stable_and_split_in_half() -> None:
    first = make_mutants(CART, salt="shop/cart.py")
    again = make_mutants(CART, salt="shop/cart.py")
    assert [m.description for m in first] == [m.description for m in again]
    assert [m.held_out for m in first] == [m.held_out for m in again]
    held = sum(m.held_out for m in first)
    assert abs(held - (len(first) - held)) <= 1
    kinds = {m.kind for m in first}
    assert {"compare", "return", "constant"} <= kinds
    assert any(m.description.endswith("< -> <=") for m in first)
    # Docstrings are never changed.
    assert all("Free shipping" in m.source for m in first)


def test_max_mutants_caps_the_sample() -> None:
    assert len(make_mutants(CART, max_mutants=3)) == 3


def test_planted_always_restores(tmp_path: Path) -> None:
    path = tmp_path / "m.py"
    path.write_text("x = 1\n")
    with pytest.raises(RuntimeError), planted(path, "x = 2"):
        assert path.read_text() == "x = 2\n"
        assert (tmp_path / f"m.py{BACKUP_SUFFIX}").is_file()
        raise RuntimeError("boom")
    assert path.read_text() == "x = 1\n"
    assert not (tmp_path / f"m.py{BACKUP_SUFFIX}").exists()


def test_restore_leftover_after_a_killed_run(tmp_path: Path) -> None:
    path = tmp_path / "m.py"
    path.write_text("x = 2  # mutant\n")
    (tmp_path / f"m.py{BACKUP_SUFFIX}").write_text("x = 1\n")
    assert restore_leftover(path) is True
    assert path.read_text() == "x = 1\n"
    assert restore_leftover(path) is False


# --- trust checks and doubts ------------------------------------------------------


def test_find_problems() -> None:
    source = """import pytest


def test_nothing():
    run()


@pytest.mark.skip(reason="later")
def test_skipped():
    assert 1 == 1


def test_constant():
    assert True


def test_swallow():
    try:
        assert f() == 2
    except Exception:
        pass


@pytest.mark.xfail(strict=True, reason="qasight-doubt: code returns 3")
def test_parked():
    assert f() == 2


def test_raises():
    with pytest.raises(ValueError):
        f(-1)
"""
    found = {(p.test, p.problem) for p in checks.find_problems(source)}
    assert ("test_nothing", "has no assertion") in found
    assert ("test_skipped", "is skipped") in found
    assert ("test_constant", "asserts a constant") in found
    assert ("test_swallow", "swallows an exception (except: pass)") in found
    assert not any(test in ("test_parked", "test_raises") for test, _ in found)


def test_park_marks_and_imports() -> None:
    source = '"""Doc."""\nfrom __future__ import annotations\n\n\ndef test_a():\n    assert f() == 2\n\n\ndef test_b():\n    assert 1\n'
    parked = checks.park(source, {"test_a": "intent says 2, code returns 3"})
    assert "import pytest" in parked
    assert parked.index("from __future__") < parked.index("import pytest")
    assert checks.doubts(parked) == [checks.Doubt("test_a", "intent says 2, code returns 3")]
    # Parking twice doesn't stack markers.
    assert checks.park(parked, {"test_a": "again"}).count("qasight-doubt") == 1


def test_extract_code_and_json() -> None:
    answer = 'Sure.\n```json\n{"doubts": [{"test": "t", "reason": "r"}]}\n```\n\n```python\nimport os\n\n\ndef test_x():\n    assert os.sep\n```\n'
    assert extract_code(answer).startswith("import os")
    assert json.loads(fenced(answer, "json")[0])["doubts"][0]["test"] == "t"
    assert extract_code("def test_y():\n    assert 1\n") is not None
    assert extract_code("no code here") is None


def test_target_rules(project: Path) -> None:
    with pytest.raises(TargetError, match="no such file"):
        load_target(project, "shop/nope.py")
    with pytest.raises(TargetError, match="test file"):
        load_target(project, "tests/test_cart_old.py")
    target = load_target(project, "shop/cart.py")
    assert target.module == "shop.cart"
    assert [p.name for p in find_related_tests(target)] == ["test_cart_old.py"]


# --- the pipeline -----------------------------------------------------------------


def test_quick_pipeline_end_to_end(project: Path) -> None:
    model = FakeModel()
    name, steps = levels.resolve_steps("write", None)
    with Runner(project) as runner:
        result = Pipeline(
            Options(target="shop/cart.py", root=project, level=name, steps=steps),
            writer=model,
            runner=runner,
        ).run()
    data = result.to_dict()

    out = project / "tests" / "test_cart_qasight.py"
    assert data["out"] == "tests/test_cart_qasight.py" and out.read_text() == FIXED
    # spec, write, one repair; the trust scan found nothing so it made no call. Then the
    # no-op check on the uncaught planted bugs, whose tokens stay off the curve.
    assert [p.split()[0] for p in model.prompts] == ["List", "Write", "These", "Each"]
    assert data["calls"] == 3
    assert data["tokens"] == {"input": 330, "output": 150, "cache_read": 3000, "total": 480}
    assert data["cost_usd"] == pytest.approx(0.006)
    assert data["judge_tokens"]["total"] == 160
    assert [(p["after"], p["level"]) for p in data["points"]] == [
        ("baseline", None),
        ("trust", "write"),
    ]
    assert data["points"][1]["tokens"] == 480
    # The judged changes leave the denominator at every point, the baseline too.
    judged = data["score"]["equivalent"]
    assert judged == len(data["equivalent"]) >= 1
    assert data["quality"] == 100.0 > data["quality_raw"]
    assert data["score"]["caught"] == data["score"]["mutants"]
    assert data["quality"] > data["baseline"]
    assert all(e["reason"] and e["change"] for e in data["equivalent"])
    assert data["doubts"] == [] and data["error"] is None
    # The target is untouched after all the planted bugs.
    assert (project / "shop" / "cart.py").read_text() == CART
    assert not list(project.rglob(f"*{BACKUP_SUFFIX}"))


def test_doubts_stay_red_unless_parked(project: Path) -> None:
    class Stubborn(FakeModel):
        def generate(self, request: AiGenerationRequest) -> AiGenerationResult:
            result = super().generate(request)
            if request.prompt.startswith("These tests fail"):
                text = (
                    '```json\n{"doubts": [{"test": "test_free_shipping_wrong", "reason": "docs say free from 100"}]}\n```\n'
                    "```python\n" + FIRST + "```"
                )
                return AiGenerationResult(
                    text=text, provider="claude_code", model="fake", usage_input_tokens=1
                )
            return result

    for park in (False, True):
        out = f"tests/test_cart_{park}.py"
        with Runner(project) as runner:
            data = (
                Pipeline(
                    Options(
                        target="shop/cart.py",
                        root=project,
                        level="custom",
                        steps=("write", "run_repair"),
                        out=out,
                        park_doubts=park,
                    ),
                    writer=Stubborn(),
                    runner=runner,
                )
                .run()
                .to_dict()
            )
        assert data["doubts"] == [
            {"test": "test_free_shipping_wrong", "reason": "docs say free from 100"}
        ]
        assert ("qasight-doubt" in (project / out).read_text()) is park


def test_refuses_to_overwrite(project: Path) -> None:
    from qasight.services.test_writing.pipeline import PipelineError

    (project / "tests" / "test_cart_qasight.py").write_text("# mine\n")
    with Runner(project) as runner, pytest.raises(PipelineError, match="already exists"):
        Pipeline(
            Options(target="shop/cart.py", root=project, level="write", steps=("write",)),
            writer=FakeModel(),
            runner=runner,
        ).run()


# --- the curve ----------------------------------------------------------------------


def _record(level: str, tokens: list[int], quality: list[float], baseline: float = 20.0) -> dict:
    names = [None, "quick", "balanced", "max"]
    points = [{"after": "baseline", "level": None, "tokens": 0, "quality": baseline}]
    points += [
        {"after": "x", "level": names[i + 1], "tokens": t, "quality": q}
        for i, (t, q) in enumerate(zip(tokens, quality, strict=True))
    ]
    return {
        "target": "shop/cart.py",
        "level": level,
        "baseline": baseline,
        "quality": quality[-1],
        "tokens": {"total": tokens[-1]},
        "points": points,
    }


def test_curve_medians_and_fit(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TESTO_WRITE_TESTS_QUALITY", "quick")
    engine = create_engine(f"sqlite:///{tmp_path / 'h.db'}")
    store.save(_record("max", [10_000, 30_000, 80_000], [60, 75, 82]), engine=engine)
    store.save(_record("max", [12_000, 34_000, 90_000], [64, 79, 86]), engine=engine)
    saved, problems = store.import_records(
        [
            json.dumps(
                _record("L3", [20_000], [70])
                | {"points": [{"after": "write", "level": None, "tokens": 20_000, "quality": 70}]}
            ),
            "",
            "not json",
            "[]",
        ],
        engine=engine,
    )
    assert saved == 1 and len(problems) == 2
    data = store.curve(engine=engine)
    by_name = {lv["name"]: lv for lv in data["levels"]}
    assert by_name["write"] == {
        "name": "write",
        "standard": True,
        "runs": 2,
        "tokens": 11_000,
        "quality": 62.0,
        "cost_usd": None,
        "overall": None,
        "components": None,
    }
    assert by_name["bug-hunt"]["quality"] == 84.0
    # The imported run's last point counts under its own level label.
    assert by_name["L3"]["standard"] is False
    assert [lv["name"] for lv in data["levels"]] == ["write", "review", "bug-hunt", "L3"]
    assert data["baseline"] == 20.0 and data["runs"] == 3
    assert data["fit"]["scale"] > 0 and data["fit"]["power"] > 0
    # The fitted curve passes near the medians and flattens below 100.
    assert abs(store.predicted(data["fit"], 11_000) - 62) < 4
    assert abs(store.predicted(data["fit"], 85_000) - 84) < 4
    assert store.predicted(data["fit"], 10**9) <= 100.0
    assert data["selected"] == "write"
    assert store.targets(engine=engine) == ["shop/cart.py"]


def test_one_curve_per_model(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    engine = create_engine(f"sqlite:///{tmp_path / 'h.db'}")
    store.save(
        _record("max", [10_000, 30_000, 80_000], [60, 75, 82]) | {"model": "haiku"},
        engine=engine,
    )
    store.save(
        _record("max", [20_000, 60_000, 160_000], [80, 92, 96]) | {"model": "opus"},
        engine=engine,
    )
    data = store.curve(engine=engine)
    assert [m["model"] for m in data["models"]] == ["haiku", "opus"]
    opus = data["models"][1]
    assert [(lv["name"], lv["quality"]) for lv in opus["levels"]] == [
        ("write", 80.0),
        ("review", 92.0),
        ("bug-hunt", 96.0),
    ]
    assert opus["fit"]["scale"] > 0 and "lines" not in opus
    # Filtered to one model, the top-level levels and lines are that model's.
    only = store.curve(engine=engine, model="haiku")
    assert only["runs"] == 1 and only["levels"][0]["quality"] == 60.0
    assert {line["model"] for line in only["lines"]} == {"haiku"}
    assert len(only["models"]) == 2
    # The default model: environment, else the UI pick, else the provider's own.
    assert store.default_model({"QASIGHT_WRITE_TESTS_MODEL": "sonnet"}) == (
        "sonnet",
        "QASIGHT_WRITE_TESTS_MODEL",
    )


def test_fit_needs_points_between_baseline_and_100() -> None:
    assert store.fit_curve(100.0, [(1000, 100.0)]) is None
    assert store.fit_curve(20.0, []) is None
    one = store.fit_curve(20.0, [(10_000, 60.0)])
    assert one == {"scale": 10_000.0, "power": 1.0}
    assert store.predicted({"baseline": 20.0, **one}, 10_000) == 60.0


# --- CLI and API -----------------------------------------------------------------------


def test_cli_plan_and_bad_level() -> None:
    from qasight.cli.app import app

    runner = CliRunner()
    result = runner.invoke(app, ["write-tests", "--plan", "--quality", "quick", "--json"])
    assert result.exit_code == 0, result.output
    assert [s["id"] for s in json.loads(result.output)["steps"]] == list(
        levels.LEVELS_BY_NAME["write"].steps
    )
    bad = runner.invoke(app, ["write-tests", "x.py", "--quality", "ultra", "--json"])
    assert bad.exit_code == 2
    assert "unknown quality level" in json.loads(bad.output)["error"]


def test_api_curve_and_level(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from qasight.repository.db_config import reset_engine_cache
    from qasight.services.ai.integration_settings import InMemoryAiSettingsStore
    from qasight_api.main import create_app
    from qasight_api.routes import test_writing as test_writing_routes

    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{tmp_path / 'history.db'}")
    monkeypatch.setenv("TESTO_API_TOKEN", "tok")
    monkeypatch.setenv("TESTO_AI_SETTINGS_PATH", "")
    for name in (
        "TESTO_AUTH",
        "TESTO_PROTECT_READS",
        "TESTO_WRITE_TESTS_QUALITY",
        "QASIGHT_WRITE_TESTS_QUALITY",
    ):
        monkeypatch.delenv(name, raising=False)
    reset_engine_cache()
    try:
        store.save(_record("max", [10_000, 30_000, 80_000], [60, 75, 82]))
        app = create_app()
        settings = InMemoryAiSettingsStore()
        # The route's own reference: an earlier test may have reloaded the dependencies module.
        app.dependency_overrides[test_writing_routes.get_ai_settings_store] = lambda: settings
        client = TestClient(app)
        body = client.get("/api/v1/ai/test-writing/curve").json()
        assert body["selected"] == "review" and body["targets"] == ["shop/cart.py"]
        assert [lv["name"] for lv in body["levels"]] == ["write", "review", "bug-hunt"]
        assert client.put("/api/v1/ai/test-writing/level", json={"level": "max"}).status_code == 401
        resp = client.put(
            "/api/v1/ai/test-writing/level",
            json={"level": "max"},
            headers={"Authorization": "Bearer tok"},
        )
        assert resp.status_code == 200, resp.text
        assert (
            resp.json()["selected"] == "bug-hunt"
            and settings.get().test_writing_level == "bug-hunt"
        )
        resp = client.put(
            "/api/v1/ai/test-writing/level",
            json={"level": "write", "model": "opus"},
            headers={"Authorization": "Bearer tok"},
        )
        assert resp.json()["selected_model"] == "opus"
        assert settings.get().test_writing_model == "opus"
        assert resp.json()["models"][0]["model"] == "default"
        assert (
            client.put(
                "/api/v1/ai/test-writing/level",
                json={"level": "ultra"},
                headers={"Authorization": "Bearer tok"},
            ).status_code
            == 422
        )
    finally:
        reset_engine_cache()


def test_api_engine_pick(monkeypatch: pytest.MonkeyPatch) -> None:
    from fastapi.testclient import TestClient

    from qasight.services.ai.integration_settings import InMemoryAiSettingsStore
    from qasight_api.main import create_app
    from qasight_api.routes import test_writing as test_writing_routes

    monkeypatch.setenv("TESTO_API_TOKEN", "tok")
    for name in (
        "TESTO_AUTH",
        "TESTO_PROTECT_READS",
        "QASIGHT_WRITE_TESTS_ENGINE",
        "QASIGHT_WRITE_TESTS_PROBE",
    ):
        monkeypatch.delenv(name, raising=False)
    app = create_app()
    settings = InMemoryAiSettingsStore()
    app.dependency_overrides[test_writing_routes.get_ai_settings_store] = lambda: settings
    client = TestClient(app)
    auth = {"Authorization": "Bearer tok"}

    body = client.get("/api/v1/ai/test-writing/engine").json()
    assert body["selected"] == "claude-code" and body["selected_from"] == "default"
    assert {e["id"] for e in body["engines"]} == {
        "claude-code",
        "qasight",
        "coverup",
        "pynguin",
        "hypothesis",
    }
    url = "/api/v1/ai/test-writing/engine"
    assert client.put(url, json={"engine": "qasight"}).status_code == 401

    resp = client.put(url, json={"engine": "qasight", "probe": True}, headers=auth)
    assert resp.status_code == 200, resp.text
    assert resp.json()["selected"] == "qasight" and resp.json()["probe"] is True
    assert settings.get().test_writing_engine == "qasight" and settings.get().test_writing_probe
    assert resp.json()["command"].endswith("--engine qasight --probe")

    # Probe alone leaves the engine; "default" clears it.
    client.put(url, json={"probe": False}, headers=auth)
    assert settings.get().test_writing_engine == "qasight" and not settings.get().test_writing_probe
    resp = client.put(url, json={"engine": "default"}, headers=auth)
    assert resp.json()["selected"] == "claude-code" and resp.json()["saved"] is None
    assert client.put(url, json={"engine": "nope"}, headers=auth).status_code == 422

    monkeypatch.setenv("QASIGHT_WRITE_TESTS_ENGINE", "pynguin")
    body = client.get(url).json()
    assert body["selected"] == "pynguin" and body["selected_from"] == "QASIGHT_WRITE_TESTS_ENGINE"


def test_a_failed_optional_step_is_skipped(project: Path) -> None:
    from qasight.services.ai.provider_base import AiProviderError

    class Refuses(FakeModel):
        def generate(self, request: AiGenerationRequest) -> AiGenerationResult:
            if request.prompt.startswith("You are reviewing"):
                raise AiProviderError("refused")
            return super().generate(request)

    name, steps = levels.resolve_steps("review", None)
    with Runner(project) as runner:
        data = (
            Pipeline(
                Options(target="shop/cart.py", root=project, level=name, steps=steps, judge=False),
                writer=Refuses(),
                runner=runner,
            )
            .run()
            .to_dict()
        )
    assert data["error"] is None
    assert any(n.startswith("reviewer skipped: refused") for n in data["notes"])
    assert [p["level"] for p in data["points"]][-1] == "review"


# --- mixed models, the harder bar, best value -------------------------------------

HARD_SOURCE = """def price(items, rate=0.2, floor=1):
    \"\"\"Sum the positive items, take off *rate*, never under *floor*.\"\"\"
    total = 0
    for item in items:
        total += item
    kept = [v for v in items if v > 0]
    if not kept:
        return 0
    net = round(total * (1 - rate), 2)
    return max(floor, int(net / 3)) or None
"""


def test_hard_mutants_are_a_second_stable_bar() -> None:
    first = make_mutants(HARD_SOURCE, salt="p.py")
    hard = make_hard_mutants(HARD_SOURCE, salt="p.py", avoid=[m.source for m in first])
    again = make_hard_mutants(HARD_SOURCE, salt="p.py", avoid=[m.source for m in first])
    assert [m.description for m in hard] == [m.description for m in again]
    assert all(m.tier == 2 for m in hard) and all(m.tier == 1 for m in first)
    # Never the same change as the first set, and indexes never clash with it.
    assert not {m.source for m in hard} & {m.source for m in first}
    assert not {m.index for m in hard} & {m.index for m in first}
    kinds = {m.kind for m in hard}
    assert {"boundary", "call", "rounding", "fallback", "filter", "branch", "arithmetic"} <= kinds
    described = {m.description for m in hard}
    assert "line 10: max() -> min()" in described and "line 9: drop round()" in described
    assert "line 6: drop the comprehension's `if`" in described
    held = sum(m.held_out for m in hard)
    assert abs(held - (len(hard) - held)) <= 1
    assert all("Sum the positive" in m.source for m in hard)


def test_imported_modules_give_multi_file_context(tmp_path: Path) -> None:
    (tmp_path / "shop").mkdir()
    (tmp_path / "shop" / "__init__.py").write_text("")
    (tmp_path / "shop" / "money.py").write_text("def cents(x):\n    return round(x * 100)\n")
    (tmp_path / "shop" / "tax.py").write_text("RATE = 0.17\n")
    (tmp_path / "shop" / "cart.py").write_text(
        "import json\nfrom .money import cents\nfrom shop import tax\n\n\ndef f():\n    return 1\n"
    )
    found = dict(imported_modules(load_target(tmp_path, "shop/cart.py")))
    assert set(found) == {"shop/money.py", "shop/tax.py"}
    assert "def cents" in found["shop/money.py"]


class Hunter(FakeModel):
    model = "hunter"


def test_mixed_models_send_the_hunting_steps_to_the_hunter(project: Path) -> None:
    writer, hunter = FakeModel(), Hunter()
    with Runner(project) as runner:
        result = Pipeline(
            Options(
                target="shop/cart.py",
                root=project,
                level="custom",
                steps=("spec", "write", "run_repair", "reviewer", "mutation"),
            ),
            writer=writer,
            hunter=hunter,
            runner=runner,
        ).run()
    data = result.to_dict()
    assert data["model"] == "fake+hunter"
    assert data["writer_model"] == "fake" and data["hunter_model"] == "hunter"
    # The writer writes, repairs and applies the review; the hunter critiques and judges.
    assert [p.split()[0] for p in writer.prompts][:2] == ["List", "Write"]
    assert any(p.startswith("You are reviewing") for p in hunter.prompts)
    assert not any(p.startswith("You are reviewing") for p in writer.prompts)
    assert any(p.startswith("A reviewer listed gaps") for p in writer.prompts)
    assert set(data["by_model"]) == {"fake", "hunter"}
    assert sum(u["tokens"] for u in data["by_model"].values()) == data["tokens"]["total"]


def test_raise_bar_loops_until_nothing_is_left(project: Path) -> None:
    model = FakeModel()
    with Runner(project) as runner:
        result = Pipeline(
            Options(
                target="shop/cart.py",
                root=project,
                level="custom",
                steps=("write", "run_repair", "raise_bar"),
                rounds=4,
                judge=False,
            ),
            writer=model,
            runner=runner,
        ).run()
    data = result.to_dict()
    bar = data["bar"]
    assert bar and bar[-1]["did"].startswith("stopped") or len(bar) == 4
    # The bar was raised to the harder set, and the tricky-inputs prompt was asked once.
    assert any(entry["bar"] == 2 for entry in bar)
    assert sum(p.startswith("Every planted bug is caught") for p in model.prompts) <= 1
    assert data["quality_hard"] is not None
    assert data["score"]["hard_mutants"] >= 1
    assert (project / "shop" / "cart.py").read_text() == CART


def test_second_round_stops_early_when_nothing_is_left(project: Path) -> None:
    model = FakeModel()
    with Runner(project) as runner:
        result = Pipeline(
            Options(
                target="shop/cart.py",
                root=project,
                level="custom",
                steps=("write", "second_round"),
                max_mutants=0,
                judge=False,
            ),
            writer=model,
            runner=runner,
        ).run()
    notes = {s.id: s.note for s in result.steps_run}
    assert notes["second_round"] == "skipped: nothing left to catch"
    assert not any(p.startswith("You are reviewing") for p in model.prompts)


def test_best_value_names_the_cheapest_way_to_the_top() -> None:
    def lv(name: str, tokens: int, quality: float, cost: float | None) -> dict[str, object]:
        return {"name": name, "standard": True, "runs": 1, "tokens": tokens, "quality": quality,
                "cost_usd": cost}  # fmt: skip

    models = [
        {"model": "haiku", "levels": [lv("write", 47_000, 93.1, 0.02), lv("bug-hunt", 230_000, 93.1, 0.08)]},
        {"model": "opus", "levels": [lv("write", 26_000, 93.1, 0.36), lv("bug-hunt", 354_000, 93.1, 4.97)]},
    ]  # fmt: skip
    best = store.best_value(models)
    assert best is not None and best["by"] == "cost" and best["top_quality"] == 93.1
    assert (best["cheapest"]["model"], best["cheapest"]["level"]) == ("haiku", "write")
    assert (best["dearest"]["model"], best["dearest"]["level"]) == ("opus", "bug-hunt")
    assert best["times"] == pytest.approx(248.5)
    # Without costs it goes by tokens.
    for m in models:
        for level in m["levels"]:  # type: ignore[attr-defined]
            level["cost_usd"] = None
    by_tokens = store.best_value(models)
    assert by_tokens is not None and by_tokens["by"] == "tokens"
    assert by_tokens["cheapest"]["model"] == "opus"
    assert store.best_value([]) is None


def test_split_mix() -> None:
    from qasight.cli.commands.write_tests import split_mix

    assert split_mix("haiku+sonnet") == ("haiku", "sonnet")
    assert split_mix("opus") == ("opus", None) and split_mix(None) == (None, None)


# --- the whole-suite assessment ------------------------------------------------

PRIVATE_SOURCE = '''"""Prices."""

_RATE = 2


def _scale(value, factor):
    return value * factor


def price(value):
    """Double the value."""
    return _scale(value, factor=_RATE)


def label(value):
    """'$' and the price."""
    return f"${price(value)}"
'''


def test_refactors_keep_behaviour_and_rename_privates() -> None:
    from qasight.services.test_writing.assess import refactors

    found = dict(refactors(PRIVATE_SOURCE))
    assert set(found) == {
        "reformatted",
        "functions reordered",
        "private names renamed",
        "private parameters renamed",
    }
    assert (
        "_scale_v2" in found["private names renamed"]
        and "_RATE_v2" in found["private names renamed"]
    )
    assert "factor_v2=" in found["private parameters renamed"]
    for text in found.values():
        scope: dict[str, object] = {}
        exec(compile(text, "<refactor>", "exec"), scope)  # noqa: S102 - our own source
        assert scope["price"](3) == 6 and scope["label"](1) == "$2"  # type: ignore[operator]


def test_code_checks_name_each_problem() -> None:
    from qasight.services.test_writing.assess import code_checks

    source = """import time
from shop.cart import line_total


def test_line_total_multiplies_price_by_quantity():
    assert line_total(2.0, 3) == 6.0


def test_x():
    for q in (1, 2):
        assert line_total(1.0, q)


def test_sleeps_before_checking_the_total():
    time.sleep(0.01)
    assert line_total(1.0, 1) is not None


def test_one_is_one_dollar_for_one_unit():
    assert line_total(1.0, 1) == 1.0


def test_two_is_two_dollars_for_one_unit():
    assert line_total(2.0, 1) == 2.0
"""
    result = code_checks(source)
    issues = result["issues"]
    assert issues["no_logic"] == ["test_x"]
    assert issues["says_what_it_checks"] == ["test_x"]
    assert issues["no_io_or_clock"] == ["test_sleeps_before_checking_the_total"]
    assert issues["real_assertions"] == ["test_sleeps_before_checking_the_total"]
    # Three tests that differ only in their values: one parametrized test.
    assert issues["no_copy_paste"] == [
        "test_line_total_multiplies_price_by_quantity",
        "test_one_is_one_dollar_for_one_unit",
        "test_two_is_two_dollars_for_one_unit",
    ]
    assert 0 < result["score"] < 100


def test_overall_scales_up_the_measured_parts() -> None:
    from qasight.services.test_writing.assess import WEIGHTS, overall

    assert sum(WEIGHTS.values()) == 100
    assert overall({"strength": 100.0, "code": 50.0, "lock_in": None}) == pytest.approx(87.5)
    assert overall({"lock_in": None}) is None


def test_unseen_mutants_are_new_kinds_and_all_held_out() -> None:
    from qasight.services.test_writing.mutation import make_unseen_mutants

    source = 'def f(a, b, d):\n    if a < b:\n        raise ValueError("no")\n    return d.get("k", 0) + sum(range(a))\n'
    unseen = make_unseen_mutants(source)
    kinds = {m.kind for m in unseen}
    assert {"exception", "default", "off-by-one", "operands"} <= kinds
    assert all(m.tier == 3 and m.held_out for m in unseen)


def test_assessment_scores_a_written_file_and_a_cemented_bug(project: Path) -> None:
    from qasight.services.test_writing.assess import Assessor
    from qasight.services.test_writing.mutation import make_hard_mutants, make_unseen_mutants

    out = project / "tests" / "test_cart_written.py"
    out.write_text(FIXED)
    target = project / "shop" / "cart.py"
    first = make_mutants(CART, salt="shop/cart.py")
    hard = make_hard_mutants(CART, salt="shop/cart.py", avoid=[m.source for m in first])
    unseen = make_unseen_mutants(CART, avoid=[m.source for m in [*first, *hard]])
    # The "fixed" code ships free shipping from 50: FIXED's tests assert 100, so they cement it.
    fixed = CART.replace("total >= 100", "total >= 50")
    with Runner(project) as runner:
        runner.volatile.update({target, out})
        result = Assessor(
            target_path=target, target_source=CART, test_file=out, related=[], runner=runner
        ).assess(
            held=[m for m in first if m.held_out],
            hard_held=[m for m in hard if m.held_out],
            unseen=unseen,
            fixed_source=fixed,
        )
    parts = result.components
    assert parts["strength"] is not None and parts["code"] is not None
    assert parts["refactor"] == 100.0 and parts["first"] is not None
    assert parts["lock_in"] == 0.0
    assert set(result.details["lock_in"]["locked_in"]) == {"test_free_shipping_wrong"}
    assert result.overall is not None and 0 < result.overall < 100
    assert target.read_text() == CART


def test_best_value_ranks_on_overall_and_names_a_cheaper_choice() -> None:
    def lv(name: str, quality: float, overall: float, cost: float) -> dict[str, object]:
        return {"name": name, "standard": True, "runs": 1, "tokens": 1000, "quality": quality,
                "cost_usd": cost, "overall": overall}  # fmt: skip

    models = [
        {"model": "haiku", "levels": [lv("raise-bar", 100.0, 80.0, 0.1)]},
        {"model": "sonnet", "levels": [lv("raise-bar", 100.0, 90.8, 1.0)]},
        {"model": "opus", "levels": [lv("raise-bar", 100.0, 92.3, 4.3)]},
    ]
    best = store.best_value(models)
    assert best is not None and best["metric"] == "overall"
    assert best["cheapest"]["model"] == "opus" and best["dearest"] is None
    assert best["cheaper"]["model"] == "sonnet"


def test_cli_assess_scores_without_a_model(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from qasight.cli.app import app

    (project / "tests" / "test_cart_written.py").write_text(FIXED)
    monkeypatch.chdir(project)
    result = CliRunner().invoke(
        app,
        ["write-tests", "shop/cart.py", "--assess", "tests/test_cart_written.py", "--json"],
    )
    assert result.exit_code == 0, result.output
    data = json.loads(result.output[result.output.index("{") :])
    assert data["target"] == "shop/cart.py" and data["overall"] is not None
    assert set(data["components"]) >= {"strength", "unseen", "refactor", "first", "code", "lean"}


# --- engines: existing tools plugged in -----------------------------------------


def test_engine_resolve_order() -> None:
    from qasight.services.test_writing import engines

    assert engines.resolve(None, {}, saved="") == "claude-code"
    assert engines.resolve(None, {}, pipeline_asked=True, saved="") == "qasight"
    assert engines.resolve(None, {engines.ENGINE_ENV: "Pynguin"}, saved="") == "pynguin"
    assert engines.resolve("coverup", {engines.ENGINE_ENV: "pynguin"}, saved="") == "coverup"
    with pytest.raises(engines.EngineError):
        engines.resolve("nope", {}, saved="")


def test_engine_picked_in_the_ui_comes_after_flags_and_env() -> None:
    from qasight.services.test_writing import engines

    assert engines.resolve_source(None, {}, saved="pynguin") == ("pynguin", engines.PICKED_IN_UI)
    # The flag, the variable and a pipeline-only option all beat the saved pick.
    assert engines.resolve("coverup", {}, saved="pynguin") == "coverup"
    assert engines.resolve(None, {engines.ENGINE_ENV: "qasight"}, saved="pynguin") == "qasight"
    assert engines.resolve(None, {}, pipeline_asked=True, saved="pynguin") == "qasight"
    with pytest.raises(engines.EngineError, match="Settings > Test writing"):
        engines.resolve(None, {}, saved="gone")


def test_probe_resolve_order() -> None:
    from qasight.services.test_writing import engines

    assert engines.resolve_probe(None, {}, saved=False) == (False, "default")
    assert engines.resolve_probe(None, {}, saved=True)[0] is True
    assert engines.resolve_probe(None, {engines.PROBE_ENV: "0"}, saved=True) == (
        False,
        engines.PROBE_ENV,
    )
    assert engines.resolve_probe(None, {engines.PROBE_ENV: "yes"}, saved=False)[0] is True
    assert engines.resolve_probe(False, {engines.PROBE_ENV: "1"}, saved=True) == (
        False,
        "--no-probe",
    )
    assert engines.resolve_probe(True, {}, saved=False) == (True, "--probe")


def test_describe_engines(monkeypatch: pytest.MonkeyPatch) -> None:
    from qasight.services.ai.integration_settings import AiIntegrationSettings
    from qasight.services.test_writing import engines

    monkeypatch.setattr(engines.shutil, "which", lambda name: None)
    monkeypatch.setenv("TESTO_CLAUDE_CLI", "/nowhere/claude")
    settings = AiIntegrationSettings(test_writing_engine="qasight", test_writing_probe=True)
    data = engines.describe(settings, env={})
    assert [e["id"] for e in data["engines"]] == [
        "claude-code",
        "qasight",
        "coverup",
        "pynguin",
        "hypothesis",
    ]
    by_id = {e["id"]: e for e in data["engines"]}
    assert by_id["qasight"]["ready"] and not by_id["coverup"]["ready"]
    assert "coverup" in by_id["coverup"]["not_ready_reason"]
    assert data["selected"] == "qasight" and data["selected_from"] == engines.PICKED_IN_UI
    assert data["probe"] is True
    assert data["command"] == "qasight write-tests src/your_module.py --engine qasight --probe"
    # The environment wins over the UI, and the page says so.
    env_data = engines.describe(settings, env={engines.ENGINE_ENV: "pynguin"})
    assert env_data["selected"] == "pynguin" and env_data["selected_from"] == engines.ENGINE_ENV
    assert env_data["saved"] == "qasight" and env_data["engine_overridden"] is True
    # qasight.yaml's settings: {write_tests: {engine, probe}} land in the old TESTO_ names.
    yaml_data = engines.describe(
        settings, env={"TESTO_WRITE_TESTS_ENGINE": "coverup", "TESTO_WRITE_TESTS_PROBE": "0"}
    )
    assert yaml_data["selected"] == "coverup" and yaml_data["probe"] is False
    assert "write_tests: {engine: coverup, probe: false}" in yaml_data["yaml"]


def test_cli_uses_the_engine_and_probe_picked_in_the_ui(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from qasight.cli.app import app
    from qasight.cli.commands import write_tests as cmd
    from qasight.services.ai.integration_settings import (
        AiIntegrationSettings,
        FileBackedAiSettingsStore,
    )

    settings_path = project / "ai-settings.json"
    FileBackedAiSettingsStore(settings_path).update(
        **AiIntegrationSettings(test_writing_engine="pynguin", test_writing_probe=True).__dict__
    )
    monkeypatch.setenv("TESTO_AI_SETTINGS_PATH", str(settings_path))
    for name in ("QASIGHT_WRITE_TESTS_ENGINE", "QASIGHT_WRITE_TESTS_PROBE", "TESTO_AI_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(project)
    seen: dict[str, object] = {}

    def fake_run(engine: str, target: str, **kwargs: object) -> dict[str, object]:
        seen.update(kwargs, engine=engine)
        return {"engine": engine, "tests_files": [], "written": []}

    monkeypatch.setattr(cmd, "_run_engine", fake_run)
    runner = CliRunner()
    result = runner.invoke(app, ["write-tests", "shop/cart.py", "--json"])
    assert result.exit_code == 0, result.output
    assert seen["engine"] == "pynguin" and seen["probe"] is True
    result = runner.invoke(app, ["write-tests", "shop/cart.py", "--no-probe", "--json"])
    assert seen["probe"] is False

    listed = runner.invoke(app, ["write-tests", "--engines", "--json"])
    assert listed.exit_code == 0, listed.output
    data = json.loads(listed.output[listed.output.index("{") :])
    assert data["selected"] == "pynguin" and data["probe"] is True


def test_coverup_never_runs_without_its_own_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from qasight.services.test_writing import engines

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    ran = engines.coverup(tmp_path, "x.py")
    assert ran.error and "API" in ran.error and not ran.tests


def test_merge_suites_keeps_every_test_once() -> None:
    from qasight.services.test_writing.merge import merge_suites

    one = (
        "from __future__ import annotations\nimport pytest\nfrom shop.cart import line_total\n\n"
        "def helper():\n    return 1\n\ndef test_a():\n    assert line_total(1.0, 1) == 1.0\n"
    )
    two = (
        "import pytest\nfrom shop.cart import line_total\n\ndef helper():\n    return 2\n\n"
        "def test_a():\n    assert line_total(2.0, 1) == 2.0\n\ndef test_b():\n    assert True\n"
    )
    merged = merge_suites([one, "def broken(:\n", two])
    assert merged is not None
    assert merged.startswith("from __future__ import annotations\n")
    assert merged.count("import pytest") == 1
    assert "return 1" in merged and "return 2" not in merged
    assert "def test_a()" in merged and "def test_a_d3()" in merged and "def test_b()" in merged
    compile(merged, "merged.py", "exec")
    assert merge_suites(["def broken(:\n"]) is None
    assert merge_suites(["x = 1\n"]) is None


def test_cli_engine_writes_scores_and_records(
    project: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from qasight.cli.app import app
    from qasight.services.test_writing import engines, store

    def fake_claude_code(root, target, *, python, model, **_):
        out = root / "tests" / "test_cart_claude_code.py"
        out.write_text(FIXED)
        return engines.EngineRun(
            "claude-code", tests=[out], tokens=1234, cost_usd=0.02, model=model
        )

    saved: list[dict] = []
    monkeypatch.setattr(engines, "claude_code", fake_claude_code)
    monkeypatch.setattr(store, "save", lambda record, **_: saved.append(record) or record["id"])
    monkeypatch.delenv(engines.ENGINE_ENV, raising=False)
    monkeypatch.chdir(project)
    result = CliRunner().invoke(app, ["write-tests", "shop/cart.py", "--model", "haiku", "--json"])
    assert result.exit_code == 0, result.output
    data = json.loads(result.stdout[result.stdout.index("{") :])
    assert data["engine"] == "claude-code" and data["model"] == "claude-code:haiku"
    assert data["tests_files"] == ["tests/test_cart_claude_code.py"]
    assert data["written"] and data["overall"] is not None and data["score_version"]
    assert saved and saved[0]["id"] == data["id"]


def test_cli_engine_error_exits_infra(project: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from qasight.cli.app import app

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.chdir(project)
    result = CliRunner().invoke(app, ["write-tests", "shop/cart.py", "--engine", "coverup"])
    assert result.exit_code == 3, result.output
    assert "API_KEY" in result.output


def test_curve_leaves_other_engines_out() -> None:
    from qasight.services.test_writing import store

    ours = {"id": "a", "level": "write", "model": "haiku", "tokens": {"total": 10}, "quality": 90.0}
    theirs = {**ours, "id": "b", "engine": "claude-code", "level": "claude-code"}
    data = store.curve(records=[ours, theirs])
    assert [m["model"] for m in data["models"]] == ["haiku"]


def test_drafts_are_asked_for_and_merged(project: Path) -> None:
    model = FakeModel()
    name, steps = levels.resolve_steps("write", None)
    with Runner(project) as runner:
        result = Pipeline(
            Options(target="shop/cart.py", root=project, level=name, steps=steps, drafts=3),
            writer=model,
            runner=runner,
        ).run()
    writes = [p for p in model.prompts if p.startswith("Write a pytest")]
    assert len(writes) == 3 and "Draft 3: take a different angle" in writes[2]
    write_step = next(s for s in result.to_dict()["steps_run"] if s["id"] == "write")
    assert "merged 3 draft(s)" in write_step["note"]


def test_probe_step_hands_the_writer_the_brief(project: Path) -> None:
    model = FakeModel()
    name, steps = levels.resolve_steps("write", None)
    with Runner(project) as runner:
        result = Pipeline(
            Options(
                target="shop/cart.py", root=project, level=name, steps=levels.with_probe(steps)
            ),
            writer=model,
            runner=runner,
        ).run()
    probes = [p for p in model.prompts if p.startswith("Probe pass")]
    assert len(probes) == 1 and "odd values" in probes[0]
    step = next(s for s in result.to_dict()["steps_run"] if s["id"] == "probe")
    assert step["calls"] >= 1 and "brief" in step["note"]
