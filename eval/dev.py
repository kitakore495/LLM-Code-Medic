"""Development checks on local MIT-licensed iniconfig. Never edits site-packages."""

import json
from importlib.metadata import distribution
from pathlib import Path
from tempfile import TemporaryDirectory

from src.engine import repair
from src.retrieval import context, rank
from src.verify import run_tests
from src.workspace import snapshot

CASES = [
    (
        "comments",
        "__init__",
        "strip_inline_comments=strip_inline_comments,",
        "strip_inline_comments=False,",
        "assert IniConfig.parse('a', '[s]\\nk=v # note',strip_inline_comments=True)['s']['k']=='v'",
    ),
    (
        "bom",
        "_parse",
        "data = data.removeprefix(UTF8_BOM)",
        "data = data",
        "assert IniConfig('a', '\\ufeff[s]\\nk=v')['s']['k']=='v'",
    ),
    (
        "line",
        "__init__",
        "else lineno + 1",
        "else lineno",
        "assert IniConfig('a', '[s]\\nk=v').lineof('s','k')==2",
    ),
    (
        "message",
        "exceptions",
        "{self.lineno + 1}",
        "{self.lineno}",
        "with pytest.raises(ParseError) as e:\n        IniConfig('a','k=v')\n    assert str(e.value).startswith('a:1:')",
    ),
]


def injected():
    dist = distribution("iniconfig")
    if dist.version != "2.3.1":
        raise ValueError("Use requirements.txt")
    for name, module, original, broken, check in CASES:
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pkg = root / "subject"
            pkg.mkdir()
            for source in Path(dist.locate_file("iniconfig")).glob("*.py"):
                (pkg / source.name).write_bytes(source.read_bytes())
            target = f"subject/{module}.py"
            (root / "test_contract.py").write_text(
                "from subject import IniConfig, ParseError\nimport pytest\n"
                "def test_regular():\n    assert IniConfig('a','[s]\\nk=v')['s']['k']=='v'\n"
                "def test_contract():\n    " + check + "\n",
                encoding="utf8",
            )
            assert run_tests(snapshot(root))["exit"] == 0
            code = (root / target).read_text(encoding="utf8")
            assert code.count(original) == 1
            (root / target).write_text(code.replace(original, broken), encoding="utf8")
            replay = {"edits": [{"path": target, "old": broken, "new": original}]}
            yield name, root, target, broken, replay, dist.version


def evaluate():
    for name, root, target, broken, replay, version in injected():
        result = repair(root, trusted=True, replay=replay)
        before = result["baseline"]
        assert list(before["cases"].values()).count("failure") == 1
        files = snapshot(root)
        ranks = {}
        for variant in ("lexical", "imports", "graph"):
            paths = [r["path"] for r in rank(files, before["trace"], variant) if r["editable"]]
            ranks[variant] = paths.index(target) + 1
        line = files[target][: files[target].index(broken)].count("\n") + 1
        trace = "\n" + before["trace"]
        single = context(files, rank(files, trace), trace, strategy="single")
        yield {
            "single_line_hit": any(
                e["path"] == target and e["start"] <= line <= e["end"] for e in single
            ),
            "code_chars": result["code_chars"],
            "case": name,
            "version": version,
            "injected": True,
            "path": target,
            "fixture_hash": before["snapshot"],
            "rank": ranks,
            "file_in_context": any(e["path"] == target for e in result["evidence"]),
            "line_in_context": any(
                e["path"] == target and e["start"] <= line <= e["end"] for e in result["evidence"]
            ),
            "reason": result.get("reason"),
            "reference_replay": result["status"],
        }


if __name__ == "__main__":
    for row in evaluate():
        print(json.dumps(row))
