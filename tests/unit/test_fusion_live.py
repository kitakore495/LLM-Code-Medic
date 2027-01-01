import json

import pytest

from eval.fusion_live import CASES, SAVED, covered, cross_check, repeat_summary, summarize


def test_public_pairs_and_denominators(capsys):
    rows = json.loads(SAVED.read_text("utf8"))
    assert all(len(c.visible) == 2 and len(c.hidden) == 4 for c in CASES)
    summarize(rows)
    text = capsys.readouterr().out
    assert "cross-scope fits 11 of 12" in text
    assert "15833" in text and "16057" in text
    assert [sum(r[m]["accepted"] is True for r in rows.values()) for m in ("joint", "fusion")] == [
        2,
        3,
    ]
    extra = json.loads(SAVED.with_name("repeat_v107.json").read_text("utf8"))
    assert repeat_summary(rows["toc"], extra) == {"joint": 2, "fusion": 2}
    extra["1"]["scope"]["same_blocks_reordered"] = False
    with pytest.raises(ValueError):
        repeat_summary(rows["toc"], extra)
    with pytest.raises(ValueError):
        summarize({"toc": rows["toc"]})


def test_anchor_requires_both_editable_sites():
    blocks = [
        {"path": "mistune/util.py", "start": 39, "end": 40, "editable": True},
        {"path": "mistune/renderers/html.py", "start": 55, "end": 60, "editable": False},
    ]
    assert not covered("url", blocks)
    blocks[-1]["editable"] = True
    assert covered("url", blocks)


def test_cross_check_checks_authorization_not_execution():
    files = {"a.py": "x=1\ny=2\n"}
    blocks = [
        {"path": "a.py", "start": i, "end": i, "editable": True, "text": s}
        for i, s in enumerate(files["a.py"].splitlines(True), 1)
    ]
    answers = {
        k: {"edits": [{"path": "a.py", "old": v, "new": "x=3"}]}
        for k, v in (("joint", "x=1"), ("fusion", "y=2"))
    }
    stats = cross_check(files, {"joint": blocks, "fusion": blocks[::-1]}, answers)
    assert stats["same_blocks_reordered"] and stats["joint_only_lines"] == 0
    stats = cross_check(files, {"joint": blocks[:1], "fusion": blocks}, answers)
    assert stats["fusion_in_other"] == "line_scope" and stats["joint_in_other"] == "ok"
    assert stats["fusion_only_lines"] == 1
