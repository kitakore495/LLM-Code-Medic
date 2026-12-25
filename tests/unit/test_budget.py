import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from src import engine
from src.budget import estimate
from src.models import OUTPUT_LIMIT

ROOT = Path(__file__).resolve().parents[2] / "examples/checkout"
PARTIAL, FULL = json.loads((ROOT / "retry.json").read_text())
BASE = {"cases": {"a": "failure", "b": "passed"}, "exit": 1, "trace": "delivery_fee receipt"}
BAD = {"cases": {"a": "passed", "b": "failure"}, "exit": 1, "trace": "regression"}
OK = {"cases": {"a": "passed", "b": "passed"}, "exit": 0, "trace": ""}


@pytest.fixture
def provider(monkeypatch):
    model = Mock(side_effect=[(PARTIAL, {"usage": {"total_tokens": 1200}}), (FULL, {})])
    monkeypatch.setattr(engine, "generate", model)
    monkeypatch.setattr(engine, "run_tests", Mock(side_effect=[BASE, BAD, OK]))
    return model


def repair(**kw):
    return engine.repair(ROOT, provider="gemini", trusted=True, attempts=2, **kw)


def test_estimate_for_serialized_content(monkeypatch):
    monkeypatch.setenv("MEDIC_DEEPSEEK_MODEL", "custom")
    payload = {
        "failure": "报错\n💡",
        "files": [{"text": 'x="\\n"'}],
        "feedback": {"result": "again"},
    }
    q = estimate("deepseek", payload)
    assert q["model"] == "custom"
    assert q["input"] == sum(q["parts"].values())
    assert q["reserved"] == q["input"] + q["margin"] + OUTPUT_LIMIT
    assert q["margin"] >= q["input"] / 5
    assert "报错" not in str(q)
    assert q["parts"]["feedback"] > 0


@pytest.mark.parametrize("decision", ["cancel", "", None, "unknown"])
def test_cancel_before_send(provider, decision):
    result = repair(approve=lambda _: decision)
    assert result["status"] == "CANCELLED"
    provider.assert_not_called()


def test_cannot_override_budget(provider):
    assert repair(approve=lambda _: "send", token_budget=1)["status"] == "BUDGET"
    provider.assert_not_called()


def test_second_round(provider):
    quotes = []
    result = repair(approve=lambda quote: quotes.append(quote) or "send", token_budget=10000)
    assert result["status"] == "VERIFIED"
    assert len(quotes) == 2
    assert quotes[1]["remaining"] == 8800
    assert quotes[1]["parts"]["feedback"] > 0
    assert not quotes[1]["can_shrink"]
    for i, call in enumerate(provider.call_args_list):
        assert quotes[i]["input"] == estimate("gemini", call.args[1])["input"]


def test_only_first_round_fits(provider):
    result = repair(token_budget=4000)
    assert result["status"] == "BUDGET"
    assert provider.call_count == 1


def test_no_metered_retry_without_usage(provider):
    provider.side_effect = [(PARTIAL, {})]
    assert repair(token_budget=10000)["status"] == "BUDGET"
    assert provider.call_count == 1


def test_shrink_then_requote(provider):
    quotes = []

    def decide(q):
        quotes.append(q)
        return "shrink" if len(quotes) == 1 else "cancel"

    assert repair(approve=decide)["status"] == "CANCELLED"
    assert quotes[1]["input"] < quotes[0]["input"]
    provider.assert_not_called()
