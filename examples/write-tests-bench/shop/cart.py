"""A cart: lines with prices, tax, free shipping and a total."""

from __future__ import annotations

from dataclasses import dataclass, field

from .money import format_cents, share
from .pricing import Coupon, line_price
from .tax import line_tax

FREE_SHIPPING_FROM = 5_000  # cents, before tax
SHIPPING = 799
MAX_QUANTITY = 1_000


@dataclass
class Line:
    sku: str
    unit_cents: int
    quantity: int
    category: str = "general"


@dataclass
class Cart:
    region: str
    lines: list[Line] = field(default_factory=list)
    coupon: Coupon | None = None

    def add(self, line: Line) -> None:
        """Add a line; the same SKU again adds to its quantity, up to 1,000 per SKU.

        Raises ``ValueError`` when the quantity would go over 1,000 (the cart is unchanged).
        """
        for existing in self.lines:
            if existing.sku == line.sku:
                if existing.quantity + line.quantity > MAX_QUANTITY:
                    raise ValueError(f"at most {MAX_QUANTITY} of {line.sku}")
                existing.quantity += line.quantity
                return
        if line.quantity > MAX_QUANTITY:
            raise ValueError(f"at most {MAX_QUANTITY} of {line.sku}")
        self.lines.append(line)

    def remove(self, sku: str) -> bool:
        """Drop the line of *sku*; True when there was one."""
        before = len(self.lines)
        self.lines = [line for line in self.lines if line.sku != sku]
        return len(self.lines) < before

    def subtotal(self) -> int:
        """Sum of the line prices in cents; the cart's coupon applies to every line it fits."""
        return sum(line_price(item.unit_cents, item.quantity, self.coupon) for item in self.lines)

    def tax(self) -> int:
        """Tax over the lines, each line rounded on its own."""
        return sum(
            line_tax(
                self.region,
                item.category,
                item.unit_cents,
                line_price(item.unit_cents, item.quantity, self.coupon),
            )
            for item in self.lines
        )

    def shipping(self) -> int:
        """7.99 dollars, free from 50 dollars of subtotal (before tax); 0 for an empty cart."""
        if not self.lines:
            return 0
        return 0 if self.subtotal() + self.tax() >= FREE_SHIPPING_FROM else SHIPPING

    def total(self) -> int:
        """Subtotal plus tax plus shipping, in cents."""
        return self.subtotal() + self.tax() + self.shipping()

    def split(self, people: int) -> list[int]:
        """The total split between *people*, to the cent (see ``money.share``)."""
        return share(self.total(), people)

    def receipt(self) -> str:
        """One line per item, then subtotal, tax, shipping and total."""
        rows = [
            f"{item.sku} x{item.quantity}: {format_cents(line_price(item.unit_cents, item.quantity, self.coupon))}"
            for item in self.lines
        ]
        rows += [
            f"Subtotal: {format_cents(self.subtotal())}",
            f"Tax: {format_cents(self.tax())}",
            f"Shipping: {format_cents(self.shipping())}",
            f"Total: {format_cents(self.total())}",
        ]
        return "\n".join(rows)
