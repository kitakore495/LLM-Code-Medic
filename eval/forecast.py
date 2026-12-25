"""Leave one task out. No network, no modifications to the user's forecast database."""

import argparse
import json
from collections import defaultdict
from pathlib import Path
from statistics import mean

from src.budget import actual_total, estimate
from src.forecast import predict
from src.models import OUTPUT_LIMIT


def examples(folder):
    for path in sorted(folder.glob("*.json")):
        record = json.loads(path.read_text(encoding="utf8"))
        meta = record.get("meta") or {}
        total = actual_total(meta)
        if not total or not record["payload"]["files"]:
            continue
        output = meta["usage"].get("completion_tokens")
        if type(output) is not int or not 0 < output <= OUTPUT_LIMIT:
            continue
        if meta.get("served") and meta["served"] != meta["model"]:
            continue
        yield {
            "model": meta["model"],
            "case": record["case"],
            "effort": meta["effort"],
            "provider": record["provider"],
            "method": record["method"],
            "input": estimate(record["provider"], record["payload"])["input"],
            "output": output,
            "total": total,
        }


def evaluate(records):
    groups = defaultdict(list)
    for row in records:
        groups[row["provider"], row["model"], row["effort"]].append(row)
    for group in groups.values():
        for row in group:
            samples = [(r["input"], r["output"]) for r in group if r["case"] != row["case"]]
            pred = predict(samples, row["input"])
            yield {**row, "forecast": pred}


def summary(rows):
    valid = [r for r in rows if "output" in r["forecast"]]
    result = {"records": len(rows), "predicted": len(valid)}
    if valid:
        result.update(
            output_mae=round(mean(abs(r["output"] - r["forecast"]["output"]) for r in valid), 1),
            total_mae=round(mean(abs(r["total"] - r["forecast"]["total"]) for r in valid), 1),
            inside=sum(r["forecast"]["low"] <= r["output"] <= r["forecast"]["high"] for r in valid),
        )
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path, help="Directory of eval.repair_budget capture records")
    args = parser.parse_args()
    rows = list(evaluate(examples(args.folder)))
    for row in rows:
        print(json.dumps(row))
    print(json.dumps(summary(rows)))
