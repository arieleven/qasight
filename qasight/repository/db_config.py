"""Database URL resolution and SQLAlchemy engine factory (multi-dialect)."""

from __future__ import annotations

import os
import threading
from typing import Any, Final
from urllib.parse import urlparse

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import create_engine

_DEFAULT_SQLITE_URL: Final[str] = "sqlite:///./testo_history.db"
SUPPORTED_DATABASE_DIALECTS: Final[frozenset[str]] = frozenset({"sqlite", "postgresql", "mysql"})


def _is_running_in_docker() -> bool:
    """Heuristic used widely in containers; safe fallback."""
    from pathlib import Path

    return Path("/.dockerenv").exists() or os.getenv("RUNNING_IN_DOCKER", "").lower() in {
        "1",
        "true",
        "yes",
    }


def _postgres_host() -> str:
    host = (os.getenv("POSTGRES_HOST") or "").strip()
    if host:
        return host
    return "testo-postgres" if _is_running_in_docker() else "localhost"


def resolve_database_url() -> str:
    """Return the active database URL.

    Resolution order:

    1. ``DATABASE_URL`` environment variable (recommended single source of truth).
    2. ``database.url`` from the discovered qasight config (``qasight.yaml`` /
       ``qasight.yml`` / ``[tool.qasight]`` in ``pyproject.toml`` in the project
       folder, found upward from the working directory), when set.
    3. Legacy Postgres: if ``POSTGRES_USER``, ``POSTGRES_PASSWORD``, and ``POSTGRES_DB`` are all
       non-empty, build ``postgresql+psycopg://...`` using ``POSTGRES_HOST`` / ``POSTGRES_PORT``
       (with docker-aware host default when host is unset).
    4. Default file-backed SQLite: ``testo_history.db`` in the project folder (the
       nearest folder at or above the working directory with QASight's files, else
       the working directory itself).
    """
    from pathlib import Path

    from qasight.config.database_section import database_url_from_discovered_config

    explicit = (os.getenv("DATABASE_URL") or "").strip()
    if explicit:
        return normalize_database_url(explicit)

    file_url = database_url_from_discovered_config()
    if file_url:
        return file_url.strip()

    user = (os.getenv("POSTGRES_USER") or "").strip()
    pwd = (os.getenv("POSTGRES_PASSWORD") or "").strip()
    db = (os.getenv("POSTGRES_DB") or "").strip()
    if user and pwd and db:
        host = (os.getenv("POSTGRES_HOST") or "").strip() or _postgres_host()
        port = (os.getenv("POSTGRES_PORT") or "5432").strip()
        return f"postgresql+psycopg://{user}:{pwd}@{host}:{port}/{db}"

    from qasight.project_root import HISTORY_DB_NAME, find_project_root

    root = find_project_root()
    if root == Path.cwd().resolve():
        return _DEFAULT_SQLITE_URL
    return f"sqlite:///{(root / HISTORY_DB_NAME).as_posix()}"


def normalize_database_url(url: str) -> str:
    """Use psycopg 3 for the bare ``postgres://`` / ``postgresql://`` URLs that hosts such as
    Render, Heroku, Railway and Fly hand out (SQLAlchemy would pick psycopg2, not installed)."""
    for prefix in ("postgres://", "postgresql://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    return url


def _dialect(url: str) -> str:
    """Return the SQLAlchemy dialect name (e.g. ``sqlite``, ``postgresql``, ``mysql``)."""
    scheme = urlparse(url).scheme.lower()
    return scheme.split("+", 1)[0]


def validate_database_url(url: str) -> str:
    """Validate database URL dialect and return normalized dialect."""
    dialect = _dialect(url)
    if dialect not in SUPPORTED_DATABASE_DIALECTS:
        allowed = ", ".join(sorted(SUPPORTED_DATABASE_DIALECTS))
        raise ValueError(
            f"Unsupported database dialect `{dialect}`. Supported dialects: {allowed}."
        )
    return dialect


# One engine (and so one connection pool) per database URL, kept until
# reset_engine_cache() disposes it. A plain dict rather than lru_cache: evicting
# an engine without dispose() would leave its pooled connections open.
_ENGINES: dict[str, Engine] = {}
_ENGINES_LOCK = threading.Lock()


def engine_kwargs(url: str) -> dict[str, object]:
    """``create_engine`` keyword arguments for ``url``'s dialect (shared by probes)."""
    dialect = urlparse(url).scheme.lower().split("+", 1)[0]
    if dialect == "sqlite":
        # Wait for a lock instead of failing at once: several API workers (TESTO_WORKERS)
        # or a CLI run next to the server write to one file.
        return {"connect_args": {"check_same_thread": False, "timeout": 30}}
    return {"pool_pre_ping": True}


def _wants_wal(url: str) -> bool:
    """WAL lets readers and one writer share a SQLite file; on for a server with several workers.

    ``TESTO_SQLITE_WAL=1`` turns it on, ``0`` off; by default it follows ``TESTO_WORKERS``
    above 1. Not for a database on a network file system, which WAL doesn't support.
    """
    if ":memory:" in url:
        return False
    flag = os.environ.get("TESTO_SQLITE_WAL", "").strip().lower()
    if flag:
        return flag in ("1", "true", "yes")
    try:
        return int(os.environ.get("TESTO_WORKERS", "1") or "1") > 1
    except ValueError:
        return False


def _sqlite_wal(dbapi_connection: Any, _record: Any) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode=WAL")
    finally:
        cursor.close()


def _build_engine(url: str) -> Engine:
    with _ENGINES_LOCK:
        engine = _ENGINES.get(url)
        if engine is None:
            validate_database_url(url)
            engine = create_engine(url, echo=False, **engine_kwargs(url))
            if engine.dialect.name == "sqlite" and _wants_wal(url):
                event.listen(engine, "connect", _sqlite_wal)
            _ENGINES[url] = engine
        return engine


def get_engine() -> Engine:
    """Return the cached :class:`~sqlalchemy.engine.Engine` for the active database URL."""
    return _build_engine(resolve_database_url())


def create_db_and_tables(engine: Engine | None = None) -> None:
    """Bring the database (the active one by default) to the current schema (idempotent).

    Runs the Alembic revisions in :mod:`qasight.repository.migrations`; a
    database built by ``create_all()`` before migrations existed is stamped at
    the baseline first. Every store that opens the database calls this instead
    of creating its own tables, so the migrations are the schema's one owner.
    The name is kept for the callers and the public API.
    """
    from qasight.repository.migrations import upgrade_to_head

    upgrade_to_head(engine if engine is not None else get_engine())


def reset_engine_cache() -> None:
    """Dispose and forget the cached engine(s). Use in tests after changing ``DATABASE_URL``."""
    with _ENGINES_LOCK:
        engines = list(_ENGINES.values())
        _ENGINES.clear()
    for engine in engines:
        engine.dispose()
