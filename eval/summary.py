"""Validate paired retrieval records before aggregating JSONL files."""

import argparse
import json
from collections import defaultdict
from pathlib import Path


def summarize(rows):
    groups = defaultdict(dict)
    controls = {}
    expected = {}
    for row in rows:
        mode, variant, budget = row["mode"], row["variant"], row["budget"]
        key = (row["package"], row["task"])
        control = (row["snapshot"], row["query"], row["targets"])
        if controls.setdefault((mode, key), control) != control:
            raise ValueError(f"Changed snapshot, task or query: {key}")
        if not 0 <= row["chars"] <= budget or not 0 <= row["hits"] <= row["targets"]:
            raise ValueError(f"Out of bounds: {key}")
        if row["complete"] != (row["hits"] == row["targets"]) or (
            row["surround"] and not row["complete"]
        ):
            raise ValueError(f"Inconsistent coverage: {key}")
        group = groups[mode, variant, budget]
        if key in group:
            raise ValueError(f"Duplicate observation: {key}")
        group[key] = row
    if not groups:
        raise ValueError("No records")
    results = []
    for (mode, variant, budget), cases in sorted(groups.items()):
        if expected.setdefault(mode, set(cases)) != set(cases):
            raise ValueError(f"Unpaired observations: {mode}")
        counts = {
            metric: sum(x[metric] for x in cases.values())
            for metric in ("file_top3", "hits", "targets", "complete", "surround")
        }
        results.append(
            dict(
                mode=mode,
                variant=variant,
                budget=budget,
                tasks=len(cases),
                **counts,
                missed=sorted("/".join(k) for k, v in cases.items() if not v["complete"]),
            )
        )
    return results


def read(paths):
    for path in paths:
        with path.open(encoding="utf-8-sig") as f:
            for line in f:
                yield json.loads(line)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("files", type=Path, nargs="+")
    print(json.dumps(summarize(read(parser.parse_args().files)), indent=2))
