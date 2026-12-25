import json
from unittest.mock import Mock

from eval.retry_budget import ROOT
from src import engine
from src.budget import estimate
from src.packing import covers, pack

BASE = {"cases": {"a": "failure", "b": "passed"}, "exit": 1, "trace": "delivery_fee receipt"}
BAD = {"cases": {"a": "passed", "b": "failure"}, "exit": 1, "trace": "regression"}
OK = {"cases": {"a": "passed", "b": "passed"}, "exit": 0, "trace": ""}
PARTIAL, FULL = json.loads((ROOT / "retry.json").read_text())


def setup_run(monkeypatch, spent=1200):
    monkeypatch.setattr(engine, "run_tests", Mock(side_effect=[BASE, BAD, OK]))
    model = Mock(
        side_effect=[
            (PARTIAL, {"usage": {"total_tokens": spent}}),
            (FULL, {"usage": {"total_tokens": 900}}),
        ]
    )
    monkeypatch.setattr(engine, "generate", model)
    return model


def run(**options):
    return engine.repair(ROOT, provider="deepseek", trusted=True, attempts=2, **options)


def test_reserve_uses_actual_for_retry(monkeypatch):
    setup_run(monkeypatch)
    result = run(token_budget=8001, reserve_retry=True)
    a, b = [x["estimate"] for x in result["attempts"]]
    assert result["status"] == "VERIFIED"
    assert (a["held"], a["allowance"], a["remaining"]) == (4000, 4001, 8001)
    assert (b["held"], b["allowance"], b["required_edits"]) == (0, 6801, 1)


def test_release_requotes_without_sending(monkeypatch):
    model = setup_run(monkeypatch)
    seen = []

    def confirm(q):
        seen.append(q)
        return "release" if q["held"] else "cancel"

    data = run(token_budget=4000, reserve_retry=True, approve=confirm)
    assert seen[0]["over"] and not seen[1]["over"]
    assert data["status"] == "CANCELLED"
    model.assert_not_called()


def test_retry_reselect_preserves_required(monkeypatch):
    model = setup_run(monkeypatch)
    control = run(token_budget=10000)
    limit = control["attempts"][1]["estimate"]["reserved"] + 1200 - 1
    feedback = model.call_args_list[1].args[1]["feedback"]
    model = setup_run(monkeypatch)
    data = run(token_budget=limit, fit_context=True)
    second = data["attempts"][1]["estimate"]
    assert second["packed"] and second["reserved"] <= limit - 1200
    sent = model.call_args_list[1].args[1]
    assert sent["feedback"] == feedback
    assert covers(sent["files"], PARTIAL["edits"][0])
    initial = model.call_args_list[0].args[1]["files"]
    for b in sent["files"]:
        assert any(
            x["path"] == b["path"]
            and x["start"] <= b["start"] <= b["end"] <= x["end"]
            and b["text"] in x["text"]
            for x in initial
        )
    assert second["packed"]["strategy"] == "retry"


def test_insufficient_and_missing_usage_stop(monkeypatch):
    for spent in (None, 2900, 4500):
        model = setup_run(monkeypatch, spent)
        assert run(token_budget=4000, fit_context=True)["status"] == "BUDGET"
        assert model.call_count == 1


def test_mandatory_window_cannot_drop_one_edit():
    text = "x=1\n" + "y=2\n" * 20 + "z=3\n"
    block = {"path": "f.py", "text": text, "editable": True, "start": 1, "end": 22}
    payload = {"failure": "issue", "files": [block], "feedback": {"result": "error"}}
    info = {"ranking": [{"path": "f.py", "line": 1, "score": 1}]}
    required = [{"path": "f.py", "old": "x=1\r\n"}, {"path": "f.py", "old": "z=3"}]
    budget = estimate("deepseek", payload)["reserved"] - 1
    assert pack({"f.py": text}, info, payload, "deepseek", budget, required=required[:1])
    assert not pack({"f.py": text}, info, payload, "deepseek", budget, required=required)


def test_second_round_cannot_send_without_reapproval(monkeypatch):
    model = setup_run(monkeypatch)
    decisions = []

    def confirm(q):
        decisions.append(q["round"])
        return "send" if q["round"] == 1 else "cancel"

    assert run(token_budget=9000, reserve_retry=True, approve=confirm)["status"] == "CANCELLED"
    assert decisions == [1, 2]
    assert model.call_count == 1
