"""Four small synthetic repairs separate from the v7.7 selection experiments."""

from .cases import case


def tasks():
    yield case(
        "duration",
        {
            "clockwork/api": "from .units import minutes\ndef duration(seconds):\n    return minutes(seconds)",
            "clockwork/units": "def minutes(seconds):\n    return seconds // 60",
            "display/units": "def minutes(seconds):\n    return str(seconds / 60)",
            "legacy/api": "def duration(seconds):\n    return seconds",
        },
        """from clockwork.api import duration

def test_bill_started_minutes():
    assert duration(61) == 2

def test_exact():
    assert duration(120) == 2""",
        """from clockwork.units import minutes
def test_all_seconds():
    for n in range(241):
        assert minutes(n) == (n+59)//60""",
        [("clockwork/units", "seconds // 60", "(seconds + 59) // 60")],
    )
    yield case(
        "tags",
        {
            "taglib/public": "from .clean import canonical as normalize\ndef labels(values):\n    return sorted(set(normalize(values)))",
            "taglib/clean": "def canonical(values):\n    return [v.strip().lower() for v in values if v]",
            "old/clean": "def canonical(values):\n    return list(values)",
            "web/labels": "def labels(values):\n    return ','.join(values)",
        },
        """from taglib.public import labels

def test_ignore_blank():
    assert labels([' A ', ' ', 'b']) == ['a', 'b']

def test_duplicates():
    assert labels(['A','a']) == ['a']""",
        """from taglib.clean import canonical
def test_keep_order_and_duplicates():
    assert canonical(['Z', '  ', 'z','\\t',' y ', '']) == ['z','z','y']""",
        [("taglib/clean", "if v]", "if v.strip()]")],
    )
    yield case(
        "overlap",
        {
            "schedule/slots": "def overlaps(a,b):\n    return max(a[0], b[0]) <= min(a[1], b[1])",
            "schedule/check": "from .slots import overlaps\ndef free(slot, others):\n    return not any(overlaps(slot,o) for o in others)",
            "legacy/check": "def free(slot, others):\n    return slot not in others",
            "ui/slots": "def overlaps(a,b):\n    return a==b",
        },
        """from schedule.check import free
def test_adjacent_is_free():
    assert free((1,3), [(3,6)])

def test_collision():
    assert not free((1,4), [(3,6)])""",
        """from schedule.slots import overlaps
def test_half_open():
    for i in range(6):
        for j in range(i,7):
            assert overlaps((i,j),(2,4)) == bool(set(range(i,j)) & {2,3})""",
        [("schedule/slots", " <= ", " < ")],
    )
    yield case(
        "cart",
        {
            "basket/items": "def subtotal(rows):\n    return sum(price for price, qty in rows)",
            "basket/receipt": "from .items import subtotal\ndef summary(rows):\n    return subtotal(rows), len(rows)",
            "legacy/items": "def subtotal(rows):\n    return sum(rows)",
            "demo_view/receipt": "def summary(rows):\n    return str(rows)",
        },
        """from basket.receipt import summary
def test_unit_count_and_total():
    assert summary([(4,2),(7,1)]) == (15,3)

def test_empty():
    assert summary([]) == (0,0)""",
        """from basket.items import subtotal
from basket.receipt import summary
def test_multiple_quantities():
    for q in range(5):
        rows=[(2,q),(0,3)]
        assert subtotal(rows)==2*q
        assert summary(rows)==(2*q,q+3)""",
        [
            ("basket/items", "sum(price for", "sum(price * qty for"),
            ("basket/receipt", "len(rows)", "sum(qty for _, qty in rows)"),
        ],
    )
