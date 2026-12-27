from unittest.mock import Mock

import pytest

from eval.amplify import CHECKS, experiment
from eval.challenge import CODE, TESTS
from src import amplify as amp
from src.verify import snapshot_id
from src.workspace import digest, snapshot


@pytest.mark.parametrize(
    ("hits", "chosen"),
    [
        ([], []),
        ([set(), set()], []),
        ([{1}, {1}, {2}], [0, 2]),
        ([{1, 2, 3, 4}, {1, 2, 5}, {3, 4, 6}, {5}, {6}], [1, 2]),
        ([{0, 1}, {0, 1}, {2, 3}, {0, 1, 2, 3}], [3]),
    ],
)
def test_exact_cover_including_greedy_trap(hits, chosen):
    assert amp.minimum_cover(hits) == chosen


def test_real_before_after(scratch):
    result = experiment(scratch)
    assert [p["status"] for p in result["before"]["probes"]] == ["SURVIVED"] * 2
    assert [p["seed"] for p in result["before"]["probes"]] == [
        ["fees.fee", [60, True]],
        ["fees.fee", [100]],
    ]
    generated = result["generated"]
    assert generated["matrix"] == [[], [1], [], [0], [0]]
    assert generated["selected"] == [1, 3]
    assert generated["uncovered"] == []
    assert [p["status"] for p in result["after"]["probes"]] == ["CAUGHT"] * 2
    assert result["after"]["passed"] == 3


def ready(root):
    (root / "fees.py").write_bytes(CODE.encode())
    (root / "test_fees.py").write_bytes(TESTS.encode())
    return {
        "scope": {"path": "fees.py", "sha": digest(CODE), "start": 1, "end": 4},
        "checks": CHECKS,
        "reviewed": snapshot_id(snapshot(root)),
        "survivors": [["fees.py", 2, 7], ["fees.py", 4, 23]],
    }


@pytest.mark.parametrize(
    "changes",
    [
        {"reviewed": "stale"},
        {"checks": []},
        {"checks": CHECKS * 2},
        {"checks": [["os.system", [], 0]]},
    ],
)
def test_reject_before_execution(scratch, monkeypatch, changes):
    mocked = Mock()
    monkeypatch.setattr(amp, "run_tests", mocked)
    request = ready(scratch)
    with pytest.raises(ValueError):
        amp.amplify(scratch, request)
    with pytest.raises(ValueError):
        amp.amplify(scratch, {**request, **changes}, trusted=True)
    mocked.assert_not_called()


def test_wrong_oracle_and_no_useful_examples(scratch):
    req = ready(scratch)
    for checks, reason in [([["fees.fee", [100], 8]], "未在当前实现"), (CHECKS[:1], "没有识别")]:
        with pytest.raises(ValueError, match=reason):
            amp.amplify(scratch, {**req, "checks": checks}, trusted=True)


def test_unstable_replay_rejected(scratch, monkeypatch):
    req = ready(scratch)
    monkeypatch.setattr(amp, "run_tests", Mock(return_value={"cases": {"x": "passed"}, "exit": 0}))
    monkeypatch.setattr(
        amp, "matrix", Mock(side_effect=[([{0}, {1}], "full"), ([{0}, set()], "subset")])
    )
    with pytest.raises(ValueError, match="复测结果不一致"):
        amp.amplify(scratch, req, trusted=True)


def test_partial_coverage_and_no_project_write(scratch):
    req = ready(scratch)
    original = snapshot(scratch)
    result = amp.amplify(scratch, {**req, "checks": CHECKS[1:2]}, trusted=True)
    assert result["uncovered"] == [0] and result["covered"] == 1
    assert snapshot(scratch) == original
