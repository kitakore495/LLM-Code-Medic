import pytest

from src.reduce import minimize, reduce_input


def test_nonmonotone_is_only_one_minimal():
    result = minimize("abc", lambda x: "bug" if len(x) in (0, 3) else "ok")
    assert result["status"] == "minimal"
    assert result["value"] == "abc"


def test_limits_and_unknown():
    assert minimize("ab", lambda x: "bug")["value"] == ""
    result = minimize([1, 2, 3, 4], lambda x: "bug", limit=4)
    assert (result["calls"], result["status"], result["value"]) == (4, "budget", [3, 4])
    assert minimize("x", lambda x: "bug" if x else None)["status"] == "inconclusive"
    with pytest.raises(ValueError, match="两次"):
        minimize("x", iter_probe(["bug", "ok"]))
    with pytest.raises(ValueError, match="最终"):
        minimize("", iter_probe(["bug", "bug", None]))


def iter_probe(values):
    results = iter(values)
    return lambda _: next(results)


def test_real_worker(scratch):
    (scratch / "case.py").write_text(
        "from pathlib import Path\n"
        "def parse(x):\n"
        "    assert not Path('marker').exists()\n"
        "    Path('marker').touch()\n"
        "    if '!' in x: raise ValueError('a')\n"
        "    raise ValueError('b')\n"
    )
    request = {"path": "case.py", "name": "parse", "value": "abc!d"}
    result = reduce_input(scratch, request)
    assert result["value"] == "!"
    assert result["status"] == "minimal"
    assert result["failure"] == "builtins.ValueError @ case.py:5 parse"
    assert not (scratch / "marker").exists()
    for bad in (
        {"name": "_parse"},
        {"path": "../case.py"},
        {"value": 1},
        {"value": "x" * 513},
        {"sha": "stale"},
    ):
        with pytest.raises(ValueError):
            reduce_input(scratch, request | bad)


@pytest.mark.parametrize(
    "code,reason",
    [
        ("raise ValueError()", "不确定"),
        ("def parse(x,y): pass", "不确定"),
        ("def parse(x): return x", "没有触发"),
        ("def parse(x): yield x", "不确定"),
        ("def parse(x):\n while True: pass", "不确定"),
    ],
)
def test_not_a_failure(scratch, code, reason):
    (scratch / "case.py").write_text(code)
    with pytest.raises(ValueError, match=reason):
        reduce_input(scratch, {"path": "case.py", "name": "parse", "value": [1]})


def test_all_failure_sets_for_three_distinct_characters():
    # abc always fails. Each of its seven proper subsequences can fail independently.
    smaller = ["", "a", "b", "c", "ab", "ac", "bc"]
    for mask in range(128):
        failures = {"abc"} | {s for i, s in enumerate(smaller) if mask & (1 << i)}
        for limit in (3, 4, 5, 6, 7, 8, 9, 10):
            result = minimize("abc", lambda x, f=failures: "bug" if x in f else "ok", limit=limit)
            out = result["value"]
            assert result["calls"] <= limit
            assert out in failures
            if limit == 10:
                assert result["status"] == "minimal"
            if result["status"] == "minimal":
                assert all(out[:i] + out[i + 1 :] not in failures for i in range(len(out)))
