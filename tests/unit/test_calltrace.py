import json

import pytest

from src.calltrace import trace
from src.diagnose_worker import handle
from src.edit import excerpts
from src.workspace import digest

ROOT = "pkg/order.py"


def run(files, budget=6000, line=2):
    result = trace(files, {"path": ROOT, "line": line, "sha": digest(files[ROOT])}, budget)
    sources = result["sources"]
    assert sum(len(s["text"]) for s in sources) == result["code_chars"] <= budget
    assert [s["text"] for s in sources] == [s["text"] for s in excerpts(files, sources)]
    return sources


def test_breadth_first_alias_cycle_and_no_unrelated_functions():
    files = {
        ROOT: "from .rates import fee as charge\n@memo\nasync def price(x):\n    return charge(x)+tax(x)\ndef tax(x): return x\n",
        "pkg/rates.py": "from .order import price\nimport pkg.base as b\ndef fee(x): return b.cost(x)+price(x)\ndef unused(): pass",
        "pkg/base.py": "def cost(x): return last(x)\ndef last(x): return x",
        "other.py": "def fee(x): return -100",
    }
    items = run(files, line=3)
    assert [s["symbols"][0]["name"] for s in items] == ["price", "fee", "tax", "cost"]
    assert items[0]["text"].startswith("@memo")
    assert items[1]["calls"][-1] == {"path": ROOT, "line": 3, "at": 3}
    assert not any("def unused" in s["text"] or "def last" in s["text"] for s in items)


@pytest.mark.parametrize(
    "body",
    [
        "def price(fee): return fee(1)",
        "def price():\n    fee = other\n    return fee(1)",
        "def price():\n    def nested(): return fee(2)\n    return 2",
        "def price(): return obj.fee(1)",
        "def price(): return 3",
    ],
)
def test_no_speculative_edges(body):
    files = {ROOT: "from .rates import fee\n" + body, "pkg/rates.py": "def fee(x): return x"}
    assert len(run(files)) == 1


@pytest.mark.parametrize(
    "target",
    [
        "password='example'\ndef fee(x): return x",
        "def fee(x): return x\ndef fee(x): return 1",
        "def fee(x): return x\nfee = another",
        "def fee(",
    ],
)
def test_blocked_or_ambiguous_target(target):
    files = {ROOT: "from .rates import fee\ndef price(): return fee(1)", "pkg/rates.py": target}
    assert len(run(files)) == 1


def test_budget_skip_large_callee_and_drop_dangling_edges():
    files = {
        ROOT: "from . import fees\ndef price(): return fees.big()+fees.small()",
        "pkg/fees.py": "def big():\n" + "    pass\n" * 200 + "def small(): return 1",
    }
    items = run(files, budget=100)
    assert len(items) == 2 and len(items[0]["calls"]) == 1
    assert items[1]["text"] == "def small(): return 1"
    with pytest.raises(ValueError):
        run(files, budget=5)


def test_worker_rejects_stale_or_unknown_entry(scratch):
    src = scratch / "a.py"
    src.write_bytes(b"def first(): return 1")
    req = {
        "variant": "trace",
        "root": str(scratch),
        "budget": 500,
        "entry": {"path": "a.py", "line": 1, "sha": digest(src.read_text())},
    }
    assert handle(json.dumps(req))["status"] == "CONTEXT"
    src.write_bytes(b"def first(): return 2")
    assert handle(json.dumps(req))["status"] == "ERROR"
    req["entry"]["path"] = "../a.py"
    assert handle(json.dumps(req))["status"] == "ERROR"


def test_literal_shared_and_shadowed():
    files = {ROOT: "FEE = 15\ndef price(): return tax()+FEE\ndef tax(): return FEE"}
    items = run(files)
    assert len(items) == 3 and items[2]["text"] == "FEE = 15\n"
    assert items[0]["reads"] == items[1]["reads"] == [1]
    for code in [
        "FEE = 15\ndef price(FEE): return FEE",
        "FEE = 10+5\ndef price(): return FEE",
        "FEE = 15\ndef price(): return FEE\nFEE = 20",
    ]:
        assert len(run({ROOT: code})) == 1


def test_partial_dependency_uses_only_spare_budget():
    files = {
        ROOT: "from .rates import fee\ndef price(): return fee()",
        "pkg/rates.py": "def fee():\n" + "    x = 1\n" * 100,
    }
    items = run(files, budget=300)
    assert len(items) == 2 and not items[1]["symbols"][0]["complete"]
    assert items[1]["text"].startswith("def fee():") and items[1]["text"].endswith("\n")
    assert items[0]["calls"][0]["path"] == "pkg/rates.py"
    ref = {"path": ROOT, "line": 2, "sha": digest(files[ROOT])}
    previous = trace(files, ref, 300, partial=False)
    assert len(previous["sources"]) == 1 and not previous["sources"][0]["calls"]
