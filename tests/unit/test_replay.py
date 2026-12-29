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


def test_mixed_replay(scratch):
    git(scratch, "init", "-q", "--template=")
    save(scratch, "fees.py", "def fee(x): return x > 100\n")
    old = """import pytest, fees
def helper(): return 120

def test_indirect(): assert fees.fee(helper())

@pytest.mark.parametrize("amount", [120])
def test_price(amount): assert fees.fee(amount)

class TestA:
    def test_limit(self): assert fees.fee(120)
"""
    save(scratch, "test_mixed.py", old)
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
        "before",
    )
    save(scratch, "fees.py", "def fee(x): return x >= 100\n")
    save(
        scratch,
        "test_mixed.py",
        "# shifted\n"
        + old.replace("return 120", "return 100").replace("[120]", "[120,100]")
        + "\nclass TestB:\n    def test_limit(self): assert fees.fee(100)\n",
    )
    plan = r.replay(scratch, {"preview": True}, trusted=True)
    report = r.replay(scratch, plan["replay"], trusted=True)
    assert report["unmapped"] == 0
    assert report["both"] == 2
    assert len(report["assertions"]) == 3
    defs = {x["name"]: x for x in report["definitions"]}
    assert set(defs) == {"test_price", "TestB.test_limit", "test_indirect"}
    assert defs["test_price"]["origin"] == "modified"
    assert defs["test_price"]["assertions"] == defs["test_price"]["both"] == 1
    assert defs["test_indirect"]["origin"] == "unchanged"
    assert defs["TestB.test_limit"]["origin"] == "added"
    assert {x["origin"] for x in report["assertions"]} == {"added", "modified", "unchanged"}


def test_ambiguous_and_unmapped_definitions():
    from src.origins import source_map

    path = "test_x.py"

    def match(before, after, name="test_x", line=1):
        return source_map(
            {path: before}, {path: after}, {"c": {"path": path, "name": name, "line": line}}
        )

    source = "def test_x(): pass\n"
    assert match(source, "# note\n" + source, line=2)["c"][-1] == "unchanged"
    assert not match(source * 2, source)
    assert not match(source, source * 2)
    assert not match("not python !", source)
    assert not match("", source, line=10)
    assert not match("", source, name="factory.<locals>.other")


def test_origin_drift(scratch, monkeypatch):
    info = init(scratch)
    a = {"cases": {"t": "passed"}, "exit": 0}
    b = a | {"origins": {"t": {"name": "test_x", "line": 1, "path": "test_x.py"}}}
    monkeypatch.setattr(r, "run_tests", Mock(side_effect=[a, b, a, b]))
    with pytest.raises(ValueError, match="来源不一致"):
        r.replay(scratch, info, trusted=True)


def test_failing_old_definition_and_unmapped_are_not_new():
    from src.origins import attribute

    old = {"cases": {"a": "failure", "dynamic": "failure"}}
    new = {
        "cases": {"a": "passed", "dynamic": "passed"},
        "origins": {"a": {"path": "tests/test_x.py", "name": "test_a", "line": 1}},
    }
    code = {"tests/test_x.py": "def test_a(): pass\n"}
    out = attribute(
        {"assertions": [{"case": "a"}, {"case": "dynamic"}], "others": []}, code, code, old, new
    )
    assert [x["origin"] for x in out["assertions"]] == ["unchanged", "unknown"]
    assert out["unmapped"] == 1 and len(out["definitions"]) == 1


def test_report_snapshot_checks_index_without_running_tests(scratch, monkeypatch):
    init(scratch)
    monkeypatch.setattr(r, "run_tests", Mock(side_effect=AssertionError))
    monkeypatch.setattr(r, "prepare", Mock(side_effect=AssertionError))

    def snapshot():
        return r.replay(scratch, {"identity": True}, trusted=True)["reviewed"]

    with pytest.raises(r.StageError):
        r.replay(scratch, {"identity": True})
    initial = snapshot()
    (scratch / "fees.py").write_bytes(b"pass")
    assert snapshot() == initial
    git(scratch, "add", "fees.py")
    assert snapshot() != initial
    assert snapshot() == r.stamp(r.identity(scratch))


def test_draft_only_counts_and_no_write(scratch):
    info = init(scratch)
    batch = {"checks": [["fees.fee", [100], True], ["fees.fee", [101], True]], "selected": [0, 1]}
    out = r.replay(scratch, {**info, "drafts": [batch]}, trusted=True)
    assert out["draftOutcomes"] == {"assertions": 1, "others": 0, "both": 1, "skipped": 0}
    assert len(out["assertions"]) == 2
    assert not list(scratch.glob("test_medic_*.py"))
    assert r.stamp(r.identity(scratch)) == info["token"]
    with pytest.raises(r.StageError, match="重复"):
        r.replay(scratch, {**info, "drafts": [batch, batch]}, trusted=True)


@pytest.mark.parametrize("chosen", [[], [0, 0], [-1], [1], [False]])
def test_invalid_draft_rows(chosen):
    batch = {"checks": [["fees.fee", [100], True]], "selected": chosen}
    with pytest.raises(r.StageError, match="编号"):
        r.add_drafts({}, {"fees.py": "def fee(x): return True"}, [batch])


def test_missing_draft_is_not_a_pass():
    with pytest.raises(r.StageError, match="未完整"):
        r.draft_outcomes({"missing"}, {}, {"cases": {}}, {"assertions": []})
