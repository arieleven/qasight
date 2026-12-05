"""Sales tax by region, with exempt categories."""

from __future__ import annotations

from decimal import Decimal

from .money import percent_of

RATES: dict[str, Decimal] = {
    "CA": Decimal("7.25"),
    "NY": Decimal("4"),
    "TX": Decimal("6.25"),
    "OR": Decimal("0"),
}
EXEMPT: dict[str, frozenset[str]] = {
    "CA": frozenset({"food", "medicine"}),
    "NY": frozenset({"food", "medicine", "clothing"}),
    "TX": frozenset({"food"}),
}
# New York exempts clothing only under this many cents per item.
NY_CLOTHING_LIMIT = 11_000


def rate(region: str) -> Decimal:
    """The percent rate of *region* (case-insensitive); ``KeyError`` for an unknown one."""
    return RATES[region.upper()]


def is_exempt(region: str, category: str, unit_cents: int) -> bool:
    """Whether an item of *category* at *unit_cents* each pays no tax in *region*.

    New York's clothing exemption stops at 110 dollars per item: an item of exactly
    110.00 is still exempt, 110.01 is taxed.
    """
    region = region.upper()
    if category not in EXEMPT.get(region, frozenset()):
        return False
    if region == "NY" and category == "clothing":
        return unit_cents <= NY_CLOTHING_LIMIT
    return True


def line_tax(region: str, category: str, unit_cents: int, line_cents: int) -> int:
    """Tax on one line in cents, rounded half to even per line; 0 when exempt."""
    if is_exempt(region, category, unit_cents):
        return 0
    return percent_of(line_cents, rate(region))
