import json

import pytest

from src.diagnose_worker import handle, preview
from src.entry_rank import explicit

FILES = {
    "fees.py": "def shipping_fee(amount):\n    return amount + 3\n",
    "other.py": "def unrelated():\n    return 1\n",
}


def search(question="How is the shipping fee calculated?", hints=(), files=FILES, budget=500):
    return preview(files, question, budget, exact=True, graph_hops=2, strategy="full", hints=hints)


def test_noise_is_not_user_intent():
    base = search()
    noisy = search(hints=["unrelated"])
    assert base["index"]["entry"]["name"] == "shipping_fee"
    assert noisy["index"]["hintState"] == "weak"
    assert noisy["sources"] == base["sources"]
    assert noisy["sources"][0]["symbols"][0]["complete"]


def test_supported_fallback_and_explicit_precedence():
    assert search(hints=["shipping_fee"])["index"]["hintState"] == "supported"
    result = search("解释这段代码", ["shipping_fee"])
    assert result["index"]["hintState"] == "fallback"
    assert result["sources"][0]["path"] == "fees.py"
    assert search("unrelated", ["shipping_fee"])["sources"][0]["path"] == "other.py"
    assert not search("missing_symbol", ["shipping_fee"])["sources"]
    assert "read" not in explicit("How do we read content?")
    assert "read" in explicit("How does `read` work?")


def test_abstain_on_tie_no_signal_and_secret():
    duplicate = FILES | {"dup.py": FILES["fees.py"]}
    assert "entry" not in search(files=duplicate)["index"]
    assert "entry" not in search("shipping")["index"]
    secret = FILES | {"fees.py": "password='sample'\n" + FILES["fees.py"]}
    assert "entry" not in search(files=secret)["index"]
    assert search()["index"]["entry"]["name"] == "shipping_fee"


@pytest.mark.parametrize("limit", [1, 20, 70, 500])
def test_respect_budget_and_invalidation(limit):
    result = search(budget=limit)
    assert result["code_chars"] <= limit
    edited = FILES | {"fees.py": "def other(): return 2"}
    assert "entry" not in search(files=edited)["index"]
    assert search()["index"]["entry"]["line"] == 1


@pytest.mark.parametrize("bad", ["name", ["a/b"], ["x" * 65], ["hint"] * 7, [None]])
def test_worker_rejects_malformed_hints(bad):
    request = {
        "variant": "entry_graph",
        "root": "examples/feature",
        "error": "test",
        "budget": 300,
        "hints": bad,
    }
    assert handle(json.dumps(request))["status"] == "ERROR"
