import json
from pathlib import Path

import pytest

from eval.scope_trial import assess, changed_lines, function_lines, touched, unique_span
from eval.transfer_cases import CASES

FILES = {"a.py": "x = 1\ny = 2\n"}
EDIT = {"path": "a.py", "old": FILES["a.py"], "new": "x = 1\ny = 3\n"}


def block(line):
    return {
        "path": "a.py",
        "start": line,
        "end": line,
        "editable": True,
        "text": FILES["a.py"].splitlines(True)[line - 1],
    }


def test_split_context_cannot_authorize_one_replacement():
    row = assess(FILES, [block(1), block(2)], {"edits": [EDIT]})
    assert row["covered"] == row["required"] == 2
    assert not row["fit"] and row["reason"] == "line_scope"


def test_read_only_rejected():
    row = assess(FILES, [{**block(1), "editable": False}], {"edits": [EDIT]})
    assert row["covered"] == 0 and row["reason"] == "file_scope"


def test_anchor_is_not_a_change():
    assert touched(FILES, [EDIT], "a.py", (1, 1))
    assert not changed_lines(FILES, [EDIT], "a.py", (1, 1))
    assert changed_lines(FILES, [EDIT], "a.py", (2, 2))
    insertion = {**EDIT, "new": "x = 1\nz = 0\ny = 2\n"}
    assert not changed_lines(FILES, [insertion], "a.py", (1, 2))


def test_shortest_unique_context():
    lines = ["left\n", "x\n", "r\n", "x\n"]
    assert unique_span("".join(lines), lines, 1, 2) == (1, 3)
    assert unique_span("".join(lines), lines, 3, 4) == (2, 4)
    with pytest.raises(ValueError):
        unique_span("x\nx\n", ["x\n"], 0, 1)


def test_function_resolution_rejects_duplicates():
    with pytest.raises(ValueError):
        function_lines("def f(): pass\ndef f(): pass\n", "f")


def test_published_scopes():
    data = json.loads((Path(__file__).parents[2] / "eval/scope_v104.json").read_text("utf8"))
    assert set(data) == {c.name for c in CASES}
    for row in data.values():
        assert row["observed"] == row["sweep"]["full-6000"]
        assert row["observed"]["compact"]["fit"] and row["observed"]["whole"]["fit"]
        assert len(row["sweep"]) == 12
        for key, stats in row["sweep"].items():
            assert stats["chars"] <= int(key.split("-")[1])
    assert sum(row["accepted"] is True for row in data.values()) == 1
