"""Paired retrieval evaluation against a frozen local Git tree; no project execution."""

import ast
import io
import json
import subprocess
import zipfile
from statistics import median
from time import perf_counter

from src.diagnose_worker import preview

from .graph_cases import BUDGETS, CASES, REVISION


def fixture():
    data = subprocess.check_output(["git", "archive", "--format=zip", REVISION, "src"])
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        return {p: archive.read(p).decode("utf8") for p in archive.namelist() if p.endswith(".py")}


def definition(files, key):
    module, name = key.split(".")
    path = "src/" + module + ".py"
    (node,) = [
        n for n in ast.parse(files[path]).body if isinstance(n, ast.FunctionDef) and n.name == name
    ]
    return path, node.lineno, node.end_lineno


def measure(files, question, gold, budget, hops):
    start = perf_counter()
    result = preview(files, question, budget, exact=True, graph_hops=hops)
    elapsed = (perf_counter() - start) * 1000
    sources = result["sources"]
    hits = []
    for key, (path, first, last) in gold.items():
        if any(s["path"] == path and s["start"] <= first and s["end"] >= last for s in sources):
            hits.append(key)
    assert result["code_chars"] <= budget
    return {
        "complete": hits,
        "chars": result["code_chars"],
        "ms": round(elapsed, 3),
        "routes": result["index"].get("routes", []),
    }


def evaluate():
    files = fixture()
    preview(files, "warmup", 1500, exact=True)
    rows = []
    summary = []
    for budget in BUDGETS:
        for i, (question, labels) in enumerate(CASES):
            gold = {k: definition(files, k) for k in labels.split()}
            runs = [measure(files, question, gold, budget, h) for h in range(3)]
            rows.append({"case": i + 1, "budget": budget, "expected": list(gold), "runs": runs})
        batch = rows[-len(CASES) :]
        for hops in range(3):
            trials = [r["runs"][hops] for r in batch]
            hits = [set(t["complete"]) for t in trials]
            base = [set(r["runs"][0]["complete"]) for r in batch]
            summary.append(
                {
                    "budget": budget,
                    "hops": hops,
                    "hits": sum(map(len, hits)),
                    "total": sum(len(r["expected"]) for r in batch),
                    "all": sum(
                        len(h) == len(r["expected"]) for h, r in zip(hits, batch, strict=True)
                    ),
                    "gained": sum(len(h - b) for h, b in zip(hits, base, strict=True)),
                    "lost": sum(len(b - h) for h, b in zip(hits, base, strict=True)),
                    "median_ms": median(t["ms"] for t in trials),
                }
            )
    return {"revision": REVISION, "summary": summary, "details": rows}


if __name__ == "__main__":
    print(json.dumps(evaluate(), ensure_ascii=False, indent=2))
