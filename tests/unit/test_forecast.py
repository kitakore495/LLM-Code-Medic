from unittest.mock import Mock

import pytest

from eval.forecast import evaluate, summary
from src import engine
from src.forecast import History, predict
from src.models import OUTPUT_LIMIT


def quote(**updates):
    return {
        "model": "sample-model",
        "round": 1,
        "output_limit": OUTPUT_LIMIT,
        "input": 500,
        **updates,
    }


def sample(n):
    return {"usage": {"completion_tokens": n}, "irrelevant": "never-store-this"}


def test_forecast_sparse_and_outliers():
    assert "output" not in predict([(10, 20)] * 4 + [(99, 500)], 10)
    p = predict([(5, 10), (10, 20), (10, 30), (10, 40), (20, 2400)], 10)
    assert p == {
        "smallest": 10,
        "largest": 2400,
        "count": 5,
        "minimum": 5,
        "low": 20,
        "output": 30,
        "high": 40,
        "total": 40,
    }


def test_isolation_and_clear(scratch, monkeypatch):
    path = scratch / "usage.db"
    history = History(path)
    monkeypatch.setenv("MEDIC_GEMINI_EFFORT", "low")
    assert history.forecast("gemini", quote())["count"] == 0
    assert not path.exists()
    for n in range(1, 65):
        assert history.record("gemini", quote(), sample(n)) == "saved"
    assert b"never-store-this" not in path.read_bytes()
    assert b"sample-model" not in path.read_bytes()
    assert history.forecast("gemini", quote())["count"] == 60
    assert history.forecast("gemini", quote())["output"] == 34
    for q in (quote(round=2), quote(model="other"), quote(input=1001), quote(output_limit=100)):
        assert history.forecast("gemini", q)["count"] == 0
    assert history.forecast("deepseek", quote())["count"] == 0
    monkeypatch.setenv("MEDIC_GEMINI_EFFORT", "high")
    assert history.forecast("gemini", quote())["count"] == 0
    assert history.clear()
    monkeypatch.setenv("MEDIC_GEMINI_EFFORT", "low")
    assert History(path).forecast("gemini", quote())["count"] == 0


@pytest.mark.parametrize("n", [None, True, 0, -1, 2501, 1.5, "123"])
def test_invalid_records(scratch, n):
    history = History(scratch / "usage.db")
    assert history.record("gemini", quote(), sample(n)) == "missing"
    assert history.record("gemini", quote(), sample(1) | {"served": "other"}) == "different_model"
    assert not history.path.exists()


def test_unavailable(scratch):
    history = History(scratch)
    assert history.forecast("deepseek", quote()) == {"unavailable": True}
    assert history.record("deepseek", quote(), sample(10)) == "unavailable"
    assert not history.clear()


def test_no_leakage_between_methods():
    base = {
        "provider": "gemini",
        "model": "m",
        "effort": "default",
        "input": 100,
        "output": 80,
        "total": 180,
    }
    rows = list(evaluate([base | {"case": "a"}] * 5 + [base | {"case": "b", "output": 150}] * 2))
    assert summary(rows) == {
        "records": 7,
        "predicted": 2,
        "output_mae": 70,
        "total_mae": 0,
        "inside": 0,
    }


def test_preview_never_relaxes_gate(scratch, monkeypatch):
    (scratch / "m.py").write_text("def fee(): return 2\n")
    history = History(scratch / "history.db")
    tests = Mock(return_value={"cases": {"test_fee": "failure"}, "trace": "fee", "exit": 1})
    monkeypatch.setattr(engine, "run_tests", tests)
    model = Mock(return_value=({"edits": []}, sample(30)))
    monkeypatch.setattr(engine, "generate", model)

    def repair(**kwargs):
        return engine.repair(
            scratch, provider="deepseek", trusted=True, usage_history=history, **kwargs
        )

    for _ in range(5):
        repair()
    result = repair(token_budget=500)
    estimation = result["attempts"][0]["estimate"]
    assert estimation["forecast"]["total"] < 500 < estimation["reserved"]
    assert result["status"] == "BUDGET"
    assert repair(approve=lambda _: "cancel")["attempts"][0]["estimate"]["forecast"]["count"] == 5
    assert model.call_count == 5
