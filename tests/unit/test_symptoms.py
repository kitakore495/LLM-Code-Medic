"""Description search regressions. No provider or target imports required."""

import json

import pytest

from src.diagnose_worker import handle
from src.index import RepositoryIndex


def test_lazy_cache_and_nested_function_ownership():
    files = {
        "a.py": "def outer():\n    async def inner():\n        return 'lighthouse'\n    return inner()\n"
    }
    idx = RepositoryIndex()
    idx.retrieve(files, "outer")
    assert idx.function_index is None
    rows, _, info = idx.retrieve(files, "lighthouse", description=True)
    assert info["functions"] == 2 and info["reparsed"] == 0
    assert rows[0]["line"] == 2
    assert "lighthouse" not in idx.entries["a.py"].functions[0].body
    cached = idx.function_index
    idx.retrieve(files, "inner", description=True)
    assert idx.function_index is cached
    files["a.py"] = "def other(): return 4"
    rows, blocks, info = idx.retrieve(files, "lighthouse", description=True)
    assert not blocks and info["reparsed"] == 1 and idx.function_index is not cached
    assert "lighthouse" not in idx.function_index.postings


def test_local_caller_expansion_and_ablation():
    files = {
        "x.py": "def display():\n    return price()\n"
        + "# padding\n" * 100
        + "def price(): return 'currency'\n"
    }
    idx = RepositoryIndex()

    def selected(expand):
        _, blocks, _ = idx.retrieve(
            files, "currency", description=True, local_calls=expand, budget=110
        )
        return "".join(b["text"] for b in blocks)

    assert "def display" not in selected(False)
    assert "def display" in selected(True)
    assert "def price" in selected(True)


def test_no_ambiguous_member_edges():
    files = {
        "a.py": "class X:\n    def read(self): return 1\nclass Y:\n    def read(self): return 2\ndef caller(x): return x.read()"
    }
    idx = RepositoryIndex()
    idx.retrieve(files, "read", description=True)
    assert not idx.function_index.neighbours


def test_excluded_and_invalid_sources():
    files = {"p.py": "password='example-only'\ndef special_item(): return 0", "x.py": "def broken("}
    idx = RepositoryIndex()
    rows, blocks, stats = idx.retrieve(files, "special item", description=True)
    assert not blocks and all(r["path"] != "p.py" for r in rows)
    assert stats["excluded"] == 1 and stats["syntax_fallbacks"] == 1
    assert idx.function_index.count == 0


@pytest.mark.parametrize("budget", [1, 100, 12000])
def test_description_worker(budget):
    req = {
        "root": "examples/checkout",
        "error": "delivery fee",
        "variant": "symptom",
        "budget": budget,
    }
    result = handle(json.dumps(req))
    assert result["status"] == "LOCATED"
    assert result["code_chars"] <= budget
    assert "delivery_fee" in result["ranking"][0]["match"]
    assert handle(json.dumps({**req, "variant": "oops"}))["status"] == "ERROR"
    unknown = handle(json.dumps({**req, "focus": "shop/rates.py", "error": "novocabxyz"}))
    assert unknown["status"] == "NEEDS_INPUT" and not unknown["ranking"]


def test_rebuild_matches_fresh_after_removal():
    idx = RepositoryIndex()
    files = {
        "fees.py": "def tax_rate(): return 5",
        "main.py": "from fees import tax_rate\ntax_rate()",
    }
    rows, _, _ = idx.retrieve(files, "tax rate", description=True)
    assert any(r["match"].startswith("possible call") for r in rows)
    del files["fees.py"]
    assert (
        idx.retrieve(files, "tax rate", description=True)[:2]
        == RepositoryIndex().retrieve(files, "tax rate", description=True)[:2]
    )
