import subprocess
from unittest.mock import Mock

import pytest

from src import replay as r
from src.verify import run_tests


def git(root, *args):
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


def save(root, name, code):
    (root / name).write_bytes(code.encode())
    git(root, "add", "--", name)


def init(root):
    git(root, "init", "-q", "--template=")
    save(root, "fees.py", "def fee(x): return x > 100\n")
    save(root, "tests_old.py", "")
    save(root, "test_removed.py", "assert False\n")
    git(
        root,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=test@example.org",
        "-c",
        "commit.gpgsign=false",
        "commit",
        "-qm",
        "old",
    )
    git(root, "rm", "-q", "test_removed.py")
    save(root, "fees.py", "def fee(x): return x >= 100\ndef added(): return True\n")
    save(
        root,
        "test_fees.py",
        "import fees, pytest\ndef test_exact(): assert fees.fee(100)\ndef test_other(): assert fees.fee(101)\ndef test_api(): assert fees.added()\n@pytest.mark.skip(reason='manual')\ndef test_skip(): pass\n",
    )
    return r.replay(root, {"preview": True}, trusted=True)["replay"]


def test_real_pair(scratch):
    info = init(scratch)
    assert info["sources"] == ["fees.py"]
    assert set(info["suite"]) == {"test_fees.py", "test_removed.py"}
    (scratch / "fees.py").write_text("broken!")
    (scratch / "test_fees.py").write_text("assert False")
    out = r.replay(scratch, info, trusted=True)
    assert (out["both"], out["skipped"]) == (1, 1)
    assert len(out["assertions"]) == 1 and out["assertions"][0]["site"] == "test_fees.py:2"
    assert out["others"][0]["kind"] == "interface"
    assert out["others"][0]["type"] == "AttributeError"


def test_internal_assert_is_not_a_test_assert():
    out = run_tests(
        {
            "fees.py": "def fee(): assert False",
            "test_f.py": "from fees import fee\ndef test_f(): fee()",
        },
        evidence=True,
    )
    assert next(iter(out["details"].values()))["kind"] == "exception"


def test_preview_and_stale(scratch, monkeypatch):
    run = Mock()
    monkeypatch.setattr(r, "run_tests", run)
    with pytest.raises(ValueError):
        r.replay(scratch, {})
    info = init(scratch)
    save(scratch, "test_fees.py", "pass")
    with pytest.raises(ValueError, match="过期"):
        r.replay(scratch, info, trusted=True)
    run.assert_not_called()


def test_repeat_drift(scratch, monkeypatch):
    info = init(scratch)
    ok = {"cases": {"x": "passed"}, "exit": 0}
    bad = {"cases": {"x": "failure"}, "exit": 1}
    monkeypatch.setattr(r, "run_tests", Mock(side_effect=[ok, bad, ok, ok]))
    with pytest.raises(ValueError, match="不稳定"):
        r.replay(scratch, info, trusted=True)


def test_during_run_change(scratch, monkeypatch):
    info = init(scratch)

    def change(*args, **kwargs):
        save(scratch, "extra.py", "pass")
        return {"cases": {"x": "passed"}, "exit": 0}

    monkeypatch.setattr(r, "run_tests", change)
    with pytest.raises(ValueError, match="运行期间"):
        r.replay(scratch, info, trusted=True)


@pytest.mark.parametrize("reason", list(r.ERRORS))
def test_unknown(reason):
    with pytest.raises(ValueError, match=r.ERRORS[reason]):
        r.compare({"error": reason}, {"cases": {"x": "passed"}, "exit": 0})


def test_neutral_and_unmatched():
    ok = {"cases": {"x": "passed"}, "exit": 0}
    assert r.compare(ok, ok)["both"] == 1
    with pytest.raises(ValueError, match="收集"):
        r.compare(ok, {"cases": {"y": "passed"}, "exit": 0})
    with pytest.raises(ValueError, match="基线"):
        r.compare(ok, {"cases": {"x": "failure"}, "exit": 1})


def test_unittest_and_missing_module():
    report = run_tests(
        {
            "test_t.py": "import unittest\nclass T(unittest.TestCase):\n def test_count(self): self.assertEqual(1,2)"
        },
        evidence=True,
    )
    item = next(iter(report["details"].values()))
    assert item["kind"] == "assertion" and item["site"] == "test_t.py:3"
    missing = run_tests(
        {"test_t.py": "from unavailable_medic_module_717 import thing"}, evidence=True
    )
    assert missing["error"] == "collection_or_environment"
