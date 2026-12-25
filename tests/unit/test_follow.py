import json

import pytest

from src.diagnose_worker import follow_context, handle
from src.edit import excerpts
from src.workspace import digest, snapshot


def write(root, path, text, start=2, end=2):
    (root / path).write_bytes(text.encode())
    return {"path": path, "sha": digest(text), "start": start, "end": end}


def test_reserve_anchors_before_expanding(scratch):
    refs = [write(scratch, f"{i}.py", "x\n中\r\ny\n") for i in range(3)]
    result = handle(
        json.dumps({"root": str(scratch), "variant": "follow", "refs": refs, "budget": 9})
    )
    assert result["code_chars"] == 9
    blocks = excerpts(snapshot(scratch), result["sources"])
    assert [b["text"] for b in blocks] == ["中\r\n"] * 3
    with pytest.raises(ValueError, match="预算"):
        follow_context(scratch, refs, 8)


def test_disjoint_and_merged(scratch):
    ref = write(scratch, "a.py", "x\na\nlong_middle\nb\ny\n", 2, 4)
    small = follow_context(scratch, [ref], 8)
    assert [(b["start"], b["end"]) for b in small["sources"]] == [(1, 2), (4, 5)]
    full = follow_context(scratch, [ref], 6000)
    assert len(full["sources"]) == 1
    assert full["sources"][0]["text"] == snapshot(scratch)["a.py"]


@pytest.mark.parametrize(
    "changes",
    [
        {"sha": "stale"},
        {"path": "../a.py"},
        {"start": True},
        {"start": 0},
        {"end": 3},
        {"start": 2, "end": 1},
        {"path": "test_example.py"},
    ],
)
def test_invalid_follow_reference(scratch, changes):
    ref = write(scratch, "a.py", "a\nb\n")
    write(scratch, "test_example.py", "a\nb\n")
    with pytest.raises(ValueError):
        follow_context(scratch, [{**ref, **changes}], 100)


def test_no_partial_result_or_duplicate_paths(scratch):
    ref = write(scratch, "a.py", "a\nb\n")
    other = write(scratch, "b.py", "a\nb\n")
    write(scratch, "b.py", "a\nc\n")
    for refs in ([ref, ref], [ref, other], [], [ref] * 4):
        with pytest.raises(ValueError):
            follow_context(scratch, refs, 100)
