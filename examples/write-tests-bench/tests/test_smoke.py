from shop.money import format_cents


def test_format():
    assert format_cents(1234) == "$12.34"
