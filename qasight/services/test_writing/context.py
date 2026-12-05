"""What the model is shown: the target file, its public names, related tests and examples.

Context packing is the cheap step that matters most: the model gets the file it
writes tests for, the names a test may import, the tests that already import
it and one or two other tests from the project for style, instead of the
whole repository.
"""

from __future__ import annotations

import ast
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

# Folders never searched for tests or examples.
_SKIP_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "__pycache__",
        ".tox",
        ".nox",
        ".mypy_cache",
        ".ruff_cache",
        ".pytest_cache",
        "build",
        "dist",
        "site-packages",
        ".testo",
        ".qasight",
    }
)
MAX_RELATED = 6
MAX_EXAMPLE_CHARS = 4_000
MAX_SOURCE_CHARS = 60_000
MAX_IMPORTED = 4
MAX_IMPORTED_CHARS = 8_000


class TargetError(ValueError):
    """The target can't be used (missing, not Python, not inside the project)."""


@dataclass
class Target:
    root: Path
    path: Path  # absolute
    module: str  # dotted import name, best guess
    source: str

    @property
    def rel(self) -> str:
        return self.path.relative_to(self.root).as_posix()


@dataclass
class Context:
    target: Target
    public_names: list[str] = field(default_factory=list)
    related_tests: list[Path] = field(default_factory=list)
    examples: list[tuple[str, str]] = field(default_factory=list)  # (rel path, text)
    # Project modules the target imports, so tests of multi-file code know what they return.
    imports: list[tuple[str, str]] = field(default_factory=list)  # (rel path, text)


def is_test_file(path: Path) -> bool:
    return path.suffix == ".py" and (path.name.startswith("test_") or path.stem.endswith("_test"))


def _module_name(root: Path, path: Path) -> str:
    """The dotted name ``import`` would use, from the nearest folder without ``__init__.py``."""
    parts = [path.stem]
    parent = path.parent
    while parent != root and (parent / "__init__.py").is_file():
        parts.insert(0, parent.name)
        parent = parent.parent
    return ".".join(parts)


def load_target(root: Path, target: str) -> Target:
    root = root.resolve()
    path = Path(target)
    path = (path if path.is_absolute() else root / path).resolve()
    if not path.is_file():
        raise TargetError(f"{target}: no such file")
    if path.suffix != ".py":
        raise TargetError(f"{target}: only Python files are supported for now (pytest)")
    try:
        path.relative_to(root)
    except ValueError:
        raise TargetError(f"{target}: not inside the project folder {root}") from None
    if is_test_file(path):
        raise TargetError(f"{target}: is a test file; name the code to test instead")
    source = path.read_text(encoding="utf-8")
    try:
        ast.parse(source)
    except SyntaxError as exc:
        raise TargetError(f"{target}: does not parse ({exc.msg}, line {exc.lineno})") from None
    if len(source) > MAX_SOURCE_CHARS:
        raise TargetError(
            f"{target}: {len(source)} characters is too big for one pass; "
            "split the file or name a smaller one"
        )
    return Target(root=root, path=path, module=_module_name(root, path), source=source)


def public_names(source: str) -> list[str]:
    """Top-level functions, classes and their public methods, as ``name(args)``."""
    names: list[str] = []
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef) and not node.name.startswith(
            "_"
        ):
            names.append(f"{node.name}({ast.unparse(node.args)})")
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            names.append(f"class {node.name}")
            for item in node.body:
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef) and (
                    not item.name.startswith("_") or item.name == "__init__"
                ):
                    names.append(f"  {node.name}.{item.name}({ast.unparse(item.args)})")
    return names


def _module_file(root: Path, dotted: str) -> Path | None:
    base = root.joinpath(*dotted.split("."))
    for candidate in (base.with_suffix(".py"), base / "__init__.py"):
        if candidate.is_file():
            return candidate
    return None


def imported_modules(target: Target) -> list[tuple[str, str]]:
    """Project files the target imports (``from .money import x``, ``import shop.tax``).

    Only files inside the project, never the target or a test, at most
    :data:`MAX_IMPORTED` of them, each cut at :data:`MAX_IMPORTED_CHARS`.
    """
    package = target.module.rsplit(".", 1)[0] if "." in target.module else ""
    names: list[str] = []
    for node in ast.walk(ast.parse(target.source)):
        if isinstance(node, ast.ImportFrom):
            if node.level:
                parts = package.split(".") if package else []
                parts = parts[: len(parts) - (node.level - 1)] if node.level > 1 else parts
                base = ".".join([*parts, node.module] if node.module else parts)
            else:
                base = node.module or ""
            if base:
                names.append(base)
            # ``from shop import money`` names a module too.
            names += [f"{base}.{alias.name}" if base else alias.name for alias in node.names]
        elif isinstance(node, ast.Import):
            names += [alias.name for alias in node.names]
    root = target.root
    found: list[tuple[str, str]] = []
    seen: set[Path] = {target.path}
    for name in names:
        path = _module_file(root, name)
        if path is None:
            # A package may live one folder down (``src/``); look next to the target's top.
            top = target.path.parent
            for _ in range(target.module.count(".")):
                top = top.parent
            path = _module_file(top, name)
        if path is None or path in seen or is_test_file(path):
            continue
        seen.add(path)
        text = path.read_text(encoding="utf-8", errors="replace")
        if not text.strip():
            continue
        found.append((path.relative_to(root).as_posix(), text[:MAX_IMPORTED_CHARS]))
        if len(found) >= MAX_IMPORTED:
            break
    return found


def iter_test_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_DIRS and not d.startswith("."))
        for name in sorted(filenames):
            path = Path(dirpath) / name
            if is_test_file(path):
                found.append(path)
    return found


def find_related_tests(target: Target, *, exclude: Path | None = None) -> list[Path]:
    """Test files that import the target's module (up to :data:`MAX_RELATED`)."""
    short = target.module.rsplit(".", 1)[-1]
    patterns = [
        re.compile(rf"^\s*(?:from|import)\s+{re.escape(target.module)}\b", re.MULTILINE),
    ]
    if "." in target.module:
        parent = target.module.rsplit(".", 1)[0]
        patterns.append(
            re.compile(
                rf"^\s*from\s+{re.escape(parent)}\s+import\s+[^\n]*\b{re.escape(short)}\b",
                re.MULTILINE,
            )
        )
    related: list[Path] = []
    for path in iter_test_files(target.root):
        if exclude is not None and path.resolve() == exclude.resolve():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if any(rx.search(text) for rx in patterns):
            related.append(path)
        if len(related) >= MAX_RELATED:
            break
    return related


def pick_examples(
    target: Target, related: list[Path], *, exclude: Path | None = None
) -> list[tuple[str, str]]:
    """One or two short test files: a related one first, else the shortest in the project."""
    pool = related or iter_test_files(target.root)
    candidates: list[tuple[int, Path]] = []
    for path in pool:
        if exclude is not None and path.resolve() == exclude.resolve():
            continue
        try:
            size = path.stat().st_size
        except OSError:
            continue
        if 200 <= size <= MAX_EXAMPLE_CHARS * 3:
            candidates.append((size, path))
    examples: list[tuple[str, str]] = []
    for _, path in sorted(candidates)[:2]:
        text = path.read_text(encoding="utf-8", errors="replace")[:MAX_EXAMPLE_CHARS]
        examples.append((path.relative_to(target.root).as_posix(), text))
    return examples


def default_out_path(target: Target) -> Path:
    """``tests/test_<stem>_qasight.py`` when the project has ``tests/``, else next to the file."""
    tests_dir = target.root / "tests"
    folder = tests_dir if tests_dir.is_dir() else target.path.parent
    return folder / f"test_{target.path.stem}_qasight.py"


def _fenced_blocks(text: str) -> list[tuple[str, str]]:
    """``(language, body)`` of every fenced block, read line by line."""
    blocks: list[tuple[str, str]] = []
    lang: str | None = None
    body: list[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if lang is None:
            if stripped.startswith("```"):
                lang = stripped[3:].strip().lower()
                body = []
        elif stripped == "```":
            blocks.append((lang, "\n".join(body)))
            lang = None
        else:
            body.append(line)
    return blocks


def fenced(text: str, language: str) -> list[str]:
    return [body for lang, body in _fenced_blocks(text) if lang == language]


def extract_code(text: str) -> str | None:
    """The longest fenced Python block in a model answer, or the answer if it parses as Python."""
    blocks = [b.strip() + "\n" for lang, b in _fenced_blocks(text) if lang in ("python", "py", "")]
    blocks = [b for b in blocks if b.strip()]
    if blocks:
        return max(blocks, key=len)
    stripped = text.strip()
    if stripped.startswith(("import ", "from ", "def ", "class ", "@", "#", '"""')):
        try:
            ast.parse(stripped)
        except SyntaxError:
            return None
        return stripped + "\n"
    return None
