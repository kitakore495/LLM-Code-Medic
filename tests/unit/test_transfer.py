import json
from pathlib import Path

import pytest

from eval.transfer import MODES, paired, public_result, summarize
from eval.transfer_cases import CASES


def rows():
    return {
        mode: {
            "status": "REJECTED",
            "accepted": None,
            "requests": ["a"],
            "tokens": [11],
            "actions": ["locate"],
            "rejection": "protocol",
            "rounds": [{"tested": False}],
        }
        for mode in MODES
    }


def test_shared_first_answer_and_identical_normalization_inputs():
    group = rows()
    assert paired(group)
    group["frozen"]["requests"].append("b")
    assert paired(group)
    group["normalized"]["requests"].append("c")
    assert not paired(group)
    group["agent"]["requests"].append("d")
    assert not paired(group)
    group["agent"]["requests"][-1] = "c"
    group["single"]["requests"][0] = "different"
    assert not paired(group)


@pytest.mark.parametrize(
    "bad",
    [
        {"error": "runner"},
        {"status": "ERROR"},
        {"requests": []},
        {"status": "VERIFIED", "accepted": None},
        {"tokens": [None]},
        {"tokens": []},
    ],
)
def test_missing_evidence_is_not_scored(bad):
    group = rows()
    group["agent"].update(bad)
    with pytest.raises(ValueError):
        public_result(group)


def test_report_keeps_early_stops_and_counts_tested_separately():
    data = {case.name: public_result(rows()) for case in CASES}
    sample = data[CASES[0].name]["frozen"]
    sample["requests"] = 2
    sample["rounds"].append({"tested": False})
    stats = summarize(data)["frozen"]
    assert stats["tasks"] == stats["not_evaluated"] == 6
    assert stats["second_requested"] == 1 and stats["second_tested"] == 0
    data.pop(CASES[0].name)
    with pytest.raises(ValueError):
        summarize(data)


def test_published_summary():
    data = json.loads((Path(__file__).parents[2] / "eval/transfer_v102.json").read_text("utf8"))
    report = summarize(data)
    assert report["frozen"]["tokens"] == 28501
    assert report["agent"]["tokens"] == 16115
    assert all(r["accepted"] == 1 and r["tasks"] == 6 for r in report.values())
    assert all(len(c.visible) == 2 and len(c.hidden) == 4 for c in CASES)
