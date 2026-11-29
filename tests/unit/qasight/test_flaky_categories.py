"""Root-cause categories for flaky tests (services/flaky_categories.py)."""

from __future__ import annotations

from qasight.services.flaky_categories import LABELS, categorize, category_of_message
from qasight.services.flaky_service import classify


def test_messages_map_to_one_category_each() -> None:
    cases = {
        "TimeoutError: timed out after 5.0 seconds": "timeout",
        "waiting for selector '#pay' to be visible": "async_wait",
        "ConnectionRefusedError: [Errno 111] Connection refused": "network",
        "sqlite3.OperationalError: database is locked": "concurrency",
        "IntegrityError: duplicate key value violates unique constraint": "order_dependency",
        "AssertionError: random sample differs (seed 42)": "randomness",
        "AssertionError: expected 2026-03-29 got 2026-03-30 (DST)": "time",
        "MemoryError": "resource",
        "PermissionError: [Errno 13] Permission denied: '/data'": "environment",
        "AssertionError: 41 != 42": None,
    }
    for message, expected in cases.items():
        assert category_of_message(message) == expected, message
    assert set(LABELS) >= {c for c in cases.values() if c}


def test_most_frequent_category_wins_with_evidence() -> None:
    obs = [
        {"status": "failed", "message": "Connection reset by peer"},
        {"status": "passed", "message": ""},
        {"status": "failed", "message": "TimeoutError: read timed out"},
        {"status": "failed", "message": "Timeout of 2000ms exceeded"},
    ]
    category, evidence = categorize(obs)
    assert category == "timeout"
    assert evidence.startswith("2 of 3 failures:")


def test_slow_failures_read_as_timeouts_when_messages_say_nothing() -> None:
    obs = [
        {"status": "passed", "duration_ms": 1000},
        {"status": "failed", "message": "AssertionError", "duration_ms": 9000},
        {"status": "passed", "duration_ms": 1100},
    ]
    category, evidence = categorize(obs)
    assert category == "timeout" and "as long as passing ones" in evidence
    assert categorize([{"status": "failed", "message": "AssertionError"}]) == ("", "")


def test_classify_sets_the_category() -> None:
    obs = [
        {"status": s, "message": "ConnectionRefusedError" if s == "failed" else "", "name": "t"}
        for s in ("passed", "failed", "passed", "failed", "passed")
    ]
    flaky = classify("k", obs)
    assert flaky is not None and flaky.category == "network"
