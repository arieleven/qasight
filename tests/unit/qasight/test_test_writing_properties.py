"""Hypothesis as a test-writing engine: ghostwriter, pinned settings, Claude property pass."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

from qasight.services.test_writing import engines, properties

SOURCE = '''
def first_word(text: str) -> str:
    """The first word of text."""
    return text.split()[0]


def shout(text: str) -> str:
    return text.upper()
'''


@pytest.mark.parametrize(
    ("target", "module"),
    [
        ("mod.py", "mod"),
        ("pkg/mod.py", "pkg.mod"),
        ("src/pkg/mod.py", "pkg.mod"),
        ("pkg/__init__.py", "pkg"),
    ],
)
def test_module_name(target: str, module: str):
    assert properties.module_name(target) == module


def test_pin_adds_settings_once_and_keeps_own_settings():
    source = (
        "from __future__ import annotations\n"
        "from hypothesis import given, settings, strategies as st\n\n\n"
        "@given(st.text())\n"
        "def test_a(s):\n    assert s == s\n\n\n"
        "@settings(max_examples=5)\n"
        "@given(st.text())\n"
        "def test_b(s):\n    assert s == s\n\n\n"
        "class TestC:\n"
        "    @given(st.integers())\n"
        "    def test_c(self, n):\n        assert n == n\n\n\n"
        "def test_plain():\n    assert True\n"
    )
    pinned = properties.pin(source)
    assert pinned.count("@_qasight_settings") == 2
    assert pinned.startswith("from __future__ import annotations\n")
    assert "    @_qasight_settings\n    @given(st.integers())" in pinned
    assert "@settings(max_examples=5)\n@given" in pinned
    assert properties.pin(pinned) == pinned
    compile(pinned, "t.py", "exec")
    assert "\n\n\n\n" not in pinned


def test_pin_leaves_files_without_given_alone():
    assert properties.pin("def test_a():\n    assert True\n") == "def test_a():\n    assert True\n"
    assert properties.pin("def broken(:\n") == "def broken(:\n"


def test_drop_tests_takes_out_decorators_too():
    source = "import x\n\n\n@a\n@b\ndef test_one():\n    pass\n\n\ndef test_two():\n    pass\n"
    left = properties.drop_tests(source, {"test_one"})
    assert "test_one" not in left and "@a" not in left and "def test_two" in left


def test_ensure_never_installs_into_a_users_environment(monkeypatch, tmp_path: Path):
    calls: list[list[str]] = []

    def fake(python, args, cwd, timeout_s):
        calls.append(args)
        return 1, "", "No module named hypothesis"

    monkeypatch.setattr(properties, "_python", fake)
    why = properties.ensure("py", tmp_path, install=False)
    assert why and "pip install 'hypothesis[cli]'" in why
    assert not any("pip" in a for a in calls)
    properties.ensure("py", tmp_path, install=True)
    assert any(args[:2] == ["-m", "pip"] for args in calls)


def test_hypothesis_engine_keeps_passing_tests_and_lists_crashes(tmp_path: Path):
    pytest.importorskip("hypothesis.extra.ghostwriter")
    (tmp_path / "words.py").write_text(SOURCE)
    ran = engines.hypothesis(tmp_path, "words.py", python=sys.executable)
    assert ran.error is None, ran.error
    text = ran.tests[0].read_text()
    assert "test_fuzz_shout" in text and "test_fuzz_first_word" not in text
    assert "@_qasight_settings" in text
    assert "IndexError" in ran.info["failing_on_current"]["test_fuzz_first_word"]
    assert engines.ENGINES_BY_ID["hypothesis"].uses_model is False


def test_hypothesis_engine_reports_a_missing_install(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(properties, "ensure", lambda *a, **k: "Hypothesis isn't installed")
    ran = engines.hypothesis(tmp_path, "words.py", python="py")
    assert ran.error == "Hypothesis isn't installed" and not ran.tests


def test_claude_code_properties_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    (tmp_path / "words.py").write_text(SOURCE)
    prompts: list[str] = []

    def fake_agent(exe, root, prompt, **_):
        prompts.append(prompt)
        out = root / "tests" / "test_words_claude_code.py"
        body = "def test_a():\n    assert True\n"
        if len(prompts) == 2:
            body = (
                "from hypothesis import given, strategies as st\n\n\n"
                "@given(st.text(min_size=1).filter(str.split))\n"
                "def test_first_word_is_in_text(s):\n    assert s.split()[0] in s\n"
            )
        out.write_text(body)
        return None, {"usage": {"output_tokens": 5}, "result": "One property may be a bug."}, None

    monkeypatch.setattr(engines, "_agent", fake_agent)
    monkeypatch.setattr(
        engines, "properties_brief", lambda *a, **k: ("\nSKELETON test_fuzz_shout\n", None)
    )
    monkeypatch.setattr(
        "qasight.services.ai.providers.claude_code_provider.resolve_claude_cli", lambda: "claude"
    )
    ran = engines.claude_code(tmp_path, "words.py", python="python", properties=True)
    assert len(prompts) == 2 and "property pass" in prompts[1]
    assert "SKELETON test_fuzz_shout" in prompts[1]
    assert ran.info["properties"] == "done" and "bug" in ran.info["properties_note"]
    assert "@_qasight_settings" in ran.tests[0].read_text()


def test_claude_code_properties_skips_without_hypothesis(tmp_path, monkeypatch):
    (tmp_path / "words.py").write_text(SOURCE)
    prompts: list[str] = []

    def fake_agent(exe, root, prompt, **_):
        prompts.append(prompt)
        (root / "tests" / "test_words_claude_code.py").write_text("def test_a():\n    pass\n")
        return None, {}, None

    monkeypatch.setattr(engines, "_agent", fake_agent)
    monkeypatch.setattr(properties, "ensure", lambda *a, **k: "Hypothesis isn't installed")
    monkeypatch.setattr(
        "qasight.services.ai.providers.claude_code_provider.resolve_claude_cli", lambda: "claude"
    )
    ran = engines.claude_code(tmp_path, "words.py", python="python", properties=True)
    assert len(prompts) == 1 and ran.info["properties"] == "Hypothesis isn't installed"
    assert ran.error is None


def test_bench_labels_and_solvers():
    from qasight.services.test_writing.bench.solve import SOLVERS, SolveOptions, _label

    assert "hypothesis" in SOLVERS
    assert _label(SolveOptions(solver="hypothesis")) == "hypothesis"
    opts = SolveOptions(solver="claude-code", agent_model="sonnet", probe=True, properties=True)
    assert _label(opts) == "claude-code:sonnet+probe+properties"
    assert _label(SolveOptions(solver="pynguin", properties=True)) == "pynguin"


def test_write_tests_properties_needs_claude_code(tmp_path, monkeypatch):
    from typer.testing import CliRunner

    from qasight.cli.app import app

    (tmp_path / "words.py").write_text(SOURCE)
    monkeypatch.chdir(tmp_path)
    result = CliRunner().invoke(
        app, ["write-tests", "words.py", "--engine", "hypothesis", "--properties", "--json"]
    )
    assert result.exit_code == 2
    assert "claude-code" in result.output
