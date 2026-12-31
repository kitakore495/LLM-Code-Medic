from xml.etree.ElementTree import Element

import pytest

from eval.progress_trial import PROBES, probe
from src.assertion_progress import compare, edit_distance, measure
from src.engine import repair
from src.verify import transitions


def observe(source, message, path="test_x.py"):
    failure = Element("failure", message=message)
    failure.text = f"{path}:1: in test_sample\nE   {message}"
    return measure({path: source}, failure)


@pytest.mark.parametrize(
    "left,right,n",
    [("", "a", 1), ("a", "", 1), ("kitten", "sitting", 3), ("新", "旧", 1), ("xy", "xy", 0)],
)
def test_distance(left, right, n):
    assert edit_distance(left, right) == n


@pytest.mark.parametrize(
    "source,message",
    [
        ("assert x == target", "assert 1 == 3"),
        ("assert x == 3", "assert 1 == 2"),
        ("assert x == 3", "assert True == 3"),
        ("assert x == 3", "assert f() == 3"),
        ("assert x == 3", "assert 1.2 == 3"),
        ("assert x == 3", "assert 1 != 3"),
        ("assert x == 3, 'oops'", "assert 1 == 3"),
        ("assert x == 3", "assert 1 == 3 == 4"),
        ("assert x == 'a'", "assert 'abc...' == 'a'"),
        ("assert x == 'a'", "assert '" + "b" * 129 + "' == 'a'"),
        ("assert x == 3", "assert 10000000000000000 == 3"),
        ("assert x == 3", "SyntaxError"),
    ],
)
def test_refuse_unclear_values(source, message):
    assert observe(source, message) is None


def test_test_file_and_no_raw_values():
    assert observe("assert x == 3", "assert 1 == 3", "app.py") is None
    result = observe("assert x == 'abc'", "AssertionError: assert 'xyz' == 'abc'")
    assert result == {
        "metric": "levenshtein",
        "site": ("test_x.py", 1, "test_sample"),
        "distance": 3,
    }


def test_same_site_and_no_other_changes():
    baseline = {"cases": {"id": "failure", "ok": "passed"}}
    delta = transitions(baseline, baseline)
    old = {"id": observe("assert x == -5", "assert 0 == -5")}
    new = {"id": observe("assert x == -5", "assert -4 == -5")}
    assert compare(old, new, delta)["closer"]
    for key in delta:
        assert compare(old, new, {**delta, key: [*delta[key], "other"]}) is None
    new["id"]["site"] = ("test_x.py", 9, "test_sample")
    assert compare(old, new, delta) is None
    assert compare(old, {}, delta) is None


@pytest.mark.parametrize(
    "name,rounds,success",
    [("near", 2, True), ("misleading", 2, False), ("overshoot", 1, False), ("format", 2, True)],
)
def test_real_pytest_decisions(name, rounds, success):
    rows = probe(PROBES[name])
    assert rows["agent"]["rounds"] == 1
    assert rows["distance"]["rounds"] == rounds
    assert (rows["distance"]["status"] == "VERIFIED") is success
    if name == "overshoot":
        assert rows["fixed"]["status"] == "VERIFIED"


def test_requires_agent(scratch):
    with pytest.raises(ValueError, match="Agent"):
        repair(scratch, trusted=True, replay=[{}], retry_progress=True)
