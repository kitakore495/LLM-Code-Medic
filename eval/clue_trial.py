"""Offline paired retrieval study. No completion provider or response cache required."""

import argparse
import json
from pathlib import Path

from src.engine import locate
from src.verify import run_tests

from .clue_inputs import ARMS, CONDITIONS, inputs
from .scope_trial import BUDGETS, assess, references
from .transfer_cases import CASES
from .upstream_cases import qualify

SAVED = Path(__file__).with_name("clues_v105.json")


def graph_check(files, query, compact):
    """Post-hoc controls. Keep the same masked traceback, vary test access and hop limit."""
    output = {}
    for label in ("with_tests", "without_tests"):
        corpus = {p: s for p, s in files.items() if label == "with_tests" or p != "test_public.py"}
        for hops in (0, 1, 2):
            info, blocks = locate(
                corpus, query, "symptom", "", 6000, exact=True, graph_hops=hops, strategy="full"
            )
            if info["code_chars"] > 6000:
                raise ValueError("Exceeded character budget")
            output[f"{label}/{hops}"] = {
                "fit": assess(files, blocks, compact)["fit"],
                "routes": info["index"].get("routes", []),
            }
    return output


def trial(case, directory, prior):
    files = qualify(case, directory)
    check = run_tests(files)
    if check.get("error") or check["exit"] != 1:
        raise ValueError("Cannot reproduce failure")
    queries, removed = inputs(case, check["trace"])
    compact, whole, _ = references(case, directory, files)
    results = {}
    for condition in CONDITIONS:
        corpus = (
            files
            if condition != "source_only"
            else {p: s for p, s in files.items() if p != "test_public.py"}
        )
        for arm in ARMS:
            for cap in BUDGETS:
                info, blocks = locate(
                    corpus,
                    queries[condition],
                    "symptom",
                    "",
                    cap,
                    exact=arm != "base",
                    graph_hops=2 if arm == "full" else 0,
                    strategy="full" if arm in ("entry", "full") else None,
                )
                used = sum(len(b["text"]) for b in blocks)
                if used > cap:
                    raise ValueError("Exceeded character budget")
                short = assess(files, blocks, compact)
                long = assess(files, blocks, whole)
                if condition == "named_trace":
                    original = prior[f"{arm}-{cap}"]
                    if (short, long) != (original["compact"], original["whole"]):
                        raise ValueError(f"v10.4 baseline drift: {case.name} {arm} {cap}")
                results[f"{condition}/{arm}/{cap}"] = [
                    int(short["fit"]),
                    int(long["fit"]),
                    short["covered"],
                    used,
                    int(bool(info["index"].get("entry"))),
                    int(bool(info["index"].get("routes"))),
                ]
    return {
        "trace_mentions": removed,
        "results": results,
        "graph_check": graph_check(files, queries["blind_mask"], compact),
    }


def hits(data, condition, arm, cap, column=0):
    if set(data) != {c.name for c in CASES}:
        raise ValueError("Incomplete cases")
    return {
        name for name, row in data.items() if row["results"][f"{condition}/{arm}/{cap}"][column]
    }


def paired(data, left, right, arm, cap):
    a, b = (hits(data, c, arm, cap) for c in (left, right))
    return {"lost": sorted(a - b), "gained": sorted(b - a), "retained": sorted(a & b)}


def summary(data):
    print("condition", *ARMS, "(1500/3000/6000)")
    for condition in CONDITIONS:
        print(
            condition,
            *[
                "/".join(str(len(hits(data, condition, arm, cap))) for cap in BUDGETS)
                for arm in ARMS
            ],
        )
    for label in ("with_tests", "without_tests"):
        print(
            label,
            "0/1/2 hops",
            *[
                sum(v["graph_check"][f"{label}/{n}"]["fit"] for v in data.values())
                for n in range(3)
            ],
        )
    for a, b in (
        ("named_trace", "blind_trace"),
        ("blind_trace", "blind_mask"),
        ("blind_mask", "blind_only"),
        ("symptom", "source_only"),
    ):
        print(a, b, paired(data, a, b, "full", 6000))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path, nargs="?")
    parser.add_argument("--trusted", action="store_true")
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.directory is None:
        if args.check or args.trusted:
            parser.error("Replay requires the directory of pinned wheels")
        summary(json.loads(SAVED.read_text("utf8")))
        return
    if not args.trusted:
        parser.error("Only run trusted packages with --trusted")
    prior = json.loads(SAVED.with_name("scope_v104.json").read_text("utf8"))
    data = {case.name: trial(case, args.directory, prior[case.name]["sweep"]) for case in CASES}
    if args.check:
        if data != json.loads(SAVED.read_text("utf8")):
            raise SystemExit("Replay differs")
        summary(data)
    else:
        print(json.dumps(data, indent=2))


if __name__ == "__main__":
    main()
