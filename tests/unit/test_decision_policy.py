import pytest

from eval.agent_trial import fixture
from eval.decision_trial import prepare, trial
from src import engine
from src.agent import unchanged_answer
from src.line_origins import intervals, original_trace, union_blocks


@pytest.mark.parametrize("eol", ["\n", "\r\n"])
def test_intervals_multiple_edits_and_partial_lines(eol):
    source = eol.join(["aa", "bb", "cc", "dd", "ee", "ff", "gg"])
    edits = [{"old": "ee\n", "new": ""}, {"old": "bb", "new": "b1\nb2"}]
    assert list(intervals(source, edits)) == [(1, 2, 0), (4, 6, -1), (6, 8, 0)]


def test_trace_does_not_map_inserted_text_or_joined_lines():
    files = {"pkg/a.py": "a\nb\nc\nd\n"}
    edit = {"path": "pkg/a.py", "old": "b\n", "new": "u\nv"}
    trace, origins = original_trace(
        files, [edit], 'pkg\\a.py:2: in x\npkg/a.py:3: in y\nFile "pkg/a.py", line 4'
    )
    assert origins == [{"path": "pkg/a.py", "candidate": 4, "original": 4}]
    assert "a.py:2" not in trace and "a.py:3" not in trace


def test_line_mapping_matches_untouched_text_on_every_interval():
    source = "aa\nbb\ncc\ndd\nee"
    for start in range(len(source)):
        for end in range(start + 1, len(source) + 1):
            old = source[start:end]
            if source.count(old) != 1:
                continue
            for new in ("", "x", "x\n", "\nxx\nx"):
                candidate = source[:start] + new + source[end:]
                for lo, hi, offset in intervals(source, [{"old": old, "new": new}]):
                    for line in range(lo, hi):
                        assert (
                            candidate.splitlines(True)[line - 1]
                            == source.splitlines(True)[line + offset - 1]
                        )


def test_overlap_not_charged_twice():
    files = {"a.py": "a\nb\nc\n"}
    blocks = [
        {"path": "a.py", "start": 2, "end": 3, "text": "b\nc\n", "editable": True},
        {"path": "a.py", "start": 1, "end": 2, "text": "a\nb\n", "editable": True},
    ]
    merged = union_blocks(files, blocks)
    assert len(merged) == 1 and merged[0]["text"] == files["a.py"]
    assert blocks[0]["start"] == 2


@pytest.mark.parametrize("scenario", ["insert", "delete"])
def test_mapped_cascade(scratch, scenario):
    answers = prepare(scratch, scenario)
    result = trial(scratch, answers, "mapped", 240)
    assert result["accepted"] and result["decisions"][0]["origins"]
    assert max(result["sizes"]) <= 240


def test_noop_scope():
    files = {"a.py": "x=1\nx=2\n"}
    blocks = [{"path": "a.py", "text": "x=1\n", "editable": True}]

    def check(old):
        return unchanged_answer(files, blocks, [{"path": "a.py", "old": old, "new": old}])

    assert check("x=1") and not check("x=2") and not check("x")
    assert not unchanged_answer(files, blocks, [None])


@pytest.mark.parametrize("reply", ["cancel", "send", "unknown"])
def test_correct_only_with_budget_and_consent(scratch, monkeypatch, reply):
    answers = fixture(scratch, "stall")
    edit = answers[0]["edits"][0]
    edit["new"] = edit["old"]
    calls = []
    quotes = []

    def generate(provider, payload):
        calls.append(payload)
        return answers[len(calls) - 1], {
            "usage": {} if reply == "unknown" else {"total_tokens": 140}
        }

    def approve(quote):
        quotes.append(quote)
        return "send" if len(quotes) == 1 else reply

    monkeypatch.setattr(engine, "generate", generate)
    result = engine.repair(
        scratch,
        "open_gate",
        trusted=True,
        provider="deepseek",
        attempts=2,
        agent=True,
        correct_noop=True,
        token_budget=15000,
        approve=approve,
    )
    assert (
        result["status"] == {"cancel": "CANCELLED", "send": "VERIFIED", "unknown": "BUDGET"}[reply]
    )
    assert "check" not in result["attempts"][0]
    assert len(calls) == 1 + int(reply == "send")
    if reply != "unknown":
        assert quotes[1]["remaining"] == 14860
        assert quotes[1]["decision"]["action"] == "correct"
        assert quotes[1]["ranges"] == quotes[0]["ranges"]
    if reply == "send":
        assert calls[1]["feedback"]["result"] == "unchanged_edit"
