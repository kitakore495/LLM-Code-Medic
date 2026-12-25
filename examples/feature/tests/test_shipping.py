from shop.fees import shipping_fee
from shop.receipt import shipping_label


def test_small_order():
    assert shipping_fee(60) == 8
    assert shipping_label(60) == "standard"


def test_threshold():
    assert shipping_fee(100) == 0
    assert shipping_label(100) == "free"
