"""The developer's test for the shipping bug: free shipping counts the subtotal before tax."""

from shop.cart import FREE_SHIPPING_FROM, SHIPPING, Cart, Line


def test_shipping_is_charged_below_the_limit_even_when_tax_lifts_it_over():
    cart = Cart(region="NY", lines=[Line("a", FREE_SHIPPING_FROM - 100, 1)])
    assert cart.shipping() == SHIPPING
