"""The probe brief: inputs writers skip, read from the code (from the missed-bug study)."""

from __future__ import annotations

from pathlib import Path

import pytest

from qasight.services.test_writing import levels, probe

SOURCE = """
import os
import re


class Bar:
    def __init__(self, iterable=None, total=None, disable=False, unit="it"):
        if disable:
            self.iterable = iterable
            return
        self.total = total

    @staticmethod
    def format_meter(n, total, elapsed, unit_scale=False, prefix=""):
        if unit_scale and total:
            total *= unit_scale
        if total is None:
            raise TypeError("total must be known")
        return prefix


def match(command):
    return "install" in command.script and re.match("ERROR: unknown \\"([a-z]+)\\"", command.output)


def paths():
    return os.environ["PATH"].split(os.pathsep)
"""


def test_analyze_reads_options_host_constants_markers_and_errors():
    found = probe.analyze(SOURCE)
    names = {f.name: f for f in found.functions}
    assert {"Bar.__init__", "Bar.format_meter"} <= set(names)
    meter = names["Bar.format_meter"]
    # Required inputs count too: the tqdm-4 bug needed total=None, a positional.
    assert [o.name for o in meter.options][:3] == ["n", "total", "elapsed"]
    assert ("total", "unit_scale") in meter.together
    assert "os.pathsep" in found.host and "os.environ" in found.host
    assert "install" in found.markers
    assert found.raises == ["TypeError"]


def test_pairs_put_options_read_together_first_with_odd_values():
    meter = next(f for f in probe.analyze(SOURCE).functions if f.name == "Bar.format_meter")
    first = probe.pairs(meter)[:4]
    assert {"total": "None", "unit_scale": "3 (a number, if it takes one)"} in first
    init = next(f for f in probe.analyze(SOURCE).functions if f.name == "Bar.__init__")
    combos = probe.pairs(init)
    assert {"disable": "True", "iterable": "a generator (no len())"} in combos
    assert all(len(c) == 2 for c in combos)  # exactly two options off their defaults


def test_edge_values_skip_the_default_and_stay_literal():
    assert '""' not in probe.edge_values("''")
    assert "0" not in probe.edge_values("0") and "None" in probe.edge_values("0")
    assert probe.edge_values("True")[0].startswith("3")
    assert probe.edge_values(probe.USUAL) == ["None", "0", '""']


def test_brief_text_names_every_kind_of_probe():
    text = probe.brief_text(probe.analyze(SOURCE))
    assert "options together" in text and "total=None, unit_scale=3" in text
    assert "near-miss" in text and "+, '" in text
    assert "monkeypatch" in text and "os.pathsep" in text
    assert "match=" in text
    assert probe.brief_text(probe.analyze("X = 1\n")) == ""
    assert probe.brief_text(probe.analyze("def broken(:\n")) == ""


def test_weak_raises_flags_any_exception_without_match(tmp_path: Path):
    if probe._ruff() is None:
        pytest.skip("ruff isn't installed here")
    tests = tmp_path / "test_x.py"
    tests.write_text(
        "import pytest\n\n\ndef f():\n    raise TypeError('x')\n\n\n"
        "def test_a():\n    with pytest.raises(TypeError):\n        f()\n\n\n"
        "def test_b():\n    with pytest.raises(TypeError, match='x'):\n        f()\n"
    )
    found = probe.weak_raises(tests)
    assert found is not None and [w["line"] for w in found] == [9]


def test_probe_is_in_no_level_and_joins_in_order():
    for level in levels.LEVELS:
        assert "probe" not in level.steps
    _name, steps = levels.resolve_steps("write", None)
    with_probe = levels.with_probe(steps)
    assert with_probe.index("probe") == with_probe.index("trust") + 1
    assert levels.resolve_steps("raise-bar", None)[1] == levels.LEVEL_STEP_IDS


def test_claude_code_probe_is_a_second_pass(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    from qasight.services.test_writing import engines

    (tmp_path / "bar.py").write_text(SOURCE)
    prompts: list[str] = []

    def fake_agent(exe, root, prompt, **_):
        prompts.append(prompt)
        out = root / "tests" / "test_bar_claude_code.py"
        out.write_text("def test_a():\n    assert True\n")
        return (
            None,
            {"usage": {"input_tokens": 10, "output_tokens": 5}, "total_cost_usd": 0.01},
            None,
        )

    monkeypatch.setattr(engines, "_agent", fake_agent)
    monkeypatch.setattr(
        "qasight.services.ai.providers.claude_code_provider.resolve_claude_cli", lambda: "claude"
    )
    ran = engines.claude_code(tmp_path, "bar.py", python="python", probe=True)
    assert ran.error is None and len(prompts) == 2
    assert "Probe pass" in prompts[1] and "os.pathsep" in prompts[1]
    assert ran.tokens == 30 and ran.cost_usd == pytest.approx(0.02)
    assert ran.info["probe"] == "done"


def test_bench_label_marks_the_probe():
    from qasight.services.test_writing.bench.solve import SolveOptions, _label

    assert _label(SolveOptions(solver="claude-code", agent_model="sonnet", probe=True)) == (
        "claude-code:sonnet+probe"
    )
    assert _label(SolveOptions(solver="pynguin", probe=True)) == "pynguin"
