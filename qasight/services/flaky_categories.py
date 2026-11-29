"""Why a flaky test is flaky, as one category, from its failure messages and timings.

Datadog sorts flaky tests into root-cause categories from the error and the stack.
This does the same by rules alone: every category below has patterns that point one
way, checked on the messages of the test's failed runs (most frequent category wins),
and timing evidence on top (failed runs that took far longer than passing ones are
timeouts even when the message says nothing). A test no rule matches gets no category:
an empty answer beats a guess.

Categories: ``timeout``, ``async_wait``, ``network``, ``concurrency``,
``order_dependency``, ``randomness``, ``time``, ``resource``, ``environment``.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable
from statistics import median
from typing import Any, Final

LABELS: Final[dict[str, str]] = {
    "timeout": "Timeout",
    "async_wait": "Async wait",
    "network": "Network",
    "concurrency": "Concurrency",
    "order_dependency": "Order dependency or leaked state",
    "randomness": "Randomness",
    "time": "Date and time",
    "resource": "Resource limits",
    "environment": "Environment",
}

# Checked in order; the first category that matches a message is that message's.
_RULES: Final[tuple[tuple[str, re.Pattern[str]], ...]] = (
    (
        "async_wait",
        re.compile(
            r"waiting for (?:selector|locator|element|navigation)|waitfor|wait_for"
            r"|element (?:is )?not (?:found|visible|attached|interactable|clickable)"
            r"|stale ?element|detached from (?:the )?dom|no such element|elementnotinteractable"
            r"|unable to find (?:an )?element|toBeVisible|not yet (?:loaded|ready)|act\(\.\.\.\)",
            re.IGNORECASE,
        ),
    ),
    (
        "timeout",
        re.compile(
            r"time ?d? ?out|timeouterror|deadline exceeded|exceeded timeout|timeout of \d+"
            r"|took longer than|sockettimeout|read timed out|context deadline",
            re.IGNORECASE,
        ),
    ),
    (
        "network",
        re.compile(
            r"connection ?(?:refused|reset|aborted|closed)|econn(?:refused|reset)|broken pipe"
            r"|getaddrinfo|name or service not known|temporary failure in name|could not resolve"
            r"|no route to host|network is unreachable|\b50[234]\b|bad gateway|service unavailable"
            r"|ssl|socket hang up|remote end closed",
            re.IGNORECASE,
        ),
    ),
    (
        "concurrency",
        re.compile(
            r"deadlock|race condition|concurrent ?modification|lock (?:wait )?timeout"
            r"|database is locked|could not obtain lock|resource busy|textfile busy"
            r"|already in use|eaddrinuse|address already in use|thread|goroutine",
            re.IGNORECASE,
        ),
    ),
    (
        "order_dependency",
        re.compile(
            r"already exists|duplicate (?:key|entry)|unique constraint|integrityerror"
            r"|not empty|leftover|left over|stale (?:data|state)|was not cleaned"
            r"|fixture .* (?:teardown|finalizer)|expected \d+ (?:rows|items|records), got",
            re.IGNORECASE,
        ),
    ),
    (
        "randomness",
        re.compile(r"random|seed|shuffle|uuid|nondetermin", re.IGNORECASE),
    ),
    (
        "time",
        re.compile(
            r"timezone|time zone|\btz\b|utc|dst|datetime|date ?time|leap|midnight"
            r"|freezegun|clock",
            re.IGNORECASE,
        ),
    ),
    (
        "resource",
        re.compile(
            r"out of memory|memoryerror|oomkilled|cannot allocate|no space left|enospc"
            r"|too many open files|emfile|heap space|maximum recursion",
            re.IGNORECASE,
        ),
    ),
    (
        "environment",
        re.compile(
            r"docker|permission denied|eacces|not installed|command not found|no such file"
            r"|environment variable|missing (?:env|config)|chromedriver|browser.*(?:crash|closed)",
            re.IGNORECASE,
        ),
    ),
)

# Failed runs this many times slower than passing runs (median) read as timeouts.
SLOW_FACTOR = 3.0
_FAILED = frozenset({"failed", "broken"})


def category_of_message(message: str | None) -> str | None:
    text = (message or "")[:4000]
    for name, pattern in _RULES:
        if pattern.search(text):
            return name
    return None


def categorize(observations: Iterable[dict[str, Any]]) -> tuple[str, str]:
    """``(category, evidence)`` for one flaky test's observations; ``("", "")`` when unclear.

    Each observation carries ``status``, ``message`` and ``duration_ms`` (a run's case).
    """
    obs = list(observations)
    failed = [o for o in obs if str(o.get("status")) in _FAILED]
    found = Counter(c for o in failed if (c := category_of_message(str(o.get("message") or ""))))
    if found:
        name, count = found.most_common(1)[0]
        example = next(
            str(o.get("message") or "").strip().splitlines()[0][:160]
            for o in failed
            if category_of_message(str(o.get("message") or "")) == name
        )
        return name, f"{count} of {len(failed)} failures: {example}"
    passed_ms = [
        int(o["duration_ms"])
        for o in obs
        if str(o.get("status")) == "passed" and isinstance(o.get("duration_ms"), int)
    ]
    failed_ms = [int(o["duration_ms"]) for o in failed if isinstance(o.get("duration_ms"), int)]
    if passed_ms and failed_ms:
        typical, slow = median(passed_ms), median(failed_ms)
        if typical > 0 and slow >= SLOW_FACTOR * typical:
            return "timeout", (
                f"failed runs took {slow / typical:.1f}x as long as passing ones "
                f"({slow / 1000:.1f}s vs {typical / 1000:.1f}s)"
            )
    return "", ""
