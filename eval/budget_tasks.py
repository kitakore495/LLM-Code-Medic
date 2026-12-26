"""Fresh acceptance cases. Only visible source and public test failures reach generation."""

from .cases import case


def tasks():
    yield case(
        "compress",
        {
            "runs_lib/api": "from .encoding import encode\ndef compact(text):\n    return list(encode(text))",
            "runs_lib/encoding": """def encode(text):
    if not text:
        return
    last, count = text[0], 0
    for ch in text:
        if ch != last:
            yield last, count
            last, count = ch, 0
        count += 1""",
            "legacy/encoding": "def encode(text):\n    return text.encode()",
            "client/api": "def compact(text):\n    return text.strip()",
        },
        """from runs_lib.api import compact

def test_groups():
    assert compact("aabbc") == [('a', 2), ('b', 2), ('c', 1)]

def test_empty():
    assert compact("") == []""",
        """from runs_lib.encoding import encode
def test_terminal_runs():
    for s in ('z','a'*40,'aba','  AA','漢字字'):
        pairs = list(encode(s))
        assert all(n>0 for _,n in pairs)
        assert ''.join(c*n for c,n in pairs)==s
        assert all(a[0]!=b[0] for a,b in zip(pairs,pairs[1:]))""",
        [("runs_lib/encoding", "        count += 1", "        count += 1\n    yield last, count")],
    )
    yield case(
        "calendar",
        {
            "leave/api": """from .work import business
def billable(start, end, holidays):
    days = business(start,end)
    return len(days) - len(holidays)""",
            "leave/work": """from datetime import timedelta
def business(start,end):
    days = []
    while start < end:
        if start.weekday() < 5:
            days.append(start)
        start += timedelta(days=1)
    return days""",
            "audit/work": "def business(start,end):\n    return (end-start).days",
            "legacy/api": "def billable(start,end,holidays):\n    return 0",
        },
        """from datetime import date
from leave.api import billable

def test_week_inclusive():
    assert billable(date(2025,1,3),date(2025,1,6),[]) == 2
    assert billable(date(2025,1,3),date(2025,1,6),[date(2025,1,4)]) == 2

def test_holiday():
    assert billable(date(2025,1,6),date(2025,1,7),[date(2025,1,6)]) == 1""",
        """from datetime import date
from leave.work import business
from leave.api import billable
def test_dates():
    fri,mon=date(2025,1,3),date(2025,1,6)
    assert business(fri,mon)==[fri,mon]
    assert billable(fri,mon,[fri,fri,date(2025,1,9)])==1
    assert billable(mon,mon,[])==1""",
        [
            ("leave/work", "start < end", "start <= end"),
            ("leave/api", "len(days) - len(holidays)", "len(set(days) - set(holidays))"),
        ],
    )
    yield case(
        "queue_order",
        {
            "dispatch/api": """from .priority import key
def dispatch(rows,limit):
    ranked = sorted(rows,key=key)
    return [name for name, score in ranked[:limit+1]]""",
            "dispatch/priority": """def key(row):
    name, score = row
    return score""",
            "audit/priority": "def key(row):\n    return row[0]",
            "legacy/api": "def dispatch(rows,limit):\n    return rows[:limit]",
        },
        """from dispatch.api import dispatch

def test_highest_first():
    assert dispatch([('a',1),('c',3),('b',2)],2) == ['c','b']

def test_empty():
    assert dispatch([],3)==[]""",
        """from dispatch.api import dispatch
from dispatch.priority import key
def test_stability_and_limit():
    rows=[('x',2),('y',2),('z',-1)]
    assert key(rows[0]) < key(rows[2])
    for limit in range(5):
        assert dispatch(rows,limit)==['x','y','z'][:limit]""",
        [
            ("dispatch/api", "ranked[:limit+1]", "ranked[:limit]"),
            ("dispatch/priority", "return score", "return -score"),
        ],
    )
