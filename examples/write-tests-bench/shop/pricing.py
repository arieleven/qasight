"""Unit prices with quantity tiers, and coupons."""

from __future__ import annotations

from dataclasses import dataclass

from .money import percent_of

# (minimum quantity, percent off), checked from the largest minimum down.
TIERS: tuple[tuple[int, int], ...] = ((100, 15), (50, 10), (10, 5))
MAX_COUPON_PERCENT = 50


@dataclass(frozen=True)
class Coupon:
    code: str
    percent: int = 0  # percent off the line
    amount: int = 0  # cents off the line, after the percent
    min_quantity: int = 1


def tier_percent(quantity: int) -> int:
    """Percent off for buying *quantity* units: 5 from 10, 10 from 50, 15 from 100, else 0."""
    for minimum, percent in TIERS:
        if quantity >= minimum:
            return percent
    return 0


def line_price(unit_cents: int, quantity: int, coupon: Coupon | None = None) -> int:
    """Price of *quantity* units in cents, after the tier and an optional coupon.

    The tier comes off first; then the coupon's percent (capped at 50) off what is left,
    then its fixed amount. A coupon only applies from its ``min_quantity``. A line never
    costs less than 0. Raises ``ValueError`` for a negative unit price or a quantity
    under 1.
    """
    if unit_cents < 0:
        raise ValueError("unit price can't be negative")
    if quantity < 1:
        raise ValueError("quantity must be at least 1")
    gross = unit_cents * quantity
    price = gross - percent_of(gross, tier_percent(quantity))
    if coupon is not None and quantity >= coupon.min_quantity:
        price -= percent_of(price, min(coupon.percent, MAX_COUPON_PERCENT))
        price -= coupon.amount
    return max(price, 0)


def best_coupon(unit_cents: int, quantity: int, coupons: list[Coupon]) -> Coupon | None:
    """The coupon giving the lowest line price, or None when none lowers it.

    On a tie the coupon listed first wins.
    """
    best: Coupon | None = None
    best_price = line_price(unit_cents, quantity)
    for coupon in coupons:
        price = line_price(unit_cents, quantity, coupon)
        if price < best_price:
            best, best_price = coupon, price
    return best
