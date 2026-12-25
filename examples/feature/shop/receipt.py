from .fees import shipping_fee


def shipping_label(amount):
    return "free" if shipping_fee(amount) == 0 else "standard"
