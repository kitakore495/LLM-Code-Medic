import pytest

from eval.summary import summarize

ROW = {
    "mode": "description",
    "variant": "focused",
    "budget": 100,
    "package": "p",
    "task": "t",
    "snapshot": "a",
    "query": "words",
    "targets": 2,
    "hits": 1,
    "complete": False,
    "surround": False,
    "chars": 90,
    "file_top3": True,
}


def test_pairing():
    other = dict(ROW, variant="symptom", complete=True, hits=2)
    result = summarize([ROW, other])
    assert result[0]["missed"] == ["p/t"] and result[1]["complete"] == 1


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"variant": "symptom", "task": "other"},
        {"query": "changed"},
        {"snapshot": "b"},
        {"chars": 101},
        {"surround": True},
        {"hits": 2},
    ],
)
def test_invalid_run(extra):
    with pytest.raises(ValueError):
        summarize([ROW, dict(ROW, **extra)])
