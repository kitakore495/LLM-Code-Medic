import json
import runpy
from unittest.mock import Mock

import pytest

from eval.feature import ROOT, fixture
from src import edit
from src.workspace import snapshot


def ready():
    request, demo = fixture()
    return {**request, **edit.propose(ROOT, request, replay=demo)}


def test_preview_never_executes_or_sends_checks(monkeypatch):
    request, demo = fixture()
    mock = Mock(return_value=({"edits": demo["edits"]}, {}))
    monkeypatch.setattr(edit, "request_json", mock)
    monkeypatch.setattr(
        edit, "run_tests", Mock(side_effect=AssertionError("execution before review"))
    )
    preview = edit.propose(ROOT, request, provider="deepseek")
    assert preview["status"] == "PROPOSED"
    assert len(preview["changes"]) == 2
    payload = mock.call_args.args[1]
    assert set(payload) == {"task", "files"}
    assert all(b["path"].startswith("shop/") for b in payload["files"])
    assert "test_requirement" not in json.dumps(payload)
    with pytest.raises(ValueError):
        edit.verify(ROOT, {**request, **preview})


def test_acceptance_distinguishes_partial_patch():
    original = snapshot(ROOT)
    req = ready()
    partial = {**req, "edits": req["edits"][:1]}
    no_contract = edit.verify(ROOT, {**partial, "checks": []}, trusted=True)
    assert no_contract["status"] == "REGRESSION_PASSED"
    rejected = edit.verify(ROOT, partial, trusted=True)
    assert rejected["status"] == "REJECTED" and not rejected["changes"]
    assert sorted(rejected["acceptance"]["after"].values()) == ["failure", "passed"]
    ok = edit.verify(ROOT, req, trusted=True)
    assert ok["status"] == "VERIFIED" and len(ok["changes"]) == 2
    assert snapshot(ROOT) == original


def test_existing_behavior_not_new_evidence():
    req = ready()
    req["checks"] = [["shop.fees.shipping_fee", [50], 8]]
    result = edit.verify(ROOT, req, trusted=True)
    assert result["status"] == "UNVERIFIED" and not result["changes"]


@pytest.mark.parametrize(
    "field,value", [("end", 999), ("start", 0), ("sha", "x"), ("path", "../outside.py")]
)
def test_bad_context_rejected_before_upload(monkeypatch, field, value):
    req, _ = fixture()
    req["sources"][0][field] = value
    call = Mock()
    monkeypatch.setattr(edit, "request_json", call)
    with pytest.raises(ValueError):
        edit.propose(ROOT, req, provider="gemini")
    call.assert_not_called()


@pytest.mark.parametrize(
    "checks",
    [
        None,
        [[]],
        [["os.getcwd", [], "x"]],
        [["shop.fees.__dict__", [], {}]],
        [["shop.fees.shipping_fee", "1", 0]],
        [["shop.fees.shipping_fee", [], 0]] * 9,
    ],
)
def test_bad_contract(checks):
    with pytest.raises(ValueError):
        edit.contract(snapshot(ROOT), checks)


def test_stale_and_unseen_edits_blocked(monkeypatch):
    req = ready()
    run = Mock()
    monkeypatch.setattr(edit, "run_tests", run)
    with pytest.raises(ValueError):
        edit.verify(ROOT, {**req, "snapshot": "stale"}, trusted=True)
    with pytest.raises(ValueError):
        edit.verify(ROOT, {**req, "sources": req["sources"][:1]}, trusted=True)
    run.assert_not_called()


@pytest.mark.parametrize(
    "outcome",
    [
        {"cases": {"a": "failure"}, "exit": 1},
        {"cases": {"a": "skipped"}, "exit": 0},
        {"cases": {}, "exit": 0},
        {"cases": {"a": "passed", "b": "passed"}, "exit": 0},
        {"cases": {}, "error": "timeout"},
    ],
)
def test_regression_or_changed_tests_block_application(monkeypatch, outcome):
    req = ready()
    monkeypatch.setattr(
        edit, "run_tests", Mock(side_effect=[{"cases": {"a": "passed"}, "exit": 0}, outcome])
    )
    result = edit.verify(ROOT, req, trusted=True)
    assert result["status"] == "REJECTED" and not result["changes"]


def test_no_passing_baseline(monkeypatch):
    req = ready()
    run = Mock(return_value={"cases": {"a": "skipped"}, "exit": 0})
    monkeypatch.setattr(edit, "run_tests", run)
    result = edit.verify(ROOT, req, trusted=True)
    assert result["status"] == "UNVERIFIED" and run.call_count == 1


def test_reject_shadowed_module(tmp_path):
    checks = [["json.dumps", [1], "1"]]
    script = edit.contract({"json.py": ""}, checks)
    harness = tmp_path / edit.HARNESS
    harness.write_text(script, encoding="utf8")
    with pytest.raises(ImportError, match="outside selected"):
        runpy.run_path(str(harness))
    with pytest.raises(ValueError):
        edit.contract({"json.py": "", "src/json.py": ""}, checks)


@pytest.mark.parametrize("task", ["password=example", '{"api_key": "example"}'])
def test_reject_sensitive_task_before_request(task, monkeypatch):
    mock = Mock()
    monkeypatch.setattr(edit, "request_json", mock)
    with pytest.raises(ValueError):
        edit.propose(ROOT, {"task": task}, provider="deepseek")
    mock.assert_not_called()
