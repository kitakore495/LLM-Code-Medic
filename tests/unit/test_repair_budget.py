from unittest.mock import Mock

import pytest

from eval import repair_budget as trial
from src import engine, models
from src.budget import meter


def test_meter_unknowns_and_unsent():
    attempts = [
        {"generation_started": True, "usage": {"total_tokens": 800}},
        {"estimate": {"reserved": 3000}},
        {"provider": "local"},
    ]
    assert meter(attempts, 900) == {"known": 800, "missing": 0, "limit": 900, "over": False}
    attempts.append({"generation_started": True, "usage": None})
    assert meter(attempts, 900)["over"] is None
    assert meter(attempts, 700)["over"] is True
    assert meter(attempts, 0)["missing"] == 1


def test_invalid_content_preserves_usage(monkeypatch):
    response = Mock()
    response.json.return_value = {
        "choices": [{"message": {"content": "partial{"}}],
        "usage": {"total_tokens": 777},
    }
    monkeypatch.setattr(models.httpx, "post", Mock(return_value=response))
    monkeypatch.setenv("GEMINI_API_KEY", "unit-test")
    task = next(trial.tasks())
    monkeypatch.setattr(engine, "snapshot", lambda _: task.files)
    monkeypatch.setattr(
        engine, "run_tests", lambda _: {"cases": {"x": "failure"}, "exit": 1, "trace": "duration"}
    )
    result = engine.repair(None, trusted=True, provider="gemini")
    assert result["status"] == "ERROR"
    assert result["meter"]["known"] == 777
    assert result["attempts"][0]["usage"]["total_tokens"] == 777


def test_prompt_drift_rejected():
    task = next(trial.tasks())
    payload, key = trial.plan(task, "test_bill_started_minutes duration", "deepseek", "joint")
    assert "test_private.py" not in str(payload)
    assert task.hidden not in str(payload)
    record = {**key, "payload": payload, "error": "timeout"}
    with pytest.raises(ValueError, match="changed"):
        trial.score(task, {}, "changed", "deepseek", "joint", record)


def test_no_fit_skips_generation():
    task = next(trial.tasks())
    payload, key = trial.plan(task, "unfindableword", "gemini", "joint")
    assert not payload["files"]
    row = trial.score(task, {}, "unfindableword", "gemini", "joint", {**key, "payload": payload})
    assert row["status"] == "NO_FIT"
    assert not row["sent"] and row["total"] == 0


def test_summary_keeps_failures_and_unknown_usage():
    def result(state, total):
        return {
            "provider": "gemini",
            "method": "joint",
            "status": state,
            "total": total,
            "covered": True,
            "sent": state != "NO_FIT",
            "over": False,
        }

    rows = [result("HIDDEN_FAILED", 200), result("VERIFIED", 400), result("NO_FIT", 0)]
    first = next(trial.summarize(rows))
    assert first["tasks"] == 3 and first["sent"] == 2 and first["visible"] == 2
    assert first["verified"] == 1 and first["per_success"] == 600
    last = next(trial.summarize([*rows, result("ERROR", None)]))
    assert last["unknown"] == 1 and last["per_success"] is None


def test_bypass_warning_and_branch_boundaries():
    previous = "def duration(n):\n    return minutes(n)\n"
    bypass = "def duration(n):\n    return (n+59)//60\n    return minutes(n)\n"
    alerts = engine.unreachable_after_return(previous, bypass)
    assert len(alerts) == 1 and "第 3 行不可达" in alerts[0]
    assert not engine.unreachable_after_return(bypass, "\n" + bypass)
    assert not engine.unreachable_after_return(previous, "def f(x):\n if x: return 1\n return 0\n")
    assert not engine.unreachable_after_return(
        previous, "def f():\n try: return 1\n finally: cleanup()\n"
    )
    assert not engine.unreachable_after_return(previous, "def f(:")
    assert engine.unreachable_after_return(previous, "def f(x):\n if x:\n  return 2\n  log(x)\n")
