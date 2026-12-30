import pytest

from eval import upstream_trial as trial
from eval.upstream_cases import CASES, expected, passed


def test_wheel_integrity_precedes_execution(scratch):
    case = CASES[0]
    (scratch / f"{case.package}-{case.releases[0][0]}-py3-none-any.whl").write_bytes(b"invalid")
    with pytest.raises(ValueError, match="Wrong wheel"):
        case.files(scratch)


def test_test_identity_not_just_total():
    case = CASES[0]
    outcomes = dict.fromkeys(expected(case), "passed")
    check = {"exit": 0, "cases": outcomes}
    assert passed(check, case)
    outcomes["other"] = outcomes.pop("test_unseen::test_0")
    assert not passed(check, case)


def test_pending_never_executed_and_time_ignored(monkeypatch, scratch):
    calls = []

    def fake(provider, payload, system, **options):
        calls.append(options)
        return {"edits": []}, {"model": "deepseek-flash", "usage": {"total_tokens": 14}}

    monkeypatch.delenv("MEDIC_DEEPSEEK_MODEL", raising=False)
    monkeypatch.setattr(trial, "request_json", fake)
    batch = trial.Responses(scratch, True)
    original = {"failure": "failed in 0.34s\n", "files": []}
    with pytest.raises(ValueError, match="尚未审核"):
        batch("deepseek", original)
    replay = trial.Responses(scratch)
    with pytest.raises(ValueError, match="尚未审核"):
        replay("deepseek", original)
    approved = scratch / "reviewed"
    approved.mkdir()
    candidate = next((scratch / "pending").glob("*.json"))
    (approved / candidate.name).write_bytes(candidate.read_bytes())
    assert replay("deepseek", {**original, "failure": "failed in 1.22s\n"})[0] == {"edits": []}
    with pytest.raises(ValueError, match="缺少"):
        replay("deepseek", {**original, "failure": "other in 1.22s\n"})
    assert calls == [{"disable_thinking": True}]
    assert batch.charged == 14 and not replay.charged


def test_missing_cases_remain_in_denominator(scratch):
    report = trial.run(scratch, "deepseek")
    assert len(report["rows"]) == len(CASES) * len(trial.MODES)
    assert not report["paired_inputs"]
    assert report["summary"]["agent"]["not_evaluated"] == len(CASES)


def test_hidden_failures_do_not_leak_to_repair(monkeypatch, scratch):
    case = CASES[1]
    files = {"test_public.py": case.tests(case.visible)}

    def repair(root, query, **kwargs):
        assert sorted(p.name for p in root.iterdir()) == ["test_public.py"]
        assert "2.0rc2" not in (root / "test_public.py").read_text()
        return {"status": "VERIFIED", "attempts": [], "changes": []}

    def verify(files):
        assert "2.0rc2" in files["test_unseen.py"]
        return {"exit": 1, "cases": {"test_unseen::test_0": "failure"}}

    monkeypatch.setattr(trial, "repair", repair)
    monkeypatch.setattr("eval.upstream_cases.run_tests", verify)
    (scratch / "test_public.py").write_text(files["test_public.py"])
    row = trial.evaluate(case, files, scratch, "fixed", "deepseek", trial.Responses(scratch))
    assert row["accepted"] is False
    assert not (scratch / "test_unseen.py").exists()


def test_paired_inputs_rejects_mismatched_queries():
    rows = [
        {"case": c.name, "mode": mode, "requests": ["same"]} for c in CASES for mode in trial.MODES
    ]
    assert trial.paired(rows)
    rows[-1]["requests"] = ["different"]
    assert not trial.paired(rows)
