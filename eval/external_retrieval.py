"""Offline paired evaluation on versioned distribution sources. No model requests."""

import argparse
import ast
import hashlib
import json
from collections import defaultdict
from contextlib import nullcontext
from importlib.metadata import distribution
from pathlib import Path
from statistics import median
from time import perf_counter
from unittest.mock import patch

from src.diagnose_worker import preview
from src.index import allocate
from src.retrieval import rank
from src.workspace import SECRET

from .external_cases import BUDGETS, PACKAGES, QUESTIONS

ARMS = ("bm25", "no_propagation", "file", "call")
MODES = ("entry", "question", "noise")


def load_package(package, packages=PACKAGES):
    name, version, _ = packages[package]
    dist = distribution(name)
    if dist.version != version:
        raise ValueError(f"Expected {name}=={version}, found {dist.version}")
    files = {}
    for item in dist.files or ():
        if item.parts[0] != package or item.suffix != ".py" or ".." in item.parts:
            continue
        files[item.as_posix()] = Path(dist.locate_file(item)).read_text("utf-8-sig")
    if not files:
        raise ValueError(f"No Python sources in {name}")
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    return files, {"package": name, "version": version, "files": len(files), "sha256": digest}


def targets(files, package, labels):
    result = {}
    for key in labels.split():
        module, fn = key.rsplit(".", 1)
        path = f"{package}/{module}.py"
        defs = [
            n
            for n in ast.parse(files[path]).body
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
            and n.name == fn
            and not any(ast.unparse(d).endswith("overload") for d in n.decorator_list)
        ]
        (node,) = defs
        result[key] = (path, node.lineno, node.end_lineno)
    return result


def lexical(files, query, budget):
    # Take only BM25, discarding regex symbol boosts and all graph scores.
    clean = {p: s for p, s in files.items() if not SECRET.search(s)}
    rows = rank(clean, query, "lexical")
    for row in rows:
        row.update(score=row["lexical"], match="lexical")
    rows.sort(key=lambda r: (-r["score"], r["path"]))
    anchors = {p: [] for p in clean}
    blocks = allocate(clean, rows, anchors, query, budget, adaptive=True)
    return {"sources": [b for b in blocks if b["text"].strip()][:12], "index": {}}


def score(sources, gold, budget):
    used = sum(len(s["text"]) for s in sources)
    if used > budget or len(sources) > 12:
        raise AssertionError("Preview exceeds limits")
    hits = []
    located = []
    ranks = []
    for name, (path, first, last) in gold.items():
        for i, s in enumerate(sources, 1):
            if s["path"] == path and s["start"] <= first <= s["end"]:
                located.append(name)
                ranks.append(i)
                if last <= s["end"]:
                    hits.append(name)
                break
    return {"located": located, "hits": hits, "first": min(ranks, default=0), "chars": used}


def run_case(files, query, gold, budget, arm):
    if arm not in ARMS:
        raise ValueError(arm)
    control = (
        patch("src.index.propagate", new=lambda *_: {})
        if arm == "no_propagation"
        else nullcontext()
    )
    with control:
        start = perf_counter()
        if arm == "bm25":
            reply = lexical(files, query, budget)
        else:
            reply = preview(files, query, budget, exact=True, graph_hops=2 if arm == "call" else 0)
        ms = (perf_counter() - start) * 1000
    return {
        **score(reply["sources"], gold, budget),
        "ms": round(ms, 3),
        "expanded": bool(reply["index"].get("routes")),
    }


def summarize(rows):
    groups = defaultdict(list)
    for row in rows:
        groups[row["mode"], row["budget"]].append(row)
    for (mode, budget), group in groups.items():
        for arm in ARMS:
            results = [row["runs"][arm] for row in group]
            pairs = [
                (set(r["hits"]), set(row["runs"]["file"]["hits"]))
                for row, r in zip(group, results, strict=True)
            ]
            yield {
                "mode": mode,
                "budget": budget,
                "arm": arm,
                "tasks": len(group),
                "total": sum(len(row["gold"]) for row in group),
                "hits": sum(len(a) for a, _ in pairs),
                "other_hits": sum(
                    len(a - {row["gold"][0]}) for row, (a, _) in zip(group, pairs, strict=True)
                ),
                "entry_seen": sum(
                    row["gold"][0] in r["located"] for row, r in zip(group, results, strict=True)
                ),
                "entry_full": sum(
                    row["gold"][0] in r["hits"] for row, r in zip(group, results, strict=True)
                ),
                "fit": sum(row["minimum"] <= budget for row in group),
                "solved": sum(
                    set(row["gold"]) == a for row, (a, _) in zip(group, pairs, strict=True)
                ),
                "gain": sum(len(a - b) for a, b in pairs),
                "loss": sum(len(b - a) for a, b in pairs),
                "mrr": round(sum(1 / r["first"] for r in results if r["first"]) / len(group), 3),
                "used": round(sum(r["chars"] for r in results) / (budget * len(group)), 3),
                "expanded": sum(r["expanded"] for r in results),
                "ms": round(median(r["ms"] for r in results), 2),
            }


def evaluate():
    rows = []
    manifest = {}
    for package, cases in QUESTIONS.items():
        files, manifest[package] = load_package(package)
        preview(files, "warmup", 1500, exact=True)
        for i, (question, labels) in enumerate(cases, 1):
            gold = targets(files, package, labels)
            minimum = sum(
                len("".join(files[path].splitlines(keepends=True)[start - 1 : end]))
                for path, start, end in gold.values()
            )
            root = next(iter(gold)).split(".")[-1]
            for mode, hint in zip(MODES, (root, "", PACKAGES[package][2]), strict=True):
                query = (hint + " " + question).strip()
                for budget in BUDGETS:
                    shift = len(rows) % len(ARMS)
                    order = ARMS[shift:] + ARMS[:shift]
                    runs = {arm: run_case(files, query, gold, budget, arm) for arm in order}
                    rows.append(
                        {
                            "case": f"{package}-{i}",
                            "budget": budget,
                            "mode": mode,
                            "minimum": minimum,
                            "gold": list(gold),
                            "runs": runs,
                        }
                    )
    return {"packages": manifest, "summary": list(summarize(rows)), "details": rows}


def signature(report):
    """Check input fingerprints and every paired outcome, excluding timing noise."""
    stable = [
        {
            **row,
            "runs": {
                k: {m: v for m, v in run.items() if m != "ms"} for k, run in row["runs"].items()
            },
        }
        for row in report["details"]
    ]
    encoded = json.dumps(stable, sort_keys=True).encode()
    return {
        "packages": report["packages"],
        "cases": hashlib.sha256(
            json.dumps([QUESTIONS, PACKAGES, BUDGETS], sort_keys=True).encode()
        ).hexdigest(),
        "outcomes": hashlib.sha256(encoded).hexdigest(),
        "summary": [{k: v for k, v in r.items() if k != "ms"} for r in report["summary"]],
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true", help="Verify the published v8.4 results")
    args = parser.parse_args()
    report = evaluate()
    if args.check:
        expected = json.loads(Path(__file__).with_name("external_v84.json").read_text("utf8"))
        actual = signature(report)
        changed = [key for key in actual if actual[key] != expected.get(key)]
        if changed:
            raise SystemExit("Mismatch: " + ", ".join(changed))
        print("Verified", len(report["details"]) * len(ARMS), "retrievals")
    else:
        print(json.dumps(report, indent=2))
