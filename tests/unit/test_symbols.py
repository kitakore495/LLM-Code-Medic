import pytest

from src.diagnose_worker import preview
from src.edit import excerpts
from src.engine import locate


def search(files, query, budget=6000):
    return preview(files, query, budget, exact=True)


def test_same_name_disambiguation_and_no_sensitive_choices():
    files = {
        "new/rates.py": "def fee(): return 1",
        "old/rates.py": "def fee(): return 2",
        "hidden.py": "password='sample'\ndef fee(): return 3",
    }
    result = search(files, "fee")
    assert result["index"]["choices"] == ["new.rates.fee", "old.rates.fee"]
    assert all(not s["symbols"] for s in result["sources"])
    picked = search(files, "解释new.rates.fee的行为")
    assert picked["sources"][0]["path"] == "new/rates.py"
    assert picked["sources"][0]["symbols"] == [{"name": "fee", "complete": True, "line": 1}]
    assert "choices" not in picked["index"]
    assert all(s["path"] != "hidden.py" for s in picked["sources"])


def test_same_scope_redefinition_not_marked_unique():
    result = search({"a.py": "def run(): pass\ndef run(): pass"}, "run")
    assert not result["index"].get("choices")
    assert all(not s["symbols"] for s in result["sources"])


def test_method_qualified_and_cache_refresh():
    files = {"a.py": "class Cart:\n    def total(self): return 1", "b.py": "def total(): return 2"}
    assert len(search(files, "total")["index"]["choices"]) == 2
    assert search(files, "Cart.total")["sources"][0]["symbols"][0]["name"] == "Cart.total"
    files["b.py"] = "def other(): pass"
    result = search(files, "total")
    assert result["index"]["reparsed"] == 1
    assert result["sources"][0]["symbols"][0]["name"] == "Cart.total"


@pytest.mark.parametrize("limit", [1, 35, 90, 240, 800, 6000])
def test_decorated_async_nested_and_overlap(limit):
    body = "@wrap\r\nasync def outer():\r\n    def inner():\r\n        return 10\r\n    return inner()\r\n"
    files = {"logic.py": "# leading\r\n" * 55 + body + "# tail\r\n" * 25}
    result = search(files, "outer inner", limit)
    sources = result["sources"]
    assert sum(len(s["text"]) for s in sources) == result["code_chars"] <= limit
    if sources:
        assert [b["text"] for b in excerpts(files, sources)] == [s["text"] for s in sources]
    covered = [i for s in sources for i in range(s["start"], s["end"] + 1)]
    assert len(set(covered)) == len(covered)
    if limit >= 240:
        assert any(body in s["text"] and len(s["symbols"]) == 2 for s in sources)
    if limit == 35:
        assert all(not t["complete"] for s in sources for t in s["symbols"])


def test_large_function_shows_partial():
    files = {"logic.py": "def calculate_total():\n" + "    count = 7\n" * 200}
    result = search(files, "calculate_total", 256)
    assert result["sources"][0]["symbols"] == [{"name": "calculate_total", "complete": False, "line": 1}]


def test_diagnosis_and_no_symbol_fallback_unchanged():
    files = {"a.py": "def add_price(): return 2", "b.py": "def add_price(): return 3"}
    info, _ = locate(files, "add_price", "symptom", "", 300)
    assert "choices" not in info["index"]
    assert not any("symbols" in row for row in info["ranking"])
    q = "price reduction"
    assert search(files, q)["sources"] == preview(files, q, 6000, exact=False)["sources"]


def test_limit_choices_and_exact_matches():
    files = {f"m{i}.py": f"def run(): return {i}\ndef item{i}(): return {i}" for i in range(10)}
    result = search(files, "run " + " ".join(f"item{i}" for i in range(10)))
    assert len(result["index"]["choices"]) == 6
    assert sum(len(s["symbols"]) for s in result["sources"]) == 4
