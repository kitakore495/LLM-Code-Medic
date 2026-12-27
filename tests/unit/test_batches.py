from unittest.mock import Mock

import pytest

from src import challenge as c
from src.amplify import amplify
from src.workspace import digest, snapshot


def setup(root, count=5):
    (root / "fees.py").write_text(
        "".join(f"def fee{i}(x): return x >= 100\n" for i in range(count))
    )
    (root / "test_price.py").write_text(
        "import fees\n" + "".join(f"def test_fee{i}(): assert fees.fee{i}(100)\n" for i in range(4))
    )
    return {"path": "fees.py", "start": 1, "end": count, "sha": digest(snapshot(root)["fees.py"])}


def preview(root, scope):
    return c.challenge(root, scope | {"preview": True}, trusted=True)


def test_all_batches_and_fifth_draft(scratch):
    scope = setup(scratch)
    plan = preview(scratch, scope)
    assert plan["total"] == 5
    scope["planId"] = plan["planId"]
    first = c.challenge(scratch, scope, trusted=True)
    assert [p["status"] for p in first["probes"]] == ["CAUGHT"] * 4
    tail = scope | {"offset": 4}
    last = c.challenge(scratch, tail, trusted=True)
    assert first["baselineId"] == last["baselineId"]
    (site,) = last["probes"]
    assert site["status"] == "SURVIVED" and site["line"] == 5
    payload = {
        "scope": tail,
        "checks": [["fees.fee4", [100], True]],
        "reviewed": last["reviewed"],
        "survivors": [["fees.py", 5, site["col"]]],
    }
    draft = amplify(scratch, payload, trusted=True)
    assert draft["covered"] == 1
    (scratch / draft["filename"]).write_text(draft["code"], "utf8")
    with pytest.raises(ValueError):
        c.challenge(scratch, tail, trusted=True)
    updated = tail | {
        "planId": preview(scratch, {k: v for k, v in scope.items() if k != "planId"})["planId"]
    }
    assert c.challenge(scratch, updated, trusted=True)["probes"][0]["status"] == "CAUGHT"


def test_offsets_and_changed_scope(scratch, monkeypatch):
    scope = setup(scratch, 9)
    fake = Mock(return_value={"exit": 0, "cases": {"ok": "passed"}})
    monkeypatch.setattr(c, "run_tests", fake)
    key = preview(scratch, scope)["planId"]
    assert not fake.called
    for offset in (-1, True, 1, 3, 12, "4"):
        with pytest.raises(ValueError):
            c.challenge(scratch, scope | {"planId": key, "offset": offset}, trusted=True)
    for extra in ({}, {"planId": "old"}, {"planId": key, "start": 2}):
        with pytest.raises(ValueError):
            c.challenge(scratch, scope | extra | {"offset": 4}, trusted=True)
    assert not fake.called
    lines = []
    for offset in [0, 4, 8]:
        page = c.challenge(scratch, scope | {"planId": key, "offset": offset}, trusted=True)
        lines.extend(r["line"] for r in page["probes"])
    assert lines == list(range(1, 10))
    assert fake.call_count == 12


def test_stop_before_mutation_if_tests_change(scratch, monkeypatch):
    scope = setup(scratch)
    fake = Mock(return_value={"exit": 0, "cases": {"ok": "passed"}})
    monkeypatch.setattr(c, "run_tests", fake)
    first = c.challenge(scratch, scope, trusted=True)
    fake.reset_mock()
    fake.return_value = {"exit": 0, "cases": {"different": "passed"}}
    with pytest.raises(ValueError, match="测试用例"):
        c.challenge(
            scratch,
            scope | {"offset": 4, "planId": first["planId"], "baselineId": first["baselineId"]},
            trusted=True,
        )
    assert fake.call_count == 1
