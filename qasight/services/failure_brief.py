"""Agent-ready failure briefs: the cause of a failure in a few hundred tokens, by rules alone.

A coding agent that is handed a whole CI log runs out of context; one that is handed
the first line of each failure message guesses. A brief keeps what finds the cause and
drops what doesn't, without an extra model call (an LLM summary loses exact paths and
ids, which is what the agent needs):

* **The error, whole.** The failure message and the exception lines of the trace
  (``E   ...`` in pytest, ``Caused by:`` chains in Java), repeats collapsed.
* **The frames, folded.** Every frame keeps ``path:line in function``, byte-exact for
  the project's own code. Runs of library frames (site-packages, node_modules, the JDK,
  the Go runtime, the test runner itself) fold into one marker line, except the
  boundary frame where project code called into the library. pytest's short entries
  (``path:line: in name``) count as frames too.
* **The source at the raise.** A few lines around the innermost project frame, from
  the trace when it shows them (pytest's long entries) or from the checkout.
* **The log, head plus tail.** The first lines (the command), a window around the
  first causal error line, and the tail, where pytest, Jest and most CI tools put the
  error and the summary. Identical lines in a row read as one line plus ``[x N]``.
* **A stable group id.** Failures whose first error line matches once numbers, ids and
  quoted values are blanked share ``group_id``, across tests and runs.

Never dropped: the test id, the error line, the exit code and the environment. The
budget only ever cuts the log excerpt and the folded frames, and says so in
``omitted``. Everything here is pure text in, text out; loading a run's files is
:mod:`qasight.services.failure_lookup`.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Callable, Iterable
from dataclasses import asdict, dataclass, field
from typing import Any

# Default room for one brief, in characters (about 1,000 tokens).
DEFAULT_BRIEF_CHARS = 4_000
# Lines kept from the start of a log (the command, the runner's banner).
LOG_HEAD_LINES = 5
# Lines kept around the first causal error line of a log: before, after.
LOG_ANCHOR_BEFORE = 3
LOG_ANCHOR_AFTER = 15
# Source lines shown around the raising line of the innermost project frame: before, after.
SOURCE_BEFORE = 4
SOURCE_AFTER = 2
# Lines of the error text kept (after repeats are collapsed).
ERROR_LINES = 25

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
# Numbers, hex ids and quoted values vary between otherwise identical failures
# (the same rule as run_failures.message_signature, so groups agree with the run page).
_VOLATILE = re.compile(r"0x[0-9a-fA-F]+|\d+(?:\.\d+)?|'[^']*'|\"[^\"]*\"")

# A line that names an error: the first one in a log is where the cause usually is.
_ERROR_LINE = re.compile(
    r"(?:^|\s|\[)(?:E\s{2,}|FAIL(?:ED|URE)?\b|ERROR\b|Error:|error(?:\[\w+\])?:|panic:|"
    r"Traceback \(most recent call last\)|Exception\b|"
    r"\w+(?:Error|Exception|Failure)\b(?::|\s*$)|AssertionError|assert\s|"
    r"Expected\b|expect\(|fatal:|FATAL|Caused by:)",
)
# "0 errors", "error: 0" and the like are summaries, not causes.
_NOT_AN_ERROR = re.compile(r"\b0 (?:errors?|failed|failures?)\b|\berrors?: 0\b", re.IGNORECASE)

# --- frames ---------------------------------------------------------------------------------

# Paths and module names that belong to libraries, runtimes or the test runner.
_LIBRARY_PATH = re.compile(
    r"(?:^|[/\\])(?:site-packages|dist-packages|node_modules|\.venv|venv|\.tox|"
    r"lib/python\d|lib64/python\d|Python\d+/Lib|_pytest|pluggy|unittest|"
    r"\.cargo/registry|\.m2/repository|go/pkg/mod|gems)(?:[/\\]|$)"
    r"|^<frozen |^<string>|^internal/|^node:|/usr/(?:local/)?(?:lib|go)/|^runtime/|^testing/"
    r"|^/rustc/|\.gradle/caches",
)
_LIBRARY_MODULE = re.compile(
    r"^(?:java|javax|jdk|sun|com\.sun|kotlin|scala|org\.junit|junit|org\.testng|"
    r"org\.apache\.maven|org\.gradle|org\.springframework|org\.mockito|org\.assertj|"
    r"org\.hamcrest|io\.netty|reactor|System|Microsoft|NUnit|Xunit|xunit|"
    r"runtime|testing|reflect)\.",
)

# Python: File "x.py", line 12, in func
_PY_FRAME = re.compile(r'^\s*File "(?P<path>[^"]+)", line (?P<line>\d+), in (?P<func>.+?)\s*$')
# pytest short entry: tests/test_x.py:12: in func
_PYTEST_SHORT = re.compile(r"^(?P<path>[^\s:][^:\s]*\.\w+):(?P<line>\d+): in (?P<func>\S+)\s*$")
# pytest long entry location: tests/test_x.py:12: AssertionError (or nothing after the colon)
_PYTEST_LOC = re.compile(r"^(?P<path>[^\s:][^:\s]*\.py):(?P<line>\d+):(?: (?P<exc>[\w.]+))?\s*$")
# JavaScript: at func (path:line:col) / at path:line:col
_JS_FRAME = re.compile(
    r"^\s*at (?:(?P<func>[^\s(][^(]*?) \()?(?P<path>[^\s()]+?):(?P<line>\d+)(?::\d+)?\)?\s*$"
)
# Java / Kotlin: at pkg.Class.method(File.java:123)
_JAVA_FRAME = re.compile(
    r"^\s*at (?P<func>[\w$.<>/]+)\((?P<path>[^:()]+?)(?::(?P<line>\d+))?\)(?: ~?\[.*\])?\s*$"
)
# .NET: at Ns.Class.Method(args) in /path/File.cs:line 42
_DOTNET_FRAME = re.compile(
    r"^\s*at (?P<func>[\w$.<>`]+)\(.*?\)(?: in (?P<path>.+?):line (?P<line>\d+))?\s*$"
)
# Ruby and similar: path:12:in 'method'
_RUBY_FRAME = re.compile(r"^\s*(?P<path>[^\s:]+\.\w+):(?P<line>\d+):in [`'](?P<func>[^'`]+)'")
# Go: the function line, then a tab-indented "path.go:12 +0x1d" line
_GO_FUNC = re.compile(r"^(?P<func>[\w./*()\[\]-]+)\(.*\)\s*$")
_GO_LOC = re.compile(r"^\s+(?P<path>\S+\.(?:go|s)):(?P<line>\d+)(?: \+0x[0-9a-f]+)?\s*$")
_DEF_LINE = re.compile(r"^\s*(?:async\s+)?def\s+(?P<func>\w+)\s*\(")


@dataclass(frozen=True)
class Frame:
    path: str
    line: int | None
    function: str
    project: bool
    # Source lines the trace itself shows for this frame (pytest long entries, Python).
    source: tuple[str, ...] = ()

    def location(self) -> str:
        where = f"{self.path}:{self.line}" if self.line else self.path
        return f"{where} in {self.function}" if self.function else where


def is_library(path: str, function: str = "") -> bool:
    """Whether a frame belongs to a library, the runtime or the test runner."""
    p = path.replace("\\", "/")
    if _LIBRARY_PATH.search(p):
        return True
    func = re.sub(r"^[\w.]+/", "", function or "")  # java.base/jdk.internal... -> jdk.internal...
    return bool(not p.startswith("/") and "/" not in p and _LIBRARY_MODULE.match(func))


def _frame(path: str, line: str | None, func: str, source: Iterable[str] = ()) -> Frame:
    path, func = path.strip(), (func or "").strip()
    return Frame(
        path=path,
        line=int(line) if line else None,
        function=func,
        project=not is_library(path, func),
        source=tuple(source),
    )


def parse_frames(trace: str) -> list[Frame]:
    """The stack frames in ``trace``, outermost first, in any of the common formats.

    Python and pytest (long and short entries), JavaScript, Java and Kotlin, .NET,
    Ruby and Go. Lines that are not frames are skipped; a trace with none gives ``[]``.
    """
    lines = strip_ansi(trace).splitlines()
    frames: list[Frame] = []
    block: list[str] = []  # pytest long entry: the source lines since the last location
    i = 0
    while i < len(lines):
        line = lines[i]
        if m := _PY_FRAME.match(line):
            src = []
            nxt = lines[i + 1] if i + 1 < len(lines) else ""
            if nxt.startswith("    ") and not _PY_FRAME.match(nxt):
                src.append(nxt.strip())
                i += 1
            frames.append(_frame(m["path"], m["line"], m["func"], src))
            block = []
        elif m := _PYTEST_SHORT.match(line):
            src = []
            while i + 1 < len(lines) and lines[i + 1].startswith("    "):
                src.append(lines[i + 1].rstrip())
                i += 1
            frames.append(_frame(m["path"], m["line"], m["func"], src))
            block = []
        elif m := _PYTEST_LOC.match(line):
            func = next(
                (d["func"] for b in reversed(block) if (d := _DEF_LINE.match(b))),
                "",
            )
            frames.append(_frame(m["path"], m["line"], func, _pytest_source(block)))
            block = []
        elif m := _JAVA_FRAME.match(line):
            frames.append(_frame(m["path"], m["line"], m["func"]))
        elif m := _DOTNET_FRAME.match(line):
            frames.append(_frame(m["path"] or "", m["line"], m["func"]))
        elif m := _JS_FRAME.match(line):
            frames.append(_frame(m["path"], m["line"], m["func"] or ""))
        elif m := _RUBY_FRAME.match(line):
            frames.append(_frame(m["path"], m["line"], m["func"]))
        elif (
            (m := _GO_FUNC.match(line))
            and i + 1 < len(lines)
            and (loc := _GO_LOC.match(lines[i + 1]))
        ):
            frames.append(_frame(loc["path"], loc["line"], m["func"]))
            i += 1
        elif line.startswith("_ _ _") or line.strip().startswith("____"):
            block = []
        else:
            block.append(line)
        i += 1
    # Java, .NET and JavaScript print the innermost frame first; Python, pytest and Go last.
    if _innermost_first(lines):
        frames.reverse()
    return frames


_CAUSE = re.compile(r"^\s*(?:Caused by:|---> )")


def cause_sections(trace: str) -> list[tuple[str, str]]:
    """``trace`` split at Java's ``Caused by:`` (and .NET's ``--->``) lines: ``(header, text)``.

    The first section's header is ``""``; the last section is the root cause.
    """
    sections: list[tuple[str, list[str]]] = [("", [])]
    for line in strip_ansi(trace).splitlines():
        if _CAUSE.match(line):
            sections.append((line.strip(), []))
        else:
            sections[-1][1].append(line)
    return [(head, "\n".join(body)) for head, body in sections if head or body]


def _innermost_first(lines: list[str]) -> bool:
    return any(
        _JAVA_FRAME.match(ln) or _JS_FRAME.match(ln) or _DOTNET_FRAME.match(ln) for ln in lines
    ) and not any(_PY_FRAME.match(ln) or _PYTEST_LOC.match(ln) for ln in lines)


def _pytest_source(block: list[str]) -> tuple[str, ...]:
    """A pytest long entry's source: from its ``def`` (or the start) to the ``>`` line, plus E lines."""
    lines = [b.rstrip() for b in block if b.strip()]
    marker = next((i for i, b in enumerate(lines) if b.startswith(">")), None)
    if marker is None:
        return ()
    start = max(0, marker - SOURCE_BEFORE)
    errors = [b for b in lines[marker + 1 :] if b.startswith("E ")][:6]
    return tuple(lines[start : marker + 1] + errors)


def fold_frames(frames: list[Frame]) -> list[Frame | str]:
    """Project frames kept; each run of library frames folded into one marker line.

    The boundary is kept: the first library frame a project frame called into, and
    the innermost frame when it is a library's (that is where the error was raised).
    """
    out: list[Frame | str] = []
    run: list[Frame] = []

    def marker(folded: list[Frame]) -> str:
        names = sorted({_package(f) for f in folded} - {""})[:4]
        what = f" ({', '.join(names)})" if names else ""
        return f"... {len(folded)} library frame{'s' if len(folded) != 1 else ''}{what}"

    def flush(last: bool) -> None:
        keep: set[int] = set()
        if out:
            keep.add(0)  # the boundary: the library frame a project frame called into
        if last:
            keep.add(len(run) - 1)  # the innermost frame raised the error
        pending: list[Frame] = []
        for idx, f in enumerate(run):
            if idx in keep:
                if pending:
                    out.append(marker(pending))
                    pending = []
                out.append(f)
            else:
                pending.append(f)
        if pending:
            out.append(marker(pending))
        run.clear()

    for f in frames:
        if f.project:
            flush(last=False)
            out.append(f)
        else:
            run.append(f)
    flush(last=True)
    return out


def _package(frame: Frame) -> str:
    p = frame.path.replace("\\", "/")
    for anchor in ("site-packages/", "dist-packages/", "node_modules/", "go/pkg/mod/"):
        if anchor in p:
            rest = p.split(anchor, 1)[1]
            parts = rest.split("/")
            return "/".join(parts[:2]) if rest.startswith("@") else parts[0]
    if "_pytest" in p or "pluggy" in p:
        return "pytest"
    if frame.function and "." in frame.function and "/" not in p:
        return ".".join(frame.function.split(".")[:2])
    return p.rsplit("/", 1)[-1]


# --- text -----------------------------------------------------------------------------------


def strip_ansi(text: str) -> str:
    return _ANSI.sub("", text or "")


def collapse_repeats(lines: list[str]) -> tuple[list[str], int]:
    """Identical lines in a row as one line plus ``[x N]``; returns the lines and how many went."""
    out: list[str] = []
    dropped = 0
    i = 0
    while i < len(lines):
        j = i
        while j + 1 < len(lines) and lines[j + 1] == lines[i]:
            j += 1
        count = j - i + 1
        out.append(f"{lines[i]}  [x {count}]" if count > 1 and lines[i].strip() else lines[i])
        dropped += count - 1
        i = j + 1
    return out, dropped


def signature(message: str) -> str:
    """``message`` with the parts that vary between runs blanked, lower-cased."""
    return _VOLATILE.sub("…", message).strip().lower()


def group_id(message: str) -> str:
    """A short id shared by failures whose first error line has the same :func:`signature`."""
    first = next((ln.strip() for ln in strip_ansi(message).splitlines() if ln.strip()), "")
    if not first:
        return ""
    return "fg-" + hashlib.sha256(signature(first).encode("utf-8")).hexdigest()[:10]


def first_error_index(lines: list[str]) -> int | None:
    """Index of the first line that names an error (skipping ``0 errors`` summaries)."""
    for i, line in enumerate(lines):
        if _ERROR_LINE.search(line) and not _NOT_AN_ERROR.search(line):
            return i
    return None


def compact_log(text: str, *, max_chars: int) -> tuple[str, dict[str, int]]:
    """``text`` cut to ``max_chars``: head, a window around the first error, and the tail.

    Repeated lines are collapsed first. Gaps read ``... [N lines omitted] ...``. The
    tail gets the room the head and the error window leave, because the runner's
    summary and the final error sit at the end.
    """
    raw = strip_ansi(text).splitlines()
    lines, repeats = collapse_repeats(raw)
    stats = {"log_lines": len(raw), "repeated_lines": repeats, "log_lines_omitted": 0}
    whole = "\n".join(lines)
    if len(whole) <= max_chars:
        return whole, stats

    keep: set[int] = set(range(min(LOG_HEAD_LINES, len(lines))))
    anchor = first_error_index(lines)
    if anchor is not None:
        keep.update(
            range(max(0, anchor - LOG_ANCHOR_BEFORE), min(len(lines), anchor + LOG_ANCHOR_AFTER))
        )

    def render(kept: set[int]) -> str:
        out: list[str] = []
        last = -1
        for i in sorted(kept):
            if i > last + 1:
                out.append(f"... [{i - last - 1} lines omitted] ...")
            out.append(lines[i])
            last = i
        if last < len(lines) - 1:
            out.append(f"... [{len(lines) - 1 - last} lines omitted] ...")
        return "\n".join(out)

    # Shrink the head and the error window if they alone are over budget.
    while len(render(keep)) > max_chars and len(keep) > 1:
        keep.discard(max(keep))
    # Then add tail lines, newest last, while they fit.
    for i in range(len(lines) - 1, -1, -1):
        if i in keep:
            continue
        trial = keep | {i}
        if len(render(trial)) > max_chars:
            break
        keep = trial
    out = render(keep)
    if len(out) > max_chars:  # one very long line: keep its end
        out = "..." + out[-(max_chars - 3) :]
    stats["log_lines_omitted"] = len(lines) - len(keep)
    return out, stats


def _bare(line: str) -> str:
    """A line without pytest's ``E`` prefix and surrounding space, for spotting repeats."""
    return re.sub(r"^E\s+", "", line.strip()).strip()


def error_text(message: str, trace: str) -> str:
    """The error itself: the message, then the trace's exception lines it doesn't repeat."""
    msg_lines = [ln.rstrip() for ln in strip_ansi(message).splitlines()]
    extra: list[str] = []
    seen = {_bare(ln) for ln in msg_lines if ln.strip()}
    for ln in strip_ansi(trace).splitlines():
        s = ln.strip()
        is_exc = (
            ln.startswith("E ")
            or s.startswith("Caused by:")
            or (
                bool(re.match(r"^[\w.$]+(?:Error|Exception|Failure|Exit)\b(?::|$)", s))
                and not _JAVA_FRAME.match(ln)
            )
            or s.startswith("panic:")
        )
        if is_exc and _bare(ln) not in seen:
            extra.append(ln.rstrip())
            seen.add(_bare(ln))
    lines, _ = collapse_repeats([ln for ln in msg_lines + extra if ln.strip()])
    if len(lines) > ERROR_LINES:
        lines = lines[: ERROR_LINES - 1] + [f"... [{len(lines) - ERROR_LINES + 1} more lines]"]
    return "\n".join(lines)


# --- the brief ------------------------------------------------------------------------------

# Reads a project file's lines for the innermost frame's source: path -> lines or None.
SourceReader = Callable[[str], list[str] | None]


@dataclass(frozen=True)
class FailureBrief:
    test: str
    status: str
    error: str
    group_id: str
    frames: tuple[str, ...] = ()
    source: tuple[str, ...] = ()
    log: str = ""
    # Never-dropped context: run id, stage, exit code, environment, command.
    context: dict[str, str] = field(default_factory=dict)
    # What was left out: library_frames, repeated_lines, log_lines_omitted, frames_omitted.
    omitted: dict[str, int] = field(default_factory=dict)
    # How to get the raw data (an MCP tool call and a command).
    raw: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["frames"] = list(self.frames)
        data["source"] = list(self.source)
        data["text"] = self.render()
        return data

    def render(self) -> str:
        """The brief as plain text, the way the AI prompt and ``qasight runs failure`` show it."""
        head = f"Test: {self.test}  [{self.status}]"
        if self.group_id:
            head += f"  group {self.group_id}"
        out = [head]
        ctx = "  ".join(f"{k}={v}" for k, v in self.context.items() if v not in ("", None))
        if ctx:
            out.append(ctx)
        if self.error:
            out += ["Error:", _indent(self.error)]
        if self.frames:
            out += ["Frames (outermost first):", *(f"  {f}" for f in self.frames)]
        if self.source:
            out += ["Source at the raise:", *(f"  {s}" for s in self.source)]
        if self.log:
            out += ["Log (head, first error, tail):", _indent(self.log)]
        dropped = ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in self.omitted.items() if v)
        if dropped:
            out.append(f"Left out: {dropped}.")
        if self.raw:
            out.append("Raw: " + " · ".join(self.raw.values()))
        return "\n".join(out)


def _indent(text: str) -> str:
    return "\n".join(f"  {ln}" for ln in text.splitlines())


def _source_from_file(frame: Frame, reader: SourceReader | None) -> tuple[str, ...]:
    if reader is None or not frame.line:
        return ()
    lines = reader(frame.path)
    if not lines or frame.line > len(lines):
        return ()
    start = max(1, frame.line - SOURCE_BEFORE)
    end = min(len(lines), frame.line + SOURCE_AFTER)
    width = len(str(end))
    return tuple(
        f"{'>' if n == frame.line else ' '} {n:>{width}} | {lines[n - 1].rstrip()}"
        for n in range(start, end + 1)
    )


def build_brief(
    *,
    test: str,
    status: str = "failed",
    message: str = "",
    trace: str = "",
    log: str = "",
    context: dict[str, str] | None = None,
    raw: dict[str, str] | None = None,
    max_chars: int = DEFAULT_BRIEF_CHARS,
    read_source: SourceReader | None = None,
) -> FailureBrief:
    """One failure's brief from its message, trace and log text (already redacted)."""
    error = error_text(message, trace)
    gid = group_id(message or error)
    frames: list[Frame] = []
    rendered: list[str] = []
    inner: Frame | None = None
    kept_library = 0
    for header, text in cause_sections(trace):
        section = parse_frames(text)
        if header:
            rendered.append(f"--- {header[:200]}")
        folded = fold_frames(section)
        kept_library += sum(1 for f in folded if isinstance(f, Frame) and not f.project)
        rendered += [f if isinstance(f, str) else f.location() for f in folded]
        frames += section
        # The root cause's innermost project frame is where the error started.
        inner = next((f for f in reversed(section) if f.project), inner)
    library = sum(1 for f in frames if not f.project)
    source: tuple[str, ...] = ()
    if inner is not None:
        source = inner.source or _source_from_file(inner, read_source)
    omitted = {"library_frames": library - kept_library}

    def assemble(frames_shown: list[str], log_text: str, extra: dict[str, int]) -> FailureBrief:
        return FailureBrief(
            test=test,
            status=status,
            error=error,
            group_id=gid,
            frames=tuple(frames_shown),
            source=source,
            log=log_text,
            context=dict(context or {}),
            omitted={**omitted, **extra},
            raw=dict(raw or {}),
        )

    base = assemble(rendered, "", {})
    room = max_chars - len(base.render())
    frames_omitted = 0
    # Too many frames even without the log: keep the outermost two and the innermost ones.
    while room < 0 and len(rendered) > 4:
        rendered = rendered[:2] + rendered[3:]
        frames_omitted += 1
        base = assemble(rendered, "", {"frames_omitted": frames_omitted})
        room = max_chars - len(base.render())
    log_stats: dict[str, int] = {}
    log_text = ""
    if log.strip() and room > 200:
        log_text, log_stats = compact_log(log, max_chars=room - 40)
    extra = {
        "frames_omitted": frames_omitted,
        "repeated_lines": log_stats.get("repeated_lines", 0),
        "log_lines_omitted": log_stats.get("log_lines_omitted", 0),
    }
    if log.strip() and not log_text:
        extra["log_lines_omitted"] = len(log.splitlines())
    return assemble(rendered, log_text, extra)
