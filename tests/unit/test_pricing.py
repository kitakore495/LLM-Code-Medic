from unittest.mock import Mock

import pytest

from src import engine
from src.pricing import billed_range, cost_summary, preview


def response(**kwargs):
    return {
        "generation_started": True,
        "model": "deepseek-flash",
        "usage": {"prompt_tokens": 1000, "completion_tokens": 100, "total_tokens": 1100, **kwargs},
    }


def test_cold_and_warm_estimates():
    quote = {"model": "deepseek-flash", "input": 1000, "margin": 200, "output_limit": 2500}
    cold = preview("deepseek", quote)
    assert cold["expected"] is None
    assert cold["input"] == ["0.00100000", "0.00200000"]
    assert cold["reserved"] == ["0.01120000", "0.02240000"]
    warm = preview("deepseek", {**quote, "forecast": {"output": 100}})
    assert warm["expected"] == ["0.00140000", "0.00280000"]
    assert warm["reserved"] == cold["reserved"]
    assert preview("gemini", quote) is None
    assert preview("deepseek", {**quote, "model": "unknown"}) is None


def test_cache_reasoning_and_rounds():
    row = response(
        prompt_cache_hit_tokens=400,
        prompt_cache_miss_tokens=600,
        prompt_tokens_details={"cached_tokens": 400},
        completion_tokens_details={"reasoning_tokens": 90},
    )
    result = billed_range("deepseek", row)
    assert result["range"] == ["0.00100800", "0.00201600"]
    assert cost_summary("deepseek", [row, row, {"provider": "local"}])["range"] == [
        "0.00201600",
        "0.00403200",
    ]
    assert cost_summary("deepseek", [row, {"generation_started": True}]) is None
    assert billed_range("deepseek", {**row, "served": "unknown"}) is None


def test_gemini_missing_cache():
    row = {**response(), "model": "gemini-3.5-flash-lite"}
    assert cost_summary("gemini", [row])["cache_unknown"]
    assert billed_range("gemini", row)["range"] == ["0.00028000", "0.00055000"]
    row["usage"]["prompt_tokens_details"] = {"cached_tokens": 100}
    assert billed_range("gemini", row)["range"] == ["0.00052300", "0.00052300"]


@pytest.mark.parametrize(
    "invalid",
    [
        {"total_tokens": 0},
        {"total_tokens": None},
        {"completion_tokens": False},
        {"prompt_cache_hit_tokens": 1001},
        {"prompt_cache_hit_tokens": 100, "prompt_cache_miss_tokens": 20},
        {"prompt_cache_hit_tokens": "0"},
        {"prompt_cache_hit_tokens": 0, "prompt_tokens_details": {"cached_tokens": 1}},
    ],
)
def test_inconsistent_usage(invalid):
    assert billed_range("deepseek", response(**invalid)) is None


def test_engine_quote_and_cost(scratch, monkeypatch):
    (scratch / "m.py").write_text("def fee(): return 1\n")
    monkeypatch.setattr(
        engine,
        "run_tests",
        Mock(return_value={"exit": 1, "cases": {"x": "failure"}, "trace": "fee"}),
    )
    monkeypatch.setenv("MEDIC_DEEPSEEK_MODEL", "deepseek-flash")
    monkeypatch.setattr(
        engine,
        "generate",
        Mock(return_value=({"edits": []}, response(prompt_cache_miss_tokens=1000))),
    )
    quotes = []
    data = engine.repair(
        scratch, provider="deepseek", trusted=True, approve=lambda q: quotes.append(q) or "send"
    )
    assert quotes[0]["price"]["currency"] == "CNY"
    assert data["cost"]["range"] == ["0.00140000", "0.00280000"]
