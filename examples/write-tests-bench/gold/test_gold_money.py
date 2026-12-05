"""The developer's test for the share bug: the first shares get the extra cents."""

from shop.money import share


def test_extra_cents_go_to_the_first_shares():
    assert share(100, 3) == [34, 33, 33]
