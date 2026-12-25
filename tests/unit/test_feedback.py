import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from src import engine
from src.verify import retry_feedback, transitions

ROOT = Path(__file__).resolve().parents[2] / "examples/checkout"
PARTIAL, FULL = json.loads((ROOT / "retry.json").read_text())
BASE = {"cases": {"a": "failure", "b": "passed"}, "exit": 1, "trace": "delivery_fee receipt"}
OK = {"cases": {"a": "passed", "b": "passed"}, "exit": 0, "trace": ""}
BAD = {"cases": {"a": "passed", "b": "failure"}, "exit": 1, "trace": "regression"}


def invoke(monkeypatch, checks, responses, **options):
    run = Mock(side_effect=checks)
    generate = Mock(side_effect=responses)
    monkeypatch.setattr(engine, "run_tests", run)
    monkeypatch.setattr(engine, "generate", generate)
    result = engine.repair(ROOT, provider="gemini", trusted=True, attempts=2, **options)
    return result, run, generate


def test_feedback_original_snapshot_and_immutable_prompt(monkeypatch):
    events = []
    result, run, model = invoke(
        monkeypatch,
        [BASE, BASE, BAD, OK, OK],
        [(PARTIAL, {}), (FULL, {})],
        repeat=True,
        progress=events.append,
    )
    assert result["status"] == "VERIFIED" and len(result["changes"]) == 2
    first, second = [c.args[1] for c in model.call_args_list]
    assert "feedback" not in first
    assert first["files"] == second["files"]
    assert second["feedback"]["cases"] == {"fixed": ["a"], "regressions": ["b"]}
    assert [event["stage"] for event in events] == [
        "baseline",
        "baseline_repeat",
        "locate",
        "generate",
        "verify",
        "feedback",
        "generate",
        "verify",
        "verify_repeat",
    ]
    assert run.call_count == 5
    assert run.call_args_list[-1].args == run.call_args_list[-2].args


@pytest.mark.parametrize(
    "bad",
    [
        {"cases": {}, "error": "timeout"},
        {"cases": {"a": "failure"}, "exit": 1},
        {"cases": {"a": "failure", "b": "skipped"}, "exit": 1},
        {"cases": {**BASE["cases"], "c": "passed"}, "exit": 1},
    ],
)
def test_unsafe_outcomes_do_not_retry(monkeypatch, bad):
    result, _, model = invoke(monkeypatch, [BASE, bad], [(PARTIAL, {})])
    assert result["status"] != "VERIFIED" and not result["changes"]
    assert model.call_count == 1


@pytest.mark.parametrize(
    ("checks", "calls"),
    [
        ([BASE, OK], 0),
        ([BASE, BASE, OK, BAD], 1),
        ([BASE, BASE, OK, {"error": "timeout", "cases": {}}], 1),
    ],
)
def test_instability_is_not_a_pass(monkeypatch, checks, calls):
    result, _, model = invoke(monkeypatch, checks, [(FULL, {})], repeat=True)
    assert result["status"] == "UNVERIFIED" and not result["changes"]
    assert model.call_count == calls


def test_duplicate_edit_order_does_not_execute_twice(monkeypatch):
    result, run, _ = invoke(
        monkeypatch, [BASE, BAD], [(FULL, {}), ({"edits": list(reversed(FULL["edits"]))}, {})]
    )
    assert run.call_count == 2
    assert result["status"] == "REJECTED" and not result["changes"]
    assert "check" not in result["attempts"][1]


def test_provider_error_keeps_first_attempt(monkeypatch):
    result, _, _ = invoke(monkeypatch, [BASE, BAD], [(PARTIAL, {}), ValueError("rate limited")])
    assert result["status"] == "ERROR" and not result["changes"]
    assert result["attempts"][0]["check"] == BAD


def test_repeated_replay_uses_real_tests():
    result = engine.repair(ROOT, trusted=True, replay=[PARTIAL, FULL], attempts=2, repeat=True)
    assert result["status"] == "VERIFIED"
    first, last = result["attempts"]
    assert [first["status"], last["status"]] == ["REJECTED", "VERIFIED"]
    assert len(first["delta"]["remaining"]) == len(first["delta"]["fixed"]) == 1
    assert last["check"]["snapshot"] == last["repeat_check"]["snapshot"]


def test_feedback_is_bounded_and_does_not_send_diff():
    delta = transitions(BASE, BAD)
    delta["fixed"] = ["x" * 500] * 30
    payload = retry_feedback(delta, PARTIAL["edits"], {"trace": "y" * 3000})
    assert len(payload["cases"]["fixed"]) == 8 and len(payload["result"]) == 1600
    assert "failed_patch" not in payload and payload["previous_edits"] == PARTIAL["edits"]


def test_sensitive_feedback_is_not_sent(monkeypatch):
    result, _, model = invoke(
        monkeypatch, [BASE, {**BAD, "trace": "access_token='sample-only'"}], [(PARTIAL, {})]
    )
    assert result["status"] == "REJECTED" and model.call_count == 1


def test_combine_retests_even_when_both_are_complementary(monkeypatch):
    a, b = json.loads((ROOT / "combine.json").read_text())
    base = {**BASE, "cases": {"a": "failure", "b": "failure"}}
    check = Mock(side_effect=[base, BAD, BASE, base])
    monkeypatch.setattr(engine, "run_tests", check)
    result = engine.repair(ROOT, trusted=True, replay=[a, b], attempts=2, combine=True)
    assert result["status"] == "REJECTED" and not result["changes"]
    assert check.call_count == 4 and result["attempts"][-1]["provider"] == "local"


@pytest.mark.parametrize("mode", ["overlap", "regression", "missing", "incomplete", "safe"])
def test_combine_policy(mode):
    first = {
        "edited": ["a.py"],
        "delta": transitions({**BASE, "cases": {"a": "failure", "b": "failure"}}, BAD),
    }
    second = {
        "edited": ["b.py"],
        "delta": transitions({**BASE, "cases": {"a": "failure", "b": "failure"}}, BASE),
    }
    if mode == "overlap":
        second["edited"] = ["a.py"]
    if mode == "regression":
        second["delta"]["regressions"] = ["c"]
    if mode == "missing":
        first["delta"]["missing"] = ["c"]
    if mode == "incomplete":
        first["delta"]["remaining"].append("c")
    assert engine.complementary(first, second) == (mode == "safe")
