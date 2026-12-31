import json
from dataclasses import replace

import pytest

from eval.clue_inputs import ARMS, CONDITIONS, inputs
from eval.clue_trial import BUDGETS, CASES, SAVED, hits, paired
from eval.scope_trial import TARGETS


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_name_intervention_preserves_other_evidence(case):
    target = TARGETS[case.name][0]
    trace = f"test_public.py:7: in test_0\n  assert {target}(42) == 3\n1 failed in 2.47s\n"
    data, n = inputs(case, trace)
    assert n == 1 and set(data) == set(CONDITIONS)
    assert data["blind_trace"].split("\n", 1)[1] == data["named_trace"].split("\n", 1)[1]
    assert data["blind_mask"] == data["blind_trace"].replace(target + "(42)", " (42)")
    assert "test_public.py:7" in data["blind_mask"]
    assert data["blind_only"] == case.query.split(" ", 1)[1] + "\n"
    assert data["source_only"] == data["symptom"]
    assert inputs(case, trace.replace("2.47s", "0.21s"))[0] == data


def test_no_partial_identifier_removal_or_silent_leak():
    case = CASES[1]
    data, n = inputs(case, "metric_case METRIC metric")
    assert n == 2 and "metric_case" in data["blind_mask"]
    with pytest.raises(ValueError):
        inputs(replace(case, query=case.query + " metric"), "")
    with pytest.raises(ValueError):
        inputs(replace(case, query="other function"), "")


def test_paired_summary_and_complete_grid():
    data = json.loads(SAVED.read_text("utf8"))
    with pytest.raises(ValueError):
        hits({}, "blind_mask", "full", 6000)
    for v in data.values():
        assert len(v["results"]) == len(ARMS) * len(CONDITIONS) * len(BUDGETS)
        assert len(v["graph_check"]) == 6
        for key, values in v["results"].items():
            assert len(values) == 6 and values[3] <= int(key.split("/")[-1])
        for hops, arm in [(0, "entry"), (2, "full")]:
            assert (
                v["graph_check"][f"with_tests/{hops}"]["fit"]
                == v["results"][f"blind_mask/{arm}/6000"][0]
            )
    assert paired(data, "named_trace", "blind_trace", "full", 6000)["lost"] == [
        "build",
        "legacy",
        "replace",
    ]
    assert hits(data, "blind_mask", "full", 6000) == {"fraction", "metric", "intword"}
    assert not hits(data, "blind_mask", "entry", 6000)
    assert hits(data, "symptom", "full", 6000) == {"build", "fraction", "replace"}
