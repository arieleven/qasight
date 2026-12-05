"""Money in whole cents, so sums never drift the way floats do."""

from __future__ import annotations

from decimal import ROUND_HALF_EVEN, ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def to_cents(amount: str | int | float | Decimal) -> int:
    """Turn an amount in dollars into whole cents, rounding half up (2.345 -> 235).

    Strings are read exactly; floats go through ``repr`` first so 0.1 stays 0.1.
    Raises ``ValueError`` for anything that isn't a finite number.
    """
    try:
        value = Decimal(repr(amount)) if isinstance(amount, float) else Decimal(str(amount))
    except ArithmeticError as exc:
        raise ValueError(f"not an amount: {amount!r}") from exc
    if not value.is_finite():
        raise ValueError(f"not an amount: {amount!r}")
    return int((value / CENT).quantize(Decimal(1), rounding=ROUND_HALF_UP))


def format_cents(cents: int) -> str:
    """``1234`` -> ``"$12.34"``, ``-5`` -> ``"-$0.05"``, thousands with commas."""
    sign = "-" if cents < 0 else ""
    dollars, rest = divmod(abs(cents), 100)
    return f"{sign}${dollars:,}.{rest:02d}"


def share(cents: int, parts: int) -> list[int]:
    """Split *cents* into *parts* shares that differ by at most one cent and add up exactly.

    The first shares get the extra cents: ``share(100, 3) == [34, 33, 33]``.
    Raises ``ValueError`` when *parts* is less than 1.
    """
    if parts < 1:
        raise ValueError("parts must be at least 1")
    base, extra = divmod(cents, parts)
    return [base + 1 if i >= parts - extra else base for i in range(parts)]


def percent_of(cents: int, percent: Decimal | int | str) -> int:
    """*percent* % of *cents*, rounded half to even (banker's rounding) to a whole cent."""
    value = Decimal(cents) * Decimal(str(percent)) / Decimal(100)
    return int(value.quantize(Decimal(1), rounding=ROUND_HALF_EVEN))
