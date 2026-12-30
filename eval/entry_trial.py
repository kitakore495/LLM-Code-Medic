"""Paired ablations on v8.4 development data and separately frozen v8.5 cases."""

import argparse
import hashlib
import json
from pathlib import Path

from src.diagnose_worker import preview

from . import entry_cases, external_cases
from .external_retrieval import load_package, score, targets

ARMS = ("legacy", "gate", "rank", "reserve", "full")
MODES = ("explicit", "question", "noise", "correct")
BUDGETS = (1500, 3000, 6000)


def trial(files, question, gold, hints, arm, budget):
    legacy = arm == "legacy"
    text = " ".join([*hints, question]) if legacy else question
    result = preview(
        files,
        text,
        budget,
        exact=True,
        graph_hops=2,
        strategy=None if legacy else arm,
        hints=() if legacy else hints,
    )
    info = result["index"]
    return {
        **score(result["sources"], gold, budget),
        "guess": info.get("entry", {}).get("name"),
        "expanded": bool(info.get("routes")),
    }


def summary(rows, arm):
    n = len(rows)
    runs = [r["results"][arm] for r in rows]
    pairs = [
        (set(row["results"]["legacy"]["hits"]), set(run["hits"]))
        for row, run in zip(rows, runs, strict=True)
    ]
    return {
        "tasks": n,
        "total": sum(len(row["gold"]) for row in rows),
        "seen": sum(row["gold"][0] in run["located"] for row, run in zip(rows, runs, strict=True)),
        "entry": sum(row["gold"][0] in run["hits"] for row, run in zip(rows, runs, strict=True)),
        "hits": sum(len(b) for a, b in pairs),
        "all": sum(len(b) == len(row["gold"]) for row, (_, b) in zip(rows, pairs, strict=True)),
        "gain": sum(len(b - a) for a, b in pairs),
        "loss": sum(len(a - b) for a, b in pairs),
        "mrr": round(sum(1 / r["first"] for r in runs if r["first"]) / n, 3),
        "utilization": round(sum(r["chars"] for r in runs) / (rows[0]["budget"] * n), 3),
    }


def evaluate(dataset):
    manifest = {}
    rows = []
    for pkg, cases in dataset.QUESTIONS.items():
        files, manifest[pkg] = load_package(pkg, dataset.PACKAGES)
        for i, (question, labels) in enumerate(cases, 1):
            gold = targets(files, pkg, labels)
            root = next(iter(gold)).split(".")[-1]
            for mode in MODES:
                q = root + " " + question if mode == "explicit" else question
                hints = {"correct": [root], "noise": [dataset.PACKAGES[pkg][2]]}.get(mode, [])
                for budget in BUDGETS:
                    results = {arm: trial(files, q, gold, hints, arm, budget) for arm in ARMS}
                    rows.append(
                        {
                            "id": f"{pkg}-{i}",
                            "gold": list(gold),
                            "mode": mode,
                            "budget": budget,
                            "results": results,
                        }
                    )
    stats = {}
    for budget in BUDGETS:
        for mode in MODES:
            subset = [r for r in rows if r["mode"] == mode and r["budget"] == budget]
            stats[f"{budget}-{mode}"] = {arm: summary(subset, arm) for arm in ARMS}
    return {"packages": manifest, "summary": stats, "details": rows}


def signature(report, dataset):
    return {
        "questions": hashlib.sha256(
            json.dumps([dataset.QUESTIONS, dataset.PACKAGES], sort_keys=True).encode()
        ).hexdigest(),
        "packages": report["packages"],
        "summary": report["summary"],
        "outcomes": hashlib.sha256(
            json.dumps(report["details"], sort_keys=True).encode()
        ).hexdigest(),
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--dev", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    report = evaluate(external_cases if args.dev else entry_cases)
    if args.check:
        expected = json.loads(Path(__file__).with_name("entry_v85.json").read_text("utf8"))
        if (
            signature(report, external_cases if args.dev else entry_cases)
            != expected["dev" if args.dev else "test"]
        ):
            raise SystemExit("Input packages or paired outcomes changed")
        print("Verified", len(report["details"]) * len(ARMS), "retrievals")
    else:
        print(json.dumps(report, indent=2))
