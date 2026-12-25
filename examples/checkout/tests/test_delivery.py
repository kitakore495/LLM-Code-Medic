from shop.quote import quote
from shop.receipt import receipt


def test_threshold_price():
    assert quote(100) == 100


def test_threshold_receipt():
    assert receipt(100) == "free"


def test_regular():
    assert quote(90) == 98
    assert receipt(90) == "standard"


def test_large():
    assert quote(110) == 110
    assert receipt(110) == "free"

