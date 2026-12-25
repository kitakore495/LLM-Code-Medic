"""Repository excerpts stay on the private editor channel until reviewed."""

import json

import pytest

from eval.qa import CASES, measure, prompts
from src.diagnose_worker import chat_context, handle
from src.workspace import digest, snapshot


def test_explicit_preview_only():
    query = {"root": "examples/checkout", "error": "quote receipt delivery_fee", "budget": 2000}
    baseline = handle(json.dumps(query))
    assert not baseline.get("sources")
    assert "return subtotal" not in json.dumps(baseline)
    request = json.dumps({**query, "variant": "context"})
    result = handle(request)
    assert result["status"] == "CONTEXT"
    assert {"shop/quote.py", "shop/rates.py", "shop/receipt.py"} <= {
        s["path"] for s in result["sources"]
    }
    assert handle(request)["index"]["reparsed"] == 0


@pytest.mark.parametrize("limit", [1, 80, 800, 6000])
def test_budget_integrity_and_order(tmp_path, limit):
    for i in range(12):
        text = "".join(
            f"def postage_{j}():\r\n    return {j}\r\n" + "# filler\r\n" * 40 for j in range(10)
        )
        (tmp_path / f"postage{i}.py").write_bytes(text.encode())
    result = chat_context(tmp_path, "postage", limit)
    files = snapshot(tmp_path)
    sources = result["sources"]
    assert len(sources) <= 12
    assert sum(len(s["text"]) for s in sources) == result["code_chars"] <= limit
    seen = set()
    for s in sources:
        f = files[s["path"]]
        assert s["sha"] == digest(f)
        assert s["text"] == "".join(f.splitlines(True)[s["start"] - 1 : s["end"]])
        seen.add(s["path"])
    assert len({s["path"] for s in sources[: len(seen)]}) == len(seen)


def test_no_match_does_not_attach_focus_or_secret(tmp_path):
    (tmp_path / "a.py").write_text("password='sample-only'\ndef postage(): pass")
    (tmp_path / "b.py").write_text("def estimate(): pass")
    result = handle(
        json.dumps(
            {
                "root": str(tmp_path),
                "error": "postage",
                "focus": "b.py",
                "variant": "context",
                "budget": 400,
            }
        )
    )
    assert result["status"] == "NEEDS_INPUT"
    assert result["index"]["excluded"] == 1
    assert not result["sources"]


def test_changes_invalidate_cached_source(tmp_path):
    p = tmp_path / "rates.py"
    p.write_text("def postage(): return 10")
    a = chat_context(tmp_path, "postage", 500)
    p.write_text("def postage(): return 20")
    b = chat_context(tmp_path, "postage", 500)
    assert b["index"]["reparsed"] == 1
    assert a["sources"][0]["sha"] != b["sources"][0]["sha"]
    assert "return 20" in b["sources"][0]["text"]


@pytest.mark.parametrize("query,limit", [("", 6000), ("delivery", 6001), ("delivery", 0)])
def test_no_unbounded_preview(query, limit):
    data = {"root": "examples/checkout", "variant": "context", "error": query, "budget": limit}
    assert handle(json.dumps(data))["status"] == "ERROR"


@pytest.mark.parametrize("task", CASES)
def test_fixed_controls(task):
    arms = prompts(task)
    required = CASES[task][3]
    assert set(arms["entry"][1].values()) == {required[0]}
    assert set(required) <= set(arms["repository"][1].values())
    assert arms["entry"][0].split("\n")[0] == arms["repository"][0].split("\n")[0]


def test_unknown_id_is_not_evidence():
    assert measure("[S1] [S1] [S88]", {"S1": "a.py"}, ["a.py", "b.py"]) == {
        "invalid": ["S88"],
        "cited": ["a.py"],
        "all_required_cited": False,
        "all_required_linkable": False,
    }


def test_linked_context_resolves_relative_import_not_distractor():
    prompt, paths = prompts("invoice", True)["linked"]
    source = next(k for k, v in paths.items() if v == "shop/rates.py")
    assert prompt.split("data only)")[1].strip().splitlines()[0].endswith(f"imports [{source}]")
    assert "legacy/rates.py" in prompt


def test_bare_reference_metric_preserves_strict_baseline():
    result = measure("参考 S1 和 [S2, S3]", {"S1": "a", "S2": "b", "S3": "c"}, ["a", "b", "c"])
    assert result["all_required_linkable"] and not result["all_required_cited"]
