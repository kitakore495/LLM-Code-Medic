"""Regression tests for experiment boundaries. All requests are mocked."""

import json
from unittest.mock import Mock

import httpx
import pytest

from eval import paired
from eval.cases import tasks
from src import models


@pytest.fixture(scope="module")
def checkout():
    task = next(tasks())
    _, payload = paired.prepared(task)
    return task, payload


def test_hidden_not_sent(checkout, monkeypatch):
    task, payload = checkout
    fake = Mock(return_value=({"edits": task.gold}, {}))
    monkeypatch.setattr(paired, "generate", fake)
    record = paired.capture(task, "deepseek", payload)
    sent = json.dumps(fake.call_args.args[1])
    assert "test_near_threshold" not in sent and "test_private" not in sent
    assert "replay.json" not in sent and "gold" not in sent
    assert paired.score(task, record)["status"] == "VERIFIED"


def test_visible_only_overfit(checkout, monkeypatch):
    task, payload = checkout
    # The visible cases use only integers, so 99.99 exposes the faulty cutoff.
    edits = [{**e, "new": "subtotal > 99"} for e in task.gold]
    monkeypatch.setattr(paired, "generate", Mock(return_value=({"edits": edits}, {})))
    result = paired.score(task, paired.capture(task, "gemini", payload))
    assert set(result["visible_cases"].values()) == {"passed"}
    assert result["status"] == "HIDDEN_FAILED"


def test_tampered_prompt(checkout, monkeypatch):
    task, payload = checkout
    monkeypatch.setattr(paired, "generate", Mock(return_value=({"edits": task.gold}, {})))
    record = paired.capture(task, "gemini", dict(payload))
    record["payload"]["failure"] = "changed"
    with pytest.raises(ValueError, match="Prompt changed"):
        paired.score(task, record)


def test_request_failure_has_no_secrets(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-not-a-real-key")
    response = httpx.Response(
        429, request=httpx.Request("POST", "https://example.org"), text="test-not-a-real-key"
    )
    monkeypatch.setattr(models.httpx, "post", Mock(return_value=response))
    with pytest.raises(ValueError, match="429") as exc:
        models.generate("gemini", {"failure": "hello"})
    assert "test-not-a-real-key" not in str(exc.value)


def test_quota_failure_cannot_be_scored_as_fix(checkout, monkeypatch):
    task, payload = checkout
    monkeypatch.setattr(paired, "generate", Mock(side_effect=ValueError("HTTP 429")))
    assert paired.score(task, paired.capture(task, "gemini", payload))["status"] == "ERROR"


def test_frozen_online_subset():
    assert [t.name for t in tasks() if t.name in paired.ONLINE] == list(paired.ONLINE)
    assert len(paired.ONLINE) * len(paired.MODELS) == 6


@pytest.mark.parametrize("provider", ["deepseek", "gemini"])
def test_effort_does_not_cross_providers(monkeypatch, provider):
    monkeypatch.setenv(provider.upper() + "_API_KEY", "placeholder")
    monkeypatch.delenv("DEEPSEEK_API_BASE", raising=False)
    monkeypatch.setenv("MEDIC_GEMINI_EFFORT", "low")
    reply = Mock()
    reply.json.return_value = {"choices": [{"message": {"content": "{}"}}]}
    post = Mock(return_value=reply)
    monkeypatch.setattr(models.httpx, "post", post)
    models.generate(provider, {"failure": "sample"})
    assert post.call_args.kwargs["json"].get("reasoning_effort") == (
        "low" if provider == "gemini" else None
    )


@pytest.mark.parametrize("new,alert", [("==", True), ("<=", False), (">", True)])
def test_lost_cases(new, alert):
    from src.engine import lost_comparison_cases

    warnings = lost_comparison_cases("if stock < 0: pass", f"if stock {new} 0: pass")
    assert bool(warnings) == alert
    if alert:
        assert "小于" in warnings[0]


def test_unmatched_operand_not_flagged():
    from src.engine import lost_comparison_cases

    assert lost_comparison_cases("if x < 0: pass", "if y == 0: pass") == []


def test_legacy_record_without_variant(monkeypatch):
    task = next(tasks())
    _, payload = paired.prepared(task, "graph")
    monkeypatch.setattr(paired, "generate", Mock(return_value=({"edits": task.gold}, {})))
    record = paired.capture(task, "deepseek", payload, "graph")
    del record["variant"]
    result = paired.score(task, record)
    assert result["variant"] == "graph"
    assert result["status"] == "VERIFIED"


@pytest.mark.parametrize(
    "replacement,alert",
    [
        ("return 0 if n >= 100 else 8", False),
        ("return 0", True),
        ("return False if n >= 100 else 8", True),
        ("return 0 if n >= 100 else 9", True),
        ("if n < 100: return None", True),
    ],
)
def test_review_conditional_defaults(replacement, alert):
    from src.engine import changes

    before = {"a.py": "def fee(n):\n    return 0 if n > 100 else 8\n"}
    after = {"a.py": f"def fee(n):\n    {replacement}\n"}
    assert bool(changes(before, after)[0]["warnings"]) == alert
