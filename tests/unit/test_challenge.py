from unittest.mock import Mock

import pytest

from eval.challenge import CODE, TESTS
from src import challenge as c
from src.verify import snapshot_id
from src.workspace import digest


def request(text, start=1, end=4):
    return {"path": "fees.py", "sha": digest(text), "start": start, "end": end}


def test_saved_tests_and_real_mutants(scratch):
    (scratch / "fees.py").write_bytes(CODE.encode())
    tests = scratch / "test_fees.py"
    tests.write_bytes((TESTS + "\ndef test_equal(): assert fee(100)==0\n").encode())
    old = tests.read_bytes()
    report = c.challenge(scratch, request(CODE), trusted=True)
    assert [p["status"] for p in report["probes"]] == ["SURVIVED", "CAUGHT"]
    assert "test_equal" in report["probes"][1]["failed"][0]
    assert (scratch / "fees.py").read_bytes() == CODE.encode() and tests.read_bytes() == old


@pytest.mark.parametrize(("op", "expected"), [(">=", ">"), ("<=", "<"), ("<", "<="), ("> ", ">= ")])
def test_utf8_and_crlf(op, expected):
    code = f"\ufeff结果 = 金额 {op} 100  # >= 保持注释\r\n"
    files = {"fees.py": code}
    _, probes = c.plan(files, request(code, 1, 1))
    assert len(probes) == 1
    assert c.mutate(files, probes[0])["fees.py"] == code.replace(op, expected, 1)


def test_changed_lines_only():
    old = CODE.replace("if express:", "if urgent:")
    files = {"fees.py": old}
    change = {"path": "fees.py", "text": CODE, "after": digest(CODE)}
    data = {"changes": [change], "snapshot": snapshot_id(files)}
    candidate, probes = c.plan(files, data)
    assert candidate["fees.py"] == CODE and files["fees.py"] == old
    assert [p["line"] for p in probes] == [2]
    with pytest.raises(ValueError):
        c.plan(files, {**data, "snapshot": "old"})


@pytest.mark.parametrize(
    "change", [{"sha": "old"}, {"path": "../fees.py"}, {"start": 0}, {"end": 500}]
)
def test_reject_invalid_references(change):
    with pytest.raises(ValueError):
        c.plan({"fees.py": CODE}, {**request(CODE), **change})


def test_no_execution_untrusted_or_empty(scratch, monkeypatch):
    runner = Mock()
    monkeypatch.setattr(c, "run_tests", runner)
    (scratch / "fees.py").write_bytes(CODE.encode())
    with pytest.raises(ValueError):
        c.challenge(scratch, request(CODE))
    assert c.challenge(scratch, request(CODE, 3, 3), trusted=True)["status"] == "EMPTY"
    runner.assert_not_called()


@pytest.mark.parametrize(
    "bad",
    [
        {"exit": 0, "cases": {"x": "skipped"}},
        {"exit": 1, "cases": {"x": "failure"}},
        {"exit": 0, "cases": {}},
        {"error": "timeout", "cases": {}},
    ],
)
def test_bad_baseline_and_inconclusive_run(scratch, monkeypatch, bad):
    (scratch / "fees.py").write_bytes(CODE.encode())
    runner = Mock(return_value=bad)
    monkeypatch.setattr(c, "run_tests", runner)
    assert c.challenge(scratch, request(CODE), trusted=True)["status"] == "UNVERIFIED"
    assert runner.call_count == 1
    assert c.classify({"cases": {"a": "passed"}}, bad) == ("UNKNOWN", [])


def test_limit_and_changed_snapshot(scratch, monkeypatch):
    code = "x = n >= 10\n" * 9
    p = scratch / "fees.py"
    p.write_bytes(code.encode())
    runner = Mock(return_value={"exit": 0, "cases": {"x": "passed"}})
    monkeypatch.setattr(c, "run_tests", runner)
    result = c.challenge(scratch, request(code, 1, 9), trusted=True)
    assert result["total"] == 9 and len(result["probes"]) == 4 and runner.call_count == 5

    def change(*args, **kwargs):
        p.write_bytes(b"x = 1")
        return runner.return_value

    monkeypatch.setattr(c, "run_tests", change)
    assert c.challenge(scratch, request(code, 1, 9), trusted=True)["status"] == "UNVERIFIED"
