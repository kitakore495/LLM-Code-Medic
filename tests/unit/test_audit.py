import pytest

from eval import audit
from src.workspace import EditError, apply_edits


@pytest.mark.parametrize(
    ("old", "new", "code"),
    [
        ("", "b", "blank"),
        ("a", "a", "unchanged"),
        ("missing", "b", "absent"),
        ("a", "b", "ambiguous"),
        ("a=1", "if", "compile"),
    ],
)
def test_rejection_codes_are_value_errors(old, new, code):
    files = {"p.py": "a=1\na=2\n"}
    with pytest.raises(ValueError) as err:
        apply_edits(files, {"p.py"}, [{"path": "p.py", "old": old, "new": new}])
    assert isinstance(err.value, EditError)
    assert err.value.code == code


def test_reference_must_fit_one_request_not_union():
    files = {"p.py": "a=1\nb=2\n"}
    answers = {"edits": [{"path": "p.py", "old": s, "new": s + "0"} for s in ("a=1", "b=2")]}
    a, b = ({"path": "p.py", "editable": True, "text": s} for s in ("a=1", "b=2"))
    assert audit.fits(files, [a, b], answers)
    row = audit.measure(
        "single", {"status": "REJECTED", "rejection": "line_scope"}, [[a], [b]], files, answers
    )
    assert row["fit"] == [False, False]
    assert row["outcome"] == "line_scope"
    assert files["p.py"] == "a=1\nb=2\n"


def test_invalid_reference_is_not_a_retrieval_miss():
    with pytest.raises(EditError, match="找不到"):
        audit.fits(
            {"p.py": "pass\n"},
            [{"path": "p.py", "editable": True, "text": "pass\n"}],
            {"edits": [{"path": "p.py", "old": "other", "new": "pass"}]},
        )


def test_failed_recheck_is_distinct_from_hidden_failure():
    row = {"status": "VERIFIED", "accepted": False, "error": "timeout"}
    assert audit.classify(row) == "unavailable"
    assert audit.classify({**row, "error": None}) == "held_out_failure"
    assert (
        audit.classify({"status": "REJECTED", "tested": True, "rejection": "unchanged"})
        == "unchanged"
    )


def test_stopped_and_missing_remain_in_denominator():
    cases = {
        name: [audit.measure("agent", r, [], {}, None)]
        for name, r in (
            ("stopped", {"status": "REJECTED", "action": "stop"}),
            ("missing", {"status": "ERROR"}),
        )
    }
    stats = audit.aggregate(cases, ["agent"])["summary"]["agent"]
    assert stats["tasks"] == 2 and stats["scoped"] == 0
    assert stats["outcomes"] == {"stopped": 1, "unavailable": 1}


def test_replay_cannot_collect(monkeypatch, scratch):
    def fail(*args, **kwargs):
        pytest.fail("unexpected model request")

    monkeypatch.setattr(audit.upstream, "request_json", fail)
    cache = audit.Replay(scratch)
    payload = {"failure": "bad", "files": []}
    with pytest.raises(ValueError, match="缺少"):
        cache("deepseek", payload)
    assert cache.calls == 0 and cache.scopes == [[]]
