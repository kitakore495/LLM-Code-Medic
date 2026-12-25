"""Capture description-only suggestions or replay them locally."""

import argparse
import json
from pathlib import Path

from dotenv import load_dotenv

from eval.scale import PARAPHRASES, SUITES, evaluate
from src.suggest import suggest, validate


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("file", type=Path)
    parser.add_argument("--provider", choices=["deepseek", "gemini"])
    parser.add_argument("--allow-api", action="store_true")
    args = parser.parse_args()
    queries = list(PARAPHRASES.values())
    if args.allow_api:
        if not args.provider or args.file.exists():
            parser.error("Specify --provider and a new file")
        load_dotenv(Path(__file__).resolve().parents[1] / ".env")
        groups, meta = suggest(args.provider, queries)
        with args.file.open("x", encoding="utf8") as f:
            json.dump({"queries": queries, "terms": groups, "meta": meta}, f, indent=2)
        print(args.file)
        return
    if args.provider:
        parser.error("For offline scoring, supply only the saved file")
    record = json.loads(args.file.read_text("utf8"))
    if record["queries"] != queries:
        raise ValueError("Descriptions changed")
    suggestions = dict(zip(PARAPHRASES, validate(record["terms"], len(queries)), strict=True))
    for name in SUITES:
        for row in evaluate(name, [2000, 6000, 12000], ["symptom"], suggestions=suggestions):
            row["mode"] = "paraphrase"
            row["terms"] = suggestions[row["task"]]
            row["query"] = PARAPHRASES[row["task"]]
            row["variant"] = "suggest-" + record["meta"]["provider"]
            print(json.dumps(row), flush=True)


if __name__ == "__main__":
    main()
