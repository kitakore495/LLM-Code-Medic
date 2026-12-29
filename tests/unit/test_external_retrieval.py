from copy import deepcopy

import pytest

from eval.external_retrieval import ARMS, run_case, score, signature, summarize, targets


def test_partial_definitions_wrong_paths_and_first_rank():
    sources = [
        {"path": "other.py", "text": "x", "start": 1, "end": 3},
        {"path": "a.py", "text": "f", "start": 1, "end": 1},
        {"path": "b.py", "text": "g", "start": 1, "end": 3},
    ]
    gold = {"a.f": ("a.py", 1, 2), "b.g": ("b.py", 1, 3)}
    assert score(sources, gold, 3) == {
        "hits": ["b.g"],
        "located": list(gold),
        "first": 2,
        "chars": 3,
    }
    with pytest.raises(AssertionError):
        score(sources, gold, 2)


def test_targets_skip_overload_and_reject_duplicate_implementations():
    files = {"pkg/a.py": "@overload\ndef fee(): ...\ndef fee(): return 1"}
    assert targets(files, "pkg", "a.fee") == {"a.fee": ("pkg/a.py", 3, 3)}
    files["pkg/a.py"] += "\ndef fee(): return 2"
    with pytest.raises(ValueError):
        targets(files, "pkg", "a.fee")


def test_metrics_separate_entry_and_gain_loss():
    def result(items):
        return {
            "hits": items,
            "located": items,
            "first": 1 if items else 0,
            "chars": 5,
            "expanded": False,
            "ms": 1,
        }

    runs = {a: result(["entry"]) for a in ARMS}
    runs["call"] = result(["helper"])
    rows = [
        {"mode": "question", "budget": 10, "minimum": 12, "gold": ["entry", "helper"], "runs": runs}
    ]
    empty = deepcopy(rows[0])
    empty["runs"] = {a: result([]) for a in ARMS}
    rows.append(empty)
    r = list(summarize(rows))[-1]
    assert (r["hits"], r["gain"], r["loss"], r["other_hits"]) == (1, 1, 1, 1)
    assert (r["mrr"], r["fit"], r["entry_seen"], r["solved"]) == (0.5, 0, 0, 0)
    report = {"packages": {}, "details": rows, "summary": [r]}
    original = signature(report)
    runs["call"]["ms"] = 200
    assert signature(report) == original
    runs["call"]["hits"] = []
    assert signature(report) != original


def test_ablation_is_local_and_graph_control_is_unchanged():
    files = {
        "p/a.py": "from .b import helper\ndef entry(): return helper()",
        "p/b.py": "def helper(): return 0",
    }
    gold = targets(files, "p", "a.entry b.helper")

    def run(arm):
        return run_case(files, "entry", gold, 500, arm)

    before = run("call")
    assert before["expanded"]
    assert not run("no_propagation")["expanded"]
    assert not run("file")["expanded"]
    assert run("call")["hits"] == before["hits"]
    assert not run("bm25")["expanded"]
