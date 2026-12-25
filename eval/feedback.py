"""Controlled second-round study with fixed incomplete edits and held-out checks."""

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from eval.cases import tasks
from eval.paired import MODELS, capture, prepared, score
from src.engine import checked_candidate
from src.verify import retry_feedback, run_tests, transitions, verdict

# Manually specified partial edits. Neither arm receives hidden tests.
FIRST = {
    "checkout": {
        "path": "shop/rates.py",
        "old": "subtotal > FREE_FROM",
        "new": "subtotal >= FREE_FROM",
    },
    "inventory": {"path": "store/count.py", "old": "len(holds)", "new": "sum(holds)"},
}


def controls(task):
    baseline, payload = prepared(task)
    edits = [FIRST[task.name]]
    candidate, _ = checked_candidate(task.files, payload["files"], {"edits": edits})
    after = run_tests(candidate)
    delta = transitions(baseline, after)
    if verdict(baseline, after) != "REJECTED" or not delta["fixed"] or not delta["remaining"]:
        raise ValueError("Expected a partially effective first candidate")
    return {
        "blind": payload,
        "feedback": {**payload, "feedback": retry_feedback(delta, edits, after)},
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("action", choices=["audit", "generate", "score"])
    parser.add_argument("--folder", type=Path, default=Path("runs/feedback"))
    parser.add_argument("--provider", choices=MODELS)
    parser.add_argument("--allow-api", action="store_true")
    parser.add_argument("--reviewed", action="store_true")
    args = parser.parse_args()
    if args.action == "generate":
        if not args.allow_api:
            parser.error("Explicit --allow-api required")
        load_dotenv(Path(__file__).resolve().parents[1] / ".env")
        args.folder.mkdir(parents=True, exist_ok=False)
    if args.action == "score" and not args.reviewed:
        parser.error("Inspect the saved edits before --reviewed")
    for i, task in enumerate(t for t in tasks() if t.name in FIRST):
        if args.action != "score":
            arms = controls(task)
            if args.action == "audit":
                print(
                    json.dumps({"case": task.name, "cases": arms["feedback"]["feedback"]["cases"]})
                )
                continue
        for j, provider in enumerate(MODELS):
            if args.provider and provider != args.provider:
                continue
            names = ["blind", "feedback"]
            if (i + j) % 2:
                names.reverse()
            for arm in names:
                file = args.folder / f"{task.name}-{provider}-{arm}.json"
                if args.action == "generate":
                    record = capture(task, provider, arms[arm])
                    with file.open("x", encoding="utf8") as f:
                        json.dump({**record, "arm": arm}, f, ensure_ascii=False, indent=2)
                    print(file.name, record.get("error", "captured"), flush=True)
                else:
                    record = json.loads(file.read_text("utf8"))
                    if (
                        record["provider"] != provider
                        or record["arm"] != arm
                        or ("feedback" in record["payload"]) != (arm == "feedback")
                    ):
                        raise ValueError("Mismatched study arm")
                    print(json.dumps({"arm": arm, **score(task, record)}), flush=True)


if __name__ == "__main__":
    main()
