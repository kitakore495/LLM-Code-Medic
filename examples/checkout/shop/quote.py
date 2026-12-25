from .rates import delivery_fee


def quote(subtotal):
    return subtotal + delivery_fee(subtotal)

