import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

import pytest

from src import engine, models
from src.retrieval import context, graph, rank
from src.verify import run_tests, verdict
from src.workspace import apply_edits, snapshot

ROOT = Path(__file__).resolve().parents[2] / "examples/checkout"
REPLAY = json.loads((ROOT / "replay.json").read_text())


@pytest.fixture
def scratch():
    with TemporaryDirectory(prefix="medic-unit-") as directory:
        yield Path(directory)


def test_diagnose_is_read_only(monkeypatch):
    def forbid(*a, **kw):
        pytest.fail("unexpected side effect")

    monkeypatch.setattr(engine, "run_tests", forbid)
    monkeypatch.setattr(engine, "generate", forbid)
    data = engine.diagnose(ROOT, "delivery_fee")
    assert data["ranking"][0]["path"] == "shop/rates.py"
    assert "text" not in data["evidence"][0]


def test_input_changes_ranking():
    assert engine.diagnose(ROOT, "receipt")["ranking"][0]["path"] == "shop/receipt.py"


def test_directory_boundary(scratch):
    p = scratch / "a.py"
    p.write_text("a=1")
    for name in [".venv", "output", ".git", "env"]:
        (scratch / name).mkdir()
        (scratch / name / "skip.py").write_text("pass")
    assert snapshot(scratch) == {"a.py": "a=1"}
    with pytest.raises(ValueError):
        snapshot(p)


def test_alias_and_ambiguity():
    files = {
        "p/a.py": "def save(): pass",
        "p/b.py": "def save(): pass",
        "p/c.py": "from .a import save as store\nstore()",
    }
    edges = graph(files, "graph")
    assert list(edges["p/c.py"]) == ["p/a.py"]
    assert edges["p/c.py"]["p/a.py"][0] == 1
    files["p/c.py"] = "from .a import save\ndef go(save): save()"
    assert graph(files, "graph")["p/c.py"]["p/a.py"][0] == 0.8


def test_cycle_and_unparseable_code():
    f = {"a.py": "import b", "b.py": "import a", "c.py": "def broken("}
    r = rank(f, "a.py")
    assert len(r) == 3 and all(row["reason"].count(row["path"]) <= 1 for row in r)
    assert rank(f, "broken")[0]["path"] == "c.py"


def test_context_budget():
    f = {"a.py": "def hello(): pass\n" * 500, "b.py": "password='testvalue'\nhello()"}
    b = context(f, rank(f, "hello"), "hello", 180)
    assert 0 < sum(len(x["text"]) for x in b) <= 180
    assert all(x["path"] != "b.py" for x in b)


@pytest.mark.parametrize(
    "path", ["other.py", "../f.py", "tests/t.py", "test_x.py", "config.py", "setup.py"]
)
def test_scope(path):
    with pytest.raises(ValueError):
        apply_edits(
            {"a.py": "x=1", path: "x=1"},
            {"a.py", "tests/t.py", "test_x.py", "config.py", "setup.py"},
            [{"path": path, "old": "1", "new": "2"}],
        )


@pytest.mark.parametrize("old,new", [("1", "2"), ("x", "("), ("y", "y"), ("z", "w")])
def test_malformed(old, new):
    with pytest.raises(ValueError):
        apply_edits({"a.py": "x=1\ny=1"}, {"a.py"}, [{"path": "a.py", "old": old, "new": new}])


def test_replay_validated_and_no_original_changes():
    before = snapshot(ROOT)
    result = engine.repair(ROOT, replay=REPLAY, trusted=True)
    assert result["status"] == "VERIFIED"
    assert list(result["baseline"]["cases"].values()).count("failure") == 2
    assert len(result["changes"]) == 2
    assert list(result["attempts"][0]["check"]["cases"].values()) == ["passed"] * 4
    assert snapshot(ROOT) == before


def test_no_trust():
    with pytest.raises(ValueError):
        engine.repair(ROOT, replay=REPLAY)


def test_no_tests(scratch):
    (scratch / "main.py").write_text("raise RuntimeError")
    r = engine.repair(scratch, replay=REPLAY, trusted=True)
    assert (r["status"], r["reason"]) == ("UNVERIFIED", "no_tests")


def test_timeout():
    assert run_tests({"test_t.py": "def test_t(): pass"}, timeout=0.001)["error"] == "timeout"


def test_collection():
    assert (
        run_tests({"test_t.py": "import missing_medic_module"})["error"]
        == "collection_or_environment"
    )


def test_no_key_in_test_process(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "unused")
    r = run_tests(
        {"test_t.py": "import os\ndef test_it(): assert 'DEEPSEEK_API_KEY' not in os.environ"}
    )
    assert r["exit"] == 0


@pytest.mark.parametrize(
    "cases", [{"a": "passed"}, {"a": "passed", "b": "skipped"}, {"a": "passed", "b": "failure"}]
)
def test_regression(cases):
    assert (
        verdict({"cases": {"a": "failure", "b": "passed"}, "exit": 1}, {"cases": cases, "exit": 0})
        == "REJECTED"
    )


@pytest.mark.parametrize("name", ["deepseek", "gemini"])
def test_provider(monkeypatch, name):
    monkeypatch.delenv("MEDIC_" + name.upper() + "_MODEL", raising=False)
    monkeypatch.delenv("DEEPSEEK_API_BASE", raising=False)
    monkeypatch.setenv(name.upper() + "_API_KEY", "mock-key")
    response = Mock()
    response.json.return_value = {
        "choices": [{"message": {"content": json.dumps(REPLAY)}}],
        "usage": {"total_tokens": 50},
    }
    post = Mock(return_value=response)
    monkeypatch.setattr(models.httpx, "post", post)
    answer, usage = models.generate(name, {"failure": "price"})
    assert answer == REPLAY and usage["usage"]["total_tokens"] == 50
    assert post.call_args.args[0].startswith(models.DEFAULTS[name][0])
    expected = {"deepseek": "deepseek-flash", "gemini": "gemini-3.5-flash-lite"}[name]
    assert post.call_args.kwargs["json"]["model"] == usage["model"] == expected
    monkeypatch.setenv("MEDIC_" + name.upper() + "_MODEL", "custom-test-model")
    models.generate(name, {"failure": "price"})
    assert post.call_args.kwargs["json"]["model"] == "custom-test-model"


def test_retry_once(monkeypatch):
    fake = Mock(side_effect=[({"edits": REPLAY["edits"][:1]}, {}), (REPLAY, {})])
    monkeypatch.setattr(engine, "generate", fake)
    r = engine.repair(ROOT, provider="deepseek", trusted=True, attempts=10)
    assert r["status"] == "VERIFIED" and fake.call_count == 2
    assert "feedback" in fake.call_args.args[1]


def test_multi_anchor_respects_line_budget():
    f = {"a.py": "def target(): pass\n" + "x=0\n" * 1000 + "broken = 1\n"}
    error = "target() a.py:1002"
    blocks = context(f, rank(f, error), error, 180)
    assert len(blocks) == 2
    assert blocks[0]["start"] == 1 and blocks[-1]["end"] == 1002
    assert sum(len(b["text"]) for b in blocks) <= 180


def test_hidden_span_rejected(monkeypatch):
    monkeypatch.setattr(
        engine,
        "locate",
        lambda *a: ({}, [{"path": "shop/rates.py", "text": "FREE_FROM = 100", "editable": True}]),
    )
    r = engine.repair(ROOT, replay={"edits": REPLAY["edits"][:1]}, trusted=True)
    assert r["status"] == "REJECTED" and "片段" in r["reason"]


def test_crlf_preserved():
    f = {"a.py": "x=1\r\ny=2\r\n"}
    r = apply_edits(f, set(f), [{"path": "a.py", "old": "x=1\ny=2", "new": "x=3\ny=4"}])
    assert r["a.py"] == "x=3\r\ny=4\r\n"


def test_legacy_endpoint(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_BASE", "https://example.invalid")
    with pytest.raises(ValueError, match="第三方"):
        models.generate("deepseek", {})
