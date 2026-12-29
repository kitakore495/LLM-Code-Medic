import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from src.diagnose_worker import handle
from src.index import RepositoryIndex, frames
from src.workspace import snapshot


def test_cache_update_changes_edges_and_postings():
    repo = {
        "a.py": "from b import old\nold()\n",
        "b.py": "def old(): pass\n",
        "c.py": "def new(): pass\n",
    }
    index = RepositoryIndex()
    first = index.retrieve(repo, "old")
    assert first[2]["reparsed"] == 3
    assert index.retrieve(repo, "new")[2]["reparsed"] == 0
    repo["a.py"] = "from c import new\nnew()\n"
    changed = index.retrieve(repo, "new")
    assert changed[2]["reparsed"] == 1
    assert set(index.edges["a.py"]) == {"c.py"}
    assert "a.py" not in index.postings["old"]
    assert changed[:2] == RepositoryIndex().retrieve(repo, "new")[:2]
    del repo["c.py"]
    stats = index.retrieve(repo, "new")[2]
    assert stats["reparsed"] == 0
    assert stats["rebound"] == 1
    fresh = RepositoryIndex()
    fresh.retrieve(repo, "new")
    assert index.edges == fresh.edges
    assert not index.edges.get("a.py")
    assert "c.py" not in index.postings["new"]


def test_shuffled_inputs_and_alternating_projects():
    repo = {"x.py": "def x(): return 1", "y.py": "from x import x\nx()"}
    other = {"x.py": "def unrelated(): pass"}
    index = RepositoryIndex()

    def query(i):
        files = repo if i % 2 else other
        return (
            index.retrieve(files, "x unrelated")[:2]
            == RepositoryIndex().retrieve(files, "x unrelated")[:2]
        )

    with ThreadPoolExecutor(max_workers=3) as pool:
        assert all(pool.map(query, range(16)))
    assert index.retrieve(repo, "x")[:2] == index.retrieve(dict(reversed(repo.items())), "x")[:2]


def test_frame_windows_and_ambiguous_short_path():
    files = ["a/run.py", "b/run.py", "b/x.py"]
    assert frames('File "D:\\a b\\b\\run.py", line 123', files) == {"b/run.py": [123]}
    assert not frames("run.py:17", files)
    assert frames("x.py:12", files) == {"b/x.py": [12]}


def test_syntax_error_and_secret_are_separate():
    repo = {"private.py": "password='example-only'\ndef read(): pass", "bad.py": "def read("}
    rows, blocks, info = RepositoryIndex().retrieve(repo, "read")
    assert info["syntax_fallbacks"] == info["excluded"] == 1
    assert [r["path"] for r in rows] == ["bad.py"]
    assert [b["path"] for b in blocks] == ["bad.py"]


def test_qualified_method_and_budget_distribution():
    files = {
        "a.py": "class A:\n    def send(self): pass\n"
        + "# padding\n" * 1000
        + "class B:\n    async def send(self): pass\n",
        "b.py": "from a import B\nB().send()\n",
    }
    rows, blocks, _ = RepositoryIndex().retrieve(files, "B.send b.py:2", budget=130)
    a = next(r for r in rows if r["path"] == "a.py")
    assert a["match"] == "def B.send" and a["line"] == 1004
    assert any("async def send" in b["text"] for b in blocks)
    assert any("B().send" in b["text"] for b in blocks)
    assert sum(len(b["text"]) for b in blocks) <= 130


@pytest.mark.parametrize("limit", [1, 24, 128, 512, 12000])
def test_whole_lines_and_no_overlap(limit):
    text = "def test():\r\n" + "    # 数据\r\n" * 80 + "    return 2\r\n"
    files = {"service.py": text}
    _, blocks, _ = RepositoryIndex().retrieve(files, "service.py:42 test", budget=limit)
    assert sum(len(b["text"]) for b in blocks) <= limit
    end = 0
    for b in blocks:
        assert b["start"] > end
        assert b["text"] == "".join(text.splitlines(True)[b["start"] - 1 : b["end"]])
        end = b["end"]


def test_worker_is_static_and_recovers():
    assert handle(b"oops")["status"] == "ERROR"
    assert handle(b'{"root":".","budget":0,"error":"x"}')["status"] == "ERROR"
    task = json.dumps({"root": "examples/checkout", "error": "delivery_fee", "budget": 500})
    response = handle(task)
    assert response["status"] == "LOCATED"
    assert response["code_chars"] <= 500
    assert all("text" not in b for b in response["evidence"])
    assert handle(task)["index"]["reparsed"] == 0
    assert len(snapshot(Path("examples/checkout"))) == 4
