import pytest

from eval.agent_trial import fixture, trial
from src import engine
from src.agent import pinned
from src.packing import covers
from src.workspace import snapshot


def test_cascade_with_identical_first_context(scratch):
    answers = fixture(scratch, "cascade")
    original = snapshot(scratch)
    frozen = trial(scratch, answers, "frozen")
    agent = trial(scratch, answers, "agent")
    assert frozen["scopes"][0] == agent["scopes"][0]
    assert frozen["status"] == "REJECTED"
    assert agent["hidden"] is True
    assert agent["decisions"][1]["anchor"] == {"path": "tariff.py", "line": 2}
    assert original == snapshot(scratch)


@pytest.mark.parametrize("scenario", ["stall", "regression"])
def test_stop_can_miss_valid_second_answer(scratch, scenario):
    answers = fixture(scratch, scenario)
    result = trial(scratch, answers, "agent")
    assert result["attempts"] == 1 and result["status"] == "REJECTED"
    assert result["decisions"][1]["action"] == "stop"
    assert result["decisions"][1]["regressions"] == int(scenario == "regression")


@pytest.mark.parametrize("provider", ["deepseek", "gemini"])
def test_relocation_requires_new_approval(scratch, monkeypatch, provider):
    answers = fixture(scratch, "cascade")
    calls = []
    quotes = []

    def generate(name, payload):
        calls.append(payload)
        return answers[0], {"usage": {"total_tokens": 100}}

    def confirm(quote):
        quotes.append(quote)
        return "send" if len(quotes) == 1 else "cancel"

    monkeypatch.setattr(engine, "generate", generate)
    result = engine.repair(
        scratch,
        "open_gate",
        trusted=True,
        agent=True,
        attempts=2,
        provider=provider,
        budget=120,
        token_budget=20000,
        approve=confirm,
    )
    assert result["status"] == "CANCELLED"
    assert len(calls) == 1 and len(quotes) == 2
    assert quotes[1]["remaining"] == 19900
    assert quotes[1]["decision"]["action"] == "relocate"
    assert quotes[1]["ranges"] != quotes[0]["ranges"]
    assert result["code_chars"] <= 120
    assert not result["changes"]


def test_anchor_identity_and_crlf():
    files = {"a.py": "a = 1\r\nb = 2\r\nc = 3\r\n"}
    edits = [{"path": "a.py", "old": "1\nb = 2\n"}, {"path": "a.py", "old": "a ="}]
    selected = pinned(files, edits)
    assert len(selected) == 1
    assert all(covers(selected, e) for e in edits)
    assert selected[0]["text"] == "a = 1\r\nb = 2\r\n"
    assert covers(selected, {"path": "a.py", "line": 2})
    assert not covers(selected, {"path": "a.py", "line": 3})


def test_visible_new_frame_still_counts_as_progress(scratch):
    result = trial(scratch, fixture(scratch, "cascade"), "agent", 12000)
    assert result["hidden"] is True
    assert result["decisions"][1]["action"] == "retry"


def test_no_combine(scratch):
    with pytest.raises(ValueError, match="组合"):
        engine.repair(scratch, trusted=True, agent=True, combine=True, replay={})
