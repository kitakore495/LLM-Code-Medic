"""Single-shot paired benchmark. Never execute pending responses."""

import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from dotenv import load_dotenv

from src.budget import actual_total
from src.engine import repair

from .paired_cases import CASES
from .upstream_cases import passed, qualify
from .upstream_trial import Responses, normalize

CAP = 6000
LIMIT = 14000
TARGETS = {
    "quote": [("mistune/renderers/markdown.py", 115)],
    "url": [("mistune/util.py", 39), ("mistune/renderers/html.py", 60)],
    "toc": [("mistune/toc.py", 86)],
    "stream": [("tomli/_parser.py", 55)],
    "float": [("tomli/_parser.py", 64)],
    "types": [("tomli/_parser.py", 74)],
}
SAVED = Path(__file__).with_name("live_v107.json")


def covered(name, blocks):
    return all(
        any(b["editable"] and b["path"] == p and b["start"] <= n <= b["end"] for b in blocks)
        for p, n in TARGETS[name]
    )


def evaluate(case, files, root, cache, reverse):
    rows = {}
    signals = []
    cache.requests.clear()
    for mode in ("fusion", "joint") if reverse else ("joint", "fusion"):
        row = {}

        def generate(provider, payload, row=row):
            message = normalize(payload)
            signals.append({k: v for k, v in message.items() if k != "files"})
            blocks = payload["files"]
            row["chars"] = sum(len(b["text"]) for b in blocks)
            row["covered"] = covered(case.name, blocks)
            if row["chars"] > CAP or any(b["path"] == "test_unseen.py" for b in blocks):
                raise ValueError("Invalid scope")
            return cache(provider, payload)

        result = repair(
            root,
            case.query,
            trusted=True,
            agent=True,
            fusion=mode == "fusion",
            provider="deepseek",
            budget=CAP,
            token_budget=LIMIT,
            attempts=1,
            generator=generate,
        )
        if cache.collect:
            print(case.name, mode, result["status"], result.get("reason", "")[:100], flush=True)
            continue
        if (
            result["status"] not in {"VERIFIED", "REJECTED", "NEEDS_INPUT"}
            or len(result["attempts"]) != 1
        ):
            raise ValueError(f"{case.name} {mode} unavailable: {result.get('reason')}")
        attempt = result["attempts"][0]
        row.update(
            tokens=actual_total(attempt),
            served=attempt.get("served"),
            tested="check" in attempt,
            status=result["status"],
            rejection=attempt.get("rejection"),
            accepted=None,
            failed=[],
        )
        if row["tokens"] is None or row["served"] != "deepseek-flash":
            raise ValueError("Missing usage or model mismatch")
        if result["status"] == "VERIFIED":
            check = case.accept({**files, **{c["path"]: c["text"] for c in result["changes"]}})
            if check.get("error"):
                raise ValueError("Acceptance failed to run")
            row["accepted"] = passed(check, case)
            row["failed"] = [k for k, v in check["cases"].items() if v != "passed"]
        rows[mode] = row
    if cache.collect:
        return None
    if len(cache.requests) != 2 or len(signals) != 2 or signals[0] != signals[1]:
        raise ValueError("Unpaired model inputs")
    rows["shared"] = cache.requests[0] == cache.requests[1]
    return rows


def summarize(rows):
    if set(rows) != {c.name for c in CASES}:
        raise ValueError("Incomplete rows")
    for mode in ("joint", "fusion"):
        group = [r[mode] for r in rows.values()]
        print(
            mode,
            {key: sum(r[key] is True for r in group) for key in ("covered", "tested", "accepted")},
            "visible",
            sum(r["status"] == "VERIFIED" for r in group),
            "tokens",
            sum(r["tokens"] for r in group),
        )
    print("shared", sum(r["shared"] for r in rows.values()))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory", type=Path, nargs="?")
    parser.add_argument("--trusted", action="store_true")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--collect", action="store_true")
    group.add_argument("--check", action="store_true")
    args = parser.parse_args()
    if args.directory is None and not (args.collect or args.check):
        summarize(json.loads(SAVED.read_text("utf8")))
        return
    if not args.trusted or not args.directory:
        parser.error("Provide a trusted package directory and --trusted")
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    cache = Responses(args.directory, args.collect)
    tasks = [(c, qualify(c, args.directory)) for c in CASES]
    rows = {}
    for i, (case, files) in enumerate(tasks):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, text in files.items():
                target = root / name
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(text.encode())
            rows[case.name] = evaluate(case, files, root, cache, i % 2)
    if args.collect:
        print("New calls", cache.calls, "tokens", cache.charged)
    elif args.check:
        if rows != json.loads(SAVED.read_text("utf8")):
            raise SystemExit("Replay differs")
        summarize(rows)
    else:
        print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
