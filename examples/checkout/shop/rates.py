FREE_FROM = 100


def delivery_fee(subtotal):
    return 0 if subtotal > FREE_FROM else 8

