"""Paired offline line-coverage evaluation on the current project's Python source."""

import ast
import json
from collections import Counter
from pathlib import Path

from src.diagnose_worker import preview
from src.workspace import SECRET, snapshot

ROOT = Path(__file__).resolve().parents[1]


def corpus():
    files = {}
    for folder in ("src", "server", "eval", "tests/unit", "examples"):
        for path, text in snapshot(ROOT / folder).items():
            files[f"{folder}/{path}"] = text
    return files


def cases(files):
    for path, text in sorted(files.items()):
        if not path.endswith(".py") or not path.startswith(("src/", "server/")):
            continue
        for parent in ast.parse(text.lstrip("\ufeff")).body:
            nodes = parent.body if isinstance(parent, ast.ClassDef) else [parent]
            for node in nodes:
                if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue
                name = node.name if node is parent else f"{parent.name}.{node.name}"
                start = min([node.lineno] + [d.lineno for d in node.decorator_list])
                yield path, name, start, node.lineno, node.end_lineno


def compare(files, budget):
    totals = Counter()
    for path, name, start, line, end in cases(files):
        totals["targets"] += 1
        if SECRET.search(files[path]):
            totals["excluded"] += 1
            continue
        totals["eligible"] += 1
        hits = []
        for mode in ("baseline", "symbols"):
            result = preview(files, name, budget, exact=mode == "symbols")
            assert result["code_chars"] <= budget
            blocks = result["sources"]
            first = blocks and blocks[0]["path"] == path
            target = [s for s in blocks if s["path"] == path]
            full = any(s["start"] <= start and end <= s["end"] for s in target)
            hits.append(full)
            totals[mode + "_first_file"] += int(bool(first))
            totals[mode + "_header"] += any(s["start"] <= line <= s["end"] for s in target)
            totals[mode + "_complete"] += full
            totals[mode + "_chars"] += result["code_chars"]
        totals["gained"] += not hits[0] and hits[1]
        totals["lost"] += hits[0] and not hits[1]
    return {"budget": budget, "files": len(files), **totals}


if __name__ == "__main__":
    data = corpus()
    for limit in (1500, 3000, 6000):
        print(json.dumps(compare(data, limit)))
