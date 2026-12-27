import subprocess
from unittest.mock import Mock

import pytest

from src import challenge as c
from src.amplify import amplify
from src.staged import StageError, read_files


def git(root, *args):
    return subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True).stdout


@pytest.fixture
def repo(scratch):
    git(scratch, "init", "-q")
    git(scratch, "config", "core.autocrlf", "false")
    save(scratch, "fees.py", "def fee(x):\n    return 0 if x >= 50 else 8\n")
    save(scratch, "test_fees.py", "from fees import fee\ndef test_case(): assert fee(60)==0\n")
    git(
        scratch,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=test@example.org",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "fixture",
    )
    return scratch


def save(repo, name, text):
    (repo / name).write_bytes(text.encode())
    git(repo, "add", "--", name)


def preview(repo):
    return c.challenge(repo, {"staged": True, "preview": True}, trusted=True)["stage"]


def scope(repo):
    return {"staged": True, "token": preview(repo)["token"]}


def test_stage_uses_index_for_code_tests_and_draft(repo):
    save(repo, "fees.py", "def fee(x):\n    return 0 if x >= 100 else 8\n")
    save(repo, "test_fees.py", "from fees import fee\ndef test_case(): assert fee(60)==8\n")
    data = scope(repo)
    (repo / "fees.py").write_text("broken!")
    (repo / "test_fees.py").write_text("assert False")
    (repo / "test_untracked.py").write_text("assert False")
    before = git(repo, "ls-files", "--stage")
    result = c.challenge(repo, data, trusted=True)
    assert result["probes"][0]["status"] == "SURVIVED"
    request = {
        "scope": data,
        "checks": [["fees.fee", [100], 0]],
        "reviewed": result["reviewed"],
        "survivors": [["fees.py", 2, result["probes"][0]["col"]]],
    }
    assert amplify(repo, request, trusted=True)["covered"] == 1
    assert git(repo, "ls-files", "--stage") == before
    assert (repo / "fees.py").read_text() == "broken!"
    save(repo, "extra.py", "pass")
    with pytest.raises(StageError):
        amplify(repo, request, trusted=True)


def test_preview_and_stale(repo, monkeypatch):
    runner = Mock()
    monkeypatch.setattr(c, "run_tests", runner)
    assert preview(repo)["changed"] == 0
    save(repo, "中文 文件.py", "x = 1 < 2\n")
    data = scope(repo)
    assert preview(repo)["locations"] == ["中文 文件.py:1"]
    save(repo, "more.py", "x = 2 > 1\n")
    with pytest.raises(StageError):
        c.challenge(repo, data, trusted=True)
    runner.assert_not_called()

    def drift(*args, **kwargs):
        save(repo, "more.py", "pass\n")
        return {"exit": 0, "cases": {"t": "passed"}}

    runner.side_effect = drift
    assert c.challenge(repo, scope(repo), trusted=True)["status"] == "UNVERIFIED"


def test_new_deleted_and_unrelated(repo):
    git(repo, "rm", "-q", "fees.py")
    save(repo, "note.md", "help")
    save(repo, "test_fees.py", "pass")
    save(repo, "item.py", "a=10\n")
    view = preview(repo)
    assert len(view["notes"]) == view["changed"] == 4
    assert view["locations"] == []


def test_hunks_and_budget(repo, monkeypatch):
    save(repo, "fees.py", "def fee(x):\n    return 0 if x >= 50 else 8\n" + "n = 1 < 2\n" * 5)
    assert preview(repo)["locations"] == [f"fees.py:{n}" for n in range(3, 8)]
    run = Mock(return_value={"exit": 0, "cases": {"t": "passed"}})
    monkeypatch.setattr(c, "run_tests", run)
    result = c.challenge(repo, scope(repo), trusted=True)
    assert len(result["probes"]) == 4 and result["total"] == 5 and run.call_count == 5


def test_unborn_and_trust(scratch):
    git(scratch, "init", "-q")
    save(scratch, "a.py", "x = 1 >= 0")
    assert preview(scratch)["locations"] == ["a.py:1"]
    with pytest.raises(ValueError):
        c.challenge(scratch, {"staged": True, "preview": True})
    (scratch / "inner").mkdir()
    with pytest.raises(StageError):
        preview(scratch / "inner")


def test_conflict_and_collision(scratch):
    with pytest.raises(StageError):
        read_files(scratch, b"100644 abc 2\ta.py\0")
    with pytest.raises(StageError):
        read_files(scratch, b"100644 abc 0\ta.py\000100644 def 0\tA.py\0")


def test_intent_is_not_empty_file(repo):
    from src.staged import staged

    (repo / "pending.py").write_text("pass")
    git(repo, "add", "-N", "--", "pending.py")
    save(repo, "empty.py", "")
    files, _, info = staged(repo)
    assert "pending.py" not in files and files["empty.py"] == ""
    assert info["changed"] == 1


def test_head_change_with_same_index(repo):
    save(repo, "fees.py", "def fee(x): return x >= 10\n")
    data = scope(repo)
    git(
        repo,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=test@example.org",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "revision",
    )
    with pytest.raises(StageError):
        c.challenge(repo, data, trusted=True)


def test_missing_tests_never_reports_clean(repo):
    git(repo, "rm", "-q", "test_fees.py")
    save(repo, "fees.py", "def fee(x): return x >= 10\n")
    result = c.challenge(repo, scope(repo), trusted=True)
    assert result["status"] == "UNVERIFIED" and "probes" not in result


def test_historical_count_and_deletion(repo):
    from eval.staged_scope import scan
    from src.staged import added_lines

    assert added_lines(b"@@ -1,2 +0,0 @@\n@@ -3 +2 @@\n@@ -8 +7,2 @@\n") == {2, 7, 8}
    save(repo, "fees.py", "def fee(x): return x >= 10\n")
    git(
        repo,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=test@example.org",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "revision",
    )
    report = scan(repo, "HEAD", 1)
    assert report["supported"] == 1 and report["over_limit"] == 0
    assert report["rows"][0]["sites"] == 1
