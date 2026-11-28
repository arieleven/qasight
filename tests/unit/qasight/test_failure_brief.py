"""Rule-based failure briefs (qasight/services/failure_brief.py)."""

from __future__ import annotations

from qasight.services.failure_brief import (
    build_brief,
    collapse_repeats,
    compact_log,
    fold_frames,
    group_id,
    parse_frames,
)

PYTEST_TRACE = """def test_total():
>       assert Cart(["pear", "apple"]).total() == 4

tests/test_cart.py:7:
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _
app/cart.py:9: in total
    return sum(self._price(i) for i in self.items)
.venv/lib/python3.13/site-packages/requests/api.py:73: in get
    return request("get", url, params=params, **kwargs)
.venv/lib/python3.13/site-packages/requests/sessions.py:589: in request
    resp = self.send(prep, **send_kwargs)
.venv/lib/python3.13/site-packages/requests/adapters.py:700: in send
    raise ConnectionError(e, request=request)
_ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _ _

self = <app.cart.Cart object at 0x7f>, item = 'apple'

    def _price(self, item):
        prices = load()
        if item not in prices:
>           raise ValueError(f"no price for {item!r}")
E           ValueError: no price for 'apple'

app/cart.py:14: ValueError"""


def test_log_keeps_the_tail_and_the_first_error_not_just_the_head() -> None:
    lines = ["$ pytest -q"] + [f"Collecting pkg-{i}" for i in range(2000)]
    lines += ["tests/test_cart.py F", "E   ValueError: no price", "=== 1 failed in 0.3s ==="]
    text, stats = compact_log("\n".join(lines), max_chars=600)
    assert len(text) <= 600
    assert text.startswith("$ pytest -q")  # the command
    assert "E   ValueError: no price" in text  # the first causal error
    assert text.rstrip().endswith("=== 1 failed in 0.3s ===")  # the summary at the end
    assert "lines omitted" in text and stats["log_lines_omitted"] > 1900


def test_repeated_lines_collapse_with_a_count() -> None:
    lines, dropped = collapse_repeats(["a", "retrying", "retrying", "retrying", "b"])
    assert lines == ["a", "retrying  [x 3]", "b"] and dropped == 2
    text, stats = compact_log("x\n" * 500 + "Error: boom", max_chars=10_000)
    assert text == "x  [x 500]\nError: boom" and stats["repeated_lines"] == 499


def test_zero_error_summaries_are_not_the_first_error() -> None:
    log = (
        "start\n" + "noise\n" * 300 + "0 errors, 0 failed\n" + "more\n" * 300 + "AssertionError: x"
    )
    text, _ = compact_log(log, max_chars=300)
    assert "AssertionError: x" in text


def test_pytest_frames_keep_function_names_and_short_entries() -> None:
    frames = parse_frames(PYTEST_TRACE)
    project = [f.location() for f in frames if f.project]
    assert project == [
        "tests/test_cart.py:7 in test_total",
        "app/cart.py:9 in total",
        "app/cart.py:14 in _price",
    ]
    assert sum(1 for f in frames if not f.project) == 3
    assert any(">           raise ValueError" in s for s in frames[-1].source)


def test_library_frames_fold_but_keep_the_boundary() -> None:
    folded = fold_frames(parse_frames(PYTEST_TRACE))
    rendered = [f if isinstance(f, str) else f.location() for f in folded]
    # The first library frame project code called stays; the rest fold into one line.
    assert ".venv/lib/python3.13/site-packages/requests/api.py:73 in get" in rendered
    assert "... 2 library frames (requests)" in rendered


def test_brief_has_error_frames_source_and_never_drops_the_error() -> None:
    brief = build_brief(
        test="tests/test_cart.py::test_total",
        message="ValueError: no price for 'apple'",
        trace=PYTEST_TRACE,
        log="line\n" * 5000 + "FAILED tests/test_cart.py::test_total",
        context={"exit_code": "1", "env": "browser=firefox"},
        max_chars=1200,
    )
    text = brief.render()
    assert "ValueError: no price for 'apple'" in text
    assert "app/cart.py:14 in _price" in text
    assert "Source at the raise:" in text
    assert "exit_code=1" in text and "env=browser=firefox" in text
    assert "FAILED tests/test_cart.py::test_total" in text  # the log's tail
    assert brief.omitted["library_frames"] == 2
    assert brief.error.count("ValueError") == 1  # the E line is not repeated in the error


def test_java_cause_chain_and_jdk_frames() -> None:
    trace = """java.lang.IllegalStateException: boom
\tat com.acme.Cart.total(Cart.java:20)
\tat java.base/jdk.internal.reflect.Method.invoke(Method.java:580)
\tat org.junit.platform.engine.Run.run(Run.java:3)
\tat com.acme.CartTest.testTotal(CartTest.java:12)
Caused by: java.io.IOException: disk full
\tat com.acme.Io.read(Io.java:5)
\tat java.base/java.io.FileInputStream.read(FileInputStream.java:1)"""
    brief = build_brief(
        test="CartTest.testTotal", message="IllegalStateException: boom", trace=trace
    )
    assert "Caused by: java.io.IOException: disk full" in brief.error
    assert "--- Caused by: java.io.IOException: disk full" in brief.frames
    assert "Io.java:5 in com.acme.Io.read" in brief.frames
    assert "Cart.java:20 in com.acme.Cart.total" in brief.frames


def test_javascript_go_ruby_and_dotnet_frames() -> None:
    js = parse_frames(
        "Error: x\n    at Object.<anonymous> (/repo/src/cart.test.ts:12:5)\n"
        "    at callAsync (/repo/node_modules/jest-circus/build/utils.js:231:10)"
    )
    assert [(f.path, f.line, f.project) for f in js] == [
        ("/repo/node_modules/jest-circus/build/utils.js", 231, False),
        ("/repo/src/cart.test.ts", 12, True),
    ]
    go = parse_frames(
        "panic: boom\n\ngoroutine 1 [running]:\nacme/cart.(*Cart).Total(...)\n"
        "\t/repo/cart/cart.go:20 +0x1d\nruntime.goexit()\n\t/usr/local/go/src/runtime/asm.s:1 +0x1"
    )
    assert [(f.function, f.line, f.project) for f in go] == [
        ("acme/cart.(*Cart).Total", 20, True),
        ("runtime.goexit", 1, False),
    ]
    ruby = parse_frames("spec/cart_spec.rb:7:in `block (2 levels) in <top>'")
    assert ruby[0].line == 7 and ruby[0].function.startswith("block")
    dotnet = parse_frames("   at Acme.CartTests.Total() in /src/CartTests.cs:line 42")
    assert dotnet[0].location() == "/src/CartTests.cs:42 in Acme.CartTests.Total"


def test_group_id_ignores_numbers_ids_and_quoted_values() -> None:
    a = group_id("TimeoutError: port 8001 after 5.0s for 'alice'")
    b = group_id("TimeoutError: port 9002 after 7.5s for 'bob'\nmore lines")
    assert a == b and a.startswith("fg-")
    assert group_id("ValueError: other") != a
    assert group_id("") == ""


def test_source_comes_from_the_checkout_when_the_trace_has_none() -> None:
    trace = (
        'Traceback (most recent call last):\n  File "app/cart.py", line 3, in total\nValueError: x'
    )
    files = {"app/cart.py": ["def total():", "    items = []", "    raise ValueError('x')", ""]}
    brief = build_brief(test="t", message="ValueError: x", trace=trace, read_source=files.get)
    assert any(s.startswith("> 3 |") for s in brief.source)
