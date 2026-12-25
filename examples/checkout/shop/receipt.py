from .rates import FREE_FROM


def receipt(subtotal):
    return "free" if subtotal > FREE_FROM else "standard"

