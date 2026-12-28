import json
import subprocess
import sys

from eval import review_trial as trial
from src.challenge import challenge


def test_trial_index_preserves_checkout(scratch):
    source = scratch / "sample"
    source.mkdir()
    target = scratch / "copy"
    target.mkdir()

    def git(*args):
        return subprocess.check_output(["git", "-C", str(source), *args]).decode().strip()

    git("init", "--quiet", "--template=")
    for threshold in (1, 2):
        (source / "price.py").write_text(f"x = 2 >= {threshold}\n")
        git("add", "price.py")
        git(
            "-c",
            "user.name=Test",
            "-c",
            "user.email=test@example.org",
            "-c",
            "commit.gpgsign=false",
            "commit",
            "-qm",
            "threshold",
        )
    (source / "price.py").write_text("uncommitted!")
    before = git("status", "--porcelain")
    trial.stage(source, target, git("rev-parse", "HEAD^"), git("rev-parse", "HEAD"))
    result = challenge(target, {"preview": True, "staged": True}, trusted=True)
    assert result["stage"]["locations"] == ["price.py:1"]
    assert git("status", "--porcelain") == before
    assert (source / "price.py").read_text() == "uncommitted!"


def test_sample_includes_uncheckable_and_second_group(monkeypatch):
    monkeypatch.setattr(trial, "git", lambda *args: b"tip\n1\n2\n3\n4\n5\n6\n7\n8\n9\n10")
    pairs = list(trial.pairs(None, "tip", "prior"))
    assert len(pairs) == 11 and pairs[0] == ("commit", "1", "tip")
    assert pairs[-1] == ("wide", "prior", "tip")
    stats = trial.summarize(
        [
            {"locations": [], "batchSize": 4},
            {"error": "offline"},
            {
                "locations": ["p"] * 5,
                "batchSize": 4,
                "pages": [
                    {"status": "CHECKED", "offset": 0, "seconds": 2, "outcomes": ["CAUGHT"] * 4},
                    {"status": "CHECKED", "offset": 4, "seconds": 1, "outcomes": ["SURVIVED"]},
                ],
            },
        ]
    )
    assert (stats["changes"], stats["error"], stats["eligible"], stats["multiple"]) == (3, 1, 1, 1)
    assert stats["first_CAUGHT"] == 4 and stats["extra_SURVIVED"] == 1


def test_summary_reads_only(scratch, monkeypatch, capsys):
    record = scratch / "trial.jsonl"
    record.write_text(
        json.dumps({"project": "more", "kind": "commit", "locations": [], "batchSize": 4})
    )
    monkeypatch.setattr(sys, "argv", ["trial", "--summary", str(record)])
    trial.main()
    assert json.loads(capsys.readouterr().out)["eligible"] == 0


def test_abort_stops_later_pages(monkeypatch):
    calls = []

    def run(root, scope, **kwargs):
        calls.append(scope["offset"])
        if not scope["offset"]:
            return {
                "status": "CHECKED",
                "baselineId": "a",
                "passed": 1,
                "probes": [{"status": "CAUGHT"}] * 4,
            }
        assert scope["baselineId"] == "a"
        return {"status": "UNVERIFIED", "reason": "baseline"}

    monkeypatch.setattr(trial, "challenge", run)
    pages = trial.measure(
        None, {"total": 10, "batchSize": 4, "planId": "p", "stage": {"token": "s"}}
    )
    assert calls == [0, 4] and pages[-1]["reason"] == "baseline"
