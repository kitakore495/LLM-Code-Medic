"""Synthetic Python tasks. No model ever receives gold or hidden sources."""

import json
from dataclasses import dataclass
from pathlib import Path

from src.workspace import snapshot


@dataclass(frozen=True)
class Task:
    name: str
    files: dict[str, str]
    gold: list[dict[str, str]]
    hidden: str


def case(name, sources, tests, hidden, gold):
    files = {p + ".py": s + "\n" for p, s in sources.items()}
    files["tests/test_contract.py"] = tests + "\n"
    edits = [{"path": p + ".py", "old": old, "new": new} for p, old, new in gold]
    return Task(name, files, edits, hidden + "\n")


def tasks():
    root = Path(__file__).resolve().parents[1] / "examples" / "checkout"
    yield Task(
        "checkout",
        snapshot(root),
        json.loads((root / "replay.json").read_text())["edits"],
        """from shop.receipt import receipt
from shop.quote import quote

def test_near_threshold():
    for amount in [0, 50, 99, 99.99, 100, 100.5, 165]:
        assert quote(amount) == (amount if amount >= 100 else amount + 8)
        assert receipt(amount) == ("free" if amount >= 100 else "standard")
""",
    )

    yield case(
        "pagination",
        {
            "report/api": "from .paging import window as bounds\ndef page(rows, number, size):\n    start, stop = bounds(number, size)\n    return rows[start:stop]",
            "report/paging": "def window(number, size):\n    start = (number - 1) * size\n    return start, start + size - 1",
            "ui/paging": "def window(number, size):\n    return (number, size)",
            "legacy/api": "def page(rows, number, size):\n    return rows[:size]",
            "ui/toolbar": "def page(rows, number, size):\n    return str(number)",
            "ui/preview": "def preview(rows):\n    return rows[0]",
        },
        """from report.api import page

def test_second_page():
    assert page(list(range(8)), 2, 3) == [3, 4, 5]

def test_empty_page():
    assert page([], 2, 3) == []""",
        """from report.api import page
from report.paging import window

def test_windows():
    for n in range(1, 5):
        for s in (1, 2, 4):
            assert window(n,s) == ((n-1)*s,n*s)
            assert page(list(range(7)),n,s) == list(range(7))[(n-1)*s:n*s]""",
        [("report/paging", "start + size - 1", "start + size")],
    )

    yield case(
        "inventory",
        {
            "store/summary": "from .count import available\ndef status(stock, holds):\n    return 'sold' if available(stock, holds) < 0 else 'open'",
            "store/count": "def available(stock, holds):\n    return stock - len(holds)",
            "admin/summary": "def status(stock, holds):\n    return stock",
            "admin/count": "def available(stock, holds):\n    return bool(stock)",
            "ui/status": "def status(stock, holds):\n    return str(stock)",
        },
        """from store.count import available
from store.summary import status

def test_held_units():
    assert available(8, [2, 3]) == 3

def test_exact():
    assert status(2, [1, 1]) == 'sold'

def test_open():
    assert status(3, []) == 'open'""",
        """from store.count import available
from store.summary import status

def test_signed_availability():
    for units in (0,1,5,12):
        for holds in ([],[1],[0,2],[2,3]):
            assert available(units, holds) == units-sum(holds)
            assert status(units, holds) == ('sold' if units <= sum(holds) else 'open')""",
        [("store/count", "len(holds)", "sum(holds)"), ("store/summary", "< 0", "<= 0")],
    )

    yield case(
        "aliases",
        {
            "records/export": "from . import text as codec\ndef row(names):\n    return [codec.normalize(s) for s in names]",
            "records/text": "def normalize(value):\n    return value.strip().lower()",
            "accounts/text": "def normalize(value):\n    return value.lower()",
            "legacy/export": "def row(names):\n    return [s.upper() for s in names]",
            "debug/row": "def row(names):\n    return list(names)",
        },
        """from records.export import row

def test_preserve_case():
    assert row([' Ada ', 'Lin']) == ['Ada','Lin']

def test_empty():
    assert row([]) == []""",
        """from records.text import normalize

def test_contract():
    for value in [' X ', 'École', '', 'Mi XeD', 'ẞ']:
        assert normalize(value) == value.strip()""",
        [("records/text", "value.strip().lower()", "value.strip()")],
    )

    yield case(
        "retry",
        {
            "jobs/runner": "from .backoff import delay\ndef schedule(count):\n    return [delay(i) for i in range(count)]",
            "jobs/backoff": "from .policy import CAP\ndef delay(i):\n    return min(CAP, 2 * i)",
            "jobs/policy": "CAP = 8",
            "ui/runner": "def schedule(count):\n    return list(range(count))",
            "worker/schedule": "def schedule(count):\n    return []",
            "archive/backoff": "def delay(i):\n    return 0",
        },
        """from jobs.runner import schedule

def test_exponential():
    assert schedule(6) == [1,2,4,8,8,8]

def test_none():
    assert schedule(0) == []""",
        """from jobs.backoff import delay

def test_cap():
    assert [delay(i) for i in range(12)] == [min(8,2**i) for i in range(12)]""",
        [("jobs/backoff", "2 * i", "2 ** i")],
    )

    yield case(
        "cache",
        {
            "cache/lookup": "def get_or(mapping, key, fallback):\n    return mapping.get(key) or fallback",
            "cache/api": "from .lookup import get_or\ndef read(mapping,key):\n    return get_or(mapping,key,'missing')",
            "cache/write": "def put(mapping,key,value):\n    mapping[key]=value",
            "settings/lookup": "def get_or(mapping, key, fallback):\n    return fallback",
            "network/reader": "def read(mapping,key):\n    return mapping[key]",
        },
        """from cache.api import read

def test_zero():
    assert read({'n':0},'n') == 0

def test_missing():
    assert read({},'n') == 'missing'""",
        """from cache.lookup import get_or

def test_falsy():
    for value in (0, False, '', [], None):
        assert get_or({'x':value},'x','missing') is value
    assert get_or({},'x',99)==99""",
        [("cache/lookup", "mapping.get(key) or fallback", "mapping.get(key, fallback)")],
    )
