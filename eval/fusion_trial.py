"""Paired first-round retrieval. Never request model output."""

import argparse
import json
from pathlib import Path

from src.engine import retrieval_streams
from src.fusion import fuse
from src.index import FILE_LIMIT
from src.verify import run_tests

from .clue_inputs import SYMPTOMS, inputs
from .scope_trial import BUDGETS, assess, references
from .transfer_cases import CASES
from .upstream_cases import qualify

SAVED = Path(__file__).with_name("fusion_v106.json")
ARMS = ("joint", "description", "trace", "greedy", "sum", "balanced")
CONDITIONS = ("named_trace", "blind_mask", "symptom_mask", "symptom_trace")


def evaluate(case, directory):
    files = qualify(case, directory)
    baseline = run_tests(files)
    if baseline.get("error") or baseline["exit"] != 1:
        raise ValueError("Missing failure")
    data, _ = inputs(case, baseline["trace"])
    compact, whole, _ = references(case, directory, files)
    report = {}
    for condition in CONDITIONS:
        description, evidence = data[condition.replace("symptom", "blind")].split("\n", 1)
        if condition.startswith("symptom"):
            description = SYMPTOMS[case.name]
        # Extra, explicitly post-hoc sensitivity analysis on the masked symptom group.
        budgets = range(1000, 6001, 250) if condition == "symptom_mask" else BUDGETS
        for cap in budgets:
            streams = retrieval_streams(files, description, evidence, "", cap)
            row = {}
            available = {
                (b["path"], n)
                for _, group in streams.values()
                for b in group
                for n in range(b["start"], b["end"] + 1)
            }
            for arm in ARMS:
                _info, blocks = (
                    streams[arm] if arm in streams else fuse(files, streams, cap, mode=arm)
                )
                chars = sum(len(b["text"]) for b in blocks)
                positions = {
                    (b["path"], n) for b in blocks for n in range(b["start"], b["end"] + 1)
                }
                if (
                    not positions <= available
                    or chars > cap
                    or len({b["path"] for b in blocks}) > FILE_LIMIT
                    or sum(b["end"] - b["start"] + 1 for b in blocks) != len(positions)
                ):
                    raise ValueError("Invalid scope")
                row[arm] = [
                    int(assess(files, blocks, answer)["fit"]) for answer in (compact, whole)
                ]
                row[arm].append(chars)
            report[f"{condition}/{cap}"] = row
    return report


def summarize(report):
    if set(report) != {c.name for c in CASES}:
        raise ValueError("Incomplete sample")
    print("condition", *ARMS, "gained / lost vs joint")
    for condition in CONDITIONS:
        for cap in BUDGETS:
            key = f"{condition}/{cap}"
            hits = {arm: {name for name, r in report.items() if r[key][arm][0]} for arm in ARMS}
            print(
                key,
                *(len(hits[a]) for a in ARMS),
                "+",
                sorted(hits["balanced"] - hits["joint"]),
                "-",
                sorted(hits["joint"] - hits["balanced"]),
            )

    grid = [
        case[f"symptom_mask/{cap}"] for case in report.values() for cap in range(1000, 6001, 250)
    ]
    print(
        "symptom_mask across",
        len(grid),
        "case-budget pairs",
        *(sum(row[arm][0] for row in grid) for arm in ARMS),
    )
    for arm in ARMS:
        names = sorted(name for name, r in report.items() if r["symptom_mask/6000"][arm][0])
        print(arm, "at 6000", names)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path, nargs="?")
    parser.add_argument("--trusted", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if not args.directory:
        if args.check or args.trusted:
            parser.error("Missing wheels directory")
        summarize(json.loads(SAVED.read_text("utf8")))
        return
    if not args.trusted:
        parser.error("Requires trusted test execution")
    report = {c.name: evaluate(c, args.directory) for c in CASES}
    if not args.check:
        print(json.dumps(report))
    elif report != json.loads(SAVED.read_text("utf8")):
        raise SystemExit("Replay differs")
    else:
        summarize(report)


if __name__ == "__main__":
    main()
