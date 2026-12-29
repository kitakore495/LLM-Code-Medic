import random

import pytest

from src.bindings import Site
from src.diagnose_worker import preview
from src.index import RepositoryIndex


def build(files):
    idx = RepositoryIndex()
    idx.retrieve(files, "fee", description=True)
    return idx


def test_alias_reexport_method_and_reverse():
    files = {
        "src/pkg/fees.py": "class Rates:\n @staticmethod\n def fee(x): return x",
        "src/pkg/__init__.py": "from .fees import Rates as Table",
        "app.py": "from pkg import Table as T\nasync def pay(x): return T.fee(x)",
        "other.py": "import src.pkg.fees as f\nf.Rates.fee(3)",
        "more.py": "import pkg.fees\npkg.fees.Rates.fee(4)",
    }
    idx = build(files)
    target = Site("src/pkg/fees.py", 3, "Rates.fee")
    assert {r.spelling for r in idx.calls.reverse[target]} == {
        "T.fee",
        "f.Rates.fee",
        "pkg.fees.Rates.fee",
    }
    assert idx.calls.forward["app.py"][0].caller == Site("app.py", 2, "pay")


@pytest.mark.parametrize(
    "body",
    [
        "def f(fee): return fee()",
        "def f():\n fee()\n fee = None",
        "def f():\n from unknown import fee\n fee()",
        "def f(): return obj.fee()",
        "def f(): return [fee() for fee in data]",
        "def f(): return lambda fee: fee()",
        "fee = other\nfee()",
        "from anywhere import *\nfee()",
        "from x import fee\nfee()",
        "def f():\n match data:\n  case [*fee]: fee()",
    ],
)
def test_no_speculative_edges(body):
    idx = build({"x.py": "def fee(): pass", "a.py": "from x import fee\n" + body})
    assert not idx.calls.forward["a.py"]


def test_scopes_and_columns():
    files = {
        "x.py": "def fee(): pass",
        "a.py": "from x import fee\ndef shadow(fee): fee()\ndef valid(): fee(); fee()",
    }
    edges = build(files).calls.forward["a.py"]
    assert [(e.line, e.column) for e in edges] == [(3, 13), (3, 20)]


def test_negative_lookup_and_transitive_rebind():
    files = {
        "a.py": "from api import fee\nfee()",
        "api.py": "from impl import fee",
        "other.py": "def fee(): pass",
    }
    idx = build(files)
    assert not idx.calls.forward["a.py"]
    files["impl.py"] = "def fee(): pass"
    stats = idx.retrieve(files, "fee")[2]
    assert (stats["reparsed"], stats["rebound"]) == (1, 2)
    assert idx.calls.forward["a.py"][0].target.path == "impl.py"
    files["impl.py"] = "\ndef fee(): pass"
    idx.retrieve(files, "fee")
    assert list(idx.calls.reverse) == [Site("impl.py", 2, "fee")]
    files["src/impl.py"] = files["impl.py"]
    idx.retrieve(files, "fee")
    assert not idx.calls.reverse
    del files["src/impl.py"]
    assert idx.retrieve(files, "fee")[2]["reparsed"] == 0
    assert idx.calls.reverse
    files["api.py"] = "from a import fee"
    idx.retrieve(files, "fee")
    assert not idx.calls.reverse
    assert "impl" not in idx.calls.users


def test_preview_bounds_and_invalid_sources():
    files = {
        "pkg/main.py": "from .x import fee as calc\ndef pay(): return calc()",
        "pkg/x.py": "def fee(): return 7",
    }
    result = preview(files, "pay fee", 6000, exact=True)
    refs = {s["path"]: s["references"] for s in result["sources"]}
    assert refs["pkg/main.py"][0]["via"] == "calc"
    assert refs["pkg/x.py"][0]["kind"] == "caller"
    for source in ["def fee(", "password='hidden'\ndef fee(): pass"]:
        files["pkg/x.py"] = source
        assert not build(files).calls.reverse


def test_incremental_matches_cold_after_each_operation():
    rng = random.Random(82)
    repo = {"client.py": "from api import fee\nfee()"}
    idx = build(repo)
    paths = ["api.py", "pkg/__init__.py", "pkg/fee.py", "src/api.py", "impl.py"]
    edits = [
        None,
        "def fee(): pass",
        "from pkg import fee",
        "from impl import fee",
        "import api\napi.fee()",
        "def fee(",
        "from api import fee\nfee()",
    ]
    for _ in range(100):
        path = rng.choice(paths)
        code = rng.choice(edits)
        if code is None:
            repo.pop(path, None)
        else:
            repo[path] = code
        warm = idx.retrieve(repo, "fee", description=True, include_imports=True)
        cold = RepositoryIndex()
        fresh = cold.retrieve(repo, "fee", description=True, include_imports=True)
        assert warm[:2] == fresh[:2]
        assert idx.calls.forward == cold.calls.forward
        assert idx.calls.reverse == cold.calls.reverse
        assert idx.calls.users == cold.calls.users
        assert idx.edges == cold.edges


def test_relative_import_inside_src_package_keeps_physical_parent():
    repo = {
        "src/service.py": "from .verify import check\ndef run(): check()",
        "src/verify.py": "def check(): pass",
        "verify.py": "def check(): pass",
    }
    idx = build(repo)
    assert idx.calls.forward["src/service.py"][0].target == Site("src/verify.py", 1, "check")
    repo["src/verify.py"] = "\ndef check(): pass"
    assert idx.retrieve(repo, "check")[2]["rebound"] == 2
    assert idx.calls.forward["src/service.py"][0].target.line == 2
