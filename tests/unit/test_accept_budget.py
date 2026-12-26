from unittest.mock import Mock

import pytest

from eval import accept_budget as trial
from src.budget import reconcile


def test_cost_and_error_denominators():
    row = {
        "provider": "gemini",
        "policy": "dynamic",
        "status": "VERIFIED",
        "keys": ["a"],
        "cost": {"currency": "USD", "range": ["0.1", "0.3"]},
        "known": 300,
        "unknown": 0,
        "packed": [],
        "simulated_debit": 0,
        "retry_requested": False,
        "errors": [40],
        "over": False,
    }
    skipped = {**row, "status": "BUDGET", "keys": [], "cost": None, "known": 0, "errors": []}
    failed = {**row, "status": "HIDDEN_FAILED", "known": 500, "errors": [None]}
    result = next(trial.summary([row, skipped, failed]))
    assert result["verified"] == 1 and result["configs"] == 3 and result["no_send"] == 1
    assert result["tokens_per_success"] == 800 and result["mae"] == 40
    assert result["cost_per_success"]["range"] == ["0.20000000", "0.60000000"]
    unknown = {**failed, "known": 0, "unknown": 1, "cost": None, "over": None}
    result = next(trial.summary([row, unknown]))
    assert result["cost_per_success"] is None and result["tokens_per_success"] is None
    assert result["uncertain"] == 1


def test_policies():
    over = {"round": 1, "over": True}
    assert [trial.decide(p, over) for p in trial.POLICIES] == ["send", "fit", "fit"]
    assert [trial.decide(p, {**over, "round": 2}) for p in trial.POLICIES] == [
        "send",
        "send",
        "fit",
    ]


def test_reconcile_reservation_and_forecast_are_distinct():
    q = {"forecast": {"total": 300}, "reserved": 2900, "output_limit": 2500}
    result = reconcile(q, {"usage": {"total_tokens": 2800, "completion_tokens": 2500}})
    assert result == {"forecast_delta": 2500, "reserve_delta": -100, "at_output_limit": True}
    assert reconcile(q, {}) == {}
    assert (
        reconcile({**q, "forecast": {"count": 1}}, {"usage": {"total_tokens": 200}})[
            "forecast_delta"
        ]
        is None
    )


def test_training_isolation():
    task = next(trial.tasks())
    q = {"round": 1, "model": "m", "input": 500}
    sample = {
        "case": task.name,
        "provider": "deepseek",
        "model": "m",
        "input": 500,
        "output": 100,
        "effort": "default",
    }
    meta = {"usage": {"total_tokens": 650}}
    assert trial.forecast_errors([sample] * 5, task, "deepseek", q, meta) is None
    history = [{**sample, "case": "other"}] * 5
    assert trial.forecast_errors(history, task, "deepseek", q, meta) == 50
    assert trial.forecast_errors(history, task, "deepseek", {**q, "round": 2}, meta) is None


def test_mismatch_rejected_before_patch_execution():
    check = Mock(return_value={"exit": 1, "trace": "compact", "cases": {"a": "failure"}})
    with pytest.raises(RuntimeError, match="mismatch"):
        trial.run_trial(
            next(trial.tasks()),
            "gemini",
            "first",
            9000,
            check,
            {},
            [],
            lambda *args: {"payload": {"wrong": "task"}},
        )
    assert check.call_count == 1


def test_cross_policy_reuse_does_not_triple_actual_cost():
    row = {"keys": ["a", "b"], "totals": [100, None], "errors": [20, None]}
    assert trial.unique_usage([row] * 3) == {
        "distinct": 2,
        "known_tokens": 100,
        "missing": 1,
        "predicted": 1,
        "mae": 20,
    }
    with pytest.raises(RuntimeError):
        trial.unique_usage([row, {**row, "totals": [101, None]}])
