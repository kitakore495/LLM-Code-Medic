import json

import pytest

from src.reduce import reduce_input
from src.relations import RelationMatch, check_relation


def execute(scratch, expression, value, rule):
    (scratch / "sample.py").write_text(f"def compute(x): return {expression}\n", "utf8")
    return reduce_input(
        scratch, {"path": "sample.py", "name": "compute", "value": value, "relation": rule}
    )


@pytest.mark.parametrize(
    "rule,value,correct,faulty,size",
    [
        ("reverse", [4, 1, 3], "sorted(x)", "x", 2),
        ("reverse", "abcd", "max(x)", "x[0]", 2),
        ("duplicate", [1, 2, 1], "len(set(x))", "len(x)", 1),
        ("duplicate", "abca", "sorted(set(x))", "sorted(x)", 1),
    ],
)
def test_paired_controls(scratch, rule, value, correct, faulty, size):
    with pytest.raises(RelationMatch):
        execute(scratch, correct, value, rule)
    result = execute(scratch, faulty, value, rule)
    assert result["status"] == "minimal"
    assert len(result["value"]) == size
    x = result["value"]
    assert json.loads(result["otherJson"]) == (x[::-1] if rule == "reverse" else x + x)
    assert result["leftJson"] != result["rightJson"]


def test_blind_spot(scratch):
    with pytest.raises(RelationMatch):
        execute(scratch, "0", [3, 2], "reverse")


@pytest.mark.parametrize(
    "value,rule",
    [
        ("aba", "reverse"),
        ([], "duplicate"),
        ([1.0], "reverse"),
        ("a" * 257, "duplicate"),
        ("a", "eval"),
    ],
)
def test_invalid(value, rule):
    with pytest.raises(ValueError):
        check_relation(value, rule, lambda x: pytest.fail("must skip"))


@pytest.mark.parametrize("expression", ["1/0", "tuple(x)", "set(x)", "float('nan')", "'x'*4097"])
def test_inconclusive(scratch, expression):
    with pytest.raises(ValueError, match="不确定"):
        execute(scratch, expression, [1, 2], "reverse")


def test_unstable():
    outputs = iter(["1", "2", "1", "3"])
    with pytest.raises(ValueError, match="不稳定"):
        check_relation("abc", "reverse", lambda x: next(outputs))


def test_unknown_subsets():
    result = check_relation("abc", "reverse", lambda x: x if len(x) >= 3 else None)
    assert result["status"] == "inconclusive"
    assert result["value"] == "abc"


def test_large_id(scratch):
    result = execute(scratch, "x[0]", [9007199254740993, 9007199254740992], "reverse")
    assert result["leftJson"] == "9007199254740993"
