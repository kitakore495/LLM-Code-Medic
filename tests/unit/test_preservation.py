import json

import pytest

from eval.paired_cases import CASES
from eval.preservation import RESULT, classify, main, probe, summarize
from eval.preservation_cases import PROBES


@pytest.mark.parametrize(
    "kind, expected",
    [
        ("assertion", "fail"),
        ("interface", "risk"),
        ("exception", "risk"),
        (None, "risk"),
        ("environment", "environment"),
    ],
)
def test_only_test_assertions_confirm_failure(kind, expected):
    key = "test_probe::test_0"
    report = {"exit": 1, "cases": {key: "failure"}, "details": {key: {"kind": kind}}}
    assert classify(report) == expected
    report["exit"] = 0
    assert classify(report) == "environment"


def test_missing_and_skipped_evidence():
    assert classify({"error": "timeout"}) == "timeout"
    assert classify({"error": "fixture_error"}) == "environment"
    assert classify({"exit": 0, "cases": {"wrong": "passed"}}) == "environment"
    assert classify({"exit": 0, "cases": {"test_probe::test_0": "skipped"}}) == "na"


def test_run_only_probe(monkeypatch):
    case = next(c for c in CASES if c.name == "toc")

    def fake(files, timeout, *, test_file, evidence):
        assert test_file == "test_probe.py" and timeout == 10 and evidence
        assert "test_unseen.py" not in files and "intro" in files[test_file]
        raise OSError

    monkeypatch.setattr("eval.preservation.run_tests", fake)
    assert probe(case, {}, PROBES["toc"]) == "environment"


def test_results_and_denominators(capsys):
    rows = json.loads(RESULT.read_text("utf8"))
    summarize(rows)
    text = capsys.readouterr().out
    assert "main 8" in text and "('original', 'caught'): 3" in text
    assert "repeat 6" in text and "('original', 'unscored'): 3" in text
    rows["main"]["url/joint"]["probe"] = "pass"
    rows["main"]["types/joint"]["probe"] = "fail"
    summarize(rows)
    text = capsys.readouterr().out
    assert "('original', 'missed'): 1" in text and "('audit', 'false_reject'): 1" in text
    rows["repeat"].pop("1/joint")
    with pytest.raises(ValueError):
        summarize(rows)


def test_no_implicit_execution(monkeypatch):
    monkeypatch.setattr("sys.argv", ["preservation", "cache"])
    with pytest.raises(SystemExit):
        main()
