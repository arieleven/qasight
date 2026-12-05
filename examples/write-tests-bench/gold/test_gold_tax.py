"""The developer's test for the tax bug: exactly 110.00 of NY clothing is exempt."""

from shop.tax import is_exempt


def test_ny_clothing_at_the_limit_is_exempt():
    assert is_exempt("NY", "clothing", 11_000)
